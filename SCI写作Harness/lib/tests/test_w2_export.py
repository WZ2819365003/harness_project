"""W2 · export_docx（真跑 tectonic + pandoc）：公式 OMML、图、题注、[n]、参考文献、书签、\\EV 值、check_docx 0。"""
from __future__ import annotations

import io
import json
import zipfile

import docx
import pytest
from PIL import Image

from docx_kit.docx_read import read_docx, segments
from test_w2_helpers import check, docx_path, export, read_record, rules

M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


@pytest.fixture
def view(w2_project):
    return read_docx(docx_path(w2_project))


def test_outputs_written(w2_project):
    out = w2_project / "输出" / "可编辑稿"
    assert (out / "paper_editable.docx").is_file() and (out / "README.md").is_file()
    b = w2_project / "build" / "docx"
    for name in ("flat.tex", "paper_editable.orig.docx", "export_segments.json", "export_record.json"):
        assert (b / name).is_file(), name
    assert (b / "paper_editable.orig.docx").read_bytes() == docx_path(w2_project).read_bytes()


def test_first_equation_is_native_omml(w2_project):
    d = docx.Document(str(docx_path(w2_project)))
    body = d.element.body
    paras = body.findall(f".//{{{M}}}oMathPara")
    assert len(paras) == 1
    first = paras[0].find(f"{{{M}}}oMath")
    assert first is not None
    texts = "".join(t.text or "" for t in first.iter(f"{{{M}}}t"))
    assert texts.startswith("e=") and "(1)" in texts          # 式号以 (n) 附在公式末尾
    assert first.find(f".//{{{M}}}f") is not None             # \frac → OMML 分式，不是文字


def test_figure_embedded_as_600dpi_png_with_caption(w2_project, view):
    assert view.images == 1
    with zipfile.ZipFile(docx_path(w2_project)) as z:
        media = [n for n in z.namelist() if n.startswith("word/media/")]
        assert len(media) == 1 and media[0].endswith(".png")
        img = Image.open(io.BytesIO(z.read(media[0])))
    # 夹具只有 PDF：导出时以 600 dpi 栅格化，3.5 × 2.2 in → 2100 × 1320 px
    assert img.size == (2100, 1320)
    rec = read_record(w2_project)
    assert rec["figures"][0]["rasterized"] is True and rec["figures"][0]["dpi"] == 600
    caps = view.styled("Image Caption")
    assert [c.text for c in caps] == ["Fig.\u00a01.\u00a0Synthetic demonstration series drawn for the compilation fixture."]


def test_citations_and_numbered_references(view):
    text = view.text
    assert "recent practice\u00a0[1]." in text
    assert "accuracy measures\u00a0[1], [2]." in text
    refs = view.styled("Bibliography")
    assert len(refs) == 2
    # W3：IEEE 版式的参考文献是「\t[n]\t正文」（标签右对齐、正文悬挂缩进）
    assert refs[0].text.startswith("\t[1]\tT.\u00a0Hong and S.\u00a0Fan, \u201cProbabilistic electric load forecasting")
    assert "International Journal of Forecasting, vol.\u00a032, no.\u00a03, pp. 914\u2013938, 2016." in refs[0].text
    assert refs[1].text.startswith("\t[2]\tR.\u00a0J. Hyndman")
    assert "hyndman2006another" not in text and "[@" not in text


def test_bookmarks_and_values(w2_project, view):
    rec = read_record(w2_project)
    bms = {p["bookmark"]: p["paragraph_id"] for p in rec["paragraphs"]}
    assert set(bms) == {"P_abs_p1", "P_intro_p1", "P_intro_p2", "P_exp_p1"}
    assert set(bms) <= view.bookmarks
    segs = segments(view, bms)
    assert "8.83" in segs["abs.p1"].text and "8.83" in segs["exp.p1"].text      # \EV 值
    assert "window of 28 days" in segs["intro.p2"].text                         # \MF 值
    assert "\u27e6" in segs["intro.p2"].text                                    # 段里的陈列公式归这一段
    # 书签在段落**里面**（w:p 内），Word 改文字时跟着段落走
    d = docx.Document(str(docx_path(w2_project)))
    inside = {bs.get(f"{{{W}}}name") for p in d.element.body.findall(f"{{{W}}}p")
              for bs in p.iter(f"{{{W}}}bookmarkStart")}
    assert set(bms) <= inside


