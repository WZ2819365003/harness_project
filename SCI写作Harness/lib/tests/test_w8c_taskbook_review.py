"""W8-C · 重画任务书必须带上复核方的意见（先红后绿）。

`draw_figures.py --dry-run / --taskbook / --go [--redraw <name>]` 生成的 `figures/work/任务书.md` 以前不含
`台账/reviews/figure_<name>.json` 里的复核意见，Codex 等于盲画。现在：任务书里每张目标图，只要有**有效**
（合 `review_record.schema.json`、`status == valid`、`outcome == ok`、是这张图的记录）且结论为 `needs_fix`
（口径同 `review_figures --check`：`figure_kit.review.effective_verdict`，pass 却带问题也算）的记录，就在该图
规格行之后加一段

    #### 复核意见（上一版；必须逐条解决，不解决的要在回复里说明理由）

逐条照录 kind / message（review_result schema 的问题条目只有 file / line / kind / message，改法写在 message 里），
附记录 id、复核方标签与该图剩余的重画预算（`figures/redraw_count.json`）。`status != valid`、调用失败、pass、
insufficient_evidence、不合 schema、别的图的记录一律不列。
"""
from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest

from d2_helpers import rules, run_script

GATE = "draw_figures"
HEADING = "#### 复核意见（上一版；必须逐条解决，不解决的要在回复里说明理由）"

MSG_1 = ("面板 (a) 顶部一行图例被竖直参考线穿过：σ = 0.20 的 c* 压在图例线样上。"
         "改法：loc='upper left'、ncol=1，或把参考线的 ymax 限到约 0.19。")
MSG_2 = "「window mean」标签被两条系列的下降段穿过。\n改法：锚到参考线右端第 25–28 日、线的上方（va='bottom'）。"
MSG_TOP = "图例文字与规格系列名不一致（\"Proposed\" vs \"proposed\"）。改法：图例取 plot_data.spec_series 的系列名。"


def _df():
    return importlib.import_module("scripts.draw_figures")


def _rows(root):
    from figure_kit.spec import read_json, spec_rows

    return spec_rows(read_json(root / "figures" / "figure_spec.json", what="图规格 "))


def record(name, *, verdict="needs_fix", status="valid", outcome="ok", issues=None, top_issues=None,
           label="fresh-subagent-w8c", fingerprint=None, rid=None, target=None):
    rid = rid or f"figure_{name}_1b2fe319e6c4"
    doc = {
        "record_id": rid,
        "phase": "figure",
        "packet_fingerprint": fingerprint or "1b2fe319e6c4666bb3425c4f22c2c368304722e6fd7250e0f6fc471b2002b256",
        "criteria_version": "1.1",
        "session_id": None, "model": None, "tokens": None, "elapsed_s": None,
        "when": "2026-09-27T09:37:02",
        "target_ids": [f"fig:{target or name}"],
        "status": status,
        "outcome": outcome,
        "failure": None,
        "reviewer": {"kind": "agent", "label": label},
    }
    if outcome == "ok":
        item_issues = issues if issues is not None else (
            [{"file": f"figures/out/{name}.png", "line": 0, "kind": "5-版式/6-可读性", "message": MSG_1},
             {"file": f"figures/out/{name}.png", "line": 0, "kind": "6-可读性", "message": MSG_2}]
            if verdict == "needs_fix" else [])
        doc["result"] = {
            "verdict": verdict,
            "reason": "insufficient_research_evidence" if verdict == "insufficient_evidence" else None,
            "recommended_action": "redraw" if verdict == "needs_fix" else ("keep" if verdict == "pass" else None),
            "items": [{"item_id": f"fig:{target or name}", "verdict": verdict, "issues": item_issues,
                       **({"reason": "insufficient_research_evidence"} if verdict == "insufficient_evidence" else {})}],
            "issues": top_issues or [],
            "evidence_seen": [f"figures/out/{name}.png", f"figures/figure_spec.json#{name}"],
        }
    else:
        doc["session_id"] = None
        doc["failure"] = {"kind": "timeout", "detail": "fake", "attempts": 1}
    return doc


def write_record(root: Path, name: str, doc) -> Path:
    p = root / "台账" / "reviews" / f"figure_{name}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(doc if isinstance(doc, str) else json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def write_counts(root: Path, counts: dict[str, int]) -> None:
    p = root / "figures" / "redraw_count.json"
    p.write_text(json.dumps({"version": 1, "budget": 4, "figures": {
        n: {"count": c, "history": ["2026-09-27T09:29:53"] * c} for n, c in counts.items()}}), encoding="utf-8")


def figure_block(text: str, name: str) -> str:
    """任务书里 `### <name>` 一节（到下一个 `### ` 或 `## ` 为止）。"""
    start = text.index(f"### {name}\n")
    rest = text[start + 1:]
    ends = [i for i in (rest.find("\n### "), rest.find("\n## ")) if i >= 0]
    return text[start: start + 1 + (min(ends) if ends else len(rest))]


