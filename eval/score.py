"""阶段 5 评分：把 triage 结果变成多维度指标。

用法（在项目根目录）：
    python -m eval.score --results eval/triage_120_v6_opt.jsonl
    python -m eval.score --results a.jsonl b.jsonl --names v6 D4

读 eval/labels.csv 与结果 JSONL，输出：
    - 真/假混淆矩阵、精确率、召回率、F1（带 Wilson 95% 置信区间）
    - 保留率（triage 后还剩多少条告警）、严格命中率（真假 + 判错/无用）
    - 有效告警率：triage 前 / triage 后（朴素 + 按类别加权）
    - 调用数、token、估算费用、延迟 P50/P95
    - 按类别 / 按工具的召回率

口径：
- 正类 =「真」；保留 = 模型判「真」；判「假」和「不确定」都算丢掉。
- 精确率 = 保留的里有多少真；召回率 = 真问题里有多少被保留。
- 「不确定」不算进混淆矩阵（和 metrics.py 一样不计入分母）。
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from eval.metrics import category_weights, normalize

Z = 1.96  # 95% 置信区间
PER_MILLION = 1_000_000
KEPT = "真"
UNCERTAIN = "不确定"


def wilson(k: int, n: int, z: float = Z) -> tuple[float, float]:
    """比例的 Wilson 置信区间。n=0 时返回 (0, 0)。"""
    if n == 0:
        return 0.0, 0.0
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, center - half), min(1.0, center + half)


def pct(k: int, n: int) -> str:
    return f"{k}/{n} = {k / n * 100:.1f}%" if n else "—"


def ci(k: int, n: int) -> str:
    lo, hi = wilson(k, n)
    return f"{lo * 100:.1f}%–{hi * 100:.1f}%"


def read_labels(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def read_jsonl(path: Path) -> list[dict]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


@dataclass
class Stats:
    total: int = 0
    scored: int = 0  # 标注为 真/假 的条数
    uncertain_expected: int = 0
    tp: int = 0
    fp: int = 0
    fn: int = 0
    tn: int = 0
    strict_hits: int = 0
    strict_total: int = 0
    kept: int = 0
    model_uncertain: int = 0
    calls: int = 0
    prefiltered: int = 0
    cache_hits: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latencies: list[float] = field(default_factory=list)
    by_category: dict[str, list[tuple[str, bool]]] = field(
        default_factory=lambda: defaultdict(list)
    )
    by_tool: dict[str, list[tuple[str, bool]]] = field(
        default_factory=lambda: defaultdict(list)
    )

    def add(self, row: dict, res: dict) -> None:
        self.total += 1
        expected = normalize(row.get("label", ""))
        note = (row.get("note") or "").strip()
        verdict = res.get("verdict", "")
        kind = res.get("kind", "")
        kept = verdict == KEPT
        self.kept += int(kept)
        self.model_uncertain += int(verdict == UNCERTAIN)

        self.prompt_tokens += int(res.get("prompt_tokens") or 0)
        self.completion_tokens += int(res.get("completion_tokens") or 0)
        prefiltered = bool(res.get("prefiltered"))
        cached = bool(res.get("cache_hit"))
        self.prefiltered += int(prefiltered)
        self.cache_hits += int(cached)
        llm_call = res.get("llm_call")
        if llm_call is None:
            llm_call = not prefiltered and not cached
        if llm_call:
            self.calls += 1
        lat = float(res.get("latency_s") or 0)
        if lat > 0:
            self.latencies.append(lat)

        if expected == "uncertain":
            self.uncertain_expected += 1
            return
        self.scored += 1
        truth = expected == "true"
        if truth and kept:
            self.tp += 1
        elif truth and not kept:
            self.fn += 1
        elif not truth and kept:
            self.fp += 1
        else:
            self.tn += 1

        if truth:
            strict = kept
        elif note in ("判错", "无用"):
            strict = verdict == "假" and kind == note
        else:
            strict = verdict == "假"
        self.strict_total += 1
        self.strict_hits += int(strict)
        cat = row.get("category", "unknown")
        self.by_category[cat].append((verdict, truth))
        self.by_tool[row.get("tool", "unknown")].append((verdict, truth))

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if (self.tp + self.fp) else 0.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if (self.tp + self.fn) else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if (p + r) else 0.0

    @property
    def keep_rate(self) -> float:
        return self.kept / self.total if self.total else 0.0

    def latency_stats(self) -> tuple[float, float, float] | None:
        if not self.latencies:
            return None
        lat = sorted(self.latencies)
        p50 = lat[len(lat) // 2]
        p95 = lat[min(len(lat) - 1, int(len(lat) * 0.95))]
        return sum(lat) / len(lat), p50, p95

    def weighted_before(self, weights: dict[str, float]) -> tuple[float, float] | None:
        """triage 前的加权有效告警率：真 / (真+假)，按全量类别占比加权。"""
        num = 0.0
        covered = 0.0
        for cat, w in weights.items():
            items = self.by_category.get(cat, [])
            if not items:
                continue
            num += w * (sum(1 for _, truth in items if truth) / len(items))
            covered += w
        return (num / covered, covered) if covered else None

    def weighted_after(self, weights: dict[str, float]) -> tuple[float, float] | None:
        """triage 后的加权有效告警率：保留的里真占多少，按全量类别占比加权。"""
        num = 0.0
        covered = 0.0
        for cat, w in weights.items():
            items = self.by_category.get(cat, [])
            kept = [(v, truth) for v, truth in items if v == KEPT]
            if not kept:
                continue
            num += w * (sum(1 for _, truth in kept if truth) / len(kept))
            covered += w
        return (num / covered, covered) if covered else None


def score_run(results: list[dict], labels: list[dict]) -> Stats:
    by_id = {r["id"]: r for r in labels}
    st = Stats()
    for res in results:
        row = by_id.get(res.get("id"))
        if row is None:
            idx = res.get("index")
            ok = isinstance(idx, int) and 0 <= idx < len(labels)
            row = labels[idx] if ok else None
        if row is None:
            continue
        st.add(row, res)
    return st


def format_one(name: str, st: Stats, weights: dict[str, float] | None,
               price_in: float, price_out: float) -> list[str]:
    lines = [f"## {name}", ""]
    if st.scored == 0:
        lines += ["没有可比较的标注样本。", ""]
        return lines

    cost = (
        st.prompt_tokens * price_in + st.completion_tokens * price_out
    ) / PER_MILLION
    lines += [
        "| 指标 | 值 |",
        "|---|---|",
        f"| 样本 | {st.total} 条（可判定 {st.scored}，期望不确定 "
        f"{st.uncertain_expected}） |",
        f"| 混淆矩阵 TP / FP / FN / TN | {st.tp} / {st.fp} / {st.fn} / {st.tn} |",
        f"| 精确率（保留里真占比） | {pct(st.tp, st.tp + st.fp)}"
        f"（95% CI {ci(st.tp, st.tp + st.fp)}） |",
        f"| 召回率（真问题保留率） | {pct(st.tp, st.tp + st.fn)}"
        f"（95% CI {ci(st.tp, st.tp + st.fn)}） |",
        f"| F1 | {st.f1:.3f} |",
        f"| 保留率（triage 后剩余告警） | {pct(st.kept, st.total)} |",
        f"| 严格命中（真假 + 判错/无用） | "
        f"{pct(st.strict_hits, st.strict_total)} |",
        f"| 模型判「不确定」 | {st.model_uncertain} 条 |",
        f"| LLM 请求条数 | {st.calls}（预过滤 {st.prefiltered}，"
        f"缓存命中 {st.cache_hits}） |",
        f"| token | 输入 {st.prompt_tokens}，输出 {st.completion_tokens} |",
    ]
    if price_in or price_out:
        lines.append(f"| 估算费用 | ¥{cost:.4f} |")
    lat = st.latency_stats()
    if lat:
        lines.append(
            f"| 延迟 | 均值 {lat[0]:.2f}s，P50 {lat[1]:.2f}s，P95 {lat[2]:.2f}s |"
        )
    lines.append("")

    if weights:
        before = st.weighted_before(weights)
        after = st.weighted_after(weights)
        if before and after:
            naive_before = (st.tp + st.fn) / st.scored * 100
            lines += [
                "### 有效告警率",
                "",
                "| 口径 | triage 前 | triage 后 |",
                "|---|---|---|",
                f"| 按类别加权 | {before[0] * 100:.1f}% | {after[0] * 100:.1f}% |",
                f"| 朴素平均 | {naive_before:.1f}% | {st.precision * 100:.1f}% |",
                "",
            ]

    lines += [
        "### 按类别召回",
        "",
        "| 类别 | 真问题 | 保留的真问题 | 召回率 | 保留率 |",
        "|---|---|---|---|---|",
    ]
    for cat, items in sorted(st.by_category.items(), key=lambda kv: -len(kv[1])):
        t = sum(1 for _, truth in items if truth)
        kept_true = sum(1 for v, truth in items if v == KEPT and truth)
        kept_any = sum(1 for v, _ in items if v == KEPT)
        lines.append(
            f"| {cat} | {t} | {kept_true} | {pct(kept_true, t)} | "
            f"{pct(kept_any, len(items))} |"
        )
    lines.append("")

    lines += [
        "### 按工具召回",
        "",
        "| 工具 | 真问题 | 保留的真问题 | 召回率 |",
        "|---|---|---|---|",
    ]
    for tool, items in sorted(st.by_tool.items(), key=lambda kv: -len(kv[1])):
        t = sum(1 for _, truth in items if truth)
        kept_true = sum(1 for v, truth in items if v == KEPT and truth)
        lines.append(f"| {tool} | {t} | {kept_true} | {pct(kept_true, t)} |")
    lines.append("")
    return lines


def summary_table(stats_list: list[tuple[str, Stats]]) -> list[str]:
    lines = [
        "## 消融对照",
        "",
        "| 方案 | 请求数 | 输入 | 输出 | 保留率 | 精确率 | 召回率 | F1 | 严格命中 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, st in stats_list:
        strict = pct(st.strict_hits, st.strict_total)
        lines.append(
            f"| {name} | {st.calls} | {st.prompt_tokens} | {st.completion_tokens} | "
            f"{st.keep_rate * 100:.1f}% | {st.precision * 100:.1f}% | "
            f"{st.recall * 100:.1f}% | {st.f1:.3f} | {strict} |"
        )
    lines.append("")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="阶段 5：多维度评 triage 结果")
    parser.add_argument("--labels", default="eval/labels.csv")
    parser.add_argument("--corpus", default="eval/corpus/findings.jsonl")
    parser.add_argument("--results", nargs="+", required=True)
    parser.add_argument("--names", nargs="+",
                        help="与 --results 一一对应，默认用文件名")
    parser.add_argument("--price-in", type=float, default=0.0)
    parser.add_argument("--price-out", type=float, default=0.0)
    parser.add_argument("--out", help="把结果写成 markdown 文件")
    args = parser.parse_args(argv)

    labels = read_labels(Path(args.labels))
    names = args.names or [Path(p).stem for p in args.results]
    if len(names) != len(args.results):
        parser.error("--names 的数量要和 --results 一致")
    weights = category_weights(Path(args.corpus))

    stats_list: list[tuple[str, Stats]] = []
    for name, path in zip(names, args.results, strict=True):
        st = score_run(read_jsonl(Path(path)), labels)
        stats_list.append((name, st))

    lines = ["# 阶段 5 评分结果", ""]
    if len(stats_list) > 1:
        lines += summary_table(stats_list)
    for name, st in stats_list:
        lines += format_one(name, st, weights, args.price_in, args.price_out)

    report = "\n".join(lines)
    print(report)
    if args.out:
        Path(args.out).write_text(report, encoding="utf-8")
        print(f"\n已写入 {args.out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
