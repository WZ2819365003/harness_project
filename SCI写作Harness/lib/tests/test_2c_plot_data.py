"""2C · 预期绘图数据与转换 DSL（`figure_kit.plot_data`；计划 §6C-16 / §7C-7；契约 §八）。"""
from __future__ import annotations

import json

import pytest

from figure_kit import plot_data as PD


def _spec(root):
    return {r["name"]: r for r in json.loads((root / "figures" / "figure_spec.json").read_text("utf-8"))["figures"]}


# —— DSL 解析：一正一反 ——

def test_filter_syntax():
    f = PD.parse_filter("model == 'current'")
    assert (f.column, f.value, f.quoted) == ("model", "current", True)
    assert PD.parse_filter("day == 3").value == "3"
    for bad in ("model = current", "== x", "model ==", ""):
        with pytest.raises(PD.PlotDataError):
            PD.parse_filter(bad)


def test_aggregate_syntax():
    a = PD.parse_aggregate("mean(ape, mape) by model")
    assert (a.fn, a.columns, a.by) == ("mean", ("ape", "mape"), "model")
    for bad in ("avg(ape) by model", "mean(ape)", "mean() by model", "mean(ape) model"):
        with pytest.raises(PD.PlotDataError):
            PD.parse_aggregate(bad)


def test_sort_syntax():
    s = PD.parse_sort("ape desc")
    assert (s.column, s.ascending) == ("ape", False)
    with pytest.raises(PD.PlotDataError):
        PD.parse_sort("ape descending")


def test_series_column_row_selector():
    sc = PD.parse_series_column("ape | model == baseline")
    assert sc.column == "ape" and sc.selector.column == "model" and sc.selector.value == "baseline"
    assert PD.parse_series_column("ape").selector is None
    with pytest.raises(PD.PlotDataError):
        PD.parse_series_column(" | model == x")


def test_normalize_must_be_null():
    with pytest.raises(PD.PlotDataError, match="normalize"):
        PD.validate_transform({"normalize": "max"})
    assert PD.validate_transform({"normalize": None}) == (None, None, None)


# —— 预期数据：夹具两张图 ——

def test_expected_series_for_fixture(c2_project):
    rows = _spec(c2_project)
    ev = c2_project / "evidence"
    abl = {e.series: e for e in PD.expected_series(rows["fig_ablation"], ev)}
    # aggregate mean(ape) by model → sort ape desc；行选择器拆成两个系列
    assert abl["Baseline"].x == ("baseline",) and abl["Baseline"].y == (8.75,)
    assert abl["Current"].x == ("current",) and abs(abl["Current"].y[0] - 2.41666675) < 1e-9
    assert abl["Baseline"].sorted_by == "ape" and abl["Baseline"].missing_policy == "drop"
    trend = {e.series: e for e in PD.expected_series(rows["fig_trend"], ev)}
    assert trend["Baseline"].x == (1.0, 2.0, 3.0, 4.0) and trend["Baseline"].y == (10.0, 5.0, 10.0, 10.0)
    assert trend["Current"].n_points == 4 and trend["Current"].unit == "%"


def test_expected_sha_is_canonical():
    assert PD.series_sha("a", [1, 2.0], [0.1, -0.0]) == PD.series_sha("a", [1.0, 2], [0.1, 0.0])
    assert PD.series_sha("a", [1, 2], [0.1, 0.2]) != PD.series_sha("a", [1, 2], [0.2, 0.1])
    assert PD.canon_y([1 / 3]) == [0.333333333333]


def test_missing_values_are_dropped_per_series(c2_project):
    p = c2_project / "evidence" / "data" / "synthetic_ape_daily.csv"
    p.write_text("day,ape_baseline,ape_current\n1,10.0,\n2,5.0,2.0\n", encoding="utf-8")
    row = _spec(c2_project)["fig_trend"]
    got = {e.series: e for e in PD.expected_series(row, c2_project / "evidence")}
    assert got["Baseline"].n_points == 2 and got["Current"].x == (2.0,)


def test_filter_numeric_and_string(c2_project):
    row = dict(_spec(c2_project)["fig_trend"])
    row["transform"] = {"filter": "day == 2", "aggregate": None, "sort": None, "normalize": None}
    got = PD.expected_series(row, c2_project / "evidence")
    assert [e.x for e in got] == [(2.0,), (2.0,)]
    row["transform"]["filter"] = "day == two"
    with pytest.raises(PD.PlotDataError, match="数值列"):
        PD.expected_series(row, c2_project / "evidence")


@pytest.mark.parametrize("mutate, msg", [
    (lambda r: r["series"][0].update(column="nope"), "不在任何"),
    (lambda r: r["series"][0].update(column="day"), "x 列"),
    (lambda r: r["data"][0].update(file="data/missing.csv"), "不存在"),
    (lambda r: r["data"][0].update(file="../ledger.json"), "evidence/data"),
    (lambda r: r["transform"].update(sort="nope asc"), "sort 列"),
])
def test_bad_spec_rows_cannot_be_computed(c2_project, mutate, msg):
    row = json.loads(json.dumps(_spec(c2_project)["fig_trend"]))
    mutate(row)
    with pytest.raises(PD.PlotDataError, match=msg):
        PD.expected_series(row, c2_project / "evidence")


def test_aggregate_x_must_be_group_column(c2_project):
    row = json.loads(json.dumps(_spec(c2_project)["fig_ablation"]))
    row["data"][0]["columns"] = ["day", "ape", "model"]
    with pytest.raises(PD.PlotDataError, match="分组列"):
        PD.expected_series(row, c2_project / "evidence")


def test_schematic_and_photo_have_no_plot_data(c2_project):
    assert PD.expected_series({"name": "fig_p", "kind": "photo", "series": []}, c2_project / "evidence") == []
