"""2G · 审阅稿 README「状态摘要」的文献确认来源行（W1 改口径：计划 2026-09-23-Word导出与规则调整 §1-3）。

原 2G：`trial_mode: true` → 「试用稿：文献确认为 agent 代写（trial_mode）」+ 带 trial 标记的条数；非试用稿没有这一行。
W1：不依赖 trial_mode，信息性一行「文献确认：N 条由 agent 起草、M 条由人确认（by_agent 记录，计入 AI 使用披露）」
（N/M = 身份 + 论断支持记录；2G 旧 `trial: true` 记录计入 agent）；旧的试用稿行不再出现。
"""
from __future__ import annotations

import pytest

from test_2d_helpers import read_json, run, write_json

OLD_LINE = "试用稿：文献确认为 agent 代写（trial_mode）"
LINE = "文献确认：4 条由 agent 起草、1 条由人确认（by_agent 记录，计入 AI 使用披露）"


def _readme(root) -> str:
    return (root / "输出" / "审阅稿" / "README.md").read_text(encoding="utf-8")


def _trial_verification(root):
    vb = {"person": "agent(trial)", "time": "2026-09-23", "material_sha256": "0" * 64, "note": "TRIAL", "trial": True}
    claim = {"claim_text": "x", "claim_digest": "1" * 64, "location": "p.1", "material_sha256": "0" * 64,
             "verified_by": {"person": "agent(trial)", "time": "2026-09-23", "trial": True}}
    write_json(root / "bib" / "verification.json", {"version": 1, "entries": {
        "k1": {"identity": {"status": "verified", "method": "manual", "verified_by": vb}, "claims_supported": [claim],
               "network": None},
        "k2": {"identity": {"status": "verified", "method": "crossref"}, "claims_supported": [claim, claim],
               "network": None},
        "k3": {"identity": {"status": "verified", "method": "manual",
                            "verified_by": {"person": "张明", "time": "2026-09-20", "material_sha256": "0" * 64}},
               "claims_supported": [], "network": None},
    }})


def _paper(root, **fields):
    doc = read_json(root / "config" / "paper.json")
    doc.update(fields)
    write_json(root / "config" / "paper.json", doc)


@pytest.mark.parametrize("trial_mode", [True, None])
def test_readme_states_agent_and_human_confirmation_counts(td_project, trial_mode):
    """原：trial 项目出试用稿行（1 条身份确认、3 条论断支持、不得出投稿包），非试用稿没有。
    W1：与 trial_mode 无关，都出信息行：agent = k1 身份 1 + 论断 3 = 4；人 = k3 身份 1。"""
    if trial_mode is not None:
        _paper(td_project, trial_mode=trial_mode)
    _trial_verification(td_project)
    code, res = run("build_review_pdf")
    assert code == 0, res
    readme = _readme(td_project)
    assert LINE in readme and OLD_LINE not in readme


def test_readme_has_no_confirmation_line_without_manual_records(td_project):
    """一条人工确认记录都没有（verification.json 缺）→ 不写这一行。"""
    code, res = run("build_review_pdf")
    assert code == 0, res
    assert "文献确认：" not in _readme(td_project)


def test_readme_does_not_list_s6_itself_as_not_passed(td_project):
    """build_review_pdf 是 S6 的后置构建器：runner 调它时 S6 槽的 PASS 还没落盘（旧指纹 → 算出来是 STALE）。
    2G 真跑时审阅稿 README 写出「review 槽未 PASS 的已启用阶段：S6（STALE）」——自相矛盾的一行。S6 不列入。"""
    from core import state as st

    table = st.load_stage_table()

    def mutate(state):
        state["S6"]["review"] = st.blank_slot("FAIL")
        state["S2"]["review"] = st.blank_slot("FAIL")

    st.update_state(td_project, table, mutate)
    code, res = run("build_review_pdf")
    assert code == 0, res
    readme = _readme(td_project)
    assert "S2（FAIL）" in readme and "S6（" not in readme
