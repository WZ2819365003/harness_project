"""W3 · export_docx 的 IEEE 双栏版式（缺省 `--layout ieee`）与单栏版（`--layout single`）。真跑 tectonic + pandoc。"""
from __future__ import annotations

import json

import docx
import pytest

from docx_kit.docx_read import normalize, read_docx, segments
from docx_kit.geometry import TWIPS_PER_IN, word_params
from test_w2_helpers import check, docx_path, export, read_record, rules
from test_w3_helpers import (
    M,
    W,
    WP,
    body_paragraphs,
    display_equations,
    sections,
    style_of,
    text_of,
)


def _w(tag):
    return f"{{{W}}}{tag}"


def _geom(root):
    return json.loads((root / "build" / "docx" / "layout_geometry.json").read_text(encoding="utf-8"))


# ——————————————————————————— 记录与几何 ———————————————————————————

def test_default_layout_is_ieee_and_geometry_is_measured(w2_project):
    rec = read_record(w2_project)
    assert rec["layout"] == "ieee" and rec["docx"] == "输出/可编辑稿/paper_editable.docx"
    g = _geom(w2_project)
    assert g["measured"] is True and g["source"] == "build/paper.pdf"
    # IEEEtran journal、Letter：从编译 PDF 实测，不是写死的
    assert g["page_width_in"] == pytest.approx(8.5, abs=0.01) and g["page_height_in"] == pytest.approx(11, abs=0.01)
    assert g["margin_left_in"] == pytest.approx(0.680, abs=0.01)
    assert g["column_width_in"] == pytest.approx(3.487, abs=0.01)
    assert g["column_gap_in"] == pytest.approx(0.166, abs=0.01)
    assert g["body_font_pt"] == pytest.approx(10.0, abs=0.1)
    assert g["header"]["font_pt"] == pytest.approx(7.0, abs=0.1)
    assert rec["geometry"]["measured"] is True and rec["ieee_layout"]["display_equations"] == 1
    readme = (w2_project / "输出" / "可编辑稿" / "README.md").read_text(encoding="utf-8")
    assert "IEEE 双栏" in readme and "compare_layout.py" in readme


def test_sections_title_single_then_two_columns(w2_project):
    d = docx.Document(str(docx_path(w2_project)))
    secs = sections(d)
    assert [s["cols"] for s in secs] == [1, 2]
    assert secs[0]["styles"] == ["Title", "Author"]                 # 题目 + 作者块通栏
    assert secs[1]["styles"][0] == "Abstract"                       # 摘要从双栏左栏起排
    assert secs[1]["type"] == "continuous"
    P = word_params(_geom(w2_project))
    for s in secs:
        assert s["pgSz"] == {"w": 12240, "h": 15840}
        assert s["pgMar"]["left"] == P["margin_left"] and s["pgMar"]["right"] == P["margin_right"]
    assert secs[1]["space"] == P["col_gap"]
    col = (12240 - P["margin_left"] - P["margin_right"] - P["col_gap"]) / 2 / TWIPS_PER_IN
    assert col == pytest.approx(_geom(w2_project)["column_width_in"], abs=0.03)


def test_page_setup_hyphenation_and_header(w2_project):
    d = docx.Document(str(docx_path(w2_project)))
    s = d.settings.element
    assert s.find(_w("autoHyphenation")) is not None
    hdr = d.sections[0].header._element
    instr = "".join(t.text or "" for t in hdr.iter(_w("instrText")))
    assert instr.strip() == "PAGE"
    szs = {el.get(_w("val")) for el in hdr.iter(_w("sz"))}
    assert szs == {"14"}                                          # 页码 7 pt（实测）
    jc = hdr.find(f".//{_w('jc')}")
    assert jc.get(_w("val")) == "right"


