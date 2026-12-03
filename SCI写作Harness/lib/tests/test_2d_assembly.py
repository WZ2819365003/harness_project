"""2D · 拼装：`build_main_tex`（IEEEtran 模板、review/final）与 `check_assembly`（章节/图/占位符/水印/证据宏）。

对应计划 §3D、§6D-22、§7D-12。水印可见性**正反**都真编译：review 可见；final 无；只留文字层的白色水印
（文字在、看不见）算缺；final 里混进水印算有；稠密首页上照样测得出来。
"""
from __future__ import annotations

import pytest

from core import paths
from test_2d_helpers import (
    FILLER,
    build,
    build_and_compile,
    compile_,
    edit,
    findings,
    read_json,
    rules,
    run,
    snapshot,
    write_json,
)


def _main(root):
    return (root / "paper" / "main.tex").read_text(encoding="utf-8")


# ——————————————————————————— build_main_tex ———————————————————————————

def test_main_tex_review_and_final(tmp_project):
    root = tmp_project("tex")
    code, res = build(root, "review")
    assert (code, rules(res)) == (0, [])
    text = _main(root)
    assert "% harness-mode: review" in text
    assert "\\documentclass[journal]{IEEEtran}" in text
    assert "\\usepackage{amsmath,amssymb,graphicx,cite,booktabs,xcolor}" in text
    assert "\\input{evidence.tex}" in text
    assert "\\AddToHookNext{shipout/foreground}" in text and "NOT FOR SUBMISSION" in text
    assert "draftwatermark" not in text  # §7D-12：无新增包
    assert "\\begin{abstract}\n\\input{sections/abstract}\n\\end{abstract}" in text
    assert "\\begin{IEEEkeywords}\nLoad forecasting, Typesetting, Test fixture\n\\end{IEEEkeywords}" in text
    assert text.index("\\input{sections/introduction}") < text.index("\\input{sections/experiments}")
    assert "\\input{sections/abstract}" not in text.split("\\end{abstract}")[1]
    assert "\\bibliographystyle{IEEEtran}" in text and "\\bibliography{refs}" in text
    assert "Alice~Example and Bob~Sample" in text
    assert "\\thanks{Alice Example is with Institute of Fixture Studies, Test City (e-mail: alice@example.org).}" in text

    assert build(root, "final")[0] == 0
    final = _main(root)
    assert "% harness-mode: final" in final
    assert "AddToHookNext" not in final and "NOT FOR SUBMISSION" not in final


def test_main_tex_is_deterministic(tmp_project):
    root = tmp_project("tex")
    build(root)
    first = (root / "paper" / "main.tex").read_bytes()
    build(root)
    assert (root / "paper" / "main.tex").read_bytes() == first


def test_authorship_fallbacks_warn(tmp_project):
    root = tmp_project("tex")
    (root / "config" / "authorship.json").unlink()
    code, res = build(root)
    assert code == 1 and rules(res) == ["authorship_missing"]
    assert "\\author{Author list pending (config/authorship.json)}" in _main(root)
    doc = read_json(root / "config" / "paper.json")
    doc["authors"] = ["Carol Fallback", {"name": "Dan Backup", "affiliation": "Fallback Lab"}]
    write_json(root / "config" / "paper.json", doc)
    code, res = build(root)
    assert code == 1 and findings(res, "authorship_missing")[0]["extra"]["source"] == "paper"
    assert "Carol~Fallback and Dan~Backup" in _main(root)
    assert "\\thanks{Dan Backup is with Fallback Lab.}" in _main(root)


def test_title_is_tex_escaped(tmp_project):
    root = tmp_project("tex")
    doc = read_json(root / "config" / "paper.json")
    doc["title"] = "Load & Price_1 at 50% of #Peak"
    write_json(root / "config" / "paper.json", doc)
    build(root)
    assert "\\title{Load \\& Price\\_1 at 50\\% of \\#Peak}" in _main(root)


@pytest.mark.parametrize("sections", [None, [], ["intro", "intro"], ["../etc/passwd"], [3]])
def test_sections_are_required_and_validated(tmp_project, sections):
    root = tmp_project("tex")
    doc = read_json(root / "config" / "paper.json")
    if sections is None:
        doc.pop("sections")
    else:
        doc["sections"] = sections
    write_json(root / "config" / "paper.json", doc)
    code, res = build(root)
    assert (code, res["execution_status"]) == (2, "error")


# ——————————————————————————— check_assembly：正例 ———————————————————————————

