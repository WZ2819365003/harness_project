"""W3 · 版心几何：从编译 PDF 实测（`docx_kit.geometry`）、换算成 Word 参数、单元级的 ieee_layout 规则。"""
from __future__ import annotations

import shutil
import subprocess

import docx
import pytest

from docx_kit.geometry import (
    IEEETRAN_NOMINAL,
    MeasureError,
    WORD_DESCENT_EM,
    measure_pdf,
    word_params,
)
from docx_kit.ieee_layout import apply_ieee_layout, read_layout
from test_w3_helpers import W, body_paragraphs, sections, style_of, text_of


def _w(tag):
    return f"{{{W}}}{tag}"


def test_measure_compiled_fixture(w2_project):
    g = measure_pdf(w2_project / "build" / "paper.pdf")
    assert g["measured"] is True and g["pages"] == 1 and g["columns"] == 2
    assert g["margin_left_in"] == pytest.approx(0.680, abs=0.005)
    assert g["margin_right_in"] == pytest.approx(0.680, abs=0.005)
    assert g["column_width_in"] == pytest.approx(3.487, abs=0.005)
    assert g["column_gap_in"] == pytest.approx(0.166, abs=0.005)
    assert g["line_pitch_pt"] == pytest.approx(11.955, abs=0.05)
    assert g["title"]["font_pt"] == pytest.approx(23.9, abs=0.2) and g["title"]["lines"] == 2
    assert g["author"]["font_pt"] == pytest.approx(11, abs=0.1)
    # 夹具只有 1 页：上下界量不准 → word_params 用标称值；[!t] 浮动图压在摘要上面 → 摘要位置不代表标题区间距
    assert g["vertical_measured"] is False
    assert g["abstract"]["first_in_column"] is False
    assert g["per_page"][0]["columns"] == 2


def test_word_params_from_nominal_geometry():
    P = word_params(IEEETRAN_NOMINAL)
    assert (P["page_w"], P["page_h"]) == (12240, 15840)
    assert P["margin_left"] == P["margin_right"] == round(0.680 * 1440)
    assert P["col_gap"] == round(0.166 * 1440)
    assert P["col_w"] == (12240 - 2 * P["margin_left"] - P["col_gap"]) // 2
    assert P["col_w"] / 1440 == pytest.approx(3.487, abs=0.01)
    # 上边距：Word 第一行基线 = 行框顶 + (行距 − 0.24 em) = LaTeX 第一条基线
    top_pt = P["margin_top"] / 20
    first_bl = top_pt + IEEETRAN_NOMINAL["line_pitch_pt"] - WORD_DESCENT_EM * 10
    assert first_bl == pytest.approx(IEEETRAN_NOMINAL["first_baseline_pt"], abs=0.1)
    assert P["line"] == round(IEEETRAN_NOMINAL["line_pitch_pt"] * 20)
    assert P["header_half_points"] == 14 and P["title_half_points"] == 48 and P["author_half_points"] == 22


