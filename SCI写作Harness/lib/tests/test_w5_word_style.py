"""W5 · Word 样式参数文件：数值全在 `assets/word_styles/*.json`，代码只读参数——**改一个参数，docx 就跟着变**。

每条用例：同一份手写 md，基线样式与只改了一个参数的样式各渲染一次（`docx_kit.markdown.render_markdown`，不经 LaTeX），
断言 docx 里对应的属性从基线值变成新值。
"""
from __future__ import annotations

import json
import shutil
import tokenize
from pathlib import Path

import docx
import pytest

from docx_kit import word_style as WS
from docx_kit.geometry import IEEETRAN_NOMINAL, word_params
from docx_kit.markdown import render_markdown
from test_w5_helpers import M, W, WP, style_copy, write_hand_md


def _w(tag):
    return f"{{{W}}}{tag}"


@pytest.fixture(scope="module")
def pandoc():
    p = shutil.which("pandoc")
    assert p, "pandoc 必须可用"
    return p


@pytest.fixture(scope="module")
def hand(tmp_path_factory):
    return write_hand_md(tmp_path_factory.mktemp("w5_hand"))


def _render(hand, pandoc, style_path, out, geometry=None):
    render_markdown(hand, style_path, out, pandoc=pandoc, geometry=geometry)
    return docx.Document(str(out))


@pytest.fixture(scope="module")
def base_ieee(hand, pandoc, tmp_path_factory):
    out = tmp_path_factory.mktemp("w5_base") / "base.docx"
    return _render(hand, pandoc, WS.IEEE_STYLE, out)


# ——————————————————————————— 探针：从 docx 读一个属性 ———————————————————————————

def _style(d, sid):
    return next(s for s in d.styles if s.style_id == sid).element


def _style_sz(sid):
    return lambda d: int(_style(d, sid).find(f"{_w('rPr')}/{_w('sz')}").get(_w("val")))


def _style_spacing(sid, attr):
    return lambda d: int(_style(d, sid).find(f"{_w('pPr')}/{_w('spacing')}").get(_w(attr)))


def _style_ind(sid, attr):
    return lambda d: int(_style(d, sid).find(f"{_w('pPr')}/{_w('ind')}").get(_w(attr)))


def _first_row_top_border(d):
    tbl = next(d.element.body.iter(_w("tbl")))
    tc = tbl.find(_w("tr")).find(_w("tc"))
    return int(tc.find(f"{_w('tcPr')}/{_w('tcBorders')}/{_w('top')}").get(_w("sz")))


def _cell_padding(d):
    tbl = next(d.element.body.iter(_w("tbl")))
    return int(tbl.find(f"{_w('tblPr')}/{_w('tblCellMar')}/{_w('left')}").get(_w("w")))


def _setting(tag):
    return lambda d: d.settings.element.find(_w(tag)).get(_w("val"))


def _compat(d):
    cs = [c for c in d.settings.element.iter(_w("compatSetting")) if c.get(_w("name")) == "compatibilityMode"]
    return cs[0].get(_w("val"))


def _dropcap_lines(d):
    fp = next(p.find(f"{_w('pPr')}/{_w('framePr')}") for p in d.element.body.iter(_w("p"))
              if p.find(f"{_w('pPr')}/{_w('framePr')}") is not None)
    return fp.get(_w("lines"))


def _header_jc(d):
    return d.sections[0].header._element.find(f".//{_w('jc')}").get(_w("val"))


def _body_cols_space(d):
    return int(d.element.body.find(_w("sectPr")).find(_w("cols")).get(_w("space")))


def _figure_cx(d):
    return int(next(d.element.body.iter(f"{{{WP}}}extent")).get("cx"))


def _math_jc(d):
    return next(d.element.body.iter(f"{{{M}}}oMathParaPr")).find(f"{{{M}}}jc").get(f"{{{M}}}val")


def _doc_font(d):
    rf = d.styles.element.find(f"{_w('docDefaults')}/{_w('rPrDefault')}/{_w('rPr')}/{_w('rFonts')}")
    return rf.get(_w("ascii"))


def _abstract_text(d):
    from docx_kit.docx_read import read_docx
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "x.docx"
        d.save(str(p))
        return read_docx(p).styled("Abstract")[0].text


def _set(path: str, value):
    def edit(doc):
        cur = doc
        keys = path.split(".")
        for k in keys[:-1]:
            cur = cur[k]
        cur[keys[-1]] = value
    return edit


def _fixed_and(path: str, value):
    def edit(doc):
        doc["geometry"]["source"] = "fixed"
        _set(path, value)(doc)
    return edit


