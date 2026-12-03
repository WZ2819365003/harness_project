"""W9-2 · 图复核分级（计划 `2026-09-26-图表样式升级与扩图.md` §十一 W9-2；先红后绿）。

首轮 10 张图 9 张 `needs_fix`，意见全是版式小毛病（标签被线穿过、连字符代负号、脚注截断），二元结论 + 任何意见整图
重画太粗。现在：

- 图复核的每条问题必须标 `severity ∈ {block, minor}`（新的作答合同 `figure_review_result.schema.json`；J1–J10 判断项的
  `review_result.schema.json` 一字不改——它的 sha 进每条复核记录的指纹，改了会让现有记录全部失效）；
- `--ingest` 校验结论一致性（不一致 → `review_result_invalid`，退 2，不写记录，待作答目录保留）：
  有 `block` → `needs_fix` + `redraw`；只有 `minor` → `pass` + `polish`；没有问题 → `pass` + `keep`；
- `--check`：`pass` + `polish` 不阻断，报 warn `figure_polish_pending:<name>` 列出打磨条目；`needs_fix` 仍 block；
- `figure_kit.review.polish_items(root, name)`：当前有效 pass 记录的 minor 条目（W9-3 放进重画任务书）；
- 旧记录（W9-2 之前写的，`review_result` 形状、问题没有 severity）照样读得懂：`review_record.schema.json` 对图记录两种形状
  都收，缺 severity 的问题按 block 算，`--check` 的结论与以前一样（needs_fix = block）；
- 导出的 prompt 有「问题分级」「什么不算问题」「按刊载尺寸判断」「结论规则」，并保留 §十二 第 1–7 条；
  新 §十二 全文与 §十四 增行 W9-2 时写在一份契约 delta 里，W9-3 已并入契约 1.2（delta 删除），判据只取契约 §十二。
"""
from __future__ import annotations

import importlib
import json
import re
import shutil
from pathlib import Path

import pytest

from d2_helpers import rules, run_script
from review_core import packet as K
from test_w5_helpers import set_reviewer

FIXTURES = Path(__file__).resolve().parent / "fixtures"
HARNESS = Path(__file__).resolve().parents[2]
GATE = "review_figures"
POLISH = "figure_polish_pending:fig_trend"


def _rf():
    return importlib.import_module("scripts.review_figures")


def _fr():
    return importlib.import_module("figure_kit.review")


def issue(sev, msg="图例压住曲线右端", kind="5-版式", name="fig_trend"):
    doc = {"file": f"figures/out/{name}.png", "line": 0, "kind": kind, "message": msg}
    if sev is not None:
        doc["severity"] = sev
    return doc


def fig_result(name="fig_trend", *, verdict="pass", action="keep", issues=(), top_issues=(), item_verdict=None):
    return {"verdict": verdict, "reason": None, "recommended_action": action,
            "items": [{"item_id": f"fig:{name}", "verdict": item_verdict or verdict, "issues": list(issues)}],
            "issues": list(top_issues),
            "evidence_seen": [f"figures/out/{name}.png", f"figures/figure_spec.json#{name}"]}


FIG_SCHEMA = "figure_review_result.schema.json"


def schema_ok(doc, name=FIG_SCHEMA) -> bool:
    from figure_kit.spec import schema_errors

    return schema_errors(doc, name) == []


# ——————————————————————————— 夹具：两张图画好、agent 后端 ———————————————————————————

@pytest.fixture(scope="module")
def drawn_base(tmp_path_factory):
    from conftest import C2_SCRIPT
    from core.protocol import GateResult
    from figure_kit.spec import load_profile, read_json, spec_rows

    root = tmp_path_factory.mktemp("w9_tiers") / "proj"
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
    bad = tmp_path / "codex_fails"
    bad.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    bad.chmod(0o755)
    monkeypatch.setenv("CODEX_BIN", str(bad))
    set_reviewer(root, None)                      # 缺省后端 = agent
    return root


