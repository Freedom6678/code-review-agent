"""自动发现 app/analyzers/ 下的所有分析器。

加新工具时：新建一个 xxx_tool.py，定义一个继承 Analyzer 的类，就完事了。
主流程不用改，这里也不用改。这是"接新工具成本"能压到 30 行的原因。
"""

from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path

from app.analyzers.base import Analyzer

_SKIP = {"base", "registry"}


def discover() -> list[Analyzer]:
    """扫描本包，返回所有可用的分析器实例（按名字排序，保证顺序稳定）。"""
    pkg_dir = Path(__file__).parent
    seen: dict[str, Analyzer] = {}

    for mod_info in sorted(pkgutil.iter_modules([str(pkg_dir)]), key=lambda m: m.name):
        if mod_info.name in _SKIP:
            continue
        module = importlib.import_module(f"app.analyzers.{mod_info.name}")
        for obj in vars(module).values():
            if not isinstance(obj, type):
                continue
            if not issubclass(obj, Analyzer) or obj is Analyzer:
                continue
            instance = obj()
            seen.setdefault(instance.name, instance)

    return [seen[name] for name in sorted(seen)]
