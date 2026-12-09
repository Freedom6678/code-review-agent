"""命令行入口。

阶段 1 只有 ruff。阶段 2 之后 ANALYZERS 里会多出 bandit / pylint / semgrep，
但这段代码不需要改。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.analyzers.ruff_tool import RuffAnalyzer
from app.models import Finding

ANALYZERS = [RuffAnalyzer()]


def render_table(findings: list[Finding]) -> None:
    if not findings:
        print("没有发现问题。")
        return

    rows = [
        (f.tool, f"{f.file}:{f.line}", f.rule_id, f.message) for f in findings
    ]
    w_tool = max(len(r[0]) for r in rows)
    w_loc = max(len(r[1]) for r in rows)
    w_rule = max(len(r[2]) for r in rows)

    for tool, loc, rule, msg in rows:
        print(f"{tool:<{w_tool}}  {loc:<{w_loc}}  {rule:<{w_rule}}  {msg}")

    tools = sorted({f.tool for f in findings})
    print(f"\n共 {len(findings)} 条，来自 {len(tools)} 个工具：{', '.join(tools)}")


def cmd_scan(args: argparse.Namespace) -> int:
    root = Path(args.path).resolve()
    if not root.exists():
        print(f"路径不存在：{root}", file=sys.stderr)
        return 2

    all_findings: list[Finding] = []
    for analyzer in ANALYZERS:
        if not analyzer.available():
            print(f"[跳过] {analyzer.name} 未安装", file=sys.stderr)
            continue
        found = analyzer.run(root)
        all_findings.extend(found)
        print(f"[{analyzer.name}] {len(found)} 条", file=sys.stderr)

    all_findings.sort(key=lambda f: (f.file, f.line, f.rule_id))

    if args.json:
        payload = [f.model_dump() for f in all_findings]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        render_table(all_findings)

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="code-review-agent",
        description="把多个静态分析器的告警收敛成一份人愿意看的清单",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="扫描一个目录")
    scan.add_argument("path", nargs="?", default=".", help="要扫描的目录，默认当前目录")
    scan.add_argument(
        "--json", action="store_true", help="输出归一化后的 JSON 而不是表格"
    )
    scan.set_defaults(func=cmd_scan)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
