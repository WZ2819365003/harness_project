"""W7-A · 风格 1.1：`tint`、主题常量、画像 `axes_frame` / `figure_font_cjk_fallback`、契约 1.1 ↔ `STYLE_VERSION`
（计划 `docs/superpowers/plans/2026-09-26-图表样式升级与扩图.md` §二 A2、§六-3/6）。

先红后绿：实现前 `sci_style.tint` / `axes_frame` 都不存在、契约仍是 1.0。
"""
from __future__ import annotations

import json
import re

import matplotlib
import matplotlib.pyplot as plt
import pytest

from figure_kit import sci_style, spec
from figure_kit.spec import contract_version

PROFILE = json.loads(
    (sci_style.CONTRACT_PATH.parents[1] / "journals" / "TII" / "regular_paper" / "initial.json").read_text("utf-8")
)
BOX = {k: v for k, v in PROFILE.items() if k != "axes_frame"}


@pytest.fixture(autouse=True)
def _close_figs():
    yield
    plt.close("all")
    matplotlib.rcdefaults()


# ——————————————————————————— 契约 1.1 ———————————————————————————

def test_style_version_equals_contract_header():
    # W7 升 1.1；W9-3 升 1.2（版式 lint 与复核分级并入契约）。1.1 的条款仍在，见下一条。
    assert sci_style.STYLE_VERSION == contract_version() == "1.2"
    assert sci_style.CONTRACT_PATH.read_text("utf-8").splitlines()[:3] == ["---", "version: 1.2", "---"]


def test_contract_1_1_clauses():
    text = sci_style.CONTRACT_PATH.read_text("utf-8")
    sec = {m.group(1): m.group(0) for m in re.finditer(r"^## ([一二三四五六七八九十]+)、.*?(?=^## |\Z)", text, re.M | re.S)}
    assert "axes_frame" in sec["三"] and "open" in sec["三"] and "figure_font_cjk_fallback" in sec["三"]
    for prim in ("panel", "box", "arrow", "elbow", "sum_node", "matrix_glyph", "sparkline", "timeline",
                 "checklist", "config_table", "dimension", "tint"):
        assert prim in sec["二"], prim
    assert "**C-11" in sec["五"] and "schematic_text_mismatch" in sec["五"]
    assert re.search(r"^7\. \*\*示意图", sec["十二"], re.M)
    assert "axes_frame" in sec["十三"]
    assert "schematic_text_mismatch" in sec["十四"] and "schematic_text_hidden" in sec["十四"]


# ——————————————————————————— tint 与主题常量 ———————————————————————————

@pytest.mark.parametrize("role, amount, want", [
    ("proposed", 0.85, "#D9EAF3"),     # (0,114,178) → 0.15·c + 0.85·255
    ("variant2", 0.85, "#D9F0EA"),     # (0,158,115)
    ("neutral", 0.85, "#D9D9D9"),
    ("baseline", 0.5, "#CCCCCC"),      # (153,153,153)·0.5 + 127.5 = 204
    ("highlight", 0.0, "#D55E00"),
    ("contrast", 1.0, "#FFFFFF"),
])
def test_tint_values(role, amount, want):
    assert sci_style.tint(role, amount) == want


def test_tint_default_amount_and_errors():
    assert sci_style.tint("proposed") == sci_style.tint("proposed", 0.85) == "#D9EAF3"
    with pytest.raises(sci_style.StyleError):
        sci_style.tint("hero")
    for bad in (-0.1, 1.2, True, "0.5"):
        with pytest.raises(sci_style.StyleError):
            sci_style.tint("proposed", bad)


def test_theme_constants():
    assert sci_style.SCHEMATIC_EDGE_PT == 0.6 and sci_style.PANEL_EDGE_PT == 0.5
    assert sci_style.PANEL_EDGE_GRAY == "#BFBFBF" and sci_style.ANNOT_GRAY == "#666666"
    assert (sci_style.PANEL_LABEL_PT, sci_style.NODE_FONT_PT, sci_style.ANNOT_FONT_PT) == (10.0, 8.0, 7.0)
    allowed = sci_style.schematic_text_colors()
    assert sci_style.INK in allowed and sci_style.ANNOT_GRAY in allowed
    assert set(sci_style.ROLE_COLORS.values()) <= allowed and "#FFFFFF" not in allowed


# ——————————————————————————— axes_frame ———————————————————————————

def test_axes_frame_default_is_box():
    info = sci_style.apply(BOX)
    rc = matplotlib.rcParams
    assert info.axes_frame == "box"
    assert all(rc[f"axes.spines.{s}"] for s in ("left", "right", "top", "bottom"))
    assert rc["xtick.top"] and rc["ytick.right"]
    assert rc["xtick.direction"] == "in" and rc["ytick.direction"] == "in" and rc["axes.grid"] is False


def test_axes_frame_open_rc():
    info = sci_style.apply({**BOX, "axes_frame": "open"})
    rc = matplotlib.rcParams
    assert info.axes_frame == "open"
    assert rc["axes.spines.top"] is False and rc["axes.spines.right"] is False
    assert rc["axes.spines.left"] is True and rc["axes.spines.bottom"] is True
    assert rc["xtick.top"] is False and rc["ytick.right"] is False
    assert rc["xtick.direction"] == "out" and rc["ytick.direction"] == "out"
    assert rc["axes.grid"] is True and rc["axes.grid.axis"] == "y"
    assert rc["grid.linewidth"] == 0.4 and matplotlib.colors.to_hex(rc["grid.color"]).upper() == "#D9D9D9"
    assert rc["axes.axisbelow"] is True
    sci_style.assert_rc_untouched(info)


def test_tii_profile_uses_open_frame():
    assert PROFILE["axes_frame"] == "open"
    assert sci_style.apply(PROFILE).axes_frame == "open"


def test_overrides_still_win_over_the_frame():
    ov = [{"key": "axes.grid", "value": False, "reason": "热力图式的图不要网格线"}]
    sci_style.apply({**BOX, "axes_frame": "open"}, ov)
    assert matplotlib.rcParams["axes.grid"] is False


def test_bad_axes_frame_is_a_style_error():
    with pytest.raises(sci_style.StyleError, match="axes_frame"):
        sci_style.apply({**BOX, "axes_frame": "half"})


# ——————————————————————————— 中文回退链（§六-6） ———————————————————————————

def test_cjk_fallback_default_empty_keeps_single_family():
    info = sci_style.apply(BOX)
    assert matplotlib.rcParams["font.family"] == ["serif"] and info.cjk_fallback == ()


def test_cjk_fallback_is_added_to_font_family():
    info = sci_style.apply({**BOX, "figure_font_cjk_fallback": ["Songti SC"]})
    assert matplotlib.rcParams["font.family"] == ["serif", "Songti SC"]
    assert info.cjk_fallback == ("Songti SC",)
    with pytest.raises(sci_style.StyleError):
        sci_style.apply({**BOX, "figure_font_cjk_fallback": "Songti SC"})


def test_cjk_fallback_names_join_the_allowed_font_set():
    name = "GHIJYL+STSongti-SC-Regular"
    assert not spec.font_allowed(name, "serif")
    extra = sci_style.cjk_font_keys(["Songti SC"])
    if not any(k.startswith("stsongti") for k in extra):
        pytest.skip("本机没装 Songti SC")
    assert spec.font_allowed(name, "serif", extra)
    assert spec.font_allowed("TimesNewRomanPSMT", "serif", extra)
