"""2C · S3 图规格闸 `check_figure_spec.py`（计划 §6A-4 / §8-5；契约 §十四）：五条规则一正一反。"""
from __future__ import annotations

import pytest

from d2_helpers import rules, run_script

GATE = "check_figure_spec"

#: W8-A：本文件的两张图夹具专测别的规则——夹具画像的图数下限 / 目标改成 0（图数规则见 test_w8_figure_count.py）。
pytestmark = pytest.mark.usefixtures("w8_figure_floor_off")


def _fig(doc, name):
    return next(f for f in doc["figures"] if f["name"] == name)


@pytest.mark.parametrize("target", ["review", "submission"])
def test_fixture_spec_passes(c2_project, target):
    code, res = run_script(GATE, ["--target", target])
    assert (code, rules(res)) == (0, []), res


def test_gate_is_read_only(c2_project):
    before = {p: p.read_bytes() for p in c2_project.rglob("*") if p.is_file()}
    run_script(GATE)
    after = {p: p.read_bytes() for p in c2_project.rglob("*") if p.is_file()}
    assert before == after


def test_spec_missing(c2_project):
    (c2_project / "figures" / "figure_spec.json").unlink()
    code, res = run_script(GATE)
    assert code == 2 and rules(res) == ["figure_spec_missing"]


def test_spec_not_json(c2_project):
    (c2_project / "figures" / "figure_spec.json").write_text("{ nope", encoding="utf-8")
    code, res = run_script(GATE)
    assert code == 2 and rules(res) == ["figure_spec_invalid"]


def test_spec_schema_violation(c2_project, c2_spec):
    c2_spec(c2_project, lambda d: _fig(d, "fig_trend").pop("question"))
    code, res = run_script(GATE)
    assert code == 2 and set(rules(res)) == {"figure_spec_invalid"}
    assert "question" in res["findings"][0]["message"]


def test_duplicate_figure_names(c2_project, c2_spec):
    c2_spec(c2_project, lambda d: d["figures"].append(dict(d["figures"][0])))
    code, res = run_script(GATE)
    assert code == 2 and "figure_spec_invalid" in rules(res)
    assert any("重复" in f["message"] for f in res["findings"])


def test_dsl_that_cannot_be_computed(c2_project, c2_spec):
    c2_spec(c2_project, lambda d: _fig(d, "fig_ablation")["transform"].update(aggregate="avg(ape) by model"))
    code, res = run_script(GATE)
    assert code == 2 and rules(res) == ["figure_spec_invalid"]
    assert "aggregate" in res["findings"][0]["message"]


def test_blank_override_reason(c2_project, c2_spec):
    c2_spec(c2_project, lambda d: _fig(d, "fig_trend")["style_overrides"].append(
        {"key": "axes.grid", "value": True, "reason": "       "}))
    code, res = run_script(GATE)
    assert code == 2 and rules(res) == ["figure_spec_invalid"]


@pytest.mark.parametrize("bad", ["data/missing.csv", "data/../ledger.json"])
def test_data_file_missing_or_outside(c2_project, c2_spec, bad):
    c2_spec(c2_project, lambda d: _fig(d, "fig_trend")["data"][0].update(file=bad))
    code, res = run_script(GATE)
    assert code == 2 and rules(res) == ["figure_data_missing"]


def test_evidence_key_unknown(c2_project, c2_spec):
    c2_spec(c2_project, lambda d: _fig(d, "fig_trend")["data"][0].update(evidence_keys=["syn.nope"]))
    code, res = run_script(GATE)
    assert code == 2 and rules(res) == ["figure_key_unknown"]


def test_evidence_key_quarantined(c2_project, c2_spec):
    c2_spec(c2_project, lambda d: _fig(d, "fig_trend")["data"][0].update(
        evidence_keys=["syn.mape.quarantined_demo"]))
    code, res = run_script(GATE)
    assert code == 2 and rules(res) == ["figure_key_quarantined"]


def test_pending_key_is_not_this_gates_business(c2_project, c2_spec):
    c2_spec(c2_project, lambda d: _fig(d, "fig_trend")["data"][0].update(evidence_keys=["syn.mape.pending_demo"]))
    code, res = run_script(GATE)
    assert (code, rules(res)) == (0, [])


def test_keys_without_ledger_is_execution_error(c2_project):
    (c2_project / "evidence" / "ledger.json").unlink()
    code, res = run_script(GATE)
    assert code == 2 and res["execution_status"] == "error"
