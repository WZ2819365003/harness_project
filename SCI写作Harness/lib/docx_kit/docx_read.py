#!/usr/bin/env python3
"""读 docx：块（段落/表格）、书签、公式、图，并**按书签切段**（`check_docx` 与 `word_diff` 共用一套口径）。

用 python-docx 打开（它也负责样式表），正文直接走 lxml 元素树——python-docx 的 `Paragraph.text`
不含公式（`m:oMath`），也不给书签位置。

**切段口径**（`segments()`）：一个 `% @P` 段 = 从它的书签 `P_<id>` 起、到下一个 `P_` 书签或下一个标题为止的全部文字
（含其间的公式、表格、图题）。同一个 Word 段落里有两个 `P_` 书签（LaTeX 里两段之间没空行）→ 按书签位置切开。
标题（Heading / Title / Author 样式）不属于任何段，归入伪段「(标题)」；第一个书签之前的正文与 Index Terms 段归「(文前)」；
参考文献节标题之后归「(参考文献)」；标题之后、下一个书签之前的无书签正文归「(无书签正文)」。

修订（Track Changes）：`w:del` 里删掉的字不算，`w:ins` 里插入的算——按「接受全部修订」后的文字比。
公式文字（`m:t`）以 `⟦…⟧` 包起来并进段落文字：Word 里改公式里的数字也要被 `word_diff` 看见。
**陈列公式**：`m:oMathPara`（单栏稿；IEEE 双栏稿是 Word 原生带编号陈列公式，也在 `m:oMathPara` 里，式号以 `#(n)` 出现在 `⟦…⟧` 里）；
样式为「Display Equation」、内含行内 `m:oMath` 的段落也计入 `omath_para`。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "Block",
    "DocxView",
    "Segment",
    "FRONT",
    "HEADINGS",
    "REFERENCES",
    "ORPHAN",
    "read_docx",
    "segments",
    "normalize",
]

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _q(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


#: IEEE 双栏版式（`ieee_layout`）的陈列公式段样式名（小写）。
DISPLAY_EQUATION_STYLE_NAME = "display equation"

FRONT = "(文前)"
HEADINGS = "(标题)"
REFERENCES = "(参考文献)"
ORPHAN = "(无书签正文)"

_HEADING_NAMES = {"title", "subtitle", "author", "date"} | {f"heading {i}" for i in range(1, 10)}
_REF_HEADINGS = {"references", "reference", "bibliography"}


@dataclass
class Block:
    kind: str                      # "p" | "tbl" | "bm"（正文层的孤立书签）
    style: str = ""                # 样式名（小写；取自 styles.xml 的 w:name）
    text: str = ""
    bookmarks: list[tuple[str, int]] = field(default_factory=list)   # (名字, 在 text 里的偏移)
    images: int = 0
    omath: int = 0
    omath_para: int = 0

    @property
    def is_heading(self) -> bool:
        return self.kind == "p" and self.style in _HEADING_NAMES


@dataclass
class DocxView:
    blocks: list[Block]
    bookmarks: set[str]
    images: int
    omath: int
    omath_para: int
    paragraphs: int
    tables: int

    @property
    def text(self) -> str:
        return "\n".join(b.text for b in self.blocks if b.text)

    def styled(self, name: str) -> list[Block]:
        return [b for b in self.blocks if b.kind == "p" and b.style == name.lower()]


@dataclass
class Segment:
    key: str                       # 段 id，或伪段名
    bookmark: str | None
    parts: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(p for p in self.parts if p.strip())


def normalize(text: str) -> str:
    """比对口径：各种空格（不断行空格、细空格…）→ 普通空格，连续空白压成一个。"""
    t = re.sub("[\u00a0\u2000-\u200b\u202f\u205f\u3000\t]", " ", text)
    return " ".join(t.split())


class _Walker:
    def __init__(self, style_names: dict[str, str]) -> None:
        self.style_names = style_names

    def style_of(self, p) -> str:
        ppr = p.find(_q(W, "pPr"))
        if ppr is not None:
            ps = ppr.find(_q(W, "pStyle"))
            if ps is not None:
                sid = ps.get(_q(W, "val"), "")
                return self.style_names.get(sid, sid).lower()
        return self.style_names.get("__default__", "normal").lower()

    def inline(self, el, blk: Block, buf: list[str]) -> None:
        """递归收文字；`w:del`、域代码、脚注引用不收。"""
        tag = el.tag
        if tag == _q(W, "del") or tag == _q(W, "instrText") or tag == _q(W, "delText"):
            return
        if tag == _q(W, "t"):
            buf.append(el.text or "")
            return
        if tag in (_q(W, "tab"), _q(W, "ptab")):
            buf.append("\t")
            return
        if tag in (_q(W, "br"), _q(W, "cr")):
            buf.append(" ")
            return
        if tag == _q(W, "noBreakHyphen"):
            buf.append("-")
            return
        if tag == _q(W, "bookmarkStart"):
            name = el.get(_q(W, "name"), "")
            blk.bookmarks.append((name, len("".join(buf))))
            return
        if tag == _q(M, "oMathPara"):
            blk.omath_para += 1
            for child in el:
                self.inline(child, blk, buf)
            return
        if tag == _q(M, "oMath"):
            blk.omath += 1
            mt = "".join(t.text or "" for t in el.iter(_q(M, "t")))
            buf.append(f"⟦{mt}⟧")
            return
        if tag in (_q(W, "drawing"), _q(W, "pict")):
            blk.images += sum(1 for _ in el.iter(_q(A, "blip"))) or 1
            return
        for child in el:
            self.inline(child, blk, buf)

    def paragraph(self, p) -> Block:
        blk = Block(kind="p", style=self.style_of(p))
        buf: list[str] = []
        for child in p:
            if child.tag == _q(W, "pPr"):
                continue
            self.inline(child, blk, buf)
        blk.text = "".join(buf)
        if blk.style == DISPLAY_EQUATION_STYLE_NAME and blk.omath and not blk.omath_para:
            blk.omath_para = 1          # 「Display Equation」段里的行内 OMML 也算陈列公式（结构对不对由 check_docx 的版式规则核）
        return blk

    def table(self, tbl) -> Block:
        """表格 → 一块：行之间换行、格之间 ` | `；格里的书签按累计偏移记。"""
        blk = Block(kind="tbl", style="table")
        acc = ""
        for ri, tr in enumerate(tbl.iter(_q(W, "tr"))):
            if ri:
                acc += "\n"
            for ci, tc in enumerate(tr.findall(_q(W, "tc"))):
                if ci:
                    acc += " | "
                first = True
                for p in tc.iter(_q(W, "p")):
                    sub = self.paragraph(p)
                    if not first and sub.text:
                        acc += " "
                    for name, off in sub.bookmarks:
                        blk.bookmarks.append((name, len(acc) + off))
                    acc += sub.text
                    blk.images += sub.images
                    blk.omath += sub.omath
                    blk.omath_para += sub.omath_para
                    first = False
        blk.text = acc
        return blk

    def body(self, body) -> list[Block]:
        out: list[Block] = []
        for child in body:
            tag = child.tag
            if tag == _q(W, "p"):
                out.append(self.paragraph(child))
            elif tag == _q(W, "tbl"):
                out.append(self.table(child))
            elif tag == _q(W, "bookmarkStart"):
                out.append(Block(kind="bm", bookmarks=[(child.get(_q(W, "name"), ""), 0)]))
            elif tag == _q(W, "sdt"):
                content = child.find(_q(W, "sdtContent"))
                if content is not None:
                    out.extend(self.body(content))
            elif tag in (_q(W, "ins"), _q(W, "customXml")):
                out.extend(self.body(child))
        return out


def read_docx(path: Path) -> DocxView:
    import docx

    d = docx.Document(str(path))
    names: dict[str, str] = {}
    for st in d.styles.element.findall(_q(W, "style")):
        sid = st.get(_q(W, "styleId"), "")
        nm = st.find(_q(W, "name"))
        names[sid] = nm.get(_q(W, "val"), sid) if nm is not None else sid
        if st.get(_q(W, "default")) == "1" and st.get(_q(W, "type")) == "paragraph":
            names["__default__"] = names[sid]
    blocks = _Walker(names).body(d.element.body)
    bms = {n for b in blocks for n, _ in b.bookmarks}
    return DocxView(
        blocks=blocks,
        bookmarks=bms,
        images=sum(b.images for b in blocks),
        omath=sum(b.omath for b in blocks),
        omath_para=sum(b.omath_para for b in blocks),
        paragraphs=sum(1 for b in blocks if b.kind == "p"),
        tables=sum(1 for b in blocks if b.kind == "tbl"),
    )


def segments(view: DocxView, pid_by_bookmark: dict[str, str]) -> dict[str, Segment]:
    """按书签切段 → `{段 id 或伪段名: Segment}`（插入顺序 = 文档顺序）。"""
    segs: dict[str, Segment] = {}

    def seg(key: str, bookmark: str | None = None) -> Segment:
        if key not in segs:
            segs[key] = Segment(key=key, bookmark=bookmark)
        return segs[key]

    current = seg(FRONT)
    in_refs = False
    for blk in view.blocks:
        if blk.is_heading:
            seg(HEADINGS).parts.append(blk.text)
            names = {n for n, _ in blk.bookmarks}
            if "harness-references" in names or normalize(blk.text).lower() in _REF_HEADINGS:
                in_refs = True
                current = seg(REFERENCES)
            elif not in_refs:
                current = seg(ORPHAN)
            continue
        if in_refs:
            current.parts.append(blk.text)
            continue
        if blk.kind == "p" and blk.style == "index terms" and not blk.bookmarks:
            seg(FRONT).parts.append(blk.text)      # 关键词段不属于任何 % @P 段
            continue
        cuts = sorted(((off, name) for name, off in blk.bookmarks if name in pid_by_bookmark), key=lambda x: x[0])
        pos = 0
        pieces: list[tuple[Segment, str]] = []
        for off, name in cuts:
            pieces.append((current, blk.text[pos:off]))
            current = seg(pid_by_bookmark[name], name)
            pos = off
        pieces.append((current, blk.text[pos:]))
        # 同一块内的几段各自成一行；一块的开头若不是切点，接在前一段后面
        for s, t in pieces:
            if t.strip():
                s.parts.append(t)
    return segs
