#!/usr/bin/env python3
"""示意图原语（W7；契约 1.1 §二、§五 C-11；计划 `2026-09-26-图表样式升级与扩图.md` §二 A1、§五、§六-1）。

```python
from figure_kit import schematic as S, save, sci_style
sci_style.apply(PROFILE, row["style_overrides"])           # 风格只走 apply；本模块不改 rcParams
fig, ax = S.canvas(PROFILE, width=row["width"], height_in=2.4)
S.panel_from_spec(ax, row, "a", (0.05, 1.2, 7.05, 1.15))  # 面板：淡框 + 粗体 (a) + 短标题
S.node_from_spec(ax, row, "gbdt", (1.9, 1.5), (1.4, 0.34))  # 节点文字逐字取自规格
S.arrow(ax, (1.6, 1.67), (1.9, 1.67), id="input->gbdt")
save.save(fig, OUT, row["name"], row, [], None)
```

| 原语 | 画什么 | gid |
|---|---|---|
| `canvas(profile, width, height_in)` | 单个 Axes 占满画幅，**数据坐标 = 英寸**（y 向上）、无坐标轴、无版式引擎 | — |
| `panel(ax, box, label, title=None)` | 淡灰圆角框 + 左上粗体 `(a)`（10 pt）+ 短标题（8 pt） | `panel:<label>`（标题 `panel:<label>:title`） |
| `box(ax, xy, wh, text, role, *, id, shape)` | 圆角 / 直角 / 胶囊框：`tint(role)` 填充、角色色 0.6 pt 描边、8 pt 居中文字（可自动换行） | `node:<id>` |
| `arrow(ax, p, q, *, id, kind, via, label)` / `elbow(ax, points, *, id, label)` | 0.6 pt 墨色线、小 `-|>` 箭头；elbow 只许水平 / 竖直段 | `edge:<id>` |
| `sum_node(ax, xy, r, *, id)` | ⊕（圆 + 两笔描边，不靠字形） | `glyph:<id>` |
| `matrix_glyph` / `sparkline` / `timeline` / `checklist` / `config_table` / `dimension` | 色块矩阵 / 迷你曲线 / 时间轴 / 勾选清单 / 小表 / 尺寸标注 | `glyph:<id>` |

- **坐标**：`xy` 是左下角（`sum_node` 是圆心），`wh` / `w` / `h` 都是英寸。
- **字号三级**：面板字母 `PANEL_LABEL_PT`（10 pt 粗体）/ 节点与面板标题 `NODE_FONT_PT`（8 pt）/ 注释 `ANNOT_FONT_PT`（7 pt）。
- **颜色只经 `sci_style`**：墨色 `INK`、注释灰 `ANNOT_GRAY`、面板框灰 `PANEL_EDGE_GRAY`、角色色 `ROLE_COLORS`、
  淡填充 `tint(role)`。本模块不写任何色值。
- **文字超框 → `SchematicError`（不缩字）**：节点文字先按原样量，放不下就只在空格处（或两个中文字符之间）自动换行，
  还放不下就报错；任何文字 / 图形出画幅、同一 gid 用两次、elbow 有斜段、未知角色 → `SchematicError`。
- **规格绑定**：节点文字必须逐字来自 `row["schematic"]["nodes"][i]["text"]`（工作区规格里占位已替换）；
  `spec_node / spec_panel / spec_edge / spec_glyph` 取规格项，`node_from_spec / panel_from_spec` 直接按规格画。
  带标签的边 id 用 `"<from>-><to>"`（检查器按它找规格边）。`check_figure_style` 按 gid 逐个核（C-11）。
"""
from __future__ import annotations

import copy
import weakref
from typing import Any, Iterable, Mapping, Sequence

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D
from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch, Rectangle

from . import sci_style
from .schematic_spec import edge_key, panel_letter

__all__ = [
    "SchematicError",
    "canvas",
    "panel",
    "box",
    "arrow",
    "elbow",
    "sum_node",
    "matrix_glyph",
    "sparkline",
    "timeline",
    "checklist",
    "config_table",
    "dimension",
    "spec_node",
    "spec_panel",
    "spec_edge",
    "spec_glyph",
    "node_from_spec",
    "panel_from_spec",
]

#: 节点框内边距（英寸）、圆角半径、面板内边距。
NODE_PAD_X_IN = 0.045
NODE_PAD_Y_IN = 0.03
ROUND_IN = 0.03
PANEL_ROUND_IN = 0.04
PANEL_PAD_IN = 0.07
#: 箭头头部大小（pt，`FancyArrowPatch.mutation_scale`）。
ARROW_HEAD_PT = 4.5
LINESPACING = 1.15
#: 出画幅容差（英寸）。
EDGE_TOL_IN = 0.005
Z_PANEL, Z_GLYPH, Z_EDGE, Z_NODE, Z_TEXT = 0, 1, 2, 3, 5


class SchematicError(ValueError):
    """示意图原语用错：文字超框、出画幅、gid 重复、斜折线、未知角色、规格里没有的 id。"""


# ——————————————————————————— 画布登记 ———————————————————————————

