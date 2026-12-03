"""D6 修复轮 · 台账侧的假绿反例（Codex 实施审查第 1 轮问题 2 / 3 / 6 / 7 / 10）。

每条都是 Codex 在项目副本上实测出的**假绿路径**：闸返 0、没有 rule，而被测的东西
其实已经被篡改或根本没核过。裁决见 `docs/codex审查/实施_第1轮_裁决.md`，
任务卡见计划 §11。

变异一律在 tmp 副本上做（`conftest.tmp_project`），夹具原件只读。
"""
from __future__ import annotations

import io
import json

import pytest

from core.protocol import gate_main
from d2_helpers import (
    build,
    build_and_check,
    entry_of,
    ledger_doc,
    ledger_path,
    patch_ledger,
    patch_spec,
    rules,
    rules_for,
    run_script,
    spec_doc,
    spec_path,
    statuses,
    write_json,
)
from evidence_kit import ledger as L


def resync_spec_digest(root) -> None:
    """spec 改过之后把 ledger 里记的 `spec_sha256` 同步过去。

    不同步的话 `ledger_out_of_date` 会先命中并提前返回，后面那条规则就永远验不到——
    这里要验的正是「spec 与 ledger 都被改过、摘要还对得上」时闸还能不能看出问题。
    """
    doc = ledger_doc(root)
    doc["spec_sha256"] = L.sha256_bytes(spec_path(root).read_bytes())
    write_json(ledger_path(root), doc)


# ——————————————————— 问题 2：ledger.json 里的算式被篡改 ———————————————————

def test_d6_2_tampered_expression_in_ledger_is_caught(tmp_project):
    """问题 2：只改 `ledger.json`——算式改成 `diff(9.999, 0)`，两个值跟着改，spec 不动。

    计算层核的是「篡改后的算式自身是否自洽」，当然自洽。声明真源是 spec，
    逐字段比对才拦得住（`spec_ledger_mismatch`）。
    """
    root = tmp_project("synthetic")
    build(root)
    patch_ledger(
        root, "syn.mape.delta",
        expression={"fn": "diff", "args": {"a": "9.999", "b": "0"}},
        exact_value="9.999", raw_value="9.999",
    )
    code, result = run_script("check_ledger")
    assert code == 2, result
    assert "spec_ledger_mismatch" in rules_for(result, "syn.mape.delta")


def test_d6_2_tampered_declared_field_in_ledger_is_caught(tmp_project):
    """同一条的另一面：口径字段（`metric_id`）被改，值一个字没动。"""
    root = tmp_project("synthetic")
    build(root)
    patch_ledger(root, "syn.mape.current", metric_id="rmse")
    code, result = run_script("check_ledger")
    assert code == 2, result
    assert "spec_ledger_mismatch" in rules_for(result, "syn.mape.current")


def test_d6_2_faithful_ledger_has_no_spec_mismatch(tmp_project):
    """正向：`build_ledger` 刚生成的台账逐字段与 spec 相符，不许误报。"""
    root = tmp_project("synthetic")
    code, result = build_and_check(root)
    assert (code, rules(result)) == (0, []), result


# ——————————————————— 问题 3：expression 的实际依赖 ≠ derived_from ———————————————————

def test_d6_3_expression_dependency_not_in_derived_from_is_caught(tmp_project):
    """问题 3：`derived_from` 只留 current，`expression` 仍引 baseline。

    传播只看 `derived_from` 的话，baseline 变 pending 而 delta 照样 verified——
    实际计算依赖被 pending 的上游洗白了。
    """
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.delta", derived_from=["syn.mape.current"])
    patch_spec(root, "syn.mape.baseline", verification_records=None)
    code, result = build_and_check(root)
    assert code == 2, result
    assert "dependency_mismatch" in rules_for(result, "syn.mape.delta")
    assert statuses(ledger_doc(root))["syn.mape.delta"] == "pending", "派生不洗上游"


def test_d6_3_extra_declared_dependency_is_also_caught(tmp_project):
    """反过来：`derived_from` 多列一个 expression 根本没用的键，同样是依赖表错。"""
    root = tmp_project("synthetic")
    patch_spec(
        root, "syn.mape.delta",
        derived_from=["syn.mape.current", "syn.mape.baseline", "syn.rows"],
    )
    code, result = build_and_check(root)
    assert code == 2, result
    assert "dependency_mismatch" in rules_for(result, "syn.mape.delta")


# ——————————————————— 问题 6：来源目录越界 ———————————————————

def _move_csv_out_of_data(root) -> None:
    src = root / "evidence" / "data" / "synthetic_mape.csv"
    dst = root / "evidence" / "predictions" / "synthetic_mape.csv"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(src.read_bytes())
    src.unlink()
    doc = spec_doc(root)
    for e in doc["entries"]:
        if "source" in e:
            e["source"]["path"] = "predictions/synthetic_mape.csv"
        args = (e.get("expression") or {}).get("args") or {}
        if "file" in args:
            args["file"] = "predictions/synthetic_mape.csv"
    write_json(spec_path(root), doc)