def pending(root, name):
    for it in K.list_pending(root, phase="figure"):
        if it["manifest"]["item_ids"] == [f"fig:{name}"]:
            return it
    raise AssertionError(f"{name} 没有待作答包")


def answer(root, name, doc):
    it = pending(root, name)
    (it["dir"] / K.RESULT_FILE).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return it


def record_file(root, name="fig_trend") -> Path:
    return root / "台账" / "reviews" / f"figure_{name}.json"


def ingest_both_clean(root):
    """fig_ablation 答 pass/keep，免得它的缺口混进断言。"""
    it = answer(root, "fig_ablation", fig_result("fig_ablation"))
    code, res = run_script(GATE, ["--ingest", it["record_id"]])
    assert res["execution_status"] == "ok", res


# ——————————————————————————— 1. schema ———————————————————————————

def test_figure_issues_must_carry_a_severity():
    assert schema_ok(fig_result(verdict="needs_fix", action="redraw", issues=[issue("block")]))
    assert schema_ok(fig_result(action="polish", issues=[issue("minor")]))
    assert not schema_ok(fig_result(verdict="needs_fix", action="redraw", issues=[issue(None)]))     # 缺 severity
    assert not schema_ok(fig_result(verdict="needs_fix", action="redraw", issues=[issue("major")]))  # 只有两级
    # 图结果的顶层 issues 同样必须分级
    assert not schema_ok(fig_result(verdict="needs_fix", action="redraw", top_issues=[issue(None)]))
    assert schema_ok(fig_result(verdict="needs_fix", action="redraw", top_issues=[issue("block")]))


def test_judgment_contract_is_untouched():
    """J1–J10 的 `review_result.schema.json` 不动：没有 severity、没有 polish（带了照旧不过）。"""
    raw = (HARNESS / "assets" / "schemas" / "review_result.schema.json").read_text("utf-8")
    assert "severity" not in raw and "polish" not in raw
    j = {"verdict": "needs_fix", "reason": None, "recommended_action": None,
         "items": [{"item_id": "J8", "verdict": "needs_fix", "reason": None,
                    "issues": [{"file": "config/method_facts.json", "line": 3, "kind": "derivation_error",
                                "message": "x"}]}],
         "issues": [], "evidence_seen": []}
    assert schema_ok(j, "review_result.schema.json")
    j_sev = json.loads(json.dumps(j))
    j_sev["items"][0]["issues"][0]["severity"] = "block"
    assert not schema_ok(j_sev, "review_result.schema.json")
    assert not schema_ok({**j, "recommended_action": "polish"}, "review_result.schema.json")


def test_figure_contract_has_only_pass_and_needs_fix():
    assert not schema_ok({**fig_result(verdict="insufficient_evidence", action=None), "reason": "missing_inputs"})
    assert schema_ok({**fig_result(action="polish", issues=[issue("minor")]), "reason": None})


def test_exported_result_schema_is_the_figure_contract(drawn):
    """agent 待作答包里的 result.schema.json = figure_review_result 的宽版（与 codex --output-schema 同一份）：列出 severity。"""
    from jsonschema import Draft202012Validator

    from review_core.codex_call import schema_for_cli

    root = drawn
    run_script(GATE, ["--run", "--figure", "fig_trend"])
    doc = json.loads((pending(root, "fig_trend")["dir"] / "result.schema.json").read_text("utf-8"))
    full = json.loads((HARNESS / "assets" / "schemas" / FIG_SCHEMA).read_text("utf-8"))
    assert {k: v for k, v in doc.items() if k not in ("$comment", "x-harness-request")} == schema_for_cli(full)
    assert "severity" in doc["$comment"] and doc["x-harness-request"]["item_ids"] == ["fig:fig_trend"]
    wide = Draft202012Validator(schema_for_cli(full))
    ok = fig_result(action="polish", issues=[issue("minor")])
    ok["items"][0]["reason"] = None
    assert not list(wide.iter_errors(ok))
    assert "polish" in wide.schema["properties"]["recommended_action"]["enum"]
    assert "severity" in wide.schema["properties"]["items"]["items"]["properties"]["issues"]["items"]["required"]


