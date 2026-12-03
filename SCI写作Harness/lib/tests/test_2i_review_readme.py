"""2I · 审阅稿 README「状态摘要」补三类已有结论（计划 §17 步骤 4：README 状态摘要写明 J3 强制原因、
6 节未复核、两图已复核通过）。

原摘要只列「缺有效记录」的复核（缺口 id 前缀），已有结论的复核一概不提：两张图 Codex 复核 pass 了，README 里
看不出来；J3 调用失败（call_failed 是 block 不是缺口）也看不出来。补：
- 图复核已通过：`台账/reviews/figure_*.json` 按 2C 口径重算指纹仍相符、结论 pass 的图；
- 复核调用失败、未复核：preflight / section 的 `--check`（同一个只读函数）报 `*_call_failed` 的范围与失败类型；
- 复核判研究证据不足：`*_insufficient_research:*`，并注明哪些是复核方原报 missing_inputs、经控制器改判（§17-1）。
反例：指纹已不符的图记录不算「已通过」。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import scripts.build_review_pdf as brp
from review_core import judgment
from test_2d_helpers import run


def _readme(root) -> str:
    return (root / "输出" / "审阅稿" / "README.md").read_text(encoding="utf-8")


def _figure_record(root: Path, name: str, fp: str, verdict: str = "pass") -> None:
    rd = root / "台账" / "reviews"
    rd.mkdir(parents=True, exist_ok=True)
    doc = {
        "record_id": f"figure_{name}_{fp[:12]}", "phase": "figure", "packet_fingerprint": fp,
        "criteria_version": "1.0", "session_id": "s", "model": None, "tokens": 1, "elapsed_s": 1.0,
        "when": "2026-09-23T15:00:20", "target_ids": [f"fig:{name}"], "status": "valid", "outcome": "ok",
        "result": {"verdict": verdict, "reason": None, "recommended_action": "keep",
                   "items": [{"item_id": f"fig:{name}", "verdict": verdict, "issues": [], "reason": None}],
                   "issues": [], "evidence_seen": []},
    }
    (rd / f"figure_{name}.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def fig_fp(monkeypatch):
    """按图名给「当前重算的指纹」（替 2C 的 review_fingerprint；本测试不重画图）。"""
    import figure_kit.review as fr

    current: dict[str, str] = {}
    monkeypatch.setattr(fr, "review_fingerprint",
                        lambda rec, root: current.get(rec["target_ids"][0].split(":", 1)[1], "0" * 64))
    return current


def test_readme_lists_figures_whose_review_passed(td_project, fig_fp):
    _figure_record(td_project, "fig_a", "a" * 64)
    _figure_record(td_project, "fig_b", "b" * 64)
    fig_fp.update({"fig_a": "a" * 64, "fig_b": "b" * 64})
    code, res = run("build_review_pdf")
    assert code == 0, res
    line = next(ln for ln in _readme(td_project).splitlines() if "图复核已通过" in ln)
    assert "2 张" in line and "fig_a" in line and "fig_b" in line


def test_stale_or_failed_figure_review_is_not_listed_as_passed(td_project, fig_fp):
    _figure_record(td_project, "fig_a", "a" * 64)                 # 指纹已不符
    _figure_record(td_project, "fig_b", "b" * 64, verdict="needs_fix")
    fig_fp.update({"fig_a": "c" * 64, "fig_b": "b" * 64})
    code, res = run("build_review_pdf")
    assert code == 0, res
    assert "图复核已通过" not in _readme(td_project)


def test_summary_states_call_failed_and_reclassified_research(b2_project, tmp_path, b2_fake_codex):
    """J1：复核方报 missing_inputs → 改判研究缺口；J3 pass；J8：额度用尽 call_failed。摘要两行都要写出来。"""
    b2_fake_codex("pass", ITEM_VERDICTS="J1=insufficient_evidence:missing_inputs",
                  COUNTER=tmp_path / "count.txt", SWITCH_AT=3, MODE_AFTER="quota")
    judgment.run("preflight", root=b2_project, reviewer="codex")   # W5：显式 codex 后端（缺省是 agent）
    lines = brp.status_summary(b2_project, ["preflight_insufficient_research:J1"])
    failed = next(ln for ln in lines if "复核调用失败" in ln)
    assert "preflight J8" in failed and "auth_or_quota" in failed
    research = next(ln for ln in lines if "研究证据不足" in ln)
    assert "preflight J1" in research and "missing_inputs" in research and "§17-1" in research