def test_ieee_styles(w2_project):
    d = docx.Document(str(docx_path(w2_project)))
    st = {s.style_id: s for s in d.styles}
    normal = st["Normal"].element
    sp = normal.find(f"{_w('pPr')}/{_w('spacing')}")
    assert sp.get(_w("lineRule")) == "exact" and int(sp.get(_w("line"))) == pytest.approx(239, abs=2)
    assert st["Normal"].font.size.pt == 10
    for sid in ("BodyText", "FirstParagraph"):
        ind = st[sid].element.find(f"{_w('pPr')}/{_w('ind')}")
        assert int(ind.get(_w("firstLine"))) == pytest.approx(200, abs=5)        # 首行缩进 1 em
        assert st[sid].element.find(f"{_w('pPr')}/{_w('jc')}").get(_w("val")) == "both"
    assert st["Heading1"].font.small_caps is True
    assert st["Heading1"].element.find(f"{_w('pPr')}/{_w('jc')}").get(_w("val")) == "center"
    assert st["Heading2"].font.italic is True
    assert st["Abstract"].font.size.pt == 9 and st["Abstract"].font.bold is True
    assert st["Title"].font.size.pt == 24 and st["Author"].font.size.pt == 11
    for sid in ("ImageCaption", "TableCaption", "Bibliography", "TableText"):
        assert st[sid].font.size.pt == 8, sid
    bib = st["Bibliography"].element.find(f"{_w('pPr')}/{_w('ind')}")
    assert int(bib.get(_w("hanging"))) > 0 and bib.get(_w("hanging")) == bib.get(_w("left"))
    # 居中的标题 / 表题不断字（LaTeX 也不会）
    for sid in ("Title", "Author", "Heading1", "TableCaption"):
        assert st[sid].element.find(f"{_w('pPr')}/{_w('suppressAutoHyphens')}") is not None, sid


def _eqarr_rows(p):
    """原生编号陈列公式段 → [(行文字, 式号或 None)]。"""
    arr = p.find(f"{{{M}}}oMathPara/{{{M}}}oMath/{{{M}}}eqArr")
    assert arr is not None, "不是 m:oMathPara > m:oMath > m:eqArr"
    out = []
    for e in arr.findall(f"{{{M}}}e"):
        kids = [k for k in e if not k.tag.endswith("ctrlPr")]
        ts = [text_of(k) for k in kids]
        if len(ts) >= 2 and ts[-2] == "#":
            out.append(("".join(ts[:-2]), ts[-1]))
        else:
            out.append(("".join(ts), None))
    return out


def test_display_equation_is_native_numbered(w2_project):
    """Word 原生带编号陈列公式：oMathPara > oMath > eqArr，行末 `#` + `(1)`；陈列尺寸、式号右对齐由 Word 排。"""
    d = docx.Document(str(docx_path(w2_project)))
    (p,) = display_equations(d)
    assert p.find(f".//{_w('tab')}") is None and p.find(f".//{_w('tabs')}") is None     # 不再用制表位
    (row,) = _eqarr_rows(p)
    assert row[0].startswith("e=") and "(1)" not in row[0] and row[1] == "(1)"
    om = p.find(f"{{{M}}}oMathPara/{{{M}}}oMath")
    assert om.find(f".//{{{M}}}f") is not None                      # 仍是可编辑的 OMML 分式
    assert p.find(f"{{{M}}}oMathPara/{{{M}}}oMathParaPr/{{{M}}}jc").get(f"{{{M}}}val") == "center"
    assert read_record(w2_project)["ieee_layout"]["equation_numbers"] == ["(1)"]


def test_figure_width_is_column_width(w2_project):
    d = docx.Document(str(docx_path(w2_project)))
    P = word_params(_geom(w2_project))
    (ext,) = list(d.element.body.iter(f"{{{WP}}}extent"))
    # 源里是 0.9\columnwidth
    assert int(ext.get("cx")) == pytest.approx(0.9 * P["col_w_emu"], rel=0.01)
    assert int(ext.get("cx")) <= P["col_w_emu"]


def test_references_hanging_with_right_aligned_labels(w2_project):
    view = read_docx(docx_path(w2_project))
    refs = view.styled("Bibliography")
    assert [r.text.split("\t")[1] for r in refs] == ["[1]", "[2]"]
    assert all(r.text.startswith("\t[") for r in refs)


def test_bookmarks_survive_layout_unmoved(w2_project, tmp_path):
    """ieee 后处理不删、不挪 `P_*` 书签：与单栏版逐段比，书签集合相同、每段文字相同（忽略制表符与式号位置）。"""
    rec = read_record(w2_project)
    pid_by_bm = {p["bookmark"]: p["paragraph_id"] for p in rec["paragraphs"]}
    ieee = read_docx(docx_path(w2_project))
    code, res = export(w2_project, "--layout", "single")
    assert code == 0, res
    single = read_docx(w2_project / "输出" / "可编辑稿" / "paper_editable_single.docx")
    assert {b for b in ieee.bookmarks if b.startswith("P_")} == {b for b in single.bookmarks if b.startswith("P_")}
    a, b = segments(ieee, pid_by_bm), segments(single, pid_by_bm)
    assert set(k for k in a if k[0] != "(") == set(k for k in b if k[0] != "(") == set(pid_by_bm.values())

    def canon(t):
        return normalize(t.replace("#(", " ("))

    for pid in pid_by_bm.values():
        assert canon(a[pid].text) == canon(b[pid].text), pid
    # 书签都在段落里面
    d = docx.Document(str(docx_path(w2_project)))
    inside = {bs.get(_w("name")) for p in body_paragraphs(d) for bs in p.iter(_w("bookmarkStart"))}
    assert set(pid_by_bm) <= inside


