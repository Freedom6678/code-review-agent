"""项目的数据契约。

这里只有一个核心模型：Finding。

四种静态分析器（ruff / bandit / pylint / semgrep）输出的 JSON 结构完全不同，
甚至同一份信息用了不同的字段名。Finding 的作用是**把它们抹平成同一种形状**，
让后面的去重、过滤、喂给 LLM、算指标这些环节，只面对一种数据结构。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from pydantic import BaseModel, Field, model_validator


def make_finding_id(tool: str, file: str, line: int, rule_id: str) -> str:
    """生成稳定 id。

    用哈希而不是自增，是因为同一个问题在任何机器、任何时间扫描，
    都应该得到同一个 id —— 去重和缓存都依赖这一点。

    注意 file 必须是**相对路径**，否则换台机器 id 就变了。
    """
    raw = f"{tool}|{file}|{line}|{rule_id}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def normalize_path(raw: str, root: Path) -> str:
    """把工具给的绝对路径转成相对 root 的 POSIX 路径。

    Windows 上工具输出的是 D:\\xxx\\samples\\demo.py，
    转成 samples/demo.py —— 统一用正斜杠，跨平台可用。
    """
    path = Path(raw)
    try:
        rel = path.resolve().relative_to(root.resolve())
    except ValueError:
        # 文件不在 root 下（例如工具报了系统库路径），只保留文件名
        rel = Path(path.name)
    return rel.as_posix()


class Finding(BaseModel):
    """一条归一化后的告警。"""

    id: str = ""
    tool: str
    rule_id: str
    file: str
    line: int
    end_line: int | None = None
    severity_raw: str = ""
    message: str
    url: str | None = None
    code_snippet: str | None = None
    # 去重时被合并进来的其他告警的 id
    merged_from: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _fill_id(self) -> Finding:
        if not self.id:
            self.id = make_finding_id(self.tool, self.file, self.line, self.rule_id)
        return self
