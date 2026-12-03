"""W3 · check_docx 的 IEEE 版式四条（`docx_not_two_column` / `docx_geometry_mismatch` /
`docx_equation_number_misaligned` / `docx_bookmark_missing`）：每条一个反例，改完重签 docx_sha 只测规则本身。"""
from __future__ import annotations

import json

import docx

from test_w2_helpers import check, docx_path, export, findings, mutate_docx, rules, snapshot
from test_w3_helpers import M, W, display_equations

IEEE_RULES = {"docx_not_two_column", "docx_geometry_mismatch", "docx_equation_number_misaligned"}


def _w(tag):
    return f"{{{W}}}{tag}"


def _only(res, rule):
    assert set(rules(res)) == {rule}, res["findings"]


def _final_sectpr(d):
    return d.element.body.find(_w("sectPr"))


def test_clean_export_has_no_layout_findings(w2_project):
    code, res = check(w2_project)
    assert code == 0 and not IEEE_RULES & set(rules(res))


def test_body_section_not_two_column(w2_project):
    def one_col(d):
        _final_sectpr(d).find(_w("cols")).set(_w("num"), "1")

    mutate_docx(w2_project, one_col)
    code, res = check(w2_project)
    assert code == 2
    _only(res, "docx_not_two_column")
    (f,) = findings(res, "docx_not_two_column")
    assert f["extra"]["cols"] == 1 and f["extra"]["sections"] == [1, 1]


def test_margin_off_by_more_than_tolerance(w2_project):
    def widen(d):
        for sp in d.element.body.iter(_w("sectPr")):
            mar = sp.find(_w("pgMar"))
            mar.set(_w("left"), str(int(mar.get(_w("left"))) + 144))      # +0.1 in（栏宽随之 −0.05 in）

    mutate_docx(w2_project, widen)
    code, res = check(w2_project)
    assert code == 2
    _only(res, "docx_geometry_mismatch")
    fs = findings(res, "docx_geometry_mismatch")
    assert len(fs) == 2                                                # 两节都报
    assert "margin_left" in fs[1]["extra"]["mismatch"] and "column_width" in fs[1]["extra"]["mismatch"]


def test_small_drift_within_tolerance_passes(w2_project):
    def nudge(d):
        cols = _final_sectpr(d).find(_w("cols"))
        cols.set(_w("space"), str(int(cols.get(_w("space"))) + 20))     # +0.014 in

    mutate_docx(w2_project, nudge)
    assert check(w2_project)[0] == 0


def test_column_gap_mismatch(w2_project):
    def gap(d):
        cols = _final_sectpr(d).find(_w("cols"))
        cols.set(_w("space"), str(int(cols.get(_w("space"))) + 144))    # +0.1 in

    mutate_docx(w2_project, gap)
    code, res = check(w2_project)
    assert code == 2
    _only(res, "docx_geometry_mismatch")
    (f,) = findings(res, "docx_geometry_mismatch")
    assert set(f["extra"]["mismatch"]) == {"column_width", "column_gap"}


def test_missing_geometry_file(w2_project):
    (w2_project / "build" / "docx" / "layout_geometry.json").unlink()
    code, res = check(w2_project)
    assert code == 2
    _only(res, "docx_geometry_mismatch")


def test_geometry_file_is_the_reference(w2_project):
    """几何以 layout_geometry.json 为准（不是写死的常数）：改文件里的栏间距，同一份 docx 就不合格。"""
    p = w2_project / "build" / "docx" / "layout_geometry.json"
    g = json.loads(p.read_text(encoding="utf-8"))
    g["column_gap_in"] = g["column_gap_in"] + 0.1
    p.write_text(json.dumps(g), encoding="utf-8")
    code, res = check(w2_project)
    assert code == 2 and "docx_geometry_mismatch" in rules(res)


def _eq(d):
    (p,) = display_equations(d)
    return p


def _mt(el, text):
    r = el.makeelement(f"{{{M}}}r", {})
    t = r.makeelement(f"{{{M}}}t", {})
    t.text = text
    r.append(t)
    return r


def test_number_written_at_end_instead_of_native(w2_project):
    """式号写回公式末尾（W2 单栏写法：没有 `#`）→ 不合规。"""
    def w2_style(d):
        e = _eq(d).find(f".//{{{M}}}eqArr/{{{M}}}e")
        kids = [k for k in e if not k.tag.endswith("ctrlPr")]
        e.remove(kids[-2])                                  # 去掉 "#"，留下 "(1)"
    mutate_docx(w2_project, w2_style)
    code, res = check(w2_project)
    assert code == 2
    _only(res, "docx_equation_number_misaligned")
    probs = [p for f in findings(res, "docx_equation_number_misaligned") for p in f["extra"].get("problems", [])]
    assert any("没有用 Word 原生编号" in p for p in probs)