def test_clean_ieee_export_passes_check_docx(w2_project):
    code, res = check(w2_project)
    assert code == 0, res


# ——————————————————————————— 富夹具：首字下沉、跨栏图、三线表、多行公式、行内标题 ———————————————————————————

def test_rich_export_is_clean(w3_rich):
    code, res = check(w3_rich)
    assert code == 0, res
    rep = read_record(w3_rich)["ieee_layout"]
    assert rep["drop_caps"] == 1 and rep["wide_floats"] == 1 and rep["tables"] == 1
    assert rep["run_in_headings"] == 1
    assert rep["display_equations"] == 3 and rep["equation_numbers"] == ["(1)", "(2)", "(3)", "(4)"]
    assert rep["display_equations_overflow"] == []


def test_drop_cap_two_lines(w3_rich):
    d = docx.Document(str(docx_path(w3_rich)))
    paras = body_paragraphs(d)
    (i, dc), = [(i, p) for i, p in enumerate(paras) if p.find(f"{_w('pPr')}/{_w('framePr')}") is not None]
    fp = dc.find(f"{_w('pPr')}/{_w('framePr')}")
    assert fp.get(_w("dropCap")) == "drop" and fp.get(_w("lines")) == "2"
    assert text_of(dc) == "S"
    nxt = paras[i + 1]
    assert text_of(nxt).startswith("hort-term load forecasting")
    assert any(r.find(f"{_w('rPr')}/{_w('caps')}") is not None for r in nxt.iter(_w("r")))   # 首词余下字母大写
    names = [b.get(_w("name")) for b in nxt.iter(_w("bookmarkStart"))]
    assert "P_intro_p1" in names                                    # 段落书签留在正文段
    assert not any((b.get(_w("name")) or "").startswith("harness-") for b in d.element.body.iter(_w("bookmarkStart"))
                   if (b.get(_w("name")) or "").startswith(("harness-dropcap", "harness-wide")))


def test_wide_figure_gets_its_own_single_column_section(w3_rich):
    d = docx.Document(str(docx_path(w3_rich)))
    secs = sections(d)
    assert [s["cols"] for s in secs] == [1, 2, 1, 2]
    assert all(s["type"] == "continuous" for s in secs[1:])
    assert "CaptionedFigure" in secs[2]["styles"] and "ImageCaption" in secs[2]["styles"]
    P = word_params(_geom(w3_rich))
    (ext,) = list(d.element.body.iter(f"{{{WP}}}extent"))
    assert int(ext.get("cx")) == pytest.approx(P["text_w_emu"], rel=0.01)       # 跨栏图宽 = 版心宽


def test_table_caption_on_top_small_caps_and_three_rules(w3_rich):
    d = docx.Document(str(docx_path(w3_rich)))
    body = list(d.element.body)
    (ti,) = [i for i, c in enumerate(body) if c.tag == _w("tbl")]
    cap = next(c for c in reversed(body[:ti]) if c.tag == _w("p"))
    assert style_of(cap) == "TableCaption"
    runs = list(cap.iter(_w("r")))
    assert text_of(runs[0]) == "TABLE I" and runs[1].find(_w("br")) is not None
    assert all(r.find(f"{_w('rPr')}/{_w('smallCaps')}") is not None for r in runs[2:] if text_of(r).strip())
    tbl = body[ti]
    P = word_params(_geom(w3_rich))
    assert int(tbl.find(f"{_w('tblPr')}/{_w('tblW')}").get(_w("w"))) <= P["col_w"]
    rows = tbl.findall(_w("tr"))

    def border(tc, side):
        b = tc.find(f"{_w('tcPr')}/{_w('tcBorders')}/{_w(side)}")
        return int(b.get(_w("sz"))) if b is not None else 0

    first = rows[0].findall(_w("tc"))
    last = rows[-1].findall(_w("tc"))
    assert all(border(c, "top") == 6 and border(c, "bottom") == 4 for c in first)   # 顶线 + 表头下细线
    assert all(border(c, "bottom") == 6 for c in last)                                 # 底线
    assert all(border(c, "top") == 0 for c in rows[1].findall(_w("tc")))
    assert {style_of(p) for p in tbl.iter(_w("p"))} == {"TableText"}


