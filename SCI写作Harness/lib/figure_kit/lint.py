#!/usr/bin/env python3
"""版式 lint（W9-1，机械闸；计划 `2026-09-26-图表样式升级与扩图.md` §十一 W9-1；契约 1.2 §十六——W9-3 把 W9-1 的
契约 delta 并入契约，delta 文件已删）。

```python
from figure_kit import lint
findings = lint.lint(fig, allow=row.get("layout_allow") or ())   # save() 自动跑，出图脚本也可以先自查
for f in findings:
    print(f.line())                                               # LINT <rule> | <artists> | <message>
```

在 Agg 画布上按图的 dpi `fig.canvas.draw()` 一次，然后全部在**显示坐标**（像素）里算；不碰 rcParams
（`sci_style.apply()` 的快照不变），不改图（量旋转文字时临时置零、立即还原）。

| rule | 判定 |
|---|---|
| `text_outside_canvas` | 任一文字包围盒不完全在画幅内（容差 0.005 in，与示意图原语同口径） |
| `text_overlap` | 两个文字的包围盒各向外加 1 pt 后相交；同一图例内部的条目、同一轴同一侧的刻度标签（归 `ticklabel_overlap`）不算 |
| `legend_over_data` | 图例包围盒（有框 = 整个框；无框 = 句柄 + 文字的内容盒）与任一 `series:` / `band:` / `matrix:` 图元的实际显示形状相交（线按路径与标记点、柱与图像按包围盒、误差带按填充多边形；都先裁到图元自己的裁剪框） |
| `text_over_line` | 文字包围盒与任一画出线条的 `Line2D` 路径（含 `ref:`）相交；示意图的边（`FancyArrowPatch`）与节点 / 面板框线（`node:` / `panel:`）也算线；节点文字与**自己的**框（同一 `node:` gid）不算；图例文字对数据线不算（归 `legend_over_data`） |
| `ticklabel_overlap` | 同一轴同一侧按位置相邻的两个刻度标签包围盒相交（不加边距） |

- **包围盒**：文字用实际渲染范围（`Text.get_window_extent`；标注只量文字，不含箭头）；旋转角不是 90° 整数倍的文字用**转正的矩形**（中心、宽高、角度），
  不用轴对齐外包框——斜排的刻度标签彼此错开时外包框会假相交。
- **排除**：空文字；只有数学段、内容是单个符号的「字形标记」（如 `$\\bullet$`、`$\\star$`，不查重叠与压线，出画幅照查）；
  包围盒完全相同的两个文字（重复绘制）；同一图例内部；节点文字与自己的框。`set_clip_on(True)` 的文字照常按完整包围盒算。
- **线**只看真画出线段的 `Line2D`（线型不是 `None`、线宽 > 0）；只画标记的 `Line2D` 不算线。坐标轴框（spine）与网格线不算。
- **允许清单**：规格行 `layout_allow[]{rule, text_contains, reason}`——同一 rule、`text_contains`（空白归一后）是该
  finding 任一相关文字的子串、`reason` 去空白后 ≥ 5 字，才放行（`allowed=True`，记理由）；理由空白的条目不放行
  （检查器另判 `layout_allow_without_reason`）。
- `save()` 把结果写进 manifest `layout{rules, findings[], allowed[]}` 并按固定格式打到 stdout；控制器
  （`draw_figures.finalize`，W9-3）复现时有未放行 finding 的图不同步；`check_figure_style` 没有活图，**不重跑**，
  只信 manifest（`layout_lint_failed`）。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

__all__ = [
    "RULES",
    "TEXT_PAD_PT",
    "CANVAS_TOL_IN",
    "LAYOUT_ALLOW_REASON_MIN",
    "Finding",
    "lint",
    "match_allow",
    "allow_entry_valid",
    "layout_record",
    "report_lines",
]

RULES: tuple[str, ...] = (
    "text_outside_canvas",
    "text_overlap",
    "legend_over_data",
    "text_over_line",
    "ticklabel_overlap",
)
#: `text_overlap` 每个文字包围盒向外加的边距（pt）。
TEXT_PAD_PT = 1.0
#: 出画幅容差（英寸）——与 `schematic.EDGE_TOL_IN` 同口径。
CANVAS_TOL_IN = 0.005
#: 允许清单理由去空白后的最短字数（与 `style_overrides` 同，契约 §九）。
LAYOUT_ALLOW_REASON_MIN = 5
DATA_GID_PREFIXES: tuple[str, ...] = ("series:", "band:", "matrix:")
#: 相交判定的收缩量（像素）：只擦边（共享一条边 / 一个点）不算相交，避免浮点零碰撞。
_EPS_PX = 0.01
_SHORT = 48

_MATH_RE = re.compile(r"(?<!\\)\$.*?(?<!\\)\$", re.S)
#: 「字形标记」允许的 mathtext 符号命令（纯符号，不是字母或数字）。
_GLYPH_CMDS = frozenset({
    "bullet", "circ", "bigcirc", "star", "bigstar", "ast", "times", "cdot", "oplus", "otimes", "odot",
    "ominus", "boxdot", "boxplus", "boxtimes", "diamond", "lozenge", "blacklozenge", "square", "blacksquare",
    "triangle", "vartriangle", "blacktriangle", "blacktriangledown", "triangleleft", "triangleright",
    "blacktriangleleft", "blacktriangleright", "dagger", "ddagger", "checkmark", "clubsuit", "spadesuit",
    "heartsuit", "diamondsuit", "circledast", "circledcirc", "divideontimes", "star",
})


# ——————————————————————————— 结果 ———————————————————————————

@dataclass(frozen=True)
class Finding:
    """一条版式问题。`artists` 是相关图元的描述（gid 或种类 + 文字，如 `ref:spring`、`xtick "0.5"`）；
    `texts` 是相关文字原文（空白归一；允许清单按它匹配）；`allowed=True` 时 `reason` 是放行理由。"""

    rule: str
    artists: tuple[str, ...]
    message: str
    allowed: bool = False
    texts: tuple[str, ...] = ()
    reason: str | None = None

    def line(self, figure: str | None = None) -> str:
        """stdout 固定格式：`LINT <rule> | <artists> | <message>`（放行的前缀 `LINT-ALLOWED`，末尾加理由）。"""
        arts = ", ".join(_one_line(a) for a in self.artists)
        msg = _one_line(self.message)
        if figure:
            msg = f"{figure}: {msg}"
        if self.allowed:
            return f"LINT-ALLOWED {self.rule} | {arts} | {msg} | reason: {_one_line(self.reason or '')}"
        return f"LINT {self.rule} | {arts} | {msg}"

    def to_json(self) -> dict[str, Any]:
        doc: dict[str, Any] = {
            "rule": self.rule,
            "artists": list(self.artists),
            "texts": list(self.texts),
            "message": self.message,
        }
        if self.allowed:
            doc["reason"] = self.reason
        return doc


def _one_line(s: str) -> str:
    """一行化：空白归一，竖线换成 `¦`（竖线是 stdout 格式的分隔符）。"""
    return " ".join(str(s).split()).replace("|", "¦")


def _norm(s: Any) -> str:
    return " ".join(str(s).split())


def _short(s: str) -> str:
    s = _norm(s)
    return s if len(s) <= _SHORT else s[: _SHORT - 1] + "…"


# ——————————————————————————— 允许清单 ———————————————————————————

def allow_entry_valid(entry: Any) -> bool:
    """允许清单条目能用：rule 认识、`text_contains` 非空白、`reason` 去空白后 ≥ 5 字。"""
    return (isinstance(entry, Mapping)
            and entry.get("rule") in RULES
            and bool(_norm(entry.get("text_contains", "")))
            and len(str(entry.get("reason") or "").strip()) >= LAYOUT_ALLOW_REASON_MIN)


def match_allow(rule: str, texts: Iterable[str], allow: Iterable[Any]) -> Mapping[str, Any] | None:
    """第一条命中的允许清单条目（同 rule，`text_contains` 是任一相关文字的子串，理由合格）；没有 → `None`。
    lint 与 `check_figure_style`（复核 manifest 里的放行记录）共用。"""
    normed = [_norm(t) for t in texts]
    for entry in allow or ():
        if not allow_entry_valid(entry) or entry.get("rule") != rule:
            continue
        needle = _norm(entry["text_contains"])
        if any(needle in t for t in normed):
            return entry
    return None


# ——————————————————————————— 几何 ———————————————————————————

@dataclass(frozen=True)
class _Rect:
    """转正矩形（显示像素）：中心、半宽、半高、角度（弧度，逆时针）。"""

    cx: float
    cy: float
    hw: float
    hh: float
    theta: float = 0.0

    def padded(self, pad: float) -> "_Rect":
        return replace(self, hw=self.hw + pad, hh=self.hh + pad)

    def corners(self) -> np.ndarray:
        c, s = math.cos(self.theta), math.sin(self.theta)
        ux, uy = np.array([c, s]), np.array([-s, c])
        ctr = np.array([self.cx, self.cy])
        return np.array([ctr + sx * self.hw * ux + sy * self.hh * uy
                         for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))])

    def axes(self) -> list[np.ndarray]:
        c, s = math.cos(self.theta), math.sin(self.theta)
        return [np.array([c, s]), np.array([-s, c])]


def _rects_overlap(a: _Rect, b: _Rect) -> bool:
    """分离轴定理：两个转正矩形的内部相交（只擦边不算）。"""
    ca, cb = a.corners(), b.corners()
    for n in (*a.axes(), *b.axes()):
        pa, pb = ca @ n, cb @ n
        if pa.max() <= pb.min() + _EPS_PX or pb.max() <= pa.min() + _EPS_PX:
            return False
    return True


def _clip_segments(p0: np.ndarray, p1: np.ndarray, box: Sequence[float]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Liang–Barsky（向量化）：线段 `p0→p1`（N×2）与闭矩形 `box=(x0, y0, x1, y1)` 的交段。返回 `(相交掩码, q0, q1)`。"""
    xmin, ymin, xmax, ymax = box
    d = p1 - p0
    n = len(p0)
    t0 = np.zeros(n)
    t1 = np.ones(n)
    ok = np.ones(n, dtype=bool)
    for p, q in ((-d[:, 0], p0[:, 0] - xmin), (d[:, 0], xmax - p0[:, 0]),
                 (-d[:, 1], p0[:, 1] - ymin), (d[:, 1], ymax - p0[:, 1])):
        zero = p == 0
        ok &= ~(zero & (q < 0))
        with np.errstate(divide="ignore", invalid="ignore"):
            r = np.where(zero, 0.0, q / np.where(zero, 1.0, p))
        t0 = np.where(p < 0, np.maximum(t0, r), t0)
        t1 = np.where(p > 0, np.minimum(t1, r), t1)
    ok &= t0 <= t1
    return ok, p0 + t0[:, None] * d, p0 + t1[:, None] * d


