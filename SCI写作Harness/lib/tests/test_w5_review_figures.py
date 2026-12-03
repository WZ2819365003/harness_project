"""W5 · 附图复核两段式：`review_figures --run` 只导出每图的待作答包（规格行、判据、PNG 副本），**不起任何子进程**；
驱动模型在新会话里**打开 PNG 看图**作答，`--ingest` 校验后落 `台账/reviews/figure_<name>.json`（`reviewer.kind = "agent"`）。
画图仍交给 Codex（`draw_figures`），复核不交给它。
"""
from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

import review_core
from d2_helpers import run_script
from review_core import packet as K
from test_w5_helpers import set_reviewer

FIXTURES = Path(__file__).resolve().parent / "fixtures"
GATE = "review_figures"


@pytest.fixture(scope="module")
def drawn_base(tmp_path_factory):
    from conftest import C2_SCRIPT
    from core.protocol import GateResult
    from figure_kit.spec import load_profile, read_json, spec_rows

    root = tmp_path_factory.mktemp("w5_fig") / "proj"
    shutil.copytree(FIXTURES / "figures", root)
    df = importlib.import_module("scripts.draw_figures")
    fp = df.figure_paths(root)
    rows = spec_rows(read_json(fp["spec"], what="图规格 "))
    _p, prof = load_profile(root)
    df.prepare_workspace(root, fp, prof)
    (fp["work_src"] / "make_figures.py").write_text(C2_SCRIPT.read_text("utf-8"), encoding="utf-8")
    assert df.run_script(fp["work"]).returncode == 0
    assert df.finalize(root, fp, rows, list(rows), prof, GateResult(target="review")) == ["fig_ablation", "fig_trend"]
    return root


@pytest.fixture
def drawn(drawn_base, tmp_path, monkeypatch):
    root = tmp_path / "proj"
    shutil.copytree(drawn_base, root)
    monkeypatch.setenv("SCI_PROJECT", str(root))
    marker = tmp_path / "codex_was_called"
    bad = tmp_path / "codex_fails"
    bad.write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n", encoding="utf-8")
    bad.chmod(0o755)
    monkeypatch.setenv("CODEX_BIN", str(bad))
    set_reviewer(root, None)                      # 缺省后端 = agent
    return root, marker


def rules(res):
    return [f["rule"] for f in res["findings"]]


def gap_ids(res):
    return {g["gap_id"] for g in res["gaps"]}


def pending_by_fig(root):
    out = {}
    for it in K.list_pending(root, phase="figure"):
        (item,) = it["manifest"]["item_ids"]
        out[item[len("fig:"):]] = it
    return out


def answer(root, name, *, verdict="pass", issues=None, seen=None):
    it = pending_by_fig(root)[name]
    doc = {"verdict": verdict, "reason": None, "recommended_action": "keep" if verdict == "pass" else "redraw",
           "items": [{"item_id": f"fig:{name}", "verdict": verdict, "issues": issues or []}], "issues": [],
           "evidence_seen": seen if seen is not None else [f"figures/out/{name}.png", f"figures/figure_spec.json#{name}"]}
    (it["dir"] / K.RESULT_FILE).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return it["record_id"]


def test_run_exports_one_package_per_figure_without_any_subprocess(drawn, monkeypatch):
    root, marker = drawn

    def boom(*a, **k):
        raise AssertionError("agent 后端不许起子进程或调模型")

    monkeypatch.setattr(subprocess, "Popen", boom)
    monkeypatch.setattr(review_core, "call", boom)
    code, res = run_script(GATE, ["--run"])
    assert not marker.exists() and not (root / "台账" / "codex_calls.jsonl").exists()
    assert code == 1 and gap_ids(res) == {"review_pending:figure:fig_ablation", "review_pending:figure:fig_trend"}
    pend = pending_by_fig(root)
    assert set(pend) == {"fig_ablation", "fig_trend"}
    d = pend["fig_trend"]["dir"]
    assert sorted(p.name for p in d.iterdir()) == sorted([*K.PENDING_FILES, "fig_trend.png"])
    assert (d / "fig_trend.png").read_bytes() == (root / "figures" / "out" / "fig_trend.png").read_bytes()
    prompt = (d / "prompt.md").read_text(encoding="utf-8")
    assert "必须真的打开并查看这张 PNG" in prompt and "十二、" in prompt and '"name": "fig_trend"' in prompt
    assert "item_ids: fig:fig_trend" in prompt
    mf = pend["fig_trend"]["manifest"]
    assert mf["phase"] == "figure" and mf["item_ids"] == ["fig:fig_trend"] and "fingerprint_inputs" in mf
    # --check 口径不变（仍缺记录），并注明包在哪
    code, res = run_script(GATE, ["--check"])
    assert gap_ids(res) == {"figure_review_missing:fig_ablation", "figure_review_missing:fig_trend"}
    assert pend["fig_trend"]["record_id"] in json.dumps(res, ensure_ascii=False)


