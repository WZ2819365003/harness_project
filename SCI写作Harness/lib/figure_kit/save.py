#!/usr/bin/env python3
"""图落盘 + manifest 条目（切片 2 §3C / §6C-16 / §7C-7/9；契约 §七、§八）。

```python
entry = save.save(fig, OUT, "fig_trend", spec_row, [EVID / "data/x.csv"], None)
```

做的事（顺序固定）：

1. 风格核对：`sci_style.apply()` 调过、rcParams 未被越权改动（否则 `RcParamsTampered`，不出图）。
2. 出 `<out_dir>/<name>.pdf` + `<name>.png`（600 dpi）；`SOURCE_DATE_EPOCH=0`、PDF `CreationDate=None`，
   `bbox_inches=None`（尺寸以 figsize 为准）——同一脚本重跑逐字节一致，控制器才能做复现校验。
3. 实测：PDF 页框（pdfinfo）、PNG 像素 / 600、PDF 栅格对象数（pdfimages）；图里实际绘制的 `Text` 的字符数
   （去空白、去 `$…$`）记 `layers.text_objects`（检查器拿盘上 PDF 的可提取字符数与它比）。
4. 遍历图元记 `artists[]`（`Line2D / Rectangle / Text / PathCollection / PolyCollection / AxesImage` 的实际
   color / linewidth / fontsize / hatch / marker / linestyle）与每个规格系列的实际编码 `series[]`。
5. 从图元提取**实际绘图数据**（`Line2D.get_xydata()`、柱 `Rectangle` 高度 + 类别刻度、`AxesImage` 数组列）
   算 `actual_sha256`，与预期（`plot_data_expected`，缺省按规格现算）配对成 `plot_data[]`。
6. 写 `ManifestEntry` 进 `<out_dir 的上一级>/figure_manifest.json`（同名条目替换，原子写）。

W7（契约 1.1）：
- 示意图（`kind: schematic`）另记 `schematic.texts[]{gid, text, color, size_pt, bbox_in}`（每个实际绘制的文字；
  有效不透明度 < 1 的颜色记 `#RRGGBBAA`）与 `schematic.resolved{占位: 值}`；传入的若是工作区规格行（占位已替换，
  带 `original` / `resolved`），`spec_sha256` 按还原出的**原规格行**算（`schematic_spec.original_row`）。
- 柱图提取认横条（`barh`）与堆叠段：横条取宽、类别取 y 刻度；堆叠段取段长。
- 图里有 `charts.direct_labels` 写的直接标签（文字 gid `direct_label:*`）→ `overrides_applied` 记
  `grayscale.direct_labels=true`（规格必须声明，否则检查器判 `override_without_reason`）。

W9-1（版式 lint，`figure_kit.lint`）：出图、量完文字之后跑 `lint.lint(fig, allow=规格行 layout_allow)`，结果写进条目
`layout{rules, findings[], allowed[]}`，并按固定格式打到 stdout（Codex 自检读这个）：

    LINT <rule> | <artists> | <图名>: <message>                       未放行（每条一行）
    LINT-ALLOWED <rule> | <artists> | <图名>: <message> | reason: <理由>  规格放行
    LINT-SUMMARY <图名> | findings=<n> | allowed=<m>                     每张图一行

有 finding **不抛异常**（照常出图、写 manifest）：是否放行由控制器 / `check_figure_style`（`layout_lint_failed`）决定。

manifest 里的路径是**规范位置**（`figures/out/<name>.pdf`、`figures/src/<脚本>`、`evidence/data/<…>`），
与脚本实际在哪个目录跑无关：Codex 在 `figures/work/` 跑、控制器在干净临时目录复现，写出的条目可比。
**manifest 只由本函数与 `draw_figures`（控制器）写**；`check_figure_style` 只读。
"""
from __future__ import annotations

import os
import re
import platform
import sys
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import matplotlib
import matplotlib.colors as mcolors
from matplotlib.collections import PathCollection, PolyCollection
from matplotlib.container import BarContainer
from matplotlib.image import AxesImage
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib.text import Text

from . import lint as layout_lint
from . import schematic_spec, sci_style
from .manifest import (
    ArtistRecord,
    DataFile,
    Layers,
    Manifest,
    ManifestEntry,
    OutputFile,
    PlotData,
    ScriptRef,
    SeriesEncoding,
)
from .plot_data import CATEGORICAL_KINDS, ExpectedSeries, canon_x, canon_y, expected_series, series_sha
from .spec import KINDS, RASTER_POLICY, sha256_file, spec_row_sha

