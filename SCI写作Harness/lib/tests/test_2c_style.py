"""2C · 风格（`figure_kit.sci_style`；契约 §三、§四、§九）与原语的约束（契约 C-03 / C-05 / C-06 / C-07）。

每条规矩一正一反：主题默认值、Times 回退链、版本 = 契约、覆盖白名单与理由、rcParams 越权改动 → 抛错。
"""
from __future__ import annotations

import json
import warnings

import matplotlib
import matplotlib.pyplot as plt
import pandas as pd
import pytest

from figure_kit import charts, save, sci_style
from figure_kit.spec import contract_version

PROFILE = json.loads(
    (sci_style.CONTRACT_PATH.parents[1] / "journals" / "TII" / "regular_paper" / "initial.json").read_text("utf-8")
)
#: 画像缺省轴框 `box`（契约 1.1 §三）。TII 画像自 W7 起是 `open`；四边框 / 刻度朝内 / 网格关的断言用这一份。
BOX_PROFILE = {k: v for k, v in PROFILE.items() if k != "axes_frame"}


@pytest.fixture(autouse=True)
def _close_figs():
    yield
    plt.close("all")
    matplotlib.rcdefaults()


def test_style_version_equals_contract_header():
    assert sci_style.STYLE_VERSION == contract_version() == "1.2"


def test_contract_version_mismatch_refuses_to_apply(monkeypatch):
    monkeypatch.setattr(sci_style, "STYLE_VERSION", "0.9")
    with pytest.raises(sci_style.StyleContractMismatch):
        sci_style.apply(PROFILE)


def test_theme_defaults_follow_the_contract():
    info = sci_style.apply(BOX_PROFILE)
    rc = matplotlib.rcParams
    assert info.style_version == "1.2" and info.family_kind == "serif" and info.axes_frame == "box"
    assert rc["font.family"] == ["serif"]
    assert rc["font.serif"][0] == info.font_family
    assert rc["font.size"] == 8 and rc["axes.labelsize"] == 8 and rc["legend.fontsize"] == 8
    assert rc["axes.linewidth"] == 0.75
    assert all(rc[f"axes.spines.{s}"] for s in ("left", "right", "top", "bottom"))
    assert rc["xtick.direction"] == "in" and rc["ytick.direction"] == "in"
    assert rc["axes.grid"] is False
    assert rc["legend.frameon"] is False
    assert rc["pdf.fonttype"] == 42
    assert rc["savefig.dpi"] == 600
    assert info.column_width_in == 3.5 and info.double_column_width_in == 7.16


def test_times_fallback_chain_order_and_warning(monkeypatch):
    font, chain, warns = sci_style.resolve_font("serif")
    assert chain[0] == font and font in sci_style.FONT_CHAINS["serif"]
    # 反例：只装了兜底字体 → 告警（检查器会判 font_family_mismatch）
    monkeypatch.setattr(sci_style, "_installed_font_names", lambda: {"DejaVu Serif"})
    font, chain, warns = sci_style.resolve_font("serif")
    assert font == "DejaVu Serif" and warns and "font_family_mismatch" in warns[0]


def test_profile_without_font_family_is_an_error():
    # 2F：TII 画像已登记 figure_font_family（2C 裁决 7，fable 11:12 加），「没有」要先把它拿掉
    bare = {k: v for k, v in PROFILE.items() if k != "figure_font_family"}
    with pytest.raises(sci_style.StyleError):
        sci_style.apply({**bare, "template": "elsarticle"})
    info = sci_style.apply({**PROFILE, "template": "elsarticle", "figure_font_family": "serif"})
    assert info.family_kind == "serif"


def test_column_width_from_profile():
    assert sci_style.column_width(PROFILE, "single") == 3.5
    assert sci_style.column_width(PROFILE, "double") == 7.16
    with pytest.raises(sci_style.StyleError):
        sci_style.column_width({"column_width_in": None}, "single")
    with pytest.raises(sci_style.StyleError):
        sci_style.column_width(PROFILE, "triple")


def test_role_palette_is_okabe_ito_with_double_encoding():
    assert sci_style.ROLE_COLORS["proposed"] == "#0072B2"
    assert set(sci_style.ROLE_COLORS) == set(sci_style.ROLES)
    styles = [sci_style.role_style(r) for r in sci_style.ROLES]
    # 任意两角色至少在线型或标记上不同（灰度双编码的前提）
    for i, a in enumerate(styles):
        for b in styles[i + 1:]:
            assert (a["linestyle"], a["marker"]) != (b["linestyle"], b["marker"])
    with pytest.raises(sci_style.StyleError):
        sci_style.role_style("hero")


# —— 覆盖：白名单 + 理由 ——

def test_override_without_reason_is_refused():
    with pytest.raises(sci_style.OverrideError, match="理由"):
        sci_style.apply(PROFILE, [{"key": "axes.grid", "value": True, "reason": "   "}])
    with pytest.raises(sci_style.OverrideError, match="理由"):
        sci_style.apply(PROFILE, [{"key": "axes.grid", "value": True}])


def test_override_outside_whitelist_or_range_is_refused():
    with pytest.raises(sci_style.OverrideError, match="白名单"):
        sci_style.apply(PROFILE, [{"key": "pdf.fonttype", "value": 3, "reason": "想用 Type 3 字体"}])
    with pytest.raises(sci_style.OverrideError, match="范围"):
        sci_style.apply(PROFILE, [{"key": "font.size", "value": 6, "reason": "塞更多刻度标签"}])


