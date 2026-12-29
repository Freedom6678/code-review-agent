"""API 的请求/响应模型。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ReviewRequest(BaseModel):
    repo_url: str = Field(min_length=5, max_length=300)


class JobState(BaseModel):
    id: str
    status: Literal["queued", "running", "done", "error"]
    stage: str = ""
    progress: int = 0
    error: str | None = None
    result: dict | None = None
    created_at: float
    finished_at: float | None = None


class JobCreated(BaseModel):
    job_id: str


class Health(BaseModel):
    status: str
    model: str
    analyzers: list[str]
    limits: dict[str, int]