__all__ = [
    "PNG_DPI",
    "MANIFEST_NAME",
    "MANIFEST_VERSION",
    "SaveError",
    "save",
    "extract_artists",
    "expected_text_chars",
    "extract_plot_data",
    "evidence_rel",
    "canonical_output_paths",
    "environment",
    "write_manifest_entries",
    "read_manifest",
    "schematic_texts",
]

PNG_DPI = 600
MANIFEST_NAME = "figure_manifest.json"
MANIFEST_VERSION = 1


class SaveError(RuntimeError):
    """`save()` 的前置条件不满足（名字对不上规格、数据文件不在 evidence/data 下等）。"""


# ——————————————————————————— 路径 ———————————————————————————

def evidence_rel(path: Path | str) -> str:
    """数据文件 → 规范路径 `evidence/data/<…>`（取路径里最后一个 `evidence/data` 段之后）。"""
    parts = Path(path).resolve().parts
    for i in range(len(parts) - 2, -1, -1):
        if parts[i] == "evidence" and parts[i + 1] == "data":
            return "/".join(parts[i:])
    raise SaveError(f"数据文件不在任何 evidence/data/ 下：{path}（只许读只读证据副本）")


def _evidence_dir_of(path: Path | str) -> Path:
    p = Path(path).resolve()
    for parent in p.parents:
        if parent.name == "data" and parent.parent.name == "evidence":
            return parent.parent
    raise SaveError(f"数据文件不在任何 evidence/data/ 下：{path}")


def canonical_output_paths(name: str) -> tuple[str, str]:
    return f"figures/out/{name}.pdf", f"figures/out/{name}.png"


def _script_path(script_path: Path | str | None) -> Path | None:
    if script_path is not None:
        return Path(script_path)
    main = sys.modules.get("__main__")
    f = getattr(main, "__file__", None)
    if f and Path(f).is_file():
        return Path(f)
    if sys.argv and sys.argv[0] and Path(sys.argv[0]).is_file():
        return Path(sys.argv[0])
    return None


# ——————————————————————————— 输出 ———————————————————————————

@contextmanager
def _epoch_zero():
    old = os.environ.get("SOURCE_DATE_EPOCH")
    os.environ["SOURCE_DATE_EPOCH"] = "0"
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("SOURCE_DATE_EPOCH", None)
        else:
            os.environ["SOURCE_DATE_EPOCH"] = old


_PDF_META = {"CreationDate": None, "ModDate": None}


_MATH_RE = re.compile(r"(?<!\\)\$.*?(?<!\\)\$", re.S)


def expected_text_chars(fig) -> int:
    """图里实际绘制的文字对象（`Text`）的字符数：去空白、去 `$…$` 数学段（其字形另算）。

    检查器拿盘上 PDF 可提取字符数与它比：少了 → 文字进了栅格层或被转成路径（契约 §七）。
    必须在 `savefig` 之后调（刻度按绘制时的视窗取）。
    """
    total = 0
    for t in _drawn_texts(fig):
        plain = _MATH_RE.sub("", t.get_text())
        total += sum(1 for ch in plain if not ch.isspace())
    return total


# ——————————————————————————— 图元 ———————————————————————————

def _hex(c: Any) -> str | None:
    try:
        return mcolors.to_hex(c, keep_alpha=False).upper()
    except (ValueError, TypeError):
        return None


def _none_if_blank(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v)
    return None if s in ("", "None", "none", " ") else s


def _gid_series(gid: str | None) -> str | None:
    """图元 gid → manifest `artists[].series`：数据系列名；`ref:*` 与示意图结构件（`panel:/node:/edge:/glyph:`）
    记 gid 原文（检查器只在 `kind: schematic` 里把后者当结构件）。"""
    if not gid:
        return None
    for prefix in ("series:", "band:"):
        if gid.startswith(prefix):
            return gid[len(prefix):]
    if gid.startswith("ref:") or gid.startswith(schematic_spec.GID_PREFIXES):
        return gid
    return None