def test_measure_refuses_single_column_pdf(tmp_path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig = plt.figure(figsize=(8.5, 11))
    for i in range(40):
        fig.text(0.1, 0.9 - i * 0.02, "A single column of body text that spans the whole page width " * 1,
                 fontsize=10, family="serif")
    pdf = tmp_path / "one.pdf"
    fig.savefig(pdf)
    plt.close(fig)
    with pytest.raises(MeasureError):
        measure_pdf(pdf)
    g = measure_pdf(pdf, require_two_column=False)
    assert g["columns"] == 1 and g["per_page"][0]["columns"] == 1


# ——————————————————————————— ieee_layout 单元（pandoc 真跑一小段 flat.tex）———————————————————————————
# flat.tex 里的跨栏表：flatten 已把 table* 换成 table，跨栏信息在 harness-wide 标记上

_FLAT = r"""\documentclass{article}
\begin{document}
\title{T}
\author{A}
\maketitle
\label{harness-abstract}\textbf{\textit{Abstract}}---Short abstract.
\par
\section{I.~Intro}
\label{P_a}Body text of the first paragraph.

\par\label{harness-wide-begin-1}\par
\begin{table}
\caption{TABLE~I.~A Wide Table}
\begin{tabular}{ll}
\hline
A & B \\
\hline
1 & 2 \\
\hline
\end{tabular}
\end{table}
\par\label{harness-wide-end-1}\par

\label{P_b}After the wide table.
\end{document}
"""


@pytest.fixture
def small_docx(tmp_path):
    from docx_kit import record as R

    src = tmp_path / "flat.tex"
    src.write_text(_FLAT, encoding="utf-8")
    out = tmp_path / "pandoc.docx"
    pandoc = shutil.which("pandoc")
    assert pandoc, "pandoc 必须可用"
    subprocess.run([pandoc, str(src), "-f", "latex+raw_tex", "-t", "docx", "--reference-doc", str(R.reference_docx()),
                    "--lua-filter", str(R.lua_filter()), "-M", "harness-layout=ieee", "-o", str(out)],
                   check=True, capture_output=True, timeout=120)
    return out


def test_wide_table_section_and_width(small_docx, tmp_path):
    dst = tmp_path / "ieee.docx"
    rep = apply_ieee_layout(small_docx, dst, IEEETRAN_NOMINAL)
    assert rep["wide_floats"] == 1 and rep["sections"] == 4
    d = docx.Document(str(dst))
    secs = sections(d)
    assert [s["cols"] for s in secs] == [1, 2, 1, 2]
    assert "<table>" in secs[2]["styles"]
    P = word_params(IEEETRAN_NOMINAL)
    (tbl,) = d.element.body.iter(_w("tbl"))
    assert int(tbl.find(f"{_w('tblPr')}/{_w('tblW')}").get(_w("w"))) <= P["text_w"]
    names = [b.get(_w("name")) for b in d.element.body.iter(_w("bookmarkStart"))]
    assert "P_a" in names and "P_b" in names
    assert not [n for n in names if n.startswith("harness-wide")]
    lv = read_layout(dst)
    assert lv.body_section().cols == 2 and "Abstract" in lv.body_section().styles


def test_layout_keeps_text(small_docx, tmp_path):
    """版式后处理不改文字；唯一例外是表题：「TABLE I.␣标题」→「TABLE I」+ 换行 + 标题（IEEEtran 的表题就是这样）。"""
    from docx_kit.docx_read import read_docx

    before = [b.text for b in read_docx(small_docx).blocks if b.kind == "p" and b.text.strip()]
    dst = tmp_path / "ieee.docx"
    apply_ieee_layout(small_docx, dst, IEEETRAN_NOMINAL)
    after = [b.text for b in read_docx(dst).blocks if b.kind == "p" and b.text.strip()]
    assert after == [t.replace("TABLE\u00a0I.\u00a0", "TABLE\u00a0I ") for t in before]


def test_table_caption_marked_keep_with_next(small_docx, tmp_path):
    dst = tmp_path / "ieee.docx"
    apply_ieee_layout(small_docx, dst, IEEETRAN_NOMINAL)
    d = docx.Document(str(dst))
    caps = [p for p in body_paragraphs(d) if style_of(p) == "TableCaption"]
    assert len(caps) == 1 and text_of(caps[0]).startswith("TABLE I")


_FLAT_EQ = r"""\documentclass{article}
\begin{document}
\label{harness-abstract}\textbf{\textit{Abstract}}---Short abstract.
\par
\label{P_a}Short and long relations:
\begin{equation}
a = b + c \qquad (1)\end{equation}
and
\begin{equation}
q = \sum_{k=1}^{7} r_{k}\,\ell_{k},\qquad d = \log\frac{q}{b},\qquad \log\tilde{b} = \log b + \omega\left(d - \bar{d}\right)
+ \alpha\beta\gamma\delta\epsilon\zeta\eta\theta \qquad (2)\end{equation}
\end{document}
"""


def _pandoc(tmp_path, text, name="eq"):
    from docx_kit import record as R

    src = tmp_path / f"{name}.tex"
    src.write_text(text, encoding="utf-8")
    out = tmp_path / f"{name}.docx"
    subprocess.run([shutil.which("pandoc"), str(src), "-f", "latex+raw_tex", "-t", "docx", "--reference-doc",
                    str(R.reference_docx()), "--lua-filter", str(R.lua_filter()), "-M", "harness-layout=ieee",
                    "-o", str(out)], check=True, capture_output=True, timeout=120)
    return out


def test_wide_equation_split_into_rows_of_native_array(tmp_path):
    """放不下一行的式子：原生编号数组里断成多行（逗号 + \\qquad 处；某段仍太宽再在 + 前断），式号挂最后一行。"""
    from docx_kit.ieee_layout import math_width_pt, read_layout

    dst = tmp_path / "ieee.docx"
    rep = apply_ieee_layout(_pandoc(tmp_path, _FLAT_EQ), dst, IEEETRAN_NOMINAL)
    assert rep["display_equations"] == 2 and rep["display_equations_split"] == 1
    assert rep["equation_numbers"] == ["(1)", "(2)"] and rep["display_equations_overflow"] == []
    d = docx.Document(str(dst))
    M_ = "http://schemas.openxmlformats.org/officeDocument/2006/math"
    short, wide = [p for p in d.element.body.iter(_w("p")) if style_of(p) == "DisplayEquation"]
    s_rows = short.findall(f".//{{{M_}}}eqArr/{{{M_}}}e")
    w_rows = wide.findall(f".//{{{M_}}}eqArr/{{{M_}}}e")
    assert len(s_rows) == 1 and len(w_rows) >= 2
    limit = word_params(IEEETRAN_NOMINAL)["col_w"] / 20
    assert all(math_width_pt(e) < limit for e in w_rows)
    tails = ["".join(text_of(k) for k in list(e)[-2:]) for e in w_rows]
    assert tails[-1] == "#(2)" and not any(t.startswith("#") for t in tails[:-1])
    lv = read_layout(dst)
    assert [e.problems for e in lv.equations] == [[], []]
    assert lv.equation_numbers == ["(1)", "(2)"]
