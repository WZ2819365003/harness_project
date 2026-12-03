"""2C · S4 图风格机械闸 `check_figure_style.py`（计划 §3C / §6C-15~18 / §7C-7~9；验收判据 6）。

图一律由 `charts` 真画（`figures/work/` 里跑出图脚本 → 控制器复现 → 同步 → manifest），不入库。

验收 6：图 4.0 in → 2；有效字号 6 pt → 2；热力图数据层栅格 → 0；数据图文字栅格 → 2；照片 300 dpi → 0；
override 无理由 → 2。其余每条规则一正一反。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from d2_helpers import rules, run_script
from conftest import C2_SCRIPT, FIXTURES

GATE = "check_figure_style"
BASE_SCRIPT = C2_SCRIPT.read_text(encoding="utf-8")
MAIN = 'if __name__ == "__main__":'


def mutated(extra: str) -> str:
    """夹具出图脚本 + 在主入口前插入的改动（重定义某张图的画法、往 DRAW 里加图）。"""
    return BASE_SCRIPT.replace(MAIN, extra.strip("\n") + "\n\n\n" + MAIN)


def _draw(root: Path, script: str | None = None, targets=None):
    import importlib

    from core.protocol import GateResult
    from figure_kit.spec import load_profile, read_json, spec_rows

    df = importlib.import_module("scripts.draw_figures")
    fp = df.figure_paths(root)
    rows = spec_rows(read_json(fp["spec"], what="图规格 "))
    _p, prof = load_profile(root)
    df._prepare_evidence_parent(fp)
    df.prepare_workspace(root, fp, prof)
    (fp["work_src"] / "make_figures.py").write_text(script or BASE_SCRIPT, encoding="utf-8")
    proc = df.run_script(fp["work"])
    assert proc.returncode == 0, proc.stderr[-3000:]
    res = GateResult(target="review")
    synced = df.finalize(root, fp, rows, list(targets) if targets is not None else list(rows), prof, res)
    assert synced and not res.findings, [f.to_json() for f in res.findings]
    return synced


@pytest.fixture(scope="module")
def drawn_base(tmp_path_factory):
    root = tmp_path_factory.mktemp("c2_base") / "proj"
    shutil.copytree(FIXTURES / "figures", root)
    _draw(root)
    return root


@pytest.fixture
def drawn(drawn_base, tmp_path, monkeypatch):
    """两张合法图已画好的项目副本（`SCI_PROJECT` 已指过去）。"""
    root = tmp_path / "proj"
    shutil.copytree(drawn_base, root)
    monkeypatch.setenv("SCI_PROJECT", str(root))
    return root


def spec_edit(root: Path, fn) -> dict:
    p = root / "figures" / "figure_spec.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    fn(doc)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return doc


def fig_row(doc, name):
    return next(f for f in doc["figures"] if f["name"] == name)


def check(target="review"):
    return run_script(GATE, ["--target", target])


# ——————————————————————————— 合法图 ———————————————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_legal_figures_pass(drawn, target):
    code, res = check(target)
    assert (code, rules(res)) == (0, []), res


def test_manifest_entry_shape(drawn):
    from figure_kit.spec import schema_errors

    doc = json.loads((drawn / "figures" / "figure_manifest.json").read_text("utf-8"))
    assert schema_errors(doc, "figure_manifest.schema.json") == []
    e = {f["name"]: f for f in doc["figures"]}["fig_trend"]
    assert e["style_version"] == "1.2" and e["font_family"] == "Times New Roman" and e["base_font_pt"] == 8.0
    assert [o["format"] for o in e["outputs"]] == ["pdf", "png"]
    assert e["outputs"][0]["width_in"] == pytest.approx(3.5)
    assert {s["name"]: s["color"] for s in e["series"]} == {"Baseline": "#999999", "Current": "#0072B2"}
    assert all(p["expected_sha256"] == p["actual_sha256"] for p in e["plot_data"])
    assert e["layers"] == {"raster_allowed": False, "raster_objects": 0, "text_objects": e["layers"]["text_objects"]}
    assert e["layers"]["text_objects"] > 0
    assert {a["type"] for a in e["artists"]} >= {"Line2D", "Text"}
    assert (drawn / "figures" / "out" / "_gray" / "fig_trend.png").is_file()


def test_check_is_read_only(drawn):
    before = {p: p.read_bytes() for p in drawn.rglob("*") if p.is_file()}
    check()
    after = {p: p.read_bytes() for p in drawn.rglob("*") if p.is_file()}
    assert before == after


# ——————————————————————————— 验收 6 ———————————————————————————

WIDE = '''
import matplotlib.pyplot as plt
def fig_trend_wide(row):
    sci_style.apply(PROFILE, row["style_overrides"])
    df = plot_data.load_transformed(row, EVID)
    series, names = plot_data.spec_series(row)
    fig = plt.figure(figsize=(4.0, 2.2))
    ax = fig.add_subplot()
    charts.line(ax, df, "day", series, names=names, xlabel="Day", ylabel="APE (%)")
    save.save(fig, OUT, row["name"], row, data_files(row), None)
DRAW["fig_trend"] = fig_trend_wide
'''


def test_acc6_width_4in_blocks(drawn):
    _draw(drawn, mutated(WIDE), targets=["fig_trend"])
    code, res = check()
    assert code == 2 and rules(res) == ["width_mismatch"], res
    f = res["findings"][0]
    assert f["extra"]["width_in"] == pytest.approx(4.0) and f["extra"]["expected_in"] == 3.5


SIX_PT = '''
def fig_trend_small(row):
    sci_style.apply(PROFILE, row["style_overrides"])
    df = plot_data.load_transformed(row, EVID)
    series, names = plot_data.spec_series(row)
    fig, ax = charts.panels(1, 1, width=row["width"])
    charts.line(ax, df, "day", series, names=names, xlabel="Day", ylabel="APE (%)")
    ax.xaxis.label.set_fontsize(6)
    save.save(fig, OUT, row["name"], row, data_files(row), None)
DRAW["fig_trend"] = fig_trend_small
'''


def test_acc6_six_point_text_blocks(drawn):
    _draw(drawn, mutated(SIX_PT), targets=["fig_trend"])
    code, res = check()
    assert code == 2 and rules(res) == ["font_too_small"], res
    assert res["findings"][0]["extra"]["min_pt"] == pytest.approx(6.0)


HEAT_ROW = {
    "name": "fig_heat",
    "kind": "heatmap",
    "question": "四天里两模型的逐日误差怎么分布？",
    "allowed_conclusion": "四天合成样本里当前模型每天的误差都更低。",
    "data": [{"file": "data/synthetic_ape_daily.csv", "columns": ["day", "ape_baseline", "ape_current"],
              "unit": "%", "evidence_keys": []}],
    "transform": {"filter": None, "aggregate": None, "sort": None, "normalize": None},
    "error_bars": None,
    "width": "single",
    "series": [{"name": "Baseline", "role": "baseline", "column": "ape_baseline", "symbol": None},
               {"name": "Current", "role": "proposed", "column": "ape_current", "symbol": None}],
    "emphasis": "逐日误差",
    "style_overrides": [],
    "caption_draft": "Daily APE heatmap.",
}

HEAT = '''
def fig_heat(row, raster_cbar=False):
    sci_style.apply(PROFILE, row["style_overrides"])
    df = plot_data.load_transformed(row, EVID)
    fig, ax = charts.panels(1, 1, width=row["width"])
    im = charts.heatmap(ax, df, "day", {"ape_baseline": "Baseline", "ape_current": "Current"},
                        kind="sequential", colorbar_label="APE (%)", xlabel="Model", ylabel="Day")
    if raster_cbar:
        fig.axes[-1].set_rasterized(True)
    save.save(fig, OUT, row["name"], row, data_files(row), None)
DRAW["fig_heat"] = fig_heat
'''


def test_acc6_heatmap_raster_data_layer_passes(drawn):
    spec_edit(drawn, lambda d: d["figures"].append(HEAT_ROW))
    _draw(drawn, mutated(HEAT), targets=["fig_heat"])
    code, res = check()
    assert (code, rules(res)) == (0, []), res
    e = {f["name"]: f for f in json.loads((drawn / "figures" / "figure_manifest.json").read_text())["figures"]}
    assert e["fig_heat"]["layers"]["raster_allowed"] is True and e["fig_heat"]["layers"]["raster_objects"] >= 1


def test_heatmap_with_rasterized_colorbar_text_blocks(drawn):
    spec_edit(drawn, lambda d: d["figures"].append(HEAT_ROW))
    _draw(drawn, mutated(HEAT.replace("raster_cbar=False", "raster_cbar=True")), targets=["fig_heat"])
    code, res = check()
    assert code == 2 and rules(res) == ["raster_in_text_layer"], res


RASTER_TEXT = '''
def fig_trend_raster(row):
    sci_style.apply(PROFILE, row["style_overrides"])
    df = plot_data.load_transformed(row, EVID)
    series, names = plot_data.spec_series(row)
    fig, ax = charts.panels(1, 1, width=row["width"])
    charts.line(ax, df, "day", series, names=names, xlabel="Day", ylabel="APE (%)")
    WHAT.set_rasterized(True)
    save.save(fig, OUT, row["name"], row, data_files(row), None)
DRAW["fig_trend"] = fig_trend_raster
'''


def test_acc6_data_figure_rasterized_text_blocks(drawn):
    _draw(drawn, mutated(RASTER_TEXT.replace("WHAT", "ax")), targets=["fig_trend"])
    code, res = check()
    assert code == 2, res
    assert "raster_object_forbidden" in rules(res)
    assert {"raster_in_text_layer", "text_not_extractable"} & set(rules(res))


def test_data_figure_rasterized_legend_is_text_in_raster_layer(drawn):
    _draw(drawn, mutated(RASTER_TEXT.replace("WHAT", "ax.get_legend()")), targets=["fig_trend"])
    code, res = check()
    assert code == 2 and sorted(rules(res)) == ["raster_in_text_layer", "raster_object_forbidden"], res


PHOTO_ROW = {
    "name": "fig_photo",
    "kind": "photo",
    "question": "试验台的实物布置是什么样的？",
    "allowed_conclusion": "照片只示意设备布置，不支撑任何数值结论。",
    "width": "single",
    "series": [],
    "emphasis": "设备布置",
    "style_overrides": [],
    "caption_draft": "Photograph of the (synthetic) test bench.",
}

PHOTO = '''
import matplotlib.pyplot as plt
import numpy as np
def fig_photo(row):
    sci_style.apply(PROFILE, row["style_overrides"])
    fig = plt.figure(figsize=(3.5, 2.2))
    ax = fig.add_axes([0, 0, 1, 1])
    h, w = int(round(2.2 * DPI)), int(round(3.5 * DPI))
    yy, xx = np.mgrid[0:h, 0:w]
    ax.imshow((xx + yy) % 255, cmap="gray", interpolation="none", aspect="auto")
    ax.set_axis_off()
    save.save(fig, OUT, row["name"], row, [], None)
DRAW["fig_photo"] = fig_photo
'''


@pytest.mark.parametrize("dpi, want", [(300, (0, [])), (150, (2, ["raster_dpi_low"]))])
def test_acc6_photo_dpi(drawn, dpi, want):
    spec_edit(drawn, lambda d: d["figures"].append(PHOTO_ROW))
    _draw(drawn, mutated(f"DPI = {dpi}\n" + PHOTO), targets=["fig_photo"])
    code, res = check()
    assert (code, rules(res)) == want, res


def test_acc6_override_without_reason_blocks(drawn):
    ov = {"key": "axes.grid", "value": True, "reason": "密集时序需要横向网格辅助读数"}
    spec_edit(drawn, lambda d: fig_row(d, "fig_trend")["style_overrides"].append(ov))
    _draw(drawn, targets=["fig_trend"])
    assert check()[0] == 0  # 有理由的覆盖 → 通过
    spec_edit(drawn, lambda d: fig_row(d, "fig_trend")["style_overrides"][0].update(reason="      "))
    code, res = check()
    assert code == 2 and "override_without_reason" in rules(res), res


UNDECLARED = '''
def fig_trend_grid(row):
    sci_style.apply(PROFILE, [{"key": "axes.grid", "value": True, "reason": "脚本私自加网格线"}])
    df = plot_data.load_transformed(row, EVID)
    series, names = plot_data.spec_series(row)
    fig, ax = charts.panels(1, 1, width=row["width"])
    charts.line(ax, df, "day", series, names=names, xlabel="Day", ylabel="APE (%)")
    save.save(fig, OUT, row["name"], row, data_files(row), None)
DRAW["fig_trend"] = fig_trend_grid
'''


def test_override_not_declared_in_spec_blocks(drawn):
    _draw(drawn, mutated(UNDECLARED), targets=["fig_trend"])
    code, res = check()
    assert code == 2 and rules(res) == ["override_without_reason"], res


# ——————————————————————————— 预期绘图数据 ———————————————————————————

SWAPPED = '''
def fig_trend_swapped(row):
    sci_style.apply(PROFILE, row["style_overrides"])
    df = plot_data.load_transformed(row, EVID)
    fig, ax = charts.panels(1, 1, width=row["width"])
    charts.line(ax, df, "day", {"baseline": "ape_current", "proposed": "ape_baseline"},
                names={"baseline": "Baseline", "proposed": "Current"}, xlabel="Day", ylabel="APE (%)")
    save.save(fig, OUT, row["name"], row, data_files(row), None)
DRAW["fig_trend"] = fig_trend_swapped
'''


def test_plot_data_mismatch_when_y_columns_swapped(drawn):
    _draw(drawn, mutated(SWAPPED), targets=["fig_trend"])
    code, res = check()
    assert code == 2 and rules(res) == ["plot_data_mismatch", "plot_data_mismatch"], res
    assert {f["extra"]["series"] for f in res["findings"]} == {"Baseline", "Current"}


def test_plot_data_mismatch_when_spec_changes_after_drawing(drawn):
    spec_edit(drawn, lambda d: fig_row(d, "fig_trend")["transform"].update(filter="day == 2"))
    code, res = check()
    assert code == 2 and "plot_data_mismatch" in rules(res) and "manifest_mismatch" in rules(res), res


EXTRA_SERIES = '''
def fig_trend_extra(row):
    sci_style.apply(PROFILE, row["style_overrides"])
    df = plot_data.load_transformed(row, EVID)
    series, names = plot_data.spec_series(row)
    fig, ax = charts.panels(1, 1, width=row["width"])
    charts.line(ax, df, "day", {**series, "contrast": "day"}, names={**names, "contrast": "Rogue"},
                xlabel="Day", ylabel="APE (%)")
    save.save(fig, OUT, row["name"], row, data_files(row), None)
DRAW["fig_trend"] = fig_trend_extra
'''


def test_series_not_in_spec_is_plot_data_mismatch(drawn):
    _draw(drawn, mutated(EXTRA_SERIES), targets=["fig_trend"])
    code, res = check()
    assert code == 2 and rules(res) == ["plot_data_mismatch"], res
    assert "Rogue" in res["findings"][0]["message"]


# ——————————————————————————— 系列标注 / 灰度 / 角色色 / 误差带 ———————————————————————————

RAW_LINE = '''
def fig_trend_raw(row):
    sci_style.apply(PROFILE, row["style_overrides"])
    df = plot_data.load_transformed(row, EVID)
    series, names = plot_data.spec_series(row)
    fig, ax = charts.panels(1, 1, width=row["width"])
    charts.line(ax, df, "day", series, names=names, xlabel="Day", ylabel="APE (%)", legend=LEGEND)
    if RAW:
        ax.plot([1, 4], [3, 3])
    save.save(fig, OUT, row["name"], row, data_files(row), None)
DRAW["fig_trend"] = fig_trend_raw
'''


def test_raw_unbound_line_is_series_without_label(drawn):
    _draw(drawn, mutated("LEGEND = True\nRAW = True\n" + RAW_LINE), targets=["fig_trend"])
    code, res = check()
    assert code == 2 and rules(res) == ["series_without_label"], res


def test_series_without_legend_or_direct_label(drawn):
    _draw(drawn, mutated("LEGEND = False\nRAW = False\n" + RAW_LINE), targets=["fig_trend"])
    code, res = check()
    assert code == 2 and rules(res) == ["series_without_label", "series_without_label"], res


PATH_TEXT = '''
from matplotlib import patheffects
def fig_trend_path(row):
    sci_style.apply(PROFILE, row["style_overrides"])
    df = plot_data.load_transformed(row, EVID)
    series, names = plot_data.spec_series(row)
    fig, ax = charts.panels(1, 1, width=row["width"])
    charts.line(ax, df, "day", series, names=names, xlabel="Day", ylabel="APE (%)")
    ax.xaxis.label.set_path_effects([patheffects.withStroke(linewidth=1, foreground="w")])
    save.save(fig, OUT, row["name"], row, data_files(row), None)
DRAW["fig_trend"] = fig_trend_path
'''


def test_text_drawn_as_paths_is_not_extractable(drawn):
    _draw(drawn, mutated(PATH_TEXT), targets=["fig_trend"])
    code, res = check()
    assert code == 2 and rules(res) == ["text_not_extractable"], res


NO_MARKERS = '''
def fig_trend_plain(row):
    sci_style.apply(PROFILE, row["style_overrides"])
    df = plot_data.load_transformed(row, EVID)
    series, names = plot_data.spec_series(row)
    fig, ax = charts.panels(1, 1, width=row["width"])
    charts.line(ax, df, "day", series, names=names, markers=False, xlabel="Day", ylabel="APE (%)")
    save.save(fig, OUT, row["name"], row, data_files(row), None)
DRAW["fig_trend"] = fig_trend_plain
'''


def _roles_baseline_contrast(d):
    fig_row(d, "fig_trend")["series"][1]["role"] = "contrast"


def test_grayscale_low_contrast_warns_without_double_encoding(drawn):
    spec_edit(drawn, _roles_baseline_contrast)  # baseline 灰 L*63 vs contrast 紫红 L*61，线型都是 --
    _draw(drawn, mutated(NO_MARKERS), targets=["fig_trend"])
    code, res = check()
    assert code == 1 and rules(res) == ["grayscale_low_contrast"], res


def test_grayscale_direct_labels_override_suppresses_warning(drawn):
    ov = {"key": "grayscale.direct_labels", "value": True, "reason": "曲线末端直接标注系列名作灰度区分"}

    def edit(d):
        _roles_baseline_contrast(d)
        fig_row(d, "fig_trend")["style_overrides"].append(ov)

    spec_edit(drawn, edit)
    _draw(drawn, mutated(NO_MARKERS), targets=["fig_trend"])
    code, res = check()
    assert (code, rules(res)) == (0, []), res


RECOLOR = '''
def fig_trend_recolor(row):
    sci_style.apply(PROFILE, row["style_overrides"])
    df = plot_data.load_transformed(row, EVID)
    series, names = plot_data.spec_series(row)
    fig, ax = charts.panels(1, 1, width=row["width"])
    lines = charts.line(ax, df, "day", series, names=names, xlabel="Day", ylabel="APE (%)")
    lines["Baseline"].set_color("#E69F00")
    ax.legend()
    save.save(fig, OUT, row["name"], row, data_files(row), None)
DRAW["fig_trend"] = fig_trend_recolor
'''


def test_role_color_inconsistent_across_figures(drawn):
    _draw(drawn, mutated(RECOLOR), targets=["fig_trend"])
    code, res = check()
    assert code == 2 and rules(res) == ["role_color_inconsistent"], res


BAND = '''
def fig_trend_band(row):
    sci_style.apply(PROFILE, row["style_overrides"])
    df = plot_data.load_transformed(row, EVID)
    series, names = plot_data.spec_series(row)
    fig, ax = charts.panels(1, 1, width=row["width"])
    charts.line(ax, df, "day", {"baseline": series["baseline"]}, names=names, legend=False)
    y = df["ape_current"].to_numpy()
    charts.error_band(ax, df["day"].tolist(), y.tolist(), (y - 0.5).tolist(), (y + 0.5).tolist(), "proposed",
                      name="Current", band_kind="CI95")
    ax.set_xlabel("Day")
    ax.set_ylabel("APE (%)")
    ax.legend()
    save.save(fig, OUT, row["name"], row, data_files(row), None)
DRAW["fig_trend"] = fig_trend_band
'''


def test_error_band_without_declared_kind_blocks(drawn):
    _draw(drawn, mutated(BAND), targets=["fig_trend"])
    code, res = check()
    assert code == 2 and rules(res) == ["error_band_mismatch"], res


def test_error_band_with_declared_kind_passes(drawn):
    spec_edit(drawn, lambda d: fig_row(d, "fig_trend").update(
        error_bars={"kind": "CI95", "unit_of_replication": "合成：每日一次"}))
    _draw(drawn, mutated(BAND), targets=["fig_trend"])
    code, res = check()
    assert (code, rules(res)) == (0, []), res


def test_declared_kind_without_band_blocks(drawn):
    spec_edit(drawn, lambda d: fig_row(d, "fig_trend").update(error_bars={"kind": "SD"}))
    _draw(drawn, targets=["fig_trend"])
    code, res = check()
    assert code == 2 and rules(res) == ["error_band_mismatch"], res


# ——————————————————————————— manifest ↔ 盘上 ———————————————————————————

def test_manifest_missing(drawn):
    (drawn / "figures" / "figure_manifest.json").unlink()
    code, res = check()
    assert code == 2 and rules(res) == ["manifest_missing"], res


def test_manifest_entry_missing_but_outputs_on_disk(drawn):
    p = drawn / "figures" / "figure_manifest.json"
    doc = json.loads(p.read_text())
    doc["figures"] = [f for f in doc["figures"] if f["name"] != "fig_trend"]
    p.write_text(json.dumps(doc))
    code, res = check()
    assert code == 2 and rules(res) == ["manifest_missing"], res


def test_figure_missing(drawn):
    (drawn / "figures" / "out" / "fig_trend.png").unlink()
    code, res = check()
    assert code == 2 and rules(res) == ["figure_missing"], res


def test_output_tampered_is_manifest_mismatch(drawn):
    p = drawn / "figures" / "out" / "fig_trend.pdf"
    p.write_bytes(p.read_bytes() + b"\n% tampered\n")
    code, res = check()
    assert code == 2 and set(rules(res)) == {"manifest_mismatch"}, res


def test_data_changed_after_drawing(drawn):
    p = drawn / "evidence" / "data" / "synthetic_ape_daily.csv"
    p.write_text(p.read_text().replace("5.0,2.0", "5.5,2.0"))
    code, res = check()
    assert code == 2 and {"manifest_mismatch", "plot_data_mismatch"} <= set(rules(res)), res


def test_script_changed_without_rerun(drawn):
    p = drawn / "figures" / "src" / "make_figures.py"
    p.write_text(p.read_text() + "\n# edited\n")
    code, res = check()
    assert code == 2 and set(rules(res)) == {"manifest_mismatch"}, res


def test_spec_without_figure(drawn):
    extra = dict(json.loads(json.dumps(HEAT_ROW)), name="fig_extra")
    spec_edit(drawn, lambda d: d["figures"].append(extra))
    code, res = check()
    assert code == 2 and rules(res) == ["spec_without_figure"], res


def test_figure_not_in_spec(drawn):
    shutil.copyfile(drawn / "figures" / "out" / "fig_trend.pdf", drawn / "figures" / "out" / "fig_rogue.pdf")
    code, res = check()
    assert code == 2 and rules(res) == ["figure_not_in_spec"], res


def test_manifest_schema_invalid(drawn):
    p = drawn / "figures" / "figure_manifest.json"
    doc = json.loads(p.read_text())
    del doc["figures"][0]["artists"]
    p.write_text(json.dumps(doc))
    code, res = check()
    assert code == 2 and set(rules(res)) == {"manifest_mismatch"}, res


def test_style_version_mismatch(drawn):
    p = drawn / "figures" / "figure_manifest.json"
    doc = json.loads(p.read_text())
    for f in doc["figures"]:
        if f["name"] == "fig_trend":
            f["style_version"] = "0.9"
    p.write_text(json.dumps(doc))
    code, res = check()
    assert code == 2 and set(rules(res)) == {"style_version_mismatch"}, res
    assert len(res["findings"]) == 2  # 与契约不符 + 同稿不一致


# ——————————————————————————— 执行错误 ———————————————————————————

def test_missing_spec_is_execution_error(drawn):
    (drawn / "figures" / "figure_spec.json").unlink()
    code, res = check()
    assert code == 2 and res["execution_status"] == "error"


def test_missing_profile_is_execution_error(drawn):
    p = drawn / "config" / "paper.json"
    doc = json.loads(p.read_text())
    doc["journal"] = "NOPE"
    p.write_text(json.dumps(doc))
    code, res = check()
    assert code == 2 and res["execution_status"] == "error"
