"""所有静态分析器实现的统一接口。

主流程只认这个接口，不认具体是 ruff 还是 bandit。
所以阶段 2 接新工具时，主流程一行都不用改。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from app.models import Finding


class AnalyzerError(RuntimeError):
    """工具执行失败（不是"发现问题"，是"没跑起来"）。"""


class Analyzer(ABC):
    """一个静态分析器。"""

    name: str = "base"

    @abstractmethod
    def available(self) -> bool:
        """工具是否已安装。没装就跳过，不要让整个扫描崩掉。"""

    @abstractmethod
    def run(self, root: Path) -> list[Finding]:
        """扫描 root 目录，返回归一化后的告警列表。"""
