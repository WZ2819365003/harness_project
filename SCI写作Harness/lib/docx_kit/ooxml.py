#!/usr/bin/env python3
"""OOXML 小工具（`ieee_layout` 与 `word_style` 共用）：带命名空间的元素、按 schema 顺序放子元素。

Word 按 schema 顺序读子元素，乱序会报「内容不可读」，所以 `pPr` / `rPr` / `sectPr` / `tcPr` / `tblPr` 的子元素一律经
`put()` 按顺序表插入。本模块只有结构常量（命名空间、schema 顺序），没有任何版式数值。
"""
from __future__ import annotations

from typing import Any

__all__ = [
    "W", "M", "A", "WP", "PIC",
    "PPR_ORDER", "RPR_ORDER", "SECT_ORDER", "TCPR_ORDER", "TBLPR_ORDER",
    "q", "w", "el", "put",
]

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"

PPR_ORDER = ["pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl", "numPr",
             "suppressLineNumbers", "pBdr", "shd", "tabs", "suppressAutoHyphens", "kinsoku", "wordWrap",
             "overflowPunct", "topLinePunct", "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd",
             "snapToGrid", "spacing", "ind", "contextualSpacing", "mirrorIndents", "suppressOverlap", "jc",
             "textDirection", "textAlignment", "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr",
             "sectPr", "pPrChange"]
RPR_ORDER = ["rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps", "strike", "dstrike", "outline",
             "shadow", "emboss", "imprint", "noProof", "snapToGrid", "vanish", "webHidden", "color", "spacing",
             "w", "kern", "position", "sz", "szCs", "highlight", "u", "effect", "bdr", "shd", "fitText",
             "vertAlign", "rtl", "cs", "em", "lang", "eastAsianLayout", "specVanish", "oMath"]
SECT_ORDER = ["headerReference", "footerReference", "footnotePr", "endnotePr", "type", "pgSz", "pgMar",
              "paperSrc", "pgBorders", "lnNumType", "pgNumType", "cols", "formProt", "vAlign", "noEndnote",
              "titlePg", "textDirection", "bidi", "rtlGutter", "docGrid", "printerSettings", "sectPrChange"]
TCPR_ORDER = ["cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge", "tcBorders", "shd", "noWrap", "tcMar",
              "textDirection", "tcFitText", "vAlign", "hideMark"]
TBLPR_ORDER = ["tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize", "tblStyleColBandSize",
               "tblW", "jc", "tblCellSpacing", "tblInd", "tblBorders", "shd", "tblLayout", "tblCellMar",
               "tblLook", "tblCaption", "tblDescription"]


def q(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


def w(tag: str) -> str:
    return q(W, tag)


def el(tag: str, attrs: dict[str, Any] | None = None, *children):
    """`el("w:tab", {"w:val": "center"})`：带命名空间前缀的元素。"""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    e = OxmlElement(tag)
    for k, v in (attrs or {}).items():
        e.set(qn(k), str(v))
    for c in children:
        e.append(c)
    return e


def put(parent, child, order: list[str]):
    """按 schema 顺序放入 `child`（同名旧元素先删）。返回 child。"""
    local = child.tag.split("}")[1]
    for old in parent.findall(child.tag):
        parent.remove(old)
    idx = order.index(local) if local in order else len(order)
    for i, existing in enumerate(list(parent)):
        name = existing.tag.split("}")[1] if "}" in existing.tag else existing.tag
        if name in order and order.index(name) > idx:
            parent.insert(i, child)
            return child
    parent.append(child)
    return child
