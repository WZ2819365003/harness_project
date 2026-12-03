"""证据台账：构建（`build_ledger.py`）+ 三层核验（`check_ledger.py`）。

正反都要有。变异一律在 tmp 副本上做（`tmp_project`），夹具原件只读。
规则名只用计划 §7 定稿表里的那些。
"""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from d2_helpers import (
    build,
    build_and_check,
    entry_of,
    exact_values,
    ledger_doc,
    ledger_path,
    make_project,
    patch_ledger,
    patch_spec,
    raw_values,
    rules,
    rules_for,
    run_script,
    spec_doc,
    spec_path,
    statuses,
    write_json,
)
from evidence_kit import ledger as L
from evidence_kit import metrics as M

SYN_EXACT = {
    "syn.mape.baseline": "0.0875",
    "syn.mape.current": "0.024166666666666666666666666666666666666666666666667",
    "syn.mape.delta": "-0.063333333333333333333333333333333333333333333333333",
    "syn.mape.pp": "-6.3333333333333333333333333333333333333333333333333",
    "syn.rows": "4",
}
SYN_RAW = {
    "syn.mape.baseline": "0.0875",
    "syn.mape.current": "0.0242",
    "syn.mape.delta": "-0.0633",
    "syn.mape.pp": "-6.3333",
    "syn.rows": "4",
}


# ——————————————————— 合成夹具正向（用例 4-0 / 22-0）———————————————————

def test_synthetic_five_keys_all_verified_with_expected_values(tmp_project):
    root = tmp_project("synthetic")
    doc = build(root)
    assert statuses(doc) == dict.fromkeys(SYN_EXACT, "verified")
    assert raw_values(doc) == SYN_RAW
    assert exact_values(doc) == SYN_EXACT


@pytest.mark.parametrize("target", ["review", "submission"])
def test_synthetic_check_ledger_is_clean(tmp_project, target):
    root = tmp_project("synthetic")
    code, result = build_and_check(root, target)
    assert (code, rules(result)) == (0, [])
    assert result["publication_eligible"] is True


def test_build_ledger_output_passes_ledger_schema(tmp_project):
    """产物必须过 `ledger.schema.json`（含 D2 在内存里补的 `exact_value` 扩展）。"""
    root = tmp_project("synthetic")
    doc = build(root)
    L.validate_against_schema(doc, "ledger.schema.json", what="生成的 ledger.json")


def test_build_ledger_records_spec_digest_and_computed_by(tmp_project):
    root = tmp_project("synthetic")
    doc = build(root)
    assert doc["spec_sha256"] == L.sha256_bytes(spec_path(root).read_bytes())
    delta = entry_of(doc, "syn.mape.delta")
    assert delta["computed_by"]["fn"] == "diff"
    assert delta["computed_by"]["upstream"] == ["syn.mape.current", "syn.mape.baseline"]


def test_computation_record_is_written_by_the_builder_not_by_hand(tmp_project):
    """`computation` 记录只能由 `build_ledger` 写——代理不得自填「人工已核验」。"""
    root = tmp_project("synthetic")
    doc = build(root)
    for key in ("syn.mape.baseline", "syn.mape.delta", "syn.rows"):
        recs = entry_of(doc, key)["verification_records"]
        comp = [r for r in recs if r["scope"] == "computation"]
        assert comp and all(r["who"] == "build_ledger" for r in comp), key


def test_derived_entry_inherits_source_scope_from_upstream(tmp_project):
    root = tmp_project("synthetic")
    doc = build(root)
    recs = entry_of(doc, "syn.mape.delta")["verification_records"]
    inherited = [r for r in recs if r["scope"] == "source"]
    assert inherited and "syn.mape.current" in inherited[0]["note"]


def test_nrows_entry_replaces_the_old_selector_read(tmp_project):
    """计划 §7-6：`syn.rows` 改走 `nrows(file)`，不再靠「直读 day 列最后一行」。"""
    root = tmp_project("synthetic")
    spec_entry = entry_of(spec_doc(root), "syn.rows")
    assert spec_entry["expression"] == {
        "fn": "nrows", "args": {"file": "data/synthetic_mape.csv"}
    }
    assert "selector" not in spec_entry["source"]
    assert entry_of(build(root), "syn.rows")["raw_value"] == "4"