def test_record_schema_helper_is_valid():
    """测试自己造的记录都过 review_record.schema.json（否则「不列」可能只是因为造坏了）。"""
    from figure_kit.spec import schema_errors

    for kw in ({}, {"verdict": "pass"}, {"verdict": "insufficient_evidence"}, {"status": "invalidated"},
               {"status": "superseded"}, {"outcome": "call_failed"}, {"top_issues": [
                   {"file": "figures/out/fig_trend.png", "line": 0, "kind": "8-图例", "message": MSG_TOP}]}):
        assert schema_errors(record("fig_trend", **kw), "review_record.schema.json") == [], kw


# ——————————————————————————— 列出 needs_fix 记录的问题 ———————————————————————————

def test_needs_fix_issues_are_listed_verbatim_under_the_figure(c2_project):
    root = c2_project
    df = _df()
    rec = record("fig_trend", top_issues=[
        {"file": "figures/out/fig_trend.png", "line": 0, "kind": "8-图例", "message": MSG_TOP}])
    write_record(root, "fig_trend", rec)
    write_counts(root, {"fig_trend": 1})
    text = df.build_taskbook(root, df.figure_paths(root), _rows(root), ["fig_trend"], redraw=["fig_trend"])
    assert text.count(HEADING) == 1
    block = figure_block(text, "fig_trend")
    assert HEADING in block and block.index('"name": "fig_trend"') < block.index(HEADING)   # 规格行之后
    sec = block[block.index(HEADING):]
    assert rec["record_id"] in sec and "fresh-subagent-w8c" in sec and "agent" in sec
    # 逐条照录 kind / message（多行 message 的每一行原样出现）
    for kind in ("5-版式/6-可读性", "6-可读性", "8-图例"):
        assert kind in sec, kind
    assert MSG_1 in sec and MSG_TOP in sec
    for line in MSG_2.splitlines():
        assert line in sec, line
    assert sec.index(MSG_1) < sec.index(MSG_2.splitlines()[0]) < sec.index(MSG_TOP)
    # 剩余重画预算：已用 1 / 4，剩 3；本次按 --redraw 调用后剩 2
    assert "figures/redraw_count.json" in sec
    assert "已用 1 / 4" in sec and "剩 3 次" in sec and "剩 2 次" in sec
    # 固定规则里多一条：逐条回复
    rules_part = text[: text.index("## 要画的图")]
    assert "复核意见" in rules_part


def test_issue_repeated_at_top_level_is_listed_once(c2_project):
    """有的复核方把 items[].issues 在顶层 issues 里再写一遍（真实项目 2 / 10 条记录如此）：逐字相同的只列一次。"""
    root = c2_project
    df = _df()
    rec = record("fig_trend")
    rec["result"]["issues"] = list(rec["result"]["items"][0]["issues"])
    write_record(root, "fig_trend", rec)
    sec = figure_block(df.build_taskbook(root, df.figure_paths(root), _rows(root), ["fig_trend"]), "fig_trend")
    assert sec.count(MSG_1) == 1 and "\n2. " in sec and "\n3. " not in sec


def test_only_the_needs_fix_figure_gets_the_section(c2_project):
    root = c2_project
    df = _df()
    write_record(root, "fig_trend", record("fig_trend"))
    write_record(root, "fig_ablation", record("fig_ablation", verdict="pass"))
    text = df.build_taskbook(root, df.figure_paths(root), _rows(root), ["fig_ablation", "fig_trend"])
    assert text.count(HEADING) == 1
    assert HEADING in figure_block(text, "fig_trend") and HEADING not in figure_block(text, "fig_ablation")


def test_budget_without_redraw_and_exhausted(c2_project):
    root = c2_project
    df = _df()
    write_record(root, "fig_trend", record("fig_trend"))
    text = df.build_taskbook(root, df.figure_paths(root), _rows(root), ["fig_trend"])   # 没有重画记录
    sec = figure_block(text, "fig_trend")
    assert "已用 0 / 4" in sec and "剩 4 次" in sec
    write_counts(root, {"fig_trend": 4})
    sec = figure_block(df.build_taskbook(root, df.figure_paths(root), _rows(root), ["fig_trend"],
                                         redraw=["fig_trend"]), "fig_trend")
    assert "已用 4 / 4" in sec and "redraw_budget_exhausted" in sec