def _segments_hit_rect(p0: np.ndarray, p1: np.ndarray, rect: _Rect, clip: Sequence[float] | None) -> bool:
    """线段组（先裁到 `clip`）是否穿进文字矩形的内部。"""
    if not len(p0):
        return False
    if clip is not None:
        ok, p0, p1 = _clip_segments(p0, p1, clip)
        p0, p1 = p0[ok], p1[ok]
        if not len(p0):
            return False
    hw, hh = rect.hw - _EPS_PX, rect.hh - _EPS_PX
    if hw <= 0 or hh <= 0:
        return False
    ctr = np.array([rect.cx, rect.cy])
    a, b = p0 - ctr, p1 - ctr
    if rect.theta:
        c, s = math.cos(-rect.theta), math.sin(-rect.theta)
        rot = np.array([[c, -s], [s, c]])
        a, b = a @ rot.T, b @ rot.T
    ok, _q0, _q1 = _clip_segments(a, b, (-hw, -hh, hw, hh))
    return bool(ok.any())


def _box_overlap(a: Sequence[float], b: Sequence[float]) -> bool:
    return (min(a[2], b[2]) - max(a[0], b[0]) > _EPS_PX) and (min(a[3], b[3]) - max(a[1], b[1]) > _EPS_PX)


def _intersect_box(a: Sequence[float], b: Sequence[float] | None) -> tuple[float, float, float, float] | None:
    if b is None:
        return tuple(a)  # type: ignore[return-value]
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    if x1 - x0 <= _EPS_PX or y1 - y0 <= _EPS_PX:
        return None
    return (x0, y0, x1, y1)


