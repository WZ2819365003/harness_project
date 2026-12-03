#!/usr/bin/env python3
"""逐页文本、逐页文字行（带字号）、首页渲染与水印斜带像素统计（切片 2 §3D / §6D-22 / §7D-12）。

`check_limits` / `check_assembly` / `check_layout` / `check_anonymization` 共用。只读 PDF，不写项目。

| 函数 | 做什么 |
|---|---|
| `page_count(pdf)` | `pdfinfo` 页数 |
| `page_texts(pdf)` | `pdftotext` 全文按换页符切成逐页文本 |
| `page_text_raw(pdf, first, last)` | `pdftotext -raw`（**内容流顺序**）——斜排水印只有这样才连续 |
| `compact(text)` | 去掉全部空白（斜排文字被拆成 `N O / T / F O …`，去空白后才连成一串） |
| `page_lines(pdf)` | pdfplumber：每页的**直立**文字行（按左右栏分组），带首词字号 |
| `body_font_size(lines)` | 全文字符数加权的众数字号（正文字号） |
| `render_page_gray(pdf, page, dpi)` | `pdftoppm` 渲染一页 → numpy 灰度阵列（临时目录，不落项目） |
| `diagonal_band_stats(gray, dpi)` | 页面中部 45° 斜带 vs 反向对照带的「水印灰」像素比例 |

**为什么 `-raw`**（2026-09-23 实测）：稠密首页上 `pdftotext` 默认模式按版面分块，
45° 水印被拆成 `N` `T` `FO` `IS` `SU` 等碎片插进正文各处，去空白后也拼不回
`NOTFORSUBMISSION`；`-raw` 按内容流顺序输出，`shipout/foreground` 的水印在页尾连续出现。

**斜带统计**：以页面中心为原点，沿 45°（左下 → 右上）方向取半宽 `band_half_in`、半长 `span_in`
的斜带，再取与之垂直的同尺寸对照带；数两条带里灰度落在 `[lo, hi]`（水印灰 `gray!40` ≈ 204）的
像素比例。正文近似各向同性，两条带的正文贡献相当；只有水印让斜带比例显著高于对照带。
实测（50 dpi，模板水印 56 pt 粗体无衬线 `gray!40`）：有水印 斜带 0.36–0.42 / 差值 0.30–0.32；
无水印 0.06–0.08 / 差值 ≈ 0.01；白色（不可见）水印 0.06 / 差值 −0.01。
"""
from __future__ import annotations

import math
import re
import subprocess
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .common import PdfToolError, poppler_tool, run_pdfinfo, run_pdftoppm, run_pdftotext

__all__ = [
    "Line",
    "BandStats",
    "page_count",
    "page_texts",
    "page_text_raw",
    "compact",
    "page_lines",
    "body_font_size",
    "render_page_gray",
    "diagonal_band_stats",
    "WM_GRAY_LO",
    "WM_GRAY_HI",
    "WM_BAND_HALF_IN",
    "WM_SPAN_IN",
]

#: 「水印灰」灰度区间（`gray!40` = 0.4×0.5 + 0.6×1 = 0.8 → 204，±20 容抗锯齿）。
WM_GRAY_LO = 185
WM_GRAY_HI = 225
#: 斜带半宽（英寸）：56 pt 粗体大写字高约 0.55 in。
WM_BAND_HALF_IN = 0.35
#: 斜带半长（英寸）：模板水印全长约 8.9 in，中部 ±3 in 必被字覆盖。
WM_SPAN_IN = 3.0


def page_count(pdf: Path) -> int:
    return run_pdfinfo(pdf).pages


def page_texts(pdf: Path) -> list[str]:
    """逐页文本（`pdftotext` 以 `\\f` 分页；末尾空段去掉）。"""
    text = run_pdftotext(pdf)
    parts = text.split("\f")
    if parts and not parts[-1].strip():
        parts = parts[:-1]
    return parts


def page_text_raw(pdf: Path, first: int | None = None, last: int | None = None, *, timeout: int = 120) -> str:
    """`pdftotext -raw`（内容流顺序）。`common.run_pdftotext` 签名冻结、没有 `-raw`，这里直接调工具。"""
    p = Path(pdf)
    if not p.is_file():
        raise FileNotFoundError(f"PDF 不存在：{p}")
    args = [poppler_tool("pdftotext"), "-raw"]
    if first is not None:
        args += ["-f", str(int(first))]
    if last is not None:
        args += ["-l", str(int(last))]
    args += ["-enc", "UTF-8", str(p), "-"]
    try:
        proc = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise PdfToolError("pdftotext", args, -1, f"超时（{timeout} s）") from exc
    if proc.returncode != 0:
        raise PdfToolError("pdftotext", args, proc.returncode, proc.stderr.decode("utf-8", "replace"))
    return proc.stdout.decode("utf-8", errors="replace")


_WS_RE = re.compile(r"\s+")


def compact(text: str) -> str:
    return _WS_RE.sub("", text)


@dataclass
class Line:
    """一页上的一行直立文字（按栏分组）。`size` 是行首词的字号（pt）。"""

    page: int          # 1 起
    column: int        # 0 = 左栏，1 = 右栏
    top: float
    x0: float
    text: str
    size: float