def test_align_is_one_native_array_with_a_number_per_row(w3_rich):
    """`align` 两行 → 同一个 eqArr 的两行，各自 `#(n)`，`&` 对齐点保留。"""
    d = docx.Document(str(docx_path(w3_rich)))
    eqs = display_equations(d)
    rows = [_eqarr_rows(p) for p in eqs]
    assert [[n for _, n in r] for r in rows] == [["(1)"], ["(2)", "(3)"], [None, "(4)"]]
    align = rows[1]
    assert all("&" in t for t, _ in align)                          # Word 的对齐点
    assert align[0][0].startswith("a&=b+c")


def test_wide_equation_is_broken_inside_the_array(w3_rich):
    """放不下一栏的单行式：在顶层「, + \\qquad」处断成两行，式号只挂最后一行；每行估计宽度都在栏内。"""
    from docx_kit.ieee_layout import math_width_pt

    d = docx.Document(str(docx_path(w3_rich)))
    wide = display_equations(d)[2]
    rows = _eqarr_rows(wide)
    assert [n for _, n in rows] == [None, "(4)"]
    assert rows[0][0].rstrip().endswith(",")
    P = word_params(_geom(w3_rich))
    arr = wide.find(f"{{{M}}}oMathPara/{{{M}}}oMath/{{{M}}}eqArr")
    for e in arr.findall(f"{{{M}}}e"):
        assert math_width_pt(e) < P["col_w"] / 20


def test_run_in_third_level_heading(w3_rich):
    d = docx.Document(str(docx_path(w3_rich)))
    (h,) = [p for p in body_paragraphs(d) if style_of(p) == "Heading3"]
    rpr = h.find(f"{_w('pPr')}/{_w('rPr')}")
    assert rpr.find(_w("specVanish")) is not None and rpr.find(_w("vanish")) is not None
    assert text_of(h).rstrip().endswith(":")


# ——————————————————————————— 单栏版保留 ———————————————————————————

def test_single_layout_keeps_w2_output(w2_project):
    code, res = export(w2_project, "--layout", "single")
    assert code == 0, res
    out = w2_project / "输出" / "可编辑稿" / "paper_editable_single.docx"
    rec = read_record(w2_project)
    assert rec["layout"] == "single" and rec["docx"] == "输出/可编辑稿/paper_editable_single.docx"
    assert "geometry" not in rec and "ieee_layout" not in rec
    d = docx.Document(str(out))
    (mp,) = d.element.body.findall(f".//{{{M}}}oMathPara")
    assert "(1)" in text_of(mp) and "#" not in text_of(mp)         # W2：式号写在公式末尾（不是 # 编号）
    assert mp.find(f".//{{{M}}}eqArr") is None
    secs = sections(d)
    assert [s["cols"] for s in secs] == [1]
    assert secs[0]["pgMar"]["left"] == 1440                         # 1 in 边距（reference.docx）
    assert not any((b.get(_w("name")) or "").startswith(("harness-dropcap", "harness-wide"))
                   for b in d.element.body.iter(_w("bookmarkStart")))
    refs = read_docx(out).styled("Bibliography")
    assert refs[0].text.startswith("[1] T. Hong")
    code, res = check(w2_project)
    assert code == 0, res                                           # 单栏版不核版式四条
    readme = (w2_project / "输出" / "可编辑稿" / "README.md").read_text(encoding="utf-8")
    assert "paper_editable_single.docx" in readme and "单栏" in readme


def test_single_layout_strips_layout_markers(w3_rich):
    code, res = export(w3_rich, "--layout", "single")
    assert code == 0, res
    out = w3_rich / "输出" / "可编辑稿" / "paper_editable_single.docx"
    d = docx.Document(str(out))
    names = [b.get(_w("name")) or "" for b in d.element.body.iter(_w("bookmarkStart"))]
    assert not [n for n in names if n.startswith(("harness-dropcap", "harness-wide"))]
    assert all(text_of(p).strip() for p in body_paragraphs(d) if style_of(p) in ("BodyText", ""))   # 标记段不留空段
    assert "Short-term load forecasting" in read_docx(out).text
    assert [s["cols"] for s in sections(d)] == [1]


def test_layout_argument_validated(w2_project):
    with pytest.raises(SystemExit) as ei:           # argparse 拒绝未知版式（与其他闸的参数错误同一路径）
        export(w2_project, "--layout", "acm")
    assert ei.value.code == 2


def test_missing_pdf_falls_back_to_nominal_geometry(w2_project):
    (w2_project / "build" / "paper.pdf").unlink()
    code, res = export(w2_project)
    assert "layout_geometry_nominal" in rules(res)
    g = _geom(w2_project)
    assert g["measured"] is False
    assert check(w2_project)[0] == 0
