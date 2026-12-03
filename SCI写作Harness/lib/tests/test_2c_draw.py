"""2C · Codex 画图控制器 `draw_figures.py`（计划 §3C / §6C-13/14 / §7C-7；契约 §十一）。

假 Codex（`FAKE_CODEX_MODE=pass`）不画图：它「应产出的」脚本与产物由测试预放进 `figures/work/`
（`--taskbook` 准备工作区 → 放脚本 → 在工作区跑出 `out/`），再跑 `--go`：调用 → 三次摘要 →
控制器在干净目录复现 → 逐字节一致才同步。
"""
from __future__ import annotations

import importlib
import json
import os
import stat

import pytest

from conftest import C2_SCRIPT
from d2_helpers import rules, run_script

GATE = "draw_figures"


def _df():
    return importlib.import_module("scripts.draw_figures")


def _fp(root):
    return _df().figure_paths(root)


def simulate_codex(root, script: str | None = None):
    """`--taskbook` 准备工作区，再像 Codex 那样写脚本、在工作区跑出产物。"""
    code, res = run_script(GATE, ["--taskbook"])
    assert code == 0, res
    fp = _fp(root)
    (fp["work_src"] / "make_figures.py").write_text(script or C2_SCRIPT.read_text("utf-8"), encoding="utf-8")
    proc = _df().run_script(fp["work"])
    assert proc.returncode == 0, proc.stderr[-2000:]
    return fp


def synced_state(root):
    fp = _fp(root)
    return {
        "src": (fp["src"] / "make_figures.py").is_file(),
        "out": sorted(p.name for p in fp["out"].glob("*.p*")) if fp["out"].is_dir() else [],
        "manifest": fp["manifest"].is_file(),
    }


NOTHING = {"src": False, "out": [], "manifest": False}


# ——————————————————————————— 任务书 / 工作区 ———————————————————————————

def test_dry_run_writes_only_the_taskbook(c2_project):
    code, res = run_script(GATE, ["--dry-run"])
    assert (code, rules(res)) == (0, [])
    fp = _fp(c2_project)
    text = fp["taskbook"].read_text("utf-8")
    for needle in ("只能写", "sci_style.apply", "rcParams", "evidence/data/", "逐字节复现",
                   '"name": "fig_ablation"', '"name": "fig_trend"', "## 图表风格契约（全文）", "version: 1.2",
                   "## figure_kit API 摘要", "save.save("):
        assert needle in text, needle
    assert not fp["work_evidence"].exists() and not fp["work_src"].exists()


