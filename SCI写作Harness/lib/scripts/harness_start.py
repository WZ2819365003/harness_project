#!/usr/bin/env python3
"""建论文项目：铺目录、写最小配置、把阶段状态全部置 PENDING（计划 §3.10；状态文件 v2 两槽，切片 2 §3A-A1）。

  uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/harness_start.py \
      --new 城市负荷预测 --journal TII [--article-type regular_paper] [--stage initial] [--no-switch]

→ `projects/YYYYMMDD_<名>/{inputs,config,evidence/data,outline,paper/sections,build,台账,输出}`

**`.current_project` 是全框架共享的单一可变指针。** 同一棵树上有第二个会话在跑别的项目时，
建项目顺手切指针会把对方的流水线掐断（家族实测：渲染出件落进了别人的 输出/）。
并行场景用 `--no-switch` 建项目，再 `export SCI_PROJECT=projects/<项目名>` 把项目钉死。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.state import init_state, load_stage_table  # noqa: E402

SUBDIRS = (
    "inputs", "config", "evidence/data", "evidence/predictions",
    "outline", "paper/sections", "bib", "figures", "tables", "build",
    "台账", "输出",
)


def create_project(
    name: str,
    journal: str,
    *,
    article_type: str = "regular_paper",
    stage: str = "initial",
    switch: bool = True,
    stamp: str | None = None,
) -> Path:
    if not name.strip() or name in {".", ".."} or "/" in name or "\\" in name:
        raise ValueError("请使用单一目录名作为项目名。")
    table = load_stage_table()
    proj = paths.HARNESS_ROOT / "projects" / f"{stamp or datetime.now().strftime('%Y%m%d')}_{name}"
    if proj.exists():
        raise FileExistsError(
            f"项目已存在：{proj.relative_to(paths.HARNESS_ROOT)}\n"
            f"  接着做：export {paths.ENV_VAR}=projects/{proj.name}\n"
            f"  另起一个：换个项目名"
        )
    proj.mkdir(parents=True, exist_ok=False)
    for sub in SUBDIRS:
        (proj / sub).mkdir(parents=True, exist_ok=True)

    (proj / "config" / "paper.json").write_text(
        json.dumps({
            "journal": journal,
            "article_type": article_type,
            "stage": stage,
            "title_candidates": [],
            "submission_mode": "single_blind",
            "figure_mode": "script",
            "note": "S0 立项：填题目候选与投稿模式；期刊画像见 assets/journals/<journal>/<article_type>/<stage>.json；"
                    "figure_mode：script（缺省，Codex 写脚本出矢量图）/ image_model（Codex 内置 image_gen 出位图，"
                    "见图表风格契约「图像模型模式」节）",
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    (proj / "config" / "claims.json").write_text(
        json.dumps({"version": 1, "claims": []}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    (proj / "inputs" / "登记表.json").write_text(
        json.dumps({"version": 1, "items": []}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    init_state(root=proj, table=table)

    if switch:
        (paths.HARNESS_ROOT / ".current_project").write_text(
            proj.relative_to(paths.HARNESS_ROOT).as_posix() + "\n", encoding="utf-8")
    return proj


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="harness_start.py",
        description="建论文项目（铺目录 + 最小配置 + 阶段状态全 PENDING）",
    )
    ap.add_argument("--new", required=True, metavar="项目名", help="项目名（目录名前缀是当天日期）")
    ap.add_argument("--journal", required=True, metavar="期刊", help="目标期刊缩写，例如 TII")
    ap.add_argument("--article-type", default="regular_paper", help="稿件类型（缺省 regular_paper）")
    ap.add_argument("--stage", default="initial", help="投稿阶段（缺省 initial）")
    ap.add_argument("--no-switch", action="store_true",
                    help=f"不改 .current_project（同一棵树上有别的会话在跑时必须加，改用 {paths.ENV_VAR}）")
    a = ap.parse_args(argv)

    try:
        proj = create_project(
            a.new, a.journal,
            article_type=a.article_type, stage=a.stage, switch=not a.no_switch,
        )
    except Exception as exc:  # noqa: BLE001 —— 建项目失败一律 2，不让后续步骤在半个目录上跑
        print(f"❌ {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    rel = proj.relative_to(paths.HARNESS_ROOT).as_posix()
    profile = paths.journal_profile(a.journal, a.article_type, a.stage)
    print(f"✅ 已建项目：{rel}")
    print(f"   期刊画像：{profile.relative_to(paths.HARNESS_ROOT)}"
          f"{'' if profile.exists() else '  ⚠️ 不存在，check_scoping 会判 missing_journal_profile'}")
    print(f"   阶段状态：台账/stages.json v2（review / submission 两槽）全 PENDING（看状态：harness_run.py status）")
    if a.no_switch:
        print(f"   未切换 .current_project；后续命令请带 export {paths.ENV_VAR}={rel}")
    else:
        print(f"   .current_project → {rel}")
    print("   下一步：填 config/paper.json 与 config/claims.json、登记 inputs/登记表.json，再跑 run S0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