def _drawn_tick_labels(axis) -> list[Text]:
    try:
        ticks = axis._update_ticks()  # noqa: SLF001 —— 与绘制时同一口径：只取视窗内实际画出的刻度
    except Exception:  # noqa: BLE001
        ticks = axis.get_major_ticks()
    out: list[Text] = []
    for t in ticks:
        for lab in (t.label1, t.label2):
            if lab.get_visible() and lab.get_text().strip():
                out.append(lab)
    return out


def _drawn_texts(fig) -> list[Text]:
    texts: list[Text] = []
    seen: set[int] = set()

    def add(t: Text | None) -> None:
        if t is None or id(t) in seen:
            return
        if not isinstance(t, Text) or not t.get_visible() or not t.get_text().strip():
            return
        seen.add(id(t))
        texts.append(t)

    for ax in fig.axes:
        if not ax.get_visible():
            continue
        for t in (getattr(ax, "_left_title", None), ax.title, getattr(ax, "_right_title", None)):
            add(t)
        for axis in (ax.xaxis, ax.yaxis):
            if not getattr(ax, "axison", True) or not axis.get_visible():
                continue  # set_axis_off() 之后刻度与轴标签不画
            add(axis.label)
            add(axis.get_offset_text())
            for lab in _drawn_tick_labels(axis):
                add(lab)
        for t in ax.texts:
            add(t)
        leg = ax.get_legend()
        if leg is not None and leg.get_visible():
            add(leg.get_title())
            for t in leg.get_texts():
                add(t)
    for leg in getattr(fig, "legends", []):
        if leg.get_visible():
            add(leg.get_title())
            for t in leg.get_texts():
                add(t)
    for t in fig.texts:
        add(t)
    sup = getattr(fig, "_suptitle", None)
    add(sup)
    return texts


def _collection_type(c) -> str | None:
    if isinstance(c, PathCollection):
        return "PathCollection"
    if isinstance(c, PolyCollection):
        return "PolyCollection"
    return None


def extract_artists(fig, series_names: Iterable[str]) -> tuple[list[ArtistRecord], dict[str, list[Any]]]:
    """图元 → `ArtistRecord` 列表 + `{系列名: [该系列的图元对象]}`（供提取实际数据与编码）。"""
    names = set(series_names)
    records: list[ArtistRecord] = []
    by_series: dict[str, list[Any]] = {}

    def bind(series: str | None, obj: Any) -> None:
        if series and not series.startswith("ref:") and not series.startswith(schematic_spec.GID_PREFIXES):
            by_series.setdefault(series, []).append(obj)

    for ax in fig.axes:
        for ln in ax.lines:
            if not isinstance(ln, Line2D) or not ln.get_visible():
                continue
            s = _gid_series(ln.get_gid())
            records.append(ArtistRecord(
                type="Line2D", series=s, color=_hex(ln.get_color()),
                linewidth=float(ln.get_linewidth()), fontsize=None, hatch=None,
                marker=_none_if_blank(ln.get_marker()), linestyle=_none_if_blank(ln.get_linestyle()),
            ))
            if ln.get_gid() and ln.get_gid().startswith("series:"):
                bind(s, ln)
        for p in ax.patches:
            if not isinstance(p, Rectangle) or not p.get_visible():
                continue
            s = _gid_series(p.get_gid())
            records.append(ArtistRecord(
                type="Rectangle", series=s, color=_hex(p.get_facecolor()),
                linewidth=float(p.get_linewidth()), fontsize=None, hatch=_none_if_blank(p.get_hatch()),
                marker=None, linestyle=None,
            ))
            bind(s, p)
        for c in ax.collections:
            t = _collection_type(c)
            if t is None or not c.get_visible():
                continue
            s = _gid_series(c.get_gid())
            fcs = c.get_facecolor()
            lws = c.get_linewidths()
            records.append(ArtistRecord(
                type=t, series=s, color=_hex(fcs[0]) if len(fcs) else None,
                linewidth=float(lws[0]) if len(lws) else None, fontsize=None,
                hatch=_none_if_blank(c.get_hatch()), marker=None, linestyle=None,
            ))
            if t == "PathCollection" and c.get_gid() and c.get_gid().startswith("series:"):
                bind(s, c)
        for im in ax.images:
            if not isinstance(im, AxesImage) or not im.get_visible():
                continue
            records.append(ArtistRecord(
                type="AxesImage", series=None, color=None, linewidth=None, fontsize=None,
                hatch=None, marker=None, linestyle=None,
            ))
            gid = im.get_gid() or ""
            if gid.startswith("matrix:"):
                by_series.setdefault("\0matrix", []).append((ax, im))
    for t in _drawn_texts(fig):
        text = t.get_text().strip()
        records.append(ArtistRecord(
            type="Text", series=text if text in names else None, color=_hex(t.get_color()),
            linewidth=None, fontsize=float(t.get_fontsize()), hatch=None, marker=None, linestyle=None,
        ))
    return records, by_series


