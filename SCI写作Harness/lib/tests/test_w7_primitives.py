"""W7-A · 示意图原语 `figure_kit.schematic`（计划 §二 A1、§五 试验修正、§六-1）。

每个原语单独出 PDF：零栅格、文字可提取、字体在允许集合、最小字号 ≥ 7 pt；gid 前缀；三级字号；
文字超框 / 出画幅 / 重复 id / 斜折线 → `SchematicError`（不缩字）；原语不碰 rcParams；原语源码不写色值。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import matplotlib
import matplotlib.pyplot as plt
import pytest

from figure_kit import save, schematic as S, sci_style
from figure_kit.spec import font_allowed, font_is_math
from pdf_kit import figure_probe

PROFILE = json.loads(
    (sci_style.CONTRACT_PATH.parents[1] / "journals" / "TII" / "regular_paper" / "initial.json").read_text("utf-8")
)
LIB = Path(sci_style.__file__).resolve().parent


@pytest.fixture(autouse=True)
def _style():
    sci_style.apply(PROFILE)
    yield
    plt.close("all")
    matplotlib.rcdefaults()


def row(name="fig_demo", width="single", schematic=None):
    return {
        "name": name, "kind": "schematic", "question": "示意图原语的单元测试用图（合成）。",
        "allowed_conclusion": "示意图不支撑任何数值结论（合成测试图）。", "width": width, "series": [],
        "emphasis": "原语", "style_overrides": [], "caption_draft": "Primitive test.",
        "schematic": schematic or {"nodes": [{"id": "a", "text": "A", "role": "proposed"},
                                             {"id": "b", "text": "B", "role": "baseline"}]},
    }


def render(tmp_path, draw, *, width="single", height=1.2, name="fig_demo"):
    fig, ax = S.canvas(PROFILE, width=width, height_in=height)
    draw(ax)
    sci_style.assert_rc_untouched()
    entry = save.save(fig, tmp_path / "out", name, row(name, width), [], None)
    return fig, ax, entry, tmp_path / "out" / f"{name}.pdf"


def assert_vector_pdf(pdf: Path, *, min_chars=1):
    assert figure_probe.raster_objects(pdf) == []
    assert figure_probe.text_chars(pdf) >= min_chars
    fonts = figure_probe.fonts(pdf)
    assert fonts and all(f.embedded for f in fonts)
    for f in fonts:
        assert font_allowed(f.base_name, "serif") or font_is_math(f.base_name, "serif"), f.base_name
    sizes = [r.size_pt for r in figure_probe.text_font_sizes(pdf)]
    assert sizes and min(sizes) >= 7.0 - 1e-6, sizes


CASES = {
    "panel": lambda ax: S.panel(ax, (0.05, 0.05, 3.4, 1.1), "a", "Data flow"),
    "box": lambda ax: S.box(ax, (0.3, 0.3), (1.2, 0.4), "Log-ratio GBDT", "proposed", id="gbdt"),
    "box_rect": lambda ax: S.box(ax, (0.3, 0.3), (1.2, 0.4), "Clip", "variant2", id="clip", shape="rect"),
    "box_pill": lambda ax: S.box(ax, (0.3, 0.3), (1.2, 0.4), "Output", "contrast", id="out", shape="pill"),
    "arrow": lambda ax: S.arrow(ax, (0.3, 0.6), (2.5, 0.6), id="a->b", label="0.45"),
    "arrow_elbow": lambda ax: S.arrow(ax, (0.3, 0.9), (2.5, 0.3), id="a->c", kind="elbow", via="h", label="h"),
    "elbow": lambda ax: S.elbow(ax, [(0.3, 0.9), (1.2, 0.9), (1.2, 0.3), (2.6, 0.3)], id="x->y", label="w"),
    "sum_node": lambda ax: (S.sum_node(ax, (1.0, 0.6), id="sum"),
                            S.box(ax, (1.5, 0.4), (1.0, 0.4), "Blend", "neutral", id="blend")),
    "matrix_glyph": lambda ax: S.matrix_glyph(ax, (0.4, 0.4), (1.2, 0.45), id="m", rows=3, cols=8,
                                              caption="illustrative input"),
    "sparkline": lambda ax: S.sparkline(ax, (0.4, 0.35), (1.4, 0.5), [0.2, 0.6, 0.4, 0.8, 0.5], "proposed",
                                        id="s", ticks=("1", "28"), caption="10 x 28"),
    "timeline": lambda ax: S.timeline(ax, (0.2, 0.45), 3.0,
                                      [{"text": "History", "role": "baseline", "weight": 3},
                                       {"text": "Test month", "role": "highlight", "weight": 1}],
                                      id="t", cut_at=1, cut_label="origin"),
    "checklist": lambda ax: S.checklist(ax, (0.3, 0.2), ["complete", "finite", "non-negative"], "variant2", id="c"),
    "config_table": lambda ax: S.config_table(ax, (0.3, 0.2), [["Item", "Setting"], ["leaves", "15"],
                                                               ["lr", "0.035"]], id="tab"),
    "dimension": lambda ax: S.dimension(ax, (0.4, 0.5), (2.4, 0.5), "28 d", id="dim"),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_every_primitive_renders_vector_pdf_with_extractable_text(tmp_path, case):
    _fig, _ax, entry, pdf = render(tmp_path, CASES[case])
    assert_vector_pdf(pdf)
    assert entry.layers.raster_objects == 0 and entry.layers.text_objects > 0
    assert entry.schematic is not None and entry.schematic["texts"]


def test_gids_and_font_tiers(tmp_path):
    def draw(ax):
        S.panel(ax, (0.05, 0.05, 3.4, 1.1), "a", "Flow")
        S.box(ax, (0.3, 0.3), (1.0, 0.4), "Model", "proposed", id="m")
        S.arrow(ax, (1.3, 0.5), (2.0, 0.5), id="m->o", label="0.5")
        S.sparkline(ax, (2.1, 0.3), (1.0, 0.4), [0, 1, 0.5], "variant2", id="sp", ticks=("1", "7"))

    _fig, ax, entry, _pdf = render(tmp_path, draw)
    texts = {(t["gid"], t["text"]): t for t in entry.schematic["texts"]}
    assert texts[("panel:a", "(a)")]["size_pt"] == 10.0
    assert texts[("panel:a:title", "Flow")]["size_pt"] == 8.0
    assert texts[("node:m", "Model")]["size_pt"] == 8.0 and texts[("node:m", "Model")]["color"] == sci_style.INK
    assert texts[("edge:m->o", "0.5")]["size_pt"] == 7.0
    assert texts[("glyph:sp", "1")]["size_pt"] == 7.0 and texts[("glyph:sp", "1")]["color"] == sci_style.ANNOT_GRAY
    letter = next(t for t in ax.texts if t.get_gid() == "panel:a")
    assert letter.get_fontweight() in ("bold", 700)
    patch = next(p for p in ax.patches if p.get_gid() == "node:m")
    assert matplotlib.colors.to_hex(patch.get_facecolor()).upper() == sci_style.tint("proposed")
    assert matplotlib.colors.to_hex(patch.get_edgecolor()).upper() == sci_style.ROLE_COLORS["proposed"]
    assert patch.get_linewidth() == pytest.approx(sci_style.SCHEMATIC_EDGE_PT)
    for t in entry.schematic["texts"]:
        x0, y0, x1, y1 = t["bbox_in"]
        assert 0 <= x0 < x1 <= 3.5 and 0 <= y0 < y1 <= 1.2


def test_sum_node_is_drawn_with_strokes_not_a_glyph(tmp_path):
    fig, ax = S.canvas(PROFILE, width="single", height_in=1.0)
    S.sum_node(ax, (1.0, 0.5), id="plus")
    assert not ax.texts
    strokes = [ln for ln in ax.lines if ln.get_gid() == "glyph:plus"]
    circles = [p for p in ax.patches if p.get_gid() == "glyph:plus"]
    assert len(strokes) == 2 and len(circles) == 1


def test_node_text_wraps_at_spaces_and_keeps_words(tmp_path):
    fig, ax = S.canvas(PROFILE, width="single", height_in=1.0)
    _patch, t = S.box(ax, (0.2, 0.2), (0.9, 0.6), "Log-ratio target with direct multi-step", "proposed", id="w")
    assert "\n" in t.get_text()
    assert " ".join(t.get_text().split()) == "Log-ratio target with direct multi-step"


def test_text_overflow_is_an_error_not_a_smaller_font():
    fig, ax = S.canvas(PROFILE, width="single", height_in=1.0)
    with pytest.raises(S.SchematicError, match="w"):
        S.box(ax, (0.2, 0.2), (0.3, 0.15), "Supercalifragilistic", "proposed", id="w")
    assert not [t for t in ax.texts if t.get_gid() == "node:w"]


def test_outside_canvas_duplicate_id_and_diagonal_elbow_are_errors():
    fig, ax = S.canvas(PROFILE, width="single", height_in=1.0)
    with pytest.raises(S.SchematicError, match="画幅|canvas"):
        S.box(ax, (3.2, 0.2), (0.6, 0.3), "Out", "proposed", id="o")
    S.box(ax, (0.2, 0.2), (0.6, 0.3), "In", "proposed", id="i")
    with pytest.raises(S.SchematicError, match="i"):
        S.box(ax, (1.2, 0.2), (0.6, 0.3), "Again", "proposed", id="i")
    with pytest.raises(S.SchematicError):
        S.elbow(ax, [(0.1, 0.1), (0.5, 0.6)], id="diag")
    with pytest.raises(S.SchematicError):
        S.box(ax, (1.2, 0.2), (0.6, 0.3), "Bad", "hero", id="r")


def test_canvas_geometry_is_inches_and_layout_free():
    fig, ax = S.canvas(PROFILE, width="double", height_in=2.5)
    assert tuple(fig.get_size_inches()) == pytest.approx((7.16, 2.5))
    assert ax.get_xlim() == pytest.approx((0, 7.16)) and ax.get_ylim() == pytest.approx((0, 2.5))
    from matplotlib.layout_engine import PlaceHolderLayoutEngine

    eng = fig.get_layout_engine()
    assert not ax.axison and (eng is None or isinstance(eng, PlaceHolderLayoutEngine))


def test_spec_lookups_return_verbatim_spec_text():
    sch = {"panels": [{"label": "a", "title": "Flow"}],
           "nodes": [{"id": "n1", "text": "Clip to [0.8, 1.2]", "role": "variant2"},
                     {"id": "n2", "text": "Out", "role": "proposed"}],
           "edges": [{"from": "n1", "to": "n2", "label": "0.96"}],
           "glyphs": [{"id": "g", "kind": "sparkline", "ticks": ["1", "28"]}]}
    r = row(schematic=sch)
    assert S.spec_node(r, "n1") == {"id": "n1", "text": "Clip to [0.8, 1.2]", "role": "variant2"}
    assert S.spec_edge(r, "n1", "n2")["label"] == "0.96"
    assert S.spec_glyph(r, "g")["ticks"] == ["1", "28"]
    assert S.spec_panel(r, "a")["title"] == "Flow"
    with pytest.raises(S.SchematicError):
        S.spec_node(r, "nope")
    fig, ax = S.canvas(PROFILE, width="single", height_in=1.2)
    _p, t = S.node_from_spec(ax, r, "n1", (0.2, 0.3), (1.6, 0.4))
    assert t.get_text() == "Clip to [0.8, 1.2]" and t.get_gid() == "node:n1"


def test_primitives_never_touch_rcparams():
    info = sci_style.active()
    for case in CASES.values():
        fig, ax = S.canvas(PROFILE, width="single", height_in=1.2)
        case(ax)
        plt.close(fig)
    sci_style.assert_rc_untouched(info)


@pytest.mark.parametrize("module", ["schematic.py", "charts.py"])
def test_primitive_sources_hold_no_colour_values(module):
    src = (LIB / module).read_text("utf-8")
    assert not re.findall(r"#[0-9A-Fa-f]{6}\b", src)
    writes = r"rcParams\s*\[[^\]]*\]\s*=(?!=)|rcParams\.update|\b(?:mpl|matplotlib|plt)\.rc\(|rcdefaults\(|style\.use\(|rc_context"
    assert not re.findall(writes, src)
