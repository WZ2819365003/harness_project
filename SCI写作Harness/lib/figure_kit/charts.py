#!/usr/bin/env python3
"""图原语（切片 2 §3C；契约 §四、§五、§八）。全部吃 DataFrame + 角色 → 列映射，**不含任何项目数字**。

| 原语 | 用途 |
|---|---|
| `panels(nrows, ncols, width=, height_in=, labels="(a)")` | 按画像列宽建图与子图，统一子图标签 |
| `line(ax, df, x, series, names=)` | 折线（角色色 + 线型 + 标记双编码；每轴 > 4 条告警） |
| `grouped_bar(ax, df, categories, series, names=, edge=True, hatch=True, annotate=False, dodge=True, ylim=)` | 分组柱（默认黑边 0.6 pt + 角色纹理；≤ 8 根柱才可柱顶标值） |
| `heatmap(ax, df, index, columns, kind=)` | 热力图（数据层栅格；顺序 / 发散 / 周期色图） |
| `error_band(ax, x, mean, lo, hi, role, name=, band_kind=)` | 均值线 + 误差带（口径 SD / SE / CI95 写进图例） |
| `shared_legend(fig, axes)` | 多子图共享图例，放图下方（图外、无框） |
| `stacked_barh(ax, df, categories, series, names=, annotate="inside", total=True)` | 堆叠横条（W7）：条内标段值、末端标合计；第一个类别在最上 |
| `direct_labels(ax, series_names=None)` | 在线末端写系列名（同色）代替图例（W7；规格须声明 `grayscale.direct_labels`） |
| `stem(ax, x, y, role, name=)` | 茎叶图（W7；gid 绑在标记线上） |
| `reference_line(ax, y=/x=, label=, name=)` / `shade_window(ax, x0, x1, label=, name=, role=)` | 参考线 / 阴影窗（W7；gid `ref:<名>`，不是数据系列） |

- `series` = `{角色: 列}`；列可写行选择器 `"<列> | <分组列> == <值>"`（与规格同一 DSL）。
  `names` = `{角色: 系列名}`（缺省用列名）。规格行可用 `plot_data.spec_series(row)` 直接得到这两个映射。
- 每个数据图元设 `gid`：`series:<系列名>` / `band:<系列名>` / `matrix:<名>` / `ref:<名>`，
  `save()` 只认这些 gid 把图元绑定到规格系列。**不经原语裸画的数据线没有 gid → `series_without_label`。**
- 缺失值口径 `drop`：y 为空的点不画（与预期绘图数据一致）。
- 先 `sci_style.apply(profile, overrides)`；原语不改 rcParams，颜色只经 `sci_style`（`INK`、角色色、`tint`）。
- 画像 `axes_frame=open`（契约 §三）时主题带浅横网格；横条图原语把网格换到 x 向，热力图关网格（都是 Axes 级设置）。
"""
from __future__ import annotations

import warnings
from typing import Any, Mapping, Sequence

import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import MaxNLocator

from . import sci_style
from .plot_data import select_series

__all__ = [
    "MAX_SERIES_PER_AXIS",
    "MAX_ANNOTATED_BARS",
    "BAND_KINDS",
    "HEATMAP_CMAPS",
    "panels",
    "line",
    "grouped_bar",
    "heatmap",
    "error_band",
    "shared_legend",
    "stacked_barh",
    "direct_labels",
    "stem",
    "reference_line",
    "shade_window",
]

MAX_SERIES_PER_AXIS = 4
MAX_ANNOTATED_BARS = 8
BAND_KINDS: dict[str, str] = {"SD": "±1 SD", "SE": "±1 SE", "CI95": "95% CI"}
HEATMAP_CMAPS: dict[str, str] = {"sequential": "cividis", "diverging": "RdBu_r", "cyclic": "twilight"}
_DEFAULT_ROW_HEIGHT = {"single": 2.2, "double": 2.4}


def _labels(n: int, style: str | None) -> list[str | None]:
    if not style:
        return [None] * n
    letters = "abcdefghijklmnopqrstuvwxyz"
    if style == "(a)":
        return [f"({letters[i]})" for i in range(n)]
    if style == "a":
        return [letters[i] for i in range(n)]
    if style == "(A)":
        return [f"({letters[i].upper()})" for i in range(n)]
    raise ValueError(f"labels 只支持 '(a)' / 'a' / '(A)' / None，得到 {style!r}")


