"""文件收集。

有些工具（pylint、semgrep）需要一个明确的文件列表，而不是一个目录。
这里统一处理"哪些文件该被扫描"。
"""

from __future__ import annotations

from pathlib import Path

_EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "build",
    "dist",
    "out",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
}


def iter_py_files(root: Path) -> list[Path]:
    """返回 root 下所有应该被扫描的 .py 文件（按路径排序，保证结果稳定）。"""
    files = [
        p
        for p in root.rglob("*.py")
        if not any(part in _EXCLUDED_DIRS for part in p.relative_to(root).parts)
    ]
    return sorted(files)
