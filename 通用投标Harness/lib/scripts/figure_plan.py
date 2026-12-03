#!/usr/bin/env python3
"""配图图谱单一读取零件（理顺：一处解析、下游共用）。

`config/配图图谱.json` 历史上是**扁平 list** —— 生成登记表：草稿里每个 [IMAGE:] 提示词
→ {index,type,file,name,prompt}，由 gen_image 维护、check_effective_thickness 消费。

本轮点2把"配图预声明"前移到 S2：每个功能子项预先声明【需要几图/什么类型/几表/段序位置】，
用于在大纲阶段就把配图数量/位置/类型定死、可闸。为不另建同名平行文件、也不破坏既有登记表，
图谱升级为**两形兼容**：

  · 旧形（bare list）        →  纯生成登记表；planned 视为空。
  · 新形（object）          →  {"planned": [<声明>...], "images": [<登记>...]}

所有读图谱的脚本都应经本模块，避免各自 `json.loads` 后按 list 迭代而在对象形上炸。

声明条目（planned[i]）建议字段：
  { "unit": 功能子项名(必填), "module": 功能项名(可选),
    "min_figures": 期望图数(int,缺省1), "types": [期望图类型...](可选,如 ["流程图"]),
    "min_tables": 期望表数(int,缺省0), "position": 段序说明(可选,如 "段→图→段→表") }
"""
from __future__ import annotations
import json
from pathlib import Path


def figure_plan_path(project_root: Path) -> Path:
    return project_root / "config" / "配图图谱.json"


def _parse(raw) -> dict:
    """把任意已解析 JSON 归一成 {"planned": list, "images": list}。"""
    if isinstance(raw, list):
        return {"planned": [], "images": raw}
    if isinstance(raw, dict):
        planned = raw.get("planned") or []
        images = raw.get("images") or []
        return {"planned": planned if isinstance(planned, list) else [],
                "images": images if isinstance(images, list) else []}
    return {"planned": [], "images": []}


def load(path: Path) -> dict:
    """读图谱 → {"planned":[...], "images":[...]}。不存在/损坏 → 空双列（读侧不抛，写侧自行处理）。"""
    if not path.exists():
        return {"planned": [], "images": []}
    try:
        return _parse(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError):
        return {"planned": [], "images": []}


def images(path: Path) -> list:
    return load(path)["images"]


def planned(path: Path) -> list:
    return load(path)["planned"]


def dump(path: Path, plan: dict) -> None:
    """写回图谱。若 planned 为空则回落写**扁平 list**（保持旧形，最小惊扰既有文件）；
    有 planned 时写对象形 {"planned","images"}。"""
    planned_list = plan.get("planned") or []
    images_list = plan.get("images") or []
    payload = images_list if not planned_list else {"planned": planned_list, "images": images_list}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
