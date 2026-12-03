"""2C · Codex 附图复核 `review_figures.py --run|--check`（计划 §3C / 第 1 轮裁决 7 / §6B-11/12 / §7G-17；契约 §十二）。

假 Codex：`pass` / `needs_fix` / `rc2`；提示词里的 `item_ids: fig:<name>` 行让假 Codex 回对应的项。
"""
from __future__ import annotations

import importlib
import json
import shutil

import pytest

from conftest import FIXTURES
from d2_helpers import rules, run_script

GATE = "review_figures"


def _rf():
    return importlib.import_module("scripts.review_figures")


@pytest.fixture(scope="module")
def drawn_base(tmp_path_factory):
    from conftest import C2_SCRIPT
    from core.protocol import GateResult
    from figure_kit.spec import load_profile, read_json, spec_rows

    root = tmp_path_factory.mktemp("c2_review") / "proj"
    shutil.copytree(FIXTURES / "figures", root)
    df = importlib.import_module("scripts.draw_figures")
    fp = df.figure_paths(root)
    rows = spec_rows(read_json(fp["spec"], what="图规格 "))
    _p, prof = load_profile(root)
    df.prepare_workspace(root, fp, prof)
    (fp["work_src"] / "make_figures.py").write_text(C2_SCRIPT.read_text("utf-8"), encoding="utf-8")
    assert df.run_script(fp["work"]).returncode == 0
    res = GateResult(target="review")
    assert df.finalize(root, fp, rows, list(rows), prof, res) == ["fig_ablation", "fig_trend"]
    return root


@pytest.fixture
def drawn(drawn_base, tmp_path, monkeypatch):
    root = tmp_path / "proj"
    shutil.copytree(drawn_base, root)
    monkeypatch.setenv("SCI_PROJECT", str(root))
    # W5：运行期缺省复核后端改为 agent（驱动模型，--run 只导出证据包）；本文件测的是显式选择的 codex 后端（历史兼容）
    from test_w5_helpers import set_reviewer

    set_reviewer(root, "codex")
    return root


def record(root, name):
    return json.loads((root / "台账" / "reviews" / f"figure_{name}.json").read_text("utf-8"))


def n_calls(root):
    p = root / "台账" / "codex_calls.jsonl"
    return len(p.read_text("utf-8").splitlines()) if p.is_file() else 0


# ——————————————————————————— --check：无记录 → 缺口 ———————————————————————————

def test_check_without_records_is_gap(drawn):
    code, res = run_script(GATE, ["--check", "--target", "review"])
    assert code == 1
    assert sorted(rules(res)) == ["figure_review_missing:fig_ablation", "figure_review_missing:fig_trend"]
    assert sorted(g["gap_id"] for g in res["gaps"]) == sorted(rules(res))
    code, res = run_script(GATE, ["--check", "--target", "submission"])
    assert code == 2


# ——————————————————————————— --run：pass ———————————————————————————

def test_run_pass_then_check_passes(drawn, c2_codex, tmp_path):
    from figure_kit.spec import schema_errors

    c2_codex("pass", ARGV_LOG=str(tmp_path / "argv.txt"))
    code, res = run_script(GATE, ["--run"])
    assert (code, rules(res)) == (0, []), res
    for name in ("fig_ablation", "fig_trend"):
        rec = record(drawn, name)
        assert schema_errors(rec, "review_record.schema.json") == []
        assert rec["phase"] == "figure" and rec["status"] == "valid" and rec["outcome"] == "ok"
        assert rec["target_ids"] == [f"fig:{name}"] and rec["criteria_version"] == "1.2"
        assert rec["packet_fingerprint"] == _rf().figure_record_fingerprint(drawn, name)
        packet = json.loads((drawn / "台账" / "reviews" / "packets" / rec["record_id"] / "manifest.json").read_text())
        assert schema_errors(packet, "review_packet_manifest.schema.json") == []
        logical = [f["logical"] for f in packet["files"]]
        assert logical == [f"figures/figure_spec.json#{name}", f"figures/out/{name}.png",
                           f"figures/out/{name}.pdf", f"figures/figure_manifest.json#{name}"]
    for target in ("review", "submission"):
        code, res = run_script(GATE, ["--check", "--target", target])
        assert (code, rules(res)) == (0, []), res
    # 最后一次调用（fig_trend）的命令形状：review、只读、附图、提示词只含本图
    argv = (tmp_path / "argv.txt").read_text("utf-8")
    lines = argv.splitlines()
    assert lines[lines.index("-s") + 1] == "read-only"
    assert lines[lines.index("-i") + 1].endswith("figures/out/fig_trend.png")
    assert "item_ids: fig:fig_trend" in argv and "## 十二、Codex 图复核判据" in argv
    assert "fig_ablation" not in argv


