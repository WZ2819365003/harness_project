#!/usr/bin/env python3
"""从编译出的 PDF **实测**版心几何（W3 · IEEE 双栏 Word 稿，计划 §5）。

`export_docx.py --layout ieee` 用它量 `build/paper.pdf`，写 `build/docx/layout_geometry.json`，
`ieee_layout` 按它排 Word 的页面与栏；`check_docx` 按它核 docx 的页边距/栏宽/栏间距；
`compare_layout` 用**同一个函数**量 LaTeX PDF 与 Word 渲染出的 PDF，两边口径一致。几何不写死。

量法（`pdfplumber`，单位 pt = 1/72 in，纵坐标从页顶往下）：

- **正文字号** = 全文字符字号的众数（按字符数加权）；「正文字符」= 字号与它相差 ≤ 0.35 pt 的字符。
- 每页把正文附近字号（0.7–1.2 × 正文）的字符按**基线**成行，行内按 > 8 pt 的横向空隙切段：段整体在页中线左边 → 左栏行，
  右边 → 右栏行，横跨中线 → 通栏行。左右栏各 ≥ 3 行、且两栏量出的宽度相差 < 20% → 双栏页。
- **栏边界** = 该栏最左的「有支撑」行首、最右的「有支撑」行尾（±0.6 pt 内至少 max(2, 10%) 行；两端对齐的行都顶到栏边，
  缩进行、居中行、段末短行、个别溢出行都不影响）。
- **上下界** = 正文字符字形框的最高 / 最低点（页眉页码是小字号，不算）；**首末基线**、**行距**（同栏相邻基线差的众数）。
- **段首缩进** = 栏内行起点相对栏左边 3–20 pt 的众数。
- 第 1 页另量**标题区**：题目（字号 ≥ 1.6 × 正文）各行基线、作者行、双栏区第一行（摘要）基线与字号；页眉页码的基线与字号。

汇总（`summary`）取**双栏页**的中位数；量不出来（没有双栏页）→ `MeasureError`，调用方可退回
`IEEETRAN_NOMINAL`（IEEEtran journal、Letter 的标称版心）并在记录里写明 `measured: false`。

`word_params(geom, style)` 把几何换算成 Word 的 twips 参数（页边距、栏宽、栏间距、行距、页眉距离…）；几何里缺的字段、
页脚距、页眉/作者行距系数取样式参数文件（W5：缺省 `ieee_transactions.json`）。其中**Word 固定行距时
基线距行框底 ≈ 0.24 em**（`WORD_DESCENT_EM`，Word 16.110 for Mac 实测：10 pt/12 pt 行基线在行框顶下 9.6 pt，
24 pt/27.9 pt 在 22.08 pt），用来把 LaTeX 的基线位置换成 Word 的段前距与上边距。
"""
from __future__ import annotations

import hashlib
import json
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import word_style as _ws

__all__ = [
    "GEOMETRY_VERSION",
    "IEEETRAN_NOMINAL",
    "WORD_DESCENT_EM",
    "MeasureError",
    "PageMetrics",
    "measure_pdf",
    "word_params",
    "read_geometry",
    "write_geometry",
    "TWIPS_PER_IN",
    "EMU_PER_IN",
]

GEOMETRY_VERSION = 1
TWIPS_PER_IN = 1440
EMU_PER_IN = 914400
#: Word 固定行距时基线到行框底的距离（em）。Word 16.110 for Mac 实测 0.24 左右（见模块说明）。
WORD_DESCENT_EM = 0.24

#: IEEEtran journal（Letter、10 pt）的标称版心——只在量不出来时兜底（记录里 `measured: false`）。
#: **不写死**：由样式参数文件 `assets/word_styles/ieee_transactions.json` 的 `page` / `columns` / `body` /
#: `title` / `author` / `abstract` / `header` 与 `geometry.fixed` 推出（`word_style.fixed_geometry`，W5）。
IEEETRAN_NOMINAL: dict[str, Any] = _ws.fixed_geometry(_ws.load_style(_ws.IEEE_STYLE))

_GAP_SPLIT_PT = 8.0          # 同一基线上 > 8 pt 的空隙切成两段（栏间距 ≈ 12 pt，词距 < 7 pt）
_SIZE_TOL = 0.35
_EDGE_TOL = 0.6


class MeasureError(ValueError):
    """PDF 里量不出双栏版心（没有双栏页、没有正文字符）。"""


