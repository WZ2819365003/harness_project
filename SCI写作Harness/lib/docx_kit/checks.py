#!/usr/bin/env python3
"""docx 的检查（`check_docx.py`、`export_docx.py`、`render_docx.py` 共用）：文字层面的残留、IEEE 双栏版式四条。"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .docx_read import DocxView

__all__ = ["Leftover", "RESIDUAL_COMMAND_RE", "GEOMETRY_TOL_IN", "residual_commands", "citation_leftovers",
           "ieee_layout_findings"]

#: 残留的 TeX 命令（`\foo`）或未解析的交叉引用 `??`。
RESIDUAL_COMMAND_RE = re.compile(r"\\[A-Za-z]+|\?\?")
#: pandoc 没解析的引用形态：`[@key]`、`[?]`。
_CITE_LEFT_RE = re.compile(r"\[@[^\]\s]+\]|\[\?\]")


@dataclass
class Leftover:
    block: int          # 在 DocxView.blocks 里的下标
    text: str           # 命中的片段
    context: str        # 前后文


def _ctx(text: str, a: int, b: int, width: int = 40) -> str:
    return " ".join(text[max(0, a - width):min(len(text), b + width)].split())


def residual_commands(view: DocxView) -> list[Leftover]:
    out: list[Leftover] = []
    for i, blk in enumerate(view.blocks):
        for m in RESIDUAL_COMMAND_RE.finditer(blk.text):
            out.append(Leftover(i, m.group(0), _ctx(blk.text, m.start(), m.end())))
    return out


def citation_leftovers(view: DocxView, keys: list[str]) -> list[Leftover]:
    """`[@key]` / `[?]`，以及**裸文献键**（`hyndman2006another` 这类键出现在正文里 = 引用没转成编号）。"""
    out: list[Leftover] = []
    key_res = [re.compile(r"(?<![\w:.-])" + re.escape(k) + r"(?![\w:-])") for k in keys if k]
    for i, blk in enumerate(view.blocks):
        for m in _CITE_LEFT_RE.finditer(blk.text):
            out.append(Leftover(i, m.group(0), _ctx(blk.text, m.start(), m.end())))
        for rx in key_res:
            for m in rx.finditer(blk.text):
                out.append(Leftover(i, m.group(0), _ctx(blk.text, m.start(), m.end())))
    return out


# ——————————————————————————— IEEE 双栏版式（check_docx 与 render_docx 共用）———————————————————————————

#: 版式几何容差：0.03 in
GEOMETRY_TOL_IN = 0.03


def ieee_layout_findings(docx_file, docx_rel: str, geom: dict | None, want_numbers: list[str] | None,
                         *, geometry_file: str = "build/docx/layout_geometry.json", skip_numbers: bool = False):
    """IEEE 双栏版式的四条（均 block）：`docx_not_two_column`、`docx_geometry_mismatch`、
    `docx_equation_number_misaligned`（结构问题 + 原生编号序列 ≠ `want_numbers`）。

    `geom` = 期望几何（实测或样式文件的固定几何）；None → 报 `docx_geometry_mismatch`（核不了）。
    """
    from core.protocol import Finding

    from .geometry import TWIPS_PER_IN
    from .ieee_layout import read_layout

    def _in(twips):
        return None if twips is None else twips / TWIPS_PER_IN

    out: list = []
    lv = read_layout(docx_file)
    bs = lv.body_section()
    if bs is None or bs.cols != 2:
        out.append(Finding(
            file=docx_rel, line=0, rule="docx_not_two_column", severity="block",
            message=(f"IEEE 版式的正文节（摘要所在，第 {bs.index + 1} 节）是 {bs.cols} 栏，应为双栏"
                     if bs is not None else "docx 里没有分节信息：不是 IEEE 双栏版式"),
            extra={"section": bs.index if bs is not None else None, "cols": bs.cols if bs is not None else None,
                   "sections": [s.cols for s in lv.sections]},
        ))
    if geom is None:
        out.append(Finding(file=geometry_file, line=0, rule="docx_geometry_mismatch", severity="block",
                           message=f"没有 {geometry_file}：核不了 Word 稿的版心几何；重跑 export_docx.py"))
    else:
        want = {
            "page_width": geom.get("page_width_in"), "page_height": geom.get("page_height_in"),
            "margin_left": geom.get("margin_left_in"), "margin_right": geom.get("margin_right_in"),
            "column_width": geom.get("column_width_in"), "column_gap": geom.get("column_gap_in"),
        }
        for sec in lv.sections:
            got = {
                "page_width": _in(sec.page_w), "page_height": _in(sec.page_h),
                "margin_left": _in(sec.margin_left), "margin_right": _in(sec.margin_right),
            }
            if sec.cols == 2:
                got["column_width"] = _in(sec.column_width)
                got["column_gap"] = _in(sec.space)
            bad = {}
            for k, g in got.items():
                w = want.get(k)
                if w is None:
                    continue
                if g is None or abs(g - float(w)) > GEOMETRY_TOL_IN:
                    bad[k] = {"docx_in": None if g is None else round(g, 4), "geometry_in": round(float(w), 4)}
            if bad:
                out.append(Finding(
                    file=docx_rel, line=0, rule="docx_geometry_mismatch", severity="block",
                    message=f"第 {sec.index + 1} 节版心与期望几何相差 > {GEOMETRY_TOL_IN} in："
                            + "；".join(f"{k} {v['docx_in']} vs {v['geometry_in']}" for k, v in bad.items()),
                    extra={"section": sec.index, "mismatch": bad},
                ))
    for eq in lv.equations:
        if eq.problems:
            out.append(Finding(
                file=docx_rel, line=0, rule="docx_equation_number_misaligned", severity="block",
                message=f"陈列公式段（第 {eq.index + 1} 段：{eq.text[:40]}…）：" + "；".join(eq.problems),
                extra={"paragraph": eq.index, "problems": eq.problems, "numbers": eq.numbers},
            ))
    # 原生编号的式号序列 = 源里的式号序列（按文档顺序）。公式整个丢了由调用方的 docx_equation_count 报，这里不重复报
    if want_numbers is not None and not skip_numbers:
        got_n = lv.equation_numbers
        if got_n != want_numbers:
            out.append(Finding(
                file=docx_rel, line=0, rule="docx_equation_number_misaligned", severity="block",
                message=f"Word 原生编号的式号 {got_n} 与源里的式号 {want_numbers} 不一致（缺号、多号或顺序不同）",
                extra={"docx": got_n, "source": want_numbers},
            ))
    return out