def _category_inverse(axis) -> dict[float, str] | None:
    units = getattr(axis, "units", None)
    mapping = getattr(units, "_mapping", None)
    if mapping:
        return {float(v): str(k) for k, v in mapping.items()}
    return None


def _tick_label_at(ax, pos: float, axis: str = "x") -> str:
    locs = list(ax.get_xticks() if axis == "x" else ax.get_yticks())
    labels = [t.get_text() for t in (ax.get_xticklabels() if axis == "x" else ax.get_yticklabels())]
    if not locs:
        return str(pos)
    i = min(range(len(locs)), key=lambda j: abs(locs[j] - pos))
    return labels[i] if i < len(labels) and labels[i] else str(locs[i])


def _bar_orientation(rect: Rectangle, orient: Mapping[int, str]) -> str:
    """柱方向：先看所属柱容器（`ax.bar` / `ax.barh`）；不在容器里的矩形按「中心是否与 x 刻度对齐」判
    （对齐 → 竖柱；否则与 y 刻度对齐 → 横条；都不齐 → 竖柱）。"""
    o = orient.get(id(rect))
    if o in ("vertical", "horizontal"):
        return o
    ax = rect.axes
    cx = rect.get_x() + rect.get_width() / 2.0
    cy = rect.get_y() + rect.get_height() / 2.0
    if any(abs(cx - t) < 1e-9 for t in ax.get_xticks()):
        return "vertical"
    if any(abs(cy - t) < 1e-9 for t in ax.get_yticks()):
        return "horizontal"
    return "vertical"


def _container_orientation(fig) -> dict[int, str]:
    out: dict[int, str] = {}
    for ax in fig.axes:
        for c in getattr(ax, "containers", []):
            if isinstance(c, BarContainer):
                o = getattr(c, "orientation", None)
                for r in c.patches:
                    out[id(r)] = o or "vertical"
    return out


def _maybe_float(label: str) -> Any:
    try:
        f = float(label.replace("−", "-"))
    except ValueError:
        return label
    return f


def extract_plot_data(fig, kind: str, series_names: Sequence[str],
                      by_series: Mapping[str, list[Any]]) -> dict[str, tuple[list[Any], list[float | None]]]:
    """图元 → `{系列名: (x, y)}`（规范形，与预期同一口径）。没画出来的系列不在结果里。"""
    categorical = kind in CATEGORICAL_KINDS
    orient = _container_orientation(fig)
    out: dict[str, tuple[list[Any], list[float | None]]] = {}
    for name in series_names:
        xs: list[Any] = []
        ys: list[Any] = []
        for obj in by_series.get(name, []):
            if isinstance(obj, Line2D):
                ax = obj.axes
                inv = _category_inverse(ax.xaxis) if ax is not None else None
                for xv, yv in obj.get_xydata():
                    if yv is None or (isinstance(yv, float) and yv != yv):
                        continue
                    xs.append(inv.get(float(xv), xv) if inv else xv)
                    ys.append(yv)
            elif isinstance(obj, Rectangle):
                ax = obj.axes
                if _bar_orientation(obj, orient) == "horizontal":
                    label = _tick_label_at(ax, obj.get_y() + obj.get_height() / 2.0, "y")
                    h = obj.get_width()          # 横条（含堆叠段）：段长 = 宽
                else:
                    label = _tick_label_at(ax, obj.get_x() + obj.get_width() / 2.0, "x")
                    h = obj.get_height()         # 竖柱（含堆叠段）：段长 = 高
                if h != h:
                    continue
                xs.append(label if categorical else _maybe_float(label))
                ys.append(h)
            elif isinstance(obj, PathCollection):
                for xv, yv in obj.get_offsets():
                    xs.append(xv)
                    ys.append(yv)
        if xs or name in by_series:
            out[name] = (canon_x(xs, categorical=categorical), canon_y(ys))
    import numpy as np

    for ax, im in by_series.get("\0matrix", []):
        arr = np.ma.masked_invalid(np.ma.asarray(im.get_array(), dtype=float))
        mask = np.ma.getmaskarray(arr)
        col_labels = [t.get_text() for t in ax.get_xticklabels()]
        row_labels = [t.get_text() for t in ax.get_yticklabels()]
        for j, cname in enumerate(col_labels):
            if cname not in series_names or j >= arr.shape[1]:
                continue
            xs, ys = [], []
            for i in range(arr.shape[0]):
                if mask[i, j]:
                    continue
                xs.append(row_labels[i] if i < len(row_labels) else str(i))
                ys.append(float(arr[i, j]))
            out[cname] = (canon_x(xs, categorical=True), canon_y(ys))
    return out


