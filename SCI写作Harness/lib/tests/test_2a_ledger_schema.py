"""2A · A3 声明侧 / 产物侧核验记录拆分（切片 2 §3A-A3）。

`$defs.declared_verification_record` = `verification_record` 去掉 `inherited_from`（且
`not required inherited_from`），`ledger_spec` 的声明侧核验记录走它；`ledger.schema.json`
仍引 `verification_record`。于是：

- 声明侧写 `inherited_from` → `build_ledger` **在 schema 层**就拒（error 2），一字不写；
- 构建器写出的合法继承记录 → 台账照样过 `ledger.schema.json`（D8 实测过的「一收紧就把合法台账
  判坏」不再发生）。
"""
from __future__ import annotations

import json

import pytest

from d2_helpers import build, entry_of, ledger_path, patch_spec, run_script
from evidence_kit import ledger as L
from test_schemas import check, refute

DECLARED_INHERITED = {
    "who": "build_ledger", "when": "2026-09-23", "scope": "source",
    "inherited_from": ["syn.mape.current", "syn.mape.baseline"],
}


def test_defs_has_both_record_shapes():
    rec = {"who": "fable", "when": "2026-09-23", "scope": "source", "material_sha256": "0" * 64}
    check("$defs.schema.json", rec, "#/$defs/declared_verification_record")
    check("$defs.schema.json", rec, "#/$defs/verification_record")
    refute("$defs.schema.json", DECLARED_INHERITED, "#/$defs/declared_verification_record")
    check("$defs.schema.json", DECLARED_INHERITED, "#/$defs/verification_record")


def test_declared_inherited_from_is_rejected_by_build_ledger_at_schema_level(tmp_project):
    """反例：spec 里写继承标记 → build_ledger error 2，报的是 schema，不产台账。"""
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.delta", verification_records=[dict(DECLARED_INHERITED)])
    code, result = run_script("build_ledger")
    assert code == 2 and result["execution_status"] == "error"
    msg = result["findings"][0]["message"]
    assert "ledger_spec.schema.json" in msg and "inherited_from" in msg
    assert not ledger_path(root).exists()


def test_legal_ledger_with_inherited_records_still_validates(tmp_project):
    """正例：构建器生成的继承记录照样过 ledger.schema.json（real_t1 与 synthetic 的派生键都有）。"""
    for fixture, key in (("synthetic", "syn.mape.delta"), ("real_t1", "t1.city_monthly.delta")):
        root = tmp_project(fixture, as_name=f"{fixture}_a3")
        doc = build(root)
        inherited = [r for r in entry_of(doc, key)["verification_records"] if r.get("inherited_from")]
        assert inherited, (fixture, key)
        check("ledger.schema.json", doc)
        code, result = run_script("check_ledger")
        assert code == 0 and result["findings"] == [], (fixture, result)


def test_spec_fixtures_still_validate():
    from pathlib import Path

    fixtures = Path(__file__).resolve().parent / "fixtures"
    for name in ("synthetic", "real_t1", "dag"):
        check("ledger_spec.schema.json",
              json.loads((fixtures / name / "evidence" / "ledger_spec.json").read_text(encoding="utf-8")))


def test_pending_schema_extensions_are_cleared_but_the_mechanism_stays():
    """切片 1 登记的三处 schema 扩展都已落盘；机制（登记 + 补丁函数）保留，当前为空。"""
    assert L.PENDING_SCHEMA_EXTENSIONS == {}
    assert L._SCHEMA_PATCHES == {}
    contents = {"$defs": {"x": 1}}
    assert L._patch_schema("$defs.schema.json", contents) is contents and contents == {"$defs": {"x": 1}}
