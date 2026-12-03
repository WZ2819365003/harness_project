"""2A · v1 → v2 迁移（切片 2 §3A-A1 / §6A-3；`lib/scripts/migrate_stages.py`）。

规则：按 v1 记录的 target（有 summary 以 summary.target 为准）入对应槽，另一槽 PENDING，
标 `migrated_from_v1: true`；无 summary 的置 STALE；从没跑过的两槽空白。迁完过 v2 schema，
`read_state` 能读；v1 的 PASS 在 v2 指纹下判 STALE（`migrated_from_v1:fingerprint_v2`）。
"""
from __future__ import annotations

import json

import pytest

from core import state as st

import scripts.migrate_stages as migrate
from test_schemas import check

FP = "a" * 64


def v1_doc() -> dict:
    summary = {"target": "review", "block": 0, "gap": 4, "warn": 1, "eligible": False,
               "gap_ids": ["pending:x"], "warn_rules": ["profile_uncalibrated"]}
    return {
        "S0": {"status": "PASS", "fingerprint": FP, "target": "review", "updated_at": "2026-09-22T10:00:00",
               "forced": None, "summary": {**summary, "gap": 0, "gap_ids": [], "eligible": True},
               "warnings": ["profile_uncalibrated"]},
        "S1": {"status": "PASS", "fingerprint": FP, "target": "review", "updated_at": "2026-09-22T10:01:00",
               "forced": None},                                               # 无 summary（D6 之前）
        "S2": {"status": "PENDING", "fingerprint": None, "target": None, "updated_at": None, "forced": None},
        "S2_5": {"status": "FAIL", "fingerprint": None, "target": "submission",
                 "updated_at": "2026-09-22T10:02:00", "forced": {"reason": "探针", "at": "2026-09-22T10:02:00"},
                 "summary": {**summary, "target": "submission", "block": 1}},
        "S3": {"status": "PASS", "fingerprint": FP, "target": "review", "updated_at": "2026-09-22T10:03:00",
               "forced": None, "summary": summary},
    }


@pytest.fixture
def table():
    return st.load_stage_table()


def test_convert_puts_records_in_their_target_slot(table):
    doc, notes = migrate.convert(v1_doc(), table)
    assert doc["version"] == 2
    check("stages.v2.schema.json", doc)

    s0 = doc["S0"]
    assert s0["review"]["status"] == "PASS" and s0["review"]["migrated_from_v1"] is True
    assert s0["review"]["fingerprint"] == FP and "warnings" not in s0["review"] and "target" not in s0["review"]
    assert s0["submission"] == st.blank_slot()

    # 无 summary → STALE
    assert doc["S1"]["review"]["status"] == "STALE"
    assert doc["S1"]["review"]["stale_reason"] == "migrated_from_v1:no_summary"

    # 从没跑过 → 两槽空白、不打标
    assert doc["S2"] == {"review": st.blank_slot(), "submission": st.blank_slot()}

    # target=submission 的记录进 submission 槽，forced 保留
    assert doc["S2_5"]["submission"]["status"] == "FAIL"
    assert doc["S2_5"]["submission"]["forced"]["reason"] == "探针"
    assert doc["S2_5"]["review"] == st.blank_slot()

    # 阶段表里有、v1 里没有的阶段 → 空白
    assert doc["S8"] == {"review": st.blank_slot(), "submission": st.blank_slot()}
    assert any("S1" in n and "STALE" in n for n in notes)


def test_convert_refuses_v2_input(table):
    doc, _ = migrate.convert(v1_doc(), table)
    with pytest.raises(st.StageStateError):
        migrate.convert(doc, table)


def test_cli_migrates_backs_up_and_state_becomes_readable(tmp_project, table, capsys):
    root = tmp_project("real_t1")
    p = root / "台账" / "stages.json"
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(v1_doc(), ensure_ascii=False), encoding="utf-8")
    with pytest.raises(st.StateVersionError):
        st.read_state(root, table)

    assert migrate.main([]) == 0
    assert "已迁移为 v2" in capsys.readouterr().out
    assert json.loads((root / "台账" / "stages.v1.json").read_text(encoding="utf-8")) == v1_doc()
    state = st.read_state(root, table)
    assert state["S0"]["review"]["migrated_from_v1"] is True
    check("stages.v2.schema.json", json.loads(p.read_text(encoding="utf-8")))

    # v1 的 PASS 不冒充 v2 规则下的通过：status 判 STALE 并说明原因；下游同槽跟着失效
    cur = st.status(root=root, table=table)
    assert cur["S0"]["review"]["status"] == "STALE"
    assert cur["S0"]["review"]["stale_reason"] == "migrated_from_v1:fingerprint_v2"
    assert cur["S3"]["review"]["status"] == "STALE"

    # 再跑一次：已是 v2，什么都不做
    assert migrate.main([]) == 0
    assert "无需迁移" in capsys.readouterr().out


def test_cli_dry_run_writes_nothing(tmp_project, capsys):
    root = tmp_project("real_t1")
    p = root / "台账" / "stages.json"
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(v1_doc()), encoding="utf-8")
    before = p.read_bytes()
    assert migrate.main(["--dry-run", "--json"]) == 0
    assert p.read_bytes() == before
    assert json.loads(capsys.readouterr().out.split("（--dry-run")[0])["version"] == 2


def test_cli_without_state_file_exits_2(tmp_project, capsys):
    tmp_project("real_t1")
    assert migrate.main([]) == 2


def test_bad_v1_status_is_rejected(tmp_project, capsys):
    root = tmp_project("real_t1")
    p = root / "台账" / "stages.json"
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps({"S0": {"status": "绿了"}}), encoding="utf-8")
    assert migrate.main([]) == 2
    assert "不合法" in capsys.readouterr().err