_CANVAS: "weakref.WeakKeyDictionary[Any, dict[str, Any]]" = weakref.WeakKeyDictionary()


def _state(ax) -> dict[str, Any]:
    st = _CANVAS.get(ax)
    if st is None:
        raise SchematicError("这个 Axes 不是 schematic.canvas() 建的：示意图先 canvas()，数据坐标才是英寸")
    return st


def _claim(ax, gid: str) -> None:
    gids = _state(ax)["gids"]
    if gid in gids:
        raise SchematicError(f"gid {gid} 在这张图里已经用过（每个节点 / 边 / 图元 / 面板 id 只能画一次）")
    gids.add(gid)


def _release(ax, gid: str) -> None:
    _state(ax)["gids"].discard(gid)


def canvas(profile: Mapping[str, Any] | None = None, width: str = "single", height_in: float = 2.4):
    """示意图画布 → `(fig, ax)`：画幅宽 = 画像栏宽（`single` / `double`），高 `height_in`（英寸）。

    单个 Axes 占满画幅，`xlim=(0, W)`、`ylim=(0, H)`（数据坐标 = 英寸，y 向上），`set_axis_off()`，
    不用版式引擎（示意图自己管边距）。须先 `sci_style.apply(profile, overrides)`。
    """
    info = sci_style.active()
    w = sci_style.column_width(profile, width) if profile is not None else info.width_in(width)
    if isinstance(height_in, bool) or not isinstance(height_in, (int, float)) or height_in <= 0:
        raise SchematicError(f"height_in 要是正数（英寸），得到 {height_in!r}")
    h = float(height_in)
    fig = plt.figure(figsize=(w, h))
    # 关版式引擎：先按 rc 建（约束布局），再换成「none」→ PlaceHolder（savefig 换画布时不会被 rc 重新打开）
    fig.set_layout_engine("none")
    ax = fig.add_axes((0.0, 0.0, 1.0, 1.0))
    ax.set_xlim(0.0, w)
    ax.set_ylim(0.0, h)
    ax.set_autoscale_on(False)
    ax.set_axis_off()
    _CANVAS[ax] = {"W": w, "H": h, "gids": set()}
    return fig, ax


# ——————————————————————————— 量文字 ———————————————————————————

def _extent_in(t) -> tuple[float, float, float, float]:
    """文字包围盒（英寸，画幅左下为原点）。canvas 的 Axes 占满画幅，显示像素 / dpi 即英寸。"""
    fig = t.figure
    bb = t.get_window_extent(renderer=fig.canvas.get_renderer())
    d = fig.dpi
    return bb.x0 / d, bb.y0 / d, bb.x1 / d, bb.y1 / d


def _check_rect(ax, x: float, y: float, w: float, h: float, what: str) -> None:
    st = _state(ax)
    if w <= 0 or h <= 0:
        raise SchematicError(f"{what}：宽高要为正（{w}×{h} in）")
    if x < -EDGE_TOL_IN or y < -EDGE_TOL_IN or x + w > st["W"] + EDGE_TOL_IN or y + h > st["H"] + EDGE_TOL_IN:
        raise SchematicError(
            f"{what}：({x:.3f}, {y:.3f}) 起 {w:.3f}×{h:.3f} in 出了画幅（画幅 {st['W']}×{st['H']} in）"
        )


def _check_point(ax, p: Sequence[float], what: str) -> tuple[float, float]:
    st = _state(ax)
    x, y = float(p[0]), float(p[1])
    if not (-EDGE_TOL_IN <= x <= st["W"] + EDGE_TOL_IN and -EDGE_TOL_IN <= y <= st["H"] + EDGE_TOL_IN):
        raise SchematicError(f"{what}：点 ({x:.3f}, {y:.3f}) 出了画幅（画幅 {st['W']}×{st['H']} in）")
    return x, y


def _check_text_inside(ax, t, what: str) -> None:
    st = _state(ax)
    x0, y0, x1, y1 = _extent_in(t)
    if x0 < -EDGE_TOL_IN or y0 < -EDGE_TOL_IN or x1 > st["W"] + EDGE_TOL_IN or y1 > st["H"] + EDGE_TOL_IN:
        text = t.get_text()
        t.remove()
        raise SchematicError(
            f"{what}：文字 {text!r} 出了画幅（{x0:.3f}–{x1:.3f} × {y0:.3f}–{y1:.3f} in，画幅 {st['W']}×{st['H']} in）"
        )


def _text(ax, x: float, y: float, s: str, *, gid: str, size: float, color: str, weight: str = "normal",
          ha: str = "center", va: str = "center", rotation: float = 0.0, bbox: dict | None = None):
    if size < sci_style.MIN_FONT_PT - 1e-9:
        raise SchematicError(f"字号 {size} pt 小于下限 {sci_style.MIN_FONT_PT} pt（契约 §二）")
    return ax.text(x, y, s, fontsize=size, color=color, fontweight=weight, ha=ha, va=va, gid=gid,
                   rotation=rotation, linespacing=LINESPACING, multialignment="center" if ha == "center" else ha,
                   zorder=Z_TEXT, in_layout=False, clip_on=False, bbox=bbox)