# ——————————————————————————— 2. 结论口径（纯函数） ———————————————————————————

def test_effective_verdict_with_tiers():
    ev = _fr().effective_verdict
    assert ev(fig_result(action="polish", issues=[issue("minor")])) == "pass"
    assert ev(fig_result(action="polish", top_issues=[issue("minor")])) == "pass"
    assert ev(fig_result(verdict="needs_fix", action="redraw", issues=[issue("block")])) == "needs_fix"
    # 最严口径不变：pass 却带 block / 缺 severity（旧记录）/ 建议 redraw → needs_fix
    assert ev(fig_result(action="polish", issues=[issue("minor"), issue("block")])) == "needs_fix"
    assert ev(fig_result(issues=[issue(None)])) == "needs_fix"
    assert ev(fig_result(top_issues=[issue(None)])) == "needs_fix"
    assert ev(fig_result(action="redraw", issues=[issue("minor")])) == "needs_fix"
    assert _rf().effective_verdict is _fr().effective_verdict


@pytest.mark.parametrize("doc, ok", [
    (fig_result(), True),
    (fig_result(action="polish", issues=[issue("minor"), issue("minor", "负号用了连字符")]), True),
    (fig_result(verdict="needs_fix", action="redraw", issues=[issue("block"), issue("minor")]), True),
    (fig_result(verdict="needs_fix", action="redraw", top_issues=[issue("block")]), True),
    (fig_result(issues=[issue("block")]), False),                                        # 有 block 却 pass
    (fig_result(action="redraw", issues=[issue("block")]), False),
    (fig_result(verdict="needs_fix", action="redraw", issues=[issue("minor")]), False),  # 只有 minor 却 needs_fix
    (fig_result(verdict="needs_fix", action="redraw"), False),                           # 没有问题却 needs_fix
    (fig_result(issues=[issue("minor")]), False),                                        # 只有 minor 应 polish
    (fig_result(action="polish"), False),                                                # 没有问题应 keep
    (fig_result(verdict="needs_fix", action="keep", issues=[issue("block")]), False),    # block 应 redraw
    (fig_result(verdict="needs_fix", action="polish", issues=[issue("block")]), False),
    (fig_result(verdict="needs_fix", action="redraw", item_verdict="pass", issues=[issue("block")]), False),
    (fig_result(verdict="pass", item_verdict="needs_fix", issues=[issue("block")], action="redraw"), False),
    ({**fig_result(verdict="insufficient_evidence", action=None), "reason": "missing_inputs"}, False),
])
def test_grading_problem(doc, ok):
    why = _fr().grading_problem(doc)
    assert (why is None) is ok, why
    if not ok:
        assert "不一致" in why


# ——————————————————————————— 3. --ingest 拒收不一致的作答 ———————————————————————————

@pytest.mark.parametrize("doc", [
    fig_result(issues=[issue("block")]),
    fig_result(verdict="needs_fix", action="redraw", issues=[issue("minor")]),
    fig_result(issues=[issue("minor")]),
    fig_result(action="polish"),
    fig_result(verdict="needs_fix", action="keep", issues=[issue("block")]),
    fig_result(verdict="needs_fix", action="redraw", issues=[issue(None)]),          # 缺 severity：schema 拒
], ids=["pass_with_block", "needs_fix_minor_only", "minor_without_polish", "polish_without_issues",
        "block_with_keep", "no_severity"])
def test_ingest_refuses_inconsistent_verdicts(drawn, doc):
    root = drawn
    run_script(GATE, ["--run", "--figure", "fig_trend"])
    it = answer(root, "fig_trend", doc)
    code, res = run_script(GATE, ["--ingest", it["record_id"]])
    assert code == 2 and rules(res) == ["review_result_invalid"], res
    assert res["execution_status"] == "error"
    assert it["dir"].is_dir() and not record_file(root).exists()      # 不写记录、待作答目录保留
    # 改成一致的作答就收
    (it["dir"] / K.RESULT_FILE).write_text(json.dumps(fig_result(verdict="needs_fix", action="redraw",
                                                                 issues=[issue("block")])), encoding="utf-8")
    code, res = run_script(GATE, ["--ingest", it["record_id"]])
    assert res["execution_status"] == "ok" and record_file(root).is_file(), res


