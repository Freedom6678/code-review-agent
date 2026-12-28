"""给 LLM 组装代码上下文。

为什么不是整个文件：
- 成本：真实仓库里一个文件几百上千行，每条告警都发全文，token 直接翻几百倍；
- 噪声：离告警几百行之外的代码，对判断基本没帮助。

为什么也不是「只给告警那一行」：
- 判真/假经常要看所在函数的签名（装饰器、默认参数、返回类型），
  所以默认给「告警行前后 RADIUS 行 + 向上找到的最近一层 def/class 行」。
"""

from __future__ import annotations

import re
from pathlib import Path

DEFAULT_RADIUS = 12

_DEF_RE = re.compile(r"^\s*(?:async\s+)?(?:def|class)\s")


def _enclosing_def(lines: list[str], line: int) -> tuple[int, str] | None:
    """向上找告警行所属的 def/class 行，找不到返回 None。

    只找缩进比告警行小的那一层，避免把「同一个函数内部」的嵌套
    def 当成定义。模块顶层的告警（import、模块 docstring）没有所属定义。
    """
    if not (1 <= line <= len(lines)):
        return None
    target = lines[line - 1]
    if not target.strip():
        return None
    alert_indent = len(target) - len(target.lstrip())
    if alert_indent == 0:
        return None
    for i in range(line - 2, -1, -1):
        text = lines[i]
        if not text.strip():
            continue
        indent = len(text) - len(text.lstrip())
        if indent < alert_indent and _DEF_RE.match(text):
            return i + 1, text.rstrip()
    return None


def render_context(path: Path, line: int, radius: int = DEFAULT_RADIUS) -> str:
    """把告警附近一段源码渲染成带行号的文本。"""
    if not path.exists():
        raise FileNotFoundError(f"找不到源码文件：{path}")
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if not lines:
        return "（文件为空）"

    out: list[str] = []
    found = _enclosing_def(lines, line)
    if found:
        def_line, def_text = found
        out.append(f"所在定义（第 {def_line} 行）：{def_text.strip()}")
        out.append("")

    start = max(1, line - radius)
    end = min(len(lines), line + radius)
    out.append(f"代码上下文（第 {start}-{end} 行，>> 是告警所在行）：")
    for n in range(start, end + 1):
        mark = ">>" if n == line else "  "
        out.append(f"{mark}{n:>5} | {lines[n - 1]}")
    if line > len(lines):
        out.append(f"（告警行号 {line} 超出文件总行数 {len(lines)}）")
    return "\n".join(out)
