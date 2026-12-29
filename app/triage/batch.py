"""按文件批处理：同一个文件的多条告警合并成一次请求。

为什么能省：
- system 提示词每次调用都要重发，几十条告警就是几十份 system；
- 同一个文件的多条告警通常共享大部分上下文，一次给出能避免重复。
代价：模型一次要输出多条判断，格式出错的概率更高（批次里任一条不合法就整体重试）。

输出格式：一个 JSON 对象，decisions 数组，每条带 index（与请求里的告警编号一致）。
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from pydantic import BaseModel, ValidationError

from app.triage.cache import ResponseCache
from app.triage.client import (
    LLMClient,
    TriageDecision,
    TriageFormatError,
    TriageResult,
)
from app.triage.context import DEFAULT_RADIUS, render_context
from app.triage.prompt import PROMPT_VERSION, SYSTEM_PROMPT

BATCH_SYSTEM_PROMPT = (
    SYSTEM_PROMPT
    + "\n\n这次输入包含同一个文件里的多条告警。请逐条独立判断，"
    "输出的 JSON 必须是 {\"decisions\": [...]}，每个元素除 verdict/kind/reason/fix "
    "外还必须有 index 字段（与输入里的「告警编号」一致）。"
)

BATCH_FORMAT = (
    "{\"decisions\": [{\"index\": 0, \"verdict\": \"真|假|不确定\", "
    "\"kind\": \"判错|无用|\", \"reason\": \"…\", \"fix\": \"…\"}]}"
)


class BatchItem(BaseModel):
    index: int
    verdict: str
    kind: str = ""
    reason: str
    fix: str = ""


class BatchResponse(BaseModel):
    decisions: list[BatchItem]


def build_batch_user_message(file: str, items: list[dict]) -> str:
    """items 里每项含 index / tool / rule / line / message / context。"""
    parts = [
        f"文件：{file}",
        f"下面有 {len(items)} 条告警，来自同一个文件，请逐条判断。",
        "输出只能是一个 JSON 对象，格式：",
        BATCH_FORMAT,
        "index 必须与下面的告警编号一致，每条告警都要有结论。",
        "",
    ]
    for item in items:
        parts += [
            f"【告警编号 {item['index']}】",
            f"行号：{item['line']}",
            f"工具/规则：{item['tool']} / {item['rule']}",
            f"告警信息：{item['message']}",
            "",
            item["context"],
            "",
        ]
    parts.append("请判断上面全部告警，只输出 JSON。")
    return "\n".join(parts)


def _strip_fence(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*", "", t)
        t = re.sub(r"\s*```$", "", t)
    return t


def parse_batch(text: str, expected: list[int]) -> dict[int, TriageDecision]:
    """解析批量输出，返回 {编号: TriageDecision}。缺编号或重复编号都抛错。"""
    data = json.loads(_strip_fence(text))
    parsed = BatchResponse.model_validate(data)
    out: dict[int, TriageDecision] = {}
    for item in parsed.decisions:
        if item.index in out:
            raise ValueError(f"编号 {item.index} 重复")
        out[item.index] = TriageDecision(
            verdict=item.verdict,
            kind=item.kind,
            reason=item.reason,
            fix=item.fix,
        )
    missing = set(expected) - set(out)
    extra = set(out) - set(expected)
    if missing:
        raise ValueError(f"缺少编号 {sorted(missing)} 的判断")
    if extra:
        raise ValueError(f"出现多余编号 {sorted(extra)}")
    return out


def triage_batch(  # noqa: PLR0913 —— 参数是可选旋钮，同 client.triage_one
    client: LLMClient,
    *,
    root: Path,
    file: str,
    alerts: list[dict],
    radius: int = DEFAULT_RADIUS,
    max_format_retries: int = 1,
    cache: ResponseCache | None = None,
) -> tuple[dict[int, TriageDecision], TriageResult]:
    """一次请求判断同一文件的多条告警。

    alerts 每项：index / tool / rule / line / message（index 是这次的批内编号）。
    返回 ({index: decision}, 共享的 TriageResult 元信息)。
    """
    items = []
    for a in alerts:
        context = render_context(
            root / file, int(a["line"]), radius=radius
        )
        items.append({**a, "context": context})
    user_msg = build_batch_user_message(file, items)
    expected = [a["index"] for a in alerts]
    messages = [
        {"role": "system", "content": BATCH_SYSTEM_PROMPT},
        {"role": "user", "content": user_msg},
    ]

    cache_key: str | None = None
    if cache is not None:
        cache_key = ResponseCache.make_key(
            model=client.model,
            prompt_version=PROMPT_VERSION + "+batch",
            system=BATCH_SYSTEM_PROMPT,
            user=user_msg,
        )
        cached = cache.get(cache_key)
        if cached is not None:
            decisions = {
                int(k): TriageDecision.model_validate(v)
                for k, v in cached["decisions"].items()
            }
            return decisions, TriageResult(
                decision=next(iter(decisions.values())),
                model=client.model,
                latency_s=0.0,
                prompt_tokens=0,
                completion_tokens=0,
                cache_hit=True,
            )

    total_latency = 0.0
    prompt_tokens = 0
    completion_tokens = 0
    last_err: Exception | None = None
    for _ in range(max_format_retries + 1):
        t0 = time.perf_counter()
        content, usage = client.chat(messages, max_tokens=4096)
        total_latency += time.perf_counter() - t0
        prompt_tokens += int(usage.get("prompt_tokens", 0))
        completion_tokens += int(usage.get("completion_tokens", 0))
        try:
            decisions = parse_batch(content, expected)
            if cache is not None and cache_key is not None:
                cache.set(
                    cache_key,
                    {
                        "decisions": {
                            str(k): d.model_dump() for k, d in decisions.items()
                        }
                    },
                )
            meta = TriageResult(
                decision=next(iter(decisions.values())),
                model=client.model,
                latency_s=total_latency,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
            )
            return decisions, meta
        except (json.JSONDecodeError, ValidationError, ValueError) as e:
            last_err = e
            messages = messages + [
                {"role": "assistant", "content": content},
                {
                    "role": "user",
                    "content": (
                        "你上一条回复不是符合要求的 JSON。请只输出 "
                        "{\"decisions\": [...]}，每个元素必须有 index 和 "
                        "verdict/kind/reason/fix，编号必须与输入一致且不重复。"
                    ),
                },
            ]
    raise TriageFormatError(f"批量输出 {max_format_retries + 1} 次都不合法：{last_err}")
