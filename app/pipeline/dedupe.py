"""去重与聚类。

两层：

1. **完全重复**：同一工具同一文件同一行同一规则码 —— 理论上不该有，
   但工具的行为不总是可预期，防御性地处理掉。

2. **跨工具重复**：不同工具对同一行代码报了"同一件事"。
   比如硬编码密码，ruff 报 S105、bandit 报 B105。
   这类必须合并，否则 LLM 会看到两条一样的告警，既浪费 token
   又会让报告里出现重复条目。

跨工具识别靠一张"等价族"映射表。它不可能穷尽，但覆盖高频的那几个
就够了 —— 剩下的交给阶段的 LLM 判断。
"""

from __future__ import annotations

from app.models import Finding

# 规则码 → 语义族。同一个族、同一行的告警合并成一条。
_RULE_FAMILIES: dict[str, str] = {
    "S105": "hardcoded-password",
    "S106": "hardcoded-password",
    "S107": "hardcoded-password",
    "B105": "hardcoded-password",
    "B106": "hardcoded-password",
    "B107": "hardcoded-password",
    "S602": "shell-injection",
    "S604": "shell-injection",
    "B602": "shell-injection",
    "B604": "shell-injection",
    "S603": "subprocess-untrusted",
    "B603": "subprocess-untrusted",
    "S404": "subprocess-import",
    "B404": "subprocess-import",
    # semgrep 的 check_id 末段
    "subprocess-shell-true": "shell-injection",
    "avoid-python-shell-true": "shell-injection",
    "hardcoded-password": "hardcoded-password",
    "E722": "bare-except",
    "S110": "try-except-pass",
    "B110": "try-except-pass",
    "F821": "undefined-name",
    "E0602": "undefined-name",
    # 下面这几组是最常见的「不同工具、同一行、说同一件事」
    "E501": "line-too-long",
    "C0301": "line-too-long",
    "B006": "mutable-default",
    "W0102": "mutable-default",
    "S101": "assert-used",
    "B101": "assert-used",
    "F401": "unused-import",
    "W0611": "unused-import",
    "F841": "unused-variable",
    "W0612": "unused-variable",
    "W0613": "unused-argument",
    "SIM115": "context-manager",
    "R1732": "context-manager",
    "PLC0415": "import-outside-toplevel",
    "C0415": "import-outside-toplevel",
    "PLW1510": "subprocess-check",
    "W1510": "subprocess-check",
    "SIM105": "try-except-pass",
    "W0702": "bare-except",
}

# 合并时保留谁：安全类工具给的等级信息更细，优先保留
_TOOL_PRIORITY = {"semgrep": 0, "bandit": 1, "ruff": 2, "pylint": 3}


def _family(finding: Finding) -> str:
    """规则码 → 语义族。

    semgrep 的 rule_id 是长路径（python.lang.security.audit.
    subprocess-shell-true.subprocess-shell-true），所以取最后一段去查表，
    这样它才能和 bandit 的 S602、ruff 的 S602 归到一起。
    """
    key = finding.rule_id.rsplit(".", 1)[-1]
    return _RULE_FAMILIES.get(key, f"{finding.tool}:{finding.rule_id}")


def _priority(finding: Finding) -> int:
    return _TOOL_PRIORITY.get(finding.tool, 9)


def dedupe(findings: list[Finding]) -> tuple[list[Finding], dict]:
    """返回 (去重后的列表, 统计)。"""
    before = len(findings)

    # 第一层：完全重复
    seen: set[tuple[str, str, int, str]] = set()
    unique: list[Finding] = []
    exact_removed = 0
    for f in findings:
        key = (f.tool, f.file, f.line, f.rule_id)
        if key in seen:
            exact_removed += 1
            continue
        seen.add(key)
        unique.append(f)

    # 第二层：跨工具同语义合并
    buckets: dict[tuple[str, int, str], list[Finding]] = {}
    for f in unique:
        buckets.setdefault((f.file, f.line, _family(f)), []).append(f)

    merged: list[Finding] = []
    merged_groups = 0
    absorbed = 0
    for group in buckets.values():
        if len(group) == 1:
            merged.append(group[0])
            continue
        group.sort(key=_priority)
        keeper = group[0]
        others = group[1:]
        keeper.merged_from.extend(o.id for o in others)
        absorbed += len(others)
        merged_groups += 1
        merged.append(keeper)

    merged.sort(key=lambda f: (f.file, f.line, f.rule_id))

    stats = {
        "before": before,
        "exact_removed": exact_removed,
        "merged_groups": merged_groups,
        "absorbed": absorbed,
        "after": len(merged),
    }
    return merged, stats
