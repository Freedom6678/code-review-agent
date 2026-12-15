"""算指标：把标注表变成能写进简历的数字。

用法：
    python -m eval.metrics

读 eval/labels.csv，输出：
    - 总体精确率
    - 每个工具各自的精确率（谁最爱喊狼来了）
    - 每个类别的精确率（安全类是不是真的更准）
    - 误报最多的规则码（下一步该优化谁）

精确率 = 真 / (真 + 假)。"不确定"单独统计，不计入分母 —— 
它代表"信息不够，判断不了"，把它算成假会低估工具，算成真会高估。
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

TRUE_LABELS = {"真", "对", "yes", "y", "1", "true", "t"}
FALSE_LABELS = {"假", "错", "no", "n", "0", "false", "f"}
UNCERTAIN_LABELS = {"不确定", "?", "", "skip"}


def read_labels(path: Path) -> list[dict]:
    # utf-8-sig：Excel 保存时会带 BOM，不处理的话第一列名会多一个隐形字符
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def normalize(label: str) -> str:
    v = (label or "").strip().lower()
    if v in TRUE_LABELS:
        return "true"
    if v in FALSE_LABELS:
        return "false"
    return "uncertain"


def precision(rows: list[dict]) -> tuple[int, int, int]:
    t = sum(1 for r in rows if r["_label"] == "true")
    f = sum(1 for r in rows if r["_label"] == "false")
    u = sum(1 for r in rows if r["_label"] == "uncertain")
    return t, f, u


def fmt_p(t: int, f: int) -> str:
    total = t + f
    if total == 0:
        return "—"
    return f"{t / total * 100:.1f}%"


def table(title: str, rows: list[dict], key: str) -> list[str]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[r[key]].append(r)

    out = [f"### {title}", "", "| | 标注数 | 真 | 假 | 不确定 | 有效告警率 |", "|---|---|---|---|---|---|"]
    for name in sorted(groups, key=lambda k: -len(groups[k])):
        g = groups[name]
        t, f, u = precision(g)
        out.append(f"| {name} | {len(g)} | {t} | {f} | {u} | {fmt_p(t, f)} |")
    out.append("")
    return out


def category_weights(corpus_path: Path) -> dict[str, float] | None:
    """全量告警里每个类别占多少。

    抽样是按类别分层的（安全抽得多、风格抽得少），所以朴素平均会高估。
    要还原成"这批告警整体有多少值得看"，必须按全量占比加权。
    """
    if not corpus_path.exists():
        return None
    counts: Counter[str] = Counter()
    for line in corpus_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        counts[json.loads(line).get("category", "unknown")] += 1
    total = sum(counts.values())
    if not total:
        return None
    return {k: v / total for k, v in counts.items()}


def weighted_rate(labeled: list[dict], weights: dict[str, float]) -> tuple[float, float] | None:
    """按类别占比加权后的有效告警率，返回 (值, 覆盖的权重)。"""
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in labeled:
        groups[r.get("category", "unknown")].append(r)

    num = 0.0
    covered = 0.0
    for cat, w in weights.items():
        g = groups.get(cat, [])
        t, f, _ = precision(g)
        if t + f == 0:
            continue
        num += w * (t / (t + f))
        covered += w
    if covered == 0:
        return None
    return num / covered, covered


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="根据标注表计算指标")
    parser.add_argument("--labels", default="eval/labels.csv")
    parser.add_argument("--corpus", default="eval/corpus/findings.jsonl",
                        help="全量告警文件，用来算各类别占比做加权")
    parser.add_argument("--out", help="把结果写成 markdown 文件")
    args = parser.parse_args(argv)

    path = Path(args.labels)
    if not path.exists():
        print(f"找不到标注表：{path}\n先跑 python -m eval.export", flush=True)
        return 2

    rows = read_labels(path)
    for r in rows:
        r["_label"] = normalize(r.get("label", ""))

    labeled = [r for r in rows if r["_label"] != "uncertain"]
    skipped = len(rows) - len(labeled)

    t, f, u = precision(rows)
    weights = category_weights(Path(args.corpus))
    result = weighted_rate(labeled, weights) if weights else None

    lines = [
        "# 评测结果",
        "",
        f"样本总数 {len(rows)} 条，其中已判定 {len(labeled)} 条，"
        f"无法判定 {skipped} 条（不计入分母）。",
        "",
    ]
    if result:
        value, covered = result
        lines += [
            f"**总体有效告警率（按类别分层加权）：{value * 100:.1f}%**"
            f"（覆盖 {covered * 100:.0f}% 的全量告警）",
            "",
            f"朴素平均 {fmt_p(t, f)} 不能直接用 —— 抽样按类别分层"
            "（安全抽得多、风格抽得少），直接平均会高估。",
            "",
        ]
    else:
        lines += [
            f"**总体有效告警率：{fmt_p(t, f)}**（{t} 条值得看 / {f} 条不该出现）",
            "",
        ]
    lines += table("按工具", labeled, "tool")
    lines += [
        "> 按工具的数字受分层抽样影响：bandit 的告警多在被多抽的安全类里，"
        "不能拿它直接横比谁更准。要比工具，得在**同一类别内**比。",
        "",
    ]
    lines += table("按类别", labeled, "category")

    # 误报最多的规则码：直接告诉下一步该优化什么
    false_rows = [r for r in labeled if r["_label"] == "false"]
    if false_rows:
        wrong = [r for r in false_rows if "判错" in (r.get("note") or "")]
        useless = [r for r in false_rows if "无用" in (r.get("note") or "")]
        unmarked = [r for r in false_rows
                    if "判错" not in (r.get("note") or "")
                    and "无用" not in (r.get("note") or "")]
        lines += [
            "### 「假」的构成",
            "",
            "这两类要用完全不同的手段修，别混在一起看。",
            "",
            "| 类型 | 条数 | 该靠什么修 |",
            "|---|---|---|",
            f"| 判错（工具理解错了） | {len(wrong)} | 更好的上下文与语义理解 |",
            f"| 无用（说对了但不值得改） | {len(useless)} | 规则与场景过滤 |",
            f"| 未标注原因 | {len(unmarked)} | — |",
            "",
        ]

        counter = Counter(f'{r["tool"]}/{r["rule"]}' for r in false_rows)
        lines += ["### 误报最多的规则", "", "| 规则 | 误报条数 |", "|---|---|"]
        for name, count in counter.most_common(10):
            lines.append(f"| {name} | {count} |")
        lines.append("")

    report = "\n".join(lines)
    print(report)

    if args.out:
        Path(args.out).write_text(report, encoding="utf-8")
        print(f"\n已写入 {args.out}", flush=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
