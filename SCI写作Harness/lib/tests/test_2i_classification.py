"""2I · 裁决 1：`missing_inputs` 的判定权归控制器（切片 2 §17-1）。

证据包由 `packet.py` 按 `required_inputs_by_phase` 核实为完整（记录对应的
`台账/reviews/packets/<record_id>/manifest.json` 里每个必需逻辑名都有文件、副本在盘）时，
复核方返回的 `insufficient_evidence{missing_inputs}`（项级或顶层）一律降级为
`insufficient_research_evidence` → 研究缺口（review 1 / submission 2）；原始值不丢：
`review_record` / `review_result` schema 都是 `additionalProperties:false`、没有 `reviewer_reason_raw`
字段，改记在 issues 的 message 前缀 `[reviewer_reason_raw=missing_inputs] `（项里没有 issue 时补一条
`kind=reviewer_reason_raw` 的注记 issue；顶层原判附在第一个非 pass 项上，前缀带 `(top)`）。
只有控制器自己发现缺文件（组包缺必需输入 / 记录的证据包核实不了）才是 error 2。
已落盘的旧记录（2H 之前写的 missing_inputs）在 `--check` 读取时同样按这条规则判，**不改盘上文件**。
"""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pytest

from core.protocol import exit_code, gate_main
from review_core import judgment
from review_core import packet as K
from review_core import verdict as V
from test_schemas import check as schema_check

RAW = "[reviewer_reason_raw=missing_inputs] "
RAW_TOP = "[reviewer_reason_raw(top)=missing_inputs] "


@pytest.fixture
def root(b2_project, b2_fake_codex):
    # W5：运行期缺省复核后端改为 agent（驱动模型，--run 只导出证据包）；本文件测的是显式选择的 codex 后端（历史兼容）
    from test_w5_helpers import set_reviewer

    set_reviewer(b2_project, "codex")
    return b2_project


def records(root: Path, phase: str) -> list[dict]:
    return [r.doc for r in V.load_records(root, phase)[0]]


def rules(result) -> list[str]:
    return [f.rule for f in result.findings]


def gap_ids(result) -> set[str]:
    return {g.gap_id for g in result.gaps}


