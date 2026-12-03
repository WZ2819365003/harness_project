"""D8 修复轮 3 · 继承来源记录（Codex 实施审查第 3 轮问题 1）。

D7 给「带 `inherited_from` 的 source 记录」开了一个豁免口：这种记录核的是**上游那份
材料**，所以可以没有自己的 `material_sha256`。D7 的判定却只问「标记非空」——于是
Codex 第 3 轮实测的绕法是：在 **spec** 里把 baseline 的来源记录换成
`who=fable、scope=source、inherited_from=["DOES_NOT_EXIST"]`、不给任何材料摘要，
重建后 `check_ledger` 在 review / submission 都退 **0、无 rule、eligible=true**，
baseline / delta / pp 三个键全是 verified。一个不存在的键把一条人工记录洗成了合法继承。

裁决（第 3 轮第 1 条）：

- 继承记录**只能由 `build_ledger` 生成**（`who: build_ledger`），`inherited_from`
  必须 == 本条目**实际依赖键**里拥有**有效 source 记录**的上游；
- spec 里出现 `inherited_from` → `spec_ledger_mismatch`（声明里写不出继承）；
- ledger 里的继承记录与重推不符、或指向不存在 / 无有效 source 的键 →
  `invalid_verification_record`。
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
    statuses,
    write_json,
)

#: 指向一个根本不存在的键的「继承」记录：没有材料摘要，全靠标记非空换豁免。
DANGLING_INHERITED = {
    "who": "fable", "when": "2026-09-22", "scope": "source",
    "inherited_from": ["DOES_NOT_EXIST"],
    "note": "伪造：用一个不存在的上游键换掉材料摘要",
}


def builder_inherited(*keys: str) -> dict:
    """一条**签着构建器名字**的继承记录（手写进台账的形）。"""
    return {
        "who": "build_ledger", "when": "2026-09-22", "scope": "source",
        "inherited_from": list(keys), "note": "手写进台账的继承记录",
    }


# ————————————— spec 侧：声明里写不出继承 —————————————
#
# 切片 2 §3A-A3 把这一关前移到 **schema 层**：`ledger_spec` 的核验记录走
# `$defs/declared_verification_record`（禁 `inherited_from`），`build_ledger` 读 spec 时
# 就判 error 2、一个字都不写；`check_ledger` 同样先过 spec schema → error 2。
# D8 原来断言的是「build 照写、check 报 spec_ledger_mismatch」，那是 schema 还没收紧时的口径。


def _schema_rejects_inherited_from(result: dict) -> bool:
    return (
        result["execution_status"] == "error"
        and any("inherited_from" in f["message"] for f in result["findings"])
    )


def test_d8_1_a_dangling_inheritance_marker_in_the_spec_is_caught(tmp_project):
    """问题 1 的原样复现：spec 的 baseline 来源记录换成指向不存在键的「继承」记录。"""
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.baseline", verification_records=[dict(DANGLING_INHERITED)])
    code, result = run_script("build_ledger")
    assert code == 2, result
    assert _schema_rejects_inherited_from(result), result


def test_d8_1_a_dangling_inheritance_marker_does_not_promote_the_evidence(tmp_project):
    """同一条的要害：豁免换来的 verified 才是真正的假绿——schema 层拒绝后根本不产台账。"""
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.baseline", verification_records=[dict(DANGLING_INHERITED)])
    code, _ = run_script("build_ledger")
    assert code == 2
    assert not ledger_path(root).exists()


@pytest.mark.parametrize("target", ["review", "submission"])
def test_d8_1_a_dangling_inheritance_marker_blocks_both_targets(tmp_project, target):
    """两个目标都 2：先用干净 spec 建出台账，再往 spec 里塞继承标记 → `check_ledger` 过 spec schema 即 2。"""
    root = tmp_project("synthetic")
    build(root)
    patch_spec(root, "syn.mape.baseline", verification_records=[dict(DANGLING_INHERITED)])
    code, result = run_script("check_ledger", ["--target", target])
    assert code == 2, result
    assert _schema_rejects_inherited_from(result), result


def test_d8_1_even_a_well_aimed_inheritance_marker_in_the_spec_is_a_mismatch(tmp_project):
    """更隐蔽的一形：spec 里那条继承记录**签着构建器的名、指着真实上游**。

    它与构建器自己生成的那条一字不差，D7 的记录集合比对看不出差别。继承是**推**出来的，
    不是**声明**出来的：声明里出现 `inherited_from` 就是越权——现在 schema 层就拒。
    """
    root = tmp_project("synthetic")
    patch_spec(
        root, "syn.mape.delta",
        verification_records=[builder_inherited("syn.mape.current", "syn.mape.baseline")],
    )
    code, result = run_script("build_ledger")
    assert code == 2, result
    assert _schema_rejects_inherited_from(result), result


# ————————————— ledger 侧：继承记录必须与重推一致 —————————————

def _retarget_inheritance(root, key: str, *keys: str) -> dict:
    """把**已生成的** ledger.json 里某条的继承记录改指别处。"""
    doc = ledger_doc(root)
    entry = entry_of(doc, key)
    hit = [r for r in entry["verification_records"] if r.get("inherited_from")]
    assert hit, f"{key} 没有继承记录（夹具改过？）：{entry['verification_records']}"
    hit[0]["inherited_from"] = list(keys)
    write_json(ledger_path(root), doc)
    return doc


def test_d8_1_inheritance_pointing_at_a_valid_but_unrelated_key_is_invalid(tmp_project):
    """手改台账：继承记录改指 `syn.rows` —— 真实存在、也有有效来源记录，但**不是本条的依赖**。"""
    root = tmp_project("synthetic")
    build(root)
    _retarget_inheritance(root, "syn.mape.delta", "syn.rows")
    code, result = run_script("check_ledger")
    assert code == 2, result
    assert "invalid_verification_record" in rules_for(result, "syn.mape.delta"), result


def test_d8_1_inheritance_pointing_at_a_missing_key_is_invalid(tmp_project):
    """手改台账：继承记录改指一个不存在的键。"""
    root = tmp_project("synthetic")
    build(root)
    _retarget_inheritance(root, "syn.mape.delta", "DOES_NOT_EXIST")
    code, result = run_script("check_ledger")
    assert code == 2, result
    assert "invalid_verification_record" in rules_for(result, "syn.mape.delta"), result


def test_d8_1_an_inheritance_record_on_a_source_entry_is_invalid(tmp_project):
    """没有任何依赖的来源条目上凭空多一条继承记录：没有上游可继承，这条一定无效。"""
    root = tmp_project("synthetic")
    build(root)
    doc = ledger_doc(root)
    entry = entry_of(doc, "syn.mape.current")
    entry["verification_records"].append(builder_inherited("syn.rows"))
    write_json(ledger_path(root), doc)
    code, result = run_script("check_ledger")
    assert code == 2, result
    assert "invalid_verification_record" in rules_for(result, "syn.mape.current"), result


def test_d8_1_inheriting_from_an_upstream_without_a_source_record_is_invalid(tmp_project):
    """手改台账：继承记录指着**真实依赖**，但那个上游自己没有有效来源记录。

    「继承自上游那份材料」的前提是上游真核过一份材料；上游都没核过，继承就是无中生有。
    """
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.current", verification_records=[])
    build(root)
    doc = ledger_doc(root)
    entry_of(doc, "syn.mape.delta")["verification_records"].append(
        builder_inherited("syn.mape.current", "syn.mape.baseline")
    )
    write_json(ledger_path(root), doc)
    code, result = run_script("check_ledger")
    assert code == 2, result
    assert "invalid_verification_record" in rules_for(result, "syn.mape.delta"), result


def test_d8_1_readiness_does_not_count_a_hand_written_inheritance(tmp_project, b2_review_inputs):
    """另一个闸的同一条：`check_research_readiness` 只读 `ledger.json`。

    spec 里删掉 `syn.mape.current` 的来源记录后，delta 就**没有**可继承的来源层了
    （上游自己都没有）。此时往台账里手写一条签着构建器名、指向 `syn.rows` 的继承记录，
    D7 的判定会认它有效，`scope_incomplete` 该报没报——`check_ledger` 判过无效的记录
    在另一个闸里被算进主张覆盖，等于没有判定。
    """
    import scripts.check_research_readiness as readiness

    root = tmp_project("synthetic")
    b2_review_inputs(root)
    patch_spec(root, "syn.mape.current", verification_records=[])
    build(root)
    doc = ledger_doc(root)
    entry_of(doc, "syn.mape.delta").setdefault("verification_records", []).append(
        builder_inherited("syn.rows")
    )
    write_json(ledger_path(root), doc)

    buf = io.StringIO()
    code = gate_main(readiness.main, ["--target", "review", "--json"], stream=buf)
    payload = json.loads(buf.getvalue())
    assert code == 1, payload
    assert "scope_incomplete" in [f["rule"] for f in payload["findings"]], payload
    assert "scope:C_syn:syn.mape.delta" in {g["gap_id"] for g in payload["gaps"]}, payload


# ————————————— 正向：构建器自己推出来的继承记录照旧有效 —————————————

@pytest.mark.parametrize("fixture", ["synthetic", "real_t1"])
@pytest.mark.parametrize("target", ["review", "submission"])
def test_d8_1_freshly_built_ledgers_stay_clean(tmp_project, fixture, target):
    """两份夹具刚建出来的台账一条 rule 都不许有（继承记录是它们的正常形态）。"""
    root = tmp_project(fixture)
    code, result = build_and_check(root, target)
    assert (code, rules(result)) == (0, []), result


def test_d8_1_the_builder_writes_the_actual_dependency_keys(tmp_project):
    """继承记录的 `inherited_from` == 本条目的实际依赖键（`derived_from` ∪ expression 引用）。"""
    root = tmp_project("synthetic")
    built = build(root)
    delta = entry_of(built, "syn.mape.delta")
    inherited = [r for r in delta["verification_records"] if r.get("inherited_from")]
    assert len(inherited) == 1, delta
    assert inherited[0]["who"] == "build_ledger", inherited
    assert inherited[0]["inherited_from"] == ["syn.mape.current", "syn.mape.baseline"], inherited


def test_d8_1_an_upstream_without_a_source_record_stops_the_inheritance(tmp_project):
    """上游自己都没有有效来源记录时，不生成继承记录（也就无从继承 source 范围）。"""
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.current", verification_records=[])
    built = build(root)
    delta = entry_of(built, "syn.mape.delta")
    assert [r for r in delta["verification_records"] if r.get("inherited_from")] == [], delta
    assert {r["scope"] for r in delta["verification_records"]} == {"computation"}, delta
