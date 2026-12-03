"""2F · 审阅稿 README 的「状态摘要」（计划 §13-5：如实写占位图、缺复核记录、S2 定位论断待确认）。

先红后绿：摘要加入前 README 只有缺口 id 列表，本文件断言的「占位图 N 张」「复核缺有效记录」「--force 理由」都不在。
"""
from __future__ import annotations

from core import state as st
from test_2d_helpers import read_json, run, write_json


def _gaps(root, ids):
    write_json(root / "台账" / "gaps.review.json", {
        "version": 2, "target": "review",
        "gaps": [{"gap_id": g, "blocked_claims": [], "closing_condition": "c", "owner": "o",
                  "status": "open", "extra": {"stage": "S6"}} for g in ids],
    })


def test_readme_summarises_placeholders_missing_reviews_and_forced_slots(td_project):
    _gaps(td_project, ["figure_placeholder:fig_a", "figure_placeholder:fig_b", "preflight_missing:J1",
                       "section_review_missing:experiments", "figure_review_missing:fig_a",
                       "pending:t1.k", "bib:k1"])
    table = st.load_stage_table()

    def mutate(state):
        slot = st.blank_slot("FAIL")
        state["S2"]["review"] = slot
        forced = st.blank_slot("FAIL")
        forced["forced"] = {"reason": "S2 定位论断待用户手写确认", "at": "2026-09-23T12:00:00"}
        state["S2_5"]["review"] = forced

    st.update_state(td_project, table, mutate)
    code, res = run("build_review_pdf")
    assert code == 0, res
    readme = (td_project / "输出" / "审阅稿" / "README.md").read_text(encoding="utf-8")
    assert "## 状态摘要" in readme
    assert "**占位图 2 张**" in readme and "fig_a, fig_b" in readme
    assert "preflight 前置复核 1 项（J1）" in readme and "节级复核 1 项（experiments）" in readme
    assert "图复核 1 项（fig_a）" in readme
    assert "pending（只有 source 记录）1 个键" in readme and "文献身份待人工确认 1 条" in readme
    assert "S2（FAIL）" in readme
    assert "S2_5：「S2 定位论断待用户手写确认」" in readme
    # 原有绑定行不变
    rec = read_json(td_project / "build" / "compile_record.json")
    assert f"| pdf_sha | `{rec['pdf_sha']}` |" in readme and "| 缺口数（按 gap_id 去重） | 7 |" in readme