def _series_encoding(name: str, role: str, objs: list[Any], kind: str, by_series) -> SeriesEncoding:
    lines = [o for o in objs if isinstance(o, Line2D)]
    rects = [o for o in objs if isinstance(o, Rectangle)]
    colls = [o for o in objs if isinstance(o, PathCollection)]
    if lines:
        ln = lines[0]
        return SeriesEncoding(name=name, role=role, color=_hex(ln.get_color()) or "none",
                              linestyle=_none_if_blank(ln.get_linestyle()),
                              marker=_none_if_blank(ln.get_marker()), hatch=None)
    if rects:
        r = rects[0]
        return SeriesEncoding(name=name, role=role, color=_hex(r.get_facecolor()) or "none",
                              linestyle=None, marker=None, hatch=_none_if_blank(r.get_hatch()))
    if colls:
        fc = colls[0].get_facecolor()
        return SeriesEncoding(name=name, role=role, color=_hex(fc[0]) if len(fc) else "none",
                              linestyle=None, marker=None, hatch=None)
    for ax, im in by_series.get("\0matrix", []):
        if name in [t.get_text() for t in ax.get_xticklabels()]:
            return SeriesEncoding(name=name, role=role, color=f"cmap:{im.get_cmap().name}",
                                  linestyle=None, marker=None, hatch=None)
    return SeriesEncoding(name=name, role=role, color="none", linestyle=None, marker=None, hatch=None)


# ——————————————————————————— 示意图文字 / 直接标签（W7） ———————————————————————————

def _text_color(t: Text) -> str:
    """文字的实际颜色：`#RRGGBB`；有效不透明度 < 1（颜色自带 alpha 或 `set_alpha`）→ `#RRGGBBAA`。"""
    rgba = mcolors.to_rgba(t.get_color())
    alpha = rgba[3] * (1.0 if t.get_alpha() is None else float(t.get_alpha()))
    if alpha < 1.0 - 1e-9:
        return mcolors.to_hex((rgba[0], rgba[1], rgba[2], alpha), keep_alpha=True).upper()
    return mcolors.to_hex(rgba, keep_alpha=False).upper()


def schematic_texts(fig) -> list[dict[str, Any]]:
    """每个实际绘制的文字 → `{gid, text, color, size_pt, bbox_in}`（英寸、画幅左下为原点，4 位小数）。
    必须在 `savefig` 之后调（包围盒按绘制时的布局量）。"""
    renderer = fig.canvas.get_renderer()
    d = float(fig.dpi)
    out: list[dict[str, Any]] = []
    for t in _drawn_texts(fig):
        bb = t.get_window_extent(renderer=renderer)
        out.append({
            "gid": t.get_gid() or None,
            "text": t.get_text(),
            "color": _text_color(t),
            "size_pt": round(float(t.get_fontsize()), 4),
            "bbox_in": [round(v / d, 4) for v in (bb.x0, bb.y0, bb.x1, bb.y1)],
        })
    return out


DIRECT_LABEL_KEY = "grayscale.direct_labels"
DIRECT_LABEL_REASON = "charts.direct_labels() 在线末端写了系列名，作灰度双编码（契约 §八、§九）"


def _with_direct_labels(fig, overrides: tuple[dict[str, Any], ...]) -> tuple[dict[str, Any], ...]:
    """图里有 `direct_label:*` 文字 → 覆盖记录里 `grayscale.direct_labels=true`（已声明为 true 就原样）。"""
    if not any((t.get_gid() or "").startswith("direct_label:") for t in _drawn_texts(fig)):
        return overrides
    out = [dict(o) for o in overrides]
    for o in out:
        if o.get("key") == DIRECT_LABEL_KEY:
            o["value"] = True
            return tuple(out)
    out.append({"key": DIRECT_LABEL_KEY, "value": True, "reason": DIRECT_LABEL_REASON})
    return tuple(out)


