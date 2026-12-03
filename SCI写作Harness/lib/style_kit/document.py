"""统一文档模型 + TeX 读入（W10-A）。

`Document` 是 PDF（投稿范例）与 TeX（本稿）共同的中间形：摘要、按节的段落（正文段 / 列表条目）、
参考文献条目（纯文本）、图 / 表 / 编号公式数、年份。引用在段落里一律写成 IEEE 的 `[n]` 形。

TeX 读入两种来源（`check_style` 选哪个由调用方定，并在输出里说明）：

- `flat`：`build/docx/flat.tex`（`export_docx` 的展平稿：`\\EV`/`\\MF` 已渲染成文字、`\\cite` 已是 `{[}n{]}`、
  文末 `\\section*{References}` 是编号条目）；
- `sections`：`paper/sections/<节>.tex`（按 `config/paper.json` 的 `sections[]` 顺序）+ `paper/refs.bib`
  （只算正文 `\\cite` 到的键，按首次引用编号）。

本模块只读，不写盘。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

__all__ = [
    "Paragraph",
    "Section",
    "Document",
    "section_role",
    "BODY_ROLES",
    "tex_to_plain",
    "read_tex_parts",
    "read_flat_tex",
    "read_sections_tex",
]


@dataclass
class Paragraph:
    text: str                      # 纯文本；引用写成 [n]
    kind: str = "body"             # "body" | "item"（列表条目）
    file: str = ""
    line: int = 0


@dataclass
class Section:
    title: str
    role: str                      # introduction | related_work | conclusion | appendix | acknowledgment | references | biography | body
    paragraphs: list[Paragraph] = field(default_factory=list)
    file: str = ""
    line: int = 0


@dataclass
class Document:
    kind: str                      # "pdf" | "flat" | "sections"
    source: str                    # 人读的来源说明（相对路径；PDF 只写 sha256 前缀）
    abstract: str = ""
    abstract_file: str = ""
    abstract_line: int = 0
    sections: list[Section] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    figures: int = 0
    tables: int = 0
    equations: int = 0
    year: int | None = None
    notes: list[str] = field(default_factory=list)

    def body_sections(self) -> list[Section]:
        return [s for s in self.sections if s.role in BODY_ROLES]

    def section(self, role: str) -> Section | None:
        for s in self.sections:
            if s.role == role:
                return s
        return None


BODY_ROLES = ("introduction", "related_work", "body", "conclusion")

_ROLE_RULES: tuple[tuple[str, str], ...] = (
    (r"\bintroduction\b", "introduction"),
    (r"related\s+work|literature\s+review|state\s+of\s+the\s+art|review\s+of\s+(?:related|existing|previous)|prior\s+work",
     "related_work"),
    (r"\bconclu", "conclusion"),
    (r"\bappendi", "appendix"),
    (r"\backnowledg", "acknowledgment"),
    (r"\breferences\b|\bbibliography\b", "references"),
    (r"\bbiograph", "biography"),
)


def section_role(title: str) -> str:
    t = title.lower()
    for rx, role in _ROLE_RULES:
        if re.search(rx, t):
            return role
    return "body"


# ——————————————————————————— TeX → 纯文本 ———————————————————————————

_DROP_WITH_ARG = (
    "label", "hspace", "vspace", "includegraphics", "footnote", "thanks", "bibliographystyle",
    "bibliography", "input", "include", "setlength", "addtolength", "graphicspath", "IEEEmembership",
    "IEEEauthorblockA", "IEEEauthorblockN", "markboth", "pagestyle", "thispagestyle",
)
_KEEP_ARG = (
    "textbf", "textit", "emph", "text", "mbox", "textsc", "texttt", "underline", "textrm", "textsf",
    "textup", "textnormal", "url", "IEEEauthorrefmark", "mathrm",
)
_ACCENT_RE = re.compile(r"\\['`^\"~=.]\s*\{?\s*\\?([A-Za-z])\s*\}?")          # \'e  \'{\i}
_LETTER_ACCENT_RE = re.compile(r"\\[uvHcdbtr]\s*\{\s*\\?([A-Za-z])\s*\}")        # \c{c}  \v{s}


def _group_end(text: str, i: int) -> int:
    """`text[i] == "{"` → 与之配对的 `}` 之后的位置；不配对 → len(text)。"""
    depth = 0
    j = i
    while j < len(text):
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return len(text)


def _replace_cmd(text: str, name: str, fn) -> str:
    """把 `\\name[opt]{arg}` 换成 `fn(arg, opt)`（只认第一个花括号参数；可嵌套）。"""
    rx = re.compile(r"\\" + name + r"\*?\s*(\[[^\]]*\])?\s*(?=\{)")
    out: list[str] = []
    pos = 0
    while True:
        m = rx.search(text, pos)
        if not m:
            out.append(text[pos:])
            break
        start_arg = m.end()
        end_arg = _group_end(text, start_arg)
        out.append(text[pos:m.start()])
        out.append(fn(text[start_arg + 1:end_arg - 1], m.group(1)))
        pos = end_arg
    return "".join(out)


class CiteNumbering:
    """`\\cite` 键 → 文献号（按首次出现编号）。sections 来源用；flat 来源的引用已是 `[n]`。"""

    def __init__(self) -> None:
        self.numbers: dict[str, int] = {}

    def number(self, key: str) -> int:
        if key not in self.numbers:
            self.numbers[key] = len(self.numbers) + 1
        return self.numbers[key]

    def render(self, keys: str) -> str:
        nums = [self.number(k.strip()) for k in keys.split(",") if k.strip()]
        return ", ".join(f"[{n}]" for n in nums)


def tex_to_plain(tex: str, cites: CiteNumbering | None = None) -> str:
    """一段 TeX → 纯文本（字数、断句、限定语都在这上面算）。行内数学 → 一个占位词 `X`。"""
    t = tex.replace("{[}", "[").replace("{]}", "]")
    t = re.sub(r"\\\\(\[[^\]]*\])?", " ", t)                        # 强制换行
    numbering = cites if cites is not None else CiteNumbering()      # 没给编号表：段内自编号（只用于计数）
    t = _replace_cmd(t, r"(?:cite|citep|citet|citealp|citeauthor|nocite)",
                     lambda arg, _o: numbering.render(arg))
    t = _replace_cmd(t, r"(?:EVd|EV|MF)", lambda _a, _o: "0")
    t = _replace_cmd(t, r"(?:ref|eqref|pageref|autoref|cref|Cref)", lambda _a, _o: "1")
    t = re.sub(r"\\hyperref\s*\[[^\]]*\]", r"\\mbox", t)
    t = re.sub(r"\\IEEEPARstart\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r"\1\2", t)
    for name in _DROP_WITH_ARG:
        t = _replace_cmd(t, name, lambda _a, _o: " ")
    # 行内数学 → X（先 $$…$$ 再 $…$、\( \)）
    t = re.sub(r"\$\$.*?\$\$", " X ", t, flags=re.S)
    t = re.sub(r"(?<!\\)\$.*?(?<!\\)\$", " X ", t, flags=re.S)
    t = re.sub(r"\\\((.*?)\\\)", " X ", t, flags=re.S)
    prev = None
    while prev != t:
        prev = t
        for name in _KEEP_ARG:
            t = _replace_cmd(t, name, lambda a, _o: a)
    t = _ACCENT_RE.sub(r"\1", t)
    t = _LETTER_ACCENT_RE.sub(r"\1", t)
    t = t.replace("\\i", "i")
    t = t.replace("``", '"').replace("''", '"')
    t = t.replace("---", "\u2014").replace("--", "\u2013")
    t = re.sub(r"\\([%&_$#])", r"\1", t)
    t = re.sub(r"\\(?:[A-Za-z]+\*?|.)", " ", t)                      # 其余命令名丢掉，参数文字留下
    t = t.replace("~", " ").replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", t).strip()


# ——————————————————————————— TeX 结构 ———————————————————————————

_MATH_ENVS = ("equation", "align", "gather", "multline", "eqnarray", "flalign", "alignat")
_ENV_RE = re.compile(r"\\begin\s*\{(" + "|".join(_MATH_ENVS) + r"|figure|table|itemize|enumerate|description"
                     r"|abstract|IEEEkeywords|IEEEbiography|IEEEbiographynophoto|thebibliography)(\*?)\}")
_SECTION_RE = re.compile(r"\\(section|subsection|subsubsection|paragraph)\*?\s*(?=\{)")
_PAR_SPLIT_RE = re.compile(r"\n[ \t]*\n|\\par\b")


def _blank(text: str, a: int, b: int) -> str:
    """把 `[a, b)` 换成等长空格（保 offset → 行号可从原文算）。"""
    return text[:a] + " " * (b - a) + text[b:]


def _env_end(text: str, name: str, star: str, start: int) -> int:
    end_tok = "\\end{" + name + star + "}"
    j = text.find(end_tok, start)
    return len(text) if j < 0 else j + len(end_tok)


def _numbered_equations(body: str, name: str, star: str) -> int:
    if star:
        return 0
    if name == "equation":
        return 0 if re.search(r"\\(?:nonumber|notag)\b", body) else 1
    rows = [r for r in re.split(r"\\\\", body) if r.strip()]
    return sum(1 for r in rows if not re.search(r"\\(?:nonumber|notag)\b", r))


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def read_tex_parts(parts: Sequence[tuple[str, str]], *, kind: str, source: str,
                   cites: CiteNumbering | None = None, year: int | None = None) -> Document:
    """若干 `(相对路径, TeX 文本)` 片段 → `Document`（节按片段顺序衔接；片段首个 `\\section` 之前的正文续上一节）。"""
    from tex_kit.parse import mask_comments

    doc = Document(kind=kind, source=source, year=year)
    current: Section | None = None
    for file, raw in parts:
        masked, _ = mask_comments(raw)
        work = masked
        # —— 导言区 / 标题块 ——
        m = re.search(r"\\begin\s*\{document\}", work)
        if m:
            work = _blank(work, 0, m.end())
        for rx in (r"\\end\s*\{document\}", r"\\maketitle", r"\\IEEEpeerreviewmaketitle"):
            for mm in list(re.finditer(rx, work)):
                work = _blank(work, mm.start(), mm.end())
        for name in ("title", "author", "markboth", "bibliographystyle", "bibliography", "input", "include"):
            for mm in list(re.finditer(r"\\" + name + r"\s*(?=\{)", work)):
                end = _group_end(work, mm.end())
                work = _blank(work, mm.start(), end)
        # —— flat 的摘要 / 关键词段（`\\label{harness-abstract}` … 到段尾）——
        ma = re.search(r"\\label\{harness-abstract\}", work)
        if ma:
            seg_end = _PAR_SPLIT_RE.search(work, ma.end())
            end = seg_end.start() if seg_end else len(work)
            body = work[ma.end():end]
            body = re.sub(r"^\s*\\textbf\{\\textit\{Abstract\}\}\s*-{2,3}", "", body)
            doc.abstract = tex_to_plain(body, cites)
            doc.abstract_file, doc.abstract_line = file, _line_of(raw, ma.start())
            work = _blank(work, ma.start(), end)
        mk = re.search(r"\\label\{harness-indexterms\}", work)
        if mk:
            seg_end = _PAR_SPLIT_RE.search(work, mk.end())
            end = seg_end.start() if seg_end else len(work)
            work = _blank(work, mk.start(), end)
        # —— flat 的参考文献（`\\section*{References}` 到文末）——
        mr = re.search(r"\\section\*?\s*\{\s*References\s*\}", work)
        if mr:
            block = work[mr.end():]
            for entry in re.split(r"\n[ \t]*\n", block):
                e = entry.strip()
                if re.match(r"^\{\[\}\s*\d+\s*\{\]\}|^\[\s*\d+\s*\]", e):
                    doc.references.append(tex_to_plain(e))
            work = _blank(work, mr.start(), len(work))
        # —— 环境：数学 / 图 / 表 / 列表 / 摘要 / 关键词 ——
        items: list[tuple[int, int, list[tuple[int, str]]]] = []   # (起, 止, [(offset, 条目文本)])
        pos = 0
        while True:
            me = _ENV_RE.search(work, pos)
            if not me:
                break
            name, star = me.group(1), me.group(2)
            end = _env_end(work, name, star, me.end())
            inner = work[me.end():end - len("\\end{" + name + star + "}")]
            if name in _MATH_ENVS:
                doc.equations += _numbered_equations(inner, name, star)
                work = _blank(work, me.start(), end)
            elif name == "figure":
                doc.figures += 1
                work = _blank(work, me.start(), end)
            elif name == "table":
                doc.tables += 1
                work = _blank(work, me.start(), end)
            elif name == "abstract":
                doc.abstract = tex_to_plain(inner, cites)
                doc.abstract_file, doc.abstract_line = file, _line_of(raw, me.start())
                work = _blank(work, me.start(), end)
            elif name in ("itemize", "enumerate", "description"):
                entries: list[tuple[int, str]] = []
                starts = [m.start() for m in re.finditer(r"\\item\b(\[[^\]]*\])?", inner)]
                for k, s in enumerate(starts):
                    e = starts[k + 1] if k + 1 < len(starts) else len(inner)
                    chunk = re.sub(r"^\\item\b(\[[^\]]*\])?", "", inner[s:e])
                    entries.append((me.end() + s, chunk))
                items.append((me.start(), end, entries))
                work = _blank(work, me.start(), end)
            else:                                   # IEEEkeywords / 简介 / thebibliography
                work = _blank(work, me.start(), end)
            pos = me.start() + 1
        # 显示数学 \[ … \]
        for mm in list(re.finditer(r"\\\[(.*?)\\\]", work, flags=re.S)):
            work = _blank(work, mm.start(), mm.end())

        # —— 节标题与段落（按 offset 顺序把段落与列表条目排进节）——
        events: list[tuple[int, str, object]] = []
        for ms in _SECTION_RE.finditer(work):
            end = _group_end(work, ms.end())
            title = tex_to_plain(work[ms.end() + 1:end - 1])
            events.append((ms.start(), ms.group(1), (title, end)))
        for s, e, entries in items:
            events.append((s, "list", entries))
        events.sort(key=lambda ev: ev[0])

        def flush_text(a: int, b: int) -> None:
            nonlocal current
            chunk = work[a:b]
            off = a
            for piece in _PAR_SPLIT_RE.split(chunk):
                idx = chunk.find(piece, off - a) if piece else -1
                start = a + idx if idx >= 0 else off
                off = start + len(piece)
                plain = tex_to_plain(piece, cites)
                if not plain or len(re.findall(r"[A-Za-z]", plain)) < 3:
                    continue
                if current is None:
                    current = Section(title="", role="body", file=file, line=_line_of(raw, start))
                    doc.sections.append(current)
                lead = len(piece) - len(piece.lstrip())
                current.paragraphs.append(Paragraph(text=plain, kind="body", file=file,
                                                    line=_line_of(raw, start + lead)))

        cursor = 0
        for off, what, payload in events:
            if what == "list":
                flush_text(cursor, off)
                for ioff, chunk in payload:        # type: ignore[union-attr]
                    plain = tex_to_plain(chunk, cites)
                    if not plain:
                        continue
                    if current is None:
                        current = Section(title="", role="body", file=file, line=_line_of(raw, ioff))
                        doc.sections.append(current)
                    current.paragraphs.append(Paragraph(text=plain, kind="item", file=file,
                                                        line=_line_of(raw, ioff)))
                cursor = off                       # 列表体已被抹成空格：从列表起点续读即可
                continue
            title, end = payload                   # type: ignore[misc]
            flush_text(cursor, off)
            if what == "section":
                clean = re.sub(r"^\s*[IVXLC]+\.\s*", "", title).strip()
                current = Section(title=clean, role=section_role(clean), file=file, line=_line_of(raw, off))
                doc.sections.append(current)
            cursor = end
        flush_text(cursor, len(work))
    return doc


def read_flat_tex(path: Path, *, rel: str, year: int | None = None) -> Document:
    text = path.read_text(encoding="utf-8")
    doc = read_tex_parts([(rel, text)], kind="flat", source=rel, year=year)
    return doc


def _bib_entry_text(entry) -> str:
    from tex_kit import bib as B

    authors = B.latex_to_text(entry.get("author"))
    title = B.entry_title(entry)
    container = B.latex_to_text(B.container_of(entry) or "")
    year = entry.get("year") or entry.get("date")
    return ", ".join(x for x in (authors, f"\u201c{title}\u201d" if title else "", container, year) if x) + "."


def read_sections_tex(files: Iterable[tuple[str, Path]], *, bib_path: Path | None, bib_rel: str = "",
                      year: int | None = None) -> Document:
    """`paper/sections/*.tex`（已按顺序）+ `refs.bib` → `Document`。摘要节（文件名 `abstract`）整体当摘要。"""
    cites = CiteNumbering()
    parts: list[tuple[str, str]] = []
    for rel, path in files:
        text = path.read_text(encoding="utf-8")
        if Path(rel).stem == "abstract" and "\\begin{abstract}" not in text:
            text = "\\begin{abstract}" + text + "\\end{abstract}"
        parts.append((rel, text))
    source = ", ".join(r for r, _ in parts) or "paper/sections"
    doc = read_tex_parts(parts, kind="sections", source=source, cites=cites, year=year)
    if bib_path is not None and bib_path.is_file():
        from tex_kit import bib as B

        bf = B.read_bib(bib_path)
        by_key = bf.by_key
        missing = []
        for key, _n in sorted(cites.numbers.items(), key=lambda kv: kv[1]):
            e = by_key.get(key)
            if e is None:
                missing.append(key)
                continue
            doc.references.append(_bib_entry_text(e))
        uncited = len([k for k in by_key if k not in cites.numbers])
        if missing:
            doc.notes.append(f"{len(missing)} 个 \\cite 键不在 {bib_rel or bib_path.name}：{', '.join(missing)}")
        if uncited:
            doc.notes.append(f"{bib_rel or bib_path.name} 里有 {uncited} 条未被引用（不计入参考文献数）")
    else:
        doc.notes.append("没有 refs.bib：参考文献数按 0 计")
    return doc
