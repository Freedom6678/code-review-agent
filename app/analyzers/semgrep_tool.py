"""semgrep 适配器：跨文件、基于规则模式的语义扫描。

semgrep 和前三个工具又不一样：
  - 它的结果嵌在 result["extra"] 里，多一层
  - 它的 check_id 是长路径（python.lang.security.audit.formatted-sql-query），
    不是短码，所以"规则码"这一列会长很多
  - 它默认**有告警也返回 0**，不像 ruff/bandit 用 1 表示"发现问题"

配置来源：默认用官方 Python 规则包 `p/python`（约 200 条规则，
覆盖注入、反序列化、路径穿越等）。

为什么不用 `--config auto`：auto 是按使用数据动态下发的，**必须允许
上传 metrics 才能用**（否则报 "Cannot create auto config when metrics
are off"），而且规则集会随时间漂移、今天和下周跑出不同结果。
评测要可复现，所以固定用 p/python，并在 README 里记下 semgrep 版本。
想换成本地规则集，就设环境变量 SEMGREP_CONFIG 指向一个 yaml 文件。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from app.analyzers.base import Analyzer, AnalyzerError
from app.models import Finding, normalize_path

_EXIT_OK = 0
_CHECK_ID_MAX = 60


class SemgrepAnalyzer(Analyzer):
    name = "semgrep"

    def __init__(self, config: str | None = None) -> None:
        self.config = config or os.environ.get("SEMGREP_CONFIG", "p/python")

    def available(self) -> bool:
        return self._executable() is not None

    @staticmethod
    def _executable() -> str | None:
        """找 semgrep 命令行程序。

        不能用 `python -m semgrep`：1.38 起官方废弃了这种用法，
        它只会往 stderr 打一句"请直接用 semgrep"然后什么都不做。
        所以优先找同一个虚拟环境里的可执行文件。
        """
        candidate = Path(sys.executable).with_name(
            "semgrep.exe" if os.name == "nt" else "semgrep"
        )
        if candidate.exists():
            return str(candidate)
        return shutil.which("semgrep")

    def run(self, root: Path) -> list[Finding]:
        exe = self._executable()
        if exe is None:
            raise AnalyzerError("找不到 semgrep 可执行文件")

        cmd = [
            exe,
            "--config",
            self.config,
            "--json",
            "--quiet",
            "--metrics=off",
            "--disable-version-check",
            # 同 ruff：不要让 .gitignore 决定扫不扫，用户指哪扫哪
            "--no-git-ignore",
            str(root),
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

        if proc.returncode != _EXIT_OK:
            raise AnalyzerError(
                f"semgrep 执行失败（退出码 {proc.returncode}）："
                f"{proc.stderr.strip()[:400]}"
            )

        stdout = proc.stdout.strip()
        payload = json.loads(stdout) if stdout else {}
        results = payload.get("results", []) if isinstance(payload, dict) else []

        return [self._to_finding(item, root) for item in results]

    def _to_finding(self, item: dict, root: Path) -> Finding:
        extra = item.get("extra") or {}
        start = item.get("start") or {}
        end = item.get("end") or {}
        check_id = item.get("check_id") or "UNKNOWN"
        metadata = extra.get("metadata") or {}
        url = metadata.get("source") or f"https://semgrep.dev/r/{check_id}"
        return Finding(
            tool=self.name,
            rule_id=check_id,
            file=normalize_path(item.get("path", ""), root),
            line=int(start.get("line") or 0),
            end_line=end.get("line"),
            severity_raw=extra.get("severity") or "",
            message=self._clean(extra.get("message") or ""),
            url=url,
        )

    @staticmethod
    def _clean(text: str) -> str:
        """semgrep 的 message 里会有换行和多余空白，压成一行。"""
        return re.sub(r"\s+", " ", text).strip()[:_CHECK_ID_MAX * 4]
