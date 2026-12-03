"""D7 修复轮 2 · 台账核验记录（Codex 实施审查第 2 轮问题 2 / 3）。

问题 2：D6 把**声明字段**改成了以 spec 为真源，却漏了 `verification_records` 与状态——
状态重算仍拿 `ledger.json` 自带的核验记录当输入。于是：把 spec 里的来源记录删掉重建
（证据落到 pending），再往 `ledger.json` 里补一条来源记录、把状态改成 `verified`，
`check_ledger` 退 **0、无 rule** —— 待核验的台账把自己晋级了。

问题 3：D6 的「有效记录」只在**写了** `material_sha256` 时才核它对不对；
删掉这个字段就绕过去了。一条没有材料的 `generalization` 记录照样计进主张覆盖。

裁决（第 2 轮第 2/3 条）：
- 核验记录以 spec 为声明真源：ledger 的记录必须 == spec 声明 ∪ `who: build_ledger` 的
  `computation` ∪ 带 `inherited_from` 的继承 `source`；多出/缺少/改动 → `spec_ledger_mismatch`。
  状态一律从 spec 重算再与 ledger 比对。
- 人工核验记录**必须**带 `material_sha256` 且命中已登记材料；例外只有上面两种自动记录，
  否则 `invalid_verification_record`。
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
    patch_spec,
    rules,
    rules_for,
    run_script,
    spec_doc,
    spec_path,
    statuses,
    write_json,
)

#: `synthetic/evidence/data/synthetic_mape.csv` 的真实摘要（夹具里已登记的材料）。
SYN_CSV_SHA = "218997666e2f34741ef5f0e5847fb3c7814dbb505efc7c9d438f28212be45115"


def forged_source_record(note: str = "伪造：spec 里没有这条") -> dict:
    """一条**看起来完全合法**的来源记录：材料摘要就是台账登记过的那份 CSV。"""
    return {
        "who": "fable", "when": "2026-09-22", "scope": "source",
        "material_sha256": SYN_CSV_SHA, "note": note,
    }


# ——————————————————— 问题 2：ledger 自带的核验记录不能自证晋级 ———————————————————

def test_d7_2_forged_records_in_the_ledger_cannot_promote_pending_evidence(tmp_project):
    """问题 2 的原样复现：spec 删掉 baseline 的来源记录 → 重建 → 只往 ledger 补记录并改状态。"""
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.baseline", verification_records=[])
    built = build(root)
    assert statuses(built)["syn.mape.baseline"] == "pending", built

    doc = ledger_doc(root)
    for key in ("syn.mape.baseline", "syn.mape.delta", "syn.mape.pp"):
        entry = entry_of(doc, key)
        entry["verification_records"] = list(entry.get("verification_records", [])) + [
            forged_source_record()
        ]
        entry["status"] = "verified"
    write_json(ledger_path(root), doc)

    code, result = run_script("check_ledger")
    assert code == 2, result
    assert "spec_ledger_mismatch" in rules_for(result, "syn.mape.baseline"), result


def test_d7_2_laundering_a_builder_record_into_a_human_one_is_caught(tmp_project):
    """另一面：自动写入的 `computation` 记录被改签成人工复核。

    值、状态、声明字段一个字没动，只把 `who: build_ledger` 改成 `who: fable`——
    设计稿 §3.3 的「正文代理不得自填 who=人名」就是这么被绕过去的。
    记录集合是产物，声明在 spec 里；改动一个字段也是不一致。
    """
    root = tmp_project("synthetic")
    build(root)
    doc = ledger_doc(root)
    for rec in entry_of(doc, "syn.mape.current")["verification_records"]:
        if rec.get("scope") == "computation":
            rec["who"] = "fable"
            rec["note"] = "人工复核过（伪造署名）"
    write_json(ledger_path(root), doc)

    code, result = run_script("check_ledger")
    assert code == 2, result
    assert "spec_ledger_mismatch" in rules_for(result, "syn.mape.current"), result


def test_d7_2_status_is_recomputed_from_the_spec_not_from_the_ledger(tmp_project):
    """状态从 spec 重算：ledger 把 pending 洗成 verified，记录一个字不动也要拦住。"""
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.baseline", verification_records=[])
    build(root)
    doc = ledger_doc(root)
    for key in ("syn.mape.baseline", "syn.mape.delta", "syn.mape.pp"):
        entry_of(doc, key)["status"] = "verified"
    write_json(ledger_path(root), doc)

    code, result = run_script("check_ledger")
    assert code == 2, result
    assert "status_propagation_error" in rules_for(result, "syn.mape.baseline"), result


@pytest.mark.parametrize("target", ["review", "submission"])
def test_d7_2_a_freshly_built_ledger_has_no_record_mismatch(tmp_project, target):
    """正向：`build_ledger` 刚生成的记录集合与 spec 相符，不许误报。"""
    root = tmp_project("synthetic")
    code, result = build_and_check(root, target)
    assert (code, rules(result)) == (0, []), result


def test_d7_2_real_project_fixture_is_also_clean(tmp_project):
    """正向 2：real_t1（有继承 `source` 的派生条目）同样不许误报。"""
    root = tmp_project("real_t1")
    code, result = build_and_check(root)
    assert (code, rules(result)) == (0, []), result


# ——————————————————— 问题 3：人工核验记录必须绑已登记材料 ———————————————————

NO_MATERIAL_GENERALIZATION = {
    "who": "fable", "when": "2026-09-22", "scope": "generalization",
    "note": "人工核验记录，但没有写 material_sha256",
}


def _declare_bad_generalization(root, key: str = "syn.mape.delta") -> None:
    """把一条**没有材料摘要**的人工记录写进 spec（写进 spec 才与问题 2 解耦）。"""
    doc = spec_doc(root)
    entry_of(doc, key)["verification_records"] = [dict(NO_MATERIAL_GENERALIZATION)]
    write_json(spec_path(root), doc)


def test_d7_3_manual_record_without_material_digest_is_invalid(tmp_project):
    """问题 3 上半：删掉 `material_sha256` 就绕过了 D6 的有效记录检查。"""
    root = tmp_project("synthetic")
    _declare_bad_generalization(root)
    code, result = build_and_check(root)
    assert code == 2, result
    assert "invalid_verification_record" in rules_for(result, "syn.mape.delta"), result


def test_d7_3_manual_source_record_without_material_digest_is_invalid(tmp_project):
    """同一条的另一面：人工写的 `source` 记录也必须绑材料（继承的那条才可省）。"""
    root = tmp_project("synthetic")
    doc = spec_doc(root)
    entry_of(doc, "syn.mape.current")["verification_records"] = [
        {"who": "fable", "when": "2026-09-22", "scope": "source", "note": "没有材料摘要"}
    ]
    write_json(spec_path(root), doc)
    code, result = build_and_check(root)
    assert code == 2, result
    assert "invalid_verification_record" in rules_for(result, "syn.mape.current"), result


def test_d7_3_readiness_does_not_count_a_record_without_material(tmp_project, b2_review_inputs):
    """问题 3 下半：readiness 把这条无材料记录计进了主张覆盖 —— 该报的 `scope_incomplete` 没报。"""
    import scripts.check_research_readiness as readiness

    root = tmp_project("synthetic")
    b2_review_inputs(root)
    _declare_bad_generalization(root)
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
    assert "scope:C_syn:syn.mape.delta" in {g["gap_id"] for g in payload["gaps"]}, payload


def test_d7_3_builder_records_stay_exempt(tmp_project):
    """正向：`who: build_ledger` 的 `computation` 与带 `inherited_from` 的 `source`
    本来就没有材料可绑，必须继续算有效，否则每个派生条目都会被误判。"""
    root = tmp_project("real_t1")
    built = build(root)
    delta = entry_of(built, "t1.city_monthly.delta")
    scopes = {r["scope"] for r in delta["verification_records"]}
    assert scopes == {"source", "computation"}, delta
    assert all("material_sha256" not in r for r in delta["verification_records"]), delta
    code, result = run_script("check_ledger")
    assert (code, rules(result)) == (0, []), result
