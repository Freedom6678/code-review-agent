"""规则预过滤：命中这些规则的告警不调 LLM，直接按「假·无用」过滤掉。

名单来源：阶段 3 的 120 条基线里，这些规则 100% 被标成「假·无用」，
合计 46/120 条（38.3%）。直接跳过能把 LLM 调用量降掉约四成。

⚠️ 这份名单是从同一份 120 条样本上统计出来的，是经验策略不是先验知识。
换仓库、换语言要重新测；所以 CLI 保留 --no-prefilter 用来关掉它做对比。
"""

from __future__ import annotations

from app.triage.client import TriageDecision

DEFAULT_SKIP_RULES: frozenset[tuple[str, str]] = frozenset(
    {
        ("pylint", "C0114"),  # 1/1 缺模块 docstring
        ("pylint", "C0116"),  # 8/8 缺函数 docstring
        ("pylint", "C0103"),  # 2/2 命名风格
        ("pylint", "W0621"),  # 6/6 遮蔽外层名字
        ("pylint", "R0913"),  # 4/4 参数太多
        ("pylint", "R0902"),  # 1/1 实例属性太多
        ("pylint", "R1735"),  # 1/1 dict() 等价改写
        ("pylint", "R0801"),  # 1/1 重复代码块
        ("pylint", "W1515"),  # 1/1 调试断点（有条件守卫）
        ("pylint", "W1514"),  # 1/1 open 未指定 encoding
        ("ruff", "E501"),  # 5/5 行长
        ("ruff", "PLR0912"),  # 3/3 分支太多
        ("ruff", "PLR0913"),  # 4/4 参数太多
        ("ruff", "PLR0917"),  # 1/1 位置参数太多
        ("ruff", "PLW2901"),  # 3/3 循环变量被覆盖
        ("ruff", "C901"),  # 2/2 圈复杂度
        ("ruff", "SIM105"),  # 1/1 try/except/pass 等价改写
        ("ruff", "PLC0207"),  # 1/1 split 未指定 maxsplit
    }
)


def should_prefilter(tool: str, rule: str) -> bool:
    return (tool, rule) in DEFAULT_SKIP_RULES


def prefilter_reason(tool: str, rule: str) -> str:
    return (
        f"规则预过滤：{tool}/{rule} 在基线的 120 条样本里全部是「假·无用」，"
        "没有值得开发者花时间的告警，跳过 LLM。"
    )


def make_prefilter_decision(tool: str, rule: str) -> TriageDecision:
    return TriageDecision(
        verdict="假",
        kind="无用",
        reason=prefilter_reason(tool, rule),
        fix="",
    )
