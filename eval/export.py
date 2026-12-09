"""导出评测样本：把扫描结果变成一张能填的标注表。

用法：
    python -m eval.export --root <代码库A> --root <代码库B> --limit 120

产出两个文件：
    eval/corpus/findings.jsonl   全部告警（含代码行），指标计算的输入
    eval/labels.csv              抽样后的标注表，你用 Excel 打开填 label 列

为什么要抽样而不是全标：
一个真实代码库跑下来轻松上千条，全标要几十小时。
抽 120 条、按类别分层，既能算出有统计意义的比例，又能在 3 小时内标完。

为什么要分层：
真实告警里七八成是「缺 docstring」「行太长」这类风格问题，
如果纯随机抽，120 条里可能只有 10 条是安全类 —— 而安全类恰恰是
用户最关心的。分层能保证安全类有足够样本，结论才站得住。
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

from app.analyzers.registry import discover
from app.models import Finding
from app.pipeline.analyze import run_all
from app.pipeline.dedupe import dedupe

# 每个类别的目标条数，加起来等于默认的 120
TARGETS = {"security": 50, "correctness": 40, "style": 30}

# 同一个文件最多抽几条。不设上限的话，一个 800 行的文件能贡献 60 条，
# 样本会全挤在一个文件里，结论没有代表性。
PER_FILE_CAP = 3

_CSV_FIELDS = [
    "id", "tool", "category", "rule", "file", "line",
    "message", "code", "label", "note",
]


def categorize(f: Finding) -> str:
    """把一个告警粗分成三类。只看规则码前缀，够用。"""
    rule = f.rule_id
    tool = f.tool

    if tool == "semgrep":
        return "security"
    if rule.startswith("S") and len(rule) == 4 and rule[1:].isdigit():
        return "security"
    if rule.startswith("B") and len(rule) == 4 and rule[1:].isdigit():
        return "security"
    if rule.startswith(("C90", "C0", "R09", "E1", "E2", "E3", "W0")) and tool == "pylint":
        return "style"
    if rule in {"E501", "C0301"}:
        return "style"
    return "correctness"


def read_line(path: Path, lineno: int) -> str:
    """取出被标记的那一行源码。读失败就返回空串，不让整个导出挂掉。"""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    lines = text.splitlines()
    if 1 <= lineno <= len(lines):
        return lines[lineno - 1].strip()[:150]
    return ""


def collect(roots: list[Path]) -> list[dict]:
    analyzers = [a for a in discover() if a.available()]
    rows: list[dict] = []

    for root in roots:
        print(f"扫描 {root} ...", file=sys.stderr)
        result = run_all(analyzers, root)
        findings, _ = dedupe(result.findings)
        for f in findings:
            data = f.model_dump()
            data["root"] = str(root)
            data["category"] = categorize(f)
            data["code"] = read_line(root / f.file, f.line)
            rows.append(data)
        for stat in result.stats:
            flag = stat.error or f"{stat.count} 条"
            print(f"  {stat.tool:<8} {flag}", file=sys.stderr)

    return rows


def sample(rows: list[dict], limit: int, seed: int) -> list[dict]:
    """按类别分层抽样，每类有目标条数，同文件有上限。"""
    rng = random.Random(seed)
    buckets: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        buckets[r["category"]].append(r)
    for b in buckets.values():
        rng.shuffle(b)

    picked: list[dict] = []
    used: Counter[tuple[str, str]] = Counter()
    leftover: list[dict] = []

    for category, target in TARGETS.items():
        pool = buckets.get(category, [])
        got = 0
        for r in pool:
            if got >= target:
                leftover.append(r)
                continue
            key = (r["root"], r["file"])
            if used[key] >= PER_FILE_CAP:
                leftover.append(r)
                continue
            picked.append(r)
            used[key] += 1
            got += 1

    # 类别不够就用手里的余量补齐，保证总数到 limit
    rng.shuffle(leftover)
    for r in leftover:
        if len(picked) >= limit:
            break
        key = (r["root"], r["file"])
        if used[key] >= PER_FILE_CAP:
            continue
        picked.append(r)
        used[key] += 1

    rng.shuffle(picked)
    return picked[:limit]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="导出评测样本与标注表")
    parser.add_argument("--root", action="append", required=True,
                        help="要扫描的代码库目录，可重复传多个")
    parser.add_argument("--limit", type=int, default=120, help="抽多少条，默认 120")
    parser.add_argument("--seed", type=int, default=20261209, help="随机种子，保证可复现")
    parser.add_argument("--out", default="eval", help="输出目录，默认 eval")
    args = parser.parse_args(argv)

    out_dir = Path(args.out)
    corpus_dir = out_dir / "corpus"
    corpus_dir.mkdir(parents=True, exist_ok=True)

    roots = [Path(r).resolve() for r in args.root]
    rows = collect(roots)
    if not rows:
        print("没扫到任何告警。", file=sys.stderr)
        return 1

    findings_path = corpus_dir / "findings.jsonl"
    with findings_path.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    picked = sample(rows, args.limit, args.seed)
    labels_path = out_dir / "labels.csv"
    # utf-8-sig：带 BOM，Excel 双击打开中文不乱码
    with labels_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=_CSV_FIELDS)
        writer.writeheader()
        for r in picked:
            writer.writerow({
                "id": r["id"],
                "tool": r["tool"],
                "category": r["category"],
                "rule": r["rule_id"],
                "file": f'{Path(r["root"]).name}/{r["file"]}',
                "line": r["line"],
                "message": r["message"][:120],
                "code": r["code"],
                "label": "",
                "note": "",
            })

    by_cat = Counter(r["category"] for r in picked)
    by_tool = Counter(r["tool"] for r in picked)
    print("", file=sys.stderr)
    print(f"全部告警 {len(rows)} 条 → {findings_path}", file=sys.stderr)
    print(f"抽样 {len(picked)} 条 → {labels_path}", file=sys.stderr)
    print(f"  类别：{dict(by_cat)}", file=sys.stderr)
    print(f"  工具：{dict(by_tool)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