def _placed_text(ax, x, y, s, *, gid, size, color, what, **kw):
    t = _text(ax, x, y, s, gid=gid, size=size, color=color, **kw)
    _check_text_inside(ax, t, what)
    return t


def _wide(ch: str) -> bool:
    import unicodedata

    return unicodedata.east_asian_width(ch) in ("W", "F")


def _atoms(line: str) -> list[tuple[str, str]]:
    """一行 → `[(前面的分隔, 片段)]`：只在空格（数学段 `$…$` 之外）或两个中文字符之间断开。"""
    atoms: list[tuple[str, str]] = []
    cur, sep, in_math, prev = "", "", False, ""
    for i, ch in enumerate(line):
        if ch == "$" and (i == 0 or line[i - 1] != "\\"):
            in_math = not in_math
            cur += ch
            prev = ch
            continue
        if not in_math and ch == " ":
            if cur:
                atoms.append((sep, cur))
                cur = ""
            sep = " " if (atoms or cur) else sep
            prev = ch
            continue
        if not in_math and cur and _wide(ch) and _wide(prev):
            atoms.append((sep, cur))
            cur, sep = "", ""
        cur += ch
        prev = ch
    if cur:
        atoms.append((sep, cur))
    return atoms


def _width_of(t, s: str) -> float:
    t.set_text(s)
    x0, _y0, x1, _y1 = _extent_in(t)
    return x1 - x0


def _fit(t, text: str, max_w: float, max_h: float, what: str) -> None:
    """把 `text` 放进 `max_w × max_h`（英寸）：原样放得下就不动；否则逐行在允许的断点贪心换行；仍放不下 → 报错。"""
    t.set_text(text)
    x0, y0, x1, y1 = _extent_in(t)
    if x1 - x0 <= max_w + 1e-9 and y1 - y0 <= max_h + 1e-9:
        return
    lines: list[str] = []
    for raw in text.split("\n"):
        if _width_of(t, raw) <= max_w + 1e-9:
            lines.append(raw)
            continue
        atoms = _atoms(raw)
        if not atoms:
            lines.append(raw)
            continue
        cur = atoms[0][1]
        for sep, a in atoms[1:]:
            cand = cur + sep + a
            if _width_of(t, cand) <= max_w + 1e-9:
                cur = cand
            else:
                lines.append(cur)
                cur = a
        lines.append(cur)
    wrapped = "\n".join(lines)
    t.set_text(wrapped)
    x0, y0, x1, y1 = _extent_in(t)
    if x1 - x0 > max_w + 1e-9 or y1 - y0 > max_h + 1e-9:
        raise SchematicError(
            f"{what}：文字 {text!r} 需要 {x1 - x0:.3f}×{y1 - y0:.3f} in，框内只有 {max_w:.3f}×{max_h:.3f} in"
            f"——加大框或缩短规格文字（不缩字，契约 §二）"
        )


def _role(role: str, what: str) -> str:
    if role not in sci_style.ROLE_COLORS:
        raise SchematicError(f"{what}：未知角色 {role!r}（只有 {', '.join(sci_style.ROLES)}）")
    return role


# ——————————————————————————— 面板与节点 ———————————————————————————

def panel(ax, box: Sequence[float], label: str, title: str | None = None):
    """面板：`box=(x, y, w, h)` 英寸；淡灰圆角框（`PANEL_EDGE_PT`、`PANEL_EDGE_GRAY`）+ 左上粗体 `(label)`（10 pt）
    + 短标题（8 pt，可无）。gid：框与字母 `panel:<label>`，标题 `panel:<label>:title`。返回 `(框, 字母, 标题|None)`。"""
    x, y, w, h = (float(v) for v in box)
    gid = f"panel:{label}"
    _check_rect(ax, x, y, w, h, gid)
    _claim(ax, gid)
    try:
        patch = FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={PANEL_ROUND_IN}",
                               facecolor="none", edgecolor=sci_style.PANEL_EDGE_GRAY,
                               linewidth=sci_style.PANEL_EDGE_PT, zorder=Z_PANEL, gid=gid)
        base = y + h - PANEL_PAD_IN - sci_style.PANEL_LABEL_PT * 0.72 / 72.0
        letter = _placed_text(ax, x + PANEL_PAD_IN, base, panel_letter(label), gid=gid, size=sci_style.PANEL_LABEL_PT,
                              color=sci_style.INK, weight="bold", ha="left", va="baseline", what=gid)
        tt = None
        if title:
            lx1 = _extent_in(letter)[2]
            tt = _text(ax, lx1 + 0.06, base, title, gid=f"{gid}:title", size=sci_style.NODE_FONT_PT,
                       color=sci_style.INK, ha="left", va="baseline")
            if _extent_in(tt)[2] > x + w - PANEL_PAD_IN + 1e-9:
                text = tt.get_text()
                tt.remove()
                letter.remove()
                raise SchematicError(f"{gid}：标题 {text!r} 超出面板右边——加宽面板或缩短规格标题")
            _check_text_inside(ax, tt, f"{gid}:title")
    except SchematicError:
        _release(ax, gid)
        raise
    ax.add_patch(patch)
    return patch, letter, tt


