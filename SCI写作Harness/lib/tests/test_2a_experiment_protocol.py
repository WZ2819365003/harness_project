"""2A · A4 实验协议闸 `check_experiment_protocol.py`（切片 2 §3A-A4 / §6A-5）+ C2 独立证据键。

每条规则一正一反；夹具：synthetic（E_base/E_cur，同一 evaluation 池）与 real_t1
（E_baseline/E_final/E_T1_01/E_T1_01_pre + selection 池 E_T1_04_w_sweep + 两条隔离键的实验）。
"""
from __future__ import annotations

import json

import pytest

from d2_helpers import build, entry_of, read_json, rules, run_script, write_json

GATE = "check_experiment_protocol"


def exp_path(root):
    return root / "config" / "experiments.json"


def mutate(root, eid, **fields):
    doc = read_json(exp_path(root))
    for e in doc["experiments"]:
        if e["experiment_id"] == eid:
            for k, v in fields.items():
                if v is None and k not in ("baseline_id",):
                    e.pop(k, None)
                else:
                    e[k] = v
            write_json(exp_path(root), doc)
            return doc
    raise KeyError(eid)


@pytest.fixture
def syn(tmp_project):
    root = tmp_project("synthetic")
    build(root)
    return root


@pytest.fixture
def t1(tmp_project):
    root = tmp_project("real_t1")
    build(root)
    return root


@pytest.mark.parametrize("target", ["review", "submission"])
@pytest.mark.parametrize("fixture", ["synthetic", "real_t1"])
def test_fixtures_pass(tmp_project, fixture, target):
    root = tmp_project(fixture)
    build(root)
    code, result = run_script(GATE, ["--target", target])
    assert (code, rules(result)) == (0, []), result


def test_gate_is_read_only(t1):
    before = {p: p.read_bytes() for p in t1.rglob("*") if p.is_file()}
    run_script(GATE)
    assert {p: p.read_bytes() for p in t1.rglob("*") if p.is_file()} == before


@pytest.mark.parametrize("target", ["review", "submission"])
def test_experiments_missing_blocks(syn, target):
    exp_path(syn).unlink()
    code, result = run_script(GATE, ["--target", target])
    assert code == 2 and rules(result) == ["experiments_missing"]


def test_ledger_missing_is_an_execution_error(tmp_project):
    tmp_project("synthetic")                       # 没跑 build_ledger
    code, result = run_script(GATE)
    assert code == 2 and result["execution_status"] == "error"


@pytest.mark.parametrize("breakage", ["no_purpose", "bad_purpose", "not_json", "duplicate_id", "bad_date"])
def test_schema_invalid_blocks(syn, breakage):
    if breakage == "no_purpose":
        mutate(syn, "E_cur", purpose=None)
    elif breakage == "bad_purpose":
        mutate(syn, "E_cur", purpose="tuning")
    elif breakage == "not_json":
        exp_path(syn).write_text("{坏", encoding="utf-8")
    elif breakage == "duplicate_id":
        doc = read_json(exp_path(syn))
        doc["experiments"].append(dict(doc["experiments"][0]))
        write_json(exp_path(syn), doc)
    elif breakage == "bad_date":
        mutate(syn, "E_cur", forecast_origin="下个月初")
    code, result = run_script(GATE)
    assert code == 2 and "experiment_schema_invalid" in rules(result), result


def test_information_after_origin_blocks(syn):
    doc = mutate(syn, "E_cur", information_set=[
        {"source": "【合成】预测日的实测负荷", "available_at": "2026-01-02", "note": None},
    ])
    code, result = run_script(GATE)
    assert code == 2 and rules(result) == ["information_after_origin"]
    hit = result["findings"][0]
    assert hit["extra"] == {"experiment_id": "E_cur", "source": "【合成】预测日的实测负荷",
                            "available_at": "2026-01-02", "forecast_origin": "2026-01-01"}


@pytest.mark.parametrize("available, origin, bad", [
    ("2026-01-01", "2026-01-01", False),                      # 同一天：不晚于起点
    ("2026-01-01T23:00", "2026-01-01", False),                # 任一边只有日期 → 按日期比
    ("2026-01-01T10:00", "2026-01-01T09:00", True),           # 两边都有时刻 → 按时刻比
    ("2025-12-31T23:59:59", "2026-01-01T00:00:00", False),
])
def test_time_comparison(syn, available, origin, bad):
    mutate(syn, "E_cur", forecast_origin=origin,
           information_set=[{"source": "s", "available_at": available, "note": None}])
    code, result = run_script(GATE)
    assert ("information_after_origin" in rules(result)) is bad, result