def test_valid_override_is_applied_and_recorded_then_reset():
    ov = [{"key": "axes.grid", "value": True, "reason": "密集时序需要横向网格辅助读数"}]
    info = sci_style.apply(BOX_PROFILE, ov)
    assert matplotlib.rcParams["axes.grid"] is True
    assert info.overrides_applied == tuple(ov)
    info2 = sci_style.apply(BOX_PROFILE)  # 下一张图不继承上一张的覆盖
    assert matplotlib.rcParams["axes.grid"] is False and info2.overrides_applied == ()


# —— rcParams 越权改动 ——

def _tiny_fig():
    fig, ax = charts.panels(1, 1, width="single")
    ax.plot([0, 1], [0, 1])
    return fig


def test_rcparams_untouched_passes():
    sci_style.apply(PROFILE)
    _tiny_fig()
    sci_style.assert_rc_untouched()  # 不抛


def test_rcparams_tampered_after_apply_raises(tmp_path):
    sci_style.apply(PROFILE)
    fig = _tiny_fig()
    matplotlib.rcParams["font.size"] = 6
    with pytest.raises(sci_style.RcParamsTampered, match="font.size"):
        sci_style.assert_rc_untouched()
    row = {"name": "fig_x", "kind": "line", "series": [], "data": []}
    with pytest.raises(sci_style.RcParamsTampered):
        save.save(fig, tmp_path / "out", "fig_x", row, [], [])
    assert not (tmp_path / "out" / "fig_x.pdf").exists()


def test_save_without_apply_is_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(sci_style, "_ACTIVE", None)
    fig = plt.figure(figsize=(3.5, 2))
    with pytest.raises(sci_style.StyleError, match="apply"):
        save.save(fig, tmp_path, "fig_x", {"name": "fig_x", "kind": "line"}, [], [])


# —— 原语约束 ——

DF = pd.DataFrame({"m": ["a", "b", "c"], "v": [3.0, 2.0, 1.0], "w": [1.0, 2.0, 2.5]})


def test_bar_tight_ylim_requires_note():
    sci_style.apply(PROFILE)
    fig, ax = charts.panels(1, 1)
    with pytest.raises(ValueError, match="ylim_note"):
        charts.grouped_bar(ax, DF, "m", {"proposed": "v"}, ylim="tight", ylabel="MAPE (%)")
    fig, ax = charts.panels(1, 1)
    charts.grouped_bar(ax, DF, "m", {"proposed": "v"}, ylim="tight", ylim_note="axis not from 0", ylabel="MAPE (%)")
    assert "axis not from 0" in ax.get_ylabel()


def test_bar_annotation_only_up_to_eight_bars():
    sci_style.apply(PROFILE)
    many = pd.DataFrame({"m": list("abcde"), "v": [1.0] * 5, "w": [2.0] * 5})
    fig, ax = charts.panels(1, 1)
    with pytest.raises(ValueError, match="8"):
        charts.grouped_bar(ax, many, "m", {"proposed": "v", "baseline": "w"}, annotate=True)
    fig, ax = charts.panels(1, 1)
    charts.grouped_bar(ax, DF, "m", {"proposed": "v", "baseline": "w"}, annotate=True)
    assert len(ax.texts) == 6


def test_bar_default_black_edge_and_role_hatch():
    sci_style.apply(PROFILE)
    fig, ax = charts.panels(1, 1)
    charts.grouped_bar(ax, DF, "m", {"proposed": "v", "baseline": "w"})
    rects = ax.patches
    assert all(abs(r.get_linewidth() - sci_style.BAR_EDGE_PT) < 1e-9 for r in rects)
    assert {r.get_hatch() for r in rects if r.get_gid() == "series:w"} == {"//"}


def test_more_than_four_lines_warns():
    sci_style.apply(PROFILE)
    df = pd.DataFrame({"x": [1, 2], **{c: [1.0, 2.0] for c in "abcde"}})
    fig, ax = charts.panels(1, 1)
    with pytest.warns(UserWarning, match="C-05"):
        charts.line(ax, df, "x", dict(zip(["proposed", "baseline", "variant1", "variant2", "contrast"], "abcde")))
    fig, ax = charts.panels(1, 1)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        charts.line(ax, df, "x", {"proposed": "a", "baseline": "b"})


def test_error_band_requires_declared_kind():
    sci_style.apply(PROFILE)
    fig, ax = charts.panels(1, 1)
    with pytest.raises(ValueError, match="C-06"):
        charts.error_band(ax, [1, 2], [1, 2], [0.5, 1.5], [1.5, 2.5], "proposed", name="P", band_kind="2sigma")
    ln, band = charts.error_band(ax, [1, 2], [1, 2], [0.5, 1.5], [1.5, 2.5], "proposed", name="P", band_kind="CI95")
    assert ln.get_gid() == "series:P" and band.get_gid() == "band:P" and "95% CI" in band.get_label()


def test_panels_width_comes_from_profile_and_labels_are_uniform():
    sci_style.apply(PROFILE)
    fig, axes = charts.panels(1, 2, width="double")
    assert abs(fig.get_size_inches()[0] - 7.16) < 1e-9
    assert [ax.get_title(loc="left") for ax in axes.flat] == ["(a)", "(b)"]
