"""2I · 裁决 2：同一次 `--run` 内遇 `auth_or_quota` / `BudgetExhausted` 即停（切片 2 §17-2）。

额度用尽 / 登录失效时再起下一项只会白白再失败一次（2H 实测：J3 第 4 轮 `auth_or_quota` 之后，若不停
还会接着起六节 section 复核）。规则：本次 `--run` 里任一调用失败归类为 `auth_or_quota`，或调用器抛
`BudgetExhausted` → 其余范围**不再发起**，结果记 gap `review_budget_exhausted`（保留待核）；
已发生的那次失败照常落 `call_failed` 记录（阻断，不是学术结论）。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from core.protocol import exit_code
from review_core import codex_call, judgment
from review_core import verdict as V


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


def gap_ids(result) -> set[str]:
    return {g.gap_id for g in result.gaps}


def rules(result) -> list[str]:
    return [f.rule for f in result.findings]


def test_quota_stops_remaining_preflight_items(root, tmp_path, b2_fake_codex):
    b2_fake_codex("quota", COUNTER=tmp_path / "count.txt")
    res = judgment.run("preflight", root=root)
    assert calls(tmp_path) == 1, "auth_or_quota 之后不许再起 J3 / J8"
    recs = records(root, "preflight")
    assert len(recs) == 1 and recs[0]["target_ids"] == ["J1"]
    assert recs[0]["outcome"] == "call_failed" and recs[0]["failure"]["kind"] == "auth_or_quota"
    assert "review_budget_exhausted" in gap_ids(res)
    hit = [f for f in res.findings if f.rule == "review_budget_exhausted"]
    assert hit and "auth_or_quota" in hit[0].message
    assert "preflight_call_failed" in rules(res)
    assert exit_code(res, "review") == 2                       # call_failed 始终阻断


def test_quota_mid_run_keeps_earlier_results(root, tmp_path, b2_fake_codex):
    """第 1 项正常、第 2 项额度用尽 → 第 3 项不发起；第 1 项的结论照常落盘。"""
    b2_fake_codex("pass", COUNTER=tmp_path / "count.txt", SWITCH_AT=2, MODE_AFTER="quota")
    res = judgment.run("preflight", root=root)
    assert calls(tmp_path) == 2
    by_item = {r["target_ids"][0]: r for r in records(root, "preflight")}
    assert set(by_item) == {"J1", "J3"}
    assert by_item["J1"]["outcome"] == "ok"
    assert by_item["J3"]["failure"]["kind"] == "auth_or_quota"
    assert "review_budget_exhausted" in gap_ids(res)
    assert "preflight_missing:J8" in gap_ids(res)


def test_quota_stops_remaining_sections(root, tmp_path, b2_fake_codex):
    b2_fake_codex("quota", COUNTER=tmp_path / "count.txt")
    res = judgment.run("section", root=root)
    assert calls(tmp_path) == 1
    assert len(records(root, "section")) == 1
    assert "review_budget_exhausted" in gap_ids(res)


def test_other_failures_do_not_stop_the_run(root, tmp_path, b2_fake_codex):
    """只有 auth_or_quota / 预算用尽才停；rc_nonzero 之类照旧逐项试（各自重试）。"""
    b2_fake_codex("rc2", COUNTER=tmp_path / "count.txt")
    res = judgment.run("preflight", root=root)
    assert calls(tmp_path) == 9
    assert "review_budget_exhausted" not in gap_ids(res)


def test_budget_exhausted_from_caller_stops_remaining(root, tmp_path, monkeypatch, b2_fake_codex):
    b2_fake_codex("pass", COUNTER=tmp_path / "count.txt")
    real = codex_call.run_call
    seen: list[str] = []

    def once_then_exhausted(*a, **kw):
        seen.append(kw.get("label"))
        if len(seen) >= 2:
            raise codex_call.BudgetExhausted("Codex 调用次数预算已用完（测试）",
                                             codex_call.read_budget(root))
        return real(*a, **kw)

    monkeypatch.setattr(codex_call, "run_call", once_then_exhausted)
    res = judgment.run("preflight", root=root)
    assert len(seen) == 2 and calls(tmp_path) == 1, "BudgetExhausted 之后第 3 项不许再发起"
    assert "review_budget_exhausted" in gap_ids(res)


def test_after_quota_restored_next_run_resumes(root, tmp_path, b2_fake_codex):
    b2_fake_codex("quota", COUNTER=tmp_path / "count.txt")
    judgment.run("preflight", root=root)
    b2_fake_codex("pass", COUNTER=tmp_path / "count.txt")
    res = judgment.run("preflight", root=root)
    assert calls(tmp_path) == 4                                # J1 重试 + J3 + J8
    assert exit_code(res, "review") == 0
    assert "review_budget_exhausted" not in gap_ids(res)
