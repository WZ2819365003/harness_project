#!/usr/bin/env python3
"""预期绘图数据（切片 2 §7C-7；契约 §八）。

控制器（`draw_figures`）与检查器（`check_figure_style`，在内存里）都按**同一套**规则，从
`figure_spec` 的 `data + transform + series` 用 pandas 算出每个系列应该画出的 `(x, y)`；
`save()` 从实际图元提取 `(x, y)`，两边用同一个 `series_sha()` 求摘要，不等 → `plot_data_mismatch`。

转换 DSL（最小、可复算）：

| 字段 | 语法 |
|---|---|
| `filter` | `<列> == <值>`（值可加单 / 双引号；数值列按数值比较） |
| `aggregate` | `mean(<列>[, <列>…]) by <分组列>`；函数 `mean / sum / median / min / max` |
| `sort` | `<列> asc` / `<列> desc`（稳定排序） |
| `normalize` | 只允许 `null` |

系列列：`<列>` 或 `<列> | <分组列> == <值>`（行选择器）。x 列 = 该数据文件 `columns[0]`。
缺失值策略 `drop`：每个系列各自丢掉 y 为空的行。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .spec import sha256_json

__all__ = [
    "PlotDataError",
    "AGG_FUNCS",
    "MISSING_POLICY",
    "CATEGORICAL_KINDS",
    "Filter",
    "Aggregate",
    "Sort",
    "SeriesColumn",
    "ExpectedSeries",
    "parse_filter",
    "parse_aggregate",
    "parse_sort",
    "parse_series_column",
    "validate_transform",
    "canon_x",
    "canon_y",
    "series_sha",
    "load_table",
    "expected_series",
    "load_transformed",
    "spec_series",
    "select_series",
]

AGG_FUNCS: tuple[str, ...] = ("mean", "sum", "median", "min", "max")
MISSING_POLICY = "drop"
#: x 按类别字符串处理的图型（其余图型数值 x 转浮点）。
CATEGORICAL_KINDS: tuple[str, ...] = ("bar", "heatmap")


class PlotDataError(ValueError):
    """规格的 DSL / 列 / 数据文件不能算出预期绘图数据。"""


# ——————————————————————————— DSL ———————————————————————————

@dataclass(frozen=True)
class Filter:
    column: str
    value: str
    quoted: bool


@dataclass(frozen=True)
class Aggregate:
    fn: str
    columns: tuple[str, ...]
    by: str


@dataclass(frozen=True)
class Sort:
    column: str
    ascending: bool


@dataclass(frozen=True)
class SeriesColumn:
    column: str
    selector: Filter | None


_FILTER_RE = re.compile(r"^\s*(?P<col>[^=|]+?)\s*==\s*(?P<val>.+?)\s*$")
_AGG_RE = re.compile(r"^\s*(?P<fn>[a-z]+)\s*\(\s*(?P<cols>[^()]+?)\s*\)\s+by\s+(?P<by>.+?)\s*$")
_SORT_RE = re.compile(r"^\s*(?P<col>.+?)\s+(?P<dir>asc|desc)\s*$")


def parse_filter(expr: str) -> Filter:
    m = _FILTER_RE.match(expr or "")
    if not m or not m.group("col").strip():
        raise PlotDataError(f"filter 语法应为 `<列> == <值>`，得到 {expr!r}")
    val = m.group("val").strip()
    quoted = len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"')
    if quoted:
        val = val[1:-1]
    if not val:
        raise PlotDataError(f"filter 的值为空：{expr!r}")
    return Filter(column=m.group("col").strip(), value=val, quoted=quoted)


def parse_aggregate(expr: str) -> Aggregate:
    m = _AGG_RE.match(expr or "")
    if not m:
        raise PlotDataError(f"aggregate 语法应为 `mean(<列>[, <列>…]) by <分组列>`，得到 {expr!r}")
    fn = m.group("fn")
    if fn not in AGG_FUNCS:
        raise PlotDataError(f"aggregate 函数 {fn!r} 不支持（只有 {', '.join(AGG_FUNCS)}）")
    cols = tuple(c.strip() for c in m.group("cols").split(",") if c.strip())
    if not cols:
        raise PlotDataError(f"aggregate 没有列：{expr!r}")
    return Aggregate(fn=fn, columns=cols, by=m.group("by").strip())


def parse_sort(expr: str) -> Sort:
    m = _SORT_RE.match(expr or "")
    if not m:
        raise PlotDataError(f"sort 语法应为 `<列> asc|desc`，得到 {expr!r}")
    return Sort(column=m.group("col").strip(), ascending=m.group("dir") == "asc")


def parse_series_column(expr: str) -> SeriesColumn:
    if not isinstance(expr, str) or not expr.strip():
        raise PlotDataError(f"系列 column 为空：{expr!r}")
    if "|" in expr:
        col, _, sel = expr.partition("|")
        if not col.strip():
            raise PlotDataError(f"系列 column 缺列名：{expr!r}")
        return SeriesColumn(column=col.strip(), selector=parse_filter(sel))
    return SeriesColumn(column=expr.strip(), selector=None)


def validate_transform(transform: Mapping[str, Any] | None) -> tuple[Filter | None, Aggregate | None, Sort | None]:
    """解析 `transform`；任何非法 → `PlotDataError`。"""
    t = dict(transform or {})
    if t.get("normalize") not in (None,):
        raise PlotDataError(f"normalize 本版只允许 null（未定义归一化 DSL），得到 {t.get('normalize')!r}")
    flt = parse_filter(t["filter"]) if t.get("filter") else None
    agg = parse_aggregate(t["aggregate"]) if t.get("aggregate") else None
    srt = parse_sort(t["sort"]) if t.get("sort") else None
    return flt, agg, srt


# ——————————————————————————— 规范化与摘要 ———————————————————————————

def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _canon_float(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    f = float(format(f, ".12g"))
    return 0.0 if f == 0 else f


def canon_x(values: Iterable[Any], *, categorical: bool) -> list[Any]:
    """x 的规范形：类别图型 → 字符串；其余 → 浮点（12 位有效数字，转不了的保留字符串）。"""
    out: list[Any] = []
    for v in values:
        if categorical:
            out.append(_cat_str(v))
            continue
        f = _canon_float(v) if (_is_number(v) or _looks_numeric(v)) else None
        out.append(f if f is not None else _cat_str(v))
    return out


def canon_y(values: Iterable[Any]) -> list[float | None]:
    return [_canon_float(v) for v in values]


def _looks_numeric(v: Any) -> bool:
    try:
        import numpy as np

        return isinstance(v, np.number) and not isinstance(v, np.bool_)
    except Exception:  # noqa: BLE001
        return False


def _cat_str(v: Any) -> str:
    """类别值 → 字符串（与 `charts` 设刻度标签的口径一致：`str(v)`，numpy 标量先转 Python 值）。"""
    if hasattr(v, "item") and not isinstance(v, str):
        try:
            v = v.item()
        except Exception:  # noqa: BLE001
            pass
    return str(v)


def _sha_value(v: Any) -> Any:
    if v is None or isinstance(v, str):
        return v
    if _is_number(v) or _looks_numeric(v):
        return _canon_float(v)
    return _cat_str(v)


def series_sha(name: str, x: Sequence[Any], y: Sequence[Any]) -> str:
    """一个系列 `(x, y)` 的摘要（预期与实际同一口径：数值一律 12 位有效数字的浮点，`-0.0` 记 `0.0`）。"""
    return sha256_json({"series": name, "x": [_sha_value(v) for v in x], "y": [_sha_value(v) for v in y]})


# ——————————————————————————— 预期数据 ———————————————————————————

@dataclass(frozen=True)
class ExpectedSeries:
    series: str
    role: str
    x: tuple[Any, ...]
    y: tuple[float | None, ...]
    n_points: int
    sorted_by: str | None
    missing_policy: str
    unit: str | None
    sha256: str


def load_table(path: Path):
    """读数据文件（CSV）。其余格式 → `PlotDataError`。"""
    import pandas as pd

    p = Path(path)
    if not p.is_file():
        raise PlotDataError(f"数据文件不存在：{p}")
    if p.suffix.lower() not in (".csv",):
        raise PlotDataError(f"数据文件只支持 .csv：{p.name}")
    return pd.read_csv(p)


def _apply_filter(df, flt: Filter, *, where: str):
    import pandas as pd

    if flt.column not in df.columns:
        raise PlotDataError(f"{where}：filter 列 {flt.column!r} 不在数据里（有 {list(df.columns)}）")
    col = df[flt.column]
    if not flt.quoted and pd.api.types.is_numeric_dtype(col):
        try:
            target = float(flt.value)
        except ValueError:
            raise PlotDataError(f"{where}：数值列 {flt.column!r} 与非数值 {flt.value!r} 比较") from None
        return df[col.astype(float) == target]
    return df[col.map(_cat_str) == flt.value]


def _transform(df, flt, agg, srt, *, where: str):
    if flt is not None:
        df = _apply_filter(df, flt, where=where)
    if agg is not None:
        missing = [c for c in (agg.by, *agg.columns) if c not in df.columns]
        if missing:
            raise PlotDataError(f"{where}：aggregate 列 {missing} 不在数据里")
        grouped = df.groupby(agg.by, sort=False)[list(agg.columns)]
        df = getattr(grouped, agg.fn)().reset_index()
    if srt is not None:
        if srt.column not in df.columns:
            raise PlotDataError(f"{where}：sort 列 {srt.column!r} 不在数据里")
        df = df.sort_values(srt.column, ascending=srt.ascending, kind="mergesort")
    return df.reset_index(drop=True)


def expected_series(spec_row: Mapping[str, Any], evidence_dir: Path) -> list[ExpectedSeries]:
    """规格行 → 每个系列的预期 `(x, y)`。`evidence_dir` = 数据文件路径（`data/…`）的根。

    示意图 / 照片或没有 `data` → `[]`。任何列 / DSL / 文件问题 → `PlotDataError`。
    """
    kind = spec_row.get("kind")
    data = spec_row.get("data") or []
    series = spec_row.get("series") or []
    if kind in ("schematic", "photo") or not data:
        return []
    name = spec_row.get("name", "?")
    flt, agg, srt = validate_transform(spec_row.get("transform"))
    categorical = kind in CATEGORICAL_KINDS

    tables: dict[int, Any] = {}

    def table(i: int):
        if i not in tables:
            entry = data[i]
            rel = entry.get("file", "")
            if not isinstance(rel, str) or not rel.startswith("data/") or ".." in Path(rel).parts:
                raise PlotDataError(f"{name}：数据文件路径必须在 evidence/data/ 内：{rel!r}")
            df = load_table(Path(evidence_dir) / rel)
            declared = list(entry.get("columns") or [])
            absent = [c for c in declared if c not in df.columns and not (agg and c in (agg.by, *agg.columns))]
            if absent:
                raise PlotDataError(f"{name}：{rel} 缺规格声明的列 {absent}（有 {list(df.columns)}）")
            tables[i] = _transform(df, flt, agg, srt, where=f"{name}:{rel}")
        return tables[i]

    out: list[ExpectedSeries] = []
    seen: set[str] = set()
    for s in series:
        sname = s.get("name")
        if sname in seen:
            raise PlotDataError(f"{name}：系列名 {sname!r} 重复")
        seen.add(sname)
        sc = parse_series_column(s.get("column", ""))
        idx = next((i for i, d in enumerate(data) if sc.column in (d.get("columns") or [])), None)
        if idx is None:
            raise PlotDataError(f"{name}：系列 {sname!r} 的列 {sc.column!r} 不在任何 data[].columns 里")
        entry = data[idx]
        cols = list(entry.get("columns") or [])
        xcol = cols[0]
        if sc.column == xcol:
            raise PlotDataError(f"{name}：系列 {sname!r} 的列 {sc.column!r} 是 x 列（columns 第一项）")
        if agg is not None and xcol != agg.by:
            raise PlotDataError(f"{name}：聚合后 x 列必须是分组列 {agg.by!r}（data.columns 第一项是 {xcol!r}）")
        if agg is not None and sc.column not in agg.columns:
            raise PlotDataError(f"{name}：系列列 {sc.column!r} 没有列进 aggregate 的列表")
        df = table(idx)
        if sc.selector is not None:
            df = _apply_filter(df, sc.selector, where=f"{name}:{sname}")
        if sc.column not in df.columns:
            raise PlotDataError(f"{name}：系列列 {sc.column!r} 不在数据里")
        df = df[df[sc.column].notna()]
        x = tuple(canon_x(df[xcol].tolist(), categorical=categorical))
        y = tuple(canon_y(df[sc.column].tolist()))
        out.append(ExpectedSeries(
            series=sname,
            role=s.get("role", ""),
            x=x,
            y=y,
            n_points=len(y),
            sorted_by=srt.column if srt else None,
            missing_policy=MISSING_POLICY,
            unit=entry.get("unit"),
            sha256=series_sha(sname, x, y),
        ))
    return out


# ——————————————————————————— 给出图脚本用的小件 ———————————————————————————

def load_transformed(spec_row: Mapping[str, Any], evidence_dir: Path, index: int = 0):
    """第 `index` 个数据文件按 `transform`（filter → aggregate → sort）处理后的 DataFrame。

    出图脚本用它喂 `charts.*`，与预期绘图数据走同一套变换（不要自己再筛 / 排序一遍）。
    """
    data = spec_row.get("data") or []
    if not (0 <= index < len(data)):
        raise PlotDataError(f"{spec_row.get('name')}：没有第 {index} 个数据文件")
    rel = data[index].get("file", "")
    if not isinstance(rel, str) or not rel.startswith("data/") or ".." in Path(rel).parts:
        raise PlotDataError(f"数据文件路径必须在 evidence/data/ 内：{rel!r}")
    flt, agg, srt = validate_transform(spec_row.get("transform"))
    return _transform(load_table(Path(evidence_dir) / rel), flt, agg, srt,
                      where=f"{spec_row.get('name')}:{rel}")


def spec_series(spec_row: Mapping[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    """规格行 `series[]` → `(角色 → 列, 角色 → 系列名)`，直接传给 `charts.*` 的 `series=` 与 `names=`。"""
    cols: dict[str, str] = {}
    names: dict[str, str] = {}
    for s in spec_row.get("series") or []:
        role = s["role"]
        if role in cols:
            raise PlotDataError(f"{spec_row.get('name')}：角色 {role!r} 在同一图里出现两次")
        cols[role] = s["column"]
        names[role] = s["name"]
    return cols, names


def select_series(df, colspec: str):
    """系列列（可带 `| <分组列> == <值>` 行选择器）→ `(筛过的 DataFrame, 列名)`；已按 drop 丢空值。"""
    sc = parse_series_column(colspec)
    sub = df if sc.selector is None else _apply_filter(df, sc.selector, where=colspec)
    if sc.column not in sub.columns:
        raise PlotDataError(f"列 {sc.column!r} 不在数据里（有 {list(sub.columns)}）")
    return sub[sub[sc.column].notna()], sc.column
