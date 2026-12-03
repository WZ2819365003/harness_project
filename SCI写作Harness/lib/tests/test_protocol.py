"""退出码真值表逐行断言（设计稿 §1.1 / 计划 §3.1）。

这张表是整个 harness 的放行依据。它错了，所有闸都在撒谎——所以每一行都单独断言，
不写成「遍历一个表」的聪明写法：一行挂了要能一眼看出是哪一行。
"""
from __future__ import annotations

import json

import pytest

from core.protocol import (
    EXIT_BLOCK,
    EXIT_OK,
    EXIT_WARN,
    Finding,
    Gap,
    GateResult,
    exit_code,
    format_human,
    gate_main,
)

TARGETS = ("review", "submission")


def _f(severity: str, rule: str = "some_rule") -> Finding:
    return Finding(file="paper/sections/x.tex", line=7, rule=rule, severity=severity, message="msg")


def _g(gap_id: str = "pending:syn.mape.delta") -> Gap:
    return Gap(
        gap_id=gap_id,
        blocked_claims=["C1"],
        closing_condition="补一条 computation 核验记录",
        owner="fable",
        status="open",
    )


# ——————————— 真值表：第 1 行 · execution_status=error → 两目标都 2 ———————————

@pytest.mark.parametrize("target", TARGETS)
def test_error_is_2_on_both_targets(target):
    r = GateResult(target=target, execution_status="error")
    assert exit_code(r, target) == EXIT_BLOCK


@pytest.mark.parametrize("target", TARGETS)
def test_error_beats_everything_else(target):
    """错误优先：哪怕没有任何 finding，也是 2；有 warn 也不会降成 1。"""
    r = GateResult(target=target, execution_status="error", findings=[_f("warn")])
    assert exit_code(r, target) == EXIT_BLOCK


# ——————————— 第 2 行 · block（完整性错误）→ 两目标都 2 ———————————

@pytest.mark.parametrize("target", TARGETS)
def test_block_is_2_on_both_targets(target):
    r = GateResult(target=target, findings=[_f("block", "dangling_evidence_key")])
    assert exit_code(r, target) == EXIT_BLOCK


@pytest.mark.parametrize("target", TARGETS)
def test_block_beats_gap_and_warn(target):
    r = GateResult(
        target=target,
        findings=[_f("warn"), _f("gap"), _f("block", "naked_number")],
        gaps=[_g()],
    )
    assert exit_code(r, target) == EXIT_BLOCK


# ——————————— 第 3 行 · gap（研究缺口）→ review 1 / submission 2 ———————————

def test_gap_finding_review_is_1():
    r = GateResult(target="review", findings=[_f("gap", "pending_key")])
    assert exit_code(r, "review") == EXIT_WARN


def test_gap_finding_submission_is_2():
    r = GateResult(target="submission", findings=[_f("gap", "pending_key")])
    assert exit_code(r, "submission") == EXIT_BLOCK


def test_nonempty_gaps_list_review_is_1():
    """`gaps` 列表非空本身就算缺口，不需要同时有 gap 级 finding。"""
    r = GateResult(target="review", gaps=[_g()])
    assert exit_code(r, "review") == EXIT_WARN


def test_nonempty_gaps_list_submission_is_2():
    r = GateResult(target="submission", gaps=[_g()])
    assert exit_code(r, "submission") == EXIT_BLOCK


def test_gap_beats_warn_on_review():
    """review 下 gap 与 warn 都是 1，但语义不同——这里只钉死码。"""
    r = GateResult(target="review", findings=[_f("warn"), _f("gap")])
    assert exit_code(r, "review") == EXIT_WARN


def test_gap_beats_warn_on_submission():
    r = GateResult(target="submission", findings=[_f("warn"), _f("gap")])
    assert exit_code(r, "submission") == EXIT_BLOCK


# ——————————— 第 4 行 · warn（仅普通提示）→ 两目标都 1 ———————————

@pytest.mark.parametrize("target", TARGETS)
def test_warn_is_1_on_both_targets(target):
    r = GateResult(target=target, findings=[_f("warn", "ignored_inline_authorization")])
    assert exit_code(r, target) == EXIT_WARN


# ——————————— 第 5 行 · 全部满足 → 两目标都 0 ———————————

@pytest.mark.parametrize("target", TARGETS)
def test_clean_is_0_on_both_targets(target):
    r = GateResult(target=target)
    assert exit_code(r, target) == EXIT_OK


# ——————————— publication_eligible ———————————

def test_eligible_true_only_when_clean():
    assert GateResult(target="review").publication_eligible is True


@pytest.mark.parametrize(
    "kwargs",
    [
        {"execution_status": "error"},
        {"findings": [_f("block")]},
        {"findings": [_f("gap")]},
        {"gaps": [_g()]},
    ],
    ids=["error", "block", "gap_finding", "gaps_list"],
)
def test_eligible_false_on_error_block_or_gap(kwargs):
    assert GateResult(target="review", **kwargs).publication_eligible is False


