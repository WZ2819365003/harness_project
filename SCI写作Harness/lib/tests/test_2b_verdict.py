"""2B · 结论聚合、审查记录与失效（切片 2 §6B-11 / §6B-12 / §7B-5 / §7G-17；用例 14）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from review_core import packet as K
from review_core import verdict as V
from test_schemas import check, refute


def item(iid, verdict="pass", issues=(), reason=None):
    d = {"item_id": iid, "verdict": verdict, "issues": list(issues)}
    if reason is not None:
        d["reason"] = reason
    return d


def result(items, verdict="pass", issues=(), reason=None, evidence=()):
    return {"verdict": verdict, "reason": reason, "recommended_action": None, "items": items,
            "issues": list(issues), "evidence_seen": list(evidence)}


ISSUE = {"file": "config/claims.json", "line": 3, "kind": "claim_unsupported", "message": "不成立"}


# ——————————————————————————— 聚合反例（§6B-11）———————————————————————————

def test_missing_item_is_invalid():
    with pytest.raises(V.ResultInvalid, match=r"缺请求项 \['J8'\]"):
        V.aggregate(result([item("J1")]), ["J1", "J8"])


def test_duplicate_item_is_invalid():
    with pytest.raises(V.ResultInvalid, match="重复"):
        V.aggregate(result([item("J1"), item("J1")]), ["J1"])


def test_extra_item_is_invalid():
    with pytest.raises(V.ResultInvalid, match="多出"):
        V.aggregate(result([item("J1"), item("J3")]), ["J1"])


def test_top_level_pass_but_item_needs_fix_is_needs_fix():
    agg = V.aggregate(result([item("J1"), item("J8", "needs_fix", [ISSUE])], verdict="pass"), ["J1", "J8"])
    assert agg.verdict == "needs_fix" and agg.normalized["verdict"] == "needs_fix"
    assert agg.item_levels == {"J1": 0, "J8": 3}
    assert [i["item_id"] for i in agg.issues] == ["J8"]


def test_pass_with_issues_is_needs_fix():
    agg = V.aggregate(result([item("J1", "pass", [ISSUE])]), ["J1"])
    assert agg.verdict == "needs_fix" and agg.normalized["items"][0]["verdict"] == "needs_fix"


def test_top_level_issues_make_needs_fix():
    agg = V.aggregate(result([item("J1")], issues=[ISSUE]), ["J1"])
    assert agg.verdict == "needs_fix" and agg.issues[0]["item_id"] is None


def test_severity_order():
    research = item("J1", "insufficient_evidence", reason="insufficient_research_evidence")
    missing = item("J3", "insufficient_evidence", reason="missing_inputs")
    agg = V.aggregate(result([research, missing, item("J8")]), ["J1", "J3", "J8"])
    assert (agg.verdict, agg.reason) == ("insufficient_evidence", "missing_inputs")
    agg = V.aggregate(result([research, item("J8")]), ["J1", "J8"])
    assert (agg.verdict, agg.reason) == ("insufficient_evidence", "insufficient_research_evidence")
    agg = V.aggregate(result([research, item("J8", "needs_fix", [ISSUE])]), ["J1", "J8"])
    assert agg.verdict == "needs_fix" and agg.reason is None
    check("review_result.schema.json", agg.normalized)


def test_reported_top_verdict_counts_too():
    agg = V.aggregate(result([item("J1")], verdict="needs_fix"), ["J1"])
    assert agg.verdict == "needs_fix"


def test_result_problem_requires_evidence_coverage():
    ok = result([item("J1")], evidence=["台账/reviews/packets/p/files/config/claims.json"])
    ev = [("config/claims.json", "台账/reviews/packets/p/files/config/claims.json"),
          ("config/method_facts.json", "台账/reviews/packets/p/files/config/method_facts.json")]
    assert "evidence_seen" in V.result_problem(ok, ["J1"], evidence=ev)
    ok["evidence_seen"].append("config/method_facts.json")          # 写原路径也认
    assert V.result_problem(ok, ["J1"], evidence=ev) is None
    assert "缺请求项" in V.result_problem(ok, ["J1", "J8"], evidence=ev)


# ——————————————————————————— 记录与刷新（§7G-17 / 用例 14）———————————————————————————

@pytest.fixture
def root(b2_project):
    return b2_project


def make_record(root: Path, item_id="J1", *, verdict="pass", status="valid", fingerprint=None) -> dict:
    pk = K.build(root, "preflight", [item_id])
    rid = V.new_record_id("preflight", item_id)
    res = result([item(item_id, verdict, [ISSUE] if verdict == "needs_fix" else [])], verdict=verdict)
    doc = {
        "record_id": rid, "phase": "preflight", "packet_fingerprint": fingerprint or pk.fingerprint,
        "criteria_version": pk.criteria_version, "outcome": "ok", "result": res, "session_id": "s",
        "model": "gpt-6-astra", "tokens": 150, "elapsed_s": 1.0, "when": "2026-09-23T10:00:00.000001",
        "target_ids": [item_id], "status": status, "failure": None,
    }
    V.write_record(root, doc)
    return doc


def status_on_disk(root: Path, rid: str) -> str:
    return json.loads((K.reviews_dir(root) / f"{rid}.json").read_text(encoding="utf-8"))["status"]


def test_record_ids_round_trip():
    rid = V.new_record_id("final", "G1_方法与理论")
    assert V.parse_record_id(rid) == ("final", "G1_方法与理论")
    assert V.parse_record_id("preflight_J1.json") is None


def test_write_record_validates_schema(root):
    doc = make_record(root)
    check("review_record.schema.json", doc)
    bad = dict(doc, record_id=V.new_record_id("preflight", "J1"), status="maybe")
    with pytest.raises(ValueError, match="review_record"):
        V.write_record(root, bad)
    with pytest.raises(FileExistsError):
        V.write_record(root, doc)


def test_ok_record_without_result_fails_schema(root):
    doc = make_record(root)
    broken = {k: v for k, v in doc.items() if k != "result"}
    refute("review_record.schema.json", broken)


def test_refresh_invalidates_after_input_change_and_revalidates_after_revert(root):
    doc = make_record(root)
    rid = doc["record_id"]
    assert V.refresh_records(root, "review") == []
    f = root / "config" / "claims.json"
    original = f.read_bytes()
    f.write_bytes(original.replace(b"lowers", b"lower", 1))
    assert f.read_bytes() != original
    assert V.refresh_records(root, "review") == [rid]
    assert status_on_disk(root, rid) == "invalidated"
    assert V.refresh_records(root, "review") == []          # 已标过，不重复报
    f.write_bytes(original)
    assert V.refresh_records(root, "review") == []
    assert status_on_disk(root, rid) == "valid"             # 输入改回原样：结论针对的正是这份输入


def test_refresh_leaves_superseded_and_foreign_files_alone(root):
    doc = make_record(root, status="superseded")
    rd = K.reviews_dir(root)
    (rd / "figure_fig1.json").write_text('{"note": "2C 的记录"}', encoding="utf-8")
    (rd / "preflight_J1.json").write_text('{"note": "DAG 夹具占位"}', encoding="utf-8")
    before = {p.name: p.read_bytes() for p in rd.glob("*.json")}
    (root / "config" / "claims.json").write_text("{}", encoding="utf-8")
    assert V.refresh_records(root, "review") == []
    assert {p.name: p.read_bytes() for p in rd.glob("*.json")} == before
    assert status_on_disk(root, doc["record_id"]) == "superseded"


def test_refresh_without_reviews_dir_touches_nothing(tmp_path):
    (tmp_path / "config").mkdir()
    assert V.refresh_records(tmp_path, "review") == []
    assert not (tmp_path / "台账").exists()


def test_criteria_version_bump_invalidates_everything(root, tmp_path, monkeypatch):
    from review_core import criteria as C

    a = make_record(root, "J1")
    b = make_record(root, "J8")
    doc = json.loads(C.contract_path().read_text(encoding="utf-8"))
    doc["version"] = "2.0"
    p = tmp_path / "审查判断项.json"
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(C, "contract_path", lambda: p)
    assert sorted(V.refresh_records(root, "review")) == sorted([a["record_id"], b["record_id"]])


def test_decide_needs_fix_beats_later_pass_on_same_input(root):
    """挑不出历史 pass：同一份输入上有过 needs_fix，之后的 pass 盖不住它。"""
    make_record(root, "J1", verdict="needs_fix")
    make_record(root, "J1", verdict="pass")
    d = V.decide(root, "preflight", "J1", ["J1"])
    assert d.state == "needs_fix" and d.issues and d.issues[0]["file"] == "config/claims.json"


def test_decide_ignores_records_of_other_inputs(root):
    make_record(root, "J1", verdict="pass", fingerprint="0" * 64)
    d = V.decide(root, "preflight", "J1", ["J1"])
    assert d.state == "missing" and len(d.stale) == 1


def test_decide_superseded_record_does_not_count(root):
    make_record(root, "J1", verdict="pass", status="superseded")
    assert V.decide(root, "preflight", "J1", ["J1"]).state == "missing"