def panels(
    nrows: int = 1,
    ncols: int = 1,
    *,
    width: str = "single",
    height_in: float | None = None,
    labels: str | None = "(a)",
    sharex: bool = False,
    sharey: bool = False,
):
    """按画像列宽建图：返回 `(fig, ax)`（1×1）或 `(fig, axes 二维数组)`。

    宽度只取画像（`single` / `double`），不接受任意英寸——越栏宽由 `check_figure_style` 判
    `width_mismatch`。多子图时每个子图左上角标 `(a)(b)(c)`（`labels=None` 关闭）。
    """
    info = sci_style.active()
    w = info.width_in(width)
    h = float(height_in) if height_in is not None else _DEFAULT_ROW_HEIGHT[width] * nrows
    fig, axes = plt.subplots(nrows, ncols, figsize=(w, h), squeeze=False, sharex=sharex, sharey=sharey)
    n = nrows * ncols
    if n > 1:
        for ax, lab in zip(axes.flat, _labels(n, labels)):
            if lab:
                ax.set_title(lab, loc="left", fontsize=info.base_font_pt, pad=2.0)
    return (fig, axes[0, 0]) if n == 1 else (fig, axes)


def _name(names: Mapping[str, str] | None, role: str, colspec: str) -> str:
    if names and role in names:
        return names[role]
    return colspec.split("|", 1)[0].strip()


def line(
    ax,
    df,
    x: str,
    series: Mapping[str, str],
    *,
    names: Mapping[str, str] | None = None,
    markers: bool = True,
    xlabel: str | None = None,
    ylabel: str | None = None,
    legend: bool = True,
):
    """折线：每个角色一条（颜色 / 线型 / 标记按角色表）。返回 `{系列名: Line2D}`。"""
    if len(series) > MAX_SERIES_PER_AXIS:
        warnings.warn(f"每轴 {len(series)} 条曲线 > {MAX_SERIES_PER_AXIS}（契约 C-05）；考虑拆子图", stacklevel=2)
    out = {}
    for role, colspec in series.items():
        st = sci_style.role_style(role)
        sub, col = select_series(df, colspec)
        name = _name(names, role, colspec)
        (ln,) = ax.plot(
            sub[x].tolist(), sub[col].astype(float).tolist(),
            color=st["color"], linestyle=st["linestyle"],
            marker=st["marker"] if markers else None, label=name,
        )
        ln.set_gid(f"series:{name}")
        out[name] = ln
    xs_all = [v for v in df[x].tolist() if v is not None]
    if xs_all and all(isinstance(v, (int, float)) and not isinstance(v, bool) and float(v).is_integer()
                      for v in xs_all):
        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    if xlabel is not None:
        ax.set_xlabel(xlabel)
    if ylabel is not None:
        ax.set_ylabel(ylabel)
    if legend and out:
        ax.legend()
    return out