def test_ingest_pass_then_check_is_clean(drawn):
    root, _ = drawn
    run_script(GATE, ["--run"])
    for name in ("fig_ablation", "fig_trend"):
        rid = answer(root, name)
        code, res = run_script(GATE, ["--ingest", rid, "--label", "sub-figure"])
        assert res["execution_status"] == "ok", res
    code, res = run_script(GATE, ["--check"])
    assert code == 0 and res["findings"] == []
    rec = json.loads((root / "台账" / "reviews" / "figure_fig_trend.json").read_text(encoding="utf-8"))
    assert rec["reviewer"] == {"kind": "agent", "label": "sub-figure"} and rec["status"] == "valid"
    assert rec["model"] is None and rec["outcome"] == "ok"
    assert K.list_pending(root, phase="figure") == []
    # runner 的 refresh_records 对 agent 图记录一视同仁
    png = root / "figures" / "out" / "fig_trend.png"
    png.write_bytes(png.read_bytes() + b"\0")
    assert rec["record_id"] in review_core.refresh_records(root, "review")


def test_needs_fix_blocks_and_refuses_rerun(drawn):
    root, _ = drawn
    run_script(GATE, ["--run", "--figure", "fig_trend"])
    rid = answer(root, "fig_trend", verdict="needs_fix",                 # W9-2：图复核问题必须分级
                 issues=[{"file": "figures/out/fig_trend.png", "line": 0, "kind": "12.3", "severity": "block",
                          "message": "图例遮住曲线"}])
    code, res = run_script(GATE, ["--ingest", rid])
    assert res["execution_status"] == "ok", res
    code, res = run_script(GATE, ["--check"])
    assert code == 2 and "figure_review_needs_fix" in rules(res)
    code, res = run_script(GATE, ["--run", "--figure", "fig_trend"])
    assert "figure_review_needs_fix" in rules(res) and "fig_trend" not in pending_by_fig(root)


@pytest.mark.parametrize("case", ["png_not_seen", "wrong_item", "no_result"])
def test_invalid_figure_answers_are_refused(drawn, case):
    root, _ = drawn
    run_script(GATE, ["--run", "--figure", "fig_trend"])
    pend = pending_by_fig(root)["fig_trend"]
    rid = pend["record_id"]
    if case == "png_not_seen":
        answer(root, "fig_trend", seen=["figures/figure_spec.json#fig_trend"])
    elif case == "wrong_item":
        answer(root, "fig_trend")
        p = pend["dir"] / K.RESULT_FILE
        doc = json.loads(p.read_text(encoding="utf-8"))
        doc["items"][0]["item_id"] = "fig:fig_ablation"
        p.write_text(json.dumps(doc), encoding="utf-8")
    code, res = run_script(GATE, ["--ingest", rid])
    assert code == 2 and rules(res) == ["review_result_invalid"]
    assert pend["dir"].is_dir() and not (root / "台账" / "reviews" / "figure_fig_trend.json").exists()


def test_redraw_before_ingest_is_superseded(drawn):
    root, _ = drawn
    run_script(GATE, ["--run", "--figure", "fig_trend"])
    rid = answer(root, "fig_trend")
    png = root / "figures" / "out" / "fig_trend.png"
    png.write_bytes(png.read_bytes() + b"\0")                   # 作答期间图变了
    code, res = run_script(GATE, ["--ingest", rid])
    assert "review_superseded" in rules(res)
    rec = json.loads((root / "台账" / "reviews" / "figure_fig_trend.json").read_text(encoding="utf-8"))
    assert rec["status"] == "superseded"
    assert "figure_review_missing:fig_trend" in gap_ids(run_script(GATE, ["--check"])[1])


def test_explicit_codex_backend_still_calls_codex(drawn, c2_codex):
    root, _ = drawn
    set_reviewer(root, "codex")
    c2_codex("pass")
    code, res = run_script(GATE, ["--run"])
    assert code == 0, res
    rec = json.loads((root / "台账" / "reviews" / "figure_fig_trend.json").read_text(encoding="utf-8"))
    assert rec["reviewer"]["kind"] == "codex" and K.list_pending(root) == []
