"""pylint 适配器：可维护性类问题的重镇。

pylint 和前两个工具的区别：
  - 它不接受"一个目录"，要给它明确的文件列表
  - 它的退出码是**位掩码**（fatal=1, error=2, warning=4,
    refactor=8, convention=16, usage=32），所以"非 0 退出"完全正常
  - 它只有在真的用错命令行时才返回 32，那才是我们的错误

字段映射：
  message-id  → rule_id   (C0114)
  line        → line
  message     → message
  type        → severity_raw (convention / warning / error / ...)
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from app.analyzers.base import Analyzer, AnalyzerError
from app.models import Finding, normalize_path
from app.pipeline.collect import iter_py_files

_EXIT_USAGE_ERROR = 32
_BATCH = 40


class PylintAnalyzer(Analyzer):
    name = "pylint"

    def available(self) -> bool:
        return importlib.util.find_spec("pylint") is not None

    def run(self, root: Path) -> list[Finding]:
        files = iter_py_files(root)
        if not files:
            return []

        findings: list[Finding] = []
        for start in range(0, len(files), _BATCH):
            batch = files[start : start + _BATCH]
            findings.extend(self._run_batch(batch, root))
        return findings

    def _run_batch(self, files: list[Path], root: Path) -> list[Finding]:
        cmd = [
            sys.executable,
            "-m",
            "pylint",
            "--output-format=json",
            "--score=n",
            *[str(f) for f in files],
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

        if proc.returncode & _EXIT_USAGE_ERROR:
            raise AnalyzerError(
                f"pylint 命令行错误（退出码 {proc.returncode}）："
                f"{proc.stderr.strip()[:400]}"
            )

        stdout = proc.stdout.strip()
        if not stdout:
            return []
        try:
            items = json.loads(stdout)
        except json.JSONDecodeError:
            # pylint 有时会把非 JSON 内容混进 stdout
            return []

        return [self._to_finding(item, root) for item in items]

    def _to_finding(self, item: dict, root: Path) -> Finding:
        msg_type = item.get("type") or ""
        symbol = item.get("symbol") or ""
        url = (
            f"https://pylint.readthedocs.io/en/stable/user_guide/"
            f"messages/{msg_type}/{symbol}.html"
        )
        return Finding(
            tool=self.name,
            rule_id=item.get("message-id") or "UNKNOWN",
            file=normalize_path(item.get("path", ""), root),
            line=int(item.get("line") or 0),
            end_line=item.get("endLine"),
            severity_raw=msg_type,
            message=item.get("message") or "",
            url=url,
        )
