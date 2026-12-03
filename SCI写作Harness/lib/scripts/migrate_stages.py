#!/usr/bin/env python3
"""把切片 1 的单槽 `台账/stages.json`（v1）迁到 v2 分槽（切片 2 §3A-A1 / §6A-3）。

  uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/migrate_stages.py [--dry-run] [--json]

规则（§6A-3）：

- 每条 v1 记录按它的 `target`（有 `summary` 时以 `summary.target` 为准）放进**对应槽**，
  另一槽 PENDING；放进去的那一槽记 `migrated_from_v1: true`。`target` 为空 → `review` 槽。
- v1 记录**没有 `summary`** → 该槽置 `STALE`（`stale_reason: migrated_from_v1:no_summary`）：
  没有结论摘要，下游没法按闭包汇总它的缺口，只能重跑。
- 从没跑过的记录（PENDING、无指纹、无摘要）两槽都是空白 PENDING，不打迁移标记。
- `warnings`（与 `summary.warn_rules` 冗余）与 v1 的 `target` 字段丢弃；`fingerprint` 原样保留。

**迁完之后 PASS 槽多半会被 `status` 判成 STALE（`migrated_from_v1:fingerprint_v2`）**：v2 指纹
多了规则输入（阶段表本身就在里面，而阶段表已升 v2）与上游同槽结论，v1 的指纹对不上。
这是有意的——v1 的 PASS 是在旧阶段表、旧闸集合下得出的，不能冒充新规则下的通过。按
`harness_run.py status` 的提示逐阶段重跑即可。

原文件备份到 `台账/stages.v1.json`（已存在则加时间戳），新文件原子写入（锁内）并过
`stages.v2.schema.json`。已是 v2 → 什么都不做、退 0。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths, store  # noqa: E402
from core import state as st  # noqa: E402

V1_SLOT_KEYS = ("status", "fingerprint", "updated_at", "forced", "summary")


def convert(v1: dict[str, Any], table: st.StageTable) -> tuple[dict[str, Any], list[str]]:
    """v1 文档 → v2 文档（纯函数）。返回 `(v2 文档, 逐阶段说明)`。"""
    if not isinstance(v1, dict):
        raise st.StageStateError("v1 状态文件顶层必须是对象")
    if v1.get("version") == st.STATE_VERSION:
        raise st.StageStateError("已经是 v2，不需要迁移")
    notes: list[str] = []
    doc: dict[str, Any] = {"version": st.STATE_VERSION}
    for sid in table.ids:
        old = v1.get(sid) or {}
        if not isinstance(old, dict):
            raise st.StageStateError(f"v1 里 {sid} 不是对象")
        slots = {slot: st.blank_slot() for slot in st.SLOTS}
        status = old.get("status", "PENDING")
        if status not in st.STAGE_STATUSES:
            raise st.StageStateError(f"v1 里 {sid} 的 status={status!r} 不合法")
        summary = old.get("summary")
        never_ran = status == "PENDING" and not old.get("fingerprint") and not summary and not old.get("target")
        if never_ran:
            doc[sid] = slots
            notes.append(f"{sid}: 从没跑过 → 两槽 PENDING")
            continue
        slot_name = (summary or {}).get("target") or old.get("target") or "review"
        if slot_name not in st.SLOTS:
            raise st.StageStateError(f"v1 里 {sid} 的 target={slot_name!r} 不合法")
        slot = st.blank_slot()
        for k in V1_SLOT_KEYS:
            if k in old:
                slot[k] = old[k]
        slot["migrated_from_v1"] = True
        if not summary:
            slot["status"] = "STALE"
            slot["summary"] = None
            slot["stale_reason"] = "migrated_from_v1:no_summary"
            notes.append(f"{sid}: v1 {status}（target={old.get('target')}）无 summary → {slot_name} 槽 STALE")
        else:
            notes.append(f"{sid}: v1 {status}（target={old.get('target')}）→ {slot_name} 槽 {status}")
        slots[slot_name] = slot
        doc[sid] = slots
    dropped = sorted(k for k in v1 if k not in table.ids)
    if dropped:
        notes.append(f"阶段表里没有、已丢弃的键：{', '.join(dropped)}")
    return doc, notes


def _schema_errors(doc: dict[str, Any]) -> list[str]:
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012

    schemas = paths.schemas_dir()
    resources = []
    for f in sorted(schemas.glob("*.schema.json")):
        contents = json.loads(f.read_text(encoding="utf-8"))
        resources.append((contents["$id"], Resource.from_contents(contents, default_specification=DRAFT202012)))
    root = json.loads((schemas / "stages.v2.schema.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator({"$ref": root["$id"]}, registry=Registry().with_resources(resources))
    return [f"{list(e.path)}: {e.message}" for e in validator.iter_errors(doc)]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="migrate_stages.py", description="台账/stages.json v1（单槽）→ v2（review/submission 两槽）")
    ap.add_argument("--dry-run", action="store_true", help="只打印迁移结果，不写盘")
    ap.add_argument("--json", action="store_true", help="把迁移后的 v2 文档打到 stdout")
    a = ap.parse_args(argv)
    try:
        root = paths.data_root()
        table = st.load_stage_table()
        p = st.state_path(root)
        if not p.exists():
            print(f"❌ 没有状态文件：{p}（新项目请用 harness_start.py，它直接写 v2）", file=sys.stderr)
            return 2
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and raw.get("version") == st.STATE_VERSION:
            print(f"✅ {p.relative_to(root).as_posix()} 已是 v2，无需迁移")
            return 0
        doc, notes = convert(raw, table)
        errors = _schema_errors(doc)
        if errors:
            print("❌ 迁移结果不过 stages.v2.schema.json：\n  " + "\n  ".join(errors[:10]), file=sys.stderr)
            return 2
        if a.json:
            print(json.dumps(doc, ensure_ascii=False, indent=2))
        else:
            for n in notes:
                print(f"  {n}")
        if a.dry_run:
            print("（--dry-run：未写盘）")
            return 0
        with store.project_lock(root):
            # 锁内再读一次：别把锁外读到的旧 v1 覆盖成迁移结果以后又被人改过的版本。
            again = json.loads(p.read_text(encoding="utf-8"))
            if again != raw:
                print("❌ 迁移期间状态文件被改过，放弃；重跑本脚本", file=sys.stderr)
                return 2
            backup = p.with_name("stages.v1.json")
            if backup.exists():
                backup = p.with_name(f"stages.v1.{datetime.now().strftime('%Y%m%dT%H%M%S')}.json")
            store.atomic_write_text(backup, p.read_text(encoding="utf-8"))
            store.atomic_write_json(p, doc)
        print(f"✅ 已迁移为 v2：{p.relative_to(root).as_posix()}（v1 备份 → {backup.relative_to(root).as_posix()}）")
        print("   v1 的 PASS 在 v2 指纹下多半判 STALE（规则输入与上游结论进了指纹）：按 harness_run.py status 重跑")
        return 0
    except Exception as exc:  # noqa: BLE001 —— 迁移失败一律 2
        print(f"❌ {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
