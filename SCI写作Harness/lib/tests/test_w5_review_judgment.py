"""W5 · 运行期复核改为「驱动模型」后端：`review_judgment --run` 只导出待作答证据包（**不起任何子进程**），
驱动模型在不带写作上下文的新会话里作答写 `result.json`，`--ingest` 做全部校验后落记录（`reviewer.kind = "agent"`）。

`roles.reviewer = "codex"` 只是显式选项（历史兼容），缺省路径不得调用 `review_core.call` / `codex exec`。
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

import review_core
from core.protocol import exit_code
from d2_helpers import run_script
from review_core import codex_call, judgment
from review_core import packet as K
from review_core import verdict as V
from test_w5_helpers import set_reviewer

PREFLIGHT = ("J1", "J3", "J8")


@pytest.fixture
def codex_marker(monkeypatch, tmp_path):
    """`CODEX_BIN` 指向一个一跑就留痕、退 1 的脚本；返回痕迹文件（存在 = 有人调过 codex）。"""
    marker = tmp_path / "codex_was_called"
    bad = tmp_path / "codex_fails"
    bad.write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n", encoding="utf-8")
    bad.chmod(0o755)
    monkeypatch.setenv("CODEX_BIN", str(bad))
    for key in list(os.environ):
        if key.startswith("FAKE_CODEX_"):
            monkeypatch.delenv(key, raising=False)
    return marker


@pytest.fixture
def root(b2_project, codex_marker):
    """synthetic 副本 + 复核输入；**缺省后端**（config 里没有 roles）。"""
    set_reviewer(b2_project, None)
    return b2_project


@pytest.fixture
def no_subprocess(monkeypatch):
    """`--run` 期间任何子进程 / 模型调用都算违规。"""
    def boom(*a, **k):
        raise AssertionError(f"agent 后端不许起子进程或调模型：{a[:1]}")

    monkeypatch.setattr(subprocess, "Popen", boom)
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(review_core, "call", boom)
    monkeypatch.setattr(codex_call, "run_call", boom)
    return boom


def gap_ids(res) -> set[str]:
    return {g.gap_id for g in res.gaps}


def rules(res) -> list[str]:
    return [f.rule for f in res.findings]


def pending(root: Path) -> dict[str, dict]:
    return {it["record_id"]: it for it in K.list_pending(root)}


def answer(root: Path, record_id: str, *, verdicts: dict[str, str] | None = None, drop_evidence: int = 0,
           items: list[str] | None = None, issues: dict[str, list] | None = None, top: str | None = None) -> Path:
    """按待作答包的清单写一份作答：缺省每项 pass、evidence_seen 覆盖全部包内副本。"""
    d = K.pending_dir(root) / record_id
    mf = json.loads((d / "packet_manifest.json").read_text(encoding="utf-8"))
    ids = items if items is not None else list(mf["item_ids"])
    verdicts = verdicts or {}
    out_items = []
    for iid in ids:
        v = verdicts.get(iid, "pass")
        it = {"item_id": iid, "verdict": v.split(":")[0], "issues": (issues or {}).get(iid, [])}
        if ":" in v:
            it["reason"] = v.split(":")[1]
        out_items.append(it)
    seen = [K.packet_file_path(record_id, f["path"]) for f in mf["files"]]
    if drop_evidence:
        seen = seen[drop_evidence:]
    doc = {"verdict": top or "pass", "reason": None, "recommended_action": None, "items": out_items, "issues": [],
           "evidence_seen": seen}
    if top and ":" in top:
        doc["verdict"], doc["reason"] = top.split(":")
    p = d / K.RESULT_FILE
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return p


def ids_by_scope(root: Path) -> dict[str, str]:
    return {V.parse_record_id(rid)[1]: rid for rid in pending(root)}


# ——————————————————————————— --run：只导出，不调任何东西 ———————————————————————————

def test_default_backend_is_agent(root):
    assert judgment.reviewer_backend(root) == "agent"
    set_reviewer(root, "codex")
    assert judgment.reviewer_backend(root) == "codex"
    (root / "config" / "paper.json").write_text(json.dumps({**json.loads((root / "config" / "paper.json").read_text()),
                                                            "roles": {"reviewer": "gpt"}}), encoding="utf-8")
    with pytest.raises(ValueError, match="roles.reviewer"):
        judgment.reviewer_backend(root)


def test_run_exports_pending_packages_without_any_subprocess(root, no_subprocess, codex_marker):
    res = judgment.run("preflight", root=root)
    assert not codex_marker.exists()                              # 会失败的 CODEX_BIN 从没被碰过
    assert not (root / "台账" / "codex_calls.jsonl").exists()
    assert gap_ids(res) >= {f"review_pending:preflight:{j}" for j in PREFLIGHT}
    assert gap_ids(res) >= {f"preflight_missing:{j}" for j in PREFLIGHT}   # --check 口径不变：仍缺记录
    assert exit_code(res, "review") == 1 and exit_code(res, "submission") == 2
    assert "review_budget_exhausted" not in gap_ids(res)                  # Codex 预算与 agent 后端无关
    assert set(ids_by_scope(root)) == set(PREFLIGHT)
    assert V.load_records(root, "preflight")[0] == []                     # 还没有任何记录


def test_pending_directory_structure(root):
    judgment.run("preflight", root=root)
    rid = ids_by_scope(root)["J8"]
    d = K.pending_dir(root) / rid
    assert sorted(p.name for p in d.iterdir()) == sorted(K.PENDING_FILES)
    mf = json.loads((d / "packet_manifest.json").read_text(encoding="utf-8"))
    assert mf["packet_id"] == rid and mf["item_ids"] == ["J8"] and "fingerprint_inputs" in mf
    assert mf == json.loads((K.packets_dir(root) / rid / "manifest.json").read_text(encoding="utf-8"))
    prompt = (d / "prompt.md").read_text(encoding="utf-8")
    assert "独立复核人" in prompt and "不带写作上下文" in prompt and "只看证据包" in prompt
    assert "### J8" in prompt                                              # 判断项 prompt_zh
    for f in mf["files"]:                                                  # 带「文件:行」前缀的副本路径
        copy = K.packet_file_path(rid, f["path"])
        assert f"`{copy}`" in prompt and (root / copy).is_file()
        first = (root / copy).read_text(encoding="utf-8").splitlines()[0]
        assert first.split(":")[1].strip().isdigit() or first.split(":")[1] == "0"
    assert f"{K.REL_PENDING}/{rid}/result.json" in prompt
    schema = json.loads((d / "result.schema.json").read_text(encoding="utf-8"))
    base = json.loads((Path(__file__).resolve().parents[2] / "assets" / "schemas" / "review_result.schema.json")
                      .read_text(encoding="utf-8"))
    # review_result 的宽版（与当年交给 codex --output-schema 的同一份：去条件约束、全属性 required、可选可 null）
    assert {k: v for k, v in schema.items() if k not in ("$comment", "x-harness-request")} == codex_call.schema_for_cli(base)
    assert "allOf" not in json.dumps(schema)
    assert schema["x-harness-request"]["item_ids"] == ["J8"]
    readme = (d / "README.md").read_text(encoding="utf-8")
    assert "不带写作上下文的新会话" in readme and f"--ingest {rid}" in readme and "不指定基础模型" in readme


def test_rerun_reuses_pending_and_input_change_retires_it(root):
    judgment.run("preflight", root=root)
    first = ids_by_scope(root)
    res = judgment.run("preflight", root=root)                  # 输入没变：不重复导出
    assert ids_by_scope(root) == first
    assert any(f.extra.get("fresh") is False for f in res.findings if f.rule.startswith("review_pending:"))
    mf = root / "config" / "method_facts.json"                   # J8 的输入变了
    mf.write_text(mf.read_text(encoding="utf-8").replace("SYNTHETIC 目标函数", "SYNTHETIC 目标函数（改）"),
                  encoding="utf-8")
    judgment.run("preflight", root=root)
    now = ids_by_scope(root)
    assert now["J8"] != first["J8"]
    assert (K.pending_done_dir(root) / first["J8"] / "RETIRED.txt").is_file()


def test_check_mentions_the_pending_package(root):
    judgment.run("preflight", root=root)
    rid = ids_by_scope(root)["J1"]
    res = judgment.check("preflight", root=root)
    (f,) = [f for f in res.findings if f.rule == "preflight_missing:J1"]
    assert rid in f.message and f.extra["pending"] == [rid]


# ——————————————————————————— --ingest：正例 ———————————————————————————

def test_ingest_valid_answers_then_check_is_0(root):
    judgment.run("preflight", root=root)
    for scope, rid in ids_by_scope(root).items():
        answer(root, rid)
        res = judgment.ingest(rid, root=root, label="subagent-preflight")
        assert res.execution_status == "ok"
        assert (K.pending_done_dir(root) / rid).is_dir() and not (K.pending_dir(root) / rid).exists()
    recs = V.load_records(root, "preflight")[0]
    assert {r.scope for r in recs} == set(PREFLIGHT)
    for r in recs:
        assert r.doc["reviewer"] == {"kind": "agent", "label": "subagent-preflight"}
        assert r.doc["status"] == "valid" and r.doc["outcome"] == "ok" and r.doc["model"] is None
    res = judgment.check("preflight", root=root)
    assert exit_code(res, "submission") == 0 and res.findings == []
    # 复用：已有有效 pass → --run 什么都不导出
    judgment.run("preflight", root=root)
    assert pending(root) == {}


def test_agent_needs_fix_is_blocked_with_location(root):
    judgment.run("preflight", root=root)
    rid = ids_by_scope(root)["J8"]
    answer(root, rid, verdicts={"J8": "needs_fix"}, top="needs_fix",
           issues={"J8": [{"file": "config/method_facts.json", "line": 5, "kind": "derivation_error",
                           "message": "目标函数没有说明 b 的定义"}]})
    judgment.ingest(rid, root=root)
    res = judgment.check("preflight", root=root)
    (f,) = [f for f in res.findings if f.rule == "preflight_needs_fix"]
    assert (f.file, f.line) == ("config/method_facts.json", 5)
    assert exit_code(res, "review") == 2
    # 同一份输入：拒绝重抽，不再导出
    res = judgment.run("preflight", root=root)
    assert "review_rerun_refused" in rules(res) and "J8" not in ids_by_scope(root)


def test_agent_missing_inputs_is_reclassified_when_packet_is_complete(root):
    """§17-1 对 agent 记录同样适用：证据包已核实完整时，作答方报的 missing_inputs 改记研究缺口。"""
    judgment.run("preflight", root=root)
    rid = ids_by_scope(root)["J1"]
    answer(root, rid, verdicts={"J1": "insufficient_evidence:missing_inputs"}, top="insufficient_evidence:missing_inputs")
    judgment.ingest(rid, root=root)
    res = judgment.check("preflight", root=root)
    assert "preflight_insufficient_research:J1" in gap_ids(res) and res.execution_status == "ok"


def test_cli_ingest_with_custom_result_path(root, tmp_path):
    code, payload = run_script("review_judgment", ["--phase", "preflight", "--run"])
    assert code == 1 and {g["gap_id"] for g in payload["gaps"]} >= {"review_pending:preflight:J3"}
    rid = ids_by_scope(root)["J3"]
    p = answer(root, rid)
    custom = tmp_path / "elsewhere.json"
    custom.write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    p.unlink()
    code, payload = run_script("review_judgment", ["--ingest", rid, "--result", str(custom), "--label", "sub-J3"])
    assert payload["execution_status"] == "ok", payload
    (rec,) = [r for r in V.load_records(root, "preflight")[0] if r.scope == "J3"]
    assert rec.doc["reviewer"]["label"] == "sub-J3"


# ——————————————————————————— --ingest：反例（先红：不校验就会落下假记录）———————————————————————————

@pytest.mark.parametrize("case", ["missing_item", "extra_item", "duplicate_item", "evidence_incomplete",
                                  "schema_invalid", "no_result", "not_json"])
def test_invalid_answers_are_refused_and_pending_kept(root, case):
    judgment.run("preflight", root=root)
    rid = ids_by_scope(root)["J1"]
    d = K.pending_dir(root) / rid
    if case == "missing_item":
        answer(root, rid, items=[])
    elif case == "extra_item":
        answer(root, rid, items=["J1", "J3"])
    elif case == "duplicate_item":
        answer(root, rid, items=["J1", "J1"])
    elif case == "evidence_incomplete":
        answer(root, rid, drop_evidence=1)
    elif case == "schema_invalid":
        p = answer(root, rid)
        doc = json.loads(p.read_text(encoding="utf-8"))
        doc["items"][0]["verdict"] = "looks_fine"
        p.write_text(json.dumps(doc), encoding="utf-8")
    elif case == "not_json":
        (d / K.RESULT_FILE).write_text("{not json", encoding="utf-8")
    res = judgment.ingest(rid, root=root)
    assert res.execution_status == "error" and rules(res) == ["review_result_invalid"], res.findings
    assert exit_code(res, "review") == 2
    assert d.is_dir()                                                   # 目录保留，改好再 ingest
    assert V.load_records(root, "preflight")[0] == []                   # 一条记录都没写


def test_input_changed_before_ingest_is_superseded(root):
    judgment.run("preflight", root=root)
    rid = ids_by_scope(root)["J8"]
    answer(root, rid)
    mf = root / "config" / "method_facts.json"
    mf.write_text(mf.read_text(encoding="utf-8") + "\n", encoding="utf-8")   # 作答期间输入变了
    res = judgment.ingest(rid, root=root)
    assert "review_superseded" in rules(res)
    (rec,) = [r for r in V.load_records(root, "preflight")[0] if r.scope == "J8"]
    assert rec.status == "superseded"
    assert "preflight_missing:J8" in gap_ids(judgment.check("preflight", root=root))   # 不生效


def test_ingest_twice_is_refused(root):
    judgment.run("preflight", root=root)
    rid = ids_by_scope(root)["J3"]
    answer(root, rid)
    assert judgment.ingest(rid, root=root).execution_status == "ok"
    res = judgment.ingest(rid, root=root)
    assert res.execution_status == "error" and "已经回收过" in res.findings[0].message


def test_agent_records_are_refreshed_like_codex_records(root):
    """runner 的 `refresh_records` 对 agent 记录一视同仁：输入变了 → invalidated，改回 → valid。"""
    judgment.run("preflight", root=root)
    rid = ids_by_scope(root)["J8"]
    answer(root, rid)
    judgment.ingest(rid, root=root)
    mf = root / "config" / "method_facts.json"
    original = mf.read_bytes()
    mf.write_bytes(original + b" ")
    assert review_core.refresh_records(root, "review") == [rid]
    mf.write_bytes(original)
    review_core.refresh_records(root, "review")
    (rec,) = [r for r in V.load_records(root, "preflight")[0] if r.scope == "J8"]
    assert rec.status == "valid"


def test_section_phase_single_unit(root):
    res = judgment.run("section", root=root, section="experiments")
    assert gap_ids(res) >= {"review_pending:section:experiments"}
    (rid,) = pending(root)
    mf = json.loads((K.pending_dir(root) / rid / "packet_manifest.json").read_text(encoding="utf-8"))
    assert mf["phase"] == "section" and mf["fingerprint_inputs"]["section"] == "experiments"
    answer(root, rid)
    judgment.ingest(rid, root=root)
    (rec,) = V.load_records(root, "section")[0]
    assert rec.scope == "experiments" and rec.doc["reviewer"]["kind"] == "agent"


# ——————————————————————————— codex：显式选择仍走旧路径 ———————————————————————————

def test_explicit_codex_backend_still_calls_codex(root, b2_fake_codex, tmp_path):
    set_reviewer(root, "codex")
    b2_fake_codex("pass", COUNTER=tmp_path / "count.txt")
    res = judgment.run("preflight", root=root)
    assert int((tmp_path / "count.txt").read_text().strip()) == 3        # 每项一次 codex exec
    assert exit_code(res, "review") == 0 and pending(root) == {}
    assert {r.doc["reviewer"]["kind"] for r in V.load_records(root, "preflight")[0]} == {"codex"}
    assert (root / "台账" / "codex_calls.jsonl").is_file()


def test_cli_reviewer_flag_overrides_config(root, b2_fake_codex, tmp_path):
    b2_fake_codex("pass", COUNTER=tmp_path / "count.txt")
    code, _ = run_script("review_judgment", ["--phase", "preflight", "--run", "--reviewer", "codex"])
    assert code == 0 and int((tmp_path / "count.txt").read_text().strip()) == 3
