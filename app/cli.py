"""命令行入口。

流程：发现分析器 → 并行执行 → 去重 → 输出。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.analyzers.base import Analyzer
from app.analyzers.registry import discover
from app.models import Finding
from app.pipeline.analyze import RunResult, run_all
from app.pipeline.dedupe import dedupe


def render_table(findings: list[Finding]) -> None:
    if not findings:
        print("没有发现问题。")
        return

    rows = []
    for f in findings:
        rule = f.rule_id if len(f.rule_id) <= 24 else f.rule_id[:21] + "..."
        extra = f"  (+{len(f.merged_from)} 合并)" if f.merged_from else ""
        rows.append((f.tool, f"{f.file}:{f.line}", rule, f.message + extra))

    w_tool = max(len(r[0]) for r in rows)
    w_loc = max(len(r[1]) for r in rows)
    w_rule = max(len(r[2]) for r in rows)

    for tool, loc, rule, msg in rows:
        print(f"{tool:<{w_tool}}  {loc:<{w_loc}}  {rule:<{w_rule}}  {msg}")


def render_stats(result: RunResult, dedupe_stats: dict) -> None:
    print("", file=sys.stderr)
    for stat in result.stats:
        if stat.error:
            print(f"  [{stat.tool}] 失败：{stat.error}", file=sys.stderr)
        else:
            print(f"  [{stat.tool}] {stat.count} 条  {stat.seconds:.2f}s", file=sys.stderr)

    serial = sum(s.seconds for s in result.stats)
    print(
        f"  并行总耗时 {result.wall_seconds:.2f}s"
        f"（串行相加 {serial:.2f}s，省 {serial - result.wall_seconds:.2f}s）",
        file=sys.stderr,
    )
    print(
        f"  去重：{dedupe_stats['before']} → {dedupe_stats['after']}"
        f"（完全重复 {dedupe_stats['exact_removed']}，"
        f"跨工具合并 {dedupe_stats['merged_groups']} 组 "
        f"/ {dedupe_stats['absorbed']} 条）",
        file=sys.stderr,
    )


def cmd_scan(args: argparse.Namespace) -> int:
    root = Path(args.path).resolve()
    if not root.exists():
        print(f"路径不存在：{root}", file=sys.stderr)
        return 2

    analyzers: list[Analyzer] = discover()
    if args.tool:
        wanted = {t.strip() for t in args.tool.split(",") if t.strip()}
        analyzers = [a for a in analyzers if a.name in wanted]

    usable = []
    for analyzer in analyzers:
        if analyzer.available():
            usable.append(analyzer)
        else:
            print(f"[跳过] {analyzer.name} 未安装", file=sys.stderr)

    if not usable:
        print("没有可用的分析器。", file=sys.stderr)
        return 2

    result = run_all(usable, root)
    findings = result.findings
    stats = {"before": len(findings), "after": len(findings),
             "exact_removed": 0, "merged_groups": 0, "absorbed": 0}

    if not findings:
        print(
            "提示：所有工具都返回 0 条。先确认路径里有 .py 文件，"
            "再确认这个目录没有被 .gitignore 排除 —— 被排除时工具会"
            "静默跳过全部文件，看起来像\u300c代码很干净\u300d。",
            file=sys.stderr,
        )

    if not args.no_dedupe:
        findings, stats = dedupe(findings)
    else:
        stats["before"] = len(findings)
        stats["after"] = len(findings)
        findings.sort(key=lambda f: (f.file, f.line, f.rule_id))

    render_stats(result, stats)

    if args.json:
        payload = [f.model_dump() for f in findings]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("")
        render_table(findings)
        print(f"\n共 {len(findings)} 条")

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="code-review-agent",
        description="把多个静态分析器的告警收敛成一份人愿意看的清单",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="扫描一个目录")
    scan.add_argument("path", nargs="?", default=".", help="要扫描的目录，默认当前目录")
    scan.add_argument("--json", action="store_true", help="输出 JSON 而不是表格")
    scan.add_argument("--tool", help="只用指定工具，逗号分隔，如 ruff,bandit")
    scan.add_argument("--no-dedupe", action="store_true", help="跳过去重，看原始结果")
    scan.set_defaults(func=cmd_scan)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
