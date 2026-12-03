"""Harness 钩子插件包。

**为什么是插件而不是再加一道闸**：十二道闸都长在「阶段出口」上——写完查一遍、
装配完查一遍。而公式的语法残骸产生在**写入的那一瞬间**（见 formula_checker 的
根因说明），等到阶段出口再查，中间的生图、装配都已经拿着坏公式跑过一轮。
钩子挂在阶段之间，查完即放行或即报错，不进入下一阶段。

约定：
  * 每个钩子是 hooks/ 下的一个模块，暴露 `HOOK`（Hook 实例）；
  * 钩子只读 + 产出 Finding 列表；改盘由调用方按 `--fix` 决定，且只改
    `auto_fixable=True` 的那些；
  * 钩子之间不互相 import，新增钩子不需要改任何既有文件（run_hooks.py 自动发现）。
"""
from __future__ import annotations

import importlib
import pkgutil
from dataclasses import dataclass, field, asdict
from pathlib import Path


@dataclass
class Finding:
    """一条公式问题。字段名与交付要求的 Formula Check Report 一一对应。"""
    位置: str                      # 文件:行号
    原公式: str
    问题类型: str                  # latex_syntax / piecewise_logic / symbol_consistency / dimension
    问题描述: str
    修正建议: str
    是否自动修复: bool = False
    _fixed: str | None = field(default=None, repr=False)   # 自动修复后的公式，仅内部用

    def as_report(self) -> dict:
        d = asdict(self)
        d.pop("_fixed", None)
        return d


@dataclass
class Hook:
    name: str
    stage: str                     # 挂在哪个阶段之后
    run: object                    # (paths: list[Path]) -> list[Finding]
    fix: object = None             # (path: Path, findings) -> int，可为 None 表示不支持自动修复
    desc: str = ""


def discover(stage: str | None = None) -> list[Hook]:
    """扫描本包下的模块，收集其 HOOK。新增钩子无需登记。"""
    out = []
    for m in pkgutil.iter_modules([str(Path(__file__).resolve().parent)]):
        if m.name.startswith("_"):
            continue
        mod = importlib.import_module(f"{__name__}.{m.name}")
        hook = getattr(mod, "HOOK", None)
        if hook and (stage is None or hook.stage == stage):
            out.append(hook)
    return out