def grouped_bar(
    ax,
    df,
    categories: str,
    series: Mapping[str, str],
    *,
    names: Mapping[str, str] | None = None,
    edge: bool = True,
    hatch: bool | Mapping[str, str | None] | None = True,
    annotate: bool | str = False,
    fmt: str = "{:.2f}",
    dodge: bool = True,
    bar_width: float = 0.8,
    ylim: str | None = "zero",
    ylim_note: str | None = None,
    xlabel: str | None = None,
    ylabel: str | None = None,
    legend: bool = True,
):
    """分组柱：类别 = `categories` 列（按首次出现顺序），每个角色一组柱。返回 `{系列名: BarContainer}`。

    - `edge=True`：黑边 0.6 pt（契约 C-02）；`hatch=True` 用角色纹理表，dict 可逐角色指定。
    - `dodge=False`：各系列都画在类别中心（系列按行选择器把类别分组时用，例如按 verdict 着色）。
    - `annotate=True`：柱顶标值（墨色）；`annotate="series_color"`：柱顶标值用系列色（W7）。总柱数 ≤ 8（契约 C-07），
      字号 = 基准字号。
    - `ylim="zero"`：含 0 基线；`"tight"`：收紧到数据区间，**必须**给 `ylim_note`（写进 y 轴标签，契约 C-03）；
      `None`：matplotlib 默认。
    """
    info = sci_style.active()
    if annotate not in (False, True, "series_color"):
        raise ValueError(f"annotate 只能是 False / True / 'series_color'，得到 {annotate!r}")
    cats = list(dict.fromkeys(str(v.item() if hasattr(v, "item") and not isinstance(v, str) else v)
                              for v in df[categories].tolist()))
    pos = {c: i for i, c in enumerate(cats)}
    k = max(1, len(series))
    colors: dict[str, str] = {}
    w = bar_width / k if dodge else bar_width
    containers = {}
    all_heights: list[float] = []
    for j, (role, colspec) in enumerate(series.items()):
        st = sci_style.role_style(role)
        sub, col = select_series(df, colspec)
        name = _name(names, role, colspec)
        offset = (j - (k - 1) / 2) * w if dodge else 0.0
        keys = [str(v.item() if hasattr(v, "item") and not isinstance(v, str) else v) for v in sub[categories].tolist()]
        xs = [pos[c] + offset for c in keys]
        hs = sub[col].astype(float).tolist()
        all_heights.extend(hs)
        if hatch is True:
            h = st["hatch"]
        elif isinstance(hatch, Mapping):
            h = hatch.get(role)
        else:
            h = None
        bars = ax.bar(
            xs, hs, width=w, color=st["color"],
            edgecolor=sci_style.INK if edge else st["color"],
            linewidth=sci_style.BAR_EDGE_PT if edge else 0.0,
            hatch=h, label=name,
        )
        for rect in bars.patches:
            rect.set_gid(f"series:{name}")
        containers[name] = bars
        colors[name] = st["color"]
    ax.set_xticks(range(len(cats)), cats)
    if annotate:
        total = sum(len(b.patches) for b in containers.values())
        if total > MAX_ANNOTATED_BARS:
            raise ValueError(f"柱顶标值只在总柱数 ≤ {MAX_ANNOTATED_BARS} 时允许（契约 C-07），现有 {total} 根")
        for nm, b in containers.items():
            if annotate == "series_color":
                ax.bar_label(b, fmt=fmt, padding=1.0, fontsize=info.base_font_pt, color=colors[nm])
            else:
                ax.bar_label(b, fmt=fmt, padding=1.0, fontsize=info.base_font_pt)
    if any(hv < 0 for hv in all_heights) and any(hv > 0 for hv in all_heights):
        ref = ax.axhline(0.0, color=sci_style.INK, linewidth=0.5)
        ref.set_gid("ref:zero")
    label = ylabel
    if ylim == "tight":
        if not ylim_note or not str(ylim_note).strip():
            raise ValueError("ylim='tight' 时必须给 ylim_note，写明 y 轴未从 0 起（契约 C-03）")
        lo, hi = min(all_heights), max(all_heights)
        pad = (hi - lo) * 0.1 or abs(hi) * 0.1 or 1.0
        ax.set_ylim(lo - pad, hi + pad)
        label = f"{ylabel} ({ylim_note})" if ylabel else f"({ylim_note})"
    elif ylim == "zero":
        lo, hi = ax.get_ylim()
        ax.set_ylim(min(lo, 0.0), max(hi, 0.0))
    elif ylim is not None:
        raise ValueError(f"ylim 只能是 'zero' / 'tight' / None，得到 {ylim!r}")
    if annotate:
        # 柱顶标值留出头部空间，不压边框与刻度。
        lo, hi = ax.get_ylim()
        span = hi - lo
        ax.set_ylim(lo - (0.12 * span if any(hv < 0 for hv in all_heights) else 0.0), hi + 0.12 * span)
    ax.tick_params(axis="x", top=False)  # 类别轴顶边刻度无意义（刻度仍朝内）
    if xlabel is not None:
        ax.set_xlabel(xlabel)
    if label is not None:
        ax.set_ylabel(label)
    if legend and containers:
        ax.legend()
    return containers


