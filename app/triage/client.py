"""调用 DeepSeek（OpenAI 兼容 /chat/completions）做 triage。

为什么用 httpx 直接发请求而不是 OpenAI SDK：
- 这个项目只用到 /chat/completions 一个接口，为它装一个 SDK 不划算；
- httpx 本来就是项目依赖（测试和工具都在用），少一个依赖少一层版本风险。
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, ValidationError, model_validator

from app.triage.cache import ResponseCache
from app.triage.context import DEFAULT_RADIUS, render_context
from app.triage.prompt import PROMPT_VERSION, SYSTEM_PROMPT, build_user_message


class TriageFormatError(RuntimeError):
    """模型输出不是合法 JSON，或不符合约定结构。"""


class BudgetExceeded(RuntimeError):
    """已用完 --max-calls 的调用额度。"""


class CallBudget:
    """线程安全的调用计数器：每发一次 HTTP 请求就消耗一次额度。"""

    def __init__(self, max_calls: int | None = None) -> None:
        self.max_calls = max_calls
        self.used = 0
        self._lock = threading.Lock()

    def consume(self) -> bool:
        with self._lock:
            if self.max_calls is not None and self.used >= self.max_calls:
                return False
            self.used += 1
            return True


class TriageDecision(BaseModel):
    verdict: Literal["真", "假", "不确定"]
    kind: Literal["判错", "无用", ""] = ""
    reason: str
    fix: str = ""

    @model_validator(mode="after")
    def _check(self) -> TriageDecision:
        self.reason = self.reason.strip()
        self.fix = self.fix.strip()
        if self.verdict == "假":
            if self.kind not in ("判错", "无用"):
                raise ValueError("verdict=假 时 kind 必须是「判错」或「无用」")
        else:
            # 真/不确定 不应该带 kind，模型偶尔会乱填，这里清掉
            self.kind = ""
        return self


def parse_decision(text: str) -> TriageDecision:
    """把模型输出解析成 TriageDecision。容忍 ```json 代码块包裹。"""
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*", "", t)
        t = re.sub(r"\s*```$", "", t)
    return TriageDecision.model_validate(json.loads(t))


@dataclass
class TriageResult:
    decision: TriageDecision
    model: str
    latency_s: float
    prompt_tokens: int
    completion_tokens: int
    cache_hit: bool = False


class LLMClient:
    """一个只做一件事的客户端：发 chat 请求，返回 (content, usage)。"""

    def __init__(  # noqa: PLR0913 —— 这几个参数都是可选旋钮，没必要拆配置类
        self,
        api_key: str,
        base_url: str,
        model: str,
        *,
        timeout: float = 60.0,
        max_retries: int = 2,
        budget: CallBudget | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("缺少 DEEPSEEK_API_KEY：在项目根目录的 .env 里配置")
        self.model = model
        self.timeout = timeout
        self.max_retries = max_retries
        self.budget = budget
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> LLMClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def chat(
        self,
        messages: list[dict],
        *,
        temperature: float = 0.0,
        max_tokens: int = 2048,
    ) -> tuple[str, dict]:
        """发一次请求。429/5xx/网络错误按指数退避重试，其他 4xx 直接抛。"""
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        last: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                if self.budget is not None and not self.budget.consume():
                    raise BudgetExceeded(
                        f"已用完调用额度（--max-calls {self.budget.max_calls}）"
                    )
                resp = self._http.post("/chat/completions", json=payload)
                if (resp.status_code == httpx.codes.TOO_MANY_REQUESTS
                        or resp.status_code >= httpx.codes.INTERNAL_SERVER_ERROR):
                    raise httpx.HTTPStatusError(
                        f"HTTP {resp.status_code}: {resp.text[:200]}",
                        request=resp.request,
                        response=resp,
                    )
                resp.raise_for_status()
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
                return content, data.get("usage", {})
            except httpx.HTTPStatusError as e:
                last = e
                code = e.response.status_code
                if (code != httpx.codes.TOO_MANY_REQUESTS
                        and code < httpx.codes.INTERNAL_SERVER_ERROR):
                    raise
                time.sleep(0.5 * (2**attempt))
            except httpx.TransportError as e:
                last = e
                time.sleep(0.5 * (2**attempt))
        raise RuntimeError(
            f"调用 DeepSeek 失败（已重试 {self.max_retries} 次）：{last}"
        )


def triage_one(  # noqa: PLR0913 —— 同上，参数是可选旋钮
    client: LLMClient,
    *,
    root: Path,
    alert: dict,
    radius: int = DEFAULT_RADIUS,
    max_format_retries: int = 1,
    cache: ResponseCache | None = None,
) -> TriageResult:
    """对一条告警跑一次 triage。

    alert 需要字段：file / tool / rule / line / message。
    模型输出格式不合法时，把它的错误输出作为 assistant 消息追加回去，
    让它再答一次（最多 max_format_retries 次）。
    传了 cache 时：先查缓存，命中直接返回，不发请求也不计 token。
    """
    context = render_context(root / alert["file"], int(alert["line"]), radius=radius)
    user_msg = build_user_message(alert, context=context)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_msg},
    ]

    cache_key: str | None = None
    if cache is not None:
        cache_key = ResponseCache.make_key(
            model=client.model,
            prompt_version=PROMPT_VERSION,
            system=SYSTEM_PROMPT,
            user=user_msg,
        )
        cached = cache.get(cache_key)
        if cached is not None:
            return TriageResult(
                decision=TriageDecision.model_validate(cached),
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
        content, usage = client.chat(messages)
        total_latency += time.perf_counter() - t0
        prompt_tokens += int(usage.get("prompt_tokens", 0))
        completion_tokens += int(usage.get("completion_tokens", 0))
        try:
            decision = parse_decision(content)
            if cache is not None and cache_key is not None:
                cache.set(cache_key, decision.model_dump())
            return TriageResult(
                decision=decision,
                model=client.model,
                latency_s=total_latency,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
            )
        except (json.JSONDecodeError, ValidationError) as e:
            last_err = e
            messages = messages + [
                {"role": "assistant", "content": content},
                {
                    "role": "user",
                    "content": (
                        "你上一条回复不是符合要求的 JSON。请只输出 JSON 对象，"
                        "字段为 verdict/kind/reason/fix，verdict 只能是 真/假/不确定，"
                        "kind 只能是 判错/无用/（空）。"
                    ),
                },
            ]

    raise TriageFormatError(f"模型 {max_format_retries + 1} 次输出都不合法：{last_err}")