def test_eligible_stays_true_with_only_warn():
    """普通提示不影响投稿资格——它是 1 不是 2，也不是缺口。"""
    assert GateResult(target="review", findings=[_f("warn")]).publication_eligible is True


def test_eligible_is_derived_not_declared():
    """调用方自报的 eligible 一律被忽略：一个字段两处解释是家族踩过的坑。"""
    r = GateResult(target="review", publication_eligible=True, findings=[_f("block")])
    assert r.publication_eligible is False


def test_eligible_recomputed_after_add():
    r = GateResult(target="review")
    assert r.publication_eligible is True
    r.add(_f("gap"))
    assert r.publication_eligible is False


def test_eligible_recomputed_after_add_gap():
    r = GateResult(target="review")
    r.add_gap(_g())
    assert r.publication_eligible is False


# ——————————— target 解析与校验 ———————————

def test_exit_code_defaults_to_result_target():
    r = GateResult(target="submission", gaps=[_g()])
    assert exit_code(r) == EXIT_BLOCK


def test_exit_code_target_argument_wins():
    """runner 用同一个结果对象换目标重算时，显式 target 说了算。"""
    r = GateResult(target="submission", gaps=[_g()])
    assert exit_code(r, "review") == EXIT_WARN


def test_unknown_target_raises():
    r = GateResult(target="review")
    with pytest.raises(ValueError):
        exit_code(r, "final")


def test_unknown_target_in_constructor_raises():
    with pytest.raises(ValueError):
        GateResult(target="whatever")


def test_unknown_execution_status_raises():
    with pytest.raises(ValueError):
        GateResult(target="review", execution_status="maybe")


def test_unknown_severity_raises():
    with pytest.raises(ValueError):
        Finding(file="a", line=1, rule="r", severity="info", message="m")


def test_empty_rule_raises():
    with pytest.raises(ValueError):
        Finding(file="a", line=1, rule="", severity="warn", message="m")


# ——————————— 序列化与输出格式 ———————————

def test_to_json_shape():
    r = GateResult(target="review", findings=[_f("block", "naked_number")], gaps=[_g()])
    d = r.to_json()
    assert set(d) == {"target", "execution_status", "publication_eligible", "findings", "gaps"}
    assert d["findings"][0]["rule"] == "naked_number"
    assert d["gaps"][0]["gap_id"] == "pending:syn.mape.delta"
    json.dumps(d, ensure_ascii=False)  # 必须可序列化


def test_human_output_line_format():
    r = GateResult(target="review", findings=[_f("block", "naked_number")])
    lines = format_human(r).splitlines()
    assert lines[0] == "paper/sections/x.tex:7: [naked_number] block msg"
    assert lines[-1] == "RESULT target=review status=ok eligible=false block=1 gap=0 warn=0 gapfind=0"


def test_human_result_line_counts_gaps_list():
    r = GateResult(target="review", gaps=[_g(), _g("pending:other")])
    assert r.to_json()["publication_eligible"] is False
    assert format_human(r).splitlines()[-1].endswith("block=0 gap=2 warn=0 gapfind=0")


# ——————————— run_gate_main 包装：异常 → error 结果 → 2 ———————————

def test_gate_main_returns_exit_code(capsys):
    code = gate_main(lambda args: GateResult(target=args.target), ["--target", "submission"])
    assert code == EXIT_OK
    assert "RESULT target=submission" in capsys.readouterr().out


def test_gate_main_wraps_exception_as_error_2(capsys):
    def boom(args):
        raise RuntimeError("台账读不出来")

    code = gate_main(boom, ["--target", "review"])
    out = capsys.readouterr().out
    assert code == EXIT_BLOCK
    assert "gate_execution_failed" in out
    assert "status=error" in out


def test_gate_main_wraps_nonstandard_return_as_error_2(capsys):
    """闸函数返回了不是 GateResult 的东西 = 输出不合法 → error → 2，不是「看着绿」。"""
    code = gate_main(lambda args: {"ok": True}, [])
    assert code == EXIT_BLOCK
    assert "status=error" in capsys.readouterr().out


def test_gate_main_json_output(capsys):
    code = gate_main(
        lambda args: GateResult(target=args.target, findings=[_f("warn")]),
        ["--json"],
    )
    payload = json.loads(capsys.readouterr().out)
    assert code == EXIT_WARN
    assert payload["target"] == "review"
    assert payload["publication_eligible"] is True


def test_gate_main_default_target_is_review(capsys):
    code = gate_main(lambda args: GateResult(target=args.target, gaps=[_g()]), [])
    assert code == EXIT_WARN
    assert "target=review" in capsys.readouterr().out