# ——————————————————————————— 4. minor → pass/polish：--check 只 warn ———————————————————————————

MINOR_1 = "「window mean」标签被一条下降段轻微穿过，仍可读；改法：锚到参考线右端上方。"
MINOR_2 = "刻度负数用了连字符「-」，应为减号「−」。"


def test_minor_only_is_pass_with_polish_and_only_warns(drawn):
    root = drawn
    run_script(GATE, ["--run"])
    ingest_both_clean(root)
    it = answer(root, "fig_trend", fig_result(action="polish", issues=[issue("minor", MINOR_1, "6-可读性"),
                                                                       issue("minor", MINOR_2, "符号")]))
    code, res = run_script(GATE, ["--ingest", it["record_id"]])
    assert res["execution_status"] == "ok", res
    rec = json.loads(record_file(root).read_text("utf-8"))
    assert rec["result"]["verdict"] == "pass" and rec["result"]["recommended_action"] == "polish"
    assert [i["severity"] for i in rec["result"]["items"][0]["issues"]] == ["minor", "minor"]
    for target in ("review", "submission"):
        code, res = run_script(GATE, ["--check", "--target", target])
        assert code == 1 and rules(res) == [POLISH], res                 # warn：不阻断、不是缺口
        (f,) = res["findings"]
        assert f["severity"] == "warn" and res["gaps"] == []
        assert MINOR_1 in f["message"] and MINOR_2 in f["message"] and "6-可读性" in f["message"]
        assert [i["message"] for i in f["extra"]["issues"]] == [MINOR_1, MINOR_2]
        assert f["extra"]["record_id"] == rec["record_id"]
    # 有效的 pass 记录：--run 不重抽
    code, res = run_script(GATE, ["--run", "--figure", "fig_trend"])
    assert rules(res) == [] and [p for p in K.list_pending(root, phase="figure")] == []


def test_block_is_needs_fix_and_blocks(drawn):
    root = drawn
    run_script(GATE, ["--run"])
    ingest_both_clean(root)
    it = answer(root, "fig_trend", fig_result(verdict="needs_fix", action="redraw",
                                              issues=[issue("block", "脚注第二行被画幅截断"), issue("minor", MINOR_2)]))
    code, res = run_script(GATE, ["--ingest", it["record_id"]])
    assert res["execution_status"] == "ok", res
    code, res = run_script(GATE, ["--check"])
    assert code == 2 and rules(res) == ["figure_review_needs_fix"], res
    assert POLISH not in rules(res)
    code, res = run_script(GATE, ["--run", "--figure", "fig_trend"])   # 输入未变 → 拒绝重抽
    assert rules(res) == ["figure_review_needs_fix"]


def test_keep_is_clean(drawn):
    root = drawn
    run_script(GATE, ["--run"])
    ingest_both_clean(root)
    it = answer(root, "fig_trend", fig_result())
    run_script(GATE, ["--ingest", it["record_id"]])
    code, res = run_script(GATE, ["--check"])
    assert (code, res["findings"]) == (0, [])