# ——————————————————— 计算层（用例 4-7）———————————————————

def test_tampered_derived_exact_value_is_caught(tmp_project):
    root = tmp_project("synthetic")
    build(root)
    patch_ledger(root, "syn.mape.delta", exact_value="0.10049", raw_value="0.1005")
    code, result = run_script("check_ledger")
    assert code == 2
    assert rules_for(result, "syn.mape.delta") == ["computation_mismatch"]


def test_0_10004_vs_0_10049_display_precision_cannot_hide_it(tmp_project, tmp_path, monkeypatch):
    """显示精度 ≠ 计算精度：两者的 3 位显示都是 `0.100`，计算层按 Decimal 判不一致。"""
    csv_text = "item,v\na,0.30004\nb,0.20000\n"
    base = {
        "kind": "numeric", "value_kind": "value", "unit": "", "precision": 5,
        "allowed_views": ["decimal_3"], "metric_id": "m", "experiment_id": "E",
    }
    root = make_project(
        tmp_path, monkeypatch,
        files={"data/p.csv": csv_text},
        entries=[
            {**base, "key": "p.a",
             "source": {"path": "data/p.csv", "selector": {"row": {"item": "a"}, "col": "v"}}},
            {**base, "key": "p.b",
             "source": {"path": "data/p.csv", "selector": {"row": {"item": "b"}, "col": "v"}}},
            {**base, "key": "p.delta", "baseline_id": "E_base", "better": "higher",
             "derived_from": ["p.a", "p.b"],
             "expression": {"fn": "diff", "args": {"a": "key:p.a", "b": "key:p.b"}}},
        ],
    )
    doc = build(root)
    assert entry_of(doc, "p.delta")["exact_value"] == "0.10004"

    # 显示层看不出差别……
    assert M.quantize(Decimal("0.10004"), 3) == M.quantize(Decimal("0.10049"), 3)
    # ……计算层看得出。
    patch_ledger(root, "p.delta", exact_value="0.10049", raw_value="0.10049")
    code, result = run_script("check_ledger")
    assert code == 2
    assert rules_for(result, "p.delta") == ["computation_mismatch"]


def test_tampered_source_cell_value_is_caught(tmp_project):
    root = tmp_project("real_t1")
    build(root)
    patch_ledger(root, "t1.city_monthly.baseline", exact_value="18.725", raw_value="18.725")
    code, result = run_script("check_ledger")
    assert code == 2
    assert "computation_mismatch" in rules_for(result, "t1.city_monthly.baseline")


# ——————————————————— 类型规则（用例 4-1 / 4-2）———————————————————

def test_pp_entry_with_diff_is_value_kind_mismatch(tmp_project):
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.pp",
               expression={"fn": "diff", "args": {"a": "key:syn.mape.current",
                                                  "b": "key:syn.mape.baseline"}})
    code, result = build_and_check(root)
    assert code == 2
    assert rules_for(result, "syn.mape.pp") == ["value_kind_mismatch"]


def test_percent_cannot_be_derived_by_diff(tmp_project):
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.delta", value_kind="percent", allowed_views=["percent_1"])
    code, result = build_and_check(root)
    assert code == 2
    assert "value_kind_mismatch" in rules_for(result, "syn.mape.delta")


# ——————————————————— 视图（用例 4-4 / 4-5）———————————————————

@pytest.mark.parametrize("view", ["percent_9", "percent_1"])
def test_percent_view_on_percentage_point_is_not_allowed(tmp_project, view):
    """计划 §7-3：`percentage_point` 只允许 `decimal_N`。"""
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.pp", allowed_views=["decimal_2", view])
    code, result = build_and_check(root)
    assert code == 2
    assert rules_for(result, "syn.mape.pp") == ["view_not_allowed"]


