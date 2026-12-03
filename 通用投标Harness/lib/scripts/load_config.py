#!/usr/bin/env python3
"""配置加载器：预设 + 格式配置 + 项目配置 三层合并。
脚本统一通过本模块读取，避免南网/国网参数散落在各处。

无框架时加载顺序（后者覆盖前者）：
  presets/{电网}.json  →  config/格式配置.json  →  config/项目配置.json
有框架实测绑定时，格式及页眉页脚采用实测结果，生成入口验证其指纹。
"""
from __future__ import annotations
import json
import sys
from pathlib import Path
from copy import deepcopy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import HARNESS_ROOT, DATA_ROOT, data_root  # noqa: F401

ROOT = HARNESS_ROOT                           # harness 根（框架层：presets/roles/scripts，所有项目共享）
PRESETS_DIR = ROOT / "assets" / "presets"
CONFIG_DIR = DATA_ROOT / "config"             # 活动项目的 config


def _deep_merge(base: dict, override: dict) -> dict:
    out = deepcopy(base)
    for k, v in override.items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = deepcopy(v)
    return out


def load_preset(grid: str | None = None) -> dict:
    name = grid or "南网"
    path = PRESETS_DIR / f"{name}.json"
    if not path.exists():
        raise FileNotFoundError(f"预设不存在: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def load_format_config() -> dict:
    path = CONFIG_DIR / "格式配置.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def load_project_config() -> dict:
    path = CONFIG_DIR / "项目配置.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def load_merged(grid: str | None = None) -> dict:
    """返回合并后的完整配置 dict。"""
    proj = load_project_config()
    grid = grid or proj.get("电网") or "南网"
    preset = load_preset(grid)
    fmt = load_format_config()
    merged = _deep_merge(preset, fmt)
    if proj:
        merged = _deep_merge(merged, proj)
    # 框架实测采用值优先；出件入口负责验证模板和参数指纹。
    if fmt.get("模板格式绑定"):
        for key in ("格式", "页眉页脚", "模板格式绑定"):
            if key in fmt:
                merged[key] = deepcopy(fmt[key])
    merged.setdefault("电网", grid)
    return merged


def write_runtime_config(grid: str | None = None) -> Path:
    """写出 config/运行时配置.json，供 Node 脚本读取。"""
    merged = load_merged(grid)
    out = CONFIG_DIR / "运行时配置.json"
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    return out
