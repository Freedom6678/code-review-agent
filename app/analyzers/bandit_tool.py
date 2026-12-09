"""bandit 适配器：安全类问题的专用扫描器。

bandit 的字段命名和 ruff 完全是两套：
  test_id         → rule_id      (B105)
  line_number     → line
  issue_text      → message
  issue_severity  → severity_raw (LOW / MEDIUM / HIGH，比 ruff 有信息量)
  more_info       → url

它的输出是一个对象 {"results": [...], "metrics": {...}, "errors": [...]}，
不是数组 —— 每个工具都要单独写这段"拆包"逻辑，这正是归一化层的价值。
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from app.analyzers.base import Analyzer, AnalyzerError
from app.models import Finding, normalize_path

_EXIT_OK = 0
_EXIT_FINDINGS = 1


class BanditAnalyzer(Analyzer):
    name = "bandit"

    def available(self) -> bool:
        return importlib.util.find_spec("bandit") is not None

    def run(self, root: Path) -> list[Finding]:
        cmd = [
            sys.executable,
            "-m",
            "bandit",
            "-r",
            str(root),
            "-f",
            "json",
            "-q",
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

        if proc.returncode not in (_EXIT_OK, _EXIT_FINDINGS):
            raise AnalyzerError(
                f"bandit 执行失败（退出码 {proc.returncode}）：{proc.stderr.strip()}"
            )

        stdout = proc.stdout.strip()
        payload = json.loads(stdout) if stdout else {}
        results = payload.get("results", []) if isinstance(payload, dict) else []

        return [self._to_finding(item, root) for item in results]

    def _to_finding(self, item: dict, root: Path) -> Finding:
        line_range = item.get("line_range") or []
        return Finding(
            tool=self.name,
            rule_id=item.get("test_id") or "UNKNOWN",
            file=normalize_path(item.get("filename", ""), root),
            line=int(item.get("line_number") or 0),
            end_line=line_range[-1] if line_range else None,
            severity_raw=item.get("issue_severity") or "",
            message=item.get("issue_text") or "",
            url=item.get("more_info"),
        )