# ——————————————————————————— manifest ———————————————————————————

def environment() -> dict[str, Any]:
    import numpy
    import pandas

    return {
        "python": platform.python_version(),
        "matplotlib": matplotlib.__version__,
        "numpy": numpy.__version__,
        "pandas": pandas.__version__,
        "platform": platform.system(),
    }


def read_manifest(path: Path) -> Manifest | None:
    import json

    p = Path(path)
    if not p.is_file():
        return None
    return Manifest.from_json(json.loads(p.read_text(encoding="utf-8")))


def write_manifest_entries(path: Path, entries: Iterable[ManifestEntry], *, lock_root: Path | None = None) -> Manifest:
    """把条目并进 manifest（同名替换，按名排序），原子写。`lock_root` 给了就在项目锁里读改写。"""
    from core import store

    new = {e.name: e for e in entries}

    def merge(doc: Any) -> dict[str, Any]:
        figs: dict[str, ManifestEntry] = {}
        if doc:
            for e in Manifest.from_json(doc).figures:
                figs[e.name] = e
        figs.update(new)
        m = Manifest(
            version=MANIFEST_VERSION,
            style_version=sci_style.STYLE_VERSION,
            figures=tuple(figs[k] for k in sorted(figs)),
            environment=environment(),
        )
        return m.to_json()

    p = Path(path)
    if lock_root is not None:
        doc = store.locked_update(p, merge, root=lock_root, default=None)
    else:
        import json

        cur = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
        doc = merge(cur)
        store.atomic_write_json(p, doc)
    return Manifest.from_json(doc)


def _expected_list(spec_row: Mapping[str, Any], data_files: Sequence[Path],
                   plot_data_expected: Any) -> list[ExpectedSeries]:
    if plot_data_expected is None:
        if not spec_row.get("data"):
            return []
        if not data_files:
            raise SaveError(f"{spec_row.get('name')}：规格有 data 但没传 data_files，算不了预期绘图数据")
        return expected_series(spec_row, _evidence_dir_of(data_files[0]))
    out: list[ExpectedSeries] = []
    for e in plot_data_expected:
        if isinstance(e, ExpectedSeries):
            out.append(e)
        elif isinstance(e, Mapping):
            x = tuple(e["x"])
            y = tuple(e["y"])
            out.append(ExpectedSeries(
                series=e["series"], role=e.get("role", ""), x=x, y=y, n_points=len(y),
                sorted_by=e.get("sorted_by"), missing_policy=e.get("missing_policy", "drop"),
                unit=e.get("unit"), sha256=e.get("sha256") or series_sha(e["series"], x, y),
            ))
        else:
            raise SaveError(f"plot_data_expected 项的类型不认识：{type(e).__name__}")
    return out