def test_codex_backend_uses_the_graded_contract(drawn, c2_codex):
    """显式 codex 后端：--output-schema 给 figure_review_result 的宽版；只带 minor 的 pass → pass（--check 只 warn），
    带 block 的照旧 needs_fix；没分级的结果不过 schema → call_failed（schema_invalid）。"""
    root = drawn
    set_reviewer(root, "codex")
    c2_codex("pass", PASS_WITH_ISSUES="1", FIG_SEVERITY="minor")
    code, res = run_script(GATE, ["--run"])
    assert (code, rules(res)) == (0, []), res
    code, res = run_script(GATE, ["--check"])
    assert code == 1 and sorted(rules(res)) == ["figure_polish_pending:fig_ablation", POLISH], res
    rec = json.loads(record_file(root).read_text("utf-8"))
    assert rec["reviewer"]["kind"] == "codex" and rec["result"]["items"][0]["issues"][0]["severity"] == "minor"
    row = json.loads((root / "台账" / "codex_calls.jsonl").read_text("utf-8").splitlines()[-1])
    assert Path(row["schema"]).name == FIG_SCHEMA


def test_codex_backend_rejects_ungraded_issues(drawn, c2_codex, monkeypatch):
    import review_core
    from review_core import CallResult

    def call(kind, prompt, *, cwd, schema, images=(), sandbox, **kw):
        out = cwd / "台账" / "fake_ungraded.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(fig_result(verdict="needs_fix", action="redraw", issues=[issue(None)])))
        return CallResult(outcome="ok", rc=0, session_id="s", result_path=out, elapsed=0.1, tokens=1,
                          failure=None, stderr_path=None, attempts=1)

    set_reviewer(drawn, "codex")
    monkeypatch.setattr(review_core, "call", call)
    code, res = run_script(GATE, ["--run", "--figure", "fig_trend"])
    assert code == 2 and rules(res) == ["figure_review_call_failed"], res
    rec = json.loads(record_file(drawn).read_text("utf-8"))
    assert rec["failure"]["kind"] == "schema_invalid" and "severity" in rec["failure"]["detail"]


# ——————————————————————————— 5. polish_items（W9-3 用） ———————————————————————————

def test_polish_items_returns_the_minor_issues_of_the_valid_pass_record(drawn):
    root = drawn
    fr = _fr()
    assert fr.polish_items(root, "fig_trend") == []                       # 没有记录
    run_script(GATE, ["--run", "--figure", "fig_trend"])
    doc = fig_result(action="polish", issues=[issue("minor", MINOR_1), issue("minor", MINOR_2)],
                     top_issues=[issue("minor", MINOR_1)])                # 顶层重复一遍的只留一条
    it = answer(root, "fig_trend", doc)
    run_script(GATE, ["--ingest", it["record_id"]])
    items = fr.polish_items(root, "fig_trend")
    assert [i["message"] for i in items] == [MINOR_1, MINOR_2]
    assert all(i["severity"] == "minor" and set(i) >= {"file", "line", "kind", "message"} for i in items)
    assert fr.polish_record(record_file(root), "fig_trend")["record_id"] == it["record_id"]
    assert fr.polish_items(root, "fig_ablation") == []
    # 记录被 runner 标 invalidated → 不再返回
    rec = json.loads(record_file(root).read_text("utf-8"))
    record_file(root).write_text(json.dumps({**rec, "status": "invalidated"}, ensure_ascii=False), encoding="utf-8")
    assert fr.polish_items(root, "fig_trend") == []


def test_polish_items_ignores_needs_fix_and_legacy_records(drawn):
    """needs_fix 的意见（含其中的 minor）整份由 W8-C 的 needs_fix_record 进任务书，这里不重复；旧记录没有 minor。"""
    root = drawn
    fr = _fr()
    run_script(GATE, ["--run", "--figure", "fig_trend"])
    it = answer(root, "fig_trend", fig_result(verdict="needs_fix", action="redraw",
                                              issues=[issue("block"), issue("minor", MINOR_2)]))
    run_script(GATE, ["--ingest", it["record_id"]])
    assert fr.polish_items(root, "fig_trend") == []
    assert fr.needs_fix_record(record_file(root), "fig_trend") is not None
    write_legacy(root, "fig_trend", verdict="pass", issues=[])
    assert fr.polish_items(root, "fig_trend") == []


# ——————————————————————————— 6. 旧记录（没有 severity）照旧 ———————————————————————————

LEGACY_MSG = "（主要）图例压线；（次要）负号用了连字符"