P_FIXED = word_params(IEEETRAN_NOMINAL)
LINE = P_FIXED["line"]

#: (用例名, 改哪个参数, 探针, 期望的新值)
CASES = [
    ("caption.figure.size", _set("caption.figure.size", 18), _style_sz("ImageCaption"), 18),
    ("caption.table.after", _set("caption.table.after", "1*line"), _style_spacing("TableCaption", "after"), LINE),
    ("headings.1.before", _set("headings.1.before", "2*line"), _style_spacing("Heading1", "before"), 2 * LINE),
    ("table.rules.top", _set("table.rules.top", 12), _first_row_top_border, 12),
    ("table.cell_padding", _set("table.cell_padding", 200), _cell_padding, 200),
    ("hyphenation.zone", _set("hyphenation.zone", 360), _setting("hyphenationZone"), "360"),
    ("compat_mode", _set("compat_mode", 14), _compat, "14"),
    ("drop_cap.lines", _set("drop_cap.lines", 3), _dropcap_lines, "3"),
    ("header.page_number.align", _set("header.page_number.align", "center"), _header_jc, "center"),
    ("equation.math_align", _set("equation.math_align", "left"), _math_jc, "left"),
    ("fonts.body", _set("fonts.body", {"ascii": "Georgia", "hAnsi": "Georgia", "eastAsia": "Georgia", "cs": "Georgia"}),
     _doc_font, "Georgia"),
    ("abstract.label", _set("abstract.label", "Summary"), lambda d: _abstract_text(d).split("—")[0], "Summary"),
    ("columns.gap_in(fixed)", _fixed_and("columns.gap_in", 0.25), _body_cols_space, 360),
    ("body.size(fixed)", _fixed_and("body.size", 22), _style_sz("Normal"), 22),
    ("body.firstLine(fixed)", _fixed_and("body.firstLine", 300), _style_ind("BodyText", "firstLine"), 300),
]


@pytest.mark.parametrize("name,edit,probe,want", CASES, ids=[c[0] for c in CASES])
def test_changing_one_parameter_changes_the_docx(name, edit, probe, want, hand, pandoc, base_ieee, tmp_path):
    before = probe(base_ieee)
    style = style_copy(WS.IEEE_STYLE, tmp_path / "style.json", edit)
    after = probe(_render(hand, pandoc, style, tmp_path / "out.docx"))
    assert after == want, (name, before, after)
    assert before != after, f"{name}：基线就是 {before}，没证明「改参数 → docx 变」"


def test_label_sep_widens_the_reference_indent(hand, pandoc, base_ieee, tmp_path):
    before = _style_ind("Bibliography", "left")(base_ieee)
    style = style_copy(WS.IEEE_STYLE, tmp_path / "style.json", _set("references.label_sep_pt", 10.0))
    after = _style_ind("Bibliography", "left")(_render(hand, pandoc, style, tmp_path / "out.docx"))
    assert after - before == pytest.approx((10.0 - 4.9) * 20, abs=2)


def test_image_basis_is_a_parameter(hand, pandoc, base_ieee, tmp_path):
    """md 里 `width=3.15in` 以 `image.column_width_in`（3.5）为栏宽基准 = 0.9 栏；基准改成 3.15 → 满栏。"""
    col_emu = P_FIXED["col_w_emu"]
    assert _figure_cx(base_ieee) == pytest.approx(0.9 * col_emu, rel=0.01)
    style = style_copy(WS.IEEE_STYLE, tmp_path / "style.json", _set("image.column_width_in", 3.15))
    assert _figure_cx(_render(hand, pandoc, style, tmp_path / "out.docx")) == col_emu


def test_measured_geometry_overrides_the_style_numbers(hand, pandoc, tmp_path):
    """`measure_from_pdf`：几何类字段以实测为准（这里给一份栏距 0.2 in 的「实测」几何，样式里写的是 0.166）。"""
    geom = dict(IEEETRAN_NOMINAL, measured=True, column_gap_in=0.2)
    d = _render(hand, pandoc, WS.IEEE_STYLE, tmp_path / "m.docx", geometry=geom)
    assert _body_cols_space(d) == 288


def test_single_column_style_parameters(hand, pandoc, tmp_path):
    base = _render(hand, pandoc, WS.SINGLE_STYLE, tmp_path / "s0.docx")
    st = {s.style_id: s for s in base.styles}
    assert st["Normal"].paragraph_format.line_spacing == pytest.approx(1.15)
    assert [s.cols for s in _layout(tmp_path / "s0.docx").sections] == [1]
    style = style_copy(WS.SINGLE_STYLE, tmp_path / "single.json", _set("body.line", 360))
    changed = _render(hand, pandoc, style, tmp_path / "s1.docx")
    st = {s.style_id: s for s in changed.styles}
    assert st["Normal"].paragraph_format.line_spacing == pytest.approx(1.5)