def test_old_tab_stop_structure_is_rejected(w2_project):
    """旧的「制表符 + 行内公式 + 制表符 + (n)」结构（W3 第一版）→ 不合规。"""
    def tab_form(d):
        p = _eq(d)
        om = p.find(f".//{{{M}}}oMath")
        e = om.find(f"{{{M}}}eqArr/{{{M}}}e")
        kids = [k for k in e if not k.tag.endswith("ctrlPr")]
        for k in kids[-2:]:
            e.remove(k)
        inline = om.makeelement(f"{{{M}}}oMath", {})
        for k in [k for k in e]:
            inline.append(k)
        for k in [k for k in p if not k.tag.endswith("pPr")]:
            p.remove(k)
        tab_run = docx.oxml.OxmlElement("w:r")
        tab_run.append(docx.oxml.OxmlElement("w:tab"))
        num = docx.oxml.OxmlElement("w:r")
        t = docx.oxml.OxmlElement("w:t")
        t.text = "(1)"
        num.append(t)
        import copy
        for k in (tab_run, inline, copy.deepcopy(tab_run), num):
            p.append(k)

    mutate_docx(w2_project, tab_form)
    code, res = check(w2_project)
    assert code == 2
    _only(res, "docx_equation_number_misaligned")
    probs = [p for f in findings(res, "docx_equation_number_misaligned") for p in f["extra"].get("problems", [])]
    assert any("制表符" in p for p in probs)


def test_plain_omath_para_with_trailing_number_is_rejected(w2_project):
    """ieee 版里还是单栏 W2 的 m:oMathPara（式号在公式末尾、没有 eqArr）→ 不合规。"""
    def revert(d):
        om = _eq(d).find(f".//{{{M}}}oMath")
        arr = om.find(f"{{{M}}}eqArr")
        e = arr.find(f"{{{M}}}e")
        kids = [k for k in e if not k.tag.endswith("ctrlPr")]
        om.remove(arr)
        for k in kids[:-2]:
            om.append(k)
        om.append(_mt(om, "\u2001\u2001(1)"))

    mutate_docx(w2_project, revert)
    code, res = check(w2_project)
    assert code == 2
    _only(res, "docx_equation_number_misaligned")


def test_native_number_differs_from_source(w2_project):
    """原生编号的式号与源不一致（(1) 被改成 (7)）→ 不合规。"""
    def renumber(d):
        e = _eq(d).find(f".//{{{M}}}eqArr/{{{M}}}e")
        kids = [k for k in e if not k.tag.endswith("ctrlPr")]
        kids[-1].find(f"{{{M}}}t").text = "(7)"

    mutate_docx(w2_project, renumber)
    code, res = check(w2_project)
    assert code == 2
    _only(res, "docx_equation_number_misaligned")
    (f,) = [f for f in findings(res, "docx_equation_number_misaligned") if "source" in f["extra"]]
    assert f["extra"] == {"docx": ["(7)"], "source": ["(1)"]}


def test_hash_not_followed_by_number(w2_project):
    def junk(d):
        e = _eq(d).find(f".//{{{M}}}eqArr/{{{M}}}e")
        kids = [k for k in e if not k.tag.endswith("ctrlPr")]
        kids[-1].find(f"{{{M}}}t").text = "x"

    mutate_docx(w2_project, junk)
    code, res = check(w2_project)
    assert code == 2 and set(rules(res)) == {"docx_equation_number_misaligned"}


def test_rich_numbers_match_source(w3_rich):
    from docx_kit.flatten import equation_numbers, scan_sources
    from docx_kit.ieee_layout import read_layout

    lv = read_layout(docx_path(w3_rich))
    assert lv.equation_numbers == equation_numbers(scan_sources(w3_rich)) == ["(1)", "(2)", "(3)", "(4)"]
    assert all(not e.problems for e in lv.equations)


def test_bookmark_missing_still_checked_in_ieee(w2_project):
    def drop(d):
        for bs in list(d.element.body.iter(_w("bookmarkStart"))):
            if bs.get(_w("name")) == "P_exp_p1":
                bs.getparent().remove(bs)

    mutate_docx(w2_project, drop)
    code, res = check(w2_project)
    assert code == 2
    _only(res, "docx_bookmark_missing")


def test_layout_rules_off_for_single(w2_project):
    """单栏版不核版式：单栏、没有制表位式号、没有几何文件都不报。"""
    code, res = export(w2_project, "--layout", "single")
    assert code == 0, res
    (w2_project / "build" / "docx" / "layout_geometry.json").unlink()
    code, res = check(w2_project)
    assert code == 0 and res["findings"] == []


def test_single_file_checked_when_single_is_latest(w2_project):
    """最近一次导出是单栏 → 核的是 paper_editable_single.docx（它被改过就是 docx_stale）。"""
    export(w2_project, "--layout", "single")
    single = w2_project / "输出" / "可编辑稿" / "paper_editable_single.docx"
    d = docx.Document(str(single))
    d.add_paragraph("An extra sentence.")
    d.save(str(single))
    code, res = check(w2_project)
    assert code == 2 and rules(res) == ["docx_stale"]
    assert findings(res, "docx_stale")[0]["file"] == "输出/可编辑稿/paper_editable_single.docx"


def test_check_docx_writes_nothing_in_ieee(w3_rich):
    before = snapshot(w3_rich)
    code, _ = check(w3_rich)
    assert code == 0
    assert snapshot(w3_rich) == before
    assert docx_path(w3_rich).is_file()
