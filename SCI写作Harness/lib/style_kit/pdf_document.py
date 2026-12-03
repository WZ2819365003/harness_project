"""投稿 PDF → `Document`（W10-A；只读）。

范例是 Word 排的 IEEE 双栏稿（10 pt 正文、9 pt 摘要、8 pt 题注 / 脚注 / 参考文献）。做法：

1. pdfplumber 取词（带字号），按页中线分栏（跨中线的词记「通栏」），同栏同基线（±2.5 pt）成行；
   行字号 = 按字符数加权的众数；全文正文字号 = 全文字符字号众数。
2. 每页按「通栏行（在两栏之上）→ 左栏自上而下 → 右栏自上而下」排读序（poppler 的读序在首页常把摘要排到引言后面）。
3. 状态机：`front`（标题、作者）→ `abstract`（从 `Abstract` 起）→ `keywords`（从 `Index Terms` / `Keywords` 起）
   → `body`（从第一个罗马数字节标题起）→ `references`（`REFERENCES` 起，到 `BIOGRAPHIES` 或文末）。
4. 正文只收正文字号、在栏内的行；首行缩进（相对栏左 4–30 pt）或条目符号 / `1)` 开头 → 新段；
   页眉页脚区（顶 45 pt、底 25 pt）丢掉；首字下沉的大写字母拼回下一行。
5. 图数 = 题注行（小于正文字号、`Fig. N` / `Figure N` 开头）的不同编号数；表数 = `TABLE <罗马数字>` 的不同编号数；
   编号公式数 = 栏右缘、与前一词隔 ≥ 15 pt 的 `(N)` 的不同编号数。

范例原文只在内存里过一遍，不落盘。
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .document import Document, Paragraph, Section, section_role

__all__ = ["PdfLine", "read_pdf_lines", "read_pdf", "sha256_file", "pdf_year"]

HEADER_ZONE_PT = 45.0
FOOTER_ZONE_PT = 25.0
BASELINE_TOL_PT = 2.5
INDENT_MIN_PT = 4.0
INDENT_MAX_PT = 30.0

_BULLET_RE = re.compile(r"^[•●⚫▪■◦‣⁃➢]\s*")
_ITEM_NUM_RE = re.compile(r"^\(?\d{1,2}\)\s+\S")
_HEADING_RE = re.compile(r"^(?P<num>[IVX]{1,5})\s*\.\s*(?P<title>[A-Z][A-Z0-9 ,&:;/()'’\-–—]{2,})$")
_UNNUMBERED_HEADING_RE = re.compile(
    r"^(?P<title>REFERENCES|ACKNOWLEDGE?MENTS?|APPENDIX(?:\s+[A-Z])?|APPENDICES|BIOGRAPHIES|BIOGRAPHY)$"
)
_SUBHEADING_RE = re.compile(r"^[A-Z]\.\s+[A-Z][^.]*$")
_ABSTRACT_RE = re.compile(r"^Abstract\s*[—–\-:.]*\s*", re.IGNORECASE)
_KEYWORDS_RE = re.compile(r"^(?:Index\s+Terms|Keywords|Key\s+words)\b", re.IGNORECASE)
_FIG_CAPTION_RE = re.compile(r"^(?:Fig\.?|Figure)\s*(\d{1,2})\b")
_TABLE_CAPTION_RE = re.compile(r"^TABLE\s+([IVXL]{1,6}|\d{1,2})\b")
_EQNUM_RE = re.compile(r"^\(\s*(\d{1,3})\s*\)$")
_REF_START_RE = re.compile(r"^\[\s*(\d{1,3})\s*\]")


@dataclass
class PdfLine:
    page: int
    column: int                    # 0 左栏 / 1 右栏 / -1 通栏
    x0: float
    x1: float
    top: float
    bottom: float
    size: float                    # 按字符数加权的字号众数
    max_size: float
    text: str
    words: list[dict] = field(default_factory=list, repr=False)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pdf_year(path: Path) -> int | None:
    """PDF 元数据 CreationDate 的年份（`pdfinfo -isodates`）；读不到 → None。"""
    from pdf_kit import run_pdfinfo

    try:
        meta = run_pdfinfo(path).metadata
    except Exception:  # noqa: BLE001 —— 年份拿不到时由调用方回落
        return None
    m = re.match(r"\s*(\d{4})", meta.get("CreationDate", "") or "")
    return int(m.group(1)) if m else None


def _join_words(ws: list[dict]) -> str:
    out = ""
    prev = None
    for w in ws:
        if prev is not None:
            gap = w["x0"] - prev["x1"]
            out += " " if gap > 1.0 else ""
        out += w["text"]
        prev = w
    return out


def _mid_objects(page, mid: float) -> list[tuple[float, float]]:
    """跨页中线（左右各 ≥ 10 pt）的对象的竖向范围：通栏图 / 表的线条、图片、文字。"""
    out: list[tuple[float, float]] = []
    for group in (page.images, page.rects, page.curves, page.lines):
        for o in group:
            try:
                if float(o["x0"]) < mid - 10 and float(o["x1"]) > mid + 10:
                    out.append((float(o["top"]), float(o["bottom"])))
            except (KeyError, TypeError, ValueError):
                continue
    return out


def _band_cuts(page_lines: list[PdfLine], mid_objs: list[tuple[float, float]], body: float) -> list[float]:
    """通栏浮动体把一页切成上下几「带」：Word 在通栏图前后插连续分节符，读序是 左上→右上→左下→右下。

    切点 = 某个跨中线对象所在的竖向区间里，两栏都没有正文字号的行，且两栏在它上下都还有正文。
    """
    cols = {c: [ln for ln in page_lines if ln.column == c and abs(ln.size - body) <= 0.6
                and ln.top >= HEADER_ZONE_PT] for c in (0, 1)}
    if not cols[0] or not cols[1]:
        return []
    cuts: list[float] = []
    for top, bottom in sorted(mid_objs):
        if top < HEADER_ZONE_PT:
            continue
        ok = True
        for c in (0, 1):
            ls = cols[c]
            if any(ln.top < bottom and ln.bottom > top for ln in ls):
                ok = False
                break
            if not any(ln.bottom <= top for ln in ls) or not any(ln.top >= bottom for ln in ls):
                ok = False
                break
        if ok:
            cuts.append(top)
    merged: list[float] = []
    for y in sorted(cuts):
        if merged and not any(merged[-1] <= ln.top < y for c in (0, 1) for ln in cols[c]):
            continue                                     # 同一个空档里的多个对象只切一刀
        merged.append(y)
    return merged


def read_pdf_lines(path: Path) -> tuple[list[PdfLine], float, dict[tuple[int, int], float], dict[tuple[int, int], float], dict[int, float]]:
    """→ (读序排好的行, 正文字号, {(页, 栏): 栏左缘}, {(页, 栏): 栏右缘}, {页: 页高})。"""
    import pdfplumber

    size_counter: Counter = Counter()
    heights: dict[int, float] = {}
    pages: list[tuple[list[PdfLine], list[tuple[float, float]]]] = []
    with pdfplumber.open(str(path)) as pdf:
        for pi, page in enumerate(pdf.pages):
            W, H = float(page.width), float(page.height)
            heights[pi] = H
            mid = W / 2.0
            for ch in page.chars:
                size_counter[round(float(ch["size"]), 1)] += 1
            words = page.extract_words(extra_attrs=["size"], x_tolerance=1.5, y_tolerance=2,
                                       keep_blank_chars=False, use_text_flow=False)
            by_col: dict[int, list[dict]] = defaultdict(list)
            for w in words:
                if w["x1"] <= mid + 2:
                    by_col[0].append(w)
                elif w["x0"] >= mid - 2:
                    by_col[1].append(w)
                else:
                    by_col[-1].append(w)
            page_lines: list[PdfLine] = []

            def make_line(col: int, g: list[dict]) -> PdfLine:
                g.sort(key=lambda w: w["x0"])
                weights: Counter = Counter()
                for w in g:
                    weights[round(float(w["size"]), 1)] += len(w["text"])
                return PdfLine(
                    page=pi, column=col, x0=min(w["x0"] for w in g), x1=max(w["x1"] for w in g),
                    top=min(w["top"] for w in g), bottom=max(w["bottom"] for w in g),
                    size=weights.most_common(1)[0][0], max_size=max(round(float(w["size"]), 1) for w in g),
                    text=_join_words(g), words=g,
                )

            for col, ws in by_col.items():
                caps = [w for w in ws if len(w["text"]) == 1 and w["text"].isupper() and float(w["size"]) >= 18]
                for w in caps:                               # 首字下沉：单独成行（它的底线对的是第二行）
                    page_lines.append(make_line(col, [w]))
                rest = sorted((w for w in ws if not any(w is c for c in caps)),
                              key=lambda w: (w["bottom"], w["x0"]))
                groups: list[list[dict]] = []
                for w in rest:
                    if groups and abs(w["bottom"] - groups[-1][0]["bottom"]) <= BASELINE_TOL_PT:
                        groups[-1].append(w)
                    else:
                        groups.append([w])
                for g in groups:
                    page_lines.append(make_line(col, g))
            words_mid = [(float(w["top"]), float(w["bottom"])) for w in by_col[-1]]
            pages.append((page_lines, _mid_objects(page, mid) + words_mid))
    body_size = size_counter.most_common(1)[0][0] if size_counter else 10.0

    lines: list[PdfLine] = []
    for page_lines, mid_objs in pages:
        cuts = _band_cuts(page_lines, mid_objs, body_size)

        def band(ln: PdfLine) -> int:
            return sum(1 for y in cuts if y <= ln.top)

        for b in range(len(cuts) + 1):
            in_band = [ln for ln in page_lines if band(ln) == b]
            col_tops = [ln.top for ln in in_band if ln.column in (0, 1)]
            first_col_top = min(col_tops) if col_tops else float("inf")
            above = sorted((ln for ln in in_band if ln.column == -1 and ln.bottom <= first_col_top + 1),
                           key=lambda ln: ln.top)
            rest_span = sorted((ln for ln in in_band if ln.column == -1 and ln.bottom > first_col_top + 1),
                               key=lambda ln: ln.top)
            left = sorted((ln for ln in in_band if ln.column == 0), key=lambda ln: ln.top)
            right = sorted((ln for ln in in_band if ln.column == 1), key=lambda ln: ln.top)
            lines.extend(above + left + right + rest_span)

    def edges(key_fn) -> tuple[dict, dict]:
        lefts: dict = defaultdict(Counter)
        rights: dict = defaultdict(Counter)
        for ln in lines:
            if ln.column in (0, 1) and abs(ln.size - body_size) <= 0.6 and ln.top >= HEADER_ZONE_PT:
                lefts[key_fn(ln)][round(ln.x0)] += 1
                rights[key_fn(ln)][round(ln.x1)] += 1
        return ({k: float(v.most_common(1)[0][0]) for k, v in lefts.items()},
                {k: float(v.most_common(1)[0][0]) for k, v in rights.items()})

    doc_left, doc_right = edges(lambda ln: ln.column)
    page_left, page_right = edges(lambda ln: (ln.page, ln.column))
    left_edge: dict[tuple[int, int], float] = {}
    right_edge: dict[tuple[int, int], float] = {}
    for pi in heights:
        for col in (0, 1):
            n = sum(1 for ln in lines if ln.page == pi and ln.column == col and abs(ln.size - body_size) <= 0.6)
            if col in doc_left:
                left_edge[(pi, col)] = page_left.get((pi, col), doc_left[col]) if n >= 5 else doc_left[col]
                right_edge[(pi, col)] = page_right.get((pi, col), doc_right[col]) if n >= 5 else doc_right[col]
    return lines, body_size, left_edge, right_edge, heights


def _eq_number(ln: PdfLine, right_edge: dict[tuple[int, int], float]) -> int | None:
    edge = right_edge.get((ln.page, ln.column))
    if edge is None or not ln.words:
        return None
    last = ln.words[-1]
    m = _EQNUM_RE.match(last["text"])
    if not m or last["x1"] < edge - 12:
        return None
    if len(ln.words) >= 2:
        gap = last["x0"] - ln.words[-2]["x1"]
        if gap < 15:
            return None
    return int(m.group(1))


def _roman(t: str) -> int:
    if t.isdigit():
        return int(t)
    vals = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
    total = 0
    for i, ch in enumerate(t):
        v = vals.get(ch, 0)
        total += -v if i + 1 < len(t) and vals.get(t[i + 1], 0) > v else v
    return total


def _sequential_count(nums: set[int]) -> int:
    """编号是连续的：见到的最大号覆盖了 1..max 的六成以上 → 取 max（补上漏认的号）；否则取不同编号数。"""
    nums = {n for n in nums if n > 0}
    if not nums:
        return 0
    top = max(nums)
    return top if len(nums) >= 0.6 * top else len(nums)


def _item_text_x0(ln: PdfLine, *, bullet: bool) -> float | None:
    """条目正文起点的 x（悬挂缩进的续行对齐到这里）：条目符号 / `1)` 之后的第一个词。"""
    ws = ln.words
    if len(ws) < 2:
        return None
    if bullet and len(ws[0]["text"]) > 1:        # 符号与首词粘成一个词：取不到正文起点
        return None
    return float(ws[1]["x0"])


def _heading(ln: PdfLine, body_size: float) -> str | None:
    text = ln.text.strip()
    if ln.max_size < body_size - 0.6 or len(text.split()) > 14:
        return None
    m = _HEADING_RE.match(text) or _UNNUMBERED_HEADING_RE.match(text)
    if not m:
        return None
    return m.group("title").strip()


def read_pdf(path: Path, *, year: int | None = None) -> Document:
    """投稿 PDF → `Document`。`source` 只写 sha256 前 12 位（画像不存文件名与题名）。"""
    path = Path(path)
    digest = sha256_file(path)
    yr = year if year is not None else pdf_year(path)
    doc = Document(kind="pdf", source=f"sha256:{digest[:12]}", year=yr)
    if year is None and yr is None:
        doc.notes.append("PDF 元数据没有 CreationDate：年份未知（近五年占比按参考文献最大年份算）")
    lines, body, left_edge, right_edge, heights = read_pdf_lines(path)

    state = "front"
    abstract_parts: list[str] = []
    current: Section | None = None
    para: Paragraph | None = None
    prev_line: PdfLine | None = None
    dropcap = ""
    dropcap_region: tuple[int, int, float] | None = None
    item_indent: float | None = None          # 条目正文相对栏左的缩进（悬挂续行对齐到这里）
    prev_was_item_head = False
    fig_nums: set[int] = set()
    fig_mentions: set[int] = set()
    table_nums: set[str] = set()
    eq_nums: set[int] = set()
    refs: list[list[str]] = []
    ref_x0: float | None = None

    def append_text(p: Paragraph, text: str) -> None:
        if p.text.endswith("-") and text[:1].islower():
            p.text += text
        elif p.text:
            p.text += " " + text
        else:
            p.text = text

    for ln in lines:
        H = heights.get(ln.page, 792.0)
        if ln.top < HEADER_ZONE_PT or ln.bottom > H - FOOTER_ZONE_PT:
            continue
        text = ln.text.strip()
        if not text:
            continue
        head = _heading(ln, body)
        if head is not None and state in ("front", "abstract", "keywords", "body", "references"):
            role = section_role(head)
            if role == "references":
                state = "references"
                continue
            if role == "biography":
                state = "done"
                continue
            if state == "references":
                state = "done"
                continue
            state = "body"
            current = Section(title=head.title(), role=role)
            doc.sections.append(current)
            para = None
            prev_line = None
            continue
        if state == "done":
            continue
        if state == "front":
            if _ABSTRACT_RE.match(text) and ln.size >= body - 1.6:
                state = "abstract"
                rest = _ABSTRACT_RE.sub("", text, count=1)
                if rest:
                    abstract_parts.append(rest)
            continue
        if state == "abstract":
            if _KEYWORDS_RE.match(text):
                state = "keywords"
                continue
            if ln.size >= body - 1.6:                         # 9 pt 摘要；8 pt 脚注不收
                abstract_parts.append(text)
            continue
        if state == "keywords":
            continue
        if state == "references":
            if ln.size < body - 3.5:
                continue
            small_head = _HEADING_RE.match(text) or _UNNUMBERED_HEADING_RE.match(text)
            if small_head and section_role(small_head.group("title")) in ("biography", "appendix", "acknowledgment"):
                state = "done"
                continue
            if _REF_START_RE.match(text):
                refs.append([text])
                ref_x0 = ln.x0
            elif refs and ref_x0 is not None and ref_x0 + 4 <= ln.x0 <= ref_x0 + 30 and len(refs[-1]) < 12:
                refs[-1].append(text)                             # 悬挂缩进的续行；作者简介（配照片）不在这个范围
            continue

        # —— state == "body" ——
        mcap = _FIG_CAPTION_RE.match(text)
        if mcap:
            fig_nums.add(int(mcap.group(1)))                  # 行首 Fig. N：题注或正文提及，编号都不超过图数
            cl0 = left_edge.get((ln.page, ln.column))
            centred = cl0 is not None and ln.x0 - cl0 > INDENT_MAX_PT
            punct = bool(re.match(r"^(?:Fig\.?|Figure)\s*\d{1,2}\s*[.:]", text))
            if ln.size < body - 0.5 or centred or punct or ln.column == -1:
                continue                                      # 题注行不进正文
        mtab = _TABLE_CAPTION_RE.match(text)
        if mtab:
            table_nums.add(mtab.group(1))
            continue
        eqn = _eq_number(ln, right_edge)
        if eqn is not None:
            eq_nums.add(eqn)                                  # 公式后的 where… 续原段；编号只进计数
            continue
        if len(text) == 1 and text.isupper() and ln.size >= 1.8 * body:
            dropcap = text
            dropcap_region = (ln.page, ln.column, ln.bottom)
            continue
        if abs(ln.size - body) > 0.6 or ln.column == -1:
            continue
        cl = left_edge.get((ln.page, ln.column))
        cr = right_edge.get((ln.page, ln.column))
        if cl is None or cr is None:
            continue
        if ln.x0 < cl - 3 or ln.x1 > cr + 3:
            continue
        indent = ln.x0 - cl
        in_item_body = (para is not None and para.kind == "item" and item_indent is not None
                        and item_indent - 2 <= indent <= item_indent + 25 and not _BULLET_RE.match(text))
        beside_dropcap = (dropcap_region is not None and dropcap_region[:2] == (ln.page, ln.column)
                          and ln.top < dropcap_region[2] - 2)
        if indent > INDENT_MAX_PT and not in_item_body and not beside_dropcap:
            continue                                          # 居中的公式行、图内文字
        letters = sum(c.isalpha() for c in text)
        if letters < 0.5 * len(text.replace(" ", "")):
            continue                                          # 刻度、公式残片
        if not any(c.islower() for c in text) and len(text.split()) < 4 and not _BULLET_RE.match(text):
            continue                                          # 图内标签
        if _SUBHEADING_RE.match(text) and len(text.split()) <= 12 and indent < INDENT_MIN_PT:
            para = None
            continue
        if current is None:
            current = Section(title="", role="body")
            doc.sections.append(current)
        for m in re.finditer(r"\bFig(?:ure|s?\.)\s*(\d{1,2})", text):
            fig_mentions.add(int(m.group(1)))
        starts_para = False
        if dropcap:
            text = dropcap + text
            dropcap = ""
            starts_para = True                                    # 首字下沉 = 段首
        bullet = _BULLET_RE.match(text)
        prev_ends = bool(prev_line is not None and re.search(r"[.:;]\s*$", prev_line.text))
        numbered = bool(_ITEM_NUM_RE.match(text)) and (para is None or prev_ends)
        prev_edge = right_edge.get((prev_line.page, prev_line.column)) if prev_line is not None else None
        prev_short = bool(prev_line is not None and prev_edge is not None and prev_line.x1 < prev_edge - 15)
        closed = prev_short and (bool(re.search(r"[.!?][\"”’)]?\s*$", prev_line.text))   # 短行 + 句号 = 段末
                                 or prev_was_item_head)                                   # 短的条目首行 = 小标题式条目
        hanging = in_item_body
        if bullet or numbered:
            text = _BULLET_RE.sub("", text) if bullet else text
            para = Paragraph(text=text, kind="item")
            current.paragraphs.append(para)
            x_text = _item_text_x0(ln, bullet=bool(bullet))
            item_indent = (x_text - cl) if x_text is not None else None
        elif starts_para or closed or para is None:
            para = Paragraph(text=text, kind="body")
            current.paragraphs.append(para)
            item_indent = None
        elif hanging or beside_dropcap:
            append_text(para, text)
        elif INDENT_MIN_PT <= indent <= INDENT_MAX_PT:
            para = Paragraph(text=text, kind="body")
            current.paragraphs.append(para)
            item_indent = None
        else:
            append_text(para, text)
        prev_was_item_head = bool(bullet or numbered)
        prev_line = ln

    doc.abstract = re.sub(r"\s+", " ", " ".join(abstract_parts)).strip()
    doc.figures = _sequential_count(fig_nums | fig_mentions)
    doc.tables = _sequential_count({_roman(t) for t in table_nums})
    doc.equations = _sequential_count(eq_nums)
    doc.references = [re.sub(r"\s+", " ", " ".join(r)).strip() for r in refs]
    if not doc.abstract:
        doc.notes.append("没认出摘要（找不到 Abstract 开头的行）")
    if not doc.references:
        doc.notes.append("没认出参考文献条目（找不到 REFERENCES 节或 [n] 开头的行）")
    return doc
