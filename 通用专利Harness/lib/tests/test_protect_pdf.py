"""交付件保护：水印 + 防转录提取。

核心断言是"栅格化之后确实取不到字"——这条若失效，脚本就只是给 PDF
盖了个可被剥离的图章，防提取的承诺落空。
"""
import sys
import pathlib

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import protect_pdf  # noqa: E402


def _make_pdf(path, text="净负荷分量解耦与残差不确定性动态量化"):
    import fitz
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 120), text, fontname="china-s", fontsize=14)
    doc.save(str(path))
    doc.close()
    return path


def test_raster_mode_removes_text_layer(tmp_path):
    from pypdf import PdfReader
    src = _make_pdf(tmp_path / "src.pdf")
    before = "".join((p.extract_text() or "") for p in PdfReader(str(src)).pages)
    assert before.strip(), "夹具本身就没有文本层，测不出东西"

    out = tmp_path / "out.pdf"
    protect_pdf.protect(src, out, mark="保密", dpi=72, opacity=40,
                        font_size=20, gap=60, keep_text=False, owner_pw=None)
    after = "".join((p.extract_text() or "") for p in PdfReader(str(out)).pages)
    assert after.strip() == "", f"栅格化后仍能提取到文本：{after[:60]!r}"


def test_keep_text_mode_preserves_text(tmp_path):
    """--keep-text 是明示的取舍：可搜索，但内容也可被提取。"""
    from pypdf import PdfReader
    src = _make_pdf(tmp_path / "src.pdf")
    out = tmp_path / "out.pdf"
    protect_pdf.protect(src, out, mark="保密", dpi=72, opacity=40,
                        font_size=20, gap=60, keep_text=True, owner_pw=None)
    after = "".join((p.extract_text() or "") for p in PdfReader(str(out)).pages)
    assert after.strip(), "保留文本层模式下反而取不到字，说明实现串了"


def test_owner_password_marks_encrypted(tmp_path):
    """权限位是协议层约定，只保证被标记为加密——不保证不可破解。"""
    from pypdf import PdfReader
    src = _make_pdf(tmp_path / "src.pdf")
    out = tmp_path / "out.pdf"
    protect_pdf.protect(src, out, mark="保密", dpi=72, opacity=40,
                        font_size=20, gap=60, keep_text=False, owner_pw="pw")
    assert PdfReader(str(out)).is_encrypted


def test_page_count_is_preserved(tmp_path):
    import fitz
    src = tmp_path / "src.pdf"
    doc = fitz.open()
    for _ in range(3):
        doc.new_page().insert_text((72, 100), "测试内容", fontname="china-s", fontsize=12)
    doc.save(str(src)); doc.close()
    out = tmp_path / "out.pdf"
    st = protect_pdf.protect(src, out, mark="保密", dpi=72, opacity=40,
                             font_size=20, gap=60, keep_text=False, owner_pw=None)
    assert st["页数"] == 3
    assert fitz.open(str(out)).page_count == 3