def test_run_skips_figures_with_valid_pass(drawn, c2_codex):
    run_script(GATE, ["--run"])
    before = n_calls(drawn)
    code, res = run_script(GATE, ["--run"])
    assert (code, rules(res)) == (0, []) and n_calls(drawn) == before


def test_check_is_read_only(drawn, c2_codex):
    run_script(GATE, ["--run"])
    before = {p: p.read_bytes() for p in drawn.rglob("*") if p.is_file()}
    run_script(GATE, ["--check"])
    assert {p: p.read_bytes() for p in drawn.rglob("*") if p.is_file()} == before


# ——————————————————————————— 失效 ———————————————————————————

def test_record_invalidated_when_png_changes(drawn, c2_codex):
    run_script(GATE, ["--run"])
    p = drawn / "figures" / "out" / "fig_trend.png"
    p.write_bytes(p.read_bytes() + b"\0")
    code, res = run_script(GATE, ["--check"])
    assert code == 1 and rules(res) == ["figure_review_missing:fig_trend"], res
    assert "失效" in res["findings"][0]["message"]


def test_record_invalidated_when_spec_row_changes(drawn, c2_codex):
    run_script(GATE, ["--run"])
    p = drawn / "figures" / "figure_spec.json"
    doc = json.loads(p.read_text())
    doc["figures"][0]["caption_draft"] += " (revised)"
    p.write_text(json.dumps(doc, ensure_ascii=False))
    code, res = run_script(GATE, ["--check"])
    assert code == 1 and rules(res) == ["figure_review_missing:fig_ablation"], res


def test_record_invalidated_when_criteria_version_changes(drawn, c2_codex, monkeypatch):
    run_script(GATE, ["--run"])
    monkeypatch.setattr(_rf(), "contract_version", lambda: "1.3")   # 模拟下一次升版（现行 1.2）
    code, res = run_script(GATE, ["--check"])
    assert code == 1 and len(res["gaps"]) == 2


def test_record_marked_superseded_by_runner_is_gap(drawn, c2_codex):
    run_script(GATE, ["--run"])
    p = drawn / "台账" / "reviews" / "figure_fig_trend.json"
    rec = json.loads(p.read_text())
    rec["status"] = "invalidated"
    p.write_text(json.dumps(rec, ensure_ascii=False))
    code, res = run_script(GATE, ["--check"])
    assert code == 1 and rules(res) == ["figure_review_missing:fig_trend"]


def test_input_changed_during_call_is_superseded(drawn, monkeypatch):
    import review_core
    from review_core import CallResult

    def call(kind, prompt, *, cwd, schema, images=(), sandbox, **kw):
        png = images[0]
        png.write_bytes(png.read_bytes() + b"\0")  # 调用期间有人改了产物
        name = png.stem
        out = cwd / "台账" / f"fake_{name}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"verdict": "pass", "reason": None, "recommended_action": "keep",
                                   "items": [{"item_id": f"fig:{name}", "verdict": "pass", "issues": []}],
                                   "issues": [], "evidence_seen": []}))
        return CallResult(outcome="ok", rc=0, session_id="s", result_path=out, elapsed=0.1, tokens=1,
                          failure=None, stderr_path=None, attempts=1)

    monkeypatch.setattr(review_core, "call", call)
    code, res = run_script(GATE, ["--run", "--figure", "fig_trend"])
    assert record(drawn, "fig_trend")["status"] == "superseded"
    code, res = run_script(GATE, ["--check"])
    assert "figure_review_missing:fig_trend" in rules(res)


# ——————————————————————————— needs_fix / call_failed ———————————————————————————

def test_needs_fix_blocks_and_refuses_rerun(drawn, c2_codex):
    c2_codex("needs_fix", ISSUE_FILE="figures/out/fig_trend.png", ISSUE_LINE="0", ISSUE_MSG="legend covers data")
    code, res = run_script(GATE, ["--run"])
    assert code == 2 and rules(res) == ["figure_review_needs_fix", "figure_review_needs_fix"], res
    code, res = run_script(GATE, ["--check"])
    assert code == 2 and rules(res) == ["figure_review_needs_fix", "figure_review_needs_fix"]
    c2_codex("pass")
    before = n_calls(drawn)
    code, res = run_script(GATE, ["--run"])  # 输入未变 → 拒绝重抽，不起新调用
    assert code == 2 and n_calls(drawn) == before
    assert all("拒绝重抽" in f["message"] for f in res["findings"])