def _layout(p):
    from docx_kit.ieee_layout import read_layout

    return read_layout(p)


# ——————————————————————————— 样式文件本身 ———————————————————————————

def test_style_files_load_and_nominal_geometry_comes_from_the_style():
    ieee = WS.load_style(WS.IEEE_STYLE)
    single = WS.load_style(WS.SINGLE_STYLE)
    assert (ieee["layout"], single["layout"]) == ("ieee", "single")
    assert IEEETRAN_NOMINAL == WS.fixed_geometry(ieee)
    assert IEEETRAN_NOMINAL["column_gap_in"] == ieee["columns"]["gap_in"]
    assert IEEETRAN_NOMINAL["body_font_pt"] == ieee["body"]["size"] / 2
    # 家族 doc_config 的键名
    for k in ("page", "fonts", "body", "headings", "table", "image", "references", "footer"):
        assert k in ieee and k in single, k


def test_profile_points_at_the_style():
    from core import paths

    prof = json.loads((paths.journals_dir() / "TII" / "regular_paper" / "initial.json").read_text(encoding="utf-8"))
    assert prof["word_style"] == "assets/word_styles/ieee_transactions.json"
    assert (paths.HARNESS_ROOT / prof["word_style"]).is_file()


@pytest.mark.parametrize("bad,msg", [
    ({"layout": "acm"}, "layout"),
    ({"geometry": {"source": "guess"}}, "geometry.source"),
])
def test_invalid_style_is_rejected(tmp_path, bad, msg):
    p = style_copy(WS.IEEE_STYLE, tmp_path / "bad.json", lambda d: d.update(bad))
    with pytest.raises(WS.StyleError, match=msg):
        WS.load_style(p)


def test_unknown_expression_reference_is_rejected(hand, pandoc, tmp_path):
    p = style_copy(WS.IEEE_STYLE, tmp_path / "bad.json", _set("headings.1.before", "1.25*leading"))
    with pytest.raises(WS.StyleError, match="leading"):
        render_markdown(hand, p, tmp_path / "x.docx", pandoc=pandoc)


def _code_literals(path: Path) -> set[str]:
    """源文件里的字符串与数字字面量（去掉文档字符串、注释）。"""
    out: set[str] = set()
    with open(path, "rb") as fh:
        toks = list(tokenize.tokenize(fh.readline))
    prev = None
    for t in toks:
        if t.type == tokenize.STRING and prev in (tokenize.INDENT, tokenize.NEWLINE, tokenize.NL, tokenize.ENCODING,
                                                  tokenize.DEDENT):
            prev = t.type
            continue      # 文档字符串 / 独立字符串
        if t.type in (tokenize.STRING, tokenize.NUMBER):
            out.add(t.string)
        if t.type not in (tokenize.COMMENT,):
            prev = t.type
    return out


def test_no_style_values_left_in_layout_code():
    """原先写死在 `ieee_layout.py` / `make_reference_docx.py` 的样式数值一律搬进了样式文件（反例：回退到写死就红）。"""
    from core import paths

    moved = {"\"Times New Roman\"", "'Times New Roman'", "180", "0.662", "4.9", "1.25", "0.34", "0.28", "0.45",
             "1.15", "3.5", "7.16", "6.5", "0.3", "1.2"}
    for rel in ("lib/docx_kit/make_reference_docx.py",):
        left = _code_literals(paths.HARNESS_ROOT / rel) & moved
        assert not left, (rel, left)
    # ieee_layout：数学式宽度估计（OMML 排版引擎的经验系数）不算版式参数，只查版式规则部分
    src = (paths.HARNESS_ROOT / "lib/docx_kit/ieee_layout.py").read_text(encoding="utf-8")
    rules_part = src[src.index("# ——————————————————————————— 样式 / 设置 / 编号"):src.index("# ——————————————————————————— 陈列公式")]
    rules_part += src[src.index("def _equations("):src.index("# ——————————————————————————— 只读视图")]
    import io

    toks = tokenize.generate_tokens(io.StringIO(rules_part).readline)
    nums = {t.string for t in toks if t.type == tokenize.NUMBER}
    assert not (nums & moved), nums & moved
    assert "Times New Roman" not in rules_part