def save(
    fig,
    out_dir: Path | str,
    name: str,
    spec_row: Mapping[str, Any],
    data_files: Sequence[Path | str],
    plot_data_expected: Any = None,
    *,
    script_path: Path | str | None = None,
    manifest_path: Path | str | None = None,
) -> ManifestEntry:
    """出 PDF + PNG600，实测回填，写 manifest 条目并返回它。见模块说明。

    - `spec_row`：该图的规格行（原样，不要改——控制器会核对它的摘要）。示意图传工作区规格行（占位已替换、带
      `original` / `resolved`）即可：摘要按还原出的原规格行算。
    - `data_files`：本图读过的数据文件（须在某个 `evidence/data/` 下）。
    - `plot_data_expected`：预期绘图数据；`None` = 按规格与 `data_files` 所在的证据目录现算（推荐）。
    - 版式 lint（W9-1）：结果在返回条目的 `layout` 里，并以 `LINT …` 行打到 stdout；有 finding 不抛异常。
    """
    info = sci_style.active()
    sci_style.assert_rc_untouched(info)
    if spec_row.get("name") != name:
        raise SaveError(f"name={name!r} 与规格行 name={spec_row.get('name')!r} 不一致")
    kind = spec_row.get("kind")
    if kind not in KINDS:
        raise SaveError(f"{name}：规格 kind={kind!r} 不认识")
    if not schematic_spec.row_consistent(spec_row):
        raise SaveError(f"{name}：工作区规格行的 schematic 文字与 original + resolved 替换结果不一致（规格行被改过）")
    original = schematic_spec.original_row(spec_row)
    data_paths = [Path(p) for p in data_files]
    for p in data_paths:
        if not p.is_file():
            raise SaveError(f"{name}：数据文件不存在 {p}")

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pdf, png = out / f"{name}.pdf", out / f"{name}.png"
    with _epoch_zero():
        fig.savefig(pdf, format="pdf", metadata=_PDF_META, bbox_inches=None)
        fig.savefig(png, format="png", dpi=PNG_DPI, bbox_inches=None)

    from PIL import Image

    from pdf_kit import figure_probe

    w_in, h_in = figure_probe.page_box_in(pdf)
    with Image.open(png) as im:
        png_w, png_h = im.size
    rasters = figure_probe.raster_objects(pdf)
    text_objects = expected_text_chars(fig)
    sch_block = None
    if kind == "schematic":
        sch_block = {"texts": schematic_texts(fig), "resolved": schematic_spec.row_resolved_map(spec_row)}

    series_rows = list(spec_row.get("series") or [])
    names = [s["name"] for s in series_rows]
    records, by_series = extract_artists(fig, names)
    actual = extract_plot_data(fig, kind, names, by_series)
    expected = _expected_list(spec_row, data_paths, plot_data_expected)

    plot_rows: list[PlotData] = []
    for e in expected:
        ax_x, ax_y = actual.get(e.series, ([], []))
        plot_rows.append(PlotData(
            series=e.series,
            n_points=e.n_points,
            sorted_by=e.sorted_by,
            missing_policy=e.missing_policy,
            x=tuple(ax_x),
            y=tuple(ax_y),
            unit=e.unit,
            expected_sha256=e.sha256,
            actual_sha256=series_sha(e.series, ax_x, ax_y),
        ))

    # 版式 lint（W9-1）：最后跑——它在 Agg 画布上按图的 dpi 重画一次，不影响上面已落盘的产物与已量的文字
    findings = layout_lint.lint(fig, allow=spec_row.get("layout_allow") or ())
    for line in layout_lint.report_lines(name, findings):
        print(line, flush=True)

    role_of = {s["name"]: s.get("role", "") for s in series_rows}
    encodings = tuple(
        _series_encoding(n, role_of[n], [o for o in by_series.get(n, []) if not isinstance(o, tuple)], kind, by_series)
        for n in names
    )

    script = _script_path(script_path)
    script_ref = ScriptRef(
        path=f"figures/src/{script.name}" if script else "figures/src/make_figures.py",
        sha256=sha256_file(script) if script and script.is_file() else "0" * 64,
    )
    pdf_rel, png_rel = canonical_output_paths(name)
    entry = ManifestEntry(
        name=name,
        kind=kind,
        spec_sha256=spec_row_sha(original),
        data_files=tuple(DataFile(path=evidence_rel(p), sha256=sha256_file(p)) for p in data_paths),
        script=script_ref,
        style_version=info.style_version,
        font_family=info.font_family,
        base_font_pt=float(info.base_font_pt),
        outputs=(
            OutputFile(path=pdf_rel, sha256=sha256_file(pdf), width_in=round(w_in, 4),
                       height_in=round(h_in, 4), format="pdf", dpi=None),
            OutputFile(path=png_rel, sha256=sha256_file(png), width_in=round(png_w / PNG_DPI, 4),
                       height_in=round(png_h / PNG_DPI, 4), format="png", dpi=PNG_DPI),
        ),
        series=encodings,
        overrides_applied=_with_direct_labels(fig, tuple(dict(o) for o in info.overrides_applied)),
        created_at=datetime.now().isoformat(timespec="seconds"),
        plot_data=tuple(plot_rows),
        artists=tuple(records),
        layers=Layers(
            raster_allowed=RASTER_POLICY[kind].raster_allowed,
            raster_objects=len(rasters),
            text_objects=int(text_objects),
        ),
        schematic=sch_block,
        layout=layout_lint.layout_record(findings),
    )
    mpath = Path(manifest_path) if manifest_path is not None else out.parent / "figure_manifest.json"
    write_manifest_entries(mpath, [entry])
    return entry
