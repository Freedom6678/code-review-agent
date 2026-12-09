"""并行执行多个分析器。

为什么用线程而不是 asyncio：
每个分析器的工作是 subprocess.run —— 阻塞在等外部进程上，
释放了 GIL，线程足够。用 asyncio 反而要额外包一层。

验收标准：4 个工具的总耗时 ≈ 最慢那个，而不是四个相加。
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from app.analyzers.base import Analyzer, AnalyzerError
from app.models import Finding


@dataclass
class RunStat:
    tool: str
    count: int = 0
    seconds: float = 0.0
    error: str | None = None


@dataclass
class RunResult:
    findings: list[Finding] = field(default_factory=list)
    stats: list[RunStat] = field(default_factory=list)
    wall_seconds: float = 0.0


def _run_one(analyzer: Analyzer, root: Path) -> tuple[RunStat, list[Finding]]:
    start = time.perf_counter()
    try:
        found = analyzer.run(root)
    except AnalyzerError as exc:
        return RunStat(analyzer.name, error=str(exc)), []
    elapsed = time.perf_counter() - start
    return RunStat(analyzer.name, count=len(found), seconds=elapsed), found


def run_all(analyzers: list[Analyzer], root: Path, jobs: int | None = None) -> RunResult:
    if not analyzers:
        return RunResult()

    wall_start = time.perf_counter()
    result = RunResult()

    with ThreadPoolExecutor(max_workers=jobs or len(analyzers)) as pool:
        futures = [pool.submit(_run_one, a, root) for a in analyzers]
        for future in futures:
            stat, found = future.result()
            result.stats.append(stat)
            result.findings.extend(found)

    result.wall_seconds = time.perf_counter() - wall_start
    result.stats.sort(key=lambda s: s.tool)
    return result
