"""阶段 4 的试跑入口：对评测样本里的若干条告警跑 triage。

用法（在项目根目录）：
    python -m app.triage.run --indices 0,3,5,7,10        # 先试跑 5 条
    python -m app.triage.run --limit 120 --out eval/results.jsonl
    python -m app.triage.run --no-cache --workers 4       # D4 工程化参数

指标口径：
- 期望值是 labels.csv 里的 label + note（真 / 假·判错 / 假·无用）。
- 命中 = verdict 相同；判「假」时还要求 kind 相同。

D4 工程化（2026-12-28）：
- 规则预过滤：命中 prefilter.py 名单的告警不调 LLM，按 假·无用 记；
- 本地缓存：同 (模型, prompt 版本, 消息) 复用上次结果；
- 并发：--workers 个线程同时请求（默认 4）；
- 预算：--max-calls 限制本轮最多发多少次 HTTP 请求。
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from app.triage.batch import triage_batch
from app.triage.cache import ResponseCache
from app.triage.client import (
    CallBudget,
    LLMClient,
    TriageResult,
    triage_one,
)
from app.triage.prefilter import make_prefilter_decision, should_prefilter
from app.triage.prompt import PROMPT_VERSION

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def read_labels(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def load_heldout(path: Path) -> set[int]:
    """读 eval/heldout.txt：每行一个 0-based 行号，支持逗号/空格分隔与 # 注释。"""
    nums: set[int] = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        text = raw.strip()
        if not text or text.startswith("#"):
            continue
        nums.update(int(x) for x in text.replace(",", " ").split())
    return nums


def pick(
    rows: list[dict],
    indices: str | None,
    limit: int,
    split: str = "all",
    heldout: frozenset[int] = frozenset(),
) -> list[tuple[int, dict]]:
    """--split 过滤后，--indices 优先，否则取前 limit 条。返回 (行号, 行)。"""
    if split == "all":
        allowed = list(range(len(rows)))
    elif split == "heldout":
        allowed = [i for i in range(len(rows)) if i in heldout]
    else:
        allowed = [i for i in range(len(rows)) if i not in heldout]
    allowed_set = set(allowed)
    if indices:
        nums = [int(x) for x in indices.split(",") if x.strip()]
        return [(i, rows[i]) for i in nums if i in allowed_set]
    return [(i, rows[i]) for i in allowed[:limit]]


def matches(decision, label: str, note: str) -> bool | None:
    """期望标注为 真/假 时返回是否命中；样本没标或标了不确定返回 None。"""
    label = (label or "").strip()
    note = (note or "").strip()
    if label not in ("真", "假"):
        return None
    if decision.verdict != label:
        return False
    if label == "假" and note in ("判错", "无用"):
        return decision.kind == note
    return True


def expected_text(label: str, note: str) -> str:
    label = (label or "").strip() or "未标注"
    note = (note or "").strip()
    return f"{label}/{note}" if note else label


def effective_rate(pairs: list[tuple[str, str]]) -> float | None:
    """有效告警率 = 真 / (真 + 假)，只看真和假。"""
    t = sum(1 for v, _ in pairs if v == "真")
    f = sum(1 for v, _ in pairs if v == "假")
    if t + f == 0:
        return None
    return t / (t + f)


@dataclass
class Trial:
    root: Path
    radius: int = 12
    results: list[dict] = field(default_factory=list)
    expected: list[tuple[str, str]] = field(default_factory=list)
    model: list[tuple[str, str]] = field(default_factory=list)
    hits: int = 0
    verdict_hits: int = 0
    comparable: int = 0
    failures: int = 0
    prefiltered: int = 0
    cache_hits: int = 0
    calls: int = 0
    workers: int = 1
    wall_s: float = 0.0
    price_in: float = 0.0
    price_out: float = 0.0


@dataclass
class Outcome:
    idx: int
    row: dict
    res: TriageResult | None = None
    prefiltered: bool = False
    error: str | None = None
    batch_size: int = 1
    call_owner: bool = True


