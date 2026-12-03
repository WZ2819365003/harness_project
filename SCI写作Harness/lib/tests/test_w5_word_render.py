"""W5 · `render_docx.py`：**只凭一份手写 md + 样式参数文件出合格 Word**（不依赖 LaTeX、不在任何项目里）。"""
from __future__ import annotations

import docx
import pytest

from d2_helpers import run_script
from docx_kit import word_style as WS
from docx_kit.docx_read import read_docx
from docx_kit.ieee_layout import read_layout
from test_w5_helpers import HAND_MD, M, W, WP, style_copy, write_hand_md


def _w(tag):
    return f"{{{W}}}{tag}"


def _render(md, out, *extra):
    return run_script("render_docx", ["--md", str(md), "--out", str(out), *extra])


def rules(res):
    return [f["rule"] for f in res["findings"]]


@pytest.fixture
def hand(tmp_path, monkeypatch):
    monkeypatch.delenv("SCI_PROJECT", raising=False)       # 不需要项目
    return write_hand_md(tmp_path / "md")


def test_hand_written_md_renders_a_clean_ieee_docx(hand, tmp_path):
    out = tmp_path / "paper.docx"
    code, res = _render(hand, out)
    assert code == 0, res
    assert res["findings"] == []
    d = docx.Document(str(out))
    lv = read_layout(out)
    assert [s.cols for s in lv.sections] == [1, 2]
    assert lv.sections[0].styles == ["Title", "Author"] and lv.sections[1].styles[0] == "Abstract"
    # Word 原生带编号陈列公式：md 的 {#eq:1} 与 \tag{2}/\tag{3}
    assert lv.equation_numbers == ["(1)", "(2)", "(3)"] and not [e.problems for e in lv.equations if e.problems]
    view = read_docx(out)
    (abs_,) = view.styled("Abstract")
    assert abs_.text.startswith("Abstract—This manuscript")          # 标签由样式文件加回
    (kw,) = view.styled("Index Terms")
    assert kw.text == "Index Terms—Markdown, Word, style parameters"
    refs = view.styled("Bibliography")
    assert [r.text.split("\t")[1] for r in refs] == ["[1]", "[2]"]          # 编号列表 → [n] 悬挂缩进
    assert "synthetic paragraph [1], [2]." in view.text
    assert {"P_abs_p1", "P_intro_p1", "P_intro_p2"} <= view.bookmarks
    # 首字下沉、三线表的表题、图宽 = 0.9 栏（md 写 3.15 in，以 3.5 in 栏宽为基准）
    assert any(p.find(f"{_w('pPr')}/{_w('framePr')}") is not None for p in d.element.body.iter(_w("p")))
    cap = [b.text for b in view.styled("Table Caption")]
    assert cap and cap[0].startswith("TABLE I")
    P = read_layout(out).sections[1]
    col_emu = P.column_width / 1440 * 914400
    (ext,) = list(d.element.body.iter(f"{{{WP}}}extent"))
    assert int(ext.get("cx")) == pytest.approx(0.9 * col_emu, rel=0.01)
    assert view.images == 1 and view.tables == 1


def test_same_md_single_column_style(hand, tmp_path):
    out = tmp_path / "single.docx"
    code, res = _render(hand, out, "--style", str(WS.SINGLE_STYLE))
    assert code == 0, res
    lv = read_layout(out)
    assert [s.cols for s in lv.sections] == [1]
    d = docx.Document(str(out))
    mps = d.element.body.findall(f".//{{{M}}}oMathPara")
    texts = ["".join(t.text or "" for t in mp.iter(f"{{{M}}}t")) for mp in mps]
    assert texts[0].endswith("(1)") and "#" not in "".join(texts)          # 单栏：式号写在公式末尾
    refs = read_docx(out).styled("Bibliography")
    assert refs[0].text.startswith("[1]\u00a0T. Hong")                  # 标签后一个不断行空格；正文照 md 原样


def test_residual_tex_in_md_is_blocked(hand, tmp_path):
    hand.write_text(HAND_MD.replace("purely illustrative.", "purely \\mysterymacro{illustrative}."), encoding="utf-8")
    code, res = _render(hand, tmp_path / "x.docx")
    assert code == 2 and "docx_unresolved_command" in rules(res)


def test_missing_image_is_an_error_not_a_silent_drop(hand, tmp_path):
    (hand.parent / "fig_demo.png").unlink()
    code, res = _render(hand, tmp_path / "x.docx")
    assert code == 2 and res["execution_status"] == "error"
    assert "fig_demo.png" in res["findings"][0]["message"]


def test_equation_marker_must_follow_the_formula(hand, tmp_path):
    """式号标记没紧跟公式（中间夹了字）→ 那个式子没有原生编号、标记成了正文字：自检报 docx_equation_number_misaligned。"""
    hand.write_text(HAND_MD.replace("$$ {#eq:1}", "$$ with {#eq:1}"), encoding="utf-8")
    code, res = _render(hand, tmp_path / "x.docx")
    assert code == 2 and "docx_equation_number_misaligned" in rules(res)


def test_geometry_from_a_pdf_that_is_not_two_column_falls_back(hand, tmp_path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig = plt.figure(figsize=(8.5, 11))
    fig.text(0.1, 0.5, "one column only", fontsize=10)
    pdf = tmp_path / "one.pdf"
    fig.savefig(pdf)
    plt.close(fig)
    code, res = _render(hand, tmp_path / "x.docx", "--pdf", str(pdf))
    assert code == 1 and rules(res) == ["layout_geometry_nominal"]


def test_style_file_is_the_only_source_of_the_layout(hand, tmp_path):
    """同一份 md：换一份只改了栏距的样式（fixed）→ 版式几何跟着变，自检照样通过（期望几何 = 样式）。"""
    style = style_copy(WS.IEEE_STYLE, tmp_path / "wide_gap.json",
                       lambda d: (d["geometry"].__setitem__("source", "fixed"), d["columns"].__setitem__("gap_in", 0.3)))
    out = tmp_path / "x.docx"
    code, res = _render(hand, out, "--style", str(style))
    assert code == 0, res
    assert read_layout(out).sections[1].space == 432