def test_front_matter_styles(view):
    assert [b.text for b in view.styled("Title")] == ["A Minimal Compilable Fixture for the Assembly and Compilation Gates"]
    assert view.styled("Author")[0].text.startswith("Alice\u00a0Example and Bob\u00a0Sample")
    (abs_,) = view.styled("Abstract")
    assert abs_.text.startswith("Abstract\u2014This fixture exercises")
    (kw,) = view.styled("Index Terms")
    assert kw.text == "Index Terms\u2014Load forecasting, Typesetting, Test fixture"
    heads = [b.text for b in view.styled("Heading 1")]
    assert heads == ["I.\u00a0Introduction", "II.\u00a0Experiments", "References"]


def test_record_and_readme(w2_project):
    rec = read_record(w2_project)
    assert rec["pandoc"]["version"].startswith("pandoc ")
    assert rec["from_flat"] is False
    paths = {i["path"] for i in rec["inputs"]}
    assert {"paper/main.tex", "paper/sections/introduction.tex", "paper/evidence.tex", "paper/method_facts.tex",
            "evidence/ledger.json", "config/method_facts.json", "build/main.bbl", "figures/out/fig_demo.pdf",
            "assets/templates/word/reference.docx", "lib/docx_kit/harness.lua"} <= paths
    assert rec["stats"] == {
        "paragraphs": rec["stats"]["paragraphs"], "nonempty_paragraphs": rec["stats"]["nonempty_paragraphs"],
        "tables": 0, "equations_omath": 1, "equations_display": 1, "images": 1, "references": 2,
        "paragraph_bookmarks": 4,
    }
    comp = json.loads((w2_project / "build" / "compile_record.json").read_text(encoding="utf-8"))
    readme = (w2_project / "输出" / "可编辑稿" / "README.md").read_text(encoding="utf-8")
    assert comp["pdf_sha"] in readme and rec["docx_sha"] in readme
    assert "不自动写回 LaTeX" in readme and "word_diff.py" in readme


def test_clean_export_passes_check_docx(w2_project):
    code, res = check(w2_project)
    assert code == 0, res
    assert res["findings"] == []


def test_reexport_is_clean_and_idempotent_in_content(w2_project):
    before = read_record(w2_project)
    code, res = export(w2_project)
    assert code == 0, res
    after = read_record(w2_project)
    assert after["inputs"] == before["inputs"] and after["flat_sha"] == before["flat_sha"]
    assert check(w2_project)[0] == 0


def test_export_without_bbl_is_execution_error(w2_project):
    (w2_project / "build" / "main.bbl").unlink()
    code, res = export(w2_project)
    assert code == 2 and res["execution_status"] == "error"
    assert "compile_paper" in res["findings"][0]["message"]


def test_export_refuses_unknown_command_without_writing(w2_project):
    sec = w2_project / "paper" / "sections" / "experiments.tex"
    sec.write_text(sec.read_text(encoding="utf-8") + "\nA \\weirdmacro{x}.\n", encoding="utf-8")
    before = docx_path(w2_project).read_bytes()
    code, res = export(w2_project)
    assert code == 2 and res["execution_status"] == "error"
    assert "\\weirdmacro" in res["findings"][0]["message"]
    assert docx_path(w2_project).read_bytes() == before            # 一个字节不写
    assert "docx_stale" in rules(check(w2_project)[1])              # 旧 docx 对当前源已过期
