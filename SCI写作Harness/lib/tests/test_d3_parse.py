"""`lib/tex_kit/parse.py`：注释标记、豁免区、裸数字、段落分组（计划 §3.7）。

单元层面钉死解析口径——`check_numbers` 与 `build_claim_index` 都只读这一份解析结果，
解析错了两个脚本会一起错，而且错得一致（看上去还很像对的）。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tex_kit.parse import NUMBER_RE, mask_comments, parse_tex, parse_tex_file, sentence_at

FIXTURES = Path(__file__).resolve().parent / "fixtures"


# ——————————————————— 注释与标记 ———————————————————

def test_comment_is_stripped_but_markers_are_kept():
    parsed = parse_tex("% @P p1\n% @A a1\n% 随口写的说明 12345\nplain text\n")
    assert [(m.kind, m.id, m.line) for m in parsed.markers] == [("P", "p1", 1), ("A", "a1", 2)]
    assert parsed.numbers == []          # 注释里的 12345 不是正文数字


def test_escaped_percent_is_not_a_comment():
    """`\\%` 是百分号，不是注释起点——把它当注释会把半行正文吞掉（连同里面的裸数字）。"""
    parsed = parse_tex("% @P p1\nThe rate is 5\\% of the total.\n")
    assert [n.text for n in parsed.numbers] == ["5"]
    assert parsed.numbers[0].line == 2


def test_mask_keeps_offsets_aligned():
    text = "abc % comment\nxyz\n"
    masked, comments = mask_comments(text)
    assert len(masked) == len(text)
    assert masked.startswith("abc ") and masked[4:13].strip() == ""
    assert comments == [(1, " comment")]


@pytest.mark.parametrize("comment", [
    "% @keys syn.rows",
    "% allowed syn.rows, syn.mape.pp",
    "% @authorize syn.rows",
    "%   @allowed  syn.rows",
])
def test_inline_authorization_attempts_are_recorded(comment):
    parsed = parse_tex(f"% @P p1\n{comment}\ntext\n")
    assert [a.line for a in parsed.inline_authorizations] == [2]


def test_ordinary_comment_is_not_an_authorization_attempt():
    parsed = parse_tex("% @P p1\n% 这段还没写完，等图出来再补\ntext\n")
    assert parsed.inline_authorizations == []


# ——————————————————— 豁免区 ———————————————————

def test_ev_macros_are_parsed_with_view_and_position():
    parsed = parse_tex("% @P p1\nfrom \\EV{a.b} to \\EV[percent_1]{c.d} (\\EVd{e.f})\n")
    refs = parsed.ev_refs
    assert [(r.key, r.view, r.macro) for r in refs] == [
        ("a.b", "default", "EV"),
        ("c.d", "percent_1", "EV"),
        ("e.f", "delta", "EVd"),
    ]
    assert {r.line for r in refs} == {2}
    assert parsed.numbers == []          # 视图名里的 1 不是正文数字


@pytest.mark.parametrize("line", [
    r"see \ref{fig:x} and \cite{a2024}",
    r"\begin{tabular}{cc}",
    r"\includegraphics[width=3.5in]{f.pdf}",
    r"\label{tab:3}",
    r"\eqref{eq:12}",
    r"\section*{Experiment 2}",
])
def test_exempt_zones_do_not_produce_naked_numbers(line):
    """用例 3-9：引用/题注/图形参数里的数字不是结果数字。"""
    parsed = parse_tex(f"% @P p1\n{line}\n")
    assert parsed.numbers == [], [n.text for n in parsed.numbers]


def test_math_mode_is_not_exempt():
    """数学模式**不豁免**：把结果数字塞进公式一样是手敲数字。"""
    parsed = parse_tex("% @P p1\nthe error is $0.0242$ and \\[ 3.14 \\]\n")
    assert [n.text for n in parsed.numbers] == ["0.0242", "3.14"]


def test_macro_names_and_identifiers_are_not_numbers():
    parsed = parse_tex("% @P p1\n\\hline x_2 decimal_4 \\alpha1\n")
    assert parsed.numbers == []


@pytest.mark.parametrize("token", ["12", "-0.5", "+3", "1,024", "95%"])
def test_number_regex_shapes(token):
    assert NUMBER_RE.fullmatch(token), token


# ——————————————————— 段落分组 ———————————————————

def test_paragraphs_group_by_p_marker():
    text = (
        "% @P p1\n"
        "% @A a1\n"
        "first \\EV{k1}\n"
        "% @P p2\n"
        "second 42 \\EV{k2}\n"
    )
    parsed = parse_tex(text, file="s.tex")
    assert [p.paragraph_id for p in parsed.paragraphs] == ["p1", "p2"]
    p1, p2 = parsed.paragraphs
    assert p1.assertion_ids == ["a1"] and [r.key for r in p1.ev_refs] == ["k1"]
    assert p2.assertion_ids == [] and [r.key for r in p2.ev_refs] == ["k2"]
    assert [n.text for n in p2.numbers] == ["42"]


def test_content_before_the_first_marker_is_its_own_paragraph():
    """段前区不免检：没有 `% @P` 的正文照样要报裸数字与未授权键。"""
    parsed = parse_tex("stray 7 \\EV{k}\n% @P p1\ntext\n")
    head = parsed.paragraphs[0]
    assert head.paragraph_id is None and head.is_preamble
    assert [n.text for n in head.numbers] == ["7"]
    assert [r.key for r in head.ev_refs] == ["k"]


def test_clean_file_has_no_preamble_paragraph():
    parsed = parse_tex("% 一句说明\n% @P p1\ntext\n")
    assert [p.paragraph_id for p in parsed.paragraphs] == ["p1"]


# ——————————————————— 句子（方向词用）———————————————————

def test_sentence_at_finds_the_enclosing_sentence():
    text = "First one. Second has the number here. Third one."
    assert sentence_at(text, text.index("number")) == "Second has the number here."


def test_sentence_does_not_break_on_decimal_points():
    text = "The value 0.0242 is small. Next."
    assert sentence_at(text, text.index("0.0242")) == "The value 0.0242 is small."


# ——————————————————— 合成夹具的合法片段 ———————————————————

def test_synthetic_legal_snippet_shape():
    parsed = parse_tex_file(
        FIXTURES / "synthetic" / "paper" / "sections" / "experiments.tex",
        file="paper/sections/experiments.tex",
    )
    assert [p.paragraph_id for p in parsed.paragraphs] == ["exp.p1"]
    para = parsed.paragraphs[0]
    assert para.assertion_ids == ["a1"]
    assert [r.key for r in para.ev_refs] == [
        "syn.mape.baseline", "syn.mape.current", "syn.mape.delta", "syn.mape.pp",
    ]
    assert para.numbers == []            # 合法片段里一个裸数字都没有
    assert parsed.inline_authorizations == []
