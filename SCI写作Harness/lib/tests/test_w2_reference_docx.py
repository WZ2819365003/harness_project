"""W2 · Word 模板 `assets/templates/word/reference.docx` 与生成脚本（真跑 pandoc 取默认模板）。"""
from __future__ import annotations

import docx
import pytest
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt

from core import paths
from docx_kit.make_reference_docx import build_reference_docx

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REF = paths.templates_dir() / "word" / "reference.docx"


def _by_id(d, sid):
    return next(s for s in d.styles if s.style_id == sid)


def _fonts(style):
    rfonts = style.element.find(f"{{{W}}}rPr/{{{W}}}rFonts")
    return {k.split("}")[1]: v for k, v in rfonts.attrib.items()}


def _check(d):
    normal = _by_id(d, "Normal")
    assert normal.font.size == Pt(10) and normal.paragraph_format.line_spacing == 1.15
    assert _fonts(normal) == {"ascii": "Times New Roman", "hAnsi": "Times New Roman",
                              "eastAsia": "Times New Roman", "cs": "Times New Roman"}   # 无主题字体属性
    for sid in ("Caption", "ImageCaption", "TableCaption"):
        assert _by_id(d, sid).font.size == Pt(8), sid
    for sid in ("Title", "Author", "Heading1", "TableCaption"):
        assert _by_id(d, sid).paragraph_format.alignment == WD_ALIGN_PARAGRAPH.CENTER, sid
    h1, h2 = _by_id(d, "Heading1"), _by_id(d, "Heading2")
    assert h1.font.small_caps is True and h1.font.size == Pt(10)
    assert h2.font.italic is True and h2.font.size == Pt(10)
    for sid in ("Abstract", "IndexTerms", "Bibliography"):
        _by_id(d, sid)
    sec = d.sections[0]
    assert (round(sec.page_width.inches, 2), round(sec.left_margin.inches, 2)) == (8.5, 1.0)


def test_checked_in_reference_docx_has_ieee_styles():
    assert REF.is_file()
    _check(docx.Document(str(REF)))


def test_generator_reproduces_the_styles(tmp_path):
    out = build_reference_docx(tmp_path / "reference.docx")
    _check(docx.Document(str(out)))


def test_generator_reports_pandoc_failure(tmp_path):
    with pytest.raises((RuntimeError, FileNotFoundError)):
        build_reference_docx(tmp_path / "x.docx", pandoc=str(tmp_path / "no-pandoc"))