def test_percent_view_on_count_is_not_allowed(tmp_project):
    root = tmp_project("synthetic")
    patch_spec(root, "syn.rows", allowed_views=["int", "percent_1"])
    code, result = build_and_check(root)
    assert code == 2
    assert rules_for(result, "syn.rows") == ["view_not_allowed"]


def test_int_view_on_ratio_is_not_allowed(tmp_project):
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.current", allowed_views=["decimal_4", "int"])
    code, result = build_and_check(root)
    assert code == 2
    assert rules_for(result, "syn.mape.current") == ["view_not_allowed"]


def test_delta_view_without_baseline_id_is_not_allowed(tmp_project):
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.current", allowed_views=["decimal_4", "delta"])
    code, result = build_and_check(root)
    assert code == 2
    assert rules_for(result, "syn.mape.current") == ["view_not_allowed"]


def test_missing_better_on_a_baseline_entry(tmp_project):
    root = tmp_project("synthetic")
    build(root)
    patch_ledger(root, "syn.mape.delta", better=None)
    code, result = run_script("check_ledger")
    assert code == 2
    assert "missing_better" in rules_for(result, "syn.mape.delta")


# ——————————————————— 来源层（用例 4-8 / 4-9）———————————————————

def test_source_sha_mismatch_when_the_csv_changes(tmp_project):
    root = tmp_project("synthetic")
    build(root)
    csv = root / "evidence" / "data" / "synthetic_mape.csv"
    csv.write_text(csv.read_text(encoding="utf-8").replace("4,120,108,118", "4,120,108,117"),
                   encoding="utf-8")
    code, result = run_script("check_ledger")
    assert code == 2
    assert "source_sha_mismatch" in rules(result)


def test_source_missing(tmp_project):
    root = tmp_project("synthetic")
    build(root)
    (root / "evidence" / "data" / "synthetic_mape.csv").unlink()
    code, result = run_script("check_ledger")
    assert code == 2
    assert "source_missing" in rules(result)


def _patch_selector(root: Path, key: str, row: dict) -> None:
    doc = ledger_doc(root)
    entry_of(doc, key)["source"]["selector"]["row"] = row
    write_json(ledger_path(root), doc)


def test_selector_no_match(tmp_project):
    root = tmp_project("real_t1")
    build(root)
    _patch_selector(root, "t1.city_monthly.baseline", {"序": "99"})
    code, result = run_script("check_ledger")
    assert code == 2
    assert "selector_no_match" in rules_for(result, "t1.city_monthly.baseline")


def test_selector_ambiguous(tmp_project):
    """行键必须唯一命中：`任务=地市` 在 six_items 里有两行。"""
    root = tmp_project("real_t1")
    build(root)
    _patch_selector(root, "t1.city_monthly.baseline", {"任务": "地市"})
    code, result = run_script("check_ledger")
    assert code == 2
    assert "selector_ambiguous" in rules_for(result, "t1.city_monthly.baseline")


def test_build_ledger_refuses_a_selector_that_matches_nothing(tmp_project):
    """构建期就该炸：算不出值不能悄悄写个空条目（退出码 2，不是 1）。"""
    root = tmp_project("real_t1")
    doc = spec_doc(root)
    entry_of(doc, "t1.city_monthly.baseline")["source"]["selector"]["row"] = {"序": "99"}
    write_json(spec_path(root), doc)
    code, result = run_script("build_ledger")
    assert code == 2 and result["execution_status"] == "error"


def test_original_repr_is_compared_verbatim(tmp_project):
    """`'+0.223'` 的加号也算内容，不做归一化。"""
    root = tmp_project("real_t1")
    build(root)
    assert entry_of(ledger_doc(root), "t1.abl.T1-02.platform_delta")["source"]["original_repr"] == "+0.223"
    doc = ledger_doc(root)
    entry_of(doc, "t1.abl.T1-02.platform_delta")["source"]["original_repr"] = "0.223"
    write_json(ledger_path(root), doc)
    code, result = run_script("check_ledger")
    assert code == 2
    assert "original_repr_mismatch" in rules_for(result, "t1.abl.T1-02.platform_delta")


