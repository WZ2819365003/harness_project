"""2E · `tex_kit/bib.py` 纯函数：摘要规范化、出版物名同一性、代理名识别、断句、回填、定位表、确认文件。"""
from __future__ import annotations

import pytest

from tex_kit import bib as B


def entry(**fields) -> B.BibEntry:
    etype = fields.pop("_type", "article")
    return B.BibEntry(key=fields.pop("_key", "k"), type=etype, fields=fields, line=1)


BASE = dict(author="Hyndman, Rob J. and Koehler, Anne B.", title="Another look at measures of forecast accuracy",
            journal="International Journal of Forecasting", year="2006", doi="10.1016/j.ijforecast.2006.03.001",
            pages="679--688")


# —— entry_digest ——

@pytest.mark.parametrize("variant", [
    dict(title="{Another} look at measures of forecast accuracy"),        # 花括号
    dict(title="Another  look at measures of\n forecast accuracy."),      # 空白与标点
    dict(author="Rob J. Hyndman and Anne B. Koehler"),                   # First Last 写法
    dict(doi="https://doi.org/10.1016/J.IJFORECAST.2006.03.001"),        # DOI 前缀与大小写
    dict(pages="679-688", volume="22"),                                   # 非身份字段
])
def test_entry_digest_ignores_formatting(variant):
    assert B.entry_digest(entry(**{**BASE, **variant})) == B.entry_digest(entry(**BASE))


@pytest.mark.parametrize("variant", [
    dict(title="Another look at measures of forecasting accuracy"),
    dict(author="Hyndman, Rob J. and Athanasopoulos, George"),
    dict(year="2007"),
    dict(journal="Journal of Forecasting"),
    dict(doi="10.1016/j.ijforecast.2006.03.002"),
])
def test_entry_digest_changes_on_identity_fields(variant):
    assert B.entry_digest(entry(**{**BASE, **variant})) != B.entry_digest(entry(**BASE))


def test_accents_and_latex_accents_normalize_equal():
    a = entry(author="Bergmeir, Christoph and Ben{\\'\\i}tez, Jos{\\'e} M.", title="On the use", journal="Inf. Sci.",
              year="2012")
    b = entry(author="Bergmeir, Christoph and Benítez, José M.", title="On the use", journal="Inf. Sci.", year="2012")
    c = entry(author="Bergmeir, Christoph and Benitez, Jose M.", title="On the use", journal="Inf. Sci.", year="2012")
    assert B.entry_digest(a) == B.entry_digest(b) == B.entry_digest(c)


def test_corporate_author_is_one_family_name():
    e = entry(_type="techreport", author="{China Southern Power Grid}", title="x", institution="y", year="2026")
    assert B.author_families(e) == ["china southern power grid"]


# —— 出版物名同一性（§7E-13）——

@pytest.mark.parametrize("mine,theirs,expect", [
    ("Int. J. Forecast.", "International Journal of Forecasting", True),
    ("IEEE Trans. Power Syst.", "IEEE Transactions on Power Systems", True),
    ("IEEE Trans. Ind. Inform.", "IEEE Transactions on Industrial Informatics", True),
    ("International Journal of Forecasting", "INTERNATIONAL JOURNAL OF FORECASTING", True),
    ("Journal of Forecasting", "International Journal of Forecasting", False),
    ("IEEE Trans. Power Syst.", "IEEE Transactions on Power Delivery", False),
    ("Computer Science & Education", "Computer Science &amp; Education", True),
])
def test_container_identity(mine, theirs, expect):
    assert B.container_identity(mine, [theirs]) is expect


def test_container_identity_unknown_when_missing():
    assert B.container_identity(None, ["X"]) is None
    assert B.container_identity("X", []) is None


# —— 代理名（W1 起只用于如实记录 by_agent，不再拒绝）——

@pytest.mark.parametrize("name", ["Claude", "opus", "OPUS5", "Claude Opus 5", "codex", "GPT-5.5", "AI助手",
                                  "agent", "Bot", "ai", "", "   "])
def test_agent_names_detected(name):
    assert B.is_agent_name(name)


@pytest.mark.parametrize("name", ["张明", "Aidan Smith", "Kai Li", "Robert Botham", "Abbot"])
def test_human_names_accepted(name):
    assert not B.is_agent_name(name)


# —— 断句与候选 ——