def test_clean_assembly_passes(td_project):
    code, res = run("check_assembly")
    assert (code, rules(res)) == (0, [])


# ——————————————————————————— 章节 / main.tex / 证据宏 ———————————————————————————

def test_section_missing_blocks(td_project):
    doc = read_json(td_project / "config" / "paper.json")
    doc["sections"].append("conclusion")
    write_json(td_project / "config" / "paper.json", doc)
    code, res = run("check_assembly")
    assert code == 2
    assert findings(res, "section_missing")[0]["file"] == "paper/sections/conclusion.tex"
    assert "main_tex_stale" in rules(res)  # sections[] 变了、main.tex 没重建


def test_sections_unconfigured_blocks(td_project):
    doc = read_json(td_project / "config" / "paper.json")
    doc.pop("sections")
    write_json(td_project / "config" / "paper.json", doc)
    code, res = run("check_assembly")
    assert code == 2 and "sections_unconfigured" in rules(res)


def test_hand_edited_main_tex_is_stale(td_project):
    edit(td_project, "paper/main.tex", lambda t: t.replace("\\maketitle", "\\maketitle\n\\vspace{-2em}"))
    code, res = run("check_assembly")
    assert code == 2 and "main_tex_stale" in rules(res)


def test_config_change_without_rebuild_is_stale_then_green(td_project):
    doc = read_json(td_project / "config" / "paper.json")
    doc["title"] = "A Different Title"
    write_json(td_project / "config" / "paper.json", doc)
    code, res = run("check_assembly")
    assert code == 2 and "main_tex_stale" in rules(res)
    build_and_compile(td_project)
    code, res = run("check_assembly")
    assert (code, rules(res)) == (0, [])


def test_evidence_tex_stale_blocks(td_project):
    edit(td_project, "paper/evidence.tex", lambda t: t.replace("{8.83}", "{9.99}", 1))
    code, res = run("check_assembly")
    assert code == 2
    f = findings(res, "evidence_tex_stale")[0]
    assert f["file"] == "paper/evidence.tex" and "9.99" in f["extra"]["actual"]


def test_authorship_missing_is_warn(td_project):
    (td_project / "config" / "authorship.json").unlink()
    code, res = run("check_assembly")
    assert "authorship_missing" in rules(res)
    assert findings(res, "authorship_missing")[0]["severity"] == "warn"


# ——————————————————————————— 占位符（去注释后） ———————————————————————————

def test_placeholder_left_blocks_but_comments_do_not(td_project):
    edit(td_project, "paper/sections/introduction.tex",
         lambda t: t + "% TODO: this comment is fine\nTODO: expand this paragraph (TBD).\n"
                       "The XXX baseline is shown in Section~??.\n")
    code, res = run("check_assembly")
    assert code == 2
    hits = findings(res, "placeholder_left")
    assert sorted(f["extra"]["token"] for f in hits) == ["??", "TBD", "TODO", "XXX"]
    assert {f["file"] for f in hits} == {"paper/sections/introduction.tex"}
    lines = (td_project / "paper" / "sections" / "introduction.tex").read_text(encoding="utf-8").split("\n")
    body = {i for i, ln in enumerate(lines, 1) if ("TODO" in ln or "??" in ln) and not ln.startswith("%")}
    assert {f["line"] for f in hits} == body


# ——————————————————————————— 图 ———————————————————————————

def test_figure_file_missing_blocks(td_project):
    edit(td_project, "paper/sections/experiments.tex", lambda t: t.replace("{fig_demo}", "{fig_ghost}"))
    code, res = run("check_assembly")
    assert code == 2 and findings(res, "figure_file_missing")[0]["extra"]["target"] == "fig_ghost"


def test_figure_not_planned_blocks(td_project):
    src = td_project / "figures" / "out" / "fig_demo.pdf"
    (td_project / "figures" / "out" / "fig_extra.pdf").write_bytes(src.read_bytes())
    edit(td_project, "paper/sections/introduction.tex",
         lambda t: t + "\n\\begin{figure}[!t]\n\\centering\n\\includegraphics[width=\\columnwidth]{fig_extra}\n"
                       "\\caption{An unplanned figure.}\n\\end{figure}\n")
    code, res = run("check_assembly")
    assert code == 2
    assert findings(res, "figure_not_planned")[0]["extra"]["resolved"] == "figures/out/fig_extra.pdf"
    assert "planned_figure_unused" not in rules(res)