def test_pool_used_for_selection_cannot_be_independent_test(t1):
    """real_t1 的平台测试月被 E_T1_04_w_sweep 用来选 w：任何实验在这个池上标 independent_test 都阻断。"""
    mutate(t1, "E_final", independent_test=True)
    code, result = run_script(GATE)
    assert code == 2 and rules(result) == ["pool_tainted_by_selection"]
    hit = result["findings"][0]["extra"]
    assert hit["experiment_id"] == "E_final" and hit["selection_experiments"] == ["E_T1_04_w_sweep"]


def test_pool_taint_is_tracked_across_experiment_ids(syn):
    """换实验 ID 也追得到：新加一个在同池上做选型的实验 → 原来标独立测试的 E_cur 被污染。"""
    doc = read_json(exp_path(syn))
    sel = dict(doc["experiments"][1], experiment_id="E_tune", purpose="selection", independent_test=False)
    doc["experiments"].append(sel)
    write_json(exp_path(syn), doc)
    code, result = run_script(GATE)
    assert code == 2 and rules(result) == ["pool_tainted_by_selection"]
    # 选型实验放到另一个池 → 不相干
    sel["evaluation_pool_id"] = "syn_other_pool"
    write_json(exp_path(syn), doc)
    assert run_script(GATE)[0] == 0


def test_selection_experiment_itself_cannot_claim_independent_test(syn):
    mutate(syn, "E_base", purpose="selection", independent_test=True)
    code, result = run_script(GATE)
    assert "pool_tainted_by_selection" in rules(result)


def test_baseline_fk_missing_blocks(syn):
    mutate(syn, "E_cur", baseline_id="E_nowhere")
    code, result = run_script(GATE)
    assert code == 2 and rules(result) == ["baseline_fk_missing"]


def test_null_baseline_is_fine(syn):
    mutate(syn, "E_cur", baseline_id=None)
    assert run_script(GATE)[0] == 0


def test_ledger_experiment_unknown_blocks(t1):
    """台账条目的 experiment_id / baseline_id 必须在登记表里（这里删掉 C2 用到的两个实验）。"""
    doc = read_json(exp_path(t1))
    doc["experiments"] = [e for e in doc["experiments"] if e["experiment_id"] not in ("E_T1_01", "E_T1_01_pre")]
    write_json(exp_path(t1), doc)
    code, result = run_script(GATE)
    assert code == 2 and set(rules(result)) == {"ledger_experiment_unknown"}
    got = {(f["extra"]["key"], f["extra"]["field"]) for f in result["findings"]}
    assert got == {("t1.abl.T1-01.platform_delta", "experiment_id"),
                   ("t1.abl.T1-01.platform_delta", "baseline_id")}


# ——————————————————————————— C2 的独立证据键（A4 夹具部分）———————————————————————————

def test_c2_has_its_own_pending_evidence_key(t1):
    entry = entry_of(read_json(t1 / "evidence" / "ledger.json"), "t1.abl.T1-01.platform_delta")
    assert entry["status"] == "pending"
    assert (entry["raw_value"], entry["source"]["original_repr"]) == ("0.34", "+0.34")
    assert (entry["metric_id"], entry["experiment_id"], entry["baseline_id"], entry["better"]) == (
        "total_score", "E_T1_01", "E_T1_01_pre", "higher")
    assert (entry["value_kind"], entry["unit"]) == ("value", "分")
    assert {r["scope"] for r in entry["verification_records"]} == {"source"}
    claims = read_json(t1 / "config" / "claims.json")["claims"]
    c2 = next(c for c in claims if c["claim_id"] == "C2")
    assert c2["supporting_evidence"] == ["t1.abl.T1-01.platform_delta"]


def test_c2_yields_its_own_pending_gap(t1):
    """C2 不再与 C1 共用 delta 键：S2.5 报 `pending:t1.abl.T1-01.platform_delta`，阻塞 C2。"""
    claims = read_json(t1 / "config" / "claims.json")
    claims["claims"] = [c for c in claims["claims"] if c["claim_id"] in ("C1", "C2")]
    write_json(t1 / "config" / "claims.json", claims)
    code, result = run_script("check_research_readiness")
    gaps = {g["gap_id"]: g for g in result["gaps"]}
    assert gaps["pending:t1.abl.T1-01.platform_delta"]["blocked_claims"] == ["C2"]
    assert gaps["pending:t1.city_monthly.delta"]["blocked_claims"] == ["C1"]