def page_lines(pdf: Path, *, x_tolerance: float = 1.5, y_tolerance: float = 3.0) -> list[list[Line]]:
    """pdfplumber 逐页取**直立**词（斜排水印、旋转的坐标轴标签不算），按左右栏 + 行聚合。

    双栏判定按页宽中线：词的 `x0` 在中线左侧归左栏。跨栏的题目/`figure*` 题注行首在左栏，
    行首 `Fig. N.` 仍然认得出来。
    """
    import pdfplumber

    out: list[list[Line]] = []
    with pdfplumber.open(str(pdf)) as doc:
        for pno, page in enumerate(doc.pages, start=1):
            mid = float(page.width) / 2.0
            words = [
                w for w in page.extract_words(
                    x_tolerance=x_tolerance, keep_blank_chars=False, extra_attrs=["size", "upright"],
                )
                if w.get("upright", True)
            ]
            buckets: dict[int, list[dict]] = {0: [], 1: []}
            for w in words:
                buckets[0 if float(w["x0"]) < mid else 1].append(w)
            lines: list[Line] = []
            for col, ws in buckets.items():
                ws.sort(key=lambda w: (float(w["top"]), float(w["x0"])))
                cur: list[dict] = []
                cur_top: float | None = None
                for w in ws:
                    top = float(w["top"])
                    if cur and cur_top is not None and abs(top - cur_top) > y_tolerance:
                        lines.append(_mk_line(pno, col, cur))
                        cur = []
                    if not cur:
                        cur_top = top
                    cur.append(w)
                if cur:
                    lines.append(_mk_line(pno, col, cur))
            lines.sort(key=lambda ln: (ln.column, ln.top))
            out.append(lines)
    return out


def _mk_line(pno: int, col: int, words: list[dict]) -> Line:
    words = sorted(words, key=lambda w: float(w["x0"]))
    return Line(
        page=pno,
        column=col,
        top=min(float(w["top"]) for w in words),
        x0=float(words[0]["x0"]),
        text=" ".join(str(w["text"]) for w in words),
        size=round(float(words[0].get("size", 0.0)), 2),
    )


def body_font_size(pages: list[list[Line]]) -> float:
    """正文字号：按每行字符数加权的众数（四舍五入到 0.5 pt）。"""
    counter: Counter[float] = Counter()
    for lines in pages:
        for ln in lines:
            counter[round(ln.size * 2) / 2] += len(ln.text)
    if not counter:
        return 0.0
    return counter.most_common(1)[0][0]


def render_page_gray(pdf: Path, page: int = 1, *, dpi: int = 50):
    """渲染一页为灰度 numpy 阵列（`uint8`，H×W）。PNG 落在临时目录，调用结束即删。"""
    import numpy as np
    from PIL import Image

    with tempfile.TemporaryDirectory(prefix="sci_harness_render_") as tmp:
        made = run_pdftoppm(pdf, Path(tmp) / "pg", dpi=dpi, first=page, last=page)
        if not made:
            raise PdfToolError("pdftoppm", [str(pdf)], 0, "没有生成任何 PNG")
        with Image.open(made[0]) as im:
            return np.array(im.convert("L"), dtype="uint8")


@dataclass
class BandStats:
    band_ratio: float
    control_ratio: float
    band_pixels: int
    control_pixels: int

    @property
    def excess(self) -> float:
        return self.band_ratio - self.control_ratio

    def to_json(self) -> dict[str, float | int]:
        return {
            "band_ratio": round(self.band_ratio, 4),
            "control_ratio": round(self.control_ratio, 4),
            "excess": round(self.excess, 4),
            "band_pixels": self.band_pixels,
            "control_pixels": self.control_pixels,
        }


def diagonal_band_stats(
    gray,
    *,
    dpi: int = 50,
    band_half_in: float = WM_BAND_HALF_IN,
    span_in: float = WM_SPAN_IN,
    lo: int = WM_GRAY_LO,
    hi: int = WM_GRAY_HI,
) -> BandStats:
    """中部 45° 斜带（左下 → 右上）与垂直对照带里「水印灰」像素的比例。"""
    import numpy as np

    arr = np.asarray(gray)
    h, w = arr.shape[:2]
    ys, xs = np.mgrid[0:h, 0:w]
    dx = xs - w / 2.0
    dy = ys - h / 2.0
    along = (dx - dy) / math.sqrt(2.0)      # 图像坐标 y 向下：左下 → 右上方向
    across = (dx + dy) / math.sqrt(2.0)
    half, span = band_half_in * dpi, span_in * dpi
    hit = (arr >= lo) & (arr <= hi)
    band = (np.abs(across) <= half) & (np.abs(along) <= span)
    ctrl = (np.abs(along) <= half) & (np.abs(across) <= span)
    nb, nc = int(band.sum()), int(ctrl.sum())
    return BandStats(
        band_ratio=float(hit[band].sum()) / nb if nb else 0.0,
        control_ratio=float(hit[ctrl].sum()) / nc if nc else 0.0,
        band_pixels=nb,
        control_pixels=nc,
    )