def heatmap(
    ax,
    df,
    index: str,
    columns: Sequence[str] | Mapping[str, str],
    *,
    kind: str = "sequential",
    vmin: float | None = None,
    vmax: float | None = None,
    center: float = 0.0,
    colorbar: bool = True,
    colorbar_label: str | None = None,
    xlabel: str | None = None,
    ylabel: str | None = None,
):
    """热力图：行 = `index` 列的各行，列 = `columns`（dict 时 `{列: 系列名}`）。数据层用栅格（`AxesImage`）。

    `kind`：`sequential`（cividis）/ `diverging`（RdBu_r，以 `center` 对称）/ `cyclic`（twilight）。
    """
    if kind not in HEATMAP_CMAPS:
        raise ValueError(f"heatmap kind 只能是 {list(HEATMAP_CMAPS)}，得到 {kind!r}")
    cols = list(columns.keys()) if isinstance(columns, Mapping) else list(columns)
    names = [columns[c] for c in cols] if isinstance(columns, Mapping) else cols
    mat = np.ma.masked_invalid(df[cols].to_numpy(dtype=float))
    if kind == "diverging":
        span = float(np.nanmax(np.abs(mat.filled(np.nan) - center))) if mat.count() else 1.0
        vmin = center - span if vmin is None else vmin
        vmax = center + span if vmax is None else vmax
    im = ax.imshow(mat, cmap=HEATMAP_CMAPS[kind], vmin=vmin, vmax=vmax, aspect="auto", interpolation="none")
    ax.grid(False)  # 画像 axes_frame=open 的横网格不压在热力图上
    im.set_gid("matrix:" + "|".join(names))
    rows = [str(v.item() if hasattr(v, "item") and not isinstance(v, str) else v) for v in df[index].tolist()]
    ax.set_xticks(range(len(names)), names)
    ax.set_yticks(range(len(rows)), rows)
    ax.tick_params(top=False, right=False)
    if colorbar:
        cb = ax.figure.colorbar(im, ax=ax)
        if colorbar_label:
            cb.set_label(colorbar_label)
    if xlabel is not None:
        ax.set_xlabel(xlabel)
    if ylabel is not None:
        ax.set_ylabel(ylabel)
    return im


def error_band(
    ax,
    x: Sequence[Any],
    mean: Sequence[float],
    lo: Sequence[float],
    hi: Sequence[float],
    role: str,
    *,
    name: str,
    band_kind: str,
    alpha: float = 0.25,
    markers: bool = False,
):
    """均值线 + 误差带。`band_kind ∈ {SD, SE, CI95}`，图例写成「系列名 (口径)」。返回 `(Line2D, 带)`。"""
    if band_kind not in BAND_KINDS:
        raise ValueError(f"band_kind 必须是 {list(BAND_KINDS)}（契约 C-06：误差带要写明口径），得到 {band_kind!r}")
    st = sci_style.role_style(role)
    (ln,) = ax.plot(list(x), list(mean), color=st["color"], linestyle=st["linestyle"],
                    marker=st["marker"] if markers else None, label=name)
    ln.set_gid(f"series:{name}")
    band = ax.fill_between(list(x), list(lo), list(hi), color=st["color"], alpha=alpha, linewidth=0.0,
                           label=f"{name} ({BAND_KINDS[band_kind]})")
    band.set_gid(f"band:{name}")
    return ln, band


def shared_legend(fig, axes, *, ncols: int | None = None):
    """多子图共享图例：收集各子图图例项（按标签去重），放在图下方（图外、无框，契约 C-04）。"""
    flat = list(np.ravel(axes)) if not hasattr(axes, "get_legend_handles_labels") else [axes]
    handles, labels, seen = [], [], set()
    for ax in flat:
        leg = ax.get_legend()
        if leg is not None:
            leg.remove()
        for h, lab in zip(*ax.get_legend_handles_labels()):
            if lab not in seen:
                seen.add(lab)
                handles.append(h)
                labels.append(lab)
    n = ncols or min(4, max(1, len(labels)))
    return fig.legend(handles, labels, loc="outside lower center", ncols=n)


# ——————————————————————————— W7 新原语（契约 1.1 §八；计划 §二 A3、§六-5） ———————————————————————————

def _cat_key(v: Any) -> str:
    return str(v.item() if hasattr(v, "item") and not isinstance(v, str) else v)


