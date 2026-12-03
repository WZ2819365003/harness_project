"""判断项契约 `assets/contracts/审查判断项.json` 的只读视图（设计稿 §5.3；切片 2 §3B / §7B-6）。

契约是单一真源：十项 `J1–J10` 的名称、适用阶段、**按阶段**的必需输入（`required_inputs_by_phase`）、
判断指引 `prompt_zh`，以及终审四组 `final_groups`。本模块只读，不改契约。

判据版本 = 契约顶层 `version`；契约文件的字节摘要另进指纹（`contract_sha256`）——改一个字的
判断指引也让全部记录失效（用例 14「判据版本升级 → 全部失效」的超集）。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core import paths

__all__ = [
    "CONTRACT_NAME",
    "PHASES",
    "Item",
    "Criteria",
    "contract_path",
    "load_criteria",
]

CONTRACT_NAME = "审查判断项.json"
#: 本模块管的三级复核（图复核 `figure` 归 2C 的 review_figures）。
PHASES: tuple[str, ...] = ("preflight", "section", "final")


def contract_path() -> Path:
    return paths.contracts_dir() / CONTRACT_NAME


@dataclass(frozen=True)
class Item:
    item_id: str
    name: str
    phases: tuple[str, ...]
    prompt_zh: str
    required_inputs_by_phase: dict[str, tuple[str, ...]]

    def inputs_for(self, phase: str) -> tuple[str, ...]:
        if phase not in self.phases:
            raise KeyError(f"{self.item_id} 不适用于 {phase} 阶段（契约 phases={list(self.phases)}）")
        try:
            return self.required_inputs_by_phase[phase]
        except KeyError as exc:
            raise KeyError(
                f"{self.item_id} 的 required_inputs_by_phase 缺 {phase}：契约不完整（{CONTRACT_NAME}）"
            ) from exc


@dataclass(frozen=True)
class Criteria:
    version: str
    sha256: str
    path: Path
    items: tuple[Item, ...]
    final_groups: dict[str, tuple[str, ...]]

    def item(self, item_id: str) -> Item:
        for it in self.items:
            if it.item_id == item_id:
                return it
        raise KeyError(f"契约里没有判断项 {item_id!r}")

    def items_for(self, phase: str) -> tuple[str, ...]:
        """适用于该阶段的判断项（契约顺序）。"""
        return tuple(it.item_id for it in self.items if phase in it.phases)

    def ordered(self, item_ids) -> tuple[str, ...]:
        """按契约顺序排好（指纹用；不认识的 id → KeyError）。"""
        order = {it.item_id: i for i, it in enumerate(self.items)}
        ids = list(dict.fromkeys(item_ids))
        for i in ids:
            if i not in order:
                raise KeyError(f"契约里没有判断项 {i!r}")
        return tuple(sorted(ids, key=order.__getitem__))

    def group_of(self, item_id: str) -> str | None:
        for g, ids in self.final_groups.items():
            if item_id in ids:
                return g
        return None


def load_criteria(path: Path | None = None) -> Criteria:
    """读契约；结构不对 → ValueError（契约坏了是执行错误，不是「没有判断项」）。"""
    p = Path(path) if path is not None else contract_path()
    raw = p.read_bytes()
    try:
        doc: dict[str, Any] = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{p} 不是合法 JSON（{exc}）") from exc
    version = doc.get("version")
    if not isinstance(version, str) or not version:
        raise ValueError(f"{p} 缺顶层 version（判据版本）")
    items: list[Item] = []
    seen: set[str] = set()
    for raw_item in doc.get("items") or []:
        iid = raw_item.get("item_id")
        if not iid or iid in seen:
            raise ValueError(f"{p} 的判断项 item_id 缺失或重复：{iid!r}")
        seen.add(iid)
        phases = tuple(raw_item.get("phases") or [])
        rib = {ph: tuple(v) for ph, v in (raw_item.get("required_inputs_by_phase") or {}).items()}
        for ph in phases:
            if ph in PHASES and ph not in rib:
                raise ValueError(f"{p} 的 {iid} 适用 {ph} 阶段却没有 required_inputs_by_phase.{ph}")
        items.append(Item(
            item_id=iid,
            name=str(raw_item.get("name") or iid),
            phases=phases,
            prompt_zh=str(raw_item.get("prompt_zh") or ""),
            required_inputs_by_phase=rib,
        ))
    if not items:
        raise ValueError(f"{p} 没有任何判断项")
    groups = {g: tuple(ids) for g, ids in (doc.get("final_groups") or {}).items()}
    for g, ids in groups.items():
        for i in ids:
            if i not in seen:
                raise ValueError(f"{p} 的终审组 {g} 引用了不存在的判断项 {i}")
    return Criteria(
        version=version,
        sha256=hashlib.sha256(raw).hexdigest(),
        path=p,
        items=tuple(items),
        final_groups=groups,
    )
