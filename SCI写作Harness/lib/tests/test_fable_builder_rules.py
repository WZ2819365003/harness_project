"""D5 裁决 6-2：后置构建器退出码进闸结果——rc==1 → warn builder_warned；rc==2 → block builder_failed 且阶段 FAIL。"""
from __future__ import annotations

import lib.core.state as state


def _rules(outcome):
    return {f.rule: f.severity for f in outcome.result.findings}


def test_builder_rc1_is_warn_and_stage_passes(tmp_project, monkeypatch):
    proj = tmp_project("synthetic")
    monkeypatch.setattr(state, "run_post_pass_builders", lambda stage, root, target=None: {"fake.py": 1})
    out = state.run("S0", "review", root=proj)
    assert out.status == "PASS"
    assert _rules(out).get("builder_warned") == "warn"
    assert "builder_failed" not in _rules(out)


def test_builder_rc2_is_block_and_stage_fails(tmp_project, monkeypatch):
    proj = tmp_project("synthetic")
    monkeypatch.setattr(state, "run_post_pass_builders", lambda stage, root, target=None: {"fake.py": 2})
    out = state.run("S0", "review", root=proj)
    assert out.status == "FAIL"
    assert out.exit_code == 2
    assert _rules(out).get("builder_failed") == "block"
