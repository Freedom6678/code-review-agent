"""审查一个仓库：克隆 → 收集文件 → 静态分析 → 去重 → LLM triage。

这里是阶段 6 的核心服务层：CLI 用的那套阶段 1–5 代码全部复用，
没有为了「上 Web」重写一遍流水线。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from app.analyzers.registry import discover
from app.api.settings import Settings, get_settings
from app.models import Finding
from app.pipeline.analyze import run_all
from app.pipeline.collect import iter_py_files
from app.pipeline.dedupe import dedupe
from app.triage.cache import ResponseCache
from app.triage.client import CallBudget, LLMClient
from app.triage.run import Runner, run_batch

Progress = Callable[[str, int], None]

_GITHUB_RE = re.compile(
    r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?/?$"
)


class ReviewError(RuntimeError):
    """用户能看懂、可以直接展示的失败原因。"""


def _resolve_target(raw: str, settings: Settings) -> tuple[str, str]:
    """返回 (kind, target)，kind 是 git 或 local。只允许 GitHub HTTPS 地址。"""
    text = raw.strip()
    if _GITHUB_RE.match(text):
        return "git", text.rstrip("/")
    if settings.allow_local and text:
        path = Path(text).expanduser()
        if path.is_dir():
            return "local", str(path.resolve())
    raise ReviewError("只支持 https://github.com/<owner>/<repo> 形式的仓库地址")


def _git(args: list[str], *, cwd: Path | None = None, timeout: float = 30.0):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    git = shutil.which("git")
    if git is None:
        raise ReviewError("服务器上没有安装 git，无法克隆仓库")
    try:
        return subprocess.run(  # noqa: S603 —— 固定命令 + 参数列表，无 shell
            [git, *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ReviewError(f"git 命令超时：{args[0]}") from exc


def _clone(url: str, dest: Path, settings: Settings) -> str:
    if settings.git_mirror:
        url = f"{settings.git_mirror}{url}"
    proc = _git(
        ["clone", "--depth", "1", "--single-branch", "--no-tags", url, str(dest)],
        timeout=settings.clone_timeout,
    )
    if proc.returncode != 0:
        lines = (proc.stderr or proc.stdout or "").strip().splitlines()
        hint = lines[-1] if lines else "未知错误"
        raise ReviewError(f"克隆仓库失败：{hint[:300]}")
    sha = _git(["rev-parse", "HEAD"], cwd=dest, timeout=15.0)
    return (sha.stdout or "").strip() if sha.returncode == 0 else ""


def _tree_bytes(root: Path) -> int:
    total = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for name in filenames:
            try:
                total += (Path(dirpath) / name).stat().st_size
            except OSError:
                continue
    return total


def _collect_files(root: Path, settings: Settings) -> tuple[list[str], bool]:
    """返回 (相对路径列表, 是否被截断)。"""
    kept: list[str] = []
    total = 0
    truncated = False
    for path in iter_py_files(root):
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if len(kept) >= settings.max_files or total + size > settings.max_bytes:
            truncated = True
            break
        kept.append(path.relative_to(root).as_posix())
        total += size
    return kept, truncated


SNIPPET_RADIUS = 12


def _snippet(root: Path, rel_file: str, line: int) -> dict:
    """截取告警行前后 SNIPPET_RADIUS 行源码，给前端展示用。"""
    path = root / rel_file
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {"start": 0, "end": 0, "total": 0, "lines": []}
    if not lines:
        return {"start": 0, "end": 0, "total": 0, "lines": []}
    anchor = min(max(line, 1), len(lines))
    start = max(1, anchor - SNIPPET_RADIUS)
    end = min(len(lines), anchor + SNIPPET_RADIUS)
    return {
        "start": start,
        "end": end,
        "total": len(lines),
        "lines": [
            {"n": n, "text": lines[n - 1], "alert": n == line}
            for n in range(start, end + 1)
        ],
    }


def _row(finding: Finding) -> dict:
    return {
        "file": finding.file,
        "tool": finding.tool,
        "rule": finding.rule_id,
        "line": finding.line,
        "message": finding.message,
    }


def _entry(  # noqa: PLR0913 —— 输出字段多，关键字传参更清楚
    finding: Finding,
    *,
    verdict: str,
    kind: str,
    reason: str,
    fix: str,
    source: str,
    batch_size: int = 1,
) -> dict:
    return {
        "id": finding.id,
        "file": finding.file,
        "line": finding.line,
        "end_line": finding.end_line,
        "tool": finding.tool,
        "rule": finding.rule_id,
        "severity": finding.severity_raw,
        "message": finding.message,
        "url": finding.url,
        "verdict": verdict,
        "kind": kind,
        "reason": reason,
        "fix": fix,
        "source": source,
        "batch_size": batch_size,
    }


def _triage(
    findings: list[Finding], root: Path, settings: Settings
) -> tuple[list[dict], dict]:
    stats = {
        "llm_calls": 0,
        "prefiltered": 0,
        "cache_hits": 0,
        "failures": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "batched_files": 0,
    }
    if not findings:
        return [], stats
    if not settings.api_key:
        entries = [
            _entry(
                f,
                verdict="未判定",
                kind="",
                reason="未配置 DEEPSEEK_API_KEY，跳过 LLM 判断",
                fix="",
                source="fallback",
            )
            for f in findings
        ]
        return entries, stats

    chosen = [(i, _row(f)) for i, f in enumerate(findings)]
    budget = CallBudget(settings.max_llm_calls)
    with LLMClient(
        settings.api_key, settings.base_url, settings.model, budget=budget
    ) as client:
        runner = Runner(
            client=client,
            root=root,
            cache=ResponseCache(settings.cache_path),
        )
        outcomes = run_batch(runner, chosen, settings.workers)

    entries: list[dict] = []
    for outcome in outcomes:
        finding = findings[outcome.idx]
        res = outcome.res
        if res is None:
            stats["failures"] += 1
            entries.append(
                _entry(
                    finding,
                    verdict="未判定",
                    kind="",
                    reason=f"LLM 判断失败：{outcome.error or '未知错误'}",
                    fix="",
                    source="fallback",
                )
            )
            continue
        decision = res.decision
        if outcome.prefiltered:
            stats["prefiltered"] += 1
            source = "prefilter"
        elif res.cache_hit:
            stats["cache_hits"] += 1
            source = "cache"
        else:
            source = "llm"
            if outcome.call_owner:
                stats["prompt_tokens"] += res.prompt_tokens
                stats["completion_tokens"] += res.completion_tokens
                if outcome.batch_size > 1:
                    stats["batched_files"] += 1
        entries.append(
            _entry(
                finding,
                verdict=decision.verdict,
                kind=decision.kind,
                reason=decision.reason,
                fix=decision.fix,
                source=source,
                batch_size=outcome.batch_size,
            )
        )
    stats["llm_calls"] = budget.used
    return entries, stats


def _review_tree(
    repo_dir: Path,
    *,
    label: str,
    commit: str,
    settings: Settings,
    progress: Progress,
) -> dict:
    """对已经落到本地目录的源码跑完整流水线（克隆/上传共用）。"""
    started = time.perf_counter()
    if _tree_bytes(repo_dir) > settings.max_repo_bytes:
        limit_mb = settings.max_repo_bytes // 1_000_000
        raise ReviewError(f"仓库太大（上限 {limit_mb} MB）")

    progress("收集 Python 文件", 20)
    files, truncated = _collect_files(repo_dir, settings)
    if not files:
        raise ReviewError("没有找到可扫描的 .py 文件")

    progress(f"运行静态分析器（{len(files)} 个文件）", 30)
    analyzers = [a for a in discover() if a.available()]
    if not analyzers:
        raise ReviewError("服务器上没有可用的分析器")
    result = run_all(analyzers, repo_dir)

    keep = set(files)
    findings = [f for f in result.findings if f.file in keep]
    findings, dedupe_stats = dedupe(findings)
    truncated_findings = len(findings) > settings.max_findings
    if truncated_findings:
        findings = findings[: settings.max_findings]

    progress("LLM 判断告警真假", 55)
    entries, triage_stats = _triage(findings, repo_dir, settings)
    progress("整理结果", 95)

    for entry in entries:
        entry["snippet"] = _snippet(repo_dir, entry["file"], entry["line"])

    verdict_counts = {"真": 0, "假": 0, "不确定": 0, "未判定": 0}
    for entry in entries:
        verdict_counts[entry["verdict"]] = (
            verdict_counts.get(entry["verdict"], 0) + 1
        )

    return {
        "repo": {
            "url": label,
            "commit": commit,
            "files_scanned": len(files),
            "truncated_files": truncated,
            "truncated_findings": truncated_findings,
        },
        "summary": {
            **dedupe_stats,
            "triaged": len(entries),
            "verdicts": verdict_counts,
            "kept": verdict_counts["真"],
            **triage_stats,
            "elapsed_s": round(time.perf_counter() - started, 2),
            "analyzers": sorted({s.tool for s in result.stats if not s.error}),
            "analyzer_errors": {s.tool: s.error for s in result.stats if s.error},
        },
        "findings": entries,
    }


def review_repo(repo_url: str, progress: Progress) -> dict:
    settings = get_settings()
    kind, target = _resolve_target(repo_url, settings)
    repo_dir: Path | None = None
    cleanup = False
    commit = ""
    try:
        if kind == "git":
            progress("正在克隆仓库", 8)
            repo_dir = Path(tempfile.mkdtemp(prefix="cra-"))
            cleanup = True
            commit = _clone(target, repo_dir, settings)
            label = target
        else:
            repo_dir = Path(target)
            label = repo_dir.name
        return _review_tree(
            repo_dir, label=label, commit=commit, settings=settings, progress=progress
        )
    finally:
        if cleanup and repo_dir is not None:
            shutil.rmtree(repo_dir, ignore_errors=True)


def review_upload(files: list[tuple[str, bytes]], progress: Progress) -> dict:
    """审查用户上传的 .py 文件：写入临时目录，复用同一条流水线。"""
    settings = get_settings()
    if not files:
        raise ReviewError("请至少上传一个 .py 文件")
    tmp = Path(tempfile.mkdtemp(prefix="cra-up-"))
    try:
        progress("保存上传文件", 6)
        for name, data in files:
            safe = Path(name).name
            if not safe.lower().endswith(".py"):
                raise ReviewError(f"只支持 .py 文件：{name}")
            (tmp / safe).write_bytes(data)
        label = f"上传文件（{len(files)} 个 .py）"
        return _review_tree(
            tmp, label=label, commit="", settings=settings, progress=progress
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