def test_pass_with_issues_counts_as_needs_fix(drawn, c2_codex):
    c2_codex("pass", PASS_WITH_ISSUES="1")
    code, res = run_script(GATE, ["--run", "--figure", "fig_trend"])
    assert code == 2 and rules(res) == ["figure_review_needs_fix"], res


def test_call_failed_blocks_then_retry_succeeds(drawn, c2_codex):
    c2_codex("rc2")
    code, res = run_script(GATE, ["--run", "--figure", "fig_trend"])
    assert code == 2 and rules(res) == ["figure_review_call_failed"], res
    rec = record(drawn, "fig_trend")
    assert rec["outcome"] == "call_failed" and rec["failure"]["kind"] == "rc_nonzero"
    code, res = run_script(GATE, ["--check"])
    assert "figure_review_call_failed" in rules(res) and code == 2
    c2_codex("pass")
    code, res = run_script(GATE, ["--run", "--figure", "fig_trend"])
    assert (code, rules(res)) == (0, [])
    assert record(drawn, "fig_trend")["outcome"] == "ok"


def test_wrong_item_ids_is_recorded_as_call_failed(drawn, c2_codex):
    c2_codex("pass", ITEMS="J1")
    code, res = run_script(GATE, ["--run", "--figure", "fig_trend"])
    assert code == 2 and rules(res) == ["figure_review_call_failed"], res
    rec = record(drawn, "fig_trend")
    assert rec["failure"]["kind"] == "schema_invalid" and "fig:fig_trend" in rec["failure"]["detail"]


def test_run_on_undrawn_figure_is_refused(c2_project, c2_codex):
    code, res = run_script(GATE, ["--run"])
    assert code == 2 and set(rules(res)) == {"figure_not_drawn"}


def test_effective_verdict_is_the_strictest():
    ev = _rf().effective_verdict
    assert ev({"verdict": "pass", "items": [{"verdict": "pass", "issues": []}], "issues": []}) == "pass"
    assert ev({"verdict": "pass", "items": [{"verdict": "needs_fix", "issues": []}], "issues": []}) == "needs_fix"
    assert ev({"verdict": "pass", "items": [], "issues": [], "recommended_action": "redraw"}) == "needs_fix"
    assert ev({"verdict": "pass", "items": [{"verdict": "pass", "issues": [{"m": 1}]}], "issues": []}) == "needs_fix"


# ——————————————————————————— 预算 / 不可用（计划 §11-6） ———————————————————————————

def _raise(exc):
    def call(*a, **kw):
        raise exc
    return call


def test_budget_exhausted_is_a_gap_not_a_failure(drawn, monkeypatch):
    import review_core

    exc = review_core.BudgetExhausted("max_calls 用完", None)  # type: ignore[arg-type]
    monkeypatch.setattr(review_core, "call", _raise(exc))
    code, res = run_script(GATE, ["--run", "--target", "review"])
    assert code == 1 and rules(res) == ["review_budget_exhausted"], res
    assert [g["gap_id"] for g in res["gaps"]] == ["review_budget_exhausted"]
    assert res["findings"][0]["extra"]["figures"] == ["fig_ablation", "fig_trend"]
    assert not (drawn / "台账" / "reviews" / "figure_fig_ablation.json").exists()
    code, _ = run_script(GATE, ["--run", "--target", "submission"])
    assert code == 2


def test_codex_unavailable_is_execution_error(drawn, monkeypatch):
    monkeypatch.delenv("CODEX_BIN", raising=False)  # pytest 里没设 CODEX_BIN → 真调用器直接拒绝
    code, res = run_script(GATE, ["--run"])
    assert code == 2 and res["execution_status"] == "error" and rules(res) == ["codex_unavailable"], res


# ——————————————————————————— runner 复用的指纹（计划 §11-7） ———————————————————————————

def test_review_fingerprint_for_runner(drawn, c2_codex):
    from figure_kit import review_fingerprint

    run_script(GATE, ["--run"])
    rec = record(drawn, "fig_trend")
    assert review_fingerprint(rec, drawn) == rec["packet_fingerprint"]
    p = drawn / "figures" / "out" / "fig_trend.pdf"
    p.write_bytes(p.read_bytes() + b"\n")
    assert review_fingerprint(rec, drawn) != rec["packet_fingerprint"]
    p.unlink()  # 产物不全 → 哨兵摘要，照样「不等 → 失效」
    assert review_fingerprint(rec, drawn) != rec["packet_fingerprint"]
    with pytest.raises(ValueError):
        review_fingerprint({"phase": "section", "target_ids": ["J1"]}, drawn)
