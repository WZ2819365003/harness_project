"""`check_numbers.py`：正文数值闸（用例 3、13-1、21、4-3/4-6 的方向词）。

授权源是 `outline/assertions.lock.json`。每条变异都在 tmp 副本上做，夹具原件只读。
退出码一律经 `protocol.exit_code()`：block → 2/2；gap → review 1 / submission 2；warn → 1/1。
"""
from __future__ import annotations

import pytest

from d3_helpers import (
    LEGAL_CURRENT,
    append_tex,
    assertions_path,
    bytes_of,
    findings_for,
    gap_ids,
    lock_path,
    make_pending,
    mutate_tex,
    numbers,
    patch_assertions,
    patch_lock_assertion,
    prepared,
    quarantine,
    read_json,
    rules,
    tex_path,
    write_json,
)

TEX = "paper/sections/experiments.tex"


# ——————————————————— 3-0 正向 ———————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_legal_snippet_passes(tmp_project, target):
    """用例 3-0：合法片段两目标都 0，`publication_eligible=true`。"""
    prepared(tmp_project)
    code, result = numbers(target)
    assert (code, result["findings"], result["gaps"]) == (0, [], [])
    assert result["publication_eligible"] is True


def test_gate_writes_nothing(tmp_project):
    """只读闸：跑完一个字节都不许变。"""
    root = prepared(tmp_project)
    before = bytes_of(root)
    numbers()
    assert bytes_of(root) == before


# ——————————————————— 3-1 裸数字 ———————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_naked_number_blocks_and_locates(tmp_project, target):
    """用例 3-1：手敲数字 → 2，且 `file:line` 指到那一行。"""
    root = prepared(tmp_project)
    mutate_tex(root, LEGAL_CURRENT, "0.0242")
    code, result = numbers(target)
    assert code == 2
    hits = findings_for(result, "naked_number")
    assert [(h["file"], h["line"]) for h in hits] == [(TEX, 5)]
    assert "0.0242" in hits[0]["message"]


def test_naked_number_in_math_mode_also_blocks(tmp_project):
    """把数字塞进公式不是豁免办法（设计稿 §3.2：数学模式一样查）。"""
    root = prepared(tmp_project)
    append_tex(root, r"The gap is $0.0633$ in absolute terms.")
    code, result = numbers()
    assert code == 2 and "naked_number" in rules(result)


# ——————————————————— 3-2 / 21 未授权键与行内授权 ———————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_unauthorized_key_blocks(tmp_project, target):
    """用例 3-2：键在台账里、但不在本段断言的 `evidence_keys` 里。"""
    root = prepared(tmp_project)
    append_tex(root, r"The set has \EV{syn.rows} days.")
    code, result = numbers(target)
    assert code == 2
    assert [f["extra"]["key"] for f in findings_for(result, "key_not_authorized")] == ["syn.rows"]


@pytest.mark.parametrize("comment", ["% @keys syn.rows", "% allowed syn.rows"])
def test_inline_authorization_cannot_widen_the_key_set(tmp_project, comment):
    """用例 21-1 / 21-3：注释 + 真用该键 → warn + block，退 2。"""
    root = prepared(tmp_project)
    append_tex(root, f"{comment}\nThe set has \\EV{{syn.rows}} days.")
    code, result = numbers()
    assert code == 2
    assert "ignored_inline_authorization" in rules(result)
    assert "key_not_authorized" in rules(result)


def test_inline_authorization_alone_is_only_a_warning(tmp_project):
    """用例 21-2：只写注释、没真用 → 1/1，只有 warn，没有 block。"""
    root = prepared(tmp_project)
    append_tex(root, "% @keys syn.rows")
    code, result = numbers()
    assert code == 1
    assert rules(result) == ["ignored_inline_authorization"]
    assert findings_for(result, "ignored_inline_authorization")[0]["line"] == 8


def test_editing_the_working_copy_does_not_widen_authorization(tmp_project):
    """用例 21-4：授权源是 **lock**，改 `assertions.json` 不算数。"""
    root = prepared(tmp_project)
    doc = read_json(assertions_path(root))
    doc["paragraphs"][0]["assertions"][0]["evidence_keys"].append("syn.rows")
    write_json(assertions_path(root), doc)
    append_tex(root, r"The set has \EV{syn.rows} days.")
    code, result = numbers()
    assert code == 2 and "key_not_authorized" in rules(result)


# ——————————————————— 3-3 / 3-4 绑定 ———————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_assertion_not_in_paragraph_blocks(tmp_project, target):
    """用例 3-3：`% @A` 的 id 不在授权源里（或不属于本段）。"""
    root = prepared(tmp_project)
    mutate_tex(root, "% @A a1", "% @A a_nonexistent")
    code, result = numbers(target)
    assert code == 2
    hits = findings_for(result, "assertion_not_in_paragraph")
    assert [(h["file"], h["line"]) for h in hits] == [(TEX, 4)]