@pytest.mark.parametrize("case", [
    "pass", "insufficient_evidence", "invalidated", "superseded", "call_failed", "other_figure", "bad_json",
    "schema_invalid",
])
def test_records_that_are_not_valid_needs_fix_are_not_listed(c2_project, case):
    root = c2_project
    df = _df()
    doc = {
        "pass": lambda: record("fig_trend", verdict="pass"),
        "insufficient_evidence": lambda: record("fig_trend", verdict="insufficient_evidence"),
        "invalidated": lambda: record("fig_trend", status="invalidated"),
        "superseded": lambda: record("fig_trend", status="superseded"),
        "call_failed": lambda: record("fig_trend", outcome="call_failed"),
        "other_figure": lambda: record("fig_trend", target="fig_ablation"),
        "bad_json": lambda: "{not json",
        "schema_invalid": lambda: {**record("fig_trend"), "packet_fingerprint": "not-a-sha"},
    }[case]()
    write_record(root, "fig_trend", doc)
    text = df.build_taskbook(root, df.figure_paths(root), _rows(root), ["fig_trend"], redraw=["fig_trend"])
    assert HEADING not in text and MSG_1 not in text
    assert "复核意见" not in text[: text.index("## 要画的图")]


def test_pass_with_issues_counts_as_needs_fix(c2_project):
    """口径同 `review_figures --check`（`figure_review_needs_fix`）：pass 却带问题 = needs_fix。"""
    root = c2_project
    df = _df()
    issues = [{"file": "figures/out/fig_trend.png", "line": 0, "kind": "6-可读性", "message": MSG_1}]
    write_record(root, "fig_trend", record("fig_trend", verdict="pass", issues=issues))
    text = df.build_taskbook(root, df.figure_paths(root), _rows(root), ["fig_trend"])
    assert HEADING in text and MSG_1 in text


def test_no_record_no_section(c2_project):
    df = _df()
    text = df.build_taskbook(c2_project, df.figure_paths(c2_project), _rows(c2_project), ["fig_trend"])
    assert HEADING not in text


def test_verdict_rule_is_shared_with_review_figures():
    """记录结论只有一份口径：`review_figures.effective_verdict` 就是 `figure_kit.review.effective_verdict`。"""
    from figure_kit import review as fr

    rf = importlib.import_module("scripts.review_figures")
    assert rf.effective_verdict is fr.effective_verdict


# ——————————————————————————— CLI：--dry-run 与 --go ———————————————————————————

@pytest.fixture
def drawn(c2_project, c2_draw):
    synced, res = c2_draw(c2_project)
    assert synced == ["fig_ablation", "fig_trend"] and not res.findings
    return c2_project


def test_dry_run_redraw_writes_the_section(drawn):
    from figure_kit import review as fr

    fp_now = fr.figure_fingerprint(drawn, "fig_trend")
    write_record(drawn, "fig_trend", record("fig_trend", fingerprint=fp_now))
    write_record(drawn, "fig_ablation", record("fig_ablation", verdict="pass",
                                               fingerprint=fr.figure_fingerprint(drawn, "fig_ablation")))
    code, res = run_script(GATE, ["--dry-run", "--redraw", "fig_trend", "--redraw", "fig_ablation"])
    assert (code, rules(res)) == (0, []), res
    text = _df().figure_paths(drawn)["taskbook"].read_text("utf-8")
    assert text.count(HEADING) == 1 and HEADING in figure_block(text, "fig_trend")
    assert MSG_1 in text and "已过期" not in figure_block(text, "fig_trend")


def test_stale_fingerprint_is_flagged_not_hidden(drawn):
    """记录 status 仍是 valid 但指纹与当前产物不符（runner 还没刷新）：照列，并提示可能已部分解决。"""
    write_record(drawn, "fig_trend", record("fig_trend", fingerprint="0" * 64))
    code, res = run_script(GATE, ["--dry-run", "--redraw", "fig_trend"])
    assert code == 0, res
    sec = figure_block(_df().figure_paths(drawn)["taskbook"].read_text("utf-8"), "fig_trend")
    assert HEADING in sec and MSG_1 in sec and "已过期" in sec


def test_go_hands_the_issues_to_codex_and_records_which_record(drawn, monkeypatch, tmp_path):
    import review_core
    from review_core import CallResult

    rec = record("fig_trend")
    write_record(drawn, "fig_trend", rec)
    seen = {}
    reply = tmp_path / "reply.txt"

    def call(kind, prompt, *, cwd, schema, images=(), sandbox, **kw):
        seen["prompt"] = prompt
        # W9-3：最终消息必须逐图带自检行（缺了整批不同步）
        reply.write_text("SELFCHECK fig_trend | viewed=yes | findings=0\n", encoding="utf-8")
        return CallResult(outcome="ok", rc=0, session_id="fake", result_path=reply, elapsed=0.0, tokens=None,
                          failure=None, stderr_path=None, attempts=1)

    monkeypatch.setattr(review_core, "call", call)
    code, res = run_script(GATE, ["--go", "--redraw", "fig_trend"])
    assert (code, rules(res)) == (0, []), res
    assert HEADING in seen["prompt"] and MSG_1 in seen["prompt"] and rec["record_id"] in seen["prompt"]
    fp = _df().figure_paths(drawn)
    draw_record = json.loads(fp["draw_record"].read_text("utf-8"))
    assert draw_record["review_feedback"] == {"fig_trend": rec["record_id"]}
