"""W2 · check_docx（只读闸）：每条规则一个反例；闸本身一个字节都不写。"""
from __future__ import annotations

import json

from test_w2_helpers import check, docx_path, export, findings, mutate_docx, record_path, rules, snapshot

M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _only(res, rule):
    """这条反例只该命中 `rule`（不能被别的规则盖住）。"""
    assert set(rules(res)) == {rule}, res["findings"]


def _append_text(d, text):
    d.add_paragraph(text)


# ——————————————————————————— 缺失 / 过期 ———————————————————————————

def test_docx_missing(w2_project):
    docx_path(w2_project).unlink()
    code, res = check(w2_project)
    assert code == 2 and rules(res) == ["docx_missing"]


def test_record_missing_is_docx_missing(w2_project):
    record_path(w2_project).unlink()
    code, res = check(w2_project)
    assert code == 2 and rules(res) == ["docx_missing"]


def test_section_changed_without_reexport_is_stale(w2_project):
    sec = w2_project / "paper" / "sections" / "introduction.tex"
    sec.write_text(sec.read_text(encoding="utf-8").replace("fully synthetic", "entirely synthetic"), encoding="utf-8")
    code, res = check(w2_project)
    assert code == 2
    (f,) = findings(res, "docx_stale")
    assert "paper/sections/introduction.tex" in f["extra"]["changed"]
    # 重导即恢复；没重编时导出只提示 compile_stale（参考文献编号来自上一次编译）
    code, res = export(w2_project)
    assert code == 1 and rules(res) == ["compile_stale"]
    assert check(w2_project)[0] == 0


def test_ledger_or_bbl_changed_is_stale(w2_project):
    bbl = w2_project / "build" / "main.bbl"
    bbl.write_text(bbl.read_text(encoding="utf-8") + "\n% touched\n", encoding="utf-8")
    code, res = check(w2_project)
    assert code == 2 and "build/main.bbl" in findings(res, "docx_stale")[0]["extra"]["changed"]


def test_docx_edited_in_place_is_stale(w2_project):
    mutate_docx(w2_project, lambda d: _append_text(d, "An extra sentence."), resign=False)
    code, res = check(w2_project)
    assert code == 2
    (f,) = findings(res, "docx_stale")
    assert "被改过" in f["message"]


# ——————————————————————————— 内容规则（改完重签 docx_sha，只测规则本身）———————————————————————————

def test_unresolved_command_left_in_flat(w2_project):
    """手工在 flat 里留一个未知命令 → --from-flat 照转 → docx 里原样可见 → 两边都拦。"""
    flat = w2_project / "build" / "docx" / "flat.tex"
    flat.write_text(flat.read_text(encoding="utf-8").replace(
        "shows the synthetic series", "shows the \\mysterymacro{synthetic} series"), encoding="utf-8")
    code, res = export(w2_project, "--from-flat")
    assert code == 2 and "docx_unresolved_command" in rules(res)
    code, res = check(w2_project)
    assert code == 2
    _only(res, "docx_unresolved_command")
    assert findings(res, "docx_unresolved_command")[0]["extra"]["text"] == "\\mysterymacro"
    rec = json.loads(record_path(w2_project).read_text(encoding="utf-8"))
    assert rec["from_flat"] is True


def test_unresolved_reference_marker(w2_project):
    mutate_docx(w2_project, lambda d: _append_text(d, "As shown in Section ??."))
    code, res = check(w2_project)
    assert code == 2
    _only(res, "docx_unresolved_command")


def test_citation_unresolved(w2_project):
    mutate_docx(w2_project, lambda d: _append_text(d, "Earlier work [@hong2016probabilistic] and hyndman2006another."))
    code, res = check(w2_project)
    assert code == 2
    _only(res, "docx_citation_unresolved")
    assert {f["extra"]["text"] for f in findings(res, "docx_citation_unresolved")} == {
        "[@hong2016probabilistic]", "hong2016probabilistic", "hyndman2006another"}


def test_figure_count(w2_project):
    def drop_image(d):
        for blip in list(d.element.body.iter(f"{{{A}}}blip")):
            run = blip
            while run.tag != f"{{{W}}}r":
                run = run.getparent()
            run.getparent().remove(run)

    mutate_docx(w2_project, drop_image)
    code, res = check(w2_project)
    assert code == 2
    _only(res, "docx_figure_count")
    assert findings(res, "docx_figure_count")[0]["extra"] == {
        "docx": 0, "expected": 1, "source": "figures/figure_manifest.json"}


def test_equation_count(w2_project):
    def drop_math(d):
        for mp in list(d.element.body.iter(f"{{{M}}}oMathPara")):
            mp.getparent().remove(mp)

    mutate_docx(w2_project, drop_math)
    code, res = check(w2_project)
    assert code == 2
    _only(res, "docx_equation_count")


def test_value_missing(w2_project):
    def change_value(d):
        for p in d.paragraphs:
            for r in p.runs:
                if "8.83" in r.text:
                    r.text = r.text.replace("8.83", "8.8")

    mutate_docx(w2_project, change_value)
    code, res = check(w2_project)
    assert code == 2
    _only(res, "docx_value_missing")
    got = {(f["file"], f["extra"]["paragraph_id"]) for f in findings(res, "docx_value_missing")}
    assert got == {("paper/sections/abstract.tex", "abs.p1"), ("paper/sections/experiments.tex", "exp.p1")}


def test_bookmark_missing(w2_project):
    def drop_bookmark(d):
        for bs in list(d.element.body.iter(f"{{{W}}}bookmarkStart")):
            if bs.get(f"{{{W}}}name") == "P_intro_p1":
                bs.getparent().remove(bs)

    mutate_docx(w2_project, drop_bookmark)
    code, res = check(w2_project)
    assert code == 2
    _only(res, "docx_bookmark_missing")
    (f,) = findings(res, "docx_bookmark_missing")
    assert f["file"] == "paper/sections/introduction.tex" and f["extra"]["bookmark"] == "P_intro_p1"


def test_check_docx_writes_nothing(w2_project):
    before = snapshot(w2_project)
    check(w2_project)
    docx_path(w2_project).unlink()
    before.pop("输出/可编辑稿/paper_editable.docx")
    check(w2_project)
    assert snapshot(w2_project) == before
