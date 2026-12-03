#!/usr/bin/env python3
"""期刊图风格（切片 2 §3C；`assets/contracts/图表风格契约.md` §三–§四、§九）。

出图脚本**只经这里**定风格：

```python
from figure_kit import sci_style, charts, save
info = sci_style.apply(profile, spec_row["style_overrides"])   # 每张图画之前调一次
fig, ax = charts.panels(1, 1, width=spec_row["width"])
...
save.save(fig, OUT, spec_row["name"], spec_row, data_files, None)
```

- `apply(profile, overrides=())`：`rcdefaults()` → 主题默认 → 白名单覆盖（每项必须带理由）→ rcParams 快照。
  返回 `StyleInfo`（风格版本、实际字体、列宽、生效覆盖、告警）。
- **禁止调用方直接改 rcParams**：`save()` 用 `assert_rc_untouched()` 比对快照，越权改动 → `RcParamsTampered`。
- 角色色板（Okabe-Ito）+ 线型 / 标记 / 纹理双编码：`ROLE_COLORS`、`ROLE_LINESTYLES`、`ROLE_MARKERS`、
  `ROLE_HATCHES`、`role_style(role)`。
- `column_width(profile, "single"|"double")`：画像列宽（英寸）。
- `STYLE_VERSION` 必须等于契约头部 `version`（`contract_version()` 读契约；不等 → `apply()` 抛
  `StyleContractMismatch`：契约升了版而实现没跟上，画出来的图版本号会撒谎）。
- W7（契约 1.1）：主题常量（墨色 `INK`、纸色 `PAPER`、注释灰 `ANNOT_GRAY`、面板框灰 `PANEL_EDGE_GRAY`、
  网格灰 `GRID_GRAY`、示意图线宽 / 三级字号）与 `tint(role, amount=0.85)`（角色色与白线性混合，示意图填充 /
  阴影窗用）——**色值只在本模块出现**，`charts` / `schematic` 与出图脚本一律经这里取色。
- 画像键 `axes_frame: "box" | "open"`（缺省 `box`，契约 §三）与 `figure_font_cjk_fallback`（列表，缺省空；
  非空时并进 `font.family` 作逐字回退，并入检查器的字体允许集合，契约 §六）。
- 契约 1.2（W9-3）：本模块的画法不变；版本号随契约升（版式 lint 与复核分级并入契约，旧图全部重画）。
"""
from __future__ import annotations

import math
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

import matplotlib

matplotlib.use("Agg", force=False)
import matplotlib as mpl  # noqa: E402
from cycler import cycler  # noqa: E402
from matplotlib import font_manager  # noqa: E402

from . import spec as _spec  # noqa: E402

__all__ = [
    "STYLE_VERSION",
    "CONTRACT_PATH",
    "ROLES",
    "ROLE_COLORS",
    "ROLE_LINESTYLES",
    "ROLE_MARKERS",
    "ROLE_HATCHES",
    "FONT_CHAINS",
    "BASE_FONT_PT",
    "MIN_FONT_PT",
    "AXES_LINEWIDTH_PT",
    "LINE_WIDTH_PT",
    "BAR_EDGE_PT",
    "INK",
    "PAPER",
    "ANNOT_GRAY",
    "PANEL_EDGE_GRAY",
    "GRID_GRAY",
    "SCHEMATIC_EDGE_PT",
    "PANEL_EDGE_PT",
    "GRID_LINEWIDTH_PT",
    "PANEL_LABEL_PT",
    "NODE_FONT_PT",
    "ANNOT_FONT_PT",
    "TINT_AMOUNT",
    "AXES_FRAMES",
    "OVERRIDABLE_KEYS",
    "StyleError",
    "OverrideError",
    "RcParamsTampered",
    "StyleContractMismatch",
    "StyleInfo",
    "contract_version",
    "font_family_kind",
    "resolve_font",
    "column_width",
    "role_style",
    "tint",
    "lightness",
    "ink_on",
    "schematic_text_colors",
    "cjk_font_keys",
    "apply",
    "active",
    "assert_rc_untouched",
    "rc_snapshot",
]

