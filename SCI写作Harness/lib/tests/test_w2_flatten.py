"""W2 · `docx_kit.flatten`：main.tex → pandoc 友好的单文件（不跑 pandoc；夹具已由 tectonic 编好 build/main.bbl）。"""
from __future__ import annotations

import json
import re

import pytest

from docx_kit import flatten as FL
from docx_kit.flatten import FlattenError, bookmark_name, flatten


def _sec(root, name):
    return root / "paper" / "sections" / f"{name}.tex"


def _append(root, name, text):
    p = _sec(root, name)
    p.write_text(p.read_text(encoding="utf-8") + text, encoding="utf-8")


def _line_of(path, needle):
    for i, line in enumerate(path.read_text(encoding="utf-8").split("\n"), start=1):
        if needle in line:
            return i
    raise AssertionError(needle)


# ——————————————————————————— 正例 ———————————————————————————

def test_values_rendered_with_the_existing_renderers(w2_project, monkeypatch):
    """`\\EV` / `\\MF` 的值必须出自 evidence_kit.tex.render_tex 与 render_method_facts_tex（不另写格式化）。"""
    import scripts.build_method_facts_tex as MFT

    calls = {"ev": 0, "mf": 0}
    orig_ev, orig_mf = FL.render_tex, MFT.render_method_facts_tex

    def spy_ev(doc):
        calls["ev"] += 1
        return orig_ev(doc)

    def spy_mf(doc, raw):
        calls["mf"] += 1
        return orig_mf(doc, raw)

    monkeypatch.setattr(FL, "render_tex", spy_ev)
    monkeypatch.setattr(MFT, "render_method_facts_tex", spy_mf)
    r = flatten(w2_project)
    assert calls == {"ev": 1, "mf": 1}
    # 与编进 PDF 的 paper/evidence.tex 逐字同一个宏正文
    ev_tex = (w2_project / "paper" / "evidence.tex").read_text(encoding="utf-8")
    assert "EV@td.demo.mape@default\\endcsname{8.83}" in ev_tex
    assert "error of\n8.83 on a synthetic series" in r.text
    assert "measures~{[}2{]}, is 8.83." in r.text
    assert "window of 28 days" in r.text
    assert "\\EV" not in r.text and "\\MF" not in r.text
    vals = {p.paragraph_id: p.values for p in r.paragraphs}
    assert vals["abs.p1"] == [{"macro": "EV", "key": "td.demo.mape", "view": "default", "tex": "8.83", "text": "8.83"}]
    assert vals["intro.p2"][0]["macro"] == "MF" and vals["intro.p2"][0]["text"] == "28"


def test_ledger_is_the_source_not_a_copy(w2_project):
    """值从台账现渲染：改台账（不重建 evidence.tex）→ flat 跟着变。"""
    p = w2_project / "evidence" / "ledger.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    doc["entries"][0]["exact_value"] = "7.251"
    p.write_text(json.dumps(doc), encoding="utf-8")
    r = flatten(w2_project)
    assert "is 7.25." in r.text and "8.83" not in r.text


def test_cites_numbered_in_bbl_order(w2_project):
    r = flatten(w2_project)
    assert r.citations == {"hong2016probabilistic": 1, "hyndman2006another": 2}
    assert "recent practice~{[}1{]}." in r.text
    assert "accuracy measures~{[}1{]}, {[}2{]}." in r.text      # \cite{hyndman…,hong…} 按编号排序
    assert [e.key for e in r.references] == ["hong2016probabilistic", "hyndman2006another"]
    assert "\\section*{References}\\label{harness-references}" in r.text
    assert "{[}2{]}~R.~J. Hyndman and A.~B. Koehler, ``Another look" in r.text
    assert "\\cite" not in r.text and "\\bibliography" not in r.text


def test_paragraph_anchors_are_labels_at_paragraph_start(w2_project):
    r = flatten(w2_project)
    assert [p.paragraph_id for p in r.paragraphs] == ["abs.p1", "intro.p1", "intro.p2", "exp.p1"]
    assert "\\label{P_intro_p1}Short-term load forecasting" in r.text
    assert "\\label{P_exp_p1}Fig.~\\hyperref[fig:demo]{1} shows" in r.text
    assert "@P" not in r.text and "@A" not in r.text             # 标记注释去掉
    assert "NOT FOR SUBMISSION" not in r.text                     # review 水印钩子不进 Word


def test_bookmark_name_rules():
    assert bookmark_name("exp.p1") == "P_exp_p1"
    assert bookmark_name("rw-2.a") == "P_rw_2_a"
    long = bookmark_name("section." + "x" * 60)
    assert len(long) == 40 and re.fullmatch(r"P_[A-Za-z0-9_]+", long)
    assert long != bookmark_name("section." + "x" * 61)


def test_duplicate_bookmark_names_are_errors(w2_project):
    _append(w2_project, "experiments", "\n% @P exp_p1\nAnother paragraph that collides with exp.p1 once dots become underscores.\n")
    with pytest.raises(FlattenError, match="书签名同为 P_exp_p1"):
        flatten(w2_project)


