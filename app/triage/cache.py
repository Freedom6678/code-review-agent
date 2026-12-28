"""LLM 结果本地缓存。

同一个 (模型, prompt 版本, system 消息, user 消息) 再次出现时直接复用上次结果。
跨进程持久化到 JSON 文件；评测时可以用 --no-cache 关掉。
"""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

DEFAULT_CACHE_PATH = Path(".cache/triage_cache.json")


class ResponseCache:
    """一个线程安全的 JSON 文件缓存，只放「消息签名 -> decision」。"""

    def __init__(self, path: Path = DEFAULT_CACHE_PATH) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._data: dict[str, dict] = {}
        self.hits = 0
        self.misses = 0
        if self.path.exists():
            try:
                self._data = json.loads(self.path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self._data = {}

    @staticmethod
    def make_key(
        *, model: str, prompt_version: str, system: str, user: str
    ) -> str:
        raw = "\x1f".join([model, prompt_version, system, user])
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get(self, key: str) -> dict | None:
        with self._lock:
            value = self._data.get(key)
            if value is None:
                self.misses += 1
                return None
            self.hits += 1
            return value

    def set(self, key: str, value: dict) -> None:
        with self._lock:
            self._data[key] = value
            self._save_locked()

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=0),
            encoding="utf-8",
        )
        tmp.replace(self.path)