def box(ax, xy: Sequence[float], wh: Sequence[float], text: str, role: str, *, id: str,  # noqa: A002
        shape: str = "round"):
    """节点框：左下 `xy`、宽高 `wh`（英寸）；`shape` = `round`（圆角）/ `rect`（直角）/ `pill`（胶囊）。

    填充 `tint(role)`、描边角色色 `SCHEMATIC_EDGE_PT`；文字 8 pt 墨色居中，必要时在空格 / 中文字符间换行，
    放不下 → `SchematicError`。gid `node:<id>`（框与文字同 gid）。返回 `(框, 文字)`。
    """
    gid = f"node:{id}"
    _role(role, gid)
    x, y = float(xy[0]), float(xy[1])
    w, h = float(wh[0]), float(wh[1])
    _check_rect(ax, x, y, w, h, gid)
    styles = {"round": f"round,pad=0,rounding_size={ROUND_IN}", "rect": "square,pad=0",
              "pill": f"round,pad=0,rounding_size={h / 2.0}"}
    if shape not in styles:
        raise SchematicError(f"{gid}：shape 只能是 round / rect / pill，得到 {shape!r}")
    pad_x = max(NODE_PAD_X_IN, h * 0.35) if shape == "pill" else NODE_PAD_X_IN
    _claim(ax, gid)
    t = _text(ax, x + w / 2.0, y + h / 2.0, text, gid=gid, size=sci_style.NODE_FONT_PT, color=sci_style.INK)
    try:
        _fit(t, text, w - 2 * pad_x, h - 2 * NODE_PAD_Y_IN, gid)
    except SchematicError:
        t.remove()
        _release(ax, gid)
        raise
    patch = FancyBboxPatch((x, y), w, h, boxstyle=styles[shape], facecolor=sci_style.tint(role),
                           edgecolor=sci_style.ROLE_COLORS[role], linewidth=sci_style.SCHEMATIC_EDGE_PT,
                           zorder=Z_NODE, gid=gid)
    ax.add_patch(patch)
    return patch, t


# ——————————————————————————— 边 ———————————————————————————

def _arrow_patch(ax, p, q, gid: str, style: str = "-|>", lw: float | None = None):
    a = FancyArrowPatch(p, q, arrowstyle=style, mutation_scale=ARROW_HEAD_PT,
                        linewidth=sci_style.SCHEMATIC_EDGE_PT if lw is None else lw, color=sci_style.INK,
                        shrinkA=0.0, shrinkB=0.0, joinstyle="miter", capstyle="butt", zorder=Z_EDGE, gid=gid)
    ax.add_patch(a)
    return a


