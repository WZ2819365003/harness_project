"""W7-A · 数据图新原语（计划 §二 A3、§六-5）：`stacked_barh`、`grouped_bar(annotate="series_color")`、
`direct_labels`、`stem`、`reference_line`、`shade_window`；`extract_plot_data(kind="bar")` 认横条与堆叠段长。
"""
from __future__ import annotations

import json

import matplotlib
import matplotlib.pyplot as plt
import pandas as pd
import pytest

from figure_kit import charts, plot_data, save, sci_style

PROFILE = json.loads(
    (sci_style.CONTRACT_PATH.parents[1] / "journals" / "TII" / "regular_paper" / "initial.json").read_text("utf-8")
)


@pytest.fixture(autouse=True)
def _style():
    sci_style.apply(PROFILE)
    yield
    plt.close("all")
    matplotlib.rcdefaults()


def _hex(c):
    return matplotlib.colors.to_hex(c).upper()


PARTS = "item,part_a,part_b\nAccuracy,1.5,2.25\nPeak,0.5,3.0\nShape,2.0,1.0\n"


def bar_row(**kw):
    r = {
        "name": "fig_parts", "kind": "bar", "question": "三个考核项各由哪两段组成（合成）？",
        "allowed_conclusion": "只陈述合成样本上的分项构成，不外推。",
        "data": [{"file": "data/parts.csv", "columns": ["item", "part_a", "part_b"], "unit": "points"}],
        "transform": {"filter": None, "aggregate": None, "sort": None, "normalize": None},
        "error_bars": None, "width": "single",
        "series": [{"name": "Part A", "role": "proposed", "column": "part_a", "symbol": None},
                   {"name": "Part B", "role": "baseline", "column": "part_b", "symbol": None}],
        "emphasis": "分项构成", "style_overrides": [], "caption_draft": "Stacked parts.",
    }
    r.update(kw)
    return r


@pytest.fixture
def evid(tmp_path):
    d = tmp_path / "evidence" / "data"
    d.mkdir(parents=True)
    (d / "parts.csv").write_text(PARTS, encoding="utf-8")
    return tmp_path / "evidence"


def test_stacked_barh_plot_data_sha_is_segment_lengths(tmp_path, evid):
    r = bar_row()
    df = plot_data.load_transformed(r, evid)
    series, names = plot_data.spec_series(r)
    fig, ax = charts.panels(1, 1, width="single")
    out = charts.stacked_barh(ax, df, "item", series, names=names, xlabel="Score (points)")
    assert set(out) == {"Part A", "Part B"}
    assert {p.get_gid() for p in ax.patches if p.get_gid()} == {"series:Part A", "series:Part B"}
    entry = save.save(fig, tmp_path / "figures" / "out", "fig_parts", r, [evid / "data" / "parts.csv"], None)
    pdmap = {p.series: p for p in entry.plot_data}
    assert pdmap["Part A"].actual_sha256 == pdmap["Part A"].expected_sha256
    assert pdmap["Part B"].actual_sha256 == pdmap["Part B"].expected_sha256
    # 段长（不是累计）：Part B 的第二段是 3.0，不是 3.5
    assert list(pdmap["Part B"].y) == [2.25, 3.0, 1.0] and list(pdmap["Part B"].x) == ["Accuracy", "Peak", "Shape"]
    assert pdmap["Part A"].expected_sha256 == plot_data.series_sha("Part A", ["Accuracy", "Peak", "Shape"],
                                                                    [1.5, 0.5, 2.0])


def test_stacked_barh_labels_inside_and_totals(evid):
    r = bar_row()
    df = plot_data.load_transformed(r, evid)
    series, names = plot_data.spec_series(r)
    fig, ax = charts.panels(1, 1, width="single")
    charts.stacked_barh(ax, df, "item", series, names=names, fmt="{:.2f}")
    texts = [t.get_text() for t in ax.texts]
    for v in ("1.50", "2.25", "3.00", "2.00"):
        assert v in texts
    for total in ("3.75", "3.50", "3.00"):
        assert total in texts
    assert all(t.get_fontsize() == sci_style.BASE_FONT_PT for t in ax.texts)
    # 第一个类别在最上面
    ticks = [t.get_text() for t in ax.get_yticklabels()]
    assert ticks[-1] == "Accuracy"
    with pytest.raises(ValueError):
        charts.stacked_barh(ax, pd.DataFrame({"c": ["x"], "v": [-1.0]}), "c", {"proposed": "v"})