@dataclass
class _Line:
    baseline: float
    x0: float
    x1: float
    top: float
    bottom: float
    size: float
    side: str                  # "L" | "R" | "F"
    text: str = ""


@dataclass
class PageMetrics:
    page: int
    width: float
    height: float
    columns: int
    left: dict[str, float] | None = None      # {"x0": …, "x1": …}（pt）
    right: dict[str, float] | None = None
    full: dict[str, float] | None = None
    gap_pt: float | None = None
    top_pt: float | None = None
    bottom_pt: float | None = None
    first_baseline_pt: float | None = None
    last_baseline_pt: float | None = None
    pitch_pt: float | None = None
    lines: int = 0
    lines_left: int = 0
    lines_right: int = 0
    body_font_pt: float | None = None
    indent_pt: float | None = None
    extras: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        out = {k: v for k, v in self.__dict__.items() if k != "extras"}
        out.update(self.extras)
        return _round(out)


def _round(obj: Any, nd: int = 3) -> Any:
    if isinstance(obj, float):
        return round(obj, nd)
    if isinstance(obj, dict):
        return {k: _round(v, nd) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_round(v, nd) for v in obj]
    return obj


def _tol_mode(values: list[float], tol: float = _EDGE_TOL) -> float | None:
    """容差众数：取「±tol 内邻居最多」的值，返回这些邻居的中位数。"""
    if not values:
        return None
    vs = sorted(values)
    best, best_n = vs[0], 0
    j = 0
    for i, v in enumerate(vs):
        while vs[j] < v - tol:
            j += 1
        k = i
        while k + 1 < len(vs) and vs[k + 1] <= v + tol:
            k += 1
        n = k - j + 1
        if n > best_n:
            best, best_n = v, n
    near = [v for v in vs if abs(v - best) <= tol]
    return statistics.median(near)


def _baseline(c: dict[str, Any], height: float) -> float:
    m = c.get("matrix")
    if m:
        return height - float(m[5])
    return float(c["bottom"])


def _body_font(pdf) -> float:
    cnt: Counter = Counter()
    for pg in pdf.pages:
        for c in pg.chars:
            if c.get("text", "").strip():
                cnt[round(float(c["size"]), 1)] += 1
    if not cnt:
        raise MeasureError("PDF 里没有文字")
    return float(cnt.most_common(1)[0][0])


def _lines(pg, sizes: tuple[float, float] | None, mid: float, *, min_chars: int = 1) -> list[_Line]:
    """把字符（字号在 `sizes` 区间内）按基线成行、按空隙切段；少于 `min_chars` 个字符的段（页码、上下标碎片）丢掉。"""
    H = float(pg.height)
    rows: dict[float, list[dict]] = defaultdict(list)
    for c in pg.chars:
        if not c.get("text", "").strip() or not c.get("upright", True):
            continue
        sz = float(c["size"])
        if sizes is not None and not (sizes[0] <= sz <= sizes[1]):
            continue
        rows[round(_baseline(c, H), 1)].append(c)
    out: list[_Line] = []
    for bl, cs in rows.items():
        cs.sort(key=lambda c: float(c["x0"]))
        seg = [cs[0]]
        segs = []
        for c in cs[1:]:
            if float(c["x0"]) - float(seg[-1]["x1"]) > _GAP_SPLIT_PT:
                segs.append(seg)
                seg = [c]
            else:
                seg.append(c)
        segs.append(seg)
        for s in segs:
            if len(s) < min_chars:
                continue
            x0, x1 = float(s[0]["x0"]), max(float(c["x1"]) for c in s)
            if x0 < mid - 20 and x1 > mid + 20:
                side = "F"
            elif x1 <= mid + 2:
                side = "L"
            elif x0 >= mid - 2:
                side = "R"
            else:
                side = "F"
            out.append(_Line(
                baseline=bl, x0=x0, x1=x1,
                top=min(float(c["top"]) for c in s), bottom=max(float(c["bottom"]) for c in s),
                size=Counter(round(float(c["size"]), 1) for c in s).most_common(1)[0][0], side=side,
                text="".join(c["text"] for c in s),
            ))
    return sorted(out, key=lambda ln: (ln.baseline, ln.x0))