#: 本实现对应的契约版本。**必须**等于 `图表风格契约.md` 头部 `version`。
#: 1.2（W9-3，2026-09-27）：版式 lint（§十六，`save()` 记 manifest `layout`、控制器 lint 不过不同步）与 `layout_allow`（§九）、
#: 复核分级判据（§十二）并入契约——什么样的图能过 S4 变了，1.1 的图一律 `style_version_mismatch` 重画。
STYLE_VERSION = "1.2"

CONTRACT_PATH: Path = _spec.CONTRACT_PATH

ROLES: tuple[str, ...] = ("proposed", "baseline", "variant1", "variant2", "contrast", "highlight", "neutral")

#: Okabe & Ito (2008) 色盲安全色板 + 中性灰（契约 §四）。
ROLE_COLORS: dict[str, str] = {
    "proposed": "#0072B2",
    "baseline": "#999999",
    "variant1": "#56B4E9",
    "variant2": "#009E73",
    "contrast": "#CC79A7",
    "highlight": "#D55E00",
    "neutral": "#000000",
}
ROLE_LINESTYLES: dict[str, str] = {
    "proposed": "-", "baseline": "--", "variant1": "-.", "variant2": ":",
    "contrast": "--", "highlight": "-", "neutral": ":",
}
ROLE_MARKERS: dict[str, str] = {
    "proposed": "o", "baseline": "s", "variant1": "^", "variant2": "v",
    "contrast": "D", "highlight": "*", "neutral": "x",
}
#: 柱图纹理；`None` = 实心无纹理。
ROLE_HATCHES: dict[str, str | None] = {
    "proposed": None, "baseline": "//", "variant1": "\\\\", "variant2": "..",
    "contrast": "xx", "highlight": "oo", "neutral": "--",
}

#: 字体回退链（契约 §三）。`serif` 链前四个在允许集合（契约 §六），`DejaVu Serif` 只是兜底。
FONT_CHAINS: dict[str, tuple[str, ...]] = {
    "serif": ("Times New Roman", "Nimbus Roman", "TeX Gyre Termes", "STIX Two Text", "DejaVu Serif"),
    "sans": ("Helvetica", "Arial", "Nimbus Sans", "TeX Gyre Heros", "DejaVu Sans"),
}
_FALLBACK_ONLY = {"DejaVu Serif", "DejaVu Sans"}
#: 画像模板 → 字体族。
TEMPLATE_FAMILY: dict[str, str] = {"IEEEtran": "serif"}

BASE_FONT_PT = 8.0
MIN_FONT_PT = 7.0
AXES_LINEWIDTH_PT = 0.75
LINE_WIDTH_PT = 1.0
BAR_EDGE_PT = 0.6

# —— 主题常量（契约 1.1 §二 / §三；W7 示意图与数据图共用）——
#: 墨色：文字、轴线、箭头、柱边。
INK = "#000000"
#: 纸色：底色、柱内反白字、边标签衬底。
PAPER = "#FFFFFF"
#: 注释灰：示意图注释（刻度、图元说明）。
ANNOT_GRAY = "#666666"
#: 面板框灰（示意图 `panel` 的淡框）。
PANEL_EDGE_GRAY = "#BFBFBF"
#: 画像 `axes_frame=open` 的横向网格色。
GRID_GRAY = "#D9D9D9"
#: 示意图描边 / 箭头线宽、面板框线宽、open 网格线宽（pt）。
SCHEMATIC_EDGE_PT = 0.6
PANEL_EDGE_PT = 0.5
GRID_LINEWIDTH_PT = 0.4
#: 示意图三级字号：面板字母（粗体）/ 节点 / 注释（pt）。
PANEL_LABEL_PT = 10.0
NODE_FONT_PT = 8.0
ANNOT_FONT_PT = 7.0
#: `tint()` 缺省混白比例。
TINT_AMOUNT = 0.85
#: 画像 `axes_frame` 取值（契约 §三）。
AXES_FRAMES: tuple[str, ...] = ("box", "open")
#: `axes_frame=open` 的主题项（去上 / 右框、刻度朝外、浅横网格、网格在数据之下）。
_OPEN_FRAME: dict[str, Any] = {
    "axes.spines.top": False,
    "axes.spines.right": False,
    "xtick.top": False,
    "ytick.right": False,
    "xtick.direction": "out",
    "ytick.direction": "out",
    "axes.grid": True,
    "axes.grid.axis": "y",
    "grid.linewidth": GRID_LINEWIDTH_PT,
    "grid.color": GRID_GRAY,
    "axes.axisbelow": True,
}