def test_planned_figure_unused_is_warn(td_project):
    edit(td_project, "paper/sections/experiments.tex",
         lambda t: t.replace("\\includegraphics[width=0.9\\columnwidth]{fig_demo}\n", ""))
    code, res = run("check_assembly")
    assert code == 1 and rules(res) == ["planned_figure_unused"]


def test_figure_manifest_missing_blocks(td_project):
    (td_project / "figures" / "figure_manifest.json").unlink()
    code, res = run("check_assembly")
    assert code == 2 and "figure_manifest_missing" in rules(res)


# ——————————————————————————— 水印：可见性正反 ———————————————————————————

def test_review_watermark_is_visible_in_text_and_pixels(td_project):
    from scripts.check_assembly import watermark_probe

    probe = watermark_probe(td_project / "build" / "paper.pdf")
    assert probe["text_found"] and probe["pixels_visible"], probe
    assert probe["excess"] >= 0.25


def test_final_mode_has_no_watermark(td_project):
    from scripts.check_assembly import watermark_probe

    assert build_and_compile(td_project, "final")[0] == 0
    assert read_json(td_project / "build" / "compile_record.json")["mode"] == "final"
    code, res = run("check_assembly")
    assert (code, rules(res)) == (0, [])
    probe = watermark_probe(td_project / "build" / "paper.pdf")
    assert not probe["text_found"] and not probe["pixels_visible"], probe


def test_invisible_text_only_watermark_is_missing(td_project):
    """文字层里有 NOT FOR SUBMISSION、页面上却看不见（白字）→ 仍判缺（§7D-12：两路都过才算可见）。"""
    edit(td_project, "paper/main.tex", lambda t: t.replace("gray!40", "white"))
    assert compile_(td_project)[0] == 0
    code, res = run("check_assembly")
    assert code == 2
    f = findings(res, "watermark_missing")[0]
    assert f["extra"]["text_found"] is True and f["extra"]["pixels_visible"] is False
    assert "main_tex_stale" in rules(res)


def test_review_marker_without_watermark_is_missing(td_project):
    from scripts.build_main_tex import WATERMARK_TEX

    edit(td_project, "paper/main.tex", lambda t: t.replace(WATERMARK_TEX, "% (watermark removed)"))
    assert compile_(td_project)[0] == 0
    code, res = run("check_assembly")
    assert code == 2
    f = findings(res, "watermark_missing")[0]
    assert f["extra"]["text_found"] is False and f["extra"]["pixels_visible"] is False


def test_final_with_watermark_is_present(td_project):
    from scripts.build_main_tex import FINAL_NOTE, WATERMARK_TEX

    assert build(td_project, "final")[0] == 0
    edit(td_project, "paper/main.tex", lambda t: t.replace(FINAL_NOTE, WATERMARK_TEX))
    assert compile_(td_project)[0] == 0
    code, res = run("check_assembly")
    assert code == 2 and "watermark_present" in rules(res)


def test_watermark_detection_holds_on_a_dense_first_page(td_project):
    """正文占满首页时，斜带统计仍分得开：review 可见、final 不可见（对照带抵消正文灰）。"""
    from scripts.check_assembly import watermark_probe

    edit(td_project, "paper/sections/introduction.tex", lambda t: t + "\n" + FILLER * 40 + "\n")
    assert build_and_compile(td_project, "review")[0] == 0
    wm = watermark_probe(td_project / "build" / "paper.pdf")
    assert read_json(td_project / "build" / "compile_record.json")["pages"] >= 2
    assert build_and_compile(td_project, "final")[0] == 0
    plain = watermark_probe(td_project / "build" / "paper.pdf")
    assert wm["text_found"] and wm["pixels_visible"], wm
    assert not plain["text_found"] and not plain["pixels_visible"], plain
    assert wm["excess"] - plain["excess"] > 0.2


def test_no_pdf_means_no_watermark_verdict(td_project):
    (td_project / "build" / "paper.pdf").unlink()
    code, res = run("check_assembly")
    assert code == 2 and "pdf_missing" in rules(res)


def test_check_assembly_is_read_only(td_project):
    before = snapshot(td_project)
    run("check_assembly")
    assert snapshot(td_project) == before


def test_template_lives_where_the_stage_table_says():
    """阶段表 S6 `rule_inputs` 里的 `assets/templates/ieeetran/*` 就是这份模板（进指纹）。"""
    tpl = paths.templates_dir() / "ieeetran" / "main.tex.tmpl"
    assert tpl.is_file()
    for var in ("$mode", "$watermark", "$title", "$author_block", "$abstract_block",
                "$index_terms_block", "$sections"):
        assert var in tpl.read_text(encoding="utf-8"), var