def _edge_label(ax, pts: list[tuple[float, float]], label: str, gid: str):
    segs = list(zip(pts, pts[1:]))
    (a, b) = max(segs, key=lambda s: abs(s[1][0] - s[0][0]) + abs(s[1][1] - s[0][1]))
    mx, my = (a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0
    bbox = {"boxstyle": "square,pad=0.12", "facecolor": sci_style.PAPER, "edgecolor": "none"}
    if abs(a[0] - b[0]) >= abs(a[1] - b[1]):
        return _placed_text(ax, mx, my + 0.03, label, gid=gid, size=sci_style.ANNOT_FONT_PT, color=sci_style.INK,
                            va="bottom", bbox=bbox, what=gid)
    return _placed_text(ax, mx + 0.035, my, label, gid=gid, size=sci_style.ANNOT_FONT_PT, color=sci_style.INK,
                        ha="left", bbox=bbox, what=gid)


def elbow(ax, points: Sequence[Sequence[float]], *, id: str, label: str | None = None):  # noqa: A002
    """直角折线：`points` 依次连成水平 / 竖直段（斜段、零长段 → `SchematicError`），只有最后一段带箭头。
    `label` 写在最长段中点旁（7 pt 墨色，白底）。gid `edge:<id>`；带标签的边 id 用 `"<from>-><to>"`。"""
    gid = f"edge:{id}"
    pts = [_check_point(ax, p, gid) for p in points]
    if len(pts) < 2:
        raise SchematicError(f"{gid}：折线至少两个点")
    for a, b in zip(pts, pts[1:]):
        dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
        if dx < 1e-9 and dy < 1e-9:
            raise SchematicError(f"{gid}：折线有零长段 {a}")
        if dx > 1e-9 and dy > 1e-9:
            raise SchematicError(f"{gid}：折线段 {a} → {b} 不是水平或竖直（示意图连线用直角折线）")
    _claim(ax, gid)
    try:
        lab = _edge_label(ax, pts, label, gid) if label else None
    except SchematicError:
        _release(ax, gid)
        raise
    if len(pts) > 2:
        xs, ys = zip(*pts[:-1])
        ax.add_line(Line2D(xs, ys, linewidth=sci_style.SCHEMATIC_EDGE_PT, color=sci_style.INK, zorder=Z_EDGE,
                           solid_capstyle="butt", solid_joinstyle="miter", gid=gid))
    arrow_patch = _arrow_patch(ax, pts[-2], pts[-1], gid)
    return arrow_patch if lab is None else (arrow_patch, lab)


def arrow(ax, p: Sequence[float], q: Sequence[float], *, id: str, kind: str = "straight",  # noqa: A002
          via: str = "h", label: str | None = None):
    """箭头 `p → q`：`kind="straight"` 直连；`"elbow"` 走一个直角（`via="h"` 先水平后竖直，`"v"` 先竖直后水平）。
    0.6 pt 墨色、小 `-|>` 头。gid `edge:<id>`。"""
    p = (float(p[0]), float(p[1]))
    q = (float(q[0]), float(q[1]))
    if kind == "elbow":
        if via not in ("h", "v"):
            raise SchematicError(f"edge:{id}：via 只能是 h / v，得到 {via!r}")
        if abs(p[0] - q[0]) < 1e-9 or abs(p[1] - q[1]) < 1e-9:
            return elbow(ax, [p, q], id=id, label=label)
        corner = (q[0], p[1]) if via == "h" else (p[0], q[1])
        return elbow(ax, [p, corner, q], id=id, label=label)
    if kind != "straight":
        raise SchematicError(f"edge:{id}：kind 只能是 straight / elbow，得到 {kind!r}")
    gid = f"edge:{id}"
    _check_point(ax, p, gid)
    _check_point(ax, q, gid)
    _claim(ax, gid)
    try:
        lab = _edge_label(ax, [p, q], label, gid) if label else None
    except SchematicError:
        _release(ax, gid)
        raise
    a = _arrow_patch(ax, p, q, gid)
    return a if lab is None else (a, lab)


# ——————————————————————————— 图元 ———————————————————————————

def sum_node(ax, xy: Sequence[float], r: float = 0.07, *, id: str):  # noqa: A002
    """⊕ 汇合节点：圆（纸色填充、墨色 0.6 pt）+ 横竖两笔（描边，不依赖字体字形）。gid `glyph:<id>`。"""
    gid = f"glyph:{id}"
    x, y = float(xy[0]), float(xy[1])
    _check_rect(ax, x - r, y - r, 2 * r, 2 * r, gid)
    _claim(ax, gid)
    ax.add_patch(Circle((x, y), r, facecolor=sci_style.PAPER, edgecolor=sci_style.INK,
                        linewidth=sci_style.SCHEMATIC_EDGE_PT, zorder=Z_NODE, gid=gid))
    d = r * 0.55
    for xs, ys in (([x - d, x + d], [y, y]), ([x, x], [y - d, y + d])):
        ax.add_line(Line2D(xs, ys, color=sci_style.INK, linewidth=sci_style.SCHEMATIC_EDGE_PT, zorder=Z_NODE + 0.5,
                           solid_capstyle="butt", gid=gid))
    return gid


def matrix_glyph(ax, xy: Sequence[float], wh: Sequence[float], *, id: str, rows: int = 3,  # noqa: A002
                 cols: int = 8, roles: Sequence[str] = ("contrast", "variant2", "proposed"),
                 edge_role: str | None = None, caption: str | None = None):
    """色块矩阵（「对象 × 日期」这类表的示意）：每行取一个角色，同一角色两档淡色交替（确定性图案）；
    白细缝、外框（`edge_role` 角色色或注释灰）；`caption` 写在下方（7 pt 注释灰）。gid `glyph:<id>`。"""
    gid = f"glyph:{id}"
    x, y = float(xy[0]), float(xy[1])
    w, h = float(wh[0]), float(wh[1])
    if rows < 1 or cols < 1 or not roles:
        raise SchematicError(f"{gid}：rows / cols ≥ 1、roles 非空")
    for rl in roles:
        _role(rl, gid)
    if edge_role is not None:
        _role(edge_role, gid)
    _check_rect(ax, x, y, w, h, gid)
    _claim(ax, gid)
    try:
        cap = (_placed_text(ax, x + w / 2.0, y - 0.03, caption, gid=gid, size=sci_style.ANNOT_FONT_PT,
                            color=sci_style.ANNOT_GRAY, va="top", what=gid) if caption else None)
    except SchematicError:
        _release(ax, gid)
        raise
    cw, rh = w / cols, h / rows
    for r in range(rows):
        role = roles[r % len(roles)]
        dark, light = sci_style.tint(role, 0.55), sci_style.tint(role, 0.8)
        for c in range(cols):
            face = dark if (c * 7 + r * 3) % 5 < 2 else light
            ax.add_patch(Rectangle((x + c * cw, y + (rows - 1 - r) * rh), cw, rh, facecolor=face,
                                   edgecolor=sci_style.PAPER, linewidth=0.3, zorder=Z_GLYPH, gid=gid))
    edge = sci_style.ROLE_COLORS[edge_role] if edge_role else sci_style.ANNOT_GRAY
    ax.add_patch(Rectangle((x, y), w, h, fill=False, edgecolor=edge, linewidth=0.5, zorder=Z_GLYPH + 0.5, gid=gid))
    return cap


def sparkline(ax, xy: Sequence[float], wh: Sequence[float], values: Sequence[float], role: str, *,
              id: str, ticks: Sequence[str] = ("1", "28"), ylabel: str | None = None,  # noqa: A002
              caption: str | None = None):
    """迷你曲线（输出序列的示意，不是数据）：极简 L 形坐标（注释灰 0.5 pt）+ 角色色曲线（值按最小最大缩放到框内）；
    `ticks` 均匀写在横轴下（7 pt 注释灰），`ylabel` 竖写在左，`caption` 写在上方（7 pt 墨色）。gid `glyph:<id>`。"""
    gid = f"glyph:{id}"
    _role(role, gid)
    x, y = float(xy[0]), float(xy[1])
    w, h = float(wh[0]), float(wh[1])
    v = np.asarray([float(a) for a in values], dtype=float)
    if v.size < 2 or not np.all(np.isfinite(v)):
        raise SchematicError(f"{gid}：values 至少两个有限数")
    _check_rect(ax, x, y, w, h, gid)
    _claim(ax, gid)
    texts = []
    try:
        ticks = list(ticks or ())
        for i, tk in enumerate(ticks):
            tx = x if len(ticks) == 1 else x + w * i / (len(ticks) - 1)
            texts.append(_placed_text(ax, tx, y - 0.025, str(tk), gid=gid, size=sci_style.ANNOT_FONT_PT,
                                      color=sci_style.ANNOT_GRAY, va="top", what=gid))
        if ylabel:
            texts.append(_placed_text(ax, x - 0.03, y + h / 2.0, ylabel, gid=gid, size=sci_style.ANNOT_FONT_PT,
                                      color=sci_style.ANNOT_GRAY, ha="right", rotation=90.0, what=gid))
        if caption:
            texts.append(_placed_text(ax, x + w / 2.0, y + h + 0.03, caption, gid=gid, size=sci_style.ANNOT_FONT_PT,
                                      color=sci_style.INK, va="bottom", what=gid))
    except SchematicError:
        for t in texts:
            t.remove()
        _release(ax, gid)
        raise
    ax.add_line(Line2D([x, x, x + w], [y + h, y, y], color=sci_style.ANNOT_GRAY, linewidth=0.5, zorder=Z_GLYPH,
                       solid_joinstyle="miter", gid=gid))
    lo, hi = float(v.min()), float(v.max())
    norm = (v - lo) / (hi - lo) if hi > lo else np.full_like(v, 0.5)
    ax.add_line(Line2D(np.linspace(x, x + w, v.size), y + h * (0.1 + 0.8 * norm),
                       color=sci_style.ROLE_COLORS[role], linewidth=0.8, zorder=Z_GLYPH + 0.5,
                       solid_capstyle="round", gid=gid))
    return texts


def timeline(ax, xy: Sequence[float], w: float, segments: Iterable[Mapping[str, Any]], *, id: str,  # noqa: A002
             cut_at: int | None = None, cut_label: str | None = None, height: float = 0.24):
    """横向时间轴：`segments=[{text, role, weight?}]` 按 `weight`（缺省 1）分宽，每段 `tint(role)` 填充、角色色描边、
    8 pt 墨色文字（放不下 → `SchematicError`）；下方墨色时间箭头；`cut_at`（段边界序号 1…n−1）画截止日虚线，
    `cut_label` 写在虚线顶（7 pt）。gid `glyph:<id>`。"""
    gid = f"glyph:{id}"
    segs = [dict(s) for s in segments]
    if not segs:
        raise SchematicError(f"{gid}：segments 不能为空")
    for s in segs:
        _role(str(s.get("role")), gid)
        if not isinstance(s.get("text"), str):
            raise SchematicError(f"{gid}：每段要有 text")
    x, y, w, hgt = float(xy[0]), float(xy[1]), float(w), float(height)
    weights = [float(s.get("weight", 1.0)) for s in segs]
    if any(wt <= 0 for wt in weights):
        raise SchematicError(f"{gid}：weight 要为正")
    total = sum(weights)
    _check_rect(ax, x, y - 0.1, w + 0.1, hgt + 0.1, gid)
    if cut_at is not None and not (isinstance(cut_at, int) and 1 <= cut_at <= len(segs) - 1):
        raise SchematicError(f"{gid}：cut_at 是段边界序号 1…{len(segs) - 1}，得到 {cut_at!r}")
    _claim(ax, gid)
    made: list[Any] = []
    try:
        cx = x
        for s, wt in zip(segs, weights):
            sw = w * wt / total
            t = _text(ax, cx + sw / 2.0, y + hgt / 2.0, s["text"], gid=gid, size=sci_style.NODE_FONT_PT,
                      color=sci_style.INK)
            made.append(t)
            _fit(t, s["text"], sw - 2 * NODE_PAD_X_IN, hgt - 2 * NODE_PAD_Y_IN, f"{gid} 段 {s['text']!r}")
            cx += sw
        cut_x = None
        if cut_at is not None:
            cut_x = x + w * sum(weights[:cut_at]) / total
            if cut_label:
                made.append(_placed_text(ax, cut_x, y + hgt + 0.08, cut_label, gid=gid, size=sci_style.ANNOT_FONT_PT,
                                         color=sci_style.INK, va="bottom", what=gid))
    except SchematicError:
        for t in made:
            if t.axes is not None:
                t.remove()
        _release(ax, gid)
        raise
    cx = x
    for s, wt in zip(segs, weights):
        sw = w * wt / total
        role = str(s["role"])
        ax.add_patch(Rectangle((cx, y), sw, hgt, facecolor=sci_style.tint(role),
                               edgecolor=sci_style.ROLE_COLORS[role], linewidth=sci_style.SCHEMATIC_EDGE_PT,
                               zorder=Z_NODE, gid=gid))
        cx += sw
    _arrow_patch(ax, (x, y - 0.07), (x + w + 0.09, y - 0.07), gid)
    if cut_x is not None:
        ax.add_line(Line2D([cut_x, cut_x], [y - 0.1, y + hgt + 0.06], color=sci_style.INK,
                           linewidth=sci_style.SCHEMATIC_EDGE_PT, linestyle=(0, (3, 2)), zorder=Z_NODE + 0.5, gid=gid))
    return made


def checklist(ax, xy: Sequence[float], items: Sequence[str], role: str, *, id: str,  # noqa: A002
              row_h: float = 0.2, w: float | None = None):
    """勾选清单：左下 `xy`，第一项在最上；每项 = 小方框（`tint(role)` 填充、角色色描边）+ 角色色勾（描边）+
    8 pt 墨色文字。给了 `w` 就核文字不超宽。gid `glyph:<id>`。"""
    gid = f"glyph:{id}"
    _role(role, gid)
    items = [str(s) for s in items]
    if not items:
        raise SchematicError(f"{gid}：items 不能为空")
    x, y, rh = float(xy[0]), float(xy[1]), float(row_h)
    s = min(0.11, rh * 0.6)
    _check_rect(ax, x, y, s, rh * len(items), gid)
    _claim(ax, gid)
    made = []
    try:
        for i, item in enumerate(items):
            cy = y + (len(items) - 1 - i) * rh + rh / 2.0
            t = _placed_text(ax, x + s + 0.06, cy, item, gid=gid, size=sci_style.NODE_FONT_PT, color=sci_style.INK,
                             ha="left", what=gid)
            made.append(t)
            if w is not None and _extent_in(t)[2] > x + float(w) + 1e-9:
                raise SchematicError(f"{gid}：清单项 {item!r} 超出宽度 {w} in")
    except SchematicError:
        for t in made:
            if t.axes is not None:
                t.remove()
        _release(ax, gid)
        raise
    color = sci_style.ROLE_COLORS[role]
    for i in range(len(items)):
        cy = y + (len(items) - 1 - i) * rh + rh / 2.0
        bx, by = x, cy - s / 2.0
        ax.add_patch(Rectangle((bx, by), s, s, facecolor=sci_style.tint(role), edgecolor=color, linewidth=0.5,
                               zorder=Z_NODE, gid=gid))
        ax.add_line(Line2D([bx + 0.2 * s, bx + 0.42 * s, bx + 0.82 * s], [by + 0.52 * s, by + 0.25 * s, by + 0.8 * s],
                           color=color, linewidth=0.8, zorder=Z_NODE + 0.5, solid_capstyle="round",
                           solid_joinstyle="round", gid=gid))
    return made


def config_table(ax, xy: Sequence[float], rows: Sequence[Sequence[str]], *, id: str,  # noqa: A002
                 col_widths: Sequence[float] | None = None, row_h: float = 0.17, header: bool = True):
    """小表（参数表）：左下 `xy`，第一行在最上（`header=True` 时是表头）；文字 7 pt 墨色左对齐；上下粗线
    0.6 pt、表头下细线 0.4 pt（三线表）。`col_widths` 缺省按最宽的格量；给了就核格子不超宽。gid `glyph:<id>`。"""
    gid = f"glyph:{id}"
    rows = [[str(c) for c in r] for r in rows]
    if not rows or not all(rows):
        raise SchematicError(f"{gid}：rows 不能为空")
    ncol = max(len(r) for r in rows)
    x, y, rh = float(xy[0]), float(xy[1]), float(row_h)
    n = len(rows)
    _claim(ax, gid)
    made = []
    try:
        cells: list[tuple[int, int, Any]] = []
        for i, r in enumerate(rows):
            cy = y + (n - 1 - i) * rh + rh / 2.0
            for j, c in enumerate(r):
                t = _text(ax, x, cy, c, gid=gid, size=sci_style.ANNOT_FONT_PT, color=sci_style.INK, ha="left")
                made.append(t)
                cells.append((i, j, t))
        widths = []
        for j in range(ncol):
            need = max((_extent_in(t)[2] - _extent_in(t)[0] for _i, jj, t in cells if jj == j), default=0.0)
            if col_widths is not None:
                if need + 0.08 > float(col_widths[j]) + 1e-9:
                    raise SchematicError(f"{gid}：第 {j + 1} 列要 {need + 0.08:.3f} in，给的 {col_widths[j]} in")
                widths.append(float(col_widths[j]))
            else:
                widths.append(need + 0.12)
        total_w = sum(widths)
        _check_rect(ax, x, y, total_w, rh * n, gid)
        offs = [x + sum(widths[:j]) for j in range(ncol)]
        for _i, j, t in cells:
            t.set_x(offs[j] + 0.04)
            _check_text_inside(ax, t, gid)
    except SchematicError:
        for t in made:
            if t.axes is not None:
                t.remove()
        _release(ax, gid)
        raise
    rules = [(y + n * rh, 0.6), (y, 0.6)]
    if header and n > 1:
        rules.append((y + (n - 1) * rh, 0.4))
    for ry, lw in rules:
        ax.add_line(Line2D([x, x + total_w], [ry, ry], color=sci_style.INK, linewidth=lw, zorder=Z_GLYPH,
                           solid_capstyle="butt", gid=gid))
    return made


def dimension(ax, p: Sequence[float], q: Sequence[float], text: str, *, id: str,  # noqa: A002
              orient: str = "h"):
    """尺寸标注：`p ↔ q` 双箭头（`orient="h"` 要求同高，`"v"` 要求同 x）+ 两端短竖（横）线 + 中点文字（7 pt 墨色，白底）。
    gid `glyph:<id>`。"""
    gid = f"glyph:{id}"
    p = _check_point(ax, p, gid)
    q = _check_point(ax, q, gid)
    if orient == "h" and abs(p[1] - q[1]) > 1e-9:
        raise SchematicError(f"{gid}：orient=h 要求两端同高")
    if orient == "v" and abs(p[0] - q[0]) > 1e-9:
        raise SchematicError(f"{gid}：orient=v 要求两端同 x")
    if orient not in ("h", "v"):
        raise SchematicError(f"{gid}：orient 只能是 h / v")
    _claim(ax, gid)
    bbox = {"boxstyle": "square,pad=0.12", "facecolor": sci_style.PAPER, "edgecolor": "none"}
    mx, my = (p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0
    try:
        if orient == "h":
            t = _placed_text(ax, mx, my + 0.03, text, gid=gid, size=sci_style.ANNOT_FONT_PT, color=sci_style.INK,
                             va="bottom", bbox=bbox, what=gid)
        else:
            t = _placed_text(ax, mx + 0.035, my, text, gid=gid, size=sci_style.ANNOT_FONT_PT, color=sci_style.INK,
                             ha="left", bbox=bbox, what=gid)
    except SchematicError:
        _release(ax, gid)
        raise
    _arrow_patch(ax, p, q, gid, style="<|-|>", lw=0.5)
    e = 0.04
    for (ex, ey) in (p, q):
        xs, ys = (([ex, ex], [ey - e, ey + e]) if orient == "h" else ([ex - e, ex + e], [ey, ey]))
        ax.add_line(Line2D(xs, ys, color=sci_style.INK, linewidth=0.5, zorder=Z_EDGE, gid=gid))
    return t


# ——————————————————————————— 规格取项 ———————————————————————————

def _schematic_of(row: Mapping[str, Any]) -> Mapping[str, Any]:
    sch = row.get("schematic") if isinstance(row, Mapping) else None
    if not isinstance(sch, Mapping):
        raise SchematicError(f"规格行 {row.get('name') if isinstance(row, Mapping) else row!r} 没有 schematic 对象")
    return sch


def _find(items, key: str, value: str, what: str, row) -> dict[str, Any]:
    for it in items or []:
        if isinstance(it, Mapping) and it.get(key) == value:
            return copy.deepcopy(dict(it))
    raise SchematicError(f"规格行 {row.get('name')} 的 schematic 里没有{what} {value!r}")


def spec_node(row: Mapping[str, Any], node_id: str) -> dict[str, Any]:
    """规格节点 `{id, text, role}`（深拷贝；文字即工作区规格里占位已替换的原文）。"""
    return _find(_schematic_of(row).get("nodes"), "id", node_id, "节点", row)


def spec_panel(row: Mapping[str, Any], label: str) -> dict[str, Any]:
    return _find(_schematic_of(row).get("panels"), "label", label, "面板", row)


def spec_glyph(row: Mapping[str, Any], glyph_id: str) -> dict[str, Any]:
    return _find(_schematic_of(row).get("glyphs"), "id", glyph_id, "图元", row)


def spec_edge(row: Mapping[str, Any], frm: str, to: str) -> dict[str, Any]:
    for e in _schematic_of(row).get("edges") or []:
        if isinstance(e, Mapping) and e.get("from") == frm and e.get("to") == to:
            return copy.deepcopy(dict(e))
    raise SchematicError(f"规格行 {row.get('name')} 的 schematic 里没有边 {edge_key(frm, to)}")


def node_from_spec(ax, row: Mapping[str, Any], node_id: str, xy: Sequence[float], wh: Sequence[float], *,
                   shape: str = "round"):
    """按规格节点画 `box`（文字、角色逐字取规格）。"""
    n = spec_node(row, node_id)
    return box(ax, xy, wh, n["text"], n["role"], id=node_id, shape=shape)


def panel_from_spec(ax, row: Mapping[str, Any], label: str, box_: Sequence[float]):
    """按规格面板画 `panel`（标题逐字取规格）。"""
    p = spec_panel(row, label)
    return panel(ax, box_, label, p.get("title"))
