#!/usr/bin/env python3
"""pandoc 产出的 docx → **IEEE 双栏版式**（W3，计划 §5-1；W5：版式数值一律读样式参数文件）。python-docx + lxml 后处理，只改版式、不改文字内容。

    apply_ieee_layout(src_docx, dst_docx, geometry, style=None) -> 报告 dict
    read_layout(docx) -> LayoutView       # check_docx 的只读视图：分节、栏、页面、陈列公式段

**数值从哪来**：几何（页面、页边距、栏宽、栏间距、行距、标题区基线…）来自 `build/docx/layout_geometry.json`（实测）或
样式文件的固定几何，经 `geometry.word_params(geometry, style)` 换算成 twips；其余一切（字号、段前段后、对齐、题注、表线粗细、
单元格边距、参考文献标签栏、首字下沉、断字、页码……）来自样式参数文件（缺省 `assets/word_styles/ieee_transactions.json`，
`docx_kit.word_style`）。本文件只有算法，不写样式数值。

规则（与 IEEEtran journal 对照；括号里是样式文件的字段）：

| 项 | 做法 |
|---|---|
| 分节 | 第 1 节单栏 = 题目 + 作者块（`columns.front_matter_full_width`）；其后**连续分节符**进双栏节（`columns.count`、`w:space` = 栏间距），摘要在左栏起排。`figure*`/`table*`（`harness-wide-begin/end-N` 标记段）→ 前后各一个连续分节符切成单栏节 |
| 页面 | 纸张、页边距按几何；页眉页码（`header.page_number`）；自动断字（`hyphenation`）；兼容模式（`compat_mode`） |
| 样式 | `word_styles` 目标逐个落样式表（`word_style.apply_word_styles`）；公式/列表之后的续段（段首没有 `P_` 书签）首行缩进用 `body.continuation_firstLine` |
| 标题 | Heading 3 行内（`headings.3.run_in` / `run_in_suffix`：段落标记 `vanish`+`specVanish`）；节标题紧跟小节标题时小节段前距 `headings.stacked_before` |
| 首字下沉 | `drop_cap`：`harness-dropcap-N` 标记 → 下沉 `lines` 行的框架段，首词余下字母大写（`caps_rest`） |
| 陈列公式 | `equation.mode = native_numbered`：Word 原生带编号陈列公式（`m:oMathPara > m:oMath > m:eqArr`，带号行以 `#` + `(n)` 结尾）；`split_wide` 时估计放不下一行的单行式在顶层「, + \\qquad」（不够再在 `+`/`−`/`=` 前）断行，式号挂最后一行 |
| 图 | `image.fit = column`：宽 = 栏宽 × 原比例（md 里的宽度以 `image.column_width_in` / `text_width_in` 为基准），跨栏图按版心宽 |
| 表 | `table.style = three_line`：三线表（`rules`）、单元格边距（`cell_padding`、`cell_margin`）、宽 ≤ 栏宽、居中；表题（`caption.table`）「TABLE I」+ 换行 + 小型大写标题 |
| 参考文献 | `references.label = right_aligned`：`\\t[n]\\t正文`，标签右对齐到标签栏、正文悬挂缩进（`label_sep_pt`） |
| 书签 | 不删除、不移动任何 `P_*` 书签（只删 flatten 自己留的 `harness-dropcap*` / `harness-wide*` 标记书签） |
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import word_style as WS
from .geometry import EMU_PER_IN, word_params
from .ooxml import (
    A,
    M,
    PIC,
    PPR_ORDER as _PPR_ORDER,
    RPR_ORDER as _RPR_ORDER,
    SECT_ORDER as _SECT_ORDER,
    TBLPR_ORDER as _TBLPR_ORDER,
    TCPR_ORDER as _TCPR_ORDER,
    W,
    WP,
    el as _el,
    put as _put,
)

__all__ = [
    "LAYOUT_VERSION",
    "DISPLAY_EQUATION_STYLE",
    "TABLE_TEXT_STYLE",
    "apply_ieee_layout",
    "read_layout",
    "LayoutView",
    "SectionInfo",
    "EquationInfo",
    "math_width_pt",
]

LAYOUT_VERSION = 2
DISPLAY_EQUATION_STYLE = ("DisplayEquation", "Display Equation")
TABLE_TEXT_STYLE = ("TableText", "Table Text")

_TITLE_STYLES = {"Title", "Subtitle", "Author", "Date"}
_BODY_STYLES = {"BodyText", "FirstParagraph", "Normal", ""}
_NUM_RE = re.compile(r"\s*\((\d+[a-z]?)\)\s*$")
_TABLE_CAP_RE = re.compile(r"^(TABLE[\s ]+[IVXLCDM]+)\.?[\s ]*")
_BIB_LABEL_RE = re.compile(r"^(\[\d+\])[\s ]+")
_SETTINGS_BEFORE_HYPH = "defaultTabStop"


def _q(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


def _w(tag: str) -> str:
    return _q(W, tag)


def _ppr(p):
    ppr = p.find(_w("pPr"))
    if ppr is None:
        ppr = _el("w:pPr")
        p.insert(0, ppr)
    return ppr


def _rpr(r):
    rpr = r.find(_w("rPr"))
    if rpr is None:
        rpr = _el("w:rPr")
        r.insert(0, rpr)
    return rpr


def _style_id(p) -> str:
    ppr = p.find(_w("pPr"))
    if ppr is None:
        return ""
    ps = ppr.find(_w("pStyle"))
    return ps.get(_w("val"), "") if ps is not None else ""


def _set_style(p, sid: str) -> None:
    _put(_ppr(p), _el("w:pStyle", {"w:val": sid}), _PPR_ORDER)


def _spacing(before: int | None = None, after: int | None = None, line: int | None = None,
             rule: str | None = None):
    attrs: dict[str, Any] = {}
    if before is not None:
        attrs["w:before"] = before
    if after is not None:
        attrs["w:after"] = after
    if line is not None:
        attrs["w:line"] = line
        attrs["w:lineRule"] = rule or "exact"
    return _el("w:spacing", attrs)


def _merge_spacing(p, **kw) -> None:
    """在段落已有的 `w:spacing` 上改几项（不存在就建）。"""
    ppr = _ppr(p)
    sp = ppr.find(_w("spacing"))
    if sp is None:
        sp = _put(ppr, _el("w:spacing"), _PPR_ORDER)
    for k, v in kw.items():
        if v is None:
            continue
        key = {"before": "w:before", "after": "w:after", "line": "w:line", "rule": "w:lineRule"}[k]
        from docx.oxml.ns import qn

        sp.set(qn(key), str(v))


def _ind(p, **kw) -> None:
    from docx.oxml.ns import qn

    ppr = _ppr(p)
    ind = ppr.find(_w("ind"))
    if ind is None:
        ind = _put(ppr, _el("w:ind"), _PPR_ORDER)
    for k, v in kw.items():
        ind.set(qn(f"w:{k}"), str(v))
    if "firstLine" in kw and ind.get(qn("w:hanging")) is not None:
        del ind.attrib[qn("w:hanging")]


def _text_of(el) -> str:
    out = []
    for t in el.iter():
        if t.tag in (_w("t"), _q(M, "t")):
            out.append(t.text or "")
        elif t.tag == _w("tab"):
            out.append("\t")
    return "".join(out)


def _simple_run(r) -> bool:
    return r.tag == _w("r") and all(c.tag in (_w("rPr"), _w("t")) for c in r)


def _run(text: str | None = None, rpr=None, *, tab: bool = False, br: bool = False):
    r = _el("w:r")
    if rpr is not None:
        r.append(copy.deepcopy(rpr))
    if tab:
        r.append(_el("w:tab"))
    if br:
        r.append(_el("w:br"))
    if text is not None:
        t = _el("w:t")
        t.text = text
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        r.append(t)
    return r


def _consume_prefix(p, n: int):
    """从段落开头的**简单 run**（只含 rPr + w:t）里去掉前 `n` 个字符。返回 (插入位置, 第一个 run 的 rPr)。"""
    kids = list(p)
    pos = None
    first_rpr = None
    remaining = n
    for idx, k in enumerate(kids):
        if k.tag == _w("pPr") or k.tag in (_w("bookmarkStart"), _w("bookmarkEnd")):
            continue
        if remaining <= 0:
            if pos is None:
                pos = list(p).index(k)
            break
        if not _simple_run(k):
            raise ValueError("段首不是简单文字 run，无法改写")
        if pos is None:
            pos = list(p).index(k)
            first_rpr = k.find(_w("rPr"))
            first_rpr = copy.deepcopy(first_rpr) if first_rpr is not None else None
        ts = k.findall(_w("t"))
        text = "".join(t.text or "" for t in ts)
        if len(text) <= remaining:
            remaining -= len(text)
            p.remove(k)
            continue
        for t in ts[1:]:
            k.remove(t)
        ts[0].text = text[remaining:]
        ts[0].set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        remaining = 0
        break
    if pos is None:
        pos = len(list(p))
    return pos, first_rpr


def _lead_text(p) -> str:
    """段首简单 run 的连续文字（遇到非简单 run 为止）。"""
    out = []
    for k in p:
        if k.tag == _w("pPr") or k.tag in (_w("bookmarkStart"), _w("bookmarkEnd")):
            continue
        if not _simple_run(k):
            break
        out.append("".join(t.text or "" for t in k.findall(_w("t"))))
    return "".join(out)


def _starts_with_p_bookmark(p) -> bool:
    for k in p:
        if k.tag == _w("pPr"):
            continue
        if k.tag == _w("bookmarkStart"):
            if (k.get(_w("name")) or "").startswith("P_"):
                return True
            continue
        if k.tag == _w("bookmarkEnd"):
            continue
        return False
    return False


# ——————————————————————————— 样式 / 设置 / 编号 ———————————————————————————

def _find_style(d, sid: str):
    return next((st for st in d.styles if st.style_id == sid), None)


def _styles(d, eff: dict[str, Any]) -> None:
    """样式文件的 `word_styles` 目标逐个落样式表；参考文献标签栏的两个制表位；超链接颜色（`hyperlink`）。"""
    WS.apply_word_styles(d, eff, fonts=False)      # 字体已由 reference.docx（同一份样式文件生成）给定
    ref = eff.get("references") or {}
    if ref.get("label") == "right_aligned" and "_label_right" in ref:
        bib = _find_style(d, "Bibliography")
        if bib is not None:
            tabs = _el("w:tabs", None, _el("w:tab", {"w:val": "right", "w:pos": ref["_label_right"]}),
                       _el("w:tab", {"w:val": "left", "w:pos": ref["left"]}))
            _put(bib.element.get_or_add_pPr(), tabs, _PPR_ORDER)
    hl = eff.get("hyperlink")
    if hl:
        st = _find_style(d, "Hyperlink")
        if st is not None:
            rpr = st.element.get_or_add_rPr()
            for tag in ("color", "u"):
                for old in rpr.findall(_w(tag)):
                    rpr.remove(old)
            if hl.get("color"):
                _put(rpr, _el("w:color", {"w:val": hl["color"]}), _RPR_ORDER)
            if hl.get("underline"):
                _put(rpr, _el("w:u", {"w:val": "single"}), _RPR_ORDER)


def _settings(d, eff: dict[str, Any]) -> None:
    """自动断字（`hyphenation`）与 Word 兼容模式（`compat_mode`）。"""
    s = d.settings.element
    hy = eff.get("hyphenation") or {}
    for tag in ("autoHyphenation", "hyphenationZone", "consecutiveHyphenLimit"):
        for old in s.findall(_w(tag)):
            s.remove(old)
    if hy.get("auto"):
        new = [_el("w:autoHyphenation")]
        if hy.get("consecutive_limit") is not None:
            new.append(_el("w:consecutiveHyphenLimit", {"w:val": hy["consecutive_limit"]}))
        if hy.get("zone") is not None:
            new.append(_el("w:hyphenationZone", {"w:val": hy["zone"]}))
        anchor = s.find(_w(_SETTINGS_BEFORE_HYPH))
        if anchor is not None:
            i = list(s).index(anchor)
            for k, e in enumerate(new):
                s.insert(i + 1 + k, e)
        else:
            for k, e in enumerate(new):
                s.insert(k, e)
    mode = eff.get("compat_mode")
    if not mode:
        return
    compat = s.find(_w("compat"))
    if compat is None:
        compat = _el("w:compat")
        before = [k for k in s if k.tag.split("}")[1] in ("docVars", "rsids", "mathPr", "attachedSchema",
                                                          "themeFontLang", "clrSchemeMapping", "decimalSymbol",
                                                          "listSeparator")]
        if before:
            s.insert(list(s).index(before[0]), compat)
        else:
            s.append(compat)
    for cs in compat.findall(_w("compatSetting")):
        if cs.get(_w("name")) == "compatibilityMode":
            compat.remove(cs)
    compat.append(_el("w:compatSetting", {"w:name": "compatibilityMode", "w:uri": "http://schemas.microsoft.com/office/word",
                                          "w:val": mode}))


def _numbering(d, eff: dict[str, Any]) -> None:
    """列表缩进：第 k 级左缩进 = (`list.base_levels` + k) × `list.indent_step`，悬挂 = `indent_step`。"""
    lst = eff.get("list") or {}
    step = WS.resolve(lst.get("indent_step"), WS.style_refs(eff))
    if not isinstance(step, int):
        return
    base = int(lst.get("base_levels") or 0)
    try:
        numbering = d.part.numbering_part.element
    except (KeyError, NotImplementedError, AttributeError):
        return
    for lvl in numbering.iter(_w("lvl")):
        k = int(lvl.get(_w("ilvl"), "0"))
        ppr = lvl.find(_w("pPr"))
        if ppr is None:
            ppr = _el("w:pPr")
            lvl.append(ppr)
        _put(ppr, _el("w:ind", {"w:left": (base + k) * step, "w:hanging": step}), _PPR_ORDER)


# ——————————————————————————— 陈列公式 ———————————————————————————
#
# Word 原生带编号陈列公式（W3 裁决，2026-09-24）：`m:oMathPara > m:oMath > m:eqArr`，每个带号的行（`m:e`）以
# `#` + `(n)` 两个 OMML run 结尾——Word 把 `#` 后面的部分当式号，右对齐到栏右缘，公式本身按**陈列尺寸**排、居中
# （Word 16.110 实测；这就是在 Word 里敲 `式子#(1)` 再「专业型」得到的结构）。公式仍是可编辑的 OMML。
# 多行 `align`/`gather`：同一个 `m:eqArr` 的多行，`&` 对齐点保留，每个带号行各带 `#(n)`。
# 一行放不下的单行式（估计「式宽 + 式号 + 1 em」> 栏宽）：在顶层「, + \qquad」处断成多行（不够再在顶层 `+`/`−`/`=` 前断），
# 式号只挂在最后一行——Word 对放不下的原生编号陈列公式不会自动折行，会压进邻栏（实测）。

_NUM_TEXT_RE = re.compile(r"\((\d+[a-z]?)\)")


def _strip_number(omath) -> str | None:
    """去掉 OMML 公式末尾的式号 `  (n)`（flatten 写的 `\\qquad (n)`）；返回式号文字或 None。"""
    kids = [k for k in omath if k.tag != _q(M, "ctrlPr")]
    trail: list = []
    for k in reversed(kids):
        if k.tag != _q(M, "r"):
            break
        trail.insert(0, k)
        if len(trail) > 8:
            break
    for i in range(len(trail)):
        text = "".join(_text_of(x) for x in trail[i:])
        m = re.fullmatch(r"\s*\((\d+[a-z]?)\)\s*", text)
        if m:
            j = i
            # 式号前的 \qquad 空白 run 一并去掉
            while j > 0 and not _text_of(trail[j - 1]).strip():
                j -= 1
            for x in trail[j:]:
                omath.remove(x)
            return f"({m.group(1)})"
    return None


# —— OMML 陈列式的宽度估计（只用来判断「式子 + 式号」放不放得下一行）——
_MATH_FONTS = (
    ("/Applications/Microsoft Word.app/Contents/Resources/DFonts/Cambria.ttc", 1),   # Cambria Math（Word 的公式字体）
    ("/System/Library/Fonts/Supplemental/STIXTwoMath.otf", 0),
    ("/Library/Fonts/STIXTwoMath.otf", 0),
)
_MATH_FONT: Any = None
_REL_OPS = set("=<>≤≥≈∈∉⊂⊆→←↔∼≃≡≠∝")
_BIN_OPS = set("+−-×·±∓∗∘÷")


def _math_font():
    global _MATH_FONT
    if _MATH_FONT is None:
        _MATH_FONT = False
        try:
            from PIL import ImageFont

            for path, idx in _MATH_FONTS:
                if Path(path).is_file():
                    _MATH_FONT = ImageFont.truetype(path, 1000, index=idx)
                    break
        except Exception:  # noqa: BLE001 —— 没有字体就按 0.55 em/字估（偏大，偏大无害）
            _MATH_FONT = False
    return _MATH_FONT


def _glyphs_pt(text: str, size: float) -> float:
    f = _math_font()
    out = 0.0
    for ch in text:
        base = f.getlength(ch) / 1000 * size if f else 0.55 * size
        if ch in _REL_OPS:
            base += 0.56 * size
        elif ch in _BIN_OPS:
            base += 0.44 * size
        elif ch == ",":
            base += 0.17 * size
        elif ch == " ":
            base = 0.25 * size
        out += base
    return out


def math_width_pt(el, size: float = 10.0, display: bool = True) -> float:
    """OMML 的大致宽度（pt）。`display=True`：Word 陈列式（顶层分式全尺寸、求和上下限在符号上下）。

    Word 16.110 实测（真实项目 7 个式子，单栏宽版心里量）：误差 −1 ~ +6.5 pt（多为高估，高估无害）。
    """
    tag = el.tag.split("}")[1] if "}" in el.tag else el.tag

    def kid(name):
        return el.find(_q(M, name))

    def seq(parent, sz, disp):
        return sum(math_width_pt(k, sz, disp) for k in parent) if parent is not None else 0.0

    if tag == "r":
        return _glyphs_pt("".join(t.text or "" for t in el.iter(_q(M, "t"))), size)
    if tag == "f":
        if display:
            return max(seq(kid("num"), size, False), seq(kid("den"), size, False)) + 0.3 * size
        return max(seq(kid("num"), 0.7 * size, False), seq(kid("den"), 0.7 * size, False)) + 0.2 * size
    if tag in ("sSub", "sSup", "sSubSup", "sPre"):
        scripts = [seq(kid(n), 0.7 * size, False) for n in ("sub", "sup") if kid(n) is not None]
        return seq(kid("e"), size, display) + max(scripts or [0.0]) + 0.05 * size
    if tag == "nary":
        scripts = [seq(kid(n), 0.7 * size, False) for n in ("sub", "sup") if kid(n) is not None]
        if display:
            return max(1.3 * size, max(scripts or [0.0])) + 0.2 * size + seq(kid("e"), size, display)
        return 1.05 * size + max(scripts or [0.0]) + seq(kid("e"), size, display)
    if tag == "d":
        return sum(seq(e, size, display) for e in el.findall(_q(M, "e"))) + 0.8 * size
    if tag == "rad":
        return seq(kid("e"), size, display) + 1.0 * size
    if tag == "func":
        return seq(kid("fName"), size, display) + 0.17 * size + seq(kid("e"), size, display)
    if tag == "eqArr":
        return max((seq(e, size, display) for e in el.findall(_q(M, "e"))), default=0.0)
    if tag == "m":            # 矩阵 / cases：各行取最宽，列间 1 em
        rows = el.findall(_q(M, "mr"))
        return max((sum(seq(e, size, display) for e in r.findall(_q(M, "e")))
                    + size * (len(r.findall(_q(M, "e"))) - 1) for r in rows), default=0.0)
    if tag in ("acc", "bar", "groupChr", "box", "borderBox", "limLow", "limUpp"):
        return seq(kid("e"), size, display)
    if tag.endswith("Pr"):
        return 0.0
    return seq(el, size, display)


def _mr(text: str):
    """直立体 OMML run（式号、`#`）。"""
    r = _el("m:r")
    rpr = _el("m:rPr")
    rpr.append(_el("m:sty", {"m:val": "p"}))
    r.append(rpr)
    t = _el("m:t")
    t.text = text
    r.append(t)
    return r


def _is_quad(k) -> bool:
    return k.tag == _q(M, "r") and _text_of(k) != "" and not _text_of(k).strip()


def _split_row(children: list, limit_pt: float, size: float) -> list[list]:
    """一行太宽 → 在顶层「, + 空白」处断开（空白 run 丢掉）；某段仍太宽 → 在顶层 `+`/`−`/`=` 前再断。"""
    def width(ks):
        return sum(math_width_pt(k, size) for k in ks)

    # 1) 逗号 + \qquad 分段
    segs: list[list] = [[]]
    for i, k in enumerate(children):
        prev = children[i - 1] if i else None
        if _is_quad(k) and prev is not None and _text_of(prev).rstrip().endswith(","):
            segs.append([])
            continue
        segs[-1].append(k)
    segs = [sg for sg in segs if sg]

    # 2) 太宽的段在顶层二元 / 关系运算符前再切
    def cut(sg):
        if width(sg) <= limit_pt:
            return [sg]
        pieces: list[list] = [[]]
        for k in sg:
            if pieces[-1] and k.tag == _q(M, "r") and _text_of(k).strip() in ("+", "−", "-", "="):
                pieces.append([])
            pieces[-1].append(k)
        return pieces

    parts = [pc for sg in segs for pc in cut(sg)]
    rows: list[list] = []
    cur: list = []
    for pc in parts:
        if cur and width(cur) + _glyphs_pt("\u2001\u2001", size) + width(pc) > limit_pt:
            rows.append(cur)
            cur = []
        if cur:
            cur.append(_mr("\u2001\u2001"))       # 同一行里的段间仍留 \qquad
        cur.extend(pc)
    if cur:
        rows.append(cur)
    return rows


def _native_equation(rows: list[tuple[list, str | None]], lead: list, jc: str | None = "center"):
    """`[(OMML 子元素, 式号或 None), …]` → 一个 Word 原生编号陈列公式段（`jc` = `equation.math_align`）。"""
    p = _el("w:p")
    ppr = _el("w:pPr")
    p.append(ppr)
    _put(ppr, _el("w:pStyle", {"w:val": DISPLAY_EQUATION_STYLE[0]}), _PPR_ORDER)
    for b in lead:
        p.append(b)
    omp = _el("m:oMathPara")
    if jc:
        pp = _el("m:oMathParaPr")
        pp.append(_el("m:jc", {"m:val": jc}))
        omp.append(pp)
    om = _el("m:oMath")
    arr = _el("m:eqArr")
    apr = _el("m:eqArrPr")
    apr.append(_el("m:maxDist", {"m:val": "1"}))
    arr.append(apr)
    for kids, num in rows:
        e = _el("m:e")
        for k in kids:
            e.append(k)
        if num:
            e.append(_mr("#"))
            e.append(_mr(num))
        arr.append(e)
    om.append(arr)
    omp.append(om)
    p.append(omp)
    return p


def _plain_equation(om, lead: list, jc: str | None = "center"):
    """不编号的陈列式：原样放进一个「Display Equation」段（`m:oMathPara`，对齐 = `equation.math_align`）。"""
    p = _el("w:p")
    ppr = _el("w:pPr")
    p.append(ppr)
    _put(ppr, _el("w:pStyle", {"w:val": DISPLAY_EQUATION_STYLE[0]}), _PPR_ORDER)
    for b in lead:
        p.append(b)
    omp = _el("m:oMathPara")
    if jc:
        pp = _el("m:oMathParaPr")
        pp.append(_el("m:jc", {"m:val": jc}))
        omp.append(pp)
    omp.append(om)
    p.append(omp)
    return p


def _equations(body, eff: dict[str, Any], P: dict[str, int], rep: dict[str, Any]) -> None:
    eq = eff.get("equation") or {}
    native_mode = eq.get("mode") == "native_numbered"
    split = bool(eq.get("split_wide"))
    jc = eq.get("math_align")
    size = WS.resolve(eff["body"]["size"], WS.style_refs(eff)) / 2
    clearance = float(eq.get("number_clearance_em") or 0.0) * size
    col_pt = P["col_w"] / 20
    n_eq = n_rows = n_split = n_plain = 0
    numbers: list[str] = []
    overflow: list[str] = []
    for p in list(body.iter(_w("p"))):
        omps = p.findall(_q(M, "oMathPara"))
        if not omps:
            continue
        others = [k for k in p if k.tag not in (_w("pPr"), _q(M, "oMathPara"), _w("bookmarkStart"),
                                                _w("bookmarkEnd"))
                  and _text_of(k).strip()]
        if others:
            continue          # 段里还有正文文字：不是纯陈列公式段，留给 check 报
        if not native_mode:
            _set_style(p, DISPLAY_EQUATION_STYLE[0])
            n_plain += len(omps)
            continue
        items: list[tuple[str, Any]] = []
        for omp in omps:
            for om in omp.findall(_q(M, "oMath")):
                kids = [k for k in om if k.tag != _q(M, "ctrlPr")]
                if len(kids) == 1 and kids[0].tag == _q(M, "eqArr"):
                    rows: list[tuple[list, str | None]] = []
                    for e in kids[0].findall(_q(M, "e")):
                        num = _strip_number(e)
                        rows.append(([k for k in e if k.tag != _q(M, "ctrlPr")], num))
                    items.append(("native", rows) if any(n for _, n in rows) else ("plain", om))
                    continue
                num = _strip_number(om)
                if num is None:
                    items.append(("plain", om))
                    continue
                kids = [k for k in om if k.tag != _q(M, "ctrlPr")]
                limit = col_pt - _glyphs_pt(num, size) - clearance
                parts = [kids]
                if split and math_width_pt(om, size) > limit:
                    parts = _split_row(kids, limit, size)
                    if len(parts) > 1:
                        n_split += 1
                if any(sum(math_width_pt(k, size) for k in pc) > limit for pc in parts):
                    overflow.append(num)
                items.append(("native", [(pc, None) for pc in parts[:-1]] + [(parts[-1], num)]))
        if not any(kind == "native" for kind, _ in items):
            _set_style(p, DISPLAY_EQUATION_STYLE[0])
            n_plain += len(items)
            continue
        lead = [k for k in p if k.tag in (_w("bookmarkStart"), _w("bookmarkEnd"))]
        new_ps = []
        for kind, payload in items:
            if kind == "native":
                new_ps.append(_native_equation(payload, lead, jc))
                n_eq += 1
                n_rows += len(payload)
                numbers += [n for _, n in payload if n]
            else:
                new_ps.append(_plain_equation(payload, lead, jc))
                n_plain += 1
            lead = []
        parent = p.getparent()
        idx = list(parent).index(p)
        parent.remove(p)
        for k, np_ in enumerate(new_ps):
            parent.insert(idx + k, np_)
    rep["display_equations"] = n_eq
    rep["display_equation_rows"] = n_rows
    rep["display_equations_split"] = n_split
    rep["display_equations_unnumbered"] = n_plain
    rep["equation_numbers"] = numbers
    rep["display_equations_overflow"] = overflow


def _continuations(body, eff: dict[str, Any], rep: dict[str, Any]) -> None:
    """公式、列表之后的续段（LaTeX 同一段里的后半截）首行缩进 = `body.continuation_firstLine`；段首有 `P_` 书签的是新段，照常缩进。"""
    cont = (eff.get("body") or {}).get("continuation_firstLine")
    n = 0
    prev_kind = None
    for child in body:
        if cont is None:
            break
        if child.tag != _w("p"):
            prev_kind = "tbl" if child.tag == _w("tbl") else prev_kind
            continue
        sid = _style_id(child)
        ppr = child.find(_w("pPr"))
        has_num = ppr is not None and ppr.find(_w("numPr")) is not None
        if prev_kind in ("eq", "list") and sid in _BODY_STYLES and not has_num and _text_of(child).strip():
            if not _starts_with_p_bookmark(child):
                _ind(child, firstLine=WS.resolve(cont, WS.style_refs(eff)))
                n += 1
        if sid == DISPLAY_EQUATION_STYLE[0]:
            prev_kind = "eq"
        elif has_num:
            prev_kind = "list"
        elif _text_of(child).strip() or child.find(".//" + _w("drawing")) is not None:
            prev_kind = "text"
    rep["continuation_paragraphs"] = n


def _lists(body, eff: dict[str, Any], P: dict[str, int]) -> None:
    """列表项：对齐 `list.align`；整组列表前后各留 `list.space_lines` 行距，组内 0；行距同正文（固定）。"""
    lst = eff.get("list") or {}
    space = int(round(float(lst.get("space_lines") or 0.0) * P["line"]))
    jc = WS._ALIGN.get(lst.get("align") or "", None)
    kids = [k for k in body if k.tag == _w("p")]
    for i, p in enumerate(kids):
        ppr = p.find(_w("pPr"))
        if ppr is None or ppr.find(_w("numPr")) is None:
            continue
        if jc:
            _put(ppr, _el("w:jc", {"w:val": jc}), _PPR_ORDER)
        prev_list = i > 0 and kids[i - 1].find(_w("pPr")) is not None and \
            kids[i - 1].find(_w("pPr")).find(_w("numPr")) is not None
        nxt_list = i + 1 < len(kids) and kids[i + 1].find(_w("pPr")) is not None and \
            kids[i + 1].find(_w("pPr")).find(_w("numPr")) is not None
        _merge_spacing(p, before=0 if prev_list else space, after=0 if nxt_list else space,
                       line=P["line"], rule="exact")


# ——————————————————————————— 图 ———————————————————————————

def _wide_ranges(body) -> tuple[list, list]:
    """`harness-wide-begin-N` … `harness-wide-end-N` 之间的正文块与标记段。

    返回元素本身（不是 `id()`）：lxml 的元素代理只在有 Python 引用时才固定，调用方持有这个列表期间 `id()` 才可比。
    """
    inside: list = []
    markers = []
    on = False
    for child in body:
        names = [b.get(_w("name"), "") for b in child.iter(_w("bookmarkStart"))] if child.tag == _w("p") else []
        if any(n.startswith("harness-wide-begin") for n in names):
            on = True
            markers.append(("begin", child))
            continue
        if any(n.startswith("harness-wide-end") for n in names):
            on = False
            markers.append(("end", child))
            continue
        if on:
            inside.append(child)
    return inside, markers


def _figures(body, eff: dict[str, Any], P: dict[str, int], rep: dict[str, Any]) -> None:
    """`image.fit = column`：图宽按 md 里的宽度以 `image.column_width_in`（栏）/ `text_width_in`（跨栏）为基准换成实际栏宽 /
    版心宽（不超过）；跨栏图达到 `page_text_width_in`（单栏页面版心，flatten 的上限）的按满版心。图段对齐、行距、缩进取 `image`。"""
    img = eff.get("image") or {}
    if img.get("fit") != "column":
        rep["figures_resized"] = 0
        return
    refs = WS.style_refs(eff)
    src_col = float(img["column_width_in"]) * EMU_PER_IN
    src_text = float(img["text_width_in"]) * EMU_PER_IN
    full = float(img["page_text_width_in"]) * EMU_PER_IN
    tol = float(img.get("full_width_tolerance_in") or 0.0) * EMU_PER_IN
    jc = WS._ALIGN.get(img.get("align") or "", None)
    line = WS.resolve(img.get("line"), refs)
    first = WS.resolve(img.get("firstLine"), refs)
    inside, _ = _wide_ranges(body)
    wide_ids = {id(e) for e in inside}
    col = P["col_w_emu"]
    text = P["text_w_emu"]
    n = 0
    for child in body:
        if child.tag != _w("p"):
            continue
        drawings = list(child.iter(_w("drawing")))
        if not drawings:
            continue
        wide = id(child) in wide_ids
        for dr in drawings:
            ext = dr.find(".//" + _q(WP, "extent"))
            if ext is None:
                continue
            cx, cy = int(ext.get("cx")), int(ext.get("cy"))
            if wide:
                new_cx = text if cx >= full - tol else int(cx * text / src_text)
                new_cx = min(new_cx, text)
            else:
                new_cx = min(int(round(cx * col / src_col)), col)
            new_cy = int(round(cy * new_cx / cx)) if cx else cy
            ext.set("cx", str(new_cx))
            ext.set("cy", str(new_cy))
            for aext in dr.iter(_q(A, "ext")):
                if aext.get("cx") is not None:
                    aext.set("cx", str(new_cx))
                    aext.set("cy", str(new_cy))
            n += 1
        ppr = _ppr(child)
        if jc:
            _put(ppr, _el("w:jc", {"w:val": jc}), _PPR_ORDER)
        if line is not None:
            _merge_spacing(child, line=line, rule=img.get("lineRule") or "exact")
        if first is not None:
            _ind(child, firstLine=first)
    rep["figures_resized"] = n


# ——————————————————————————— 表 ———————————————————————————

def _cell_text(tc) -> str:
    return " ".join(_text_of(p) for p in tc.iter(_w("p")))


def _borders(tcpr, **sides) -> None:
    b = tcpr.find(_w("tcBorders"))
    if b is None:
        b = _put(tcpr, _el("w:tcBorders"), _TCPR_ORDER)
    for side, sz in sides.items():
        for old in b.findall(_w(side)):
            b.remove(old)
        el = _el(f"w:{side}", {"w:val": "single", "w:sz": sz, "w:space": 0, "w:color": "000000"})
        order = ["top", "start", "left", "bottom", "end", "right", "insideH", "insideV", "tl2br", "tr2bl"]
        _put(b, el, order)


def _cell_margins(tcpr, **sides) -> None:
    m = tcpr.find(_w("tcMar"))
    if m is None:
        m = _put(tcpr, _el("w:tcMar"), _TCPR_ORDER)
    order = ["top", "start", "left", "bottom", "end", "right"]
    for side, v in sides.items():
        _put(m, _el(f"w:{side}", {"w:w": v, "w:type": "dxa"}), order)


def _tables(body, eff: dict[str, Any], P: dict[str, int], rep: dict[str, Any]) -> None:
    """`table.style = three_line`：列宽按单元格文字量（`table.size` 字号、左右 `cell_padding`、`width_slack`），总宽 ≤ 栏宽
    （跨栏表 ≤ 版心宽）；三线（`rules`：顶 / 表头下 / 底）；单元格上下边距（`cell_margin`）；单元格段落用 Table Text 样式；
    表题（`caption.table`）「TABLE I」+ 换行 + 小型大写标题。"""
    tb = eff.get("table") or {}
    if tb.get("style") != "three_line":
        rep["tables"] = 0
        return
    refs = WS.style_refs(eff)
    size_pt = WS.resolve(tb["size"], refs) / 2
    font = WS.body_font(eff)
    pad = int(tb["cell_padding"])
    slack = int(tb.get("width_slack") or 0)
    rules = tb["rules"]
    cm = tb["cell_margin"]
    jc = WS._ALIGN.get(tb.get("table_align") or "", None)
    inside, _ = _wide_ranges(body)
    wide_ids = {id(e) for e in inside}
    n = 0
    kids = list(body)
    for i, tbl in enumerate(kids):
        if tbl.tag != _w("tbl"):
            continue
        limit = P["text_w"] if id(tbl) in wide_ids else P["col_w"]
        rows = tbl.findall(_w("tr"))
        if not rows:
            continue
        ncols = max(len(r.findall(_w("tc"))) for r in rows)
        widths = [0.0] * ncols
        for r in rows:
            for c, tc in enumerate(r.findall(_w("tc"))):
                span = tc.find(_w("tcPr") + "/" + _w("gridSpan"))
                if span is not None and int(span.get(_w("val"), "1")) > 1:
                    continue
                widths[c] = max(widths[c], WS.text_width_pt(_cell_text(tc), size_pt, font) * 20 + 2 * pad + slack)
        total = sum(widths)
        if total > limit:
            widths = [w_ * limit / total for w_ in widths]
        widths = [int(round(w_)) for w_ in widths]
        # 表属性
        tblpr = tbl.find(_w("tblPr"))
        if tblpr is None:
            tblpr = _el("w:tblPr")
            tbl.insert(0, tblpr)
        for old in tblpr.findall(_w("tblStyle")):
            tblpr.remove(old)
        _put(tblpr, _el("w:tblW", {"w:w": sum(widths), "w:type": "dxa"}), _TBLPR_ORDER)
        if jc:
            _put(tblpr, _el("w:jc", {"w:val": jc}), _TBLPR_ORDER)
        _put(tblpr, _el("w:tblBorders", None, *[_el(f"w:{s_}", {"w:val": "nil"}) for s_ in
                                                ("top", "left", "bottom", "right", "insideH", "insideV")]),
             _TBLPR_ORDER)
        _put(tblpr, _el("w:tblLayout", {"w:type": "fixed"}), _TBLPR_ORDER)
        _put(tblpr, _el("w:tblCellMar", None, _el("w:top", {"w:w": 0, "w:type": "dxa"}),
                        _el("w:left", {"w:w": pad, "w:type": "dxa"}),
                        _el("w:bottom", {"w:w": 0, "w:type": "dxa"}),
                        _el("w:right", {"w:w": pad, "w:type": "dxa"})), _TBLPR_ORDER)
        grid = tbl.find(_w("tblGrid"))
        if grid is not None:
            for g, w_ in zip(grid.findall(_w("gridCol")), widths):
                g.set(_w("w"), str(w_))
        header_rows = [r for r in rows if r.find(_w("trPr") + "/" + _w("tblHeader")) is not None]
        last_header = header_rows[-1] if header_rows else None
        for ri, r in enumerate(rows):
            for c, tc in enumerate(r.findall(_w("tc"))):
                tcpr = tc.find(_w("tcPr"))
                if tcpr is None:
                    tcpr = _el("w:tcPr")
                    tc.insert(0, tcpr)
                if c < len(widths):
                    span = tcpr.find(_w("gridSpan"))
                    k = int(span.get(_w("val"), "1")) if span is not None else 1
                    _put(tcpr, _el("w:tcW", {"w:w": sum(widths[c:c + k]), "w:type": "dxa"}), _TCPR_ORDER)
                sides: dict[str, int] = {}
                mar: dict[str, int] = {}
                if ri == 0:
                    sides["top"] = rules["top"]
                    mar["top"] = cm["first_row_top"]
                if r is last_header:
                    sides["bottom"] = rules["header"]
                    mar["bottom"] = cm["header_bottom"]
                if last_header is not None and ri > 0 and rows[ri - 1] is last_header:
                    mar["top"] = cm["after_header_top"]
                if ri == len(rows) - 1:
                    sides["bottom"] = rules["bottom"]
                    mar["bottom"] = cm["last_row_bottom"]
                if sides:
                    _borders(tcpr, **sides)
                if mar:
                    _cell_margins(tcpr, **mar)
                for p_ in tc.iter(_w("p")):
                    _set_style(p_, TABLE_TEXT_STYLE[0])
        # 表题：「TABLE I」+ 换行 + 小型大写标题
        j = i - 1
        while j >= 0 and kids[j].tag in (_w("bookmarkStart"), _w("bookmarkEnd")):
            j -= 1
        if j >= 0 and kids[j].tag == _w("p") and _style_id(kids[j]) == "TableCaption":
            _table_caption(kids[j], eff.get("caption", {}).get("table") or {})
        n += 1
    rep["tables"] = n


def _table_caption(p, cap: dict[str, Any]) -> None:
    lead = _lead_text(p)
    m = _TABLE_CAP_RE.match(lead)
    if not m or not cap.get("label_break"):
        return
    pos, rpr = _consume_prefix(p, m.end())
    head = m.group(1)
    p.insert(pos, _run(head, rpr))
    p.insert(pos + 1, _run(br=True))
    if cap.get("title_small_caps"):
        for k in list(p)[pos + 2:]:
            if k.tag == _w("r"):
                _put(_rpr(k), _el("w:smallCaps"), _RPR_ORDER)


# ——————————————————————————— 参考文献 ———————————————————————————

def _bibliography(body, eff: dict[str, Any], rep: dict[str, Any]) -> None:
    """`references.label = right_aligned`：参考文献段「[n] 正文」→「\\t[n]\\t正文」（标签右对齐到标签栏、正文悬挂缩进）。"""
    n = 0
    if (eff.get("references") or {}).get("label") != "right_aligned":
        rep["references"] = 0
        return
    for p in body.iter(_w("p")):
        if _style_id(p) != "Bibliography":
            continue
        m = _BIB_LABEL_RE.match(_lead_text(p))
        if not m:
            continue
        pos, rpr = _consume_prefix(p, m.end())
        p.insert(pos, _run(rpr=rpr, tab=True))
        p.insert(pos + 1, _run(m.group(1), rpr))
        p.insert(pos + 2, _run(rpr=rpr, tab=True))
        n += 1
    rep["references"] = n


# ——————————————————————————— 标题 3 行内、首字下沉 ———————————————————————————

def _heading3_runin(body, eff: dict[str, Any], rep: dict[str, Any]) -> None:
    """`headings.<n>.run_in`：该级标题与下一段并排（段落标记 `vanish` + `specVanish` = Word 的「样式分隔符」），
    标题末尾补 `run_in_suffix`；下一段首行不缩进。"""
    levels = {f"Heading{k}": (v.get("run_in_suffix") or "")
              for k, v in (eff.get("headings") or {}).items() if isinstance(v, dict) and v.get("run_in")}
    n = 0
    kids = list(body)
    for i, p in enumerate(kids):
        if p.tag != _w("p") or _style_id(p) not in levels:
            continue
        suffix = levels[_style_id(p)]
        txt = _text_of(p).rstrip()
        if suffix and not txt.endswith(suffix):
            p.append(_run(suffix))
        p.append(_run(" "))
        ppr = _ppr(p)
        rpr = ppr.find(_w("rPr"))
        if rpr is None:
            rpr = _put(ppr, _el("w:rPr"), _PPR_ORDER)
        _put(rpr, _el("w:vanish"), _RPR_ORDER)
        _put(rpr, _el("w:specVanish"), _RPR_ORDER)
        for nxt in kids[i + 1:]:
            if nxt.tag == _w("p"):
                _ind(nxt, firstLine=0)
                break
        n += 1
    rep["run_in_headings"] = n


def _bookmark_pairs(p, prefix: str) -> list[tuple[Any, Any]]:
    starts = [b for b in p.iter(_w("bookmarkStart")) if (b.get(_w("name")) or "").startswith(prefix)]
    out = []
    for b in starts:
        bid = b.get(_w("id"))
        end = next((e for e in p.iter(_w("bookmarkEnd")) if e.get(_w("id")) == bid), None)
        out.append((b, end))
    return out


def _drop_marker_bookmarks(body, prefixes: tuple[str, ...]) -> int:
    n = 0
    ids = set()
    for b in list(body.iter(_w("bookmarkStart"))):
        if (b.get(_w("name")) or "").startswith(prefixes):
            ids.add(b.get(_w("id")))
            b.getparent().remove(b)
            n += 1
    for e in list(body.iter(_w("bookmarkEnd"))):
        if e.get(_w("id")) in ids:
            e.getparent().remove(e)
    return n


def _dropcaps(body, eff: dict[str, Any], P: dict[str, int], rep: dict[str, Any]) -> None:
    """`drop_cap`：`harness-dropcap-N` 标记的首词 → 下沉 `lines` 行的框架段（首字母）+ 余下字母大写（`caps_rest`）。

    下沉字号：字母高度跨 `lines` 行 =（`lines` − 1）× 行距 + 一个大写高（`cap_height_em` × 正文字号），再除以大写高比；
    基线位移 `position_em` × 正文字号。`enabled: false` → 只去掉标记。"""
    dc = eff.get("drop_cap") or {}
    n = 0
    if not dc.get("enabled"):
        _drop_marker_bookmarks(body, ("harness-dropcap",))
        rep["drop_caps"] = 0
        return
    lines = int(dc["lines"])
    cap_h = float(dc["cap_height_em"])
    body_hp = P["body_half_points"]
    for p in list(body.iter(_w("p"))):
        marks = [b for b in p.findall(_w("bookmarkStart"))
                 if re.fullmatch(r"harness-dropcap-\d+", b.get(_w("name")) or "")]
        if not marks:
            continue
        start = marks[0]
        name = start.get(_w("name"))
        end = next((b for b in p.findall(_w("bookmarkStart")) if b.get(_w("name")) == f"{name}-end"), None)
        kids = list(p)
        i0 = kids.index(start)
        i1 = kids.index(end) if end is not None else len(kids)
        word_runs = [k for k in kids[i0 + 1:i1] if _simple_run(k)]
        if not word_runs:
            continue
        first = word_runs[0]
        t = first.find(_w("t"))
        letter, t.text = (t.text or "")[:1], (t.text or "")[1:]
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        if dc.get("caps_rest"):
            for r in word_runs:
                _put(_rpr(r), _el("w:caps"), _RPR_ORDER)
        span = lines * P["line"]
        size_pt = ((lines - 1) * P["line"] / 20 + cap_h * body_hp / 2) / cap_h
        dcp = _el("w:p")
        dppr = _el("w:pPr")
        dcp.append(dppr)
        _put(dppr, _el("w:keepNext"), _PPR_ORDER)
        _put(dppr, _el("w:framePr", {"w:dropCap": "drop", "w:lines": lines, "w:wrap": "around", "w:vAnchor": "text",
                                     "w:hAnchor": "text"}), _PPR_ORDER)
        _put(dppr, _spacing(before=0, after=0, line=span), _PPR_ORDER)
        _put(dppr, _el("w:ind", {"w:left": 0, "w:firstLine": 0}), _PPR_ORDER)
        _put(dppr, _el("w:textAlignment", {"w:val": "baseline"}), _PPR_ORDER)
        rpr = _el("w:rPr")
        _put(rpr, _el("w:position", {"w:val": int(round(float(dc.get("position_em") or 0.0) * body_hp))}), _RPR_ORDER)
        _put(rpr, _el("w:sz", {"w:val": int(round(size_pt * 2))}), _RPR_ORDER)
        _put(rpr, _el("w:szCs", {"w:val": int(round(size_pt * 2))}), _RPR_ORDER)
        dcp.append(_run(letter, rpr))
        parent = p.getparent()
        parent.insert(list(parent).index(p), dcp)
        _ind(p, firstLine=0)
        n += 1
    _drop_marker_bookmarks(body, ("harness-dropcap",))
    rep["drop_caps"] = n


# ——————————————————————————— 分节、页面、页眉 ———————————————————————————

def _sectpr(eff: dict[str, Any], P: dict[str, int], *, cols: int, continuous: bool, keep=None):
    s = _el("w:sectPr")
    if keep is not None:
        for k in keep:
            if k.tag.split("}")[1] in ("headerReference", "footerReference", "footnotePr", "endnotePr"):
                s.append(copy.deepcopy(k))
    if continuous:
        _put(s, _el("w:type", {"w:val": "continuous"}), _SECT_ORDER)
    _put(s, _el("w:pgSz", {"w:w": P["page_w"], "w:h": P["page_h"]}), _SECT_ORDER)
    _put(s, _el("w:pgMar", {"w:top": P["margin_top"], "w:right": P["margin_right"], "w:bottom": P["margin_bottom"],
                            "w:left": P["margin_left"], "w:header": P["header"], "w:footer": P["footer"],
                            "w:gutter": int((eff["page"].get("margin") or {}).get("gutter") or 0)}), _SECT_ORDER)
    attrs = {"w:num": cols, "w:space": P["col_gap"] if cols > 1 else 0}
    if cols > 1:
        attrs["w:equalWidth"] = 1
    _put(s, _el("w:cols", attrs), _SECT_ORDER)
    return s


def _marker_para(p, eff: dict[str, Any]) -> None:
    """标记段（只挂分节符）：尽量不占版面（行距、字号取 `columns.section_break_paragraph`）。"""
    sb = eff["columns"]["section_break_paragraph"]
    for k in list(p):
        if k.tag != _w("pPr"):
            p.remove(k)
    ppr = _ppr(p)
    for old in ppr.findall(_w("pStyle")):
        ppr.remove(old)
    _put(ppr, _spacing(before=0, after=0, line=int(sb["line"])), _PPR_ORDER)
    _put(ppr, _el("w:ind", {"w:left": 0, "w:firstLine": 0}), _PPR_ORDER)
    rpr = _el("w:rPr")
    _put(rpr, _el("w:sz", {"w:val": int(sb["size"])}), _RPR_ORDER)
    _put(ppr, rpr, _PPR_ORDER)


def _sections(body, eff: dict[str, Any], P: dict[str, int], rep: dict[str, Any]) -> None:
    cols_n = int((eff.get("columns") or {}).get("count") or 1)
    full_front = bool((eff.get("columns") or {}).get("front_matter_full_width"))
    final = body.find(_w("sectPr"))
    kept = list(final) if final is not None else []
    # 1) 题目块：正文开头连续的 Title/Subtitle/Author/Date 段（`columns.front_matter_full_width`：通栏单栏节）
    last_title = None
    for child in body:
        if child.tag in (_w("bookmarkStart"), _w("bookmarkEnd")):
            continue
        if child.tag == _w("p") and _style_id(child) in _TITLE_STYLES:
            last_title = child
            continue
        break
    n_sections = 1
    if last_title is not None and full_front:
        _put(_ppr(last_title), _sectpr(eff, P, cols=1, continuous=False, keep=kept), _PPR_ORDER)
        n_sections += 1
    else:
        last_title = None
    # 2) 跨栏图/表
    _, markers = _wide_ranges(body)
    wide = 0
    for kind, p in markers:
        _marker_para(p, eff)
        if kind == "begin":
            _put(_ppr(p), _sectpr(eff, P, cols=cols_n, continuous=last_title is not None or n_sections > 1 or wide > 0,
                                  keep=kept), _PPR_ORDER)
        else:
            _put(_ppr(p), _sectpr(eff, P, cols=1, continuous=True, keep=kept), _PPR_ORDER)
            wide += 1
        n_sections += 1
    _drop_marker_bookmarks(body, ("harness-wide",))
    # 3) 最后一节（正文，`columns.count` 栏）
    new_final = _sectpr(eff, P, cols=cols_n, continuous=n_sections > 1, keep=kept)
    if final is not None:
        body.replace(final, new_final)
    else:
        body.append(new_final)
    rep["sections"] = n_sections
    rep["wide_floats"] = wide
    rep["title_section"] = last_title is not None


def _header(d, eff: dict[str, Any]) -> None:
    """页眉页码（`header.page_number`：对齐、字号、行距；null → 不设页码）。"""
    pn = (eff.get("header") or {}).get("page_number")
    if not pn:
        return
    sec = d.sections[0]
    hdr = sec.header
    hdr.is_linked_to_previous = False
    p = hdr.paragraphs[0] if hdr.paragraphs else hdr.add_paragraph()
    pel = p._p
    for k in list(pel):
        pel.remove(k)
    ppr = _el("w:pPr")
    pel.append(ppr)
    _put(ppr, _spacing(before=0, after=0, line=int(pn["line"])), _PPR_ORDER)
    _put(ppr, _el("w:jc", {"w:val": WS._ALIGN[pn["align"]]}), _PPR_ORDER)
    rpr = _el("w:rPr")
    _put(rpr, _el("w:sz", {"w:val": int(pn["size"])}), _RPR_ORDER)
    _put(rpr, _el("w:szCs", {"w:val": int(pn["size"])}), _RPR_ORDER)
    _put(ppr, copy.deepcopy(rpr), _PPR_ORDER)
    # 复合域 PAGE：Word 更新域结果时沿用域代码首字符的格式（fldSimple 的结果会退回段落缺省字号，实测）
    begin = _run(None, rpr)
    begin.append(_el("w:fldChar", {"w:fldCharType": "begin"}))
    instr = _run(None, rpr)
    it = _el("w:instrText")
    it.text = " PAGE "
    it.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    instr.append(it)
    sep = _run(None, rpr)
    sep.append(_el("w:fldChar", {"w:fldCharType": "separate"}))
    end = _run(None, rpr)
    end.append(_el("w:fldChar", {"w:fldCharType": "end"}))
    for r in (begin, instr, sep, _run("1", rpr), end):
        pel.append(r)


# ——————————————————————————— 入口 ———————————————————————————

def apply_ieee_layout(src: Path | str, dst: Path | str, geometry: dict[str, Any],
                      style: dict[str, Any] | Path | str | None = None) -> dict[str, Any]:
    """读 `src`（pandoc 产出的 docx）→ IEEE 双栏版式 → 写 `dst`。返回报告（各项改了多少）。

    `geometry`：实测（`measure_pdf`）或固定（`word_style.fixed_geometry`）版心；`style`：样式参数文件路径或已读入的
    dict（缺省 `assets/word_styles/ieee_transactions.json`）。
    """
    import docx

    st = style if isinstance(style, dict) else WS.load_style(style or WS.IEEE_STYLE)
    P = word_params(geometry, st)
    eff = WS.effective_style(st, P)
    d = docx.Document(str(src))
    body = d.element.body
    n_refs = sum(1 for p in body.iter(_w("p")) if _style_id(p) == "Bibliography")
    WS.fill_auto(eff, n_refs=n_refs)
    rep: dict[str, Any] = {"version": LAYOUT_VERSION, "style": st.get("style_id"), "word_params": P}
    _styles(d, eff)
    _settings(d, eff)
    _numbering(d, eff)
    _equations(body, eff, P, rep)
    _lists(body, eff, P)
    _continuations(body, eff, rep)
    _figures(body, eff, P, rep)
    _tables(body, eff, P, rep)
    _bibliography(body, eff, rep)
    _heading3_runin(body, eff, rep)
    _dropcaps(body, eff, P, rep)
    _heading_pairs(body, eff)
    _sections(body, eff, P, rep)
    _header(d, eff)
    d.save(str(dst))
    return rep


def _heading_pairs(body, eff: dict[str, Any]) -> None:
    """节标题紧跟小节标题（LaTeX 不叠加两份标题前距）：小节标题段前距 = `headings.stacked_before`。"""
    stacked = (eff.get("headings") or {}).get("stacked_before")
    if stacked is None:
        return
    prev = None
    for child in body:
        if child.tag != _w("p"):
            continue
        sid = _style_id(child)
        if sid in ("Heading2", "Heading3") and prev in ("Heading1", "Heading2"):
            _merge_spacing(child, before=int(stacked))
        if _text_of(child).strip() or sid:
            prev = sid
    return


# ——————————————————————————— 只读视图（check_docx 用）———————————————————————————

@dataclass
class SectionInfo:
    index: int
    cols: int
    space: int | None
    page_w: int | None
    page_h: int | None
    margin_left: int | None
    margin_right: int | None
    styles: list[str] = field(default_factory=list)

    @property
    def column_width(self) -> int | None:
        if None in (self.page_w, self.margin_left, self.margin_right):
            return None
        text = self.page_w - self.margin_left - self.margin_right
        if self.cols > 1:
            return (text - (self.space or 0) * (self.cols - 1)) // self.cols
        return text


@dataclass
class EquationInfo:
    index: int                     # 正文第几个段落（0 起）
    style: str
    text: str
    numbers: list[str] = field(default_factory=list)      # 这段里的式号（多行 align 可有多个），文档顺序
    problems: list[str] = field(default_factory=list)

    @property
    def number(self) -> str | None:
        return self.numbers[-1] if self.numbers else None


@dataclass
class LayoutView:
    sections: list[SectionInfo]
    equations: list[EquationInfo]

    @property
    def equation_numbers(self) -> list[str]:
        return [n for e in self.equations for n in e.numbers]

    def body_section(self) -> SectionInfo | None:
        """摘要（没有摘要就是第一个 Heading 1）所在的节。"""
        for key in ("Abstract", "Heading1"):
            for s in self.sections:
                if key in s.styles:
                    return s
        return self.sections[0] if self.sections else None


def _int(el, attr: str) -> int | None:
    if el is None:
        return None
    v = el.get(_w(attr))
    try:
        return int(v) if v is not None else None
    except ValueError:
        return None


def _section_from(sp, index: int, styles: list[str]) -> SectionInfo:
    cols = sp.find(_w("cols")) if sp is not None else None
    pgsz = sp.find(_w("pgSz")) if sp is not None else None
    pgmar = sp.find(_w("pgMar")) if sp is not None else None
    return SectionInfo(
        index=index, cols=_int(cols, "num") or 1, space=_int(cols, "space"),
        page_w=_int(pgsz, "w"), page_h=_int(pgsz, "h"),
        margin_left=_int(pgmar, "left"), margin_right=_int(pgmar, "right"), styles=styles,
    )


def _row_number(kids: list) -> tuple[str | None, str | None]:
    """eqArr 的一行 → (式号, 问题)。原生编号 = 行末 `#` run 之后是 `(n)`（run 或 `m:d` 定界符）。"""
    marks = [i for i, k in enumerate(kids) if k.tag == _q(M, "r") and _text_of(k).strip() == "#"]
    if marks:
        i = marks[-1]
        after = kids[i + 1:]
        text = "".join(_text_of(k) for k in after).strip()
        if len(after) == 1 and after[0].tag == _q(M, "d"):
            text = f"({text})"
        if re.fullmatch(r"\(\d+[a-z]?\)", text):
            return text, None
        return None, f"`#` 之后不是式号 (n)（是 {text!r}）"
    if _NUM_RE.search("".join(_text_of(k) for k in kids)):
        return None, "式号写在公式末尾，没有用 Word 原生编号（`#` + (n)）"
    return None, None


def _equation_info(p, index: int) -> EquationInfo:
    sid = _style_id(p)
    info = EquationInfo(index=index, style=sid, text=" ".join(_text_of(p).split())[:80])
    omps = p.findall(_q(M, "oMathPara"))
    if any(r.find(_w("tab")) is not None or r.find(_w("ptab")) is not None for r in p.findall(_w("r"))):
        info.problems.append("段里有制表符：旧的「制表位 + 行内公式 + 式号」结构，不是 Word 原生编号陈列公式")
    if not omps:
        if p.find(_q(M, "oMath")) is not None:
            info.problems.append("公式是行内 m:oMath（不是 m:oMathPara 陈列式）")
        return info
    for omp in omps:
        for om in omp.findall(_q(M, "oMath")):
            kids = [k for k in om if k.tag != _q(M, "ctrlPr")]
            if len(kids) == 1 and kids[0].tag == _q(M, "eqArr"):
                for e in kids[0].findall(_q(M, "e")):
                    num, prob = _row_number([k for k in e if k.tag != _q(M, "ctrlPr")])
                    if num:
                        info.numbers.append(num)
                    if prob:
                        info.problems.append(prob)
                continue
            if _NUM_RE.search(_text_of(om)):
                info.problems.append("式号写在公式末尾（单栏 W2 写法），不是 Word 原生编号（m:eqArr + `#` + (n)）")
    return info


def read_layout(path: Path | str) -> LayoutView:
    """只读视图：分节（栏数、栏距、页面、页边距、各节里的段落样式）与陈列公式段（式号、结构问题）。"""
    import docx

    d = docx.Document(str(path))
    body = d.element.body
    sections: list[SectionInfo] = []
    styles: list[str] = []
    paras: list = []
    for child in body:
        if child.tag == _w("p"):
            paras.append(child)
            styles.append(_style_id(child))
            ppr = child.find(_w("pPr"))
            sp = ppr.find(_w("sectPr")) if ppr is not None else None
            if sp is not None:
                sections.append(_section_from(sp, len(sections), styles))
                styles = []
        elif child.tag == _w("sectPr"):
            sections.append(_section_from(child, len(sections), styles))
            styles = []
    if styles and sections:
        sections[-1].styles.extend(styles)
    eqs: list[EquationInfo] = []
    view = LayoutView(sections=sections, equations=eqs)
    for i, p in enumerate(paras):
        if _style_id(p) == DISPLAY_EQUATION_STYLE[0] or p.find(_q(M, "oMathPara")) is not None:
            eqs.append(_equation_info(p, i))
    return view