class StyleError(RuntimeError):
    """风格无法按契约施加（画像缺字段、字体族未声明等）。"""


class OverrideError(StyleError):
    """图级覆盖不合法：无理由、键不在白名单、值越界。"""


class RcParamsTampered(StyleError):
    """`apply()` 之后有人直接改了 rcParams。"""


class StyleContractMismatch(StyleError):
    """`STYLE_VERSION` 与契约头部 `version` 不一致。"""


# ——————————————————————————— 契约版本 ———————————————————————————

def contract_version(path: Path | None = None) -> str:
    """读 `图表风格契约.md` 头部的 `version: X`（实现在 `figure_kit.spec`，检查器不必导入 matplotlib）。"""
    try:
        return _spec.contract_version(path)
    except _spec.SpecError as exc:
        raise StyleError(str(exc)) from exc


# ——————————————————————————— 覆盖白名单 ———————————————————————————

def _bool(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    raise OverrideError(f"要布尔值，得到 {v!r}")


def _range(lo: float, hi: float):
    def check(v: Any) -> float:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise OverrideError(f"要数值，得到 {v!r}")
        if not (lo <= float(v) <= hi):
            raise OverrideError(f"值 {v} 超出允许范围 [{lo}, {hi}]")
        return float(v)
    return check


def _choice(*opts: str):
    def check(v: Any) -> str:
        if v not in opts:
            raise OverrideError(f"值 {v!r} 不在 {list(opts)} 里")
        return v
    return check


def _legend_loc(v: Any) -> str:
    valid = {
        "best", "upper right", "upper left", "lower left", "lower right", "right",
        "center left", "center right", "lower center", "upper center", "center",
    }
    if v not in valid:
        raise OverrideError(f"legend.loc 值 {v!r} 不合法")
    return v


#: 可覆盖的键与值校验（契约 §九）。`grayscale.*` 是契约级键，不进 rcParams。
OVERRIDABLE_KEYS: dict[str, Any] = {
    "axes.spines.top": _bool,
    "axes.spines.right": _bool,
    "xtick.top": _bool,
    "ytick.right": _bool,
    "axes.grid": _bool,
    "axes.grid.axis": _choice("x", "y", "both"),
    "grid.linewidth": _range(0.25, 0.75),
    "grid.linestyle": _choice("-", "--", ":", "-."),
    "legend.loc": _legend_loc,
    "lines.linewidth": _range(0.75, 1.5),
    "lines.markersize": _range(2.0, 6.0),
    "font.size": _range(7.0, 10.0),
    "xtick.direction": _choice("in", "out", "inout"),
    "ytick.direction": _choice("in", "out", "inout"),
    "axes.xmargin": _range(0.0, 0.2),
    "axes.ymargin": _range(0.0, 0.2),
    "grayscale.direct_labels": _bool,
}
_CONTRACT_KEYS = {"grayscale.direct_labels"}
_FONT_SIZE_KEYS = ("font.size", "axes.labelsize", "axes.titlesize", "xtick.labelsize",
                   "ytick.labelsize", "legend.fontsize", "figure.titlesize")


def _normalize_overrides(overrides: Iterable[Mapping[str, Any]] | None) -> tuple[dict[str, Any], ...]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, ov in enumerate(overrides or ()):
        if not isinstance(ov, Mapping):
            raise OverrideError(f"style_overrides[{i}] 不是对象：{ov!r}")
        key = ov.get("key")
        if not isinstance(key, str) or not key:
            raise OverrideError(f"style_overrides[{i}] 缺 key")
        reason = ov.get("reason")
        if not isinstance(reason, str) or len(reason.strip()) < 5:
            raise OverrideError(
                f"style_overrides[{i}]（{key}）没有理由或理由太短（去空白后至少 5 个字符）："
                f"图级覆盖必须说清依据（契约 §九）"
            )
        if "value" not in ov:
            raise OverrideError(f"style_overrides[{i}]（{key}）缺 value")
        if key not in OVERRIDABLE_KEYS:
            raise OverrideError(
                f"style_overrides[{i}] 的键 {key!r} 不在可覆盖白名单里（契约 §九）："
                f"{', '.join(sorted(OVERRIDABLE_KEYS))}"
            )
        if key in seen:
            raise OverrideError(f"style_overrides 里 {key!r} 出现两次")
        seen.add(key)
        try:
            OVERRIDABLE_KEYS[key](ov["value"])
        except OverrideError as exc:
            raise OverrideError(f"style_overrides[{i}]（{key}）：{exc}") from None
        # 记原值（与规格逐字相等，检查器按值比对规格声明）；施加时再按校验器规范化。
        out.append({"key": key, "value": ov["value"], "reason": reason})
    return tuple(out)


# ——————————————————————————— 字体 ———————————————————————————

def font_family_kind(profile: Mapping[str, Any]) -> str:
    """画像 → 字体族（`serif` / `sans`）。`IEEEtran` → serif；其余模板须在画像写 `figure_font_family`。"""
    template = profile.get("template")
    if template in TEMPLATE_FAMILY:
        return TEMPLATE_FAMILY[template]
    fam = profile.get("figure_font_family")
    if fam in FONT_CHAINS:
        return fam
    raise StyleError(
        f"画像模板 {template!r} 没有登记图字体族；在画像里写 `figure_font_family: serif|sans`"
    )


def _installed_font_names() -> set[str]:
    return {f.name for f in font_manager.fontManager.ttflist}


def _cjk_fallback(profile: Mapping[str, Any]) -> tuple[str, ...]:
    v = profile.get("figure_font_cjk_fallback")
    if v is None:
        return ()
    if not isinstance(v, (list, tuple)) or not all(isinstance(x, str) and x.strip() for x in v):
        raise StyleError(f"画像 figure_font_cjk_fallback 必须是字体名列表，得到 {v!r}")
    return tuple(x.strip() for x in v)


def cjk_font_keys(names: Iterable[str]) -> tuple[str, ...]:
    """中文回退字体族名 → 允许集合的键（契约 §六，`figure_kit.spec.font_key` 口径）。

    PDF 里嵌的是 PostScript 名（`Songti SC` → `STSongti-SC-Regular`），所以同时收族名本身与本机该族所有字面的
    PostScript 名。没装的族只收族名（检查器照样按名比对）。
    """
    from matplotlib import ft2font

    from .spec import font_key

    keys: list[str] = []
    for name in names:
        keys.append(font_key(name))
        for e in font_manager.fontManager.ttflist:
            if e.name != name:
                continue
            try:
                ps = ft2font.FT2Font(e.fname, face_index=int(getattr(e, "index", 0) or 0)).postscript_name
            except Exception:  # noqa: BLE001 —— 读不了的字体文件不影响其余
                continue
            keys.append(font_key(ps))
    return tuple(dict.fromkeys(k for k in keys if k))


def resolve_font(kind: str) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    """回退链上第一个已安装的字体 → `(选中字体, 从它起的链, 告警)`。"""
    chain = FONT_CHAINS[kind]
    installed = _installed_font_names()
    warns: list[str] = []
    for i, name in enumerate(chain):
        if name in installed:
            if name in _FALLBACK_ONLY:
                warns.append(
                    f"回退链 {' → '.join(chain[:-1])} 都没装，落到兜底字体 {name}："
                    f"检查器会判 font_family_mismatch（契约 §六）"
                )
            return name, chain[i:], tuple(warns)
    warns.append(f"回退链 {' → '.join(chain)} 一个都没装；matplotlib 会用默认字体")
    return chain[-1], chain, tuple(warns)


# ——————————————————————————— 画像量 ———————————————————————————

def column_width(profile: Mapping[str, Any], width: str) -> float:
    """画像列宽（英寸）：`single` → `column_width_in`，`double` → `double_column_width_in`。"""
    key = {"single": "column_width_in", "double": "double_column_width_in"}.get(width)
    if key is None:
        raise StyleError(f"width 只能是 single / double，得到 {width!r}")
    v = profile.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
        raise StyleError(f"画像缺 {key}（或不是正数）：{v!r}")
    return float(v)


def _rgb255(color: str) -> tuple[int, int, int]:
    s = color.strip().lstrip("#")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def tint(role: str, amount: float = TINT_AMOUNT) -> str:
    """角色色与白按 `amount` 线性混合（sRGB 分量逐个 `c·(1−a) + 255·a`，四舍五入），返回 `#RRGGBB`。

    `amount=0` = 角色色本身，`1` = 纯白；缺省 0.85（示意图节点填充、阴影窗）。未知角色 / 越界 → `StyleError`。
    """
    if role not in ROLE_COLORS:
        raise StyleError(f"未知角色 {role!r}（只有 {', '.join(ROLES)}）")
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not (0.0 <= float(amount) <= 1.0):
        raise StyleError(f"tint 的 amount 要在 [0, 1]，得到 {amount!r}")
    a = float(amount)
    out = []
    for c in _rgb255(ROLE_COLORS[role]):
        v = c * (1.0 - a) + 255.0 * a
        out.append(min(255, max(0, int(math.floor(v + 0.5)))))
    return "#{:02X}{:02X}{:02X}".format(*out)


def lightness(color: str) -> float:
    """CIE 1976 L*（与 `pdf_kit.grayscale.lightness` 同口径）。"""
    from pdf_kit.grayscale import lightness as _l

    return _l(color)


def ink_on(color: str) -> str:
    """压在 `color` 填充上的文字色：暗底（L* < 60）用纸色反白，亮底用墨色。"""
    return PAPER if lightness(color) < 60.0 else INK


def schematic_text_colors() -> frozenset[str]:
    """示意图文字允许的颜色（契约 §五 C-11、§六-1b）：墨色、注释灰、角色色。其余（含白字、半透明）→
    `schematic_text_hidden`。"""
    return frozenset({INK, ANNOT_GRAY, *ROLE_COLORS.values()})


def role_style(role: str) -> dict[str, Any]:
    """角色 → `{color, linestyle, marker, hatch}`。未知角色 → `StyleError`。"""
    if role not in ROLE_COLORS:
        raise StyleError(f"未知角色 {role!r}（只有 {', '.join(ROLES)}）")
    return {
        "color": ROLE_COLORS[role],
        "linestyle": ROLE_LINESTYLES[role],
        "marker": ROLE_MARKERS[role],
        "hatch": ROLE_HATCHES[role],
    }


# ——————————————————————————— rcParams 快照 ———————————————————————————

_SNAPSHOT_EXCLUDE_PREFIXES = (
    "backend", "interactive", "keymap.", "toolbar", "webagg.", "tk.", "macosx.",
    "figure.max_open_warning", "timezone", "savefig.directory",
)


def rc_snapshot() -> dict[str, Any]:
    """影响产物的 rcParams 拷贝（排除后端、交互、快捷键等）。"""
    snap: dict[str, Any] = {}
    for k, v in mpl.rcParams.items():
        if k.startswith(_SNAPSHOT_EXCLUDE_PREFIXES):
            continue
        snap[k] = list(v) if isinstance(v, list) else v
    return snap


def _diff_snapshot(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[str]:
    out: list[str] = []
    for k in sorted(set(before) | set(after)):
        a, b = before.get(k, "<无>"), after.get(k, "<无>")
        try:
            same = a == b
            if not isinstance(same, bool):
                same = bool(getattr(same, "all", lambda: same)())
        except Exception:  # noqa: BLE001 —— 比不了就当变了
            same = False
        if not same:
            out.append(f"{k}: {a!r} → {b!r}")
    return out


# ——————————————————————————— 施加 ———————————————————————————

@dataclass(frozen=True)
class StyleInfo:
    """`apply()` 的结果；`save()` 从这里取风格版本、字体、覆盖与快照。"""

    style_version: str
    family_kind: str
    font_family: str
    font_chain: tuple[str, ...]
    base_font_pt: float
    column_width_in: float
    double_column_width_in: float
    overrides_applied: tuple[dict[str, Any], ...]
    contract_flags: dict[str, Any]
    warnings: tuple[str, ...]
    profile: dict[str, Any] = field(repr=False)
    snapshot: dict[str, Any] = field(repr=False, compare=False)
    axes_frame: str = "box"
    cjk_fallback: tuple[str, ...] = ()

    def width_in(self, width: str) -> float:
        return self.column_width_in if width == "single" else self.double_column_width_in


_ACTIVE: StyleInfo | None = None


def _theme(kind: str, chain: tuple[str, ...], base: float) -> dict[str, Any]:
    rc: dict[str, Any] = {
        "font.family": kind,
        f"font.{kind}": list(chain),
        "font.size": base,
        "axes.labelsize": base,
        "axes.titlesize": base,
        "xtick.labelsize": base,
        "ytick.labelsize": base,
        "legend.fontsize": base,
        "figure.titlesize": base,
        "legend.title_fontsize": base,
        "mathtext.fontset": "stix" if kind == "serif" else "dejavusans",
        "axes.unicode_minus": True,
        "axes.linewidth": AXES_LINEWIDTH_PT,
        "xtick.major.width": AXES_LINEWIDTH_PT,
        "ytick.major.width": AXES_LINEWIDTH_PT,
        "xtick.minor.width": 0.5,
        "ytick.minor.width": 0.5,
        "xtick.major.size": 3.0,
        "ytick.major.size": 3.0,
        "xtick.minor.size": 1.5,
        "ytick.minor.size": 1.5,
        "xtick.direction": "in",
        "ytick.direction": "in",
        "xtick.top": True,
        "ytick.right": True,
        "axes.spines.left": True,
        "axes.spines.right": True,
        "axes.spines.top": True,
        "axes.spines.bottom": True,
        "axes.grid": False,
        "axes.edgecolor": INK,
        "axes.labelcolor": INK,
        "xtick.color": INK,
        "ytick.color": INK,
        "text.color": INK,
        "axes.prop_cycle": cycler(color=[ROLE_COLORS[r] for r in ROLES]),
        "lines.linewidth": LINE_WIDTH_PT,
        "lines.markersize": 3.5,
        "patch.linewidth": BAR_EDGE_PT,
        "hatch.linewidth": 0.5,
        "hatch.color": INK,
        "legend.frameon": False,
        "legend.handlelength": 2.0,
        "legend.borderaxespad": 0.3,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
        "savefig.dpi": 600,
        "savefig.bbox": None,
        "savefig.format": "pdf",
        "savefig.transparent": False,
        "savefig.facecolor": PAPER,
        "figure.facecolor": PAPER,
        "figure.dpi": 100,
        "figure.constrained_layout.use": True,
        "image.interpolation": "none",
        "image.cmap": "cividis",
        "text.usetex": False,
        "path.simplify": False,
    }
    return rc


def apply(profile: Mapping[str, Any], overrides: Iterable[Mapping[str, Any]] = ()) -> StyleInfo:
    """按画像施加主题默认与图级覆盖，拍 rcParams 快照，返回 `StyleInfo`。

    - `profile`：期刊画像（`assets/journals/<刊>/<类型>/<阶段>.json` 的内容）。
    - `overrides`：规格行 `style_overrides` 原样传入；每项 `{key, value, reason}`，理由为空、
      键不在白名单、值越界 → `OverrideError`（不出图）。
    - 画像 `axes_frame`（缺省 `box`）：`open` 在主题默认之上去上 / 右框、刻度朝外、浅横网格（覆盖仍可改回）。
    - 画像 `figure_font_cjk_fallback`（缺省空）：非空时 `font.family = [族, *回退]`（逐字回退）。
    - 每次调用都从 `rcdefaults()` 起，前一张图的覆盖不会漏到下一张。
    """
    global _ACTIVE
    version = contract_version()
    if version != STYLE_VERSION:
        raise StyleContractMismatch(
            f"sci_style.STYLE_VERSION={STYLE_VERSION} 与契约 version={version} 不一致："
            f"契约升版后先改实现再出图"
        )
    if not isinstance(profile, Mapping):
        raise StyleError("profile 必须是期刊画像 dict")
    kind = font_family_kind(profile)
    single = column_width(profile, "single")
    double = column_width(profile, "double")
    frame = profile.get("axes_frame", "box")
    if frame not in AXES_FRAMES:
        raise StyleError(f"画像 axes_frame 只能是 {' / '.join(AXES_FRAMES)}，得到 {frame!r}（契约 §三）")
    cjk = _cjk_fallback(profile)
    ovs = _normalize_overrides(overrides)

    font, chain, font_warns = resolve_font(kind)
    for w in font_warns:
        warnings.warn(w, stacklevel=2)

    mpl.rcdefaults()
    base = BASE_FONT_PT
    rc = _theme(kind, chain, base)
    if frame == "open":
        rc.update(_OPEN_FRAME)
    if cjk:
        rc["font.family"] = [kind, *cjk]
    flags: dict[str, Any] = {}
    for ov in ovs:
        key, value = ov["key"], OVERRIDABLE_KEYS[ov["key"]](ov["value"])
        if key in _CONTRACT_KEYS:
            flags[key] = value
            continue
        if key == "font.size":
            base = float(value)
            for k in _FONT_SIZE_KEYS:
                rc[k] = base
            rc["legend.title_fontsize"] = base
            continue
        rc[key] = value
    mpl.rcParams.update(rc)

    info = StyleInfo(
        style_version=STYLE_VERSION,
        family_kind=kind,
        font_family=font,
        font_chain=chain,
        base_font_pt=base,
        column_width_in=single,
        double_column_width_in=double,
        overrides_applied=tuple(dict(o) for o in ovs),
        contract_flags=flags,
        warnings=tuple(font_warns),
        profile=dict(profile),
        snapshot=rc_snapshot(),
        axes_frame=frame,
        cjk_fallback=cjk,
    )
    _ACTIVE = info
    return info


def active() -> StyleInfo:
    """当前生效的 `StyleInfo`；没调过 `apply()` → `StyleError`。"""
    if _ACTIVE is None:
        raise StyleError("还没调 sci_style.apply(profile, overrides)：风格只走 apply，不许裸画")
    return _ACTIVE


def assert_rc_untouched(info: StyleInfo | None = None) -> None:
    """比对 rcParams 与 `apply()` 时的快照；有差异 → `RcParamsTampered`（列出改了哪些键）。"""
    inf = info if info is not None else active()
    diffs = _diff_snapshot(inf.snapshot, rc_snapshot())
    if diffs:
        shown = "；".join(diffs[:8])
        raise RcParamsTampered(
            f"apply() 之后 rcParams 被直接改动（{len(diffs)} 处）：{shown}。"
            f"风格只走 sci_style.apply(profile, overrides)，覆盖写进规格 style_overrides 并给理由"
        )
