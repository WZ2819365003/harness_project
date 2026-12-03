#!/usr/bin/env python3
"""项目配置加载与校验（专利交底书框架）。

与投标 Harness 的差别：专利框架没有国网/南网两套格式预设，配置只有一层
——活动项目的 `config/项目配置.json`；格式预设固定读 `assets/presets/交底书.json`。

所有脚本统一通过本模块读配置，避免支柱定义、缺陷编号在各处各写一套（单一真源）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import HARNESS_ROOT, DATA_ROOT  # noqa: E402,F401

PRESETS_DIR = HARNESS_ROOT / "assets" / "presets"
TEMPLATES_DIR = HARNESS_ROOT / "assets" / "templates"
CONFIG_DIR = DATA_ROOT / "config"

# 上限 4 按方法论；下限放宽到 1——单创新点的专利确实存在，且冒烟小样本用 1 支柱。
# 支柱「个数」本身不是质量判据，贯通认领关系才是（见 check_pillar_alignment）。
PILLAR_MIN, PILLAR_MAX = 1, 4
# 上限 5：范例的 5.3 有 4 个小点，卡到 3 会**拒绝范例本身**。
# 下限 2：一个大点只拆出一个小点，说明它本就不该独立成支柱。
SUBPOINT_MIN, SUBPOINT_MAX = 2, 5

_TOP_FIELDS = ("发明名称", "技术领域", "支柱", "现有技术缺陷")
_PILLAR_FIELDS = ("id", "名称", "目标", "效果", "关键区别")


def config_path() -> Path:
    return CONFIG_DIR / "项目配置.json"


def load_project_config() -> dict:
    p = config_path()
    if not p.exists():
        raise FileNotFoundError(f"项目配置不存在: {p}（先跑 harness_start.py --new）")
    return json.loads(p.read_text(encoding="utf-8"))


def load_preset() -> dict:
    p = PRESETS_DIR / "交底书.json"
    if not p.exists():
        raise FileNotFoundError(f"格式预设不存在: {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def pillars(cfg: dict | None = None) -> list[dict]:
    return (cfg or load_project_config()).get("支柱") or []


def pillar_ids(cfg: dict | None = None) -> list[str]:
    return [p.get("id") for p in pillars(cfg)]


def subpoint_ids(cfg: dict | None = None) -> list[str]:
    out = []
    for p in pillars(cfg):
        out.extend(s.get("id") for s in (p.get("子点") or []))
    return out


def defects(cfg: dict | None = None) -> list[dict]:
    return (cfg or load_project_config()).get("现有技术缺陷") or []


def defect_ids(cfg: dict | None = None) -> list[str]:
    return [d.get("id") for d in defects(cfg)]


def pillar_by_id(pid: str, cfg: dict | None = None) -> dict | None:
    for p in pillars(cfg):
        if p.get("id") == pid:
            return p
    return None


def validate_config(cfg: dict) -> list[str]:
    """返回错误信息列表，空列表 = 通过。"""
    errs: list[str] = []
    for k in _TOP_FIELDS:
        if not cfg.get(k):
            errs.append(f"缺字段: {k}")
    if errs:
        return errs

    ps = cfg["支柱"]
    ds = cfg["现有技术缺陷"]

    if not PILLAR_MIN <= len(ps) <= PILLAR_MAX:
        errs.append(f"支柱数须为 {PILLAR_MIN}~{PILLAR_MAX}，当前 {len(ps)}")

    known_defects = {d.get("id") for d in ds}
    seen_pids: set[str] = set()
    for p in ps:
        pid = p.get("id") or "?"
        for k in _PILLAR_FIELDS:
            if not p.get(k):
                errs.append(f"{pid} 缺字段: {k}")
        if pid in seen_pids:
            errs.append(f"支柱 id 重复: {pid}")
        seen_pids.add(pid)

        subs = p.get("子点") or []
        if not SUBPOINT_MIN <= len(subs) <= SUBPOINT_MAX:
            errs.append(f"{pid} 子点数须为 {SUBPOINT_MIN}~{SUBPOINT_MAX}，当前 {len(subs)}")
        for s in subs:
            if not s.get("id") or not s.get("名称"):
                errs.append(f"{pid} 有子点缺 id 或名称")
            elif not str(s["id"]).startswith(f"{pid}-"):
                errs.append(f"子点 id {s['id']} 应以 {pid}- 开头")

        claimed = p.get("对应缺陷") or []
        if not claimed:
            errs.append(f"{pid} 未认领任何缺陷")
        for c in claimed:
            if c not in known_defects:
                errs.append(f"{pid} 认领了不存在的缺陷 {c}")

    for d in ds:
        did = d.get("id")
        if not did or not d.get("描述"):
            errs.append(f"缺陷条目缺 id 或描述: {d}")
            continue
        if not any(did in (p.get("对应缺陷") or []) for p in ps):
            errs.append(f"缺陷 {did} 未被任何支柱认领")

    return errs


def main(argv: list[str]) -> int:
    cfg = load_project_config()
    errs = validate_config(cfg)
    if errs:
        print(f"❌ 项目配置校验未通过（{len(errs)} 项）：")
        for e in errs:
            print(f"  - {e}")
        return 1
    print(
        f"✅ 项目配置校验通过：{len(pillars(cfg))} 个支柱、"
        f"{len(defects(cfg))} 条现有技术缺陷"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
