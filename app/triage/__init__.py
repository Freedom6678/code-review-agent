"""阶段 4：用 LLM 对告警做 triage（判真假 + 理由 + 修复建议）。"""

from app.triage.client import (
    LLMClient,
    TriageDecision,
    TriageFormatError,
    TriageResult,
    parse_decision,
    triage_one,
)
from app.triage.context import render_context
from app.triage.prompt import PROMPT_VERSION, SYSTEM_PROMPT, build_user_message

__all__ = [
    "LLMClient",
    "PROMPT_VERSION",
    "SYSTEM_PROMPT",
    "TriageDecision",
    "TriageFormatError",
    "TriageResult",
    "build_user_message",
    "parse_decision",
    "render_context",
    "triage_one",
]
