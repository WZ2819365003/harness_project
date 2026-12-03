"""2C · PDF 图探针与灰度（`pdf_kit.figure_probe` / `pdf_kit.grayscale`；计划 §6C-15 / §6C-18；契约 §六、§七、§十）。"""
from __future__ import annotations

import json

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pytest

from figure_kit import charts, sci_style
from pdf_kit import figure_probe as FP
from pdf_kit import grayscale as G

PROFILE = json.loads(
    (sci_style.CONTRACT_PATH.parents[1] / "journals" / "TII" / "regular_paper" / "initial.json").read_text("utf-8")
)

PDFFONTS = """name                                 type              encoding         emb sub uni object ID
------------------------------------ ----------------- ---------------- --- --- --- ---------
EPJKYZ+TimesNewRomanPSMT             CID TrueType      Identity-H       yes yes yes     15  0
Helvetica                            Type 1            Standard         no  no  no       7  0
"""

PDFIMAGES = """page   num  type   width height color comp bpc  enc interp  object ID x-ppi y-ppi size ratio
--------------------------------------------------------------------------------------------
   1     0 image    1050   660  rgb     3   8  image  no         8  0   300   300 1.2M  58%
   1     1 smask    1050   660  gray    1   8  image  no         9  0   300   300  10K 1.4%
"""


@pytest.fixture(autouse=True)
def _close():
    yield
    plt.close("all")
    matplotlib.rcdefaults()


def test_parse_pdffonts_uses_rule_columns():
    fonts = FP.parse_pdffonts(PDFFONTS)
    assert [(f.base_name, f.embedded, f.subset) for f in fonts] == [
        ("TimesNewRomanPSMT", True, True), ("Helvetica", False, False)]
    assert FP.parse_pdffonts("") == []


def test_parse_pdfimages_skips_smask_in_count():
    rows = FP.parse_pdfimages(PDFIMAGES)
    assert len(rows) == 2 and rows[0].min_ppi == 300.0
    assert [r.type for r in rows if r.type != "smask"] == ["image"]


@pytest.fixture
def sample_pdf(tmp_path):
    sci_style.apply(PROFILE)
    fig, ax = charts.panels(1, 1)
    ax.plot([1, 2, 3], [-1.5, 2.0, 3.0])
    ax.set_xlabel("Day")
    ax.set_ylabel("MAPE (%)")
    ax.text(1.5, 2.0, "$10^{2}$")
    p = tmp_path / "s.pdf"
    fig.savefig(p, metadata={"CreationDate": None})
    return p


def test_font_sizes_are_rotation_proof(sample_pdf):
    runs = FP.text_font_sizes(sample_pdf)
    by_text = {r.text: r for r in runs}
    assert by_text["MAPE (%)"].size_pt == pytest.approx(8.0)  # 旋转 90° 的 y 轴标签（pdfplumber 会读成字宽）
    assert by_text["Day"].size_pt == pytest.approx(8.0)
    sup = [r for r in runs if r.text == "2" and r.size_pt < 8]
    assert sup and sup[0].size_pt == pytest.approx(5.6) and sup[0].font.startswith("STIX")


def test_probe_summary(sample_pdf):
    pr = FP.probe(sample_pdf)
    assert pr.width_in == pytest.approx(3.5) and pr.height_in == pytest.approx(2.2)
    assert pr.fonts and all(f.embedded for f in pr.fonts)
    assert pr.chars > 10 and pr.text_objects > 5 and pr.rasters == ()


def test_raster_objects_counts_images(tmp_path):
    sci_style.apply(PROFILE)
    fig, ax = charts.panels(1, 1)
    ax.imshow(np.arange(12.0).reshape(3, 4))
    p = tmp_path / "r.pdf"
    fig.savefig(p)
    assert len(FP.raster_objects(p)) == 1


# —— 灰度 ——

def test_cie_lightness_known_values():
    assert G.lightness("#000000") == pytest.approx(0.0, abs=1e-6)
    assert G.lightness("#FFFFFF") == pytest.approx(100.0, abs=1e-6)
    assert G.lightness("#0072B2") == pytest.approx(46.0, abs=0.1)
    assert G.lightness("#999999") == pytest.approx(63.2, abs=0.1)
    with pytest.raises(ValueError):
        G.lightness("blue")


def test_delta_l_and_double_encoding():
    a = {"name": "A", "color": "#999999", "linestyle": "--", "marker": "s", "hatch": None}
    b = {"name": "B", "color": "#CC79A7", "linestyle": "--", "marker": "s", "hatch": None}
    assert G.delta_l(a["color"], b["color"]) < 15
    assert [(p.a, p.b) for p in G.low_contrast_pairs([a, b])] == [("A", "B")]
    b2 = {**b, "marker": "D"}
    assert G.low_contrast_pairs([a, b2]) == []  # 标记不同 = 有双编码
    far = {**b, "color": "#000000"}
    assert G.low_contrast_pairs([a, far]) == []  # ΔL* ≥ 15
    assert G.low_contrast_pairs([a, {**b, "color": "cmap:cividis"}]) == []  # 色图不参与


def test_gray_preview_is_single_channel(sample_pdf, tmp_path):
    from PIL import Image

    out = G.render_gray_preview(sample_pdf, tmp_path / "_gray" / "s.png", dpi=100)
    with Image.open(out) as im:
        assert im.mode == "L" and im.size == (350, 220)
