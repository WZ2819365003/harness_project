#!/usr/bin/env python3
"""图产物 PDF 探针（切片 2 §3C / §6C-15 / §7C-8；2C）。

| 函数 | 做什么 | 数据来源 |
|---|---|---|
| `page_box_in(pdf)` | 首页页框宽高（英寸） | `pdfinfo`（`common.run_pdfinfo`） |
| `fonts(pdf)` | 字体表：名、去子集前缀的基名、类型、是否嵌入 / 子集 / 有 ToUnicode | `pdffonts` 表格解析（按表头虚线定列宽） |
| `text_font_sizes(pdf)` | 每段文字的**有效**字号（pt）与字体 | 内容流 `Tf` × 文本矩阵 × CTM 的缩放（pypdf 访问器，含 Form XObject） |
| `text_chars(pdf)` | 可提取的非空白字符数 | pdfplumber |
| `page_chars(pdf)` | 首页每个可提取字符及其位置（W7：示意图按包围盒核节点文字） | pdfplumber |
| `text_in_box(chars, box_in, page_h_in)` | 落在某个英寸包围盒里的字符按行拼起来（去空白） | — |
| `text_objects(pdf)` | `BT…ET` 文字对象数 | 首页内容流 |
| `raster_objects(pdf)` | 栅格对象（`smask` 不另计）及其 ppi | `pdfimages -list` 表格解析 |
| `probe(pdf)` | 以上汇总 | — |

**字号为什么不用 pdfplumber 的 `size`**：pdfminer 把 `size` 定义为字符包围盒的高，旋转 90° 的文字
（y 轴标签）读出来是字宽——实测 8 pt 的 `MAPE (%)` 被读成 2.0–7.1 pt。有效字号 =
`Tf 字号 × sqrt(|det(Tm × CTM)|)`，与旋转无关。
"""
from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from .common import run_pdffonts, run_pdfimages, run_pdfinfo

__all__ = [
    "FontInfo",
    "TextRun",
    "RasterInfo",
    "FigureProbe",
    "page_box_in",
    "parse_pdffonts",
    "fonts",
    "font_base_name",
    "text_font_sizes",
    "text_chars",
    "text_objects",
    "parse_pdfimages",
    "raster_objects",
    "probe",
    "probe_bytes_text_chars",
    "PageChar",
    "page_chars",
    "text_in_box",
]


@dataclass(frozen=True)
class FontInfo:
    name: str
    base_name: str
    type: str
    encoding: str
    embedded: bool
    subset: bool
    unicode: bool


@dataclass(frozen=True)
class TextRun:
    text: str
    size_pt: float
    font: str


@dataclass(frozen=True)
class RasterInfo:
    page: int
    num: int
    type: str
    width: int
    height: int
    x_ppi: float | None
    y_ppi: float | None

    @property
    def min_ppi(self) -> float | None:
        vals = [v for v in (self.x_ppi, self.y_ppi) if v is not None]
        return min(vals) if vals else None


@dataclass(frozen=True)
class FigureProbe:
    width_in: float
    height_in: float
    fonts: tuple[FontInfo, ...]
    text_runs: tuple[TextRun, ...]
    chars: int
    text_objects: int
    rasters: tuple[RasterInfo, ...] = field(default_factory=tuple)


def page_box_in(pdf: Path | str) -> tuple[float, float]:
    """首页页框（宽, 高），英寸。"""
    info = run_pdfinfo(pdf)
    return info.page_w_in, info.page_h_in


# ——————————————————————————— pdffonts ———————————————————————————

_SUBSET_RE = re.compile(r"^[A-Z]{6}\+")


def font_base_name(name: str) -> str:
    """去子集前缀（`ABCDEF+`）后的字体名。"""
    return _SUBSET_RE.sub("", name.strip())


