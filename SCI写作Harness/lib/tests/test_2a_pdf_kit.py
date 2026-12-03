"""2A · A5 `pdf_kit.common`：poppler 薄封装 + `PdfInfo` + 未装报错（切片 2 §3A-A5）。

`fixtures/dag/build/paper.pdf` 只是占位文本（不是真 PDF），所以测试用 matplotlib 现场生成
一个 3.5 in × 2.5 in、带一行文字的最小 PDF（不入库）。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from pdf_kit import common
from pdf_kit.common import (
    PdfInfo,
    PdfToolError,
    PopplerNotInstalled,
    run_pdffonts,
    run_pdfimages,
    run_pdfinfo,
    run_pdftoppm,
    run_pdftotext,
)

TEXT = "Harness probe 2A"


@pytest.fixture(scope="module")
def pdf(tmp_path_factory) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    out = tmp_path_factory.mktemp("pdf") / "probe.pdf"
    fig = plt.figure(figsize=(3.5, 2.5))
    fig.text(0.1, 0.5, TEXT, fontsize=10)
    fig.savefig(out, format="pdf", metadata={"Title": "2A probe"})
    plt.close(fig)
    return out


def test_dag_placeholder_is_not_a_real_pdf(fixtures_dir):
    """说明为什么不用 dag 夹具：它只是占位文本，poppler 读不了 → PdfToolError（不是静默空结果）。"""
    with pytest.raises(PdfToolError):
        run_pdfinfo(fixtures_dir / "dag" / "build" / "paper.pdf")


def test_pdfinfo_parses_pages_size_producer(pdf):
    info = run_pdfinfo(pdf)
    assert isinstance(info, PdfInfo)
    assert info.pages == 1
    assert (info.page_w_pt, info.page_h_pt) == (252.0, 180.0)
    assert (round(info.page_w_in, 3), round(info.page_h_in, 3)) == (3.5, 2.5)
    assert info.producer and "Matplotlib" in info.producer
    assert info.metadata["Title"] == "2A probe"


def test_pdffonts_lists_the_embedded_font(pdf):
    out = run_pdffonts(pdf)
    lines = out.splitlines()
    assert lines[0].split()[:2] == ["name", "type"]
    assert len(lines) >= 3                                        # 表头两行 + 至少一个字体


def test_pdfimages_lists_no_raster_objects(pdf):
    lines = run_pdfimages(pdf).splitlines()
    assert lines[0].split()[:2] == ["page", "num"] and len(lines) == 2   # 只有表头：零栅格


def test_pdftotext_extracts_the_text(pdf):
    assert TEXT in run_pdftotext(pdf, first=1, last=1)


def test_pdftoppm_renders_pngs(pdf, tmp_path):
    made = run_pdftoppm(pdf, tmp_path / "out" / "page", dpi=72, gray=True)
    assert len(made) == 1 and made[0].suffix == ".png" and made[0].stat().st_size > 0
    from PIL import Image

    with Image.open(made[0]) as im:
        # poppler 26 的 `-png -gray` 仍写 RGB PNG（实测）：单通道与否不作保证，灰度由 2C 用 PIL 转
        assert im.size == (252, 180)


def test_missing_poppler_is_an_explicit_error(pdf, monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))                     # PATH 里什么都没有
    for fn in (run_pdfinfo, run_pdffonts, run_pdfimages, run_pdftotext):
        with pytest.raises(PopplerNotInstalled):
            fn(pdf)
    with pytest.raises(PopplerNotInstalled):
        run_pdftoppm(pdf, tmp_path / "x")


def test_poppler_bin_dir_override(pdf, monkeypatch, tmp_path):
    monkeypatch.setenv(common.POPPLER_BIN_ENV, str(tmp_path))
    with pytest.raises(PopplerNotInstalled, match=common.POPPLER_BIN_ENV):
        run_pdfinfo(pdf)


def test_missing_pdf_and_bad_page_range(pdf, tmp_path):
    with pytest.raises(FileNotFoundError):
        run_pdfinfo(tmp_path / "nope.pdf")
    with pytest.raises(PdfToolError) as exc:
        run_pdftotext(pdf, first=5, last=6)
    assert exc.value.tool == "pdftotext" and exc.value.returncode != 0


def test_unknown_tool_is_rejected():
    with pytest.raises(ValueError):
        common.poppler_tool("pdfsig")