def test_horizontal_single_series_bars_extract_width(tmp_path, evid):
    r = bar_row(series=[{"name": "Part A", "role": "proposed", "column": "part_a", "symbol": None}])
    df = plot_data.load_transformed(r, evid)
    series, names = plot_data.spec_series(r)
    fig, ax = charts.panels(1, 1, width="single")
    charts.stacked_barh(ax, df, "item", series, names=names, total=False, annotate=None)
    entry = save.save(fig, tmp_path / "figures" / "out", "fig_parts", r, [evid / "data" / "parts.csv"], None)
    (p,) = entry.plot_data
    assert list(p.y) == [1.5, 0.5, 2.0] and p.actual_sha256 == p.expected_sha256


def test_grouped_bar_series_colour_annotation():
    df = pd.DataFrame({"m": ["a", "b"], "v": [3.0, 2.0], "w": [1.0, 2.5]})
    fig, ax = charts.panels(1, 1)
    charts.grouped_bar(ax, df, "m", {"proposed": "v", "baseline": "w"}, annotate="series_color")
    by_colour = {}
    for t in ax.texts:
        by_colour.setdefault(_hex(t.get_color()), []).append(t.get_text())
    assert sorted(by_colour) == sorted({sci_style.ROLE_COLORS["proposed"], sci_style.ROLE_COLORS["baseline"]})
    assert all(t.get_fontsize() == sci_style.BASE_FONT_PT for t in ax.texts)
    fig, ax = charts.panels(1, 1)
    charts.grouped_bar(ax, df, "m", {"proposed": "v", "baseline": "w"}, annotate=True)
    assert {_hex(t.get_color()) for t in ax.texts} == {"#000000"}
    with pytest.raises(ValueError):
        charts.grouped_bar(ax, df, "m", {"proposed": "v"}, annotate="rainbow")


def test_direct_labels_write_series_names_in_series_colour_and_flag_manifest(tmp_path):
    df = pd.DataFrame({"x": [1, 2, 3], "a": [1.0, 2.0, 3.0], "b": [1.2, 2.1, 3.05]})
    fig, ax = charts.panels(1, 1)
    charts.line(ax, df, "x", {"proposed": "a", "baseline": "b"}, names={"proposed": "Ours", "baseline": "Base"},
                legend=False)
    labels = charts.direct_labels(ax)
    assert set(labels) == {"Ours", "Base"}
    assert _hex(labels["Ours"].get_color()) == sci_style.ROLE_COLORS["proposed"]
    assert labels["Base"].get_gid() == "direct_label:Base" and labels["Ours"].get_text() == "Ours"
    r = {"name": "fig_dl", "kind": "line", "series": [], "style_overrides": []}
    entry = save.save(fig, tmp_path / "out", "fig_dl", r, [], [])
    flags = {o["key"]: o["value"] for o in entry.overrides_applied}
    assert flags.get("grayscale.direct_labels") is True


def test_stem_reference_line_and_shade_window(tmp_path):
    fig, ax = charts.panels(1, 1)
    cont = charts.stem(ax, [1, 2, 3], [0.2, 0.5, 0.1], "proposed", name="Residual")
    assert cont.markerline.get_gid() == "series:Residual"
    ref = charts.reference_line(ax, x=2.0, label="r = 2", name="r2")
    win = charts.shade_window(ax, 1.5, 2.5, label="window", name="win", role="highlight")
    assert ref.get_gid() == "ref:r2" and win.get_gid() == "ref:win"
    assert _hex(win.get_facecolor()) == sci_style.tint("highlight")
    assert any(t.get_text() == "r = 2" for t in ax.texts) and any(t.get_text() == "window" for t in ax.texts)
    with pytest.raises(ValueError):
        charts.reference_line(ax, name="bad")
    r = {"name": "fig_stem", "kind": "line", "style_overrides": [],
         "series": [{"name": "Residual", "role": "proposed", "column": "r"}]}
    exp = [{"series": "Residual", "x": [1.0, 2.0, 3.0], "y": [0.2, 0.5, 0.1]}]
    entry = save.save(fig, tmp_path / "out", "fig_stem", r, [], exp)
    (p,) = entry.plot_data
    assert p.actual_sha256 == p.expected_sha256
    recs = {a.series for a in entry.artists if a.series}
    assert {"ref:r2", "ref:win"} <= recs


def test_heatmap_has_no_grid_under_open_frame():
    df = pd.DataFrame({"r": ["a", "b"], "c1": [1.0, 2.0], "c2": [3.0, 4.0]})
    fig, ax = charts.panels(1, 1)
    charts.heatmap(ax, df, "r", ["c1", "c2"])
    assert not any(gl.get_visible() for gl in ax.get_ygridlines())