@pytest.mark.parametrize("target", ["review", "submission"])
def test_unknown_paragraph_blocks(tmp_project, target):
    """用例 3-4：`% @P` 的段不在授权源里。"""
    root = prepared(tmp_project)
    mutate_tex(root, "% @P exp.p1", "% @P exp.p9")
    code, result = numbers(target)
    assert code == 2
    assert "unknown_paragraph" in rules(result)


def test_ev_before_any_paragraph_marker_is_not_authorized(tmp_project):
    """段前区不免检：没有 `% @P` 就没有授权范围。"""
    root = prepared(tmp_project)
    text = tex_path(root).read_text(encoding="utf-8")
    tex_path(root).write_text(r"Leading \EV{syn.mape.current}." + "\n" + text, encoding="utf-8")
    code, result = numbers()
    assert code == 2 and "key_not_authorized" in rules(result)


# ——————————————————— 3-5 口径不符 ———————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_assertion_mismatch_blocks(tmp_project, target):
    """用例 3-5：改授权源里 `a1` 的 `metric_id`，正文不动 → 键与断言口径不符。"""
    root = prepared(tmp_project)
    patch_lock_assertion(root, "a1", metric_id="rmse")
    code, result = numbers(target)
    assert code == 2
    assert {f["extra"]["key"] for f in findings_for(result, "assertion_mismatch")} == {
        "syn.mape.baseline", "syn.mape.current", "syn.mape.delta", "syn.mape.pp",
    }


def test_baseline_end_key_is_authorized_by_set_membership(tmp_project):
    """计划 §7-4：`syn.mape.baseline` 的 `experiment_id=E_base` = 断言的 `baseline_id`，
    按集合成员规则**相符**——逐字相等判法会把所有比较句拦掉。"""
    prepared(tmp_project)
    _, result = numbers()
    assert findings_for(result, "assertion_mismatch") == []


# ——————————————————— 3-6 隔离键 ———————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_quarantined_key_blocks(tmp_project, target):
    """用例 3-6：被隔离的证据键不得进正文。"""
    root = prepared(tmp_project)
    quarantine(root, "syn.mape.baseline", reason="测试：离线对照不可复现")
    code, result = numbers(target)
    assert code == 2
    hits = findings_for(result, "quarantined_key")
    assert [h["extra"]["key"] for h in hits] == ["syn.mape.baseline"]
    assert "不可复现" in hits[0]["message"]


def test_unknown_key_blocks(tmp_project):
    """键根本不在台账里 → `unknown_key`（宏也不存在，编译期会炸）。"""
    root = prepared(tmp_project)
    mutate_tex(root, LEGAL_CURRENT, r"\EV{syn.nope}")
    code, result = numbers()
    assert code == 2 and "unknown_key" in rules(result)


# ——————————————————— 3-7 授权源缺失 ———————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_missing_lock_is_an_execution_error(tmp_project, target):
    """用例 3-7：lock 缺 → `execution_status=error` → 两目标都 2（不是「没问题」）。"""
    root = prepared(tmp_project)
    lock_path(root).unlink()
    code, result = numbers(target)
    assert (code, result["execution_status"]) == (2, "error")
    assert result["publication_eligible"] is False


# ——————————————————— 3-8 pending 键 ———————————————————

def test_pending_key_is_a_gap_on_review_and_blocks_submission(tmp_project):
    """用例 3-8 / 22-2：上游丢了核验记录 → 键 pending → review 1 / submission 2。"""
    root = prepared(tmp_project)
    make_pending(root, "syn.mape.baseline")
    code_r, result_r = numbers("review")
    code_s, _ = numbers("submission")
    assert (code_r, code_s) == (1, 2)
    assert "pending:syn.mape.baseline" in gap_ids(result_r)
    assert "pending:syn.mape.delta" in gap_ids(result_r)      # 派生不洗上游
    assert result_r["publication_eligible"] is False
    assert findings_for(result_r, "pending_key")[0]["file"] == TEX


# ——————————————————— 3-9 豁免区 ———————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_exempt_zones_stay_green(tmp_project, target):
    """用例 3-9：`\\ref` / `\\cite` / `tabular` / `includegraphics` 里的数字不报。"""
    root = prepared(tmp_project)
    append_tex(
        root,
        "See \\ref{fig:x} and \\cite{a2024}.\n"
        "\\begin{tabular}{cc}\n"
        "\\includegraphics[width=3.5in]{f.pdf}\n",
    )
    code, result = numbers(target)
    assert (code, result["findings"]) == (0, [])


# ——————————————————— 13-1 空输入 ———————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_no_sections_blocks(tmp_project, target):
    """用例 13-1：零个 `.tex` 不是「没问题」，是没查。"""
    root = prepared(tmp_project)
    tex_path(root).unlink()
    code, result = numbers(target)
    assert code == 2
    assert rules(result) == ["no_sections"]
    assert result["execution_status"] == "ok"      # 可修，不是执行失败