def test_ieee_numbering_refs_and_equations(w2_project):
    r = flatten(w2_project)
    assert "\\section{I.~Introduction}" in r.text and "\\section{II.~Experiments}" in r.text
    assert "Section~\\hyperref[sec:exp]{II} reports it through\n(1)," in r.text
    assert " \\qquad (1)\\end{equation}" in r.text
    assert "\\label{eq:mape}" not in r.text                       # 数学里的 \label 删掉
    assert "\\caption{Fig.~1.~Synthetic demonstration series" in r.text
    assert r.labels == {"sec:intro": "I", "eq:mape": "1", "sec:exp": "II", "fig:demo": "1"}
    assert r.display_equations == 1


def test_graphics_pdf_mapped_to_png(w2_project):
    r = flatten(w2_project)
    assert "\\includegraphics[width=3.15in]{fig_demo.png}" in r.text
    (fig,) = r.figures
    assert fig.source == "figures/out/fig_demo.pdf" and fig.rasterize is True


def test_front_matter_and_ieee_commands(w2_project):
    p = _sec(w2_project, "introduction")
    p.write_text(p.read_text(encoding="utf-8").replace(
        "Short-term load forecasting", "\\IEEEPARstart{S}{hort}-term load forecasting"), encoding="utf-8")
    r = flatten(w2_project)
    assert "\\label{P_abs_p1}\\label{harness-abstract}\\textbf{\\textit{Abstract}}---This fixture" in r.text
    assert "\\label{harness-indexterms}\\textbf{\\textit{Index Terms}}---" in r.text
    assert "IEEEkeywords" not in r.text and "\\begin{abstract}" not in r.text
    # W3：\IEEEPARstart 的首词带首字下沉标记（IEEE 版式做下沉首字母；单栏由 harness.lua 去掉）
    assert ("\\label{P_intro_p1}\\label{harness-dropcap-1}Short\\label{harness-dropcap-1-end}-term load" in r.text
            and "IEEEPARstart" not in r.text)


# ——————————————————————————— 反例：不静默丢 ———————————————————————————

def test_unknown_command_is_listed_with_location(w2_project):
    _append(w2_project, "introduction", "\n% @P intro.p3\nA custom \\foobar{macro} and \\myop here.\n")
    line = _line_of(_sec(w2_project, "introduction"), "\\foobar")
    with pytest.raises(FlattenError) as ei:
        flatten(w2_project)
    msg = "\n".join(ei.value.problems)
    assert f"paper/sections/introduction.tex:{line}: 命令 \\foobar 不认得" in msg
    assert "命令 \\myop 不认得" in msg


def test_unknown_environment_and_newcommand_are_errors(w2_project):
    _append(w2_project, "experiments", "\n\\newcommand{\\R}{x}\n\\begin{theorem}Bla.\\end{theorem}\n")
    with pytest.raises(FlattenError) as ei:
        flatten(w2_project)
    msg = "\n".join(ei.value.problems)
    assert "环境 {theorem} 不认得" in msg and "命令 \\newcommand 不认得" in msg


def test_preamble_custom_definitions_are_errors(w2_project):
    main = w2_project / "paper" / "main.tex"
    main.write_text(main.read_text(encoding="utf-8").replace(
        "\\begin{document}", "\\newcommand{\\RR}{\\mathbb{R}}\n\\begin{document}"), encoding="utf-8")
    with pytest.raises(FlattenError, match="序言里有认不得的内容"):
        flatten(w2_project)


def test_cite_key_missing_from_bbl_is_error(w2_project):
    _append(w2_project, "experiments", "\nSee also~\\cite{nobody2099}.\n")
    with pytest.raises(FlattenError, match="nobody2099 不在 build/main.bbl 里.*compile_paper"):
        flatten(w2_project)


def test_unknown_evidence_key_is_error(w2_project):
    _append(w2_project, "experiments", "\nIt is \\EV{td.no.such} and \\MF{td.nothing}.\n")
    with pytest.raises(FlattenError) as ei:
        flatten(w2_project)
    msg = "\n".join(ei.value.problems)
    assert "\\EV{td.no.such} 在台账渲染结果里没有" in msg and "\\MF{td.nothing} 在方法事实表渲染结果里没有" in msg


def test_missing_bbl_is_error(w2_project):
    (w2_project / "build" / "main.bbl").unlink()
    with pytest.raises(FlattenError, match="compile_paper"):
        flatten(w2_project)


def test_undefined_ref_becomes_marker_and_warning(w2_project):
    _append(w2_project, "experiments", "\nAs in Section~\\ref{sec:nowhere}.\n")
    r = flatten(w2_project)
    assert "Section~??." in r.text
    assert any("sec:nowhere" in w for w in r.warnings)


def test_dotless_i_accents_normalized(w2_project):
    """`\\'{\\i}` 交给 pandoc 会成「ı + 组合重音符」（Word 里搜不到 í）→ 展平时改写成 `\\'{i}`。"""
    _append(w2_project, "experiments", "\nBergmeir and Ben\\'{\\i}tez, and na\\\"\\i ve readers.\n")
    r = flatten(w2_project)
    assert "Ben\\'{i}tez" in r.text and "na\\\"{i}ve" in r.text and "\\i" not in r.text.split("Bergmeir", 1)[1][:60]
