"""阶段 4 的试跑入口：对评测样本里的若干条告警跑 triage。

用法（在项目根目录）：
    python -m app.triage.run --indices 0,3,5,7,10        # 先试跑 5 条
    python -m app.triage.run --limit 120 --out eval/results.jsonl

指标口径：
- 期望值是 labels.csv 里的 label + note（真 / 假·判错 / 假·无用）。
- 命中 = verdict 相同；判「假」时还要求 kind 相同。
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from app.triage.client import LLMClient, TriageFormatError, triage_one
from app.triage.prompt import PROMPT_VERSION

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def read_labels(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def pick(rows: list[dict], indices: str | None, limit: int) -> list[tuple[int, dict]]:
    """--indices 优先，否则取前 limit 条。返回 (行号, 行)。"""
    if indices:
        nums = [int(x) for x in indices.split(",") if x.strip()]
        return [(i, rows[i]) for i in nums]
    return list(enumerate(rows[:limit]))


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


def process(client: LLMClient, idx: int, row: dict, trial: Trial) -> None:
    """跑一条样本，打印结果并记账。"""
    alert = {
        "file": row["file"],
        "tool": row["tool"],
        "rule": row["rule"],
        "line": row["line"],
        "message": row["message"],
    }
    print(f"\n样本 #{idx}  {row['tool']}/{row['rule']}  {row['file']}:{row['line']}")
    try:
        res = triage_one(client, root=trial.root, alert=alert, radius=trial.radius)
    except (TriageFormatError, RuntimeError, FileNotFoundError) as e:
        trial.failures += 1
        print(f"  失败：{e}")
        return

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
    print(f"  期望 {expected_text(label, note)}  模型 {got}  {flag}")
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
    if trial.results:
        lat = sorted(r["latency_s"] for r in trial.results)
        p50 = lat[len(lat) // 2]
        p95 = lat[min(len(lat) - 1, int(len(lat) * 0.95))]
        print(f"延迟：均值 {sum(lat) / len(lat):.2f}s，P50 {p50:.2f}s，P95 {p95:.2f}s")
        tp = sum(r["prompt_tokens"] for r in trial.results)
        cp = sum(r["completion_tokens"] for r in trial.results)
        print(f"token：输入 {tp}，输出 {cp}")


def write_jsonl(path: Path, results: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for r in results:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="对评测样本跑 LLM triage")
    parser.add_argument("--labels", default="eval/labels.csv")
    parser.add_argument("--corpus-root", default="eval/corpus/src",
                        help="labels.csv 的 file 列相对这个目录")
    parser.add_argument("--indices", help="按 labels.csv 的 0-based 行号挑，如 0,3,5")
    parser.add_argument("--limit", type=int, default=5,
                        help="不带 --indices 时取前 N 条")
    parser.add_argument("--out", help="把结果写成 JSONL（每行一条）")
    parser.add_argument("--model", default=None, help="默认读 .env 的 DEEPSEEK_MODEL")
    parser.add_argument("--radius", type=int, default=12)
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
    chosen = pick(rows, args.indices, args.limit)

    print(f"模型 {model} · prompt {PROMPT_VERSION} · 样本 {len(chosen)} 条")

    trial = Trial(root=Path(args.corpus_root), radius=args.radius)
    with LLMClient(api_key, base_url, model) as client:
        for idx, row in chosen:
            process(client, idx, row, trial)

    print_summary(trial)
    if args.out and trial.results:
        write_jsonl(Path(args.out), trial.results)
        print(f"\n已写入 {args.out}")
    return 0 if trial.failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
