"""ruff 适配器：调用 ruff，把它的 JSON 转成 Finding。

ruff 的原始输出里有几个字段我们不要：
  - cell        Jupyter 单元格编号，普通 .py 恒为 null
  - noqa_row    写 # noqa 该写哪一行，我们不做行内抑制
  - fix         自动修复建议，二期再说
  - name        规则可读名，url 里已经有了

有几个必须处理：
  - filename    绝对路径 → 相对路径
  - location    嵌套的 {row, column} → 扁平的 line
  - severity    恒为 "error"，毫无信息量，但先原样保留

还有一个容易踩的坑：**有告警时 ruff 的退出码是 1**，那是"发现问题"，
不是"运行失败"。退出码 2 才是真出错。
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from app.analyzers.base import Analyzer, AnalyzerError
from app.models import Finding, normalize_path

# 退出码：0=无问题，1=有问题，其他=出错
_EXIT_OK = 0
_EXIT_FINDINGS = 1


class RuffAnalyzer(Analyzer):
    name = "ruff"

    def available(self) -> bool:
        return importlib.util.find_spec("ruff") is not None

    def run(self, root: Path) -> list[Finding]:
        cmd = [
            sys.executable,
            "-m",
            "ruff",
            "check",
            str(root),
            "--output-format",
            "json",
            "--no-cache",
            # 默认情况下 ruff 会跳过 .gitignore 里列出的路径。
            # 用户明确指定要扫某个目录时，那个目录在不在 .gitignore 里
            # 不应该影响结果 —— 否则扫 .venv/、build/、生成目录时
            # 会静默返回 0 条，看起来像"这代码很干净"。
            "--no-respect-gitignore",
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,  # 绝不能 check=True：ruff 用 1 表示"发现问题"
        )

        if proc.returncode not in (_EXIT_OK, _EXIT_FINDINGS):
            raise AnalyzerError(
                f"ruff 执行失败（退出码 {proc.returncode}）：{proc.stderr.strip()}"
            )

        stdout = proc.stdout.strip()
        raw_items = json.loads(stdout) if stdout else []

        return [self._to_finding(item, root) for item in raw_items]

    def _to_finding(self, item: dict, root: Path) -> Finding:
        start = item.get("location") or {}
        end = item.get("end_location") or {}
        return Finding(
            tool=self.name,
            rule_id=item.get("code") or "UNKNOWN",
            file=normalize_path(item.get("filename", ""), root),
            line=int(start.get("row") or 0),
            end_line=end.get("row"),
            severity_raw=item.get("severity") or "",
            message=item.get("message") or "",
            url=item.get("url"),
        )