@dataclass
class Runner:
    client: LLMClient
    root: Path
    radius: int = 12
    cache: ResponseCache | None = None
    use_prefilter: bool = True

    def run(self, idx: int, row: dict) -> Outcome:
        alert = {
            "file": row["file"],
            "tool": row["tool"],
            "rule": row["rule"],
            "line": row["line"],
            "message": row["message"],
        }
        try:
            if self.use_prefilter and should_prefilter(row["tool"], row["rule"]):
                res = TriageResult(
                    decision=make_prefilter_decision(row["tool"], row["rule"]),
                    model="prefilter",
                    latency_s=0.0,
                    prompt_tokens=0,
                    completion_tokens=0,
                )
                return Outcome(idx=idx, row=row, res=res, prefiltered=True)
            res = triage_one(
                self.client,
                root=self.root,
                alert=alert,
                radius=self.radius,
                cache=self.cache,
            )
            return Outcome(idx=idx, row=row, res=res)
        except (RuntimeError, FileNotFoundError) as e:
            return Outcome(idx=idx, row=row, error=str(e))


def report(outcome: Outcome, trial: Trial) -> None:
    """打印一条结果并记账。"""
    idx, row = outcome.idx, outcome.row
    print(f"\n样本 #{idx}  {row['tool']}/{row['rule']}  {row['file']}:{row['line']}")
    if outcome.error or outcome.res is None:
        trial.failures += 1
        print(f"  失败：{outcome.error or '未知错误'}")
        return

    res = outcome.res
    d = res.decision
    label, note = row.get("label", ""), row.get("note", "")
    got = d.verdict + (f"/{d.kind}" if d.verdict == "假" else "")
    m = matches(d, label, note)
    if m is None:
        flag = "—"
    else:
        trial.comparable += 1
        flag = "✓" if m else "✗"
        trial.hits += int(m)
        trial.verdict_hits += int(d.verdict == label.strip())
    tag = ""
    if outcome.prefiltered:
        trial.prefiltered += 1
        tag = "  [预过滤，未调 LLM]"
    elif res.cache_hit:
        trial.cache_hits += 1
        tag = "  [缓存命中]"
    elif outcome.batch_size > 1 and not outcome.call_owner:
        tag = f"  [同批 {outcome.batch_size} 条中的一条]"
    print(f"  期望 {expected_text(label, note)}  模型 {got}  {flag}{tag}")
    print(f"  理由：{d.reason}")
    if d.fix:
        print(f"  修复：{d.fix}")
    print(
        f"  {res.latency_s:.2f}s  "
        f"输入 {res.prompt_tokens}  输出 {res.completion_tokens}"
    )

    trial.expected.append((label.strip(), note.strip()))
    trial.model.append((d.verdict, d.kind))
    trial.results.append(
        {
            "id": row["id"],
            "index": idx,
            "tool": row["tool"],
            "rule": row["rule"],
            "file": row["file"],
            "line": int(row["line"]),
            "verdict": d.verdict,
            "kind": d.kind,
            "reason": d.reason,
            "fix": d.fix,
            "model": res.model,
            "prompt_version": PROMPT_VERSION,
            "latency_s": round(res.latency_s, 2),
            "prompt_tokens": res.prompt_tokens,
            "completion_tokens": res.completion_tokens,
            "prefiltered": outcome.prefiltered,
            "cache_hit": res.cache_hit,
            "batch_size": outcome.batch_size,
            "llm_call": (
                not outcome.prefiltered and not res.cache_hit and outcome.call_owner
            ),
        }
    )