def _columns_from_rule(rule: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for m in re.finditer(r"-+", rule):
        spans.append((m.start(), m.end()))
    return spans


def parse_pdffonts(text: str) -> list[FontInfo]:
    """解析 `pdffonts` 输出。表头第二行的虚线段给出各列的字符区间。"""
    lines = text.splitlines()
    rule_idx = next((i for i, ln in enumerate(lines) if ln.startswith("---")), None)
    if rule_idx is None:
        return []
    spans = _columns_from_rule(lines[rule_idx])
    if len(spans) < 6:
        raise ValueError(f"pdffonts 表头认不出（{len(spans)} 列）：{lines[rule_idx]!r}")
    out: list[FontInfo] = []
    for ln in lines[rule_idx + 1:]:
        if not ln.strip():
            continue
        cells = []
        for j, (a, b) in enumerate(spans):
            end = spans[j + 1][0] if j + 1 < len(spans) else len(ln)
            cells.append(ln[a:end].strip())
        name, ftype, enc, emb, sub, uni = cells[:6]
        out.append(FontInfo(
            name=name,
            base_name=font_base_name(name),
            type=ftype,
            encoding=enc,
            embedded=emb == "yes",
            subset=sub == "yes",
            unicode=uni == "yes",
        ))
    return out


def fonts(pdf: Path | str) -> list[FontInfo]:
    return parse_pdffonts(run_pdffonts(pdf))


# ——————————————————————————— 文字 ———————————————————————————

def _scale(tm, cm) -> float:
    a, b, c, d = float(tm[0]), float(tm[1]), float(tm[2]), float(tm[3])
    A, B, C, D = float(cm[0]), float(cm[1]), float(cm[2]), float(cm[3])
    m0, m1, m2, m3 = a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D
    return math.sqrt(abs(m0 * m3 - m1 * m2))


def _runs_from_reader(reader) -> list[TextRun]:
    runs: list[TextRun] = []

    def visit(text, cm, tm, font_dict, font_size):
        if not text or not text.strip():
            return
        try:
            fs = float(font_size or 0.0)
        except (TypeError, ValueError):
            fs = 0.0
        font = ""
        if font_dict is not None:
            try:
                font = str(font_dict.get("/BaseFont", "")).lstrip("/")
            except Exception:  # noqa: BLE001
                font = ""
        runs.append(TextRun(text=text.strip(), size_pt=round(fs * _scale(tm, cm), 3),
                            font=font_base_name(font)))

    for page in reader.pages[:1]:
        page.extract_text(visitor_text=visit)
    return runs


def text_font_sizes(pdf: Path | str) -> list[TextRun]:
    """首页每段文字的有效字号（pt）。"""
    from pypdf import PdfReader

    return _runs_from_reader(PdfReader(str(pdf)))


def _count_chars(src) -> int:
    import pdfplumber

    with pdfplumber.open(src) as doc:
        if not doc.pages:
            return 0
        return sum(1 for c in doc.pages[0].chars if c.get("text", "").strip())


def text_chars(pdf: Path | str) -> int:
    """首页可提取的非空白字符数（pdfplumber）。"""
    return _count_chars(str(pdf))


@dataclass(frozen=True)
class PageChar:
    text: str
    x0: float       # pt，页左为 0
    x1: float
    top: float      # pt，页顶为 0（pdfplumber 口径）
    bottom: float


def page_chars(pdf: Path | str) -> list[PageChar]:
    """首页可提取的非空白字符（含位置，pt）。"""
    import pdfplumber

    with pdfplumber.open(str(pdf)) as doc:
        if not doc.pages:
            return []
        return [PageChar(text=c["text"], x0=float(c["x0"]), x1=float(c["x1"]), top=float(c["top"]),
                         bottom=float(c["bottom"]))
                for c in doc.pages[0].chars if c.get("text", "").strip()]


def text_in_box(chars: list[PageChar], box_in: tuple[float, float, float, float] | list[float], page_h_in: float,
                *, tol_pt: float = 1.5) -> str:
    """中心落在英寸包围盒 `[x0, y0, x1, y1]`（画幅左下为原点）里的字符，按行（自上而下）、行内自左而右拼接，去空白。"""
    x0, y0, x1, y1 = (float(v) * 72.0 for v in box_in)
    ph = float(page_h_in) * 72.0
    top_lim, bot_lim = ph - y1 - tol_pt, ph - y0 + tol_pt
    inside = [c for c in chars
              if x0 - tol_pt <= (c.x0 + c.x1) / 2.0 <= x1 + tol_pt and top_lim <= (c.top + c.bottom) / 2.0 <= bot_lim]
    inside.sort(key=lambda c: (c.top + c.bottom) / 2.0)
    lines: list[list[PageChar]] = []
    for c in inside:
        mid = (c.top + c.bottom) / 2.0
        h = max(c.bottom - c.top, 1.0)
        if lines and abs(mid - (lines[-1][0].top + lines[-1][0].bottom) / 2.0) <= 0.5 * h:
            lines[-1].append(c)
        else:
            lines.append([c])
    return "".join("".join(ch.text for ch in sorted(ln, key=lambda c: c.x0)) for ln in lines).replace(" ", "")


def probe_bytes_text_chars(data: bytes) -> int:
    """内存里的 PDF 的可提取字符数（`save()` 数「应有文字」用）。"""
    return _count_chars(io.BytesIO(data))


_BT_RE = re.compile(rb"(?<![A-Za-z])BT(?![A-Za-z])")


def text_objects(pdf: Path | str) -> int:
    """首页内容流里的 `BT` 文字对象数（不含 Form XObject 内部）。"""
    from pypdf import PdfReader

    reader = PdfReader(str(pdf))
    if not reader.pages:
        return 0
    contents = reader.pages[0].get_contents()
    if contents is None:
        return 0
    return len(_BT_RE.findall(contents.get_data()))


# ——————————————————————————— pdfimages ———————————————————————————

def _num(tok: str) -> float | None:
    try:
        return float(tok)
    except ValueError:
        return None


def parse_pdfimages(text: str) -> list[RasterInfo]:
    """解析 `pdfimages -list`：`page num type width height color comp bpc enc interp object ID x-ppi y-ppi size ratio`。"""
    out: list[RasterInfo] = []
    started = False
    for ln in text.splitlines():
        if ln.startswith("---"):
            started = True
            continue
        if not started or not ln.strip():
            continue
        toks = ln.split()
        if len(toks) < 14:
            raise ValueError(f"pdfimages 行认不出：{ln!r}")
        out.append(RasterInfo(
            page=int(toks[0]), num=int(toks[1]), type=toks[2],
            width=int(toks[3]), height=int(toks[4]),
            x_ppi=_num(toks[12]), y_ppi=_num(toks[13]),
        ))
    return out


def raster_objects(pdf: Path | str) -> list[RasterInfo]:
    """首页栅格对象（`smask` 是主图的透明蒙版，不另计）。"""
    return [r for r in parse_pdfimages(run_pdfimages(pdf, first=1, last=1)) if r.type != "smask"]


def probe(pdf: Path | str) -> FigureProbe:
    w, h = page_box_in(pdf)
    return FigureProbe(
        width_in=w,
        height_in=h,
        fonts=tuple(fonts(pdf)),
        text_runs=tuple(text_font_sizes(pdf)),
        chars=text_chars(pdf),
        text_objects=text_objects(pdf),
        rasters=tuple(raster_objects(pdf)),
    )