def test_missing_sections_dir_also_blocks(tmp_project):
    root = prepared(tmp_project)
    tex_path(root).unlink()
    (root / "paper" / "sections").rmdir()
    code, result = numbers()
    assert code == 2 and rules(result) == ["no_sections"]


# ——————————————————— 4-3 视图 ———————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_undeclared_view_blocks(tmp_project, target):
    """用例 4-3：`percent_9` 不在该键的 `allowed_views` 里。"""
    root = prepared(tmp_project)
    mutate_tex(root, LEGAL_CURRENT, r"\EV[percent_9]{syn.mape.current}")
    code, result = numbers(target)
    assert code == 2
    hits = findings_for(result, "view_not_allowed")
    assert hits[0]["extra"]["view"] == "percent_9"


def test_old_view_syntax_is_reported_as_an_undeclared_view(tmp_project):
    """`\\EV[view=percent_1]{键}` 会展开成未定义的宏名——闸要在编译前就拦住并给出正确写法。"""
    root = prepared(tmp_project)
    mutate_tex(root, LEGAL_CURRENT, r"\EV[view=percent_1]{syn.mape.current}")
    code, result = numbers()
    assert code == 2
    assert "不要写 view=" in findings_for(result, "view_not_allowed")[0]["message"]


def test_evd_on_a_key_without_baseline_blocks(tmp_project):
    """`\\EVd` 要 delta 视图，而 delta 宏只给有 `baseline_id` 的条目生成。"""
    root = prepared(tmp_project)
    patch_lock_assertion(root, "a1", evidence_keys=[
        "syn.mape.delta", "syn.mape.current", "syn.mape.baseline", "syn.mape.pp", "syn.rows",
    ])
    append_tex(root, r"The set has \EVd{syn.rows} days.")
    code, result = numbers()
    assert code == 2
    assert findings_for(result, "view_not_allowed")[0]["extra"]["view"] == "delta"


# ——————————————————— 方向词（direction_word_mismatch）———————————————————

IMPROVEMENT_SENTENCE = (
    "% @P exp.p1\n"
    "% @A a1\n"
    "The current model shows an improvement of (\\EVd{syn.mape.delta}) in MAPE.\n"
)


def test_direction_word_agrees_with_better(tmp_project):
    """正：`better: lower` + 负差值 = 改善，句子写 improvement → 0。"""
    root = prepared(tmp_project)
    tex_path(root).write_text(IMPROVEMENT_SENTENCE, encoding="utf-8")
    code, result = numbers()
    assert (code, result["findings"]) == (0, [])


def test_direction_word_mismatch_blocks(tmp_project):
    """反（用例 4-6）：把 `better` 改成 `higher`，负差值就成了恶化，句子仍写 improvement → 2。"""
    root = prepared(tmp_project)
    tex_path(root).write_text(IMPROVEMENT_SENTENCE, encoding="utf-8")
    from d2_helpers import patch_ledger

    patch_ledger(root, "syn.mape.delta", better="higher")
    code, result = numbers()
    assert code == 2
    hits = findings_for(result, "direction_word_mismatch")
    assert hits[0]["extra"]["word"].lower() == "improvement"
    assert hits[0]["line"] == 3


def test_decrease_word_against_a_positive_delta_blocks(tmp_project):
    """句子说「reduces」而差值为正 → 冲突（与 `better` 无关，符号就对不上）。"""
    root = prepared(tmp_project)
    tex_path(root).write_text(
        "% @P exp.p1\n% @A a1\nThe model reduces MAPE by (\\EVd{syn.mape.delta}).\n",
        encoding="utf-8",
    )
    from d2_helpers import patch_ledger

    patch_ledger(root, "syn.mape.delta", exact_value="0.0633", raw_value="0.0633")
    code, result = numbers()
    assert code == 2
    assert findings_for(result, "direction_word_mismatch")[0]["extra"]["word"].lower() == "reduces"


def test_no_direction_word_means_no_direction_finding(tmp_project):
    """句里没有方向词就不判方向——闸不猜人想说什么。

    句子比原先长：D7 裁决 6 起，`% @P` 段的有效正文不足 20 个字母就是 `empty_section`，
    原来那句 `The difference is (…).` 只有 15 个字母，会先被空段规则拦下，
    方向词这条就验不到了。改的是**输入长度**，断言口径没动。
    """
    root = prepared(tmp_project)
    tex_path(root).write_text(
        "% @P exp.p1\n% @A a1\n"
        "The difference between the two configurations is (\\EVd{syn.mape.delta}) "
        "on the synthetic evaluation set.\n",
        encoding="utf-8",
    )
    from d2_helpers import patch_ledger

    patch_ledger(root, "syn.mape.delta", better="higher")
    code, result = numbers()
    assert (code, result["findings"]) == (0, [])