def test_comment_prefix_keeps_the_header_from_being_a_comment_line(tmp_project):
    """真实 CSV 开头的 `#` 说明行不声明就会被当表头（计划 §4.2）。"""
    root = tmp_project("real_t1")
    csv = root / "evidence" / "data" / "six_items.csv"
    with_comment = L.read_table(csv, {"comment_prefix": "#"})
    without = L.read_table(csv, None)
    assert len(with_comment) == 6 and "序" in with_comment[0]
    assert "序" not in without[0]


# ——————————————————— 台账过期（用例 4-12）———————————————————

def test_missing_ledger_is_out_of_date(tmp_project):
    tmp_project("synthetic")
    code, result = run_script("check_ledger")
    assert code == 2
    assert rules(result) == ["ledger_out_of_date"]


def test_key_set_mismatch_is_out_of_date(tmp_project):
    root = tmp_project("synthetic")
    doc = build(root)
    doc["entries"] = [e for e in doc["entries"] if e["key"] != "syn.rows"]
    write_json(ledger_path(root), doc)
    code, result = run_script("check_ledger")
    assert code == 2
    assert rules(result) == ["ledger_out_of_date"]


def test_spec_changed_without_rebuild_is_out_of_date(tmp_project):
    root = tmp_project("synthetic")
    build(root)
    patch_spec(root, "syn.mape.current", label="【合成】改了个标签")
    code, result = run_script("check_ledger")
    assert code == 2
    assert rules(result) == ["ledger_out_of_date"]


# ——————————————————— 状态传播（用例 22）———————————————————

def test_mixed_upstream_keeps_derived_pending(tmp_project):
    """用例 22-1：删掉 baseline 的 source 记录 → 它 pending；delta 与 pp **不洗上游**。"""
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.baseline", verification_records=None)
    code, result = build_and_check(root)
    assert statuses(ledger_doc(root)) == {
        "syn.mape.baseline": "pending",
        "syn.mape.current": "verified",
        "syn.mape.delta": "pending",
        "syn.mape.pp": "pending",
        "syn.rows": "verified",
    }
    assert (code, rules(result)) == (0, [])  # pending 不是 check_ledger 的 finding


def test_quarantined_upstream_propagates(tmp_project):
    """用例 22-3：传播序 `quarantined > pending > verified`。"""
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.baseline", status="quarantined", quarantine_reason="测试用隔离")
    build(root)
    st = statuses(ledger_doc(root))
    assert st["syn.mape.baseline"] == st["syn.mape.delta"] == st["syn.mape.pp"] == "quarantined"
    assert st["syn.mape.current"] == "verified"


def test_computation_alone_does_not_promote(tmp_project):
    """用例 22-5：numeric 晋级要 source + computation 两者齐备。"""
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.baseline", verification_records=[
        {"who": "test", "when": "2026-09-22", "scope": "computation", "note": "只有计算层"}
    ])
    build(root)
    assert statuses(ledger_doc(root))["syn.mape.baseline"] == "pending"


def test_real_t1_delta_is_0_392_and_still_pending(tmp_project):
    """用例 22-4 / 计划 §4.2 的验收句：算得对，但不晋级。"""
    root = tmp_project("real_t1")
    doc = build(root)
    delta = entry_of(doc, "t1.city_monthly.delta")
    assert delta["raw_value"] == "0.392" and delta["exact_value"] == "0.392"
    assert delta["status"] == "pending"
    assert statuses(doc) == {
        "t1.city_monthly.baseline": "pending",
        "t1.city_monthly.final": "pending",
        "t1.city_monthly.delta": "pending",
        # 切片 2 §3A-A4：C2 的独立证据键，只有平台读数（source）→ pending
        "t1.abl.T1-01.platform_delta": "pending",
        "t1.abl.T1-02.platform_delta": "quarantined",
        "t1.abl.T1-20.offline_delta": "quarantined",
    }


