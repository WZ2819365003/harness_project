"""2B · `review_judgment`：三级复核的 --run / --check（切片 2 §3B / §6B-11 / §7G-17；用例 10 / 11 / 14 / 23）。

全部走假 Codex。`--check` 只读；`--run` 只对缺有效记录 / 只有 call_failed 的范围起调用；
同一份输入上的 needs_fix 拒绝重抽；记录状态由 runner 的 `refresh_records` 落盘。
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from core import state as st
from core.paths import HARNESS_ROOT
from core.protocol import exit_code
from d2_helpers import run_script
from review_core import codex_call, judgment
from review_core import packet as K
from review_core import verdict as V
from test_schemas import check as schema_check


@pytest.fixture
def root(b2_project, b2_fake_codex):
    # W5：运行期缺省复核后端改为 agent（驱动模型，--run 只导出证据包）；本文件测的是显式选择的 codex 后端（历史兼容）
    from test_w5_helpers import set_reviewer

    set_reviewer(b2_project, "codex")
    return b2_project


def calls(tmp_path: Path) -> int:
    f = tmp_path / "count.txt"
    return int(f.read_text().strip()) if f.exists() else 0


def records(root: Path, phase: str) -> list[dict]:
    return [r.doc for r in V.load_records(root, phase)[0]]


def rules(result) -> list[str]:
    return [f.rule for f in result.findings]


def gap_ids(result) -> set[str]:
    return {g.gap_id for g in result.gaps}


def snapshot(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def touch_byte(f: Path) -> bytes:
    original = f.read_bytes()
    f.write_bytes(original + b" ")
    return original


# ——————————————————————————— preflight：用例 11 ———————————————————————————

def test_no_records_is_a_gap_per_item(root):
    res = judgment.check("preflight", root=root, target="review")
    assert gap_ids(res) == {"preflight_missing:J1", "preflight_missing:J3", "preflight_missing:J8"}
    assert exit_code(res, "review") == 1 and exit_code(res, "submission") == 2
    assert all(g.owner == judgment.OWNER_REVIEW for g in res.gaps)


def test_run_pass_then_check_is_0(root, tmp_path, b2_fake_codex):
    b2_fake_codex("pass", COUNTER=tmp_path / "count.txt")
    res = judgment.run("preflight", root=root)
    assert exit_code(res, "review") == 0, [f.message for f in res.findings]
    assert calls(tmp_path) == 3                                  # J1 / J3 / J8 各一次新会话
    recs = records(root, "preflight")
    assert sorted(r["target_ids"][0] for r in recs) == ["J1", "J3", "J8"]
    for r in recs:
        schema_check("review_record.schema.json", r)
        assert r["status"] == "valid" and r["outcome"] == "ok" and r["result"]["verdict"] == "pass"
        manifest = json.loads((K.packets_dir(root) / r["record_id"] / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["fingerprint"] == r["packet_fingerprint"]
    assert exit_code(judgment.check("preflight", root=root, target="submission"), "submission") == 0


def test_needs_fix_is_blocked_and_located(root, b2_fake_codex):
    """用例 11：埋点 needs_fix → preflight --check 2 并定位到 文件:行。"""
    b2_fake_codex("pass", ITEM_VERDICTS="J8=needs_fix", ISSUE_FILE="config/method_facts.json", ISSUE_LINE=4,
                  ISSUE_MSG="梯度有界的推导在 y→0 时不成立")
    judgment.run("preflight", root=root)
    res = judgment.check("preflight", root=root, target="review")
    assert exit_code(res, "review") == 2
    hit = [f for f in res.findings if f.rule == "preflight_needs_fix"]
    assert len(hit) == 1
    assert (hit[0].file, hit[0].line) == ("config/method_facts.json", 4)
    assert "梯度有界" in hit[0].message and hit[0].extra["item_id"] == "J8"


def test_fix_input_then_rerun_passes(root, tmp_path, b2_fake_codex):
    """改正后 pass：改了 J8 的输入 → 旧 needs_fix 失效 → 重跑只调 J8 → 0。"""
    b2_fake_codex("pass", ITEM_VERDICTS="J8=needs_fix", COUNTER=tmp_path / "count.txt")
    judgment.run("preflight", root=root)
    assert calls(tmp_path) == 3
    touch_byte(root / "config" / "symbols.json")                 # 只有 J8 的包含 symbols
    mid = judgment.check("preflight", root=root, target="review")
    assert gap_ids(mid) == {"preflight_missing:J8"} and "preflight_needs_fix" not in rules(mid)
    b2_fake_codex("pass", ITEM_VERDICTS=None)
    res = judgment.run("preflight", root=root)
    assert calls(tmp_path) == 4, "J1/J3 的有效 pass 应复用、不重跑"
    assert exit_code(res, "review") == 0


def test_rerun_on_unchanged_input_is_refused(root, tmp_path, b2_fake_codex):
    b2_fake_codex("needs_fix", COUNTER=tmp_path / "count.txt")
    judgment.run("preflight", root=root)
    b2_fake_codex("pass", COUNTER=tmp_path / "count.txt")        # 想换个运气
    res = judgment.run("preflight", root=root)
    assert calls(tmp_path) == 3, "同一份输入上已有 needs_fix：不许重抽"
    assert rules(res).count("review_rerun_refused") == 3
    assert exit_code(res, "review") == 2


def test_valid_pass_is_reused_not_rerun(root, tmp_path, b2_fake_codex):
    b2_fake_codex("pass", COUNTER=tmp_path / "count.txt")
    judgment.run("preflight", root=root)
    judgment.run("preflight", root=root)
    assert calls(tmp_path) == 3 and len(records(root, "preflight")) == 3


def test_missing_required_input_is_error_2_and_no_call(root, tmp_path, b2_fake_codex):
    """用例 11：缺 required_inputs → insufficient_evidence{missing_inputs} → 2（该项不调用）。"""
    (root / "config" / "positioning.md").unlink()                # J3 要 positioning
    b2_fake_codex("pass", COUNTER=tmp_path / "count.txt")
    res = judgment.run("preflight", root=root)
    assert calls(tmp_path) == 2                                  # J1、J8 照常；J3 不调
    for r in (res, judgment.check("preflight", root=root, target="review")):
        assert r.execution_status == "error" and exit_code(r, "review") == 2
        miss = [f for f in r.findings if f.rule == "preflight_missing_inputs"]
        assert miss[0].file == "config/positioning.md"
        assert miss[0].extra["missing_inputs"] == [
            {"logical": "positioning", "path": "config/positioning.md", "item_ids": ["J3"]}]


def test_codex_reported_missing_inputs_is_error(root, b2_fake_codex):
    """§17-1（2I）改口径：证据包由控制器核实完整时，复核方报的 missing_inputs 改记研究缺口，不再是 error；
    「控制器发现缺文件 → error 2」见上一条与 test_2i_classification.py。"""
    b2_fake_codex("pass", ITEM_VERDICTS="J1=insufficient_evidence:missing_inputs")
    judgment.run("preflight", root=root)
    res = judgment.check("preflight", root=root, target="review")
    assert res.execution_status != "error" and "preflight_missing_inputs" not in rules(res)
    assert gap_ids(res) == {"preflight_insufficient_research:J1"}


def test_insufficient_research_evidence_is_a_gap(root, b2_fake_codex):
    b2_fake_codex("pass", ITEM_VERDICTS="J3=insufficient_evidence:insufficient_research_evidence")
    judgment.run("preflight", root=root)
    res = judgment.check("preflight", root=root, target="review")
    assert gap_ids(res) == {"preflight_insufficient_research:J3"}
    assert exit_code(res, "review") == 1 and exit_code(res, "submission") == 2


# ——————————————————————————— 调用失败（用例 10）———————————————————————————

def test_call_failed_is_recorded_and_blocks_then_retry_passes(root, tmp_path, b2_fake_codex):
    b2_fake_codex("rc2", COUNTER=tmp_path / "count.txt")
    res = judgment.run("preflight", root=root)
    assert calls(tmp_path) == 9                                  # 3 项 × (1 + 重试 2)
    recs = records(root, "preflight")
    assert {r["outcome"] for r in recs} == {"call_failed"}
    assert all(r["failure"]["kind"] == "rc_nonzero" and r["failure"]["attempts"] == 3 for r in recs)
    assert all("result" not in r for r in recs), "call_failed 不许写出 pass 结果"
    assert rules(res).count("preflight_call_failed") == 3 and exit_code(res, "review") == 2
    b2_fake_codex("pass", COUNTER=tmp_path / "count.txt")
    assert exit_code(judgment.run("preflight", root=root), "review") == 0   # 只重试 call_failed


def test_garbage_is_schema_invalid_call_failed(root, b2_fake_codex):
    b2_fake_codex("garbage")
    judgment.run("preflight", root=root)
    assert {r["failure"]["kind"] for r in records(root, "preflight")} == {"schema_invalid"}


@pytest.mark.parametrize("env", [
    {"ITEMS": "J1,J1"},                  # 重复项
    {"ITEMS": "J3"},                     # 缺项 + 多项
    {"EVIDENCE": ""},                    # evidence_seen 没覆盖证据包
])
def test_semantically_bad_results_are_schema_invalid(root, b2_fake_codex, env):
    b2_fake_codex("pass", **env)
    res = judgment.run("preflight", root=root)
    failures = {r["target_ids"][0]: r["failure"] for r in records(root, "preflight") if r["outcome"] == "call_failed"}
    assert "J1" in failures and failures["J1"]["kind"] == "schema_invalid" and failures["J1"]["attempts"] == 3
    assert "preflight_call_failed" in rules(res)


def test_top_level_pass_with_item_needs_fix_is_stored_as_needs_fix(root, b2_fake_codex):
    b2_fake_codex("pass", ITEM_VERDICTS="J1=needs_fix", TOP_VERDICT="pass")
    judgment.run("preflight", root=root)
    j1 = next(r for r in records(root, "preflight") if r["target_ids"] == ["J1"])
    assert j1["result"]["verdict"] == "needs_fix"
    assert "preflight_needs_fix" in rules(judgment.check("preflight", root=root, target="review"))


def test_pass_with_issues_is_stored_as_needs_fix(root, b2_fake_codex):
    b2_fake_codex("pass", PASS_WITH_ISSUES=1)
    judgment.run("preflight", root=root)
    assert {r["result"]["verdict"] for r in records(root, "preflight")} == {"needs_fix"}


# ——————————————————————————— 只读 / superseded / 失效（用例 14，§7G-17）———————————————————————————

def test_check_is_read_only(root, b2_fake_codex):
    b2_fake_codex("pass", ITEM_VERDICTS="J8=needs_fix")
    judgment.run("preflight", root=root)
    touch_byte(root / "config" / "claims.json")                  # 让记录在算法上失效
    before = snapshot(root)
    for phase in ("preflight", "section", "final"):
        for target in ("review", "submission"):
            judgment.check(phase, root=root, target=target)
    assert snapshot(root) == before, "--check 写了文件（含状态字段）"
    assert {r["status"] for r in records(root, "preflight")} == {"valid"}   # 落盘只由 runner 做


def test_input_changed_during_call_is_superseded(root, monkeypatch, b2_fake_codex):
    real = codex_call.run_call

    def edit_while_running(*a, **kw):
        res = real(*a, **kw)
        touch_byte(root / "config" / "claims.json")
        return res

    monkeypatch.setattr(codex_call, "run_call", edit_while_running)
    judgment.run("preflight", root=root)
    recs = records(root, "preflight")
    assert recs and recs[0]["status"] == "superseded"
    res = judgment.check("preflight", root=root, target="review")
    assert "preflight_missing:J1" in gap_ids(res), "superseded 的 pass 不许生效"


def test_runner_hook_persists_invalidation(root, b2_fake_codex):
    """用例 14：记录存在、改一个字符 → runner 跑闸前在锁内把记录标 invalidated。"""
    b2_fake_codex("pass")
    judgment.run("preflight", root=root)
    ids = sorted(r["record_id"] for r in records(root, "preflight"))
    touch_byte(root / "config" / "claims.json")                  # J1/J3/J8 都读主张表
    assert sorted(st._refresh_review_records(root, "review")) == ids
    assert {r["status"] for r in records(root, "preflight")} == {"invalidated"}
    assert gap_ids(judgment.check("preflight", root=root, target="review")) == {
        "preflight_missing:J1", "preflight_missing:J3", "preflight_missing:J8"}


# ——————————————————————————— section（S5 闸）———————————————————————————

def test_section_run_one_call_many_items(root, tmp_path, b2_fake_codex):
    b2_fake_codex("pass", COUNTER=tmp_path / "count.txt")
    res = judgment.run("section", root=root, section="experiments")
    assert calls(tmp_path) == 1 and exit_code(res, "review") == 0
    (rec,) = records(root, "section")
    assert rec["target_ids"] == ["J1", "J2", "J5", "J7", "J9"]
    assert V.parse_record_id(rec["record_id"]) == ("section", "experiments")


def test_section_edit_one_char_invalidates(root, b2_fake_codex):
    """用例 14：复核记录存在但稿件改一个字符 → 失效；改台账而正文未改 → 同样失效。"""
    judgment.run("section", root=root)
    assert exit_code(judgment.check("section", root=root, target="review"), "review") == 0
    tex = root / "paper" / "sections" / "experiments.tex"
    original = tex.read_bytes()
    tex.write_bytes(original.replace(b"reduces", b"reduce", 1))
    res = judgment.check("section", root=root, target="review")
    assert gap_ids(res) == {"section_review_missing:experiments"}
    tex.write_bytes(original)
    assert exit_code(judgment.check("section", root=root, target="review"), "review") == 0
    touch_byte(root / "evidence" / "ledger.json")
    assert gap_ids(judgment.check("section", root=root, target="review")) == {"section_review_missing:experiments"}


def test_section_needs_fix_blocks(root, b2_fake_codex):
    b2_fake_codex("pass", ITEM_VERDICTS="J5=needs_fix", ISSUE_FILE="paper/sections/experiments.tex", ISSUE_LINE=5)
    judgment.run("section", root=root)
    res = judgment.check("section", root=root, target="review")
    hit = [f for f in res.findings if f.rule == "section_needs_fix"]
    assert hit and (hit[0].file, hit[0].line) == ("paper/sections/experiments.tex", 5)
    assert exit_code(res, "review") == 2


def test_section_check_covers_every_writing_unit(root, b2_fake_codex):
    judgment.run("section", root=root, section="experiments")
    (root / "paper" / "sections" / "method.tex").write_text("Method.\n", encoding="utf-8")
    res = judgment.check("section", root=root, target="review")
    assert gap_ids(res) == {"section_review_missing:method"}


def test_section_with_zero_units_is_an_error(root):
    for f in (root / "paper" / "sections").glob("*.tex"):
        f.unlink()
    res = judgment.check("section", root=root, target="review")
    assert res.execution_status == "error" and exit_code(res, "review") == 2


# ——————————————————————————— final 机制（用例 23）———————————————————————————

@pytest.fixture
def final_ready(root):
    (root / "config" / "reuse_sources.json").write_text('{"sources": []}\n', encoding="utf-8")
    (root / "台账" / "near_duplicate.json").write_text('{"matches": []}\n', encoding="utf-8")
    return root


def test_final_without_j10_inputs_is_an_error(root):
    res = judgment.check("final", root=root, target="review")
    assert res.execution_status == "error"
    miss = [f for f in res.findings if f.rule == "final_missing_inputs"]
    assert {m["logical"] for m in miss[0].extra["missing_inputs"]} == {"reuse_sources", "near_duplicate_report"}


def test_final_four_groups_cover_all_items(final_ready, tmp_path, b2_fake_codex):
    b2_fake_codex("pass", COUNTER=tmp_path / "count.txt")
    res = judgment.run("final", root=final_ready)
    assert calls(tmp_path) == 4 and exit_code(res, "review") == 0


def test_final_one_group_missing_is_coverage_incomplete(final_ready, b2_fake_codex):
    """用例 23：四组缺一组 → required_item_ids 未覆盖 → 阻断，不被其他组 pass 抵消。"""
    judgment.run("final", root=final_ready)
    g2 = next(r for r in records(final_ready, "final") if V.parse_record_id(r["record_id"])[1].startswith("G2"))
    (K.reviews_dir(final_ready) / f"{g2['record_id']}.json").unlink()
    res = judgment.check("final", root=final_ready, target="review")
    hit = [f for f in res.findings if f.rule == "final_coverage_incomplete"]
    assert hit and hit[0].extra["missing_item_ids"] == ["J2", "J5", "J7"]
    assert exit_code(res, "review") == 2 and exit_code(res, "submission") == 2


def test_final_group_invalidated_is_coverage_incomplete(final_ready, b2_fake_codex):
    judgment.run("final", root=final_ready)
    touch_byte(final_ready / "config" / "symbols.json")          # 只有 G4（J4）与 G1（J8）读符号表
    res = judgment.check("final", root=final_ready, target="review")
    hit = [f for f in res.findings if f.rule == "final_coverage_incomplete"]
    assert hit and set(hit[0].extra["missing_item_ids"]) == {"J1", "J8", "J4", "J6"}


def test_final_needs_fix_in_one_group_blocks_despite_other_passes(final_ready, b2_fake_codex):
    b2_fake_codex("pass", ITEM_VERDICTS="J9=needs_fix")
    judgment.run("final", root=final_ready)
    res = judgment.check("final", root=final_ready, target="review")
    assert "final_needs_fix" in rules(res) and "final_coverage_incomplete" not in rules(res)
    assert exit_code(res, "review") == 2


# ——————————————————————————— 预算（§6B-9）———————————————————————————

def test_budget_exhausted_leaves_items_pending(root, tmp_path, b2_fake_codex):
    paper = root / "config" / "paper.json"
    doc = json.loads(paper.read_text(encoding="utf-8"))
    doc["codex_budget"] = {"max_calls": 1, "max_tokens": 100000}
    paper.write_text(json.dumps(doc), encoding="utf-8")
    b2_fake_codex("pass", COUNTER=tmp_path / "count.txt")
    res = judgment.run("preflight", root=root)
    assert calls(tmp_path) == 1 and len(records(root, "preflight")) == 1
    assert len(list(K.packets_dir(root).iterdir())) == 1, "预算用完的范围不该留下证据包"
    assert "review_budget_exhausted" in gap_ids(res)
    assert {"preflight_missing:J3", "preflight_missing:J8"} <= gap_ids(res)
    assert exit_code(res, "review") == 1 and exit_code(res, "submission") == 2
    chk = judgment.check("preflight", root=root, target="review")
    assert "review_budget_exhausted" in gap_ids(chk)


# ——————————————————————————— 提示词 ———————————————————————————

def test_prompt_has_fixed_header_guidance_packet_list_and_output_spec(root, b2_fake_codex):
    judgment.run("preflight", root=root)
    call_dirs = sorted((root / "台账" / "codex").glob("*-review-*"))
    prompt = (call_dirs[0] / "prompt.txt").read_text(encoding="utf-8")
    assert prompt.startswith("【独立复核 · 固定头】")
    assert "没有参与" in prompt and "只看证据包" in prompt
    assert "### J" in prompt and "TODO" not in prompt
    assert "【证据包】" in prompt and "/manifest.json`" in prompt and "/files/config/claims.json`" in prompt
    assert "\nitem_ids: J" in prompt and "【输出要求】" in prompt and "evidence_seen" in prompt


def test_contract_guidance_is_filled_for_all_ten_items():
    from review_core.criteria import load_criteria

    crit = load_criteria()
    assert [it.item_id for it in crit.items] == [f"J{i}" for i in range(1, 11)]
    for it in crit.items:
        assert it.prompt_zh and "TODO" not in it.prompt_zh and len(it.prompt_zh) > 120, it.item_id


# ——————————————————————————— CLI ———————————————————————————

def test_cli_check_and_run(root, b2_fake_codex):
    code, payload = run_script("review_judgment", ["--phase", "preflight", "--check", "--target", "review"])
    assert code == 1 and {g["gap_id"] for g in payload["gaps"]} >= {"preflight_missing:J1"}
    code, payload = run_script("review_judgment", ["--phase", "preflight", "--run", "--target", "review"])
    assert code == 0 and payload["execution_status"] == "ok"


def test_cli_section_flag_only_with_run(root):
    code, payload = run_script("review_judgment", ["--phase", "section", "--check", "--section", "experiments"])
    assert code == 2 and payload["execution_status"] == "error"


def test_gate_subprocess_emits_valid_gate_result(root):
    """S5 的 argv 闸条目 `["review_judgment.py","--phase","section","--check"]` 真起子进程。"""
    env = {**os.environ, "SCI_PROJECT": str(root)}
    proc = subprocess.run(
        [sys.executable, str(HARNESS_ROOT / "lib" / "scripts" / "review_judgment.py"),
         "--phase", "section", "--check", "--target", "submission", "--json"],
        cwd=str(HARNESS_ROOT), env=env, capture_output=True, text=True, timeout=120,
    )
    payload = json.loads(proc.stdout)
    assert st._gate_result_schema_errors(payload) == []
    assert proc.returncode == 2 and payload["target"] == "submission"
    assert {g["gap_id"] for g in payload["gaps"]} == {"section_review_missing:experiments"}


# ——————————————————————————— J9 × check_citations 约定（2E 交付，fable 采纳）———————————————————————————

def _candidates(root: Path, rows: list[tuple[str, str]]) -> None:
    doc = {"version": 1, "generator": "build_citation_candidates.py", "lexicon_version": "2e.1", "lexicon": [],
           "candidates": [{"section": sec, "file": f"paper/sections/{sec}.tex", "line": 1, "claim_digest": d,
                           "text": "x", "cite_keys": ["k"], "marked": False, "bib_markers": [],
                           "comparative_terms": ["unlike"]} for sec, d in rows]}
    (root / "台账" / "citation_candidates.json").write_text(json.dumps(doc) + "\n", encoding="utf-8")


def test_j9_section_record_lists_the_claims_it_covers(root, b2_fake_codex):
    """section 记录的 `target_ids` = 判断项 + 本节每个候选论断的 `claim:<claim_digest>`。"""
    _candidates(root, [("experiments", "b" * 64), ("experiments", "a" * 64), ("related_work", "c" * 64)])
    judgment.run("section", root=root, section="experiments")
    (rec,) = records(root, "section")
    assert rec["target_ids"] == ["J1", "J2", "J5", "J7", "J9", "claim:" + "a" * 64, "claim:" + "b" * 64]
    schema_check("review_record.schema.json", rec)
    assert exit_code(judgment.check("section", root=root, target="review"), "review") == 0


@pytest.mark.parametrize("what", ["candidates", "section_text"])
def test_refresh_invalidates_j9_record_and_keeps_target_ids(root, b2_fake_codex, what):
    """正文或 `台账/citation_candidates.json` 变了 → 相关 section 记录 invalidated，`target_ids` 原样保留。"""
    _candidates(root, [("experiments", "a" * 64)])
    judgment.run("section", root=root, section="experiments")
    (before,) = records(root, "section")
    if what == "candidates":
        _candidates(root, [("experiments", "a" * 64), ("experiments", "d" * 64)])
    else:
        touch_byte(root / "paper" / "sections" / "experiments.tex")
    assert V.refresh_records(root, "review") == [before["record_id"]]
    (after,) = records(root, "section")
    assert after["status"] == "invalidated" and after["target_ids"] == before["target_ids"]


def test_check_citations_reads_our_j9_record(root, b2_fake_codex):
    """2E 的 `check_citations` 以 `status=valid` + `target_ids ∋ claim:<digest>` + J9 结论判「已复核」。"""
    import scripts.check_citations as cc

    _candidates(root, [("experiments", "a" * 64)])
    judgment.run("section", root=root, section="experiments")
    seen = cc.j9_section_verdicts(K.reviews_dir(root))
    assert seen["a" * 64]["verdict"] == "pass"
    touch_byte(root / "paper" / "sections" / "experiments.tex")
    V.refresh_records(root, "review")
    assert "a" * 64 not in cc.j9_section_verdicts(K.reviews_dir(root))