def _supported(values: list[float], *, lowest: bool, tol: float = _EDGE_TOL) -> float | None:
    """最左（`lowest`）/ 最右的「有支撑」的值：±tol 内至少 max(2, 10%) 个值；返回这些值的中位数。

    栏左边界 = 最左的有支撑行首（缩进行、居中行、参考文献续行都在它右边）；栏右边界 = 最右的有支撑行尾
    （两端对齐的行都顶到栏右缘；个别溢出行、段末短行不影响）。
    """
    if not values:
        return None
    vs = sorted(values)
    need = max(2, -(-len(vs) // 10))
    if len(vs) < need:
        return statistics.median(vs)
    order = vs if lowest else list(reversed(vs))
    for v in order:
        near = [x for x in vs if abs(x - v) <= tol]
        if len(near) >= need:
            return statistics.median(near)
    return _tol_mode(vs, tol)


def _edges(lines: list[_Line]) -> dict[str, float] | None:
    if not lines:
        return None
    return {"x0": _supported([ln.x0 for ln in lines], lowest=True),
            "x1": _supported([ln.x1 for ln in lines], lowest=False)}


def _pitch(lines: list[_Line], body: float) -> float | None:
    diffs: list[float] = []
    for side in ("L", "R", "F"):
        bls = sorted({ln.baseline for ln in lines if ln.side == side})
        diffs += [b - a for a, b in zip(bls, bls[1:]) if 0.8 * body <= b - a <= 2.0 * body]
    return _mean_near_mode(diffs)


def _mean_near_mode(diffs: list[float], tol: float = 0.3) -> float | None:
    """行距：相邻基线差的容差众数附近取**均值**（基线按 0.1 pt 取整，11.955 会交替成 11.9 / 12.0）。"""
    if not diffs:
        return None
    m = _tol_mode(diffs, tol=tol)
    near = [d for d in diffs if abs(d - m) <= tol]
    return sum(near) / len(near)


def _page(pg, index: int, body: float) -> PageMetrics:
    W, H = float(pg.width), float(pg.height)
    mid = W / 2
    # 栏：正文附近字号（0.7–1.2 × 正文：摘要 9 pt、题注/表/参考文献 8 pt 都算）、≥ 3 个字符的行段
    cols = _lines(pg, (0.7 * body, 1.2 * body), mid, min_chars=3)
    # 纵向：只认正文字号的行
    lines = _lines(pg, (body - _SIZE_TOL, body + _SIZE_TOL), mid, min_chars=3)
    L = [ln for ln in cols if ln.side == "L"]
    R = [ln for ln in cols if ln.side == "R"]
    F = [ln for ln in cols if ln.side == "F"]
    pm = PageMetrics(page=index, width=W, height=H, columns=0, lines=len(lines), lines_left=len(L),
                     lines_right=len(R), body_font_pt=body)
    pm.left, pm.right, pm.full = _edges(L), _edges(R), _edges(F)
    wl = (pm.left["x1"] - pm.left["x0"]) if pm.left else 0.0
    wr = (pm.right["x1"] - pm.right["x0"]) if pm.right else 0.0
    # 双栏页：左右各 ≥ 3 行，且两栏量出的宽度相近（一栏里只有一张居中小表时，量出的「栏」只是表宽，不算）
    if len(L) >= 3 and len(R) >= 3 and min(wl, wr) >= 0.8 * max(wl, wr) and max(wl, wr) < 0.6 * W:
        pm.columns = 2
    elif len(L) + len(R) + len(F) >= 3:
        pm.columns = 1
    if pm.left and pm.right:
        pm.gap_pt = pm.right["x0"] - pm.left["x1"]
    if lines:
        pm.top_pt = min(ln.top for ln in lines)
        pm.bottom_pt = max(ln.bottom for ln in lines)
        pm.first_baseline_pt = min(ln.baseline for ln in lines)
        pm.last_baseline_pt = max(ln.baseline for ln in lines)
    pm.pitch_pt = _pitch(lines, body)
    ind = []
    for side, e in (("L", pm.left), ("R", pm.right)):
        if e:
            ind += [ln.x0 - e["x0"] for ln in lines if ln.side == side and 3 <= ln.x0 - e["x0"] <= 20]
    pm.indent_pt = _tol_mode(ind, tol=0.4) if len(ind) >= 2 else None
    return pm


def _front_matter(pg, body: float) -> dict[str, Any]:
    """第 1 页：题目（字号 1.6–3.5 × 正文的通栏大字）、作者（题目下第一行）、摘要首行（以「Abstract」起头的行）。"""
    W = float(pg.width)
    mid = W / 2
    allines = _lines(pg, None, mid)
    out: dict[str, Any] = {}
    title = sorted({ln.baseline for ln in allines
                    if 1.6 * body <= ln.size <= 3.5 * body and ln.x1 - ln.x0 > 4 * body})
    if not title:
        return out
    tl = [ln for ln in allines if ln.baseline in title]
    out["title"] = {
        "first_baseline_pt": title[0], "last_baseline_pt": title[-1], "lines": len(title),
        "font_pt": Counter(ln.size for ln in tl).most_common(1)[0][0],
        "pitch_pt": (title[-1] - title[0]) / (len(title) - 1) if len(title) > 1 else round(1.17 * tl[0].size, 2),
    }
    after = [ln for ln in allines if ln.baseline > title[-1] + 1 and ln.size < 1.6 * body]
    if after:
        first = min(ln.baseline for ln in after)
        row = [ln for ln in after if ln.baseline == first]
        out["author"] = {"baseline_pt": first, "font_pt": Counter(ln.size for ln in row).most_common(1)[0][0]}
    abs_lines = [ln for ln in allines if ln.side == "L" and ln.text.replace(" ", "").startswith("Abstract")]
    if abs_lines:
        a0 = min(abs_lines, key=lambda ln: ln.baseline)
        # 摘要字号：首行「Abstract—」之后那些字的字号
        same = sorted({ln.baseline for ln in allines if ln.side == "L" and ln.size == a0.size
                       and a0.baseline <= ln.baseline <= a0.baseline + 12 * a0.size})
        diffs = [b - a for a, b in zip(same, same[1:]) if 0.8 * a0.size <= b - a <= 1.6 * a0.size]
        # 摘要是不是作者块下面左栏的第一行（LaTeX 可能把 [!t] 浮动图放在它上面：那样摘要位置不代表标题区间距）
        above = [ln for ln in allines if ln.side == "L" and ln is not a0
                 and out.get("author", {}).get("baseline_pt", 0) < ln.baseline < a0.baseline]
        out["abstract"] = {"first_baseline_pt": a0.baseline, "font_pt": a0.size,
                           "pitch_pt": _mean_near_mode(diffs) if diffs else round(1.107 * a0.size, 2),
                           "first_in_column": not above}
    return out


def _header(pdf, body: float) -> dict[str, Any] | None:
    """页眉（页码）：每页最上面、比正文小、在所有正文级字符之上的字符。"""
    bls, sizes, rights = [], [], []
    tops = []
    for pg in pdf.pages:
        H = float(pg.height)
        big = [_baseline(c, H) for c in pg.chars if c.get("text", "").strip() and float(c["size"]) >= 0.9 * body]
        if big:
            tops.append(min(big))
    if not tops:
        return None
    limit = min(tops) - 4          # 全文最靠上的正文级字符之上（页顶是表格小字的页不会被误当页眉）
    for pg in pdf.pages:
        H = float(pg.height)
        for c in pg.chars:
            if c.get("text", "").strip() and float(c["size"]) < 0.9 * body and _baseline(c, H) < limit:
                bls.append(_baseline(c, H))
                sizes.append(round(float(c["size"]), 1))
                rights.append(float(c["x1"]))
    if not bls:
        return None
    return {"baseline_pt": _tol_mode(bls, tol=0.5), "font_pt": Counter(sizes).most_common(1)[0][0],
            "right_in": max(rights) / 72.0}


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def measure_pdf(pdf_path: Path | str, *, require_two_column: bool = True) -> dict[str, Any]:
    """量一份 PDF：`{summary 字段…, "per_page": [...]}`（英寸 / pt）。

    `require_two_column=True`：没有双栏页 → `MeasureError`（给 LaTeX 版心用）；
    `False`：照样返回逐页结果，汇总字段按有的算（给 Word 渲染结果用——它可能排坏成单栏）。
    """
    import pdfplumber

    pdf_path = Path(pdf_path)
    with pdfplumber.open(str(pdf_path)) as pdf:
        if not pdf.pages:
            raise MeasureError(f"{pdf_path} 没有页")
        body = _body_font(pdf)
        pages = [_page(pg, i + 1, body) for i, pg in enumerate(pdf.pages)]
        two = [p for p in pages if p.columns == 2]
        if require_two_column and not two:
            raise MeasureError(f"{pdf_path} 里没有双栏页（逐页栏数 {[p.columns for p in pages]}）")
        W, H = pages[0].width, pages[0].height
        base = two or [p for p in pages if p.columns >= 1] or pages
        fm = _front_matter(pdf.pages[0], body)

        def med(vals):
            vals = [v for v in vals if v is not None]
            return statistics.median(vals) if vals else None

        rest = [p for p in pages if p.page >= 2] or pages
        top = min((p.top_pt for p in rest if p.top_pt is not None), default=None)
        bottom = max((p.bottom_pt for p in pages if p.bottom_pt is not None), default=None)
        first_bl = min((p.first_baseline_pt for p in rest if p.first_baseline_pt is not None), default=None)
        last_bl = max((p.last_baseline_pt for p in pages if p.last_baseline_pt is not None), default=None)
        pitch = med([p.pitch_pt for p in pages])
        out: dict[str, Any] = {
            "version": GEOMETRY_VERSION,
            "measured": True,
            "source": str(pdf_path),
            "source_sha256": _sha(pdf_path),
            "pages": len(pages),
            "page_width_in": W / 72.0,
            "page_height_in": H / 72.0,
            "body_font_pt": body,
            "columns": 2 if two else (1 if any(p.columns == 1 for p in pages) else 0),
            # 版心上下界要看第 2 页起的满页；只有 1 页的稿子量不准，word_params 改用标称值
            "vertical_measured": len(pages) >= 2,
        }
        if two:
            # 汇总优先用两栏都 ≥ 10 行的满页（只有几行的栏，行尾多是段末短行，量出的栏边不稳）
            solid = [p for p in two if p.lines_left >= 10 and p.lines_right >= 10] or two
            lx0, lx1 = med([p.left["x0"] for p in solid]), med([p.left["x1"] for p in solid])
            rx0, rx1 = med([p.right["x0"] for p in solid]), med([p.right["x1"] for p in solid])
            out.update({
                "margin_left_in": lx0 / 72.0,
                "margin_right_in": (W - rx1) / 72.0,
                "column_width_in": (lx1 - lx0) / 72.0,
                "right_column_width_in": (rx1 - rx0) / 72.0,
                "column_gap_in": (rx0 - lx1) / 72.0,
            })
        else:
            full = [p.full or p.left for p in base if (p.full or p.left)]
            if full:
                fx0, fx1 = med([e["x0"] for e in full]), med([e["x1"] for e in full])
                out.update({"margin_left_in": fx0 / 72.0, "margin_right_in": (W - fx1) / 72.0,
                            "column_width_in": (fx1 - fx0) / 72.0, "column_gap_in": None})
        out.update({
            "text_top_in": top / 72.0 if top is not None else None,
            "text_bottom_in": bottom / 72.0 if bottom is not None else None,
            "first_baseline_pt": first_bl,
            "last_baseline_pt": last_bl,
            "line_pitch_pt": pitch,
            "lines_per_column": (round((last_bl - first_bl) / pitch) + 1) if (pitch and first_bl and last_bl) else None,
            "paragraph_indent_pt": med([p.indent_pt for p in pages]),
            "header": _header(pdf, body),
            **fm,
            "per_page": [p.to_json() for p in pages],
        })
    return _round(out, 4)


def _num(geom: dict[str, Any], key: str, nominal: dict[str, Any]) -> float:
    v = geom.get(key)
    if v is None:
        v = nominal[key]
    return float(v)


def _sub(geom: dict[str, Any], group: str, key: str, nominal: dict[str, Any]) -> float:
    g = geom.get(group) or {}
    v = g.get(key)
    if v is None:
        v = nominal[group][key]
    return float(v)


def word_params(geom: dict[str, Any], style: dict[str, Any] | None = None) -> dict[str, Any]:
    """几何 → Word 参数（twips 为主；1 in = 1440 twips，1 pt = 20 twips）。

    缺的字段用样式文件的固定几何（`word_style.fixed_geometry`）补；页脚距（`page.margin.footer`）、页眉行距系数
    （`header.page_number.line_factor`）、作者行距系数（`author.line_factor`）取样式文件。`style` 缺省 = IEEE 样式。
    """
    style = style if style is not None else _ws.load_style(_ws.IEEE_STYLE)
    nominal = _ws.fixed_geometry(style) if style.get("layout") == "ieee" else IEEETRAN_NOMINAL
    tw = lambda inch: int(round(inch * TWIPS_PER_IN))          # noqa: E731
    pw, ph = _num(geom, "page_width_in", nominal), _num(geom, "page_height_in", nominal)
    ml, mr = _num(geom, "margin_left_in", nominal), _num(geom, "margin_right_in", nominal)
    gap = geom.get("column_gap_in")
    gap = float(gap) if gap else float(nominal["column_gap_in"])
    body = _num(geom, "body_font_pt", nominal)
    pitch = _num(geom, "line_pitch_pt", nominal)
    if geom.get("vertical_measured", True):
        first_bl = _num(geom, "first_baseline_pt", nominal)
        last_bl = _num(geom, "last_baseline_pt", nominal)
    else:           # 只有 1 页的稿子：上下界量不准，用标称版心
        first_bl = float(nominal["first_baseline_pt"])
        last_bl = float(nominal["last_baseline_pt"])
    n_lines = int(round((last_bl - first_bl) / pitch)) + 1
    d = WORD_DESCENT_EM
    # 上边距：Word 第一行的行框顶 = 基线 − (行距 − 0.24 em)
    top_pt = first_bl - (pitch - d * body)
    # 下边距：最后一行的基线不超过 LaTeX 的末行基线 + 1 pt（行框底 = 基线 + 0.24 em）
    bottom_pt = ph * 72 - (last_bl + 1.0 + d * body)
    text_w_tw = tw(pw) - tw(ml) - tw(mr)
    gap_tw = tw(gap)
    col_tw = (text_w_tw - gap_tw) // 2
    hb = _sub(geom, "header", "baseline_pt", nominal)
    hf = _sub(geom, "header", "font_pt", nominal)
    header_line_pt = round(hf * float(style["header"]["page_number"]["line_factor"]), 1)
    header_pt = hb - (header_line_pt - d * hf)

    # 标题区：题目、作者、摘要首行的基线（Word 段前距按「上一行行框底 → 本行基线」反推）
    t_first = _sub(geom, "title", "first_baseline_pt", nominal)
    t_last = _sub(geom, "title", "last_baseline_pt", nominal)
    t_font = _sub(geom, "title", "font_pt", nominal)
    t_pitch = _sub(geom, "title", "pitch_pt", nominal)
    a_bl = _sub(geom, "author", "baseline_pt", nominal)
    a_font = _sub(geom, "author", "font_pt", nominal)
    a_line = round(a_font * float(style["author"]["line_factor"]), 1)
    s_bl = _sub(geom, "abstract", "first_baseline_pt", nominal)
    if not (geom.get("abstract") or {}).get("first_in_column", True):
        s_bl = a_bl + (nominal["abstract"]["first_baseline_pt"] - nominal["author"]["baseline_pt"])
    s_font = _sub(geom, "abstract", "font_pt", nominal)
    s_pitch = _sub(geom, "abstract", "pitch_pt", nominal)
    title_before = t_first - top_pt - (t_pitch - d * t_font)
    author_before = a_bl - (t_last + d * t_font) - (a_line - d * a_font)
    author_after = s_bl - (a_bl + d * a_font) - (s_pitch - d * s_font)
    indent = geom.get("paragraph_indent_pt") or nominal["paragraph_indent_pt"]
    return {
        "page_w": tw(pw), "page_h": tw(ph),
        "margin_left": tw(ml), "margin_right": tw(mr),
        "margin_top": int(round(top_pt * 20)), "margin_bottom": int(round(bottom_pt * 20)),
        "header": int(round(max(header_pt, 0) * 20)),
        "footer": int(style["page"]["margin"]["footer"]),
        "text_w": text_w_tw, "col_w": col_tw, "col_gap": gap_tw,
        "col_w_emu": int(col_tw / TWIPS_PER_IN * EMU_PER_IN),
        "text_w_emu": int(text_w_tw / TWIPS_PER_IN * EMU_PER_IN),
        "lines_per_column": n_lines,
        "body_half_points": int(round(body * 2)),
        "line": int(round(pitch * 20)),
        "indent": int(round(float(indent) * 20)),
        "header_half_points": int(round(hf * 2)), "header_line": int(round(header_line_pt * 20)),
        "title_half_points": int(round(t_font * 2)), "title_line": int(round(t_pitch * 20)),
        "title_before": int(round(max(title_before, 0) * 20)),
        "author_half_points": int(round(a_font * 2)), "author_line": int(round(a_line * 20)),
        "author_before": int(round(max(author_before, 0) * 20)),
        "author_after": int(round(max(author_after, 0) * 20)),
        "abstract_half_points": int(round(s_font * 2)), "abstract_line": int(round(s_pitch * 20)),
    }


def read_geometry(path: Path) -> dict[str, Any] | None:
    if not Path(path).is_file():
        return None
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path} 不是合法 JSON（{exc}）；重跑 export_docx.py") from exc
    return doc if isinstance(doc, dict) else None


def write_geometry(path: Path, geom: dict[str, Any]) -> None:
    from core.store import atomic_write_json

    atomic_write_json(Path(path), geom)
