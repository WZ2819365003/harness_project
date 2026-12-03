"""D7 修复轮 2 · 有效正文判定（Codex 实施审查第 2 轮问题 6）。

D6 的 `empty_section` 只问「去注释之后还剩不剩字符」。实测的假绿：正文里只留一条合法的
`% @P` 标记和一个 `\\label{empty}` —— 去注释后「还剩东西」，闸退 **0、eligible=true**。
不产生正文的结构命令替这一段冒充了正文。

裁决（第 2 轮第 6 条）：「有效正文」= 去注释、去
`\\label/\\ref/\\cite/\\eqref/\\pageref/\\autoref/\\citep/\\citet` 等不产正文的命令之后，
**每个 `% @P` 段**至少 20 个字母字符；否则 `empty_section`(block)。
"""
from __future__ import annotations

import pytest

from d3_helpers import findings_for, numbers, prepared, rules, write_tex

TEX = "paper/sections/experiments.tex"


@pytest.mark.parametrize("target", ["review", "submission"])
def test_d7_6_legal_snippet_still_passes(tmp_project, target):
    """正向：夹具的合法片段照旧 0 —— 真正文不许被判成空段。"""
    prepared(tmp_project)
    code, result = numbers(target)
    assert (code, result["findings"]) == (0, []), result


def test_d7_6_only_a_label_is_not_prose(tmp_project):
    """问题 6 的原样复现：整段只有合法 `% @P` 与 `\\label{empty}`。"""
    root = prepared(tmp_project)
    write_tex(root, "% @P exp.p1\n% @A a1\n\\label{empty}\n")
    code, result = numbers()
    assert code == 2, result
    hits = findings_for(result, "empty_section")
    assert hits and hits[0]["file"] == TEX, result


def test_d7_6_only_cross_references_are_not_prose(tmp_project):
    """同一条的另一形：交叉引用堆一段 —— 一个字的正文都没有。"""
    root = prepared(tmp_project)
    write_tex(
        root,
        "% @P exp.p1\n% @A a1\n"
        "\\ref{fig:1} \\citep{smith2020} \\eqref{eq:2} \\autoref{tab:3} \\pageref{sec:4}\n",
    )
    code, result = numbers()
    assert code == 2, result
    assert "empty_section" in rules(result)


def test_d7_6_prose_outside_the_paragraph_does_not_cover_an_empty_one(tmp_project):
    """**逐段**判：段外有正文、`% @P` 段里没有 —— D6 只看整份文件，这就漏过去了。"""
    root = prepared(tmp_project)
    write_tex(
        root,
        "Introductory prose that sits before the first paragraph marker.\n"
        "% @P exp.p1\n% @A a1\n\\label{empty}\n",
    )
    code, result = numbers()
    assert code == 2, result
    hits = findings_for(result, "empty_section")
    assert hits and hits[0]["extra"].get("paragraph_id") == "exp.p1", result


def test_d7_6_macros_alone_do_not_count_as_prose(tmp_project):
    """只有证据宏、没有一句话：宏展开的是数字，不是正文。"""
    root = prepared(tmp_project)
    write_tex(root, "% @P exp.p1\n% @A a1\n\\EV{syn.mape.current}\n")
    code, result = numbers()
    assert code == 2, result
    assert "empty_section" in rules(result)


def test_d7_6_empty_file_still_reports_no_body(tmp_project):
    """D6 的两条老路径不许回归：文件清空仍是 `empty_section`（`no_body`）。"""
    root = prepared(tmp_project)
    write_tex(root, "% 只剩注释\n")
    code, result = numbers()
    assert code == 2, result
    assert findings_for(result, "empty_section")[0]["extra"]["reason"] == "no_body"