def _polylines(path, transform) -> list[np.ndarray]:
    """路径 → 显示坐标折线组（曲线已线性化；非有限点处断开）。"""
    tp = transform.transform_path(path)
    out: list[np.ndarray] = []
    for poly in tp.to_polygons(closed_only=False):
        arr = np.asarray(poly, dtype=float)
        if arr.ndim != 2 or len(arr) < 2:
            continue
        good = np.all(np.isfinite(arr), axis=1)
        start = None
        for i, g in enumerate(list(good) + [False]):
            if g and start is None:
                start = i
            elif not g and start is not None:
                if i - start >= 2:
                    out.append(arr[start:i])
                start = None
    return out


def _segments(polys: Iterable[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    p0s, p1s = [], []
    for arr in polys:
        p0s.append(arr[:-1])
        p1s.append(arr[1:])
    if not p0s:
        return np.zeros((0, 2)), np.zeros((0, 2))
    return np.concatenate(p0s), np.concatenate(p1s)


def _clip_of(artist) -> tuple[float, float, float, float] | None:
    if not artist.get_clip_on():
        return None
    cb = artist.get_clip_box()
    if cb is None:
        return None
    x0, y0, x1, y1 = cb.extents
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


# ——————————————————————————— 收集文字 ———————————————————————————

@dataclass
class _Text:
    artist: Any
    text: str
    desc: str
    gid: str | None
    legend: int | None
    tick_axis: tuple[int, int] | None
    tick_pos: float | None
    glyph: bool
    aabb: tuple[float, float, float, float]
    rect: _Rect


def _is_glyph_marker(raw: str) -> bool:
    s = raw.strip()
    if not s.startswith("$") or _MATH_RE.sub("", s).strip():
        return False
    body = "".join(m.group(0)[1:-1] for m in _MATH_RE.finditer(s))
    body = re.sub(r"\\(?:mathbf|mathrm|boldsymbol|bf|rm)\b|[{}\s]", "", body)
    tokens = re.findall(r"\\[A-Za-z]+|.", body)
    if not tokens:
        return False
    return all((tk[1:] in _GLYPH_CMDS) if tk.startswith("\\") else not tk.isalnum() for tk in tokens)


def _text_rect(t, renderer, aabb: tuple[float, float, float, float]) -> _Rect:
    x0, y0, x1, y1 = aabb
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    ang = float(t.get_rotation()) % 360.0
    right_angle = min(abs(ang - k) for k in (0.0, 90.0, 180.0, 270.0, 360.0)) < 1e-6
    rotates = bool(getattr(t, "get_transform_rotates_text", lambda: False)())
    if right_angle or rotates:
        return _Rect(cx, cy, (x1 - x0) / 2.0, (y1 - y0) / 2.0, 0.0)
    from matplotlib.text import Text

    orig = t.get_rotation()
    try:
        t.set_rotation(0.0)
        bb = Text.get_window_extent(t, renderer=renderer)
    finally:
        t.set_rotation(orig)
    # 外包框的中心就是转正矩形的中心（绕任一点旋转都一样）
    return _Rect(cx, cy, bb.width / 2.0, bb.height / 2.0, math.radians(ang))


def _drawn_ticks(axis) -> list:
    try:
        return list(axis._update_ticks())  # noqa: SLF001 —— 与绘制同口径：只取视窗内实际画出的刻度
    except Exception:  # noqa: BLE001
        return list(axis.get_major_ticks())


def _collect_texts(fig, renderer) -> list[_Text]:
    from matplotlib.text import Text

    out: list[_Text] = []
    seen: set[int] = set()

    def add(t, kind: str, *, legend: int | None = None, tick_axis: tuple[int, int] | None = None,
            tick_pos: float | None = None) -> None:
        if t is None or not isinstance(t, Text) or id(t) in seen or not t.get_visible():
            return
        raw = t.get_text()
        if not raw or not raw.strip():
            return
        seen.add(id(t))
        # 只量文字本身：`Annotation.get_window_extent` 会把箭头也并进来
        bb = Text.get_window_extent(t, renderer=renderer)
        aabb = (float(bb.x0), float(bb.y0), float(bb.x1), float(bb.y1))
        if not all(math.isfinite(v) for v in aabb):
            return
        gid = t.get_gid() or None
        text = _norm(raw)
        desc = f'{gid or kind} "{_short(text)}"'
        out.append(_Text(artist=t, text=text, desc=desc, gid=gid, legend=legend, tick_axis=tick_axis,
                         tick_pos=tick_pos, glyph=_is_glyph_marker(raw), aabb=aabb,
                         rect=_text_rect(t, renderer, aabb)))

    def add_legend(leg, kind: str) -> None:
        if leg is None or not leg.get_visible():
            return
        add(leg.get_title(), f"{kind}-title", legend=id(leg))
        for t in leg.get_texts():
            add(t, kind, legend=id(leg))

    for ax in fig.axes:
        if not ax.get_visible():
            continue
        for t in (getattr(ax, "_left_title", None), ax.title, getattr(ax, "_right_title", None)):
            add(t, "title")
        if getattr(ax, "axison", True):
            for name, axis in (("x", ax.xaxis), ("y", ax.yaxis)):
                if not axis.get_visible():
                    continue
                add(axis.label, f"{name}label")
                add(axis.get_offset_text(), f"{name}offset")
                for tk in _drawn_ticks(axis):
                    for side, lab in ((1, tk.label1), (2, tk.label2)):
                        add(lab, f"{name}tick", tick_axis=(id(axis), side), tick_pos=float(tk.get_loc()))
        for t in ax.texts:
            add(t, "text")
        add_legend(ax.get_legend(), "legend")
    for leg in getattr(fig, "legends", []):
        add_legend(leg, "legend")
    for t in fig.texts:
        add(t, "figtext")
    for attr, kind in (("_suptitle", "suptitle"), ("_supxlabel", "supxlabel"), ("_supylabel", "supylabel")):
        add(getattr(fig, attr, None), kind)
    return out


# ——————————————————————————— 收集线与数据图元 ———————————————————————————

@dataclass
class _Line:
    desc: str
    gid: str | None
    data: bool
    p0: np.ndarray
    p1: np.ndarray
    clip: tuple[float, float, float, float] | None


def _draws_line(ln) -> bool:
    ls = ln.get_linestyle()
    return ls not in (None, "None", "none", "", " ") and float(ln.get_linewidth() or 0.0) > 0.0


def _has_markers(ln) -> bool:
    return ln.get_marker() not in (None, "None", "none", "", " ") and float(ln.get_markersize() or 0.0) > 0.0


def _collect_lines(fig) -> list[_Line]:
    from matplotlib.lines import Line2D
    from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

    out: list[_Line] = []

    def add(artist, desc: str, gid: str | None, data: bool) -> None:
        p0, p1 = _segments(_polylines(artist.get_path(), artist.get_transform()))
        if len(p0):
            out.append(_Line(desc=desc, gid=gid, data=data, p0=p0, p1=p1, clip=_clip_of(artist)))

    containers = [*fig.axes, fig]
    for ci, owner in enumerate(containers):
        if owner is not fig and not owner.get_visible():
            continue
        for i, ln in enumerate(getattr(owner, "lines", [])):
            if not isinstance(ln, Line2D) or not ln.get_visible() or not _draws_line(ln):
                continue
            gid = ln.get_gid() or None
            add(ln, gid or f"Line2D#{ci}.{i}", gid, bool(gid and gid.startswith(("series:", "band:"))))
        for i, p in enumerate(getattr(owner, "patches", [])):
            if not p.get_visible():
                continue
            gid = p.get_gid() or None
            if isinstance(p, FancyArrowPatch):
                add(p, gid or f"arrow#{ci}.{i}", gid, False)
            elif isinstance(p, FancyBboxPatch) and gid and gid.startswith(("node:", "panel:")):
                add(p, gid, gid, False)
    return out


@dataclass
class _Data:
    desc: str
    name: str
    artist: Any


def _collect_data(fig) -> list[_Data]:
    out: list[_Data] = []
    for ax in fig.axes:
        if not ax.get_visible():
            continue
        for a in (*ax.lines, *ax.patches, *ax.collections, *ax.images):
            gid = a.get_gid() or ""
            if a.get_visible() and gid.startswith(DATA_GID_PREFIXES):
                out.append(_Data(desc=gid, name=gid.split(":", 1)[1], artist=a))
    return out


def _data_hits_box(d: _Data, box: tuple[float, float, float, float], renderer, px_per_pt: float) -> bool:
    """数据图元的实际显示形状与轴对齐框 `box`（图例包围盒）相交？先裁到图元自己的裁剪框。"""
    from matplotlib.collections import Collection, LineCollection, PathCollection
    from matplotlib.image import AxesImage
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    a = d.artist
    clip = _clip_of(a)
    region = _intersect_box(box, clip)
    if region is None:
        return False
    if isinstance(a, Line2D):
        if _draws_line(a):
            p0, p1 = _segments(_polylines(a.get_path(), a.get_transform()))
            if len(p0):
                ok, _q0, _q1 = _clip_segments(p0, p1, (region[0] + _EPS_PX, region[1] + _EPS_PX,
                                                       region[2] - _EPS_PX, region[3] - _EPS_PX))
                if ok.any():
                    return True
        if _has_markers(a):
            xy = np.asarray(a.get_xydata(), dtype=float)
            xy = xy[np.all(np.isfinite(xy), axis=1)]
            if len(xy):
                pts = a.get_transform().transform(xy)
                r = float(a.get_markersize()) / 2.0 * px_per_pt
                if clip is not None:
                    inside = ((pts[:, 0] >= clip[0]) & (pts[:, 0] <= clip[2])
                              & (pts[:, 1] >= clip[1]) & (pts[:, 1] <= clip[3]))
                    pts = pts[inside]
                hit = ((pts[:, 0] + r > box[0]) & (pts[:, 0] - r < box[2])
                       & (pts[:, 1] + r > box[1]) & (pts[:, 1] - r < box[3]))
                if hit.any():
                    return True
        return False
    if isinstance(a, (AxesImage, Patch)) and not isinstance(a, Collection):
        bb = a.get_window_extent(renderer=renderer)
        return _box_overlap((bb.x0, bb.y0, bb.x1, bb.y1), region)
    if isinstance(a, PathCollection):
        offs = np.asarray(a.get_offsets(), dtype=float)
        if not len(offs):
            return False
        pts = a.get_offset_transform().transform(offs)
        sizes = np.asarray(a.get_sizes(), dtype=float)
        r = (np.sqrt(sizes) / 2.0 * px_per_pt) if len(sizes) else np.zeros(1)
        r = np.broadcast_to(r if len(r) == len(pts) else r[:1], (len(pts),))
        good = np.all(np.isfinite(pts), axis=1)
        pts, r = pts[good], r[good]
        return bool(((pts[:, 0] + r > region[0]) & (pts[:, 0] - r < region[2])
                     & (pts[:, 1] + r > region[1]) & (pts[:, 1] - r < region[3])).any())
    if isinstance(a, LineCollection):
        polys = []
        tr = a.get_transform()
        for seg in a.get_segments():
            arr = tr.transform(np.asarray(seg, dtype=float))
            if len(arr) >= 2:
                polys.append(arr)
        p0, p1 = _segments(polys)
        if not len(p0):
            return False
        ok, _q0, _q1 = _clip_segments(p0, p1, region)
        return bool(ok.any())
    if isinstance(a, Collection):
        from matplotlib.transforms import Bbox

        tr = a.get_transform()
        rb = Bbox.from_extents(*region)
        for path in a.get_paths():
            if tr.transform_path(path).intersects_bbox(rb, filled=True):
                return True
        return False
    return False


# ——————————————————————————— 规则 ———————————————————————————

def _canvas_findings(texts: list[_Text], W: float, H: float, dpi: float) -> list[Finding]:
    tol = CANVAS_TOL_IN * dpi
    out = []
    for t in texts:
        x0, y0, x1, y1 = t.aabb
        over = {"左": -x0, "下": -y0, "右": x1 - W, "上": y1 - H}
        bad = {k: v for k, v in over.items() if v > tol}
        if not bad:
            continue
        side = "、".join(f"{k}边超出 {v / dpi * 72.0:.1f} pt" for k, v in bad.items())
        out.append(Finding(
            rule="text_outside_canvas", artists=(t.desc,), texts=(t.text,),
            message=f"文字 \"{_short(t.text)}\" 出了画幅（{side}；画幅 {W / dpi:.2f}×{H / dpi:.2f} in）"
                    f"——移进画幅或加高 / 加宽画布（不缩字）",
        ))
    return out


def _same_bbox(a: _Text, b: _Text) -> bool:
    return all(abs(u - v) < _EPS_PX for u, v in zip(a.aabb, b.aabb))


def _overlap_findings(texts: list[_Text], pad_px: float) -> list[Finding]:
    out = []
    for i, a in enumerate(texts):
        if a.glyph:
            continue
        ra = a.rect.padded(pad_px)
        for b in texts[i + 1:]:
            if b.glyph:
                continue
            if a.legend is not None and a.legend == b.legend:
                continue
            if a.tick_axis is not None and a.tick_axis == b.tick_axis:
                continue  # 同轴同侧刻度标签归 ticklabel_overlap
            if _same_bbox(a, b):
                continue
            if not _box_overlap((a.aabb[0] - 2 * pad_px, a.aabb[1] - 2 * pad_px,
                                 a.aabb[2] + 2 * pad_px, a.aabb[3] + 2 * pad_px), b.aabb):
                continue
            if _rects_overlap(ra, b.rect.padded(pad_px)):
                out.append(Finding(
                    rule="text_overlap", artists=(a.desc, b.desc), texts=(a.text, b.text),
                    message=f"文字 \"{_short(a.text)}\" 与 \"{_short(b.text)}\" 重叠（各加 {TEXT_PAD_PT:g} pt 边距后相交）"
                            f"——挪开其中一个、缩短文字或加大画布",
                ))
    return out


def _legend_box(leg, renderer) -> tuple[float, float, float, float]:
    """图例实际遮挡的范围：有框（`frameon`）→ 整个图例框；无框 → 只算内容（图例句柄 + 文字 + 标题，
    不含看不见的 borderpad）。"""
    from matplotlib.text import Text

    if leg.get_frame_on():
        bb = leg.get_window_extent(renderer)
        return (float(bb.x0), float(bb.y0), float(bb.x1), float(bb.y1))
    parts = [Text.get_window_extent(t, renderer) for t in (leg.get_title(), *leg.get_texts())
             if t.get_visible() and t.get_text().strip()]
    handles = getattr(leg, "legend_handles", None) or getattr(leg, "legendHandles", None) or []
    parts += [h.get_window_extent(renderer) for h in handles if h is not None and h.get_visible()]
    parts = [b for b in parts if b.width > 0 or b.height > 0]
    if not parts:
        bb = leg.get_window_extent(renderer)
        return (float(bb.x0), float(bb.y0), float(bb.x1), float(bb.y1))
    return (min(b.x0 for b in parts), min(b.y0 for b in parts), max(b.x1 for b in parts), max(b.y1 for b in parts))


def _legend_findings(fig, texts: list[_Text], data: list[_Data], renderer, px_per_pt: float) -> list[Finding]:
    legends = []
    for ax in fig.axes:
        leg = ax.get_legend() if ax.get_visible() else None
        if leg is not None and leg.get_visible():
            legends.append(leg)
    legends.extend(leg for leg in getattr(fig, "legends", []) if leg.get_visible())
    out = []
    for leg in legends:
        box = _legend_box(leg, renderer)
        labels = tuple(t.text for t in texts if t.legend == id(leg))
        shown = ", ".join(f'"{_short(s)}"' for s in labels[:4]) + (" …" if len(labels) > 4 else "")
        for d in data:
            if _data_hits_box(d, box, renderer, px_per_pt):
                out.append(Finding(
                    rule="legend_over_data", artists=("legend", d.desc), texts=(*labels, d.name),
                    message=f"图例（{shown or '无文字'}）压在数据 {d.desc} 上——图例移出数据区"
                            f"（loc 换角、bbox_to_anchor 放到轴外、多子图用 charts.shared_legend）或改用 charts.direct_labels",
                ))
    return out


def _over_line_findings(texts: list[_Text], lines: list[_Line]) -> list[Finding]:
    out = []
    for t in texts:
        if t.glyph:
            continue
        x0, y0, x1, y1 = t.aabb
        for ln in lines:
            if t.legend is not None and ln.data:
                continue  # 图例压数据线归 legend_over_data
            if t.gid and ln.gid == t.gid and t.gid.startswith("node:"):
                continue  # 节点文字与自己的框
            lo = np.minimum(ln.p0, ln.p1)
            hi = np.maximum(ln.p0, ln.p1)
            near = (hi[:, 0] >= x0) & (lo[:, 0] <= x1) & (hi[:, 1] >= y0) & (lo[:, 1] <= y1)
            if not near.any():
                continue
            if _segments_hit_rect(ln.p0[near], ln.p1[near], t.rect, ln.clip):
                out.append(Finding(
                    rule="text_over_line", artists=(t.desc, ln.desc), texts=(t.text,),
                    message=f"线 {ln.desc} 穿过文字 \"{_short(t.text)}\"——把文字挪离线条"
                            f"（换位置 / 加偏移 / 换对齐），或把线让开",
                ))
    return out


def _ticklabel_findings(texts: list[_Text]) -> list[Finding]:
    groups: dict[tuple[int, int], list[_Text]] = {}
    for t in texts:
        if t.tick_axis is not None:
            groups.setdefault(t.tick_axis, []).append(t)
    out = []
    for items in groups.values():
        items = sorted(items, key=lambda t: t.tick_pos if t.tick_pos is not None else 0.0)
        for a, b in zip(items, items[1:]):
            if _same_bbox(a, b):
                continue
            if _rects_overlap(a.rect, b.rect):
                axis = a.desc.split(" ", 1)[0].replace("tick", "")
                out.append(Finding(
                    rule="ticklabel_overlap", artists=(a.desc, b.desc), texts=(a.text, b.text),
                    message=f"{axis} 轴相邻刻度标签 \"{_short(a.text)}\" 与 \"{_short(b.text)}\" 相交"
                            f"——减少刻度（MaxNLocator / 手设刻度）、缩短标签或旋转",
                ))
    return out


# ——————————————————————————— 入口 ———————————————————————————

def _agg_draw(fig):
    """在 Agg 画布上按图的 dpi 画一次，返回 `(renderer, 还原函数)`；不改 rcParams。"""
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    orig = fig.canvas
    if isinstance(orig, FigureCanvasAgg):
        canvas = orig
    else:
        canvas = FigureCanvasAgg(fig)  # 构造时把 fig.canvas 换成它，结束后换回

    def restore() -> None:
        if canvas is not orig:
            fig.set_canvas(orig)

    try:
        canvas.draw()
        renderer = canvas.get_renderer()
    except Exception:
        restore()
        raise
    return renderer, restore


def lint(fig, *, allow: Iterable[Mapping[str, Any]] = ()) -> list[Finding]:
    """版式 lint：返回全部 finding（命中允许清单的 `allowed=True`），按规则、图元排序。不抛版式异常。"""
    renderer, restore = _agg_draw(fig)
    try:
        dpi = float(fig.dpi)
        px_per_pt = dpi / 72.0
        W, H = float(fig.bbox.width), float(fig.bbox.height)
        texts = _collect_texts(fig, renderer)
        lines = _collect_lines(fig)
        data = _collect_data(fig)
        found: list[Finding] = []
        found += _canvas_findings(texts, W, H, dpi)
        found += _overlap_findings(texts, TEXT_PAD_PT * px_per_pt)
        found += _legend_findings(fig, texts, data, renderer, px_per_pt)
        found += _over_line_findings(texts, lines)
        found += _ticklabel_findings(texts)
    finally:
        restore()
    allow = list(allow or ())
    out = []
    for f in found:
        hit = match_allow(f.rule, f.texts, allow)
        out.append(replace(f, allowed=True, reason=str(hit["reason"]).strip()) if hit is not None else f)
    out.sort(key=lambda f: (RULES.index(f.rule), f.artists, f.message))
    return out


def layout_record(findings: Sequence[Finding]) -> dict[str, Any]:
    """manifest 条目的 `layout` 块：`{rules, findings[], allowed[]}`（`findings` 只放未放行的）。"""
    return {
        "rules": list(RULES),
        "findings": [f.to_json() for f in findings if not f.allowed],
        "allowed": [f.to_json() for f in findings if f.allowed],
    }


def report_lines(figure: str, findings: Sequence[Finding]) -> list[str]:
    """`save()` 打到 stdout 的行：每条未放行 `LINT …`、每条放行 `LINT-ALLOWED …`、末尾一行
    `LINT-SUMMARY <图名> | findings=<n> | allowed=<m>`（Codex 自检看这个：findings=0 才算过）。"""
    lines = [f.line(figure) for f in findings if not f.allowed]
    lines += [f.line(figure) for f in findings if f.allowed]
    n = sum(1 for f in findings if not f.allowed)
    lines.append(f"LINT-SUMMARY {figure} | findings={n} | allowed={len(findings) - n}")
    return lines