def test_d6_6_build_ledger_refuses_a_source_outside_data_dir(tmp_project):
    """问题 6：`evidence/predictions/` 下的来源不进 S1 指纹——改了数据不会失效。

    MVP 的裁决是把来源目录钉死在 `evidence/data/`，构建器当场拒绝越界声明。
    """
    root = tmp_project("synthetic")
    _move_csv_out_of_data(root)
    code, result = run_script("build_ledger")
    assert code == 2, result
    assert result["execution_status"] == "error"
    assert "evidence/data" in json.dumps(result, ensure_ascii=False)


def test_d6_6_check_ledger_blocks_a_source_outside_data_dir(tmp_project):
    """已经落盘的越界台账也要拦（有人手写或从旧版本继承过来）。"""
    root = tmp_project("synthetic")
    build(root)
    _move_csv_out_of_data(root)
    doc = ledger_doc(root)
    for e in doc["entries"]:
        if "source" in e:
            e["source"]["path"] = "predictions/synthetic_mape.csv"
        args = (e.get("expression") or {}).get("args") or {}
        if "file" in args:
            args["file"] = "predictions/synthetic_mape.csv"
    write_json(ledger_path(root), doc)
    resync_spec_digest(root)
    code, result = run_script("check_ledger")
    assert code == 2, result
    assert "source_outside_data_dir" in rules(result)


# ——————————————————— 问题 7：ledger.json 不做完整结构校验 ———————————————————

def test_d6_7_missing_source_sha_is_schema_invalid(tmp_project):
    """问题 7 上半：删掉 `source.sha256` —— 实际不过 `ledger.schema.json`，闸却返 0。"""
    root = tmp_project("real_t1")
    build(root)
    doc = ledger_doc(root)
    entry_of(doc, "t1.city_monthly.baseline")["source"].pop("sha256")
    write_json(ledger_path(root), doc)
    code, result = run_script("check_ledger")
    assert code == 2, result
    assert "ledger_schema_invalid" in rules(result)


def test_d6_7_missing_exact_value_is_blocked(tmp_project):
    """问题 7 下半：删掉派生条目的 `exact_value` —— 违反 §7-5 的双值产物约定。"""
    root = tmp_project("real_t1")
    build(root)
    patch_ledger(root, "t1.city_monthly.delta", exact_value=None)
    code, result = run_script("check_ledger")
    assert code == 2, result
    assert "ledger_schema_invalid" in rules_for(result, "t1.city_monthly.delta")


def test_d6_7_missing_raw_value_is_blocked(tmp_project):
    root = tmp_project("real_t1")
    build(root)
    patch_ledger(root, "t1.city_monthly.delta", raw_value=None)
    code, result = run_script("check_ledger")
    assert code == 2, result
    assert "ledger_schema_invalid" in rules(result)


# ——————————————————— 问题 10：无效核验记录被另一闸计入覆盖 ———————————————————

GENERALIZATION_BAD = {
    "who": "test", "when": "2026-09-22", "scope": "generalization",
    "material_sha256": "0" * 64, "note": "材料摘要对不上任何已登记材料",
}


def _add_bad_generalization(root) -> None:
    doc = spec_doc(root)
    entry = entry_of(doc, "syn.mape.delta")
    entry["verification_records"] = [dict(GENERALIZATION_BAD)]
    write_json(spec_path(root), doc)


def test_d6_10_invalid_verification_record_is_blocked(tmp_project):
    """问题 10 上半：材料摘要对不上任何登记材料的记录 —— 只记 warn 太轻，必须 block。"""
    root = tmp_project("synthetic")
    _add_bad_generalization(root)
    code, result = build_and_check(root)
    assert code == 2, result
    assert "invalid_verification_record" in rules_for(result, "syn.mape.delta")


def test_d6_10_readiness_does_not_count_an_invalid_record(tmp_project, b2_review_inputs):
    """问题 10 下半：readiness 直接收 scope 字符串，把别的闸判无效的记录计入了主张覆盖。"""
    import scripts.check_research_readiness as readiness

    root = tmp_project("synthetic")
    b2_review_inputs(root)
    _add_bad_generalization(root)
    build(root)
    claims_f = root / "config" / "claims.json"
    doc = json.loads(claims_f.read_text(encoding="utf-8"))
    doc["claims"][0]["required_verification_scopes"] = ["source", "computation", "generalization"]
    claims_f.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    buf = io.StringIO()
    code = gate_main(readiness.main, ["--target", "review", "--json"], stream=buf)
    payload = json.loads(buf.getvalue())
    assert code == 1, payload
    assert "scope_incomplete" in [f["rule"] for f in payload["findings"]], payload
    assert "scope:C_syn:syn.mape.delta" in {g["gap_id"] for g in payload["gaps"]}


@pytest.mark.parametrize("target", ["review", "submission"])
def test_d6_10_valid_records_still_promote(tmp_project, target):
    """正向：合法记录照旧计入晋级，不许把正常项目误判成无效核验。"""
    root = tmp_project("synthetic")
    code, result = build_and_check(root, target)
    assert (code, rules(result)) == (0, []), result
    assert set(statuses(ledger_doc(root)).values()) == {"verified"}