def snapshot(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def item(iid, verdict="pass", issues=(), reason=None):
    d = {"item_id": iid, "verdict": verdict, "issues": list(issues)}
    if reason is not None:
        d["reason"] = reason
    return d


def result(items, verdict="pass", issues=(), reason=None):
    return {"verdict": verdict, "reason": reason, "recommended_action": None, "items": items,
            "issues": list(issues), "evidence_seen": []}


ISSUE = {"file": "config/method_facts.json", "line": 7, "kind": "missing_formula_chain",
         "message": "项目里没有 b / b_tilde 的逐式定义"}


def write_old_record(root: Path, phase: str, scope: str, items: tuple[str, ...], res: dict,
                     *, section: str | None = None) -> str:
    """模拟 2I 之前落盘的记录：证据包照常落盘，结果原样（不降级、不加前缀）。"""
    pk = K.build(root, phase, items, section=section)
    assert pk.complete, pk.missing
    rid = V.new_record_id(phase, scope)
    K.write(root, pk, rid)
    V.write_record(root, {
        "record_id": rid, "phase": phase, "packet_fingerprint": pk.fingerprint,
        "criteria_version": pk.criteria_version, "outcome": "ok", "session_id": "old-session",
        "model": "gpt-6-astra", "tokens": 1, "elapsed_s": 1.0, "when": "2026-09-23T15:10:44.376962",
        "target_ids": list(pk.item_ids), "status": "valid", "result": res, "failure": None,
    })
    return rid


# ——————————————————————————— 聚合（纯函数）———————————————————————————

def test_aggregate_default_keeps_reviewer_missing_inputs():
    """没核实证据包（缺省 packet_complete=False）→ 行为不变：missing_inputs 仍最严于研究缺口。"""
    agg = V.aggregate(result([item("J1", "insufficient_evidence", [ISSUE], "missing_inputs")],
                             "insufficient_evidence", reason="missing_inputs"), ["J1"])
    assert (agg.verdict, agg.reason) == ("insufficient_evidence", "missing_inputs")
    assert agg.reviewer_reason_raw == {"top": None, "items": {}}


def test_aggregate_complete_packet_downgrades_item_and_top():
    res = result([item("J1", "insufficient_evidence", [ISSUE], "missing_inputs")],
                 "insufficient_evidence", reason="missing_inputs")
    agg = V.aggregate(res, ["J1"], packet_complete=True, note_file="台账/reviews/packets/x/manifest.json")
    assert (agg.verdict, agg.reason) == ("insufficient_evidence", "insufficient_research_evidence")
    assert agg.name == "research"
    assert agg.reviewer_reason_raw == {"top": "missing_inputs", "items": {"J1": "missing_inputs"}}
    it = agg.normalized["items"][0]
    assert it["reason"] == "insufficient_research_evidence"
    assert it["issues"][0]["message"] == RAW + ISSUE["message"]
    assert any(i["message"].startswith(RAW_TOP) for i in it["issues"])
    assert res["items"][0]["reason"] == "missing_inputs", "不许原地改调用方的结果"
    schema_check("review_result.schema.json", agg.normalized)


def test_aggregate_item_without_issues_gets_a_note():
    agg = V.aggregate(result([item("J1", "insufficient_evidence", (), "missing_inputs")],
                             "insufficient_evidence", reason="missing_inputs"),
                      ["J1"], packet_complete=True, note_file="m.json")
    notes = agg.normalized["items"][0]["issues"]
    assert notes and all(n["kind"] == V.RAW_NOTE_KIND for n in notes)
    assert notes[0]["file"] == "m.json" and notes[0]["message"].startswith(RAW)
    schema_check("review_result.schema.json", agg.normalized)


def test_aggregate_is_idempotent():
    res = result([item("J1", "insufficient_evidence", [ISSUE], "missing_inputs"), item("J8")],
                 "insufficient_evidence", reason="missing_inputs")
    once = V.aggregate(res, ["J1", "J8"], packet_complete=True).normalized
    twice = V.aggregate(once, ["J1", "J8"], packet_complete=True).normalized
    assert once == twice


def test_needs_fix_still_wins_over_downgraded():
    res = result([item("J1", "insufficient_evidence", (), "missing_inputs"),
                  item("J8", "needs_fix", [ISSUE])], "needs_fix")
    agg = V.aggregate(res, ["J1", "J8"], packet_complete=True)
    assert agg.verdict == "needs_fix" and agg.item_levels == {"J1": 1, "J8": 3}


# ——————————————————————————— --run 写新记录 ———————————————————————————

def test_complete_packet_reviewer_missing_inputs_is_research_gap(root, b2_fake_codex):
    """完整证据包 + 复核方项级 missing_inputs → 研究缺口：review 1 / submission 2，不是 error。"""
    b2_fake_codex("pass", ITEM_VERDICTS="J1=insufficient_evidence:missing_inputs")
    judgment.run("preflight", root=root)
    for target, code in (("review", 1), ("submission", 2)):
        res = judgment.check("preflight", root=root, target=target)
        assert res.execution_status != "error", [f.message for f in res.findings]
        assert "preflight_missing_inputs" not in rules(res)
        assert gap_ids(res) == {"preflight_insufficient_research:J1"}
        assert exit_code(res, target) == code
    hit = next(f for f in res.findings if f.rule == "preflight_insufficient_research:J1")
    assert hit.extra["reviewer_reason_raw"] == {"top": "missing_inputs", "items": {"J1": "missing_inputs"}}
    assert "missing_inputs" in hit.message
    j1 = next(r for r in records(root, "preflight") if r["target_ids"] == ["J1"])
    schema_check("review_record.schema.json", j1)
    assert (j1["result"]["verdict"], j1["result"]["reason"]) == ("insufficient_evidence", "insufficient_research_evidence")
    it = j1["result"]["items"][0]
    assert it["reason"] == "insufficient_research_evidence"
    assert it["issues"] and all(i["message"].startswith((RAW, RAW_TOP)) for i in it["issues"])
    assert it["issues"][0]["file"] == K.packet_manifest_path(j1["record_id"])


def test_top_level_only_missing_inputs_is_downgraded(root, b2_fake_codex):
    """顶层 missing_inputs（项级是研究缺口）同样降级；顶层原判附在该项的注记里。"""
    b2_fake_codex("pass", ITEM_VERDICTS="J3=insufficient_evidence:insufficient_research_evidence",
                  TOP_VERDICT="insufficient_evidence")      # 假 Codex：顶层 insufficient_evidence 一律带 missing_inputs
    judgment.run("preflight", root=root)
    res = judgment.check("preflight", root=root, target="review")
    assert res.execution_status != "error"
    assert exit_code(res, "review") == 1 and exit_code(res, "submission") == 2
    assert "preflight_insufficient_research:J3" in gap_ids(res)
    for r in records(root, "preflight"):
        assert r["result"]["reason"] != "missing_inputs"
    j3 = next(r for r in records(root, "preflight") if r["target_ids"] == ["J3"])
    assert any(i["message"].startswith(RAW_TOP) for i in j3["result"]["items"][0]["issues"])


def test_section_record_item_missing_inputs_is_downgraded(root, b2_fake_codex):
    b2_fake_codex("pass", ITEM_VERDICTS="J7=insufficient_evidence:missing_inputs")
    judgment.run("section", root=root, section="experiments")
    res = judgment.check("section", root=root, target="review")
    assert res.execution_status != "error"
    assert "section_insufficient_research:experiments" in gap_ids(res)
    assert "section_missing_inputs" not in rules(res)


def test_readiness_gate_sees_research_gap_not_error(tmp_project, d4_ledger, d4_claims, b2_review_inputs,
                                                    b2_fake_codex):
    """S2.5 闸（进程内调同一个 check）：同样是 review 1 / submission 2。"""
    import scripts.check_research_readiness as readiness

    project = tmp_project("real_t1")
    d4_ledger(project)
    d4_claims(project, keep=("C1",))
    b2_review_inputs(project)
    from test_w5_helpers import set_reviewer

    set_reviewer(project, "codex")          # W5：显式 codex 后端（缺省是 agent）
    b2_fake_codex("pass", ITEM_VERDICTS="J8=insufficient_evidence:missing_inputs")
    judgment.run("preflight", root=project)
    for target, want in (("review", 1), ("submission", 2)):
        buf = io.StringIO()
        code = gate_main(readiness.main, ["--target", target, "--json"], stream=buf)
        payload = json.loads(buf.getvalue())
        assert code == want and payload["execution_status"] != "error"
        assert "preflight_insufficient_research:J8" in {g["gap_id"] for g in payload["gaps"]}


# ——————————————————————————— 旧记录：--check 读取时照同一规则，不改盘 ———————————————————————————

def test_old_record_is_downgraded_on_check_without_writing(root):
    rid = write_old_record(root, "preflight", "J1", ("J1",), result(
        [item("J1", "insufficient_evidence", [ISSUE], "missing_inputs")],
        "insufficient_evidence", reason="missing_inputs"))
    before = snapshot(root)
    for target, code in (("review", 1), ("submission", 2)):
        res = judgment.check("preflight", root=root, target=target)
        assert res.execution_status != "error" and exit_code(res, target) == code
        assert "preflight_insufficient_research:J1" in gap_ids(res)
        hit = next(f for f in res.findings if f.rule == "preflight_insufficient_research:J1")
        assert hit.extra["record_id"] == rid
        assert hit.extra["issues"][0]["message"].startswith(RAW)
    assert snapshot(root) == before, "--check 改了盘上文件"
    doc = json.loads((K.reviews_dir(root) / f"{rid}.json").read_text(encoding="utf-8"))
    assert doc["result"]["items"][0]["reason"] == "missing_inputs", "旧记录盘上原样保留"


# ——————————————————————————— 控制器发现缺文件 → error 2 ———————————————————————————

def test_controller_missing_input_is_still_error_2(root, tmp_path, b2_fake_codex):
    """控制器组包就缺必需输入：不调用，error 2（与复核方怎么说无关）。"""
    (root / "config" / "positioning.md").unlink()                # J3 要 positioning
    b2_fake_codex("pass", COUNTER=tmp_path / "count.txt")
    judgment.run("preflight", root=root)
    res = judgment.check("preflight", root=root, target="review")
    assert res.execution_status == "error" and exit_code(res, "review") == 2
    assert exit_code(res, "submission") == 2
    miss = [f for f in res.findings if f.rule == "preflight_missing_inputs"]
    assert miss and miss[0].file == "config/positioning.md"


def test_unverifiable_packet_keeps_reviewer_missing_inputs_as_error(root):
    """记录的证据包副本不全（控制器核实不了「完整」）→ 不降级：复核方的 missing_inputs 仍是 error 2。"""
    rid = write_old_record(root, "preflight", "J8", ("J8",), result(
        [item("J8", "insufficient_evidence", [ISSUE], "missing_inputs")],
        "insufficient_evidence", reason="missing_inputs"))
    copy = root / K.packet_file_path(rid, "config/symbols.json")
    assert copy.is_file()
    copy.unlink()
    ok, why = K.verify_record_packet(root, rid)
    assert not ok and "symbols" in why
    res = judgment.check("preflight", root=root, target="review")
    assert res.execution_status == "error" and exit_code(res, "review") == 2
    assert "preflight_missing_inputs" in rules(res)


def test_manifest_without_required_logical_is_not_complete(root):
    rid = write_old_record(root, "preflight", "J8", ("J8",), result(
        [item("J8", "insufficient_evidence", (), "missing_inputs")],
        "insufficient_evidence", reason="missing_inputs"))
    mf = K.packets_dir(root) / rid / "manifest.json"
    doc = json.loads(mf.read_text(encoding="utf-8"))
    doc["files"] = [f for f in doc["files"] if f["logical"] != "symbols"]
    mf.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    ok, why = K.verify_record_packet(root, rid)
    assert not ok and "symbols" in why
    assert exit_code(judgment.check("preflight", root=root, target="review"), "review") == 2


def test_missing_manifest_is_not_complete(root):
    rid = write_old_record(root, "preflight", "J1", ("J1",), result(
        [item("J1", "insufficient_evidence", (), "missing_inputs")],
        "insufficient_evidence", reason="missing_inputs"))
    (K.packets_dir(root) / rid / "manifest.json").unlink()
    assert K.verify_record_packet(root, rid)[0] is False
    assert judgment.check("preflight", root=root, target="review").execution_status == "error"
