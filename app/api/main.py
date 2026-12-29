"""FastAPI 入口。

本地启动：
    uvicorn app.api.main:app --reload --port 8000
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated

from fastapi import FastAPI, File, HTTPException, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.analyzers.registry import discover
from app.api.jobs import JobStore, RateLimiter
from app.api.reviewer import ReviewError, review_repo, review_upload
from app.api.schemas import Health, JobCreated, ReviewRequest
from app.api.settings import PROJECT_ROOT, Settings, get_settings

logger = logging.getLogger("app.api")

settings: Settings = get_settings()
store = JobStore()
limiter = RateLimiter(settings.rate_limit, settings.rate_window_s)
executor = ThreadPoolExecutor(
    max_workers=2, thread_name_prefix="review"
)

app = FastAPI(title="Code Review Agent", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _run_job(
    job_id: str,
    *,
    repo_url: str | None = None,
    uploads: list[tuple[str, bytes]] | None = None,
) -> None:
    store.update(job_id, status="running", stage="准备中", progress=2)

    def progress(stage: str, pct: int) -> None:
        store.update(job_id, stage=stage, progress=pct)

    try:
        if uploads is not None:
            result = review_upload(uploads, progress)
        else:
            result = review_repo(repo_url or "", progress)
    except ReviewError as exc:
        store.fail(job_id, str(exc))
    except Exception as exc:
        logger.exception("review job failed")
        store.fail(job_id, f"服务内部错误：{exc}")
    else:
        store.finish(job_id, result)


@app.post(
    "/api/review",
    response_model=JobCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_review(body: ReviewRequest, request: Request) -> JobCreated:
    client_ip = request.client.host if request.client else "unknown"
    if not limiter.allow(client_ip):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="请求太频繁，请稍后再试",
        )
    if store.active_count() >= settings.max_pending_jobs:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="当前任务较多，请稍后再试",
        )
    job = store.create()
    executor.submit(_run_job, job.id, repo_url=body.repo_url)
    return JobCreated(job_id=job.id)


@app.post(
    "/api/review/upload",
    response_model=JobCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_upload_review(
    request: Request,
    files: Annotated[list[UploadFile], File(description="要审查的 .py 文件")],
) -> JobCreated:
    client_ip = request.client.host if request.client else "unknown"
    if not limiter.allow(client_ip):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="请求太频繁，请稍后再试",
        )
    if store.active_count() >= settings.max_pending_jobs:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="当前任务较多，请稍后再试",
        )
    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="请至少上传一个 .py 文件"
        )
    if len(files) > settings.max_files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"最多上传 {settings.max_files} 个文件",
        )
    uploads: list[tuple[str, bytes]] = []
    total = 0
    for item in files:
        name = item.filename or "upload.py"
        if not name.lower().endswith(".py"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"只支持 .py 文件：{name}",
            )
        data = await item.read()
        total += len(data)
        if total > settings.max_bytes:
            limit_mb = max(1, settings.max_bytes // 1_000_000)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"文件总大小超过上限（{limit_mb} MB）",
            )
        uploads.append((name, data))
    job = store.create()
    executor.submit(_run_job, job.id, uploads=uploads)
    return JobCreated(job_id=job.id)


@app.get("/api/review/{job_id}")
def get_review(job_id: str) -> JSONResponse:
    job = store.get(job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="任务不存在或已过期"
        )
    return JSONResponse(job.to_dict())


@app.get("/api/health", response_model=Health)
def health() -> Health:
    return Health(
        status="ok",
        model=settings.model,
        analyzers=[a.name for a in discover() if a.available()],
        limits={
            "max_files": settings.max_files,
            "max_llm_calls": settings.max_llm_calls,
            "rate_limit": settings.rate_limit,
        },
    )


_dist = PROJECT_ROOT / "frontend" / "dist"
if _dist.is_dir():
    app.mount("/", StaticFiles(directory=str(_dist), html=True), name="web")
else:

    @app.get("/")
    def index() -> dict:
        return {"message": "前端还没构建：cd frontend && npm install && npm run build"}