def test_taskbook_prepares_readonly_workspace(c2_project):
    code, res = run_script(GATE, ["--taskbook"])
    assert code == 0, res
    fp = _fp(c2_project)
    copy = fp["work_evidence"] / "synthetic_ape_daily.csv"
    assert copy.read_bytes() == (c2_project / "evidence" / "data" / "synthetic_ape_daily.csv").read_bytes()
    assert not os.access(copy, os.W_OK) and not (copy.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    with pytest.raises(PermissionError):
        (fp["work_evidence"] / "new.csv").write_text("x")
    with pytest.raises(PermissionError):
        copy.write_text("tampered")
    assert not os.access(fp["work_spec"], os.W_OK) and not os.access(fp["work_profile"], os.W_OK)
    assert fp["work_src"].is_dir() and fp["work_out"].is_dir()
    # 再跑一次（只读副本要能被重建）
    assert run_script(GATE, ["--taskbook"])[0] == 0


def test_nothing_to_draw_when_all_figures_exist(c2_project, c2_draw):
    c2_draw(c2_project)
    code, res = run_script(GATE, ["--dry-run"])
    assert (code, rules(res)) == (0, [])
    assert not _fp(c2_project)["taskbook"].exists() or "fig_trend" not in _fp(c2_project)["taskbook"].read_text()


def test_redraw_unknown_figure(c2_project):
    code, res = run_script(GATE, ["--dry-run", "--redraw", "fig_nope"])
    assert code == 2 and rules(res) == ["redraw_unknown_figure"]


# ——————————————————————————— --go（假 Codex） ———————————————————————————

def test_go_with_fake_codex_reproduces_and_syncs(c2_project, c2_codex, tmp_path):
    c2_codex("pass", ARGV_LOG=str(tmp_path / "argv.txt"))
    fp = simulate_codex(c2_project)
    codex_out = {p.name: p.read_bytes() for p in fp["work_out"].glob("*.p*")}
    code, res = run_script(GATE, ["--go"])
    assert (code, rules(res)) == (0, []), res
    assert synced_state(c2_project) == {
        "src": True, "out": ["fig_ablation.pdf", "fig_ablation.png", "fig_trend.pdf", "fig_trend.png"],
        "manifest": True}
    for name, data in codex_out.items():  # 同步的就是与 Codex 逐字节一致的复现产物
        assert (fp["out"] / name).read_bytes() == data
    assert (fp["gray"] / "fig_trend.png").is_file() and (fp["gray"] / "fig_ablation.png").is_file()
    argv = (tmp_path / "argv.txt").read_text().splitlines()
    assert argv[:2] == ["exec", "--skip-git-repo-check"]
    assert argv[argv.index("-s") + 1] == "workspace-write"
    assert argv[argv.index("-C") + 1] == str(fp["work"].resolve())
    rec = json.loads(fp["draw_record"].read_text("utf-8"))
    (batch,) = rec["batches"]                      # W9-3：两张图 ≤ --batch 3，一批
    d = batch["digests"]
    assert d["original_before"] == d["original_after"] and d["copy_before"] == d["copy_after"]
    assert batch["call"]["outcome"] == "ok" and rec["synced"] == batch["synced"] == ["fig_ablation", "fig_trend"]
    calls = (c2_project / "台账" / "codex_calls.jsonl").read_text("utf-8").splitlines()
    assert json.loads(calls[-1])["kind"] == "draw"
    assert run_script("check_figure_style", [])[0] == 0


def test_reproduction_mismatch_does_not_sync(c2_project, c2_codex):
    fp = simulate_codex(c2_project)
    p = fp["work_out"] / "fig_trend.pdf"
    p.write_bytes(p.read_bytes() + b"\n% codex touched this after running the script\n")
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["reproduce_mismatch"], res
    assert "fig_trend.pdf" in res["findings"][0]["message"]
    assert synced_state(c2_project) == NOTHING


def test_extra_stale_output_in_work_does_not_sync(c2_project, c2_codex):
    fp = simulate_codex(c2_project)
    (fp["work_out"] / "fig_old.pdf").write_bytes(b"%PDF-1.4 stale")
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["reproduce_mismatch"], res
    assert synced_state(c2_project) == NOTHING


def test_codex_call_failure_does_not_sync(c2_project, c2_codex):
    c2_codex("rc2")
    simulate_codex(c2_project)
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["draw_call_failed"], res
    assert synced_state(c2_project) == NOTHING


def _ok_call_that(effect):
    """替身：执行 `effect(cwd)`（模拟 Codex 在沙箱里做了什么）后返回 ok。"""
    from review_core import CallResult

    def call(kind, prompt, *, cwd, schema, images=(), sandbox, **kw):
        effect(cwd)
        return CallResult(outcome="ok", rc=0, session_id="fake", result_path=None, elapsed=0.0, tokens=None,
                          failure=None, stderr_path=None, attempts=1)

    return call


def test_workspace_evidence_copy_tampered_does_not_sync(c2_project, monkeypatch):
    import review_core

    simulate_codex(c2_project)

    def tamper(cwd):
        f = cwd / "evidence" / "data" / "synthetic_ape_daily.csv"
        os.chmod(f.parent, 0o755)
        os.chmod(f, 0o644)
        f.write_text(f.read_text().replace("5.0", "4.0"))

    monkeypatch.setattr(review_core, "call", _ok_call_that(tamper))
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["evidence_tampered"], res
    assert "evidence/data" in res["findings"][0]["message"]
    assert synced_state(c2_project) == NOTHING


def test_original_evidence_tampered_does_not_sync(c2_project, monkeypatch):
    import review_core

    simulate_codex(c2_project)

    def tamper(cwd):
        (c2_project / "evidence" / "data" / "extra.csv").write_text("a,b\n1,2\n")

    monkeypatch.setattr(review_core, "call", _ok_call_that(tamper))
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["evidence_tampered"], res
    assert "原件" in res["findings"][0]["message"]
    assert synced_state(c2_project) == NOTHING


def test_spec_copy_tampered_does_not_sync(c2_project, monkeypatch):
    import review_core

    simulate_codex(c2_project)

    def tamper(cwd):
        f = cwd / "figure_spec.json"
        os.chmod(f, 0o644)
        f.write_text(f.read_text().replace("Baseline", "Base"))

    monkeypatch.setattr(review_core, "call", _ok_call_that(tamper))
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["evidence_tampered"], res


def test_missing_script_does_not_sync(c2_project, c2_codex):
    run_script(GATE, ["--taskbook"])
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["draw_script_missing"], res


# ——————————————————————————— 控制器核定（finalize） ———————————————————————————

MAIN = 'if __name__ == "__main__":'


def _script_with(extra):
    return C2_SCRIPT.read_text("utf-8").replace(MAIN, extra.strip("\n") + "\n\n\n" + MAIN)


def _finalize_only(root, script, targets=None):
    from core.protocol import GateResult
    from figure_kit.spec import load_profile, read_json, spec_rows

    df = _df()
    fp = df.figure_paths(root)
    rows = spec_rows(read_json(fp["spec"], what="图规格 "))
    _p, prof = load_profile(root)
    df._prepare_evidence_parent(fp)
    df.prepare_workspace(root, fp, prof)
    (fp["work_src"] / "make_figures.py").write_text(script, encoding="utf-8")
    assert df.run_script(fp["work"]).returncode == 0
    res = GateResult(target="review")
    return df.finalize(root, fp, rows, targets or list(rows), prof, res), res


def test_spec_row_substituted_is_refused(c2_project):
    script = _script_with('''
_orig = fig_trend
def fig_trend_fake(row):
    row = dict(row, caption_draft="改过的规格行")
    _orig(row)
DRAW["fig_trend"] = fig_trend_fake
''')
    synced, res = _finalize_only(c2_project, script)
    assert synced == [] and [f.rule for f in res.findings] == ["spec_row_substituted"]
    assert synced_state(c2_project) == NOTHING


def test_unplanned_figure_is_refused(c2_project):
    script = _script_with('''
def fig_extra(row):
    fig_trend(dict(row, name="fig_extra"))
DRAW["fig_extra"] = lambda row: fig_extra(ROWS["fig_trend"])
ROWS["fig_extra"] = ROWS["fig_trend"]
''')
    synced, res = _finalize_only(c2_project, script)
    assert synced == [] and "draw_unplanned_figure" in [f.rule for f in res.findings]


def test_targets_not_drawn_is_refused(c2_project):
    script = _script_with('DRAW.pop("fig_trend")')
    synced, res = _finalize_only(c2_project, script)
    assert synced == [] and [f.rule for f in res.findings] == ["targets_not_drawn"]


def test_controller_recomputes_expected_plot_data(c2_project):
    """脚本传假的预期数据给 save()：控制器写 manifest 时用自己算的预期，检查器照样判 mismatch。"""
    script = _script_with('''
def fig_trend_lie(row):
    sci_style.apply(PROFILE, row["style_overrides"])
    df = plot_data.load_transformed(row, EVID)
    fig, ax = charts.panels(1, 1, width=row["width"])
    charts.line(ax, df, "day", {"baseline": "ape_current", "proposed": "ape_baseline"},
                names={"baseline": "Baseline", "proposed": "Current"}, xlabel="Day", ylabel="APE (%)")
    # 自报「预期」= 实际画的（想让 expected == actual）
    lie = [{"series": "Baseline", "x": [1, 2, 3, 4], "y": df["ape_current"].tolist()},
           {"series": "Current", "x": [1, 2, 3, 4], "y": df["ape_baseline"].tolist()}]
    save.save(fig, OUT, row["name"], row, data_files(row), lie)
DRAW["fig_trend"] = fig_trend_lie
''')
    synced, res = _finalize_only(c2_project, script)
    assert synced == ["fig_ablation", "fig_trend"] and not res.findings
    man = json.loads(_fp(c2_project)["manifest"].read_text("utf-8"))
    pd_rows = {e["name"]: e for e in man["figures"]}["fig_trend"]["plot_data"]
    assert all(p["expected_sha256"] != p["actual_sha256"] for p in pd_rows)
    code, out = run_script("check_figure_style", [])
    assert code == 2 and set(rules(out)) == {"plot_data_mismatch"}


# ——————————————————————————— 重画预算 ———————————————————————————

def test_redraw_budget_is_counted_and_exhausted(c2_project, c2_codex, c2_draw):
    c2_draw(c2_project)
    fp = _fp(c2_project)
    fp["redraw"].write_text(json.dumps({"version": 1, "budget": 4, "figures": {"fig_trend": {"count": 3, "history": []}}}))
    code, res = run_script(GATE, ["--go", "--redraw", "fig_trend"])
    assert (code, rules(res)) == (0, []), res
    doc = json.loads(fp["redraw"].read_text("utf-8"))
    assert doc["figures"]["fig_trend"]["count"] == 4 and len(doc["figures"]["fig_trend"]["history"]) == 1
    code, res = run_script(GATE, ["--go", "--redraw", "fig_trend"])
    assert code == 2 and rules(res) == ["redraw_budget_exhausted"], res
    assert json.loads(fp["redraw"].read_text("utf-8"))["figures"]["fig_trend"]["count"] == 4


def test_redraw_lists_existing_figure_in_taskbook(c2_project, c2_draw):
    c2_draw(c2_project)
    code, res = run_script(GATE, ["--dry-run", "--redraw", "fig_trend"])
    assert code == 0
    text = _fp(c2_project)["taskbook"].read_text("utf-8")
    assert "### fig_trend" in text and "### fig_ablation" not in text


# ——————————————————————————— 预算 / 不可用（计划 §11-6） ———————————————————————————

def test_budget_exhausted_is_gap_no_sync_no_redraw_charge(c2_project, c2_draw, monkeypatch):
    import review_core

    c2_draw(c2_project)
    fp = _fp(c2_project)

    def call(*a, **kw):
        raise review_core.BudgetExhausted("max_tokens 用完", None)  # type: ignore[arg-type]

    monkeypatch.setattr(review_core, "call", call)
    before = {p.name: p.read_bytes() for p in fp["out"].glob("*.p*")}
    code, res = run_script(GATE, ["--go", "--redraw", "fig_trend"])
    assert code == 1 and rules(res) == ["review_budget_exhausted"], res
    assert [g["gap_id"] for g in res["gaps"]] == ["review_budget_exhausted"]
    assert {p.name: p.read_bytes() for p in fp["out"].glob("*.p*")} == before
    assert not fp["redraw"].exists()  # 没起进程 → 不计重画


def test_codex_unavailable_is_execution_error(c2_project, monkeypatch):
    simulate_codex(c2_project)
    monkeypatch.delenv("CODEX_BIN", raising=False)
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and res["execution_status"] == "error" and rules(res) == ["codex_unavailable"], res
    assert synced_state(c2_project) == NOTHING


def test_quota_failure_does_not_charge_redraw(c2_project, c2_codex, c2_draw, monkeypatch):
    """Fable 2026-09-27：Codex 额度 / 鉴权失败时根本没画，不计重画次数（首次分批重画四批全败却各扣 1 次）。"""
    c2_draw(c2_project)
    fp = _fp(c2_project)
    fp["redraw"].write_text(json.dumps({"version": 1, "budget": 4, "figures": {"fig_trend": {"count": 2, "history": []}}}))
    monkeypatch.setenv("FAKE_CODEX_MODE", "quota")
    code, res = run_script(GATE, ["--go", "--redraw", "fig_trend"])
    assert code == 2 and "draw_call_failed" in rules(res), res
    doc = json.loads(fp["redraw"].read_text("utf-8"))
    assert doc["figures"]["fig_trend"]["count"] == 2 and doc["figures"]["fig_trend"]["history"] == []
