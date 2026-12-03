#!/usr/bin/env python3
"""路径单一真源（设计稿 §八 / 计划 §3.2）。

两层：
- **框架层** `HARNESS_ROOT`：`skills/ lib/ assets/ docs/ projects/ logs/`，所有项目共享。
- **项目层** `DATA_ROOT`   ：当前活动项目根，`projects/YYYYMMDD_<名>/`。

活动项目怎么定：

1. 环境变量 `SCI_PROJECT` **优先**（绝对路径，或相对 `HARNESS_ROOT` 的路径）。
   `.current_project` 是全框架共享的**单一可变指针**——另一个会话新建或切换项目会当场把它改掉。
   长流程请先 `export SCI_PROJECT=projects/<项目名>` 把项目钉死。
2. 否则读 `HARNESS_ROOT/.current_project`。

指针不存在、指向不存在的目录、或指向的目录不是项目（缺 `config/`）→ 抛 `ProjectPointerError`，
**硬报错，不回落**。回落到 harness 根会让后续脚本报「项目配置不存在，先跑 harness_start.py --new」，
把人指向错误的修法（真正的问题是指针有错字，新建项目只会多出一个空壳）。

脚本一律 `from core.paths import project_paths`，不得自拼 `projects/...`。
"""
from __future__ import annotations

import os
from pathlib import Path

__all__ = [
    "HARNESS_ROOT",
    "ENV_VAR",
    "ProjectPointerError",
    "data_root",
    "project_name",
    "project_paths",
    "contracts_dir",
    "schemas_dir",
    "journals_dir",
    "templates_dir",
    "journal_profile",
    "stage_table_path",
]

HARNESS_ROOT: Path = Path(__file__).resolve().parents[2]
ENV_VAR = "SCI_PROJECT"


class ProjectPointerError(RuntimeError):
    """活动项目指针坏了：不存在、指向不存在的目录、或指向的目录不是项目。"""


def _as_path(value: str) -> Path:
    p = Path(value).expanduser()
    return p if p.is_absolute() else (HARNESS_ROOT / p)


def _check_is_project(p: Path, origin: str) -> Path:
    if not p.exists():
        raise ProjectPointerError(
            f"{origin} 指向的项目不存在：{p}\n"
            f"  改指针内容为 projects/<项目名>，或跑 harness_start.py --new 新建"
        )
    if not p.is_dir():
        raise ProjectPointerError(f"{origin} 指向的不是目录：{p}")
    if not (p / "config").is_dir():
        avail = sorted(
            d.name
            for d in (HARNESS_ROOT / "projects").glob("*")
            if (d / "config").is_dir()
        )
        raise ProjectPointerError(
            f"{origin} 指向的目录不是项目（缺 config/）：{p}\n"
            f"  现有项目：{', '.join(avail) if avail else '（无）'}"
        )
    return p


def data_root() -> Path:
    """解析活动项目根。每次调用都重新解析——环境变量可能在进程内被改（测试就这么干）。"""
    env = os.environ.get(ENV_VAR, "").strip()
    if env:
        return _check_is_project(_as_path(env).resolve(), f"环境变量 {ENV_VAR}")

    pointer = HARNESS_ROOT / ".current_project"
    if not pointer.exists():
        raise ProjectPointerError(
            f"没有活动项目：{ENV_VAR} 未设且 {pointer} 不存在。\n"
            f"  跑 harness_start.py --new <名> 新建，或 export {ENV_VAR}=projects/<项目名>"
        )
    rel = pointer.read_text(encoding="utf-8").strip()
    if not rel:
        raise ProjectPointerError(
            f"没有活动项目：{pointer} 是空的。\n"
            f"  写入 projects/<项目名>，或 export {ENV_VAR}=projects/<项目名>"
        )
    return _check_is_project(_as_path(rel).resolve(), str(pointer))


def project_name() -> str:
    """当前项目名。输出里点名用——树里有多个项目时，「通过」不说是哪个项目的通过等于没说。"""
    return data_root().name


def project_paths(root: Path | None = None) -> dict[str, Path]:
    """项目内的标准路径表。键名是英文，落盘目录名按家族规矩用中文。"""
    r = root if root is not None else data_root()
    return {
        "root": r,
        "config": r / "config",
        "inputs": r / "inputs",
        "evidence": r / "evidence",
        "evidence_data": r / "evidence" / "data",
        "evidence_predictions": r / "evidence" / "predictions",
        "bib": r / "bib",
        "outline": r / "outline",
        "figures": r / "figures",
        "paper": r / "paper",
        "sections": r / "paper" / "sections",
        "tables": r / "tables",
        "build": r / "build",
        "ledger_dir": r / "台账",
        "output": r / "输出",
        "revision": r / "revision",
    }


# —— 框架层资源 ——

def contracts_dir() -> Path:
    return HARNESS_ROOT / "assets" / "contracts"


def schemas_dir() -> Path:
    return HARNESS_ROOT / "assets" / "schemas"


def journals_dir() -> Path:
    return HARNESS_ROOT / "assets" / "journals"


def templates_dir() -> Path:
    return HARNESS_ROOT / "assets" / "templates"


def stage_table_path() -> Path:
    return contracts_dir() / "阶段表.json"


def journal_profile(journal: str, article_type: str, stage: str) -> Path:
    """期刊画像文件路径。存在性由 check_scoping 判，这里只拼路径。"""
    return journals_dir() / journal / article_type / f"{stage}.json"