def stacked_barh(
    ax,
    df,
    categories: str,
    series: Mapping[str, str],
    *,
    names: Mapping[str, str] | None = None,
    annotate: str | None = "inside",
    total: bool = True,
    fmt: str = "{:.2f}",
    total_fmt: str | None = None,
    edge: bool = True,
    hatch: bool | Mapping[str, str | None] | None = False,
    bar_height: float = 0.6,
    min_label_frac: float = 0.08,
    xlabel: str | None = None,
    ylabel: str | None = None,
    legend: bool = True,
):
    """堆叠横条：类别 = `categories` 列（第一个类别在最上），每个角色一段，按 `series` 顺序从左往右堆。
    返回 `{系列名: BarContainer}`。

    - 每段 `Rectangle` 设 gid `series:<系列名>`；manifest 的实际绘图数据取**段长**（不是累计值）。
    - `annotate="inside"`：段中写段值（基准字号；暗底反白、亮底墨色）；段长 < 最大合计 × `min_label_frac` 时不写。
      `None` 不写。`total=True`：条末写合计（`total_fmt`，缺省同 `fmt`）。
    - 段值必须非负（负值堆叠没有唯一读法 → `ValueError`）。`edge=True` 黑边 0.6 pt；`hatch` 缺省无纹理
      （段内有字），要灰度双编码可传 `True` 用角色纹理。
    - 主题有网格（画像 `axes_frame=open`）时把网格换到 x 向（Axes 级，不改 rcParams）。
    """
    info = sci_style.active()
    if annotate not in (None, False, "inside"):
        raise ValueError(f"annotate 只能是 'inside' / None，得到 {annotate!r}")
    cats = list(dict.fromkeys(_cat_key(v) for v in df[categories].tolist()))
    n = len(cats)
    pos = {c: n - 1 - i for i, c in enumerate(cats)}
    left = {c: 0.0 for c in cats}
    containers = {}
    segs: list[tuple[Any, float, str]] = []
    for role, colspec in series.items():
        st = sci_style.role_style(role)
        sub, col = select_series(df, colspec)
        name = _name(names, role, colspec)
        keys = [_cat_key(v) for v in sub[categories].tolist()]
        vals = sub[col].astype(float).tolist()
        if any(v < 0 for v in vals):
            raise ValueError(f"stacked_barh：系列 {name} 有负值，堆叠横条只画非负段")
        if hatch is True:
            h = st["hatch"]
        elif isinstance(hatch, Mapping):
            h = hatch.get(role)
        else:
            h = None
        bars = ax.barh(
            [pos[c] for c in keys], vals, height=bar_height, left=[left[c] for c in keys], color=st["color"],
            edgecolor=sci_style.INK if edge else st["color"],
            linewidth=sci_style.BAR_EDGE_PT if edge else 0.0, hatch=h, label=name,
        )
        for rect in bars.patches:
            rect.set_gid(f"series:{name}")
        for c, v, rect in zip(keys, vals, bars.patches):
            left[c] += v
            segs.append((rect, v, st["color"]))
        containers[name] = bars
    ax.set_yticks(range(n), list(reversed(cats)))       # 刻度自下而上：最后一个刻度 = 第一个类别（最上）
    ax.tick_params(axis="y", right=False)
    biggest = max(left.values(), default=0.0)
    if annotate == "inside":
        for rect, v, color in segs:
            if biggest > 0 and v < biggest * min_label_frac:
                continue
            ax.text(rect.get_x() + rect.get_width() / 2.0, rect.get_y() + rect.get_height() / 2.0, fmt.format(v),
                    ha="center", va="center", fontsize=info.base_font_pt, color=sci_style.ink_on(color))
    if total:
        tf = total_fmt or fmt
        for c in cats:
            ax.annotate(tf.format(left[c]), xy=(left[c], pos[c]), xytext=(2.0, 0.0), textcoords="offset points",
                        ha="left", va="center", fontsize=info.base_font_pt, color=sci_style.INK)
    ax.set_xlim(0.0, biggest * (1.15 if total else 1.03) if biggest > 0 else 1.0)
    ax.set_ylim(-0.5 - (1.0 - bar_height) / 2.0 + 0.2, n - 0.5 + (1.0 - bar_height) / 2.0 - 0.2)
    if mpl.rcParams["axes.grid"]:
        ax.grid(False, axis="y")
        ax.grid(True, axis="x")
    if xlabel is not None:
        ax.set_xlabel(xlabel)
    if ylabel is not None:
        ax.set_ylabel(ylabel)
    if legend and containers:
        ax.legend()
    return containers


def direct_labels(ax, series_names: Sequence[str] | None = None, *, offset_pt: float = 3.0):
    """在每条数据线末端写系列名（与线同色、基准字号），代替图例（契约 C-04 的直接标签）。返回 `{系列名: Text}`。

    只认 `series:<名>` 的线；`series_names` 给了就只标这些。末端纵向相距不足一行时自动错开。文字 gid
    `direct_label:<名>`；`save()` 据此在 manifest 记 `grayscale.direct_labels=true`——**规格 `style_overrides`
    必须声明** `{"key": "grayscale.direct_labels", "value": true, "reason": …}`，否则 `override_without_reason`。
    """
    info = sci_style.active()
    want = set(series_names) if series_names is not None else None
    ends = []
    for ln in ax.lines:
        gid = ln.get_gid() or ""
        if not gid.startswith("series:"):
            continue
        name = gid[len("series:"):]
        if want is not None and name not in want:
            continue
        xy = np.asarray(ln.get_xydata(), dtype=float)
        ok = xy[np.all(np.isfinite(xy), axis=1)]
        if not len(ok):
            continue
        ends.append((name, ln, float(ok[-1, 0]), float(ok[-1, 1])))
    if not ends:
        return {}
    to_disp = ax.transData.transform
    fig = ax.figure
    pt = fig.dpi / 72.0
    disp = [(name, ln, x, y, float(to_disp((x, y))[1])) for name, ln, x, y in ends]
    disp.sort(key=lambda r: r[4])
    gap = info.base_font_pt * 1.15 * pt
    placed: list[float] = []
    for _name, _ln, _x, _y, dy in disp:
        yv = dy if not placed else max(dy, placed[-1] + gap)
        placed.append(yv)
    out = {}
    for (name, ln, x, y, dy), yv in zip(disp, placed):
        t = ax.annotate(name, xy=(x, y), xytext=(offset_pt, (yv - dy) / pt), textcoords="offset points",
                        ha="left", va="center", fontsize=info.base_font_pt, color=ln.get_color(),
                        annotation_clip=False)
        t.set_gid(f"direct_label:{name}")
        out[name] = t
    return out


