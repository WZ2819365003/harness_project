#!/usr/bin/env python3
"""统一路径解析：区分"框架层"与"活动项目层"。

- HARNESS_ROOT：harness 根目录（框架层：presets/roles/scripts/templates/方法论.md，所有项目共享）。
- DATA_ROOT   ：当前活动项目根目录（项目层：config/草稿/输出/inputs/输入/备份）。
                由 harness 根的 .current_project 指定（内容为相对 harness 根的项目目录，
                如 projects/<时间戳>_<项目名>）。
                .current_project 不存在或失效时回退到 HARNESS_ROOT（兼容旧的单项目布局）。

所有需要读写项目数据（config/输入/inputs/草稿/输出）的脚本都应：
    from _paths import DATA_ROOT, HARNESS_ROOT
数据目录挂 DATA_ROOT，框架资源（presets 等）挂 HARNESS_ROOT。
"""
from __future__ import annotations
from pathlib import Path

HARNESS_ROOT = Path(__file__).resolve().parents[2]


def data_root() -> Path:
    cp = HARNESS_ROOT / ".current_project"
    if cp.exists():
        rel = cp.read_text(encoding="utf-8").strip()
        if rel:
            p = (HARNESS_ROOT / rel).resolve()
            if p.exists():
                return p
            # 悬空守卫：.current_project 指向已删/不存在的项目时，别静默回退到 harness 根——
            # 那会让各脚本读到根目录的空配置报 KeyError（清理汝州重跑后实测）。大声提示，仍回退以免崩。
            import sys
            sys.stderr.write(f"⚠ .current_project 指向不存在的项目：{rel}（已删或改名？）——"
                             f"各脚本将回退到 harness 根读配置，多半报错。请改 .current_project 指向现有项目。\n")
    return HARNESS_ROOT


DATA_ROOT = data_root()