def print_summary(trial: Trial) -> None:
    print("\n=== 汇总 ===")
    if trial.comparable:
        rate = trial.hits / trial.comparable * 100
        vrate = trial.verdict_hits / trial.comparable * 100
        print(
            f"完整命中（真假 + 原因）：{trial.hits}/{trial.comparable}"
            f"（{rate:.1f}%）"
        )
        print(f"仅真假命中：{trial.verdict_hits}/{trial.comparable}（{vrate:.1f}%）")
    else:
        print("没有可比较的标注样本。")
    exp_rate = effective_rate(trial.expected)
    mod_rate = effective_rate(trial.model)
    if exp_rate is not None and mod_rate is not None:
        print(f"有效告警率（期望标注）：{exp_rate * 100:.1f}%")
        print(f"有效告警率（triage 后）：{mod_rate * 100:.1f}%")
    if trial.failures:
        print(f"失败 {trial.failures} 条")
    print(
        f"LLM 调用 {trial.calls} 次（并发 {trial.workers}）· "
        f"预过滤 {trial.prefiltered} 条 · 缓存命中 {trial.cache_hits} 条"
    )
    if trial.wall_s:
        print(f"总耗时 {trial.wall_s:.2f}s")

    live = [r for r in trial.results if r["latency_s"] > 0]
    if live:
        lat = sorted(r["latency_s"] for r in live)
        p50 = lat[len(lat) // 2]
        p95 = lat[min(len(lat) - 1, int(len(lat) * 0.95))]
        mean = sum(lat) / len(lat)
        print(
            f"延迟（仅未命中缓存的调用）：均值 {mean:.2f}s，"
            f"P50 {p50:.2f}s，P95 {p95:.2f}s"
        )
    tp = sum(r["prompt_tokens"] for r in trial.results)
    cp = sum(r["completion_tokens"] for r in trial.results)
    if tp or cp:
        print(f"token：输入 {tp}，输出 {cp}")
    if trial.price_in or trial.price_out:
        cost = (tp * trial.price_in + cp * trial.price_out) / 1_000_000
        print(f"估算费用：¥{cost:.4f}")


def write_jsonl(path: Path, results: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for r in results:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def run_batch(
    runner: Runner,
    chosen: list[tuple[int, dict]],
    workers: int,
) -> list[Outcome]:
    """按文件分组建批：一个文件一次请求，返回按原顺序排列的 Outcome。"""
    by_idx: dict[int, Outcome] = {}
    groups: dict[str, list[tuple[int, dict]]] = defaultdict(list)
    for idx, row in chosen:
        if runner.use_prefilter and should_prefilter(row["tool"], row["rule"]):
            res = TriageResult(
                decision=make_prefilter_decision(row["tool"], row["rule"]),
                model="prefilter",
                latency_s=0.0,
                prompt_tokens=0,
                completion_tokens=0,
            )
            by_idx[idx] = Outcome(idx=idx, row=row, res=res, prefiltered=True)
        else:
            groups[row["file"]].append((idx, row))

    def run_group(file: str, members: list[tuple[int, dict]]) -> list[Outcome]:
        alerts = [
            {
                "index": pos,
                "tool": row["tool"],
                "rule": row["rule"],
                "line": row["line"],
                "message": row["message"],
            }
            for pos, (_, row) in enumerate(members)
        ]
        size = len(members)
        try:
            decisions, meta = triage_batch(
                runner.client,
                root=runner.root,
                file=file,
                alerts=alerts,
                radius=runner.radius,
                cache=runner.cache,
            )
        except (RuntimeError, FileNotFoundError) as e:
            return [
                Outcome(idx=idx, row=row, error=str(e), batch_size=size)
                for idx, row in members
            ]
        out: list[Outcome] = []
        for pos, (idx, row) in enumerate(members):
            owner = pos == 0
            res = TriageResult(
                decision=decisions[pos],
                model=meta.model,
                latency_s=meta.latency_s if owner else 0.0,
                prompt_tokens=meta.prompt_tokens if owner else 0,
                completion_tokens=meta.completion_tokens if owner else 0,
                cache_hit=meta.cache_hit,
            )
            out.append(
                Outcome(
                    idx=idx, row=row, res=res,
                    batch_size=size, call_owner=owner,
                )
            )
        return out

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(run_group, f, ms) for f, ms in groups.items()
        ]
        for fut in futures:
            for o in fut.result():
                by_idx[o.idx] = o
    return [by_idx[idx] for idx, _ in chosen]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="对评测样本跑 LLM triage")
    parser.add_argument("--labels", default="eval/labels.csv")
    parser.add_argument(
        "--corpus-root",
        default="eval/corpus/src",
        help="labels.csv 的 file 列相对这个目录",
    )
    parser.add_argument("--indices", help="按 labels.csv 的 0-based 行号挑，如 0,3,5")
    parser.add_argument(
        "--limit", type=int, default=5, help="不带 --indices 时取前 N 条"
    )
    parser.add_argument("--out", help="把结果写成 JSONL（每行一条）")
    parser.add_argument("--model", default=None, help="默认读 .env 的 DEEPSEEK_MODEL")
    parser.add_argument("--radius", type=int, default=12)
    parser.add_argument("--workers", type=int, default=4, help="并发请求数")
    parser.add_argument(
        "--max-calls",
        type=int,
        default=None,
        help="本轮最多发多少次 HTTP 请求（预算上限）",
    )
    parser.add_argument("--no-cache", action="store_true", help="关闭本地结果缓存")
    parser.add_argument("--cache-path", default=".cache/triage_cache.json")
    parser.add_argument(
        "--no-prefilter",
        action="store_true",
        help="关闭规则预过滤，全部都调 LLM",
    )
    parser.add_argument(
        "--batch-by-file",
        action="store_true",
        help="同一个文件的多条告警合并成一次请求（按文件批处理）",
    )
    parser.add_argument(
        "--split",
        choices=("all", "dev", "heldout"),
        default="all",
        help="dev=排除 heldout，heldout=只看 heldout",
    )
    parser.add_argument("--heldout", default="eval/heldout.txt")
    parser.add_argument(
        "--price-in",
        type=float,
        default=0.0,
        help="输入 token 单价（元/百万 token），用于估算费用",
    )
    parser.add_argument(
        "--price-out",
        type=float,
        default=0.0,
        help="输出 token 单价（元/百万 token），用于估算费用",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")

    args = build_parser().parse_args(argv)
    load_dotenv(PROJECT_ROOT / ".env")
    api_key = os.environ.get("DEEPSEEK_API_KEY", "")
    base_url = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    model = args.model or os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")

    labels_path = Path(args.labels)
    if not labels_path.exists():
        print(f"找不到标注表：{labels_path}", file=sys.stderr)
        return 2
    rows = read_labels(labels_path)

    heldout: set[int] = set()
    if args.split != "all":
        heldout_path = Path(args.heldout)
        if not heldout_path.exists():
            print(f"找不到 heldout 文件：{heldout_path}", file=sys.stderr)
            return 2
        heldout = load_heldout(heldout_path)

    chosen = pick(rows, args.indices, args.limit, args.split, heldout)
    if not chosen:
        print(f"--split {args.split} 下没有可跑的样本", file=sys.stderr)
        return 2

    print(f"模型 {model} · prompt {PROMPT_VERSION} · 样本 {len(chosen)} 条")
    cache = None if args.no_cache else ResponseCache(Path(args.cache_path))
    budget = CallBudget(args.max_calls)
    trial = Trial(
        root=Path(args.corpus_root),
        radius=args.radius,
        workers=args.workers,
        price_in=args.price_in,
        price_out=args.price_out,
    )

    t0 = time.perf_counter()
    with LLMClient(api_key, base_url, model, budget=budget) as client:
        runner = Runner(
            client=client,
            root=trial.root,
            radius=trial.radius,
            cache=cache,
            use_prefilter=not args.no_prefilter,
        )
        if args.batch_by_file:
            for outcome in run_batch(runner, chosen, args.workers):
                report(outcome, trial)
        else:
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                futures = [pool.submit(runner.run, idx, row) for idx, row in chosen]
                for fut in futures:
                    report(fut.result(), trial)
    trial.wall_s = time.perf_counter() - t0
    trial.calls = budget.used

    print_summary(trial)
    if args.out and trial.results:
        write_jsonl(Path(args.out), trial.results)
        print(f"\n已写入 {args.out}")
    return 0 if trial.failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