def stem(ax, x: Sequence[Any], y: Sequence[float], role: str, *, name: str, baseline: bool = True):
    """茎叶图：角色色茎线 + 角色标记；标记线 gid `series:<name>`（实际绘图数据从它取），基线 `ref:stem:<name>`。
    返回 matplotlib 的 `StemContainer`。"""
    st = sci_style.role_style(role)
    cont = ax.stem(list(x), list(y), label=name)
    cont.markerline.set_color(st["color"])
    cont.markerline.set_marker(st["marker"])
    cont.markerline.set_gid(f"series:{name}")
    cont.stemlines.set_color(st["color"])
    cont.stemlines.set_linewidth(sci_style.AXES_LINEWIDTH_PT)
    cont.stemlines.set_gid(f"series:{name}")
    cont.baseline.set_color(sci_style.INK)
    cont.baseline.set_linewidth(0.5)
    cont.baseline.set_gid(f"ref:stem:{name}")
    if not baseline:
        cont.baseline.set_visible(False)
    return cont


def reference_line(ax, *, y: float | None = None, x: float | None = None, label: str | None = None,
                   name: str, role: str = "neutral"):
    """参考线（水平 `y=` 或竖直 `x=`，恰给一个）：角色色 + 角色线型、0.75 pt，gid `ref:<name>`（不是数据系列）；
    `label` 写在线端（基准字号，同色）。返回 `Line2D`。"""
    if (y is None) == (x is None):
        raise ValueError("reference_line 要恰好给 y= 或 x= 之一")
    info = sci_style.active()
    st = sci_style.role_style(role)
    if y is not None:
        ln = ax.axhline(y, color=st["color"], linestyle=st["linestyle"], linewidth=sci_style.AXES_LINEWIDTH_PT)
        if label:
            ax.annotate(label, xy=(1.0, y), xycoords=ax.get_yaxis_transform(), xytext=(-2.0, 2.0),
                        textcoords="offset points", ha="right", va="bottom", fontsize=info.base_font_pt,
                        color=st["color"])
    else:
        ln = ax.axvline(x, color=st["color"], linestyle=st["linestyle"], linewidth=sci_style.AXES_LINEWIDTH_PT)
        if label:
            ax.annotate(label, xy=(x, 1.0), xycoords=ax.get_xaxis_transform(), xytext=(2.0, -2.0),
                        textcoords="offset points", ha="left", va="top", fontsize=info.base_font_pt,
                        color=st["color"])
    ln.set_gid(f"ref:{name}")
    return ln


def shade_window(ax, x0: float, x1: float, *, name: str, label: str | None = None, role: str = "neutral",
                 amount: float = sci_style.TINT_AMOUNT):
    """阴影窗（如「28 天窗」「春节窗」）：`tint(role, amount)` 填充、无边、压在数据之下，gid `ref:<name>`；
    `label` 写在窗顶居中（基准字号，墨色）。返回窗的 `Rectangle`。"""
    info = sci_style.active()
    r = ax.axvspan(x0, x1, facecolor=sci_style.tint(role, amount), edgecolor="none", linewidth=0.0, zorder=0)
    r.set_gid(f"ref:{name}")
    if label:
        ax.annotate(label, xy=((x0 + x1) / 2.0, 1.0), xycoords=ax.get_xaxis_transform(), xytext=(0.0, -2.0),
                    textcoords="offset points", ha="center", va="top", fontsize=info.base_font_pt,
                    color=sci_style.INK)
    return r
