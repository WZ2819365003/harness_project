"""D8 修复轮 3 · 有效正文计数（Codex 实施审查第 3 轮问题 2）。

D7 的 `prose_letters()` 数的是**掩码文本**里的字母，而掩码用的是一串单行正则
（`\\label\\s*\\{[^{}\\n]*\\}`）。于是两条绕法在第 3 轮实测里都退 **0、无 rule**：

- `\\label{aVeryLongReferenceIdentifier` 写一行、`}` 换到下一行 —— 正则匹配不到跨行参数，
  命令名与参数一起被当成正文，数出 **33 个字母**；
- 只写五个 `\\relax` —— 它压根不在豁免集合里，命令名被当成正文，数出 **25 个字母**。

裁决（第 3 轮第 2 条）：先做**跨行**的花括号参数匹配，剔除所有控制序列名与不产正文命令
的参数，只数剩下文本的字母。
"""
from __future__ import annotations

import pytest

from d3_helpers import findings_for, numbers, prepared, rules, write_tex
from tex_kit.parse import MIN_PROSE_LETTERS, prose_letters

TEX = "paper/sections/experiments.tex"

#: 段首两行：合法的 `% @P` / `% @A` 标记（与夹具一致），变异只动正文。
HEAD = "% @P exp.p1\n% @A a1\n"


def _paragraph(body: str) -> str:
    return HEAD + body + "\n"


def test_d8_2_a_label_broken_across_lines_is_not_prose(tmp_project):
    """问题 2 的原样复现之一：`\\label{…` 与 `}` 分处两行。"""
    root = prepared(tmp_project)
    write_tex(root, _paragraph("\\label{aVeryLongReferenceIdentifier\n}"))
    code, result = numbers()
    assert code == 2, result
    hits = findings_for(result, "empty_section")
    assert hits and hits[0]["file"] == TEX, result
    assert hits[0]["extra"]["letters"] == 0, hits


def test_d8_2_five_relax_commands_are_not_prose(tmp_project):
    """原样复现之二：五个 `\\relax` —— 控制序列名不是正文。"""
    root = prepared(tmp_project)
    write_tex(root, _paragraph("\\relax \\relax \\relax \\relax \\relax"))
    code, result = numbers()
    assert code == 2, result
    assert "empty_section" in rules(result), result


def test_d8_2_control_sequences_do_not_pad_a_short_sentence(tmp_project):
    """第三形：`\\relax` 撑一句短话 —— 去掉命令名后只剩 10 个字母，够不到下限。"""
    root = prepared(tmp_project)
    write_tex(root, _paragraph("\\relax\\relax\\relax A tiny note."))
    code, result = numbers()
    assert code == 2, result
    hits = findings_for(result, "empty_section")
    assert hits and hits[0]["extra"]["letters"] < MIN_PROSE_LETTERS, hits


def test_d8_2_a_multiline_cite_is_not_prose(tmp_project):
    """同一口径的引用形：`\\citep[见][]{…}` 的可选参数与键名跨行写，一样不算正文。"""
    root = prepared(tmp_project)
    write_tex(root, _paragraph("\\citep{smithAndJonesTwentyTwentyOne,\n  wangTwentyTwentyTwo}"))
    code, result = numbers()
    assert code == 2, result
    assert "empty_section" in rules(result), result


@pytest.mark.parametrize("target", ["review", "submission"])
def test_d8_2_normal_english_prose_still_passes(tmp_project, target):
    """正向：夹具那一段正常英文正文照旧 0 —— 剔除命令不许把真正文一起剔掉。"""
    prepared(tmp_project)
    code, result = numbers(target)
    assert (code, result["findings"]) == (0, []), result


def test_d8_2_prose_around_a_stripped_command_still_counts(tmp_project):
    """正向 2：命令夹在正文中间，命令名与它的参数剔掉，正文照数。"""
    root = prepared(tmp_project)
    write_tex(
        root,
        _paragraph(
            "The proposed post-processing lowers the error on the synthetic set\n"
            "\\label{sec:synthetic-evaluation} as reported above."
        ),
    )
    code, result = numbers()
    assert (code, result["findings"]) == (0, []), result


# ——————————————— `prose_letters()` 本身（单元口径）———————————————

@pytest.mark.parametrize(
    "text, expected",
    [
        ("\\label{aVeryLongReferenceIdentifier\n}", 0),
        ("\\relax \\relax \\relax \\relax \\relax", 0),
        ("\\noindent\\newline\\\\[2ex]", 0),
        ("\\vspace{1em}\\hspace{2pt}", 0),
        ("\\ref{fig:1}\\eqref{eq:2}\\pageref{p:3}\\autoref{tab:4}", 0),
        ("\\cite{a}\\citep*{b}\\citet[see][]{c}", 0),
        ("plain words", len("plainwords")),
        # 未登记的命令只剔命令名，参数里的正文照数（`\\textbf{Important}` 是正文）。
        ("\\textbf{Important}", len("Important")),
    ],
)
def test_d8_2_prose_letters_counts_only_real_text(text, expected):
    assert prose_letters(text) == expected


def test_d8_2_prose_letters_handles_an_unbalanced_argument():
    """参数的右花括号根本没出现：不能再把剩下的命令名当正文数。"""
    assert prose_letters("\\label{neverClosed") == 0