def test_sentence_split_respects_abbreviations():
    text = ("Ke et al. \\cite{ke2017} proposed LightGBM, see Fig. 3 and Eq. 2 for details. "
            "R. J. Hyndman compared measures.\n\nA new paragraph.")
    masked, _ = B.mask_comments(text)
    sents = [masked[a:b] for a, b in B.split_sentences(masked)]
    assert sents == ["Ke et al. \\cite{ke2017} proposed LightGBM, see Fig. 3 and Eq. 2 for details.",
                     "R. J. Hyndman compared measures.", "A new paragraph."]


def test_comparative_terms_ignore_cite_keys_and_commands():
    assert B.comparative_terms("Results are reported in \\cite{onlyone,first2020}.") == []
    assert B.comparative_terms("Our model outperforms \\cite{a} and is better  than \\cite{b}.") == \
        ["outperforms", "better than"]


def test_collect_cite_keys_skips_comments_and_parses_options():
    text = "A \\citep[see][p.~3]{a, b} and \\citet*{c}.% \\cite{commented}\n\\nocite{d}"
    assert [(r.key, r.line) for r in B.collect_cite_keys(text)] == [("a", 1), ("b", 1), ("c", 1), ("d", 2)]


def test_marker_in_trailing_comment_attaches_to_preceding_sentence():
    text = "One claim \\cite{x} is fine. Second \\cite{y} outperforms all. % [bib:y p.2 §1]\n"
    cands = B.extract_candidates(text, file="f.tex", section="s")
    assert [(c.cite_keys, c.marked, c.bib_markers) for c in cands] == \
        [(["y"], True, [{"key": "y", "location": "p.2 §1"}])]


def test_claim_digest_ignores_markers_comments_and_whitespace():
    a = B.claim_digest("LightGBM \\cite{ke2017} outperforms   earlier ones. % [bib:ke2017 p.3 §3]")
    b = B.claim_digest("LightGBM \\cite{ke2017} outperforms earlier ones.")
    assert a == b


# —— 回填（不改其他字节）——

BIB = """% head comment
@article{a,
    author = {X, Y},
    title = {T},
    journal = {J},
    year = 2001
}
@misc{b, title={U}, howpublished={H}, year={2002}, note={n}}
"""


def test_insert_field_only_adds_one_line():
    bf = B.parse_bib_text(BIB)
    new = B.insert_field(BIB, bf.by_key["a"], "doi", "10.1234/abc")
    assert new.replace("\n    doi = {10.1234/abc},", "", 1) == BIB
    new2 = B.insert_field(BIB, bf.by_key["b"], "doi", "10.1234/xyz")
    assert B.parse_bib_text(new2).by_key["b"].get("doi") == "10.1234/xyz"
    assert new2.replace("\n  doi = {10.1234/xyz},", "", 1) == BIB


def test_insert_field_refuses_to_overwrite():
    text = BIB.replace("year = 2001", "year = 2001,\n    doi = {10.1/old}")
    bf = B.parse_bib_text(text)
    with pytest.raises(B.BibEditError):
        B.insert_field(text, bf.by_key["a"], "doi", "10.1/new")


def test_parse_bib_separates_duplicates_from_parse_errors():
    bf = B.parse_bib_text(BIB + "@article{a, title={dup}}\n@article{broken, title = {unclosed\n")
    assert [p.kind for p in bf.problems] == ["duplicate", "parse_error"]
    assert bf.duplicates[0].key == "a"


def test_required_fields_by_type():
    assert B.missing_required(entry(_type="article", title="t", year="1")) == ["author", "journal"]
    assert B.missing_required(entry(_type="techreport", title="t", year="1", howpublished="h")) == ["url|note"]


# —— 定位表与确认文件 ——

def test_parse_positioning_skips_header_and_separator():
    text = "# t\n\n| a | b | 依据 |\n|---|:---:|---|\n| x | y | [bib:k p.1 §2] |\n| z | w |  |\n"
    rows = B.parse_positioning(text)
    assert [(r.line, [m.key for m in r.markers]) for r in rows] == [(5, ["k"]), (6, [])]
    assert rows[0].claim_text == "x | y"


def test_parse_confirmation_requires_person_date_material_and_locations():
    conf = B.parse_confirmation("姓名：李雷\n日期: 2026-09-01\n材料: m.pdf\n论断: x\n定位: p.3 §2\n论断: y\n")
    assert conf.person == "李雷" and conf.material == "m.pdf"
    assert [c.text for c in conf.claims] == ["x"]
    assert any("缺「定位」" in e for e in conf.errors)
    bad = B.parse_confirmation("日期: 2099-01-01\n")
    assert any("缺「姓名」" in e for e in bad.errors) and any("未来" in e for e in bad.errors) \
        and any("缺「材料」" in e for e in bad.errors)
