"""后端配置：全部来自环境变量，带保守的默认值。

线上部署时只需要在平台控制台里配 DEEPSEEK_API_KEY，其余用默认即可。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str
    model: str
    allow_local: bool
    max_files: int
    max_bytes: int
    max_repo_bytes: int
    max_findings: int
    max_llm_calls: int
    workers: int
    clone_timeout: float
    cache_path: Path
    cors_origins: list[str]
    rate_limit: int
    rate_window_s: float
    max_pending_jobs: int
    git_mirror: str

    @classmethod
    def load(cls) -> Settings:
        origins = [
            x.strip()
            for x in os.environ.get("REVIEW_CORS_ORIGINS", "").split(",")
            if x.strip()
        ]
        return cls(
            api_key=os.environ.get("DEEPSEEK_API_KEY", ""),
            base_url=os.environ.get(
                "DEEPSEEK_BASE_URL", "https://api.deepseek.com"
            ),
            model=os.environ.get("DEEPSEEK_MODEL", "deepseek-flash"),
            allow_local=os.environ.get("REVIEW_ALLOW_LOCAL", "") == "1",
            max_files=_int_env("REVIEW_MAX_FILES", 40),
            max_bytes=_int_env("REVIEW_MAX_BYTES", 2_000_000),
            max_repo_bytes=_int_env("REVIEW_MAX_REPO_BYTES", 120_000_000),
            max_findings=_int_env("REVIEW_MAX_FINDINGS", 80),
            max_llm_calls=_int_env("REVIEW_MAX_LLM_CALLS", 40),
            workers=_int_env("REVIEW_WORKERS", 4),
            clone_timeout=_float_env("REVIEW_CLONE_TIMEOUT", 90.0),
            cache_path=Path(
                os.environ.get(
                    "REVIEW_CACHE_PATH", str(PROJECT_ROOT / ".cache/triage_cache.json")
                )
            ),
            cors_origins=origins or ["*"],
            rate_limit=_int_env("REVIEW_RATE_LIMIT", 10),
            rate_window_s=_float_env("REVIEW_RATE_WINDOW_S", 600.0),
            max_pending_jobs=_int_env("REVIEW_MAX_PENDING_JOBS", 8),
            git_mirror=os.environ.get("REVIEW_GIT_MIRROR", "").strip(),
        )


@lru_cache
def get_settings() -> Settings:
    return Settings.load()
