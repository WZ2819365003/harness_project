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
import os
from pathlib import Path

HARNESS_ROOT = Path(__file__).resolve().parents[2]


class ProjectPointerError(RuntimeError):
    """.current_project 指向了不存在的目录。"""


def data_root() -> Path:
    """解析活动项目根。

    指针写错时**不静默回落**——回落到 HARNESS_ROOT 会让后续脚本报
    「项目配置不存在，先跑 harness_start.py --new」，把人指向错误的修法
    （真正的问题是指针有错字，新建项目只会多出一个空壳）。
    树里同时躺着多个项目时，这种误导代价很高。
    """
    # 环境变量优先：`.current_project` 是**全框架共享的单一可变指针**，
    # 另一个会话新建/切换项目会当场把它改掉。实测踩过：一条流水线跑到一半，
    # 指针被切到别的项目，回填读了错的根、渲染出件落进了别人的 输出/。
    # 长流程请先 `export PATENT_PROJECT=projects/<项目名>` 把项目钉死，
    # 这样别的会话怎么切指针都影响不到本次流水线。
    env = os.environ.get("PATENT_PROJECT", "").strip()
    if env:
        p = (HARNESS_ROOT / env).resolve() if not Path(env).is_absolute() else Path(env)
        if not p.exists():
            raise ProjectPointerError(f"环境变量 PATENT_PROJECT 指向的项目不存在: {env}")
        return p

    cp = HARNESS_ROOT / ".current_project"
    if cp.exists():
        rel = cp.read_text(encoding="utf-8").strip()
        if rel:
            p = (HARNESS_ROOT / rel).resolve()
            if not p.exists():
                avail = sorted(d.name for d in (HARNESS_ROOT / "projects").glob("*")
                               if (d / "config" / "项目配置.json").exists())
                raise ProjectPointerError(
                    f".current_project 指向的项目不存在: {rel}\n"
                    f"  现有项目: {', '.join(avail) if avail else '（无）'}\n"
                    f"  改 .current_project 的内容为 projects/<项目名>，或跑 harness_start.py --new 新建"
                )
            return p
    return HARNESS_ROOT


def project_name() -> str:
    """当前项目名，供各脚本在输出里点名——树里有多个项目时，
    「✅ 通过」不说是哪个项目的通过，等于没说。"""
    return DATA_ROOT.name if DATA_ROOT != HARNESS_ROOT else "（harness 根 · 无活动项目）"


DATA_ROOT = data_root()