def write_legacy(root, name, *, verdict="needs_fix", issues=None, top_issues=(), action=None):
    """W9-2 之前 `--ingest` 写的形状：问题条目只有 file / line / kind / message；指纹按当前产物（仍有效）。"""
    fp = _fr().figure_fingerprint(root, name)
    issues = [issue(None, LEGACY_MSG, "6", name)] if issues is None else issues
    doc = {
        "record_id": f"figure_{name}_{fp[:12]}", "phase": "figure", "packet_fingerprint": fp,
        "criteria_version": _rf().contract_version(), "session_id": None, "model": None, "tokens": None,
        "elapsed_s": None, "when": "2026-09-27T09:37:02", "target_ids": [f"fig:{name}"], "status": "valid",
        "outcome": "ok", "failure": None, "reviewer": {"kind": "agent", "label": "fresh-subagent-w8"},
        "result": {"verdict": verdict, "reason": None,
                   "recommended_action": action or ("redraw" if verdict == "needs_fix" else "keep"),
                   "items": [{"item_id": f"fig:{name}", "verdict": verdict, "issues": issues}],
                   "issues": list(top_issues),
                   "evidence_seen": [f"figures/out/{name}.png", f"figures/figure_spec.json#{name}"]},
    }
    p = record_file(root, name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return doc


def test_legacy_record_still_reads_and_blocks_as_before(drawn):
    root = drawn
    doc = write_legacy(root, "fig_trend", top_issues=[issue(None, LEGACY_MSG, "6")])
    write_legacy(root, "fig_ablation", verdict="pass", issues=[])
    assert schema_ok(doc, "review_record.schema.json")                    # 读得懂（不被当成「无记录」）
    assert not schema_ok(doc["result"])                                   # 但新作答（figure_review_result）不许这样写
    code, res = run_script(GATE, ["--check"])
    assert code == 2 and rules(res) == ["figure_review_needs_fix"], res   # 与以前一样：needs_fix = block
    assert _fr().needs_fix_record(record_file(root), "fig_trend")["record_id"] == doc["record_id"]


def test_legacy_pass_with_issues_still_counts_as_needs_fix(drawn):
    """旧口径「pass 却带问题 → needs_fix」对没分级的旧记录不变（缺 severity 按 block 算），不会悄悄变成 polish。"""
    root = drawn
    write_legacy(root, "fig_trend", verdict="pass")
    write_legacy(root, "fig_ablation", verdict="pass", issues=[])
    code, res = run_script(GATE, ["--check"])
    assert code == 2 and rules(res) == ["figure_review_needs_fix"], res


def test_legacy_record_shape_is_only_readable_for_figures():
    """图记录收两种形状（新：figure_review_result；旧：review_result）；J 记录只收 review_result，不许带 severity / polish。"""
    base = {"record_id": "r", "packet_fingerprint": "a" * 64, "criteria_version": "1.1", "session_id": None,
            "when": "2026-09-27T09:37:02", "status": "valid", "outcome": "ok"}
    fig = {**base, "phase": "figure", "target_ids": ["fig:x"],
           "result": fig_result("x", verdict="needs_fix", action="redraw", issues=[issue(None, name="x")])}
    assert schema_ok(fig, "review_record.schema.json")
    new_fig = {**fig, "result": fig_result("x", action="polish", issues=[issue("minor", name="x")])}
    assert schema_ok(new_fig, "review_record.schema.json")
    bad_fig = json.loads(json.dumps(fig))
    bad_fig["result"]["items"][0]["issues"][0]["severity"] = "urgent"     # 既不是旧形状也不是新形状
    assert not schema_ok(bad_fig, "review_record.schema.json")
    j = {**base, "phase": "section", "target_ids": ["J1"],
         "result": {"verdict": "pass", "reason": None, "recommended_action": "polish", "evidence_seen": [],
                    "issues": [], "items": [{"item_id": "J1", "verdict": "pass", "issues": []}]}}
    assert not schema_ok(j, "review_record.schema.json")
    j_sev = {**j, "result": {**j["result"], "recommended_action": None,
                             "items": [{"item_id": "J1", "verdict": "needs_fix", "issues": [issue("block")]}],
                             "verdict": "needs_fix"}}
    assert not schema_ok(j_sev, "review_record.schema.json")


REAL = HARNESS / "projects" / "20260922_城市负荷预测" / "台账" / "reviews"


@pytest.mark.skipif(not REAL.is_dir(), reason="真实项目不在")
def test_real_legacy_records_stay_readable():
    """真实项目的图复核记录（只读核验）：仍过 record schema，结论与分级口径自洽；
    W9 之后的记录可带打磨清单（只能是 minor，且记录结论为 pass）。"""
    fr = _fr()
    files = sorted(REAL.glob("figure_*.json"))
    assert files
    for f in files:
        doc = json.loads(f.read_text("utf-8"))
        assert schema_ok(doc, "review_record.schema.json"), f.name
        assert fr.effective_verdict(doc["result"]) == doc["result"]["verdict"], f.name
        polish = fr.polish_items(REAL.parents[1], fr.record_figure_name(doc))
        assert all(it.get("severity") == "minor" for it in polish), f.name
        if polish:
            assert doc["result"]["verdict"] == "pass", f.name


# ——————————————————————————— 7. 判据文本 ———————————————————————————

def test_exported_prompt_has_the_new_sections(drawn):
    root = drawn
    run_script(GATE, ["--run", "--figure", "fig_trend"])
    prompt = (pending(root, "fig_trend")["dir"] / "prompt.md").read_text("utf-8")
    # (e) §十二 第 1–7 条原样保留
    for n, head in enumerate(("结论可见", "系列可辨", "量与量纲", "误差口径", "版式", "可读性", "示意图"), 1):
        assert f"{n}. **{head}**" in prompt, head
    # (a) 两级严重度与例子
    assert "### 问题分级" in prompt
    assert "`block`" in prompt and "`minor`" in prompt
    for example in ("截断", "遮挡数据", "量纲", "连字符", "减号", "间距", "留白"):
        assert example in prompt, example
    # (b) 什么不算问题
    assert "### 什么不算问题" in prompt
    for s in ("错开", "图例放在数据区外", "允许集合", "轻微留白", "同一结论"):
        assert s in prompt, s
    # (c) 按刊载尺寸判断
    assert "### 按刊载尺寸判断" in prompt and "刊载尺寸" in prompt
    # (d) 正确的图正常是 pass + 打磨意见
    assert "### 结论规则" in prompt and "`polish`" in prompt and "正常结果" in prompt
    # 输出要求：severity 必填；旧的二元口径不再出现
    assert '"severity": "block"|"minor"' in prompt
    assert "有问题 → `needs_fix` + `recommended_action=redraw`" not in prompt
    assert "有问题 → `needs_fix` + `recommended_action: \"redraw\"`" not in prompt


def test_criteria_text_equals_the_contract_section():
    """导出的 §十二 = 契约 §十二 原文（W9-3 把 W9-2 的 delta 并入契约 1.2；判据不再在代码里拼）。"""
    contract = (HARNESS / "assets" / "contracts" / "图表风格契约.md").read_text("utf-8")
    m = re.search(r"^## 十二、.*?(?=^## )", contract, flags=re.M | re.S)
    assert m, "契约里没有「## 十二、」整节"
    assert m.group(0).strip() == _rf().criteria_text()
    assert not hasattr(_rf(), "GRADING_TEXT")
    # §十四 的增改行
    sec14 = re.search(r"^## 十四、.*?(?=^## )", contract, flags=re.M | re.S).group(0)
    assert "`figure_polish_pending:<name>`" in sec14 and "| warn |" in sec14
    assert "`review_result_invalid`" in sec14
    # 旧记录（无 severity）按 block 算的口径登记在 §十四
    assert "缺 severity 按 block" in sec14