@pytest.mark.parametrize("target", ["review", "submission"])
def test_real_t1_check_ledger_is_clean(tmp_project, target):
    """pending 与 quarantined 都是**登记在案**的状态，台账闸不因此报错（S1 照样 PASS）。"""
    root = tmp_project("real_t1")
    code, result = build_and_check(root, target)
    assert (code, rules(result)) == (0, [])


def test_hand_edited_status_is_caught(tmp_project):
    """把 pending 改成 verified 就能投稿？不能。"""
    root = tmp_project("real_t1")
    build(root)
    patch_ledger(root, "t1.city_monthly.delta", status="verified")
    code, result = run_script("check_ledger")
    assert code == 2
    assert "status_propagation_error" in rules_for(result, "t1.city_monthly.delta")


def test_worst_status_order():
    assert L.worst_status("verified", "pending") == "pending"
    assert L.worst_status("pending", "quarantined") == "quarantined"
    assert L.worst_status("verified", "verified") == "verified"
    assert L.worst_status() == "verified"


# ——————————————————— 核验记录相容性（block，D6 裁决 10）———————————————————
#
# 这两条原先断言 `verification_scope_incomplete`(warn)。Codex 实测出的假绿路径正是：
# `check_ledger` 只记 warn，`check_research_readiness` 却把同一条记录的 scope 计进了
# 主张覆盖——一条记录在一个闸里无效、在另一个闸里有效，等于没有判定。
# fable 裁决（`实施_第1轮_裁决.md` 第 10 条）改为 `invalid_verification_record`(block)。

def test_scope_incompatible_with_kind_is_blocked(tmp_project):
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.baseline", verification_records=[
        {"who": "test", "when": "2026-09-22", "scope": "derivation_checked", "note": "串了 kind"}
    ])
    code, result = build_and_check(root)
    assert code == 2
    assert rules(result) == ["invalid_verification_record"]
    assert statuses(ledger_doc(root))["syn.mape.baseline"] == "pending"


def test_stale_material_sha_does_not_count_toward_promotion(tmp_project):
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.baseline", verification_records=[
        {"who": "test", "when": "2026-09-22", "scope": "source", "material_sha256": "0" * 64}
    ])
    code, result = build_and_check(root)
    assert code == 2
    assert rules(result) == ["invalid_verification_record"]
    assert statuses(ledger_doc(root))["syn.mape.baseline"] == "pending"


# ——————————————————— 依赖图 ———————————————————

def test_topo_order_puts_upstream_first(tmp_project):
    root = tmp_project("synthetic")
    order = L.topo_order(spec_doc(root)["entries"])
    assert order.index("syn.mape.current") < order.index("syn.mape.delta")
    assert order.index("syn.mape.baseline") < order.index("syn.mape.pp")


def test_cycle_is_an_error():
    entries = [
        {"key": "a", "kind": "numeric", "derived_from": ["b"]},
        {"key": "b", "kind": "numeric", "derived_from": ["a"]},
    ]
    with pytest.raises(L.LedgerError) as exc:
        L.topo_order(entries)
    assert "循环依赖" in str(exc.value)


def test_unknown_upstream_key_is_an_error():
    with pytest.raises(L.LedgerError):
        L.topo_order([{"key": "a", "kind": "numeric", "derived_from": ["nope"]}])


def test_duplicate_key_is_an_error():
    with pytest.raises(L.LedgerError):
        L.topo_order([{"key": "a", "kind": "numeric"}, {"key": "a", "kind": "numeric"}])


def test_build_ledger_on_a_cyclic_spec_exits_2(tmp_path, monkeypatch):
    base = {"kind": "numeric", "value_kind": "value", "precision": 2,
            "allowed_views": ["decimal_2"]}
    make_project(tmp_path, monkeypatch, entries=[
        {**base, "key": "a", "derived_from": ["b"],
         "expression": {"fn": "diff", "args": {"a": "key:b", "b": "1"}}},
        {**base, "key": "b", "derived_from": ["a"],
         "expression": {"fn": "diff", "args": {"a": "key:a", "b": "1"}}},
    ])
    code, result = run_script("build_ledger")
    assert code == 2 and result["execution_status"] == "error"
