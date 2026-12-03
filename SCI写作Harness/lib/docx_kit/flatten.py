#!/usr/bin/env python3
"""`paper/main.tex` → pandoc 友好的单文件 `build/docx/flat.tex`（W2 · LaTeX→Word，计划 §2-3）。

**只读**：本模块不写盘、不调外部程序（PDF 图的栅格化由 `export_docx.py` 做），`check_docx` 也能调它算期望。

做什么（顺序即实现顺序）：

1. **序言**只认生成模板里的那几样：`\\documentclass`、`\\usepackage`、`\\graphicspath`、
   `\\input{evidence.tex}` / `\\input{method_facts.tex}`、review 水印钩子 `\\AddToHookNext{…}{…}`；
   序言里还有别的（`\\newcommand` 之类）→ 报错清单。flat.tex 用自己的最小序言，水印自然不进 Word。
2. **展开** `\\input{}` / `\\include{}`（相对 `paper/`）；注释正文去掉、只留 `%`（保留 TeX 的「行尾吃空格」语义，
   pandoc 自己认 `%`）；每个 `% @P <id>` 在它后面第一行正文的行首插 `\\label{P_<id>}`——
   pandoc 3.11 实测：段首的 `\\label{}` 在 docx 里生成**段内**书签（`<w:p>` 里的 `w:bookmarkStart`），
   `\\hypertarget{…}{}` 生成的是两段之间的空书签（不在任何段落里），所以选 `\\label`。
   书签名里 `.`、`-` 等非 `[A-Za-z0-9_]` 字符改 `_`；超过 Word 的 40 字符上限时截断并加 8 位摘要；撞名报错。
3. `\\EV[视图]{键}` / `\\EVd{键}` / `\\MF{键}` 换成**最终文字**：值取自
   `evidence_kit.tex.render_tex(台账)` 与 `build_method_facts_tex.render_method_facts_tex(事实表)`
   渲染出的那两份 `.tex` 正文（逐行认宏定义）——与编进 PDF 的 `evidence.tex` / `method_facts.tex` 同一个渲染函数，
   这里不另写格式化。键/视图不存在（含 quarantined）→ 报错清单。
4. `\\cite{a,b}` → `[n]`、`[n], [m]`、`[n]–[m]`，编号取 `build/main.bbl` 的 `\\bibitem` 顺序（`docx_kit.bbl`）；
   `.bbl` 里没有的键 → 报错清单（多半是改了稿没重编）。`\\bibliography{}` 换成由 `.bbl` 转出的编号列表。
5. **编号**按 IEEEtran 口径自己算：节 `I`/`II`，小节 `III-A`，小小节 `III-A1`，式 `(1)`，图 `1`，表 `I`；
   标题前缀写进标题文字（`I. Introduction`）、图题前缀 `Fig. 1.`、表题前缀 `TABLE I.`；
   `\\ref` → `\\hyperref[标签]{III-A}`（Word 里是可点的内部链接），`\\eqref` → `(3)`；
   式号以 `\\qquad (n)` 附在公式末尾（pandoc 的 docx 写出器会把 `\\tag{}` 丢掉，实测）。未定义的标签 → `??`（`check_docx` 拦）。
6. `\\IEEEPARstart{T}{his}` → `\\label{harness-dropcap-N}This\\label{harness-dropcap-N-end}`（首字下沉标记，W3：IEEE 双栏版式据此
   做下沉首字母，单栏导出由 `harness.lua` 去掉）；`figure*`/`table*` 前后各插一个标记段 `\\label{harness-wide-begin-N}` /
   `-end-N`（W3：双栏版式在此切单栏节）；`abstract` → 「**Abstract**—」段，`IEEEkeywords` → 「**Index Terms**—」段
   （段首挂 `\\label{harness-abstract}` / `\\label{harness-indexterms}`，由 `harness.lua` 换成段落样式）；
   其余 IEEE 专有命令转普通文本或去掉（`IEEE_TEXT_COMMANDS`）。
7. `\\includegraphics[…]{x.pdf}` → 同名 `x.png`（在 `\\graphicspath` 里找；只有 PDF 时记为待栅格化，
   由 `export_docx.py` 以 600 dpi 画到 `build/docx/figures/`）；宽度 `\\columnwidth` 折算成 IEEE 栏宽 3.5 in。
8. **未知命令不静默丢**：数学环境之外出现 `KNOWN_COMMANDS` / `KNOWN_ENVIRONMENTS` 以外的命令或环境 → 报错清单
   （`FlattenError.problems`，逐条 `文件:行`）。数学环境里的由 pandoc 判（转不了 → export 报错、docx 里留原文）。
"""
from __future__ import annotations

import hashlib
import json
import re
from bisect import bisect_right
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from core import paths
from evidence_kit.tex import MACRO_RE, render_tex
from tex_kit.parse import EV_RE, MF_RE, mask_comments, math_spans, parse_tex

from . import bbl as B

__all__ = [
    "FlattenError",
    "ParagraphInfo",
    "FigureInfo",
    "FlatResult",
    "COLUMN_WIDTH_IN",
    "TEXT_WIDTH_IN",
    "PAGE_TEXT_WIDTH_IN",
    "KNOWN_COMMANDS",
    "KNOWN_ENVIRONMENTS",
    "bookmark_name",
    "ev_render_map",
    "mf_render_map",
    "plain_value",
    "roman",
    "flatten",
    "SourceScan",
    "scan_sources",
    "source_tex_files",
    "paragraph_infos",
    "load_ev_map",
    "load_mf_map",
    "count_display_math",
    "equation_numbers",
]

#: IEEEtran journal 的栏宽 / 版心宽（252 pt / 516 pt）；Word 单栏页面版心 6.5 in（Letter、1 in 边距）。
COLUMN_WIDTH_IN = 3.5
TEXT_WIDTH_IN = 7.16
PAGE_TEXT_WIDTH_IN = 6.5
#: Word 书签名上限（字符）。
BOOKMARK_MAX = 40

#: flat.tex 里**数学环境之外**允许出现的命令（pandoc 3.11 的 LaTeX 读取器认得、且本模块会产出的）。
KNOWN_COMMANDS: frozenset[str] = frozenset({
    # 结构与引用
    "section", "subsection", "subsubsection", "paragraph", "label", "hyperref", "ref", "eqref", "url", "href",
    "footnote", "caption", "centering", "includegraphics", "item", "begin", "end", "par", "appendix",
    "title", "author", "thanks", "maketitle", "and", "date",
    # 字体与强调
    "textbf", "textit", "emph", "texttt", "textsc", "textrm", "textsf", "textup", "textmd", "textnormal",
    "underline", "textsuperscript", "textsubscript", "mbox", "hbox", "ensuremath",
    "bfseries", "itshape", "rmfamily", "sffamily", "ttfamily", "upshape", "scshape", "mdseries",
    "em", "bf", "it", "rm", "sc", "tt", "sf",
    "tiny", "scriptsize", "footnotesize", "small", "normalsize", "large", "Large", "LARGE", "huge", "Huge",
    # 表格（booktabs 等）
    "toprule", "midrule", "bottomrule", "cmidrule", "addlinespace", "hline", "cline", "multicolumn", "tabularnewline",
    # 间距与断行
    "noindent", "indent", "newline", "linebreak", "nolinebreak", "pagebreak", "newpage", "clearpage",
    "smallskip", "medskip", "bigskip", "vspace", "hspace", "vfill", "hfill", "quad", "qquad", "relax", "protect",
    "phantomsection", "hypertarget", "nobreak", "allowbreak",
    # 符号与重音
    "ldots", "dots", "textendash", "textemdash", "textquoteleft", "textquoteright", "textquotedblleft",
    "textquotedblright", "S", "P", "copyright", "ss", "ae", "AE", "oe", "OE", "o", "O", "i", "j", "l", "L",
    "aa", "AA", "textbackslash", "textasciitilde", "textasciicircum", "textbar", "textless", "textgreater",
    "textdegree", "textperiodcentered", "textbullet", "LaTeX", "TeX",
    "u", "v", "H", "t", "c", "d", "b", "r", "k",
})

#: 数学环境之外允许的 `\\begin{…}` 环境名（数学环境本身不在此列：它们整段由 pandoc/texmath 判）。
KNOWN_ENVIRONMENTS: frozenset[str] = frozenset({
    "document", "itemize", "enumerate", "description", "figure", "figure*", "table", "table*",
    "tabular", "tabular*", "center", "flushleft", "flushright", "quote", "quotation", "verbatim", "minipage",
})

#: 单字符控制符（`\\%`、`\\&`、`\\\\`、`\\,`、重音 `\\'` …）一律放行。
_SYMBOL_CONTROLS = set("%&_#${}~^'`\"=.,;:!-/ \\@|<>[]()*+\n\t")

#: IEEE 专有命令 → 普通文本（参数个数, 输出模板；`{0}`/`{1}` 是参数）。
IEEE_TEXT_COMMANDS: dict[str, tuple[int, str]] = {
    "IEEEPARstart": (2, "{0}{1}"),
    "IEEEmembership": (1, "{0}"),
    "IEEEauthorblockN": (1, "{0}"),
    "IEEEauthorblockA": (1, "{0}"),
    "IEEEraisesectionheading": (1, "{0}"),
    "IEEEcompsocitemizethanks": (1, "{0}"),
    "IEEEspecialpapernotice": (1, "{0}"),
    "IEEEtriggeratref": (1, ""),
    "IEEEtriggercmd": (1, ""),
    "markboth": (2, ""),
    "IEEEpeerreviewmaketitle": (0, ""),
    "IEEEdisplaynontitleabstractindextext": (0, ""),
    "IEEEoverridecommandlockouts": (0, ""),
    "IEEEQED": (0, "\u220e"),
    "IEEEQEDhere": (0, "\u220e"),
}

_MATH_NUMBERED_SINGLE = ("equation", "multline")
_MATH_NUMBERED_ROWS = ("align", "gather", "eqnarray", "alignat", "flalign")


class FlattenError(ValueError):
    """展平失败。`problems` 是逐条 `文件:行: 说明` 的清单（不静默丢）。"""

    def __init__(self, problems: list[str]) -> None:
        self.problems = list(problems)
        head = f"展平 paper/main.tex 失败（{len(self.problems)} 处）：\n  "
        super().__init__(head + "\n  ".join(self.problems))


@dataclass
class ParagraphInfo:
    """一个 `% @P` 段在 Word 里的对应：书签名、来源位置、该段渲染出的 `\\EV`/`\\MF` 值。"""

    paragraph_id: str
    bookmark: str
    file: str
    line: int
    values: list[dict[str, str]] = field(default_factory=list)


@dataclass
class FigureInfo:
    target: str          # `\includegraphics{…}` 里写的
    png_name: str        # flat.tex 里写的文件名（pandoc 按 --resource-path 找）
    source: str          # 项目相对路径：用到的 PNG，或待栅格化的 PDF
    rasterize: bool      # True = 只有 PDF，export 要画 PNG
    file: str
    line: int


@dataclass
class FlatResult:
    text: str
    files: list[str]
    paragraphs: list[ParagraphInfo]
    figures: list[FigureInfo]
    display_equations: int
    citations: dict[str, int]
    references: list[B.BblEntry]
    labels: dict[str, str]
    warnings: list[str]
    figure_dirs: list[str]
    equation_numbers: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "files": self.files,
            "paragraphs": [asdict(p) for p in self.paragraphs],
            "figures": [asdict(f) for f in self.figures],
            "display_equations": self.display_equations,
            "citations": self.citations,
            "references": [{"key": e.key, "number": e.number} for e in self.references],
            "labels": self.labels,
            "warnings": self.warnings,
            "figure_dirs": self.figure_dirs,
            "equation_numbers": self.equation_numbers,
        }


# ——————————————————————————— 小工具 ———————————————————————————

def roman(n: int) -> str:
    vals = ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
            (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))
    out = []
    for v, s in vals:
        while n >= v:
            out.append(s)
            n -= v
    return "".join(out)


def _letter(n: int) -> str:
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(ord("A") + r) + s
    return s


def bookmark_name(paragraph_id: str) -> str:
    """`% @P exp.p1` → `P_exp_p1`（Word 书签名只许字母数字下划线、≤ 40 字符）。"""
    safe = "P_" + re.sub(r"[^A-Za-z0-9_]", "_", paragraph_id)
    if len(safe) > BOOKMARK_MAX:
        digest = hashlib.sha1(paragraph_id.encode("utf-8")).hexdigest()[:8]
        safe = safe[: BOOKMARK_MAX - 9] + "_" + digest
    return safe


def plain_value(tex_body: str) -> str:
    """宏正文（`+0.392~points`、`2.1\\%`）→ Word 里显示的文字（`~` 是不断行空格）。"""
    t = tex_body.replace("\\%", "%").replace("\\,", "\u2009").replace("~", "\u00a0")
    t = t.replace("\\&", "&").replace("\\_", "_").replace("$", "")
    return t


def ev_render_map(ledger_doc: dict[str, Any]) -> dict[tuple[str, str], str]:
    """`render_tex(台账)` 渲染出的全部 `(键, 视图) → 宏正文`（与 `paper/evidence.tex` 同一个渲染函数）。"""
    text, _ = render_tex(ledger_doc)
    out: dict[tuple[str, str], str] = {}
    for line in text.split("\n"):
        m = MACRO_RE.match(line.strip())
        if m:
            out[(m["key"], m["view"])] = m["body"]
    return out


_MFDEF_RE = re.compile(r"^\\MFdef\{(?P<key>[^{}]*)\}\{(?P<value>.*)\}$")


def mf_render_map(doc: dict[str, Any], raw: bytes) -> dict[str, str]:
    """`render_method_facts_tex(事实表)` 渲染出的全部 `fact_id → 值`（与 `paper/method_facts.tex` 同一个渲染函数）。"""
    from scripts.build_method_facts_tex import render_method_facts_tex

    out: dict[str, str] = {}
    for line in render_method_facts_tex(doc, raw).split("\n"):
        m = _MFDEF_RE.match(line.strip())
        if m:
            out[m["key"]] = m["value"]
    return out


def _group_end(text: str, i: int, open_ch: str = "{", close_ch: str = "}") -> int:
    """`text[i] == open_ch` → 配对收尾符之后的下标；不配对 → -1。"""
    depth = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return -1


def _skip_ws(text: str, i: int) -> int:
    while i < len(text) and text[i] in " \t\r\n":
        i += 1
    return i


def _args(text: str, i: int, n: int) -> tuple[list[str], int] | None:
    """从 `i` 起读 `n` 个花括号参数（参数之间可有空白）。读不齐 → None。"""
    out: list[str] = []
    j = i
    for _ in range(n):
        j = _skip_ws(text, j)
        if j >= len(text) or text[j] != "{":
            return None
        e = _group_end(text, j)
        if e < 0:
            return None
        out.append(text[j + 1:e - 1])
        j = e
    return out, j


# ——————————————————————————— 序言 ———————————————————————————

_PREAMBLE_KNOWN: tuple[re.Pattern[str], ...] = (
    re.compile(r"\\documentclass\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}"),
    re.compile(r"\\usepackage\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}"),
    re.compile(r"\\graphicspath\s*\{(?:\s*\{[^{}]*\})*\s*\}"),
    re.compile(r"\\input\s*\{\s*(?:evidence|method_facts)(?:\.tex)?\s*\}"),
)
_GRAPHICSPATH_RE = re.compile(r"\\graphicspath\s*\{((?:\s*\{[^{}]*\})*)\s*\}")


def _strip_hook(text: str) -> str:
    """去掉 `\\AddToHookNext{…}{…}` / `\\AddToHook{…}{…}`（review 水印；花括号按嵌套配对）。"""
    out = []
    i = 0
    rx = re.compile(r"\\AddToHook(?:Next)?\b")
    while True:
        m = rx.search(text, i)
        if not m:
            out.append(text[i:])
            break
        got = _args(text, m.end(), 2)
        if got is None:
            out.append(text[i:])
            break
        out.append(text[i:m.start()])
        i = got[1]
    return "".join(out)


def _preamble(pre: str) -> tuple[list[str], list[str]]:
    """→ `(graphicspath 目录（相对 paper/）, 序言里认不得的内容)`。"""
    masked, _ = mask_comments(pre)
    dirs: list[str] = []
    for m in _GRAPHICSPATH_RE.finditer(masked):
        dirs.extend(d.strip() for d in re.findall(r"\{([^{}]*)\}", m.group(1)) if d.strip())
    rest = _strip_hook(masked)
    for rx in _PREAMBLE_KNOWN:
        rest = rx.sub(" ", rest)
    leftovers = [ln.strip() for ln in rest.split("\n") if ln.strip()]
    return dirs, leftovers


# ——————————————————————————— 展开 \input 与注释 ———————————————————————————

_INPUT_RE = re.compile(r"\\(?:input|include)\s*\{([^{}]*)\}")


class _Expander:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.paper = paths.project_paths(root)["paper"]
        self.lines: list[tuple[str, str, int]] = []   # (文本, 项目相对文件, 行号)
        self.files: list[str] = []
        self.problems: list[str] = []
        self.warnings: list[str] = []
        self.pending: tuple[str, str, int] | None = None   # (段 id, 文件, 行)
        self.paragraph_order: list[tuple[str, str, int]] = []
        self.bookmarks: dict[str, str] = {}
        self._stack: list[str] = []

    def rel(self, p: Path) -> str:
        try:
            return p.resolve().relative_to(self.root.resolve()).as_posix()
        except ValueError:
            return str(p)

    def resolve_input(self, name: str) -> Path:
        name = name.strip()
        p = self.paper / name
        if p.suffix != ".tex":
            p = p.with_name(p.name + ".tex")
        return p

    def emit(self, text: str, file: str, line: int) -> None:
        if self.pending is not None and text.strip() and text.strip() != "%":
            pid, _, _ = self.pending
            k = len(text) - len(text.lstrip())
            text = text[:k] + f"\\label{{{self.bookmarks[pid]}}}" + text[k:]
            self.pending = None
        self.lines.append((text, file, line))

    def expand_text(self, text: str, file: str, *, first_line: int = 1) -> None:
        parsed = parse_tex(text, file=file)
        markers = {m.line: m for m in parsed.markers if m.kind == "P"}
        masked, comments = mask_comments(text)
        comment_at = dict(comments)
        src_lines = text.split("\n")
        for idx, _ in enumerate(masked.split("\n")):
            lineno = idx + 1
            line = src_lines[idx]
            if lineno in comment_at:
                body = comment_at[lineno]
                code = line[: len(line) - len(body) - 1] + "%"
            else:
                code = line
            m = markers.get(lineno)
            if m is not None:
                if self.pending is not None:
                    self.warnings.append(
                        f"{file}:{self.pending[2]}: 段 {self.pending[0]} 的 % @P 后面没有正文就到了下一个 % @P（空段，书签挂到下一段）"
                    )
                pid = m.id
                bm = bookmark_name(pid)
                clash = [k for k, v in self.bookmarks.items() if v == bm and k != pid]
                if clash:
                    self.problems.append(f"{file}:{lineno}: 段 id {pid!r} 与 {clash[0]!r} 的书签名同为 {bm}（非字母数字字符都会变 _）")
                if pid in self.bookmarks:
                    self.problems.append(f"{file}:{lineno}: 段 id {pid!r} 重复")
                self.bookmarks[pid] = bm
                self.paragraph_order.append((pid, file, lineno))
                self.pending = (pid, file, lineno)
            self._emit_code(code, file, lineno + first_line - 1)
        if self.pending is not None and self.pending[1] == file:
            self.warnings.append(f"{file}:{self.pending[2]}: 段 {self.pending[0]} 的 % @P 之后到文件末尾都没有正文")

    def _emit_code(self, code: str, file: str, lineno: int) -> None:
        masked_code = code[:-1] if code.endswith("%") and not code.endswith("\\%") else code
        m = _INPUT_RE.search(masked_code)
        if not m:
            self.emit(code, file, lineno)
            return
        before, after = code[:m.start()], code[m.end():]
        if before.strip():
            self.emit(before, file, lineno)
        self.expand_file(self.resolve_input(m.group(1)), from_file=file, from_line=lineno)
        if after.strip():
            self._emit_code(after, file, lineno)

    def expand_file(self, path: Path, *, from_file: str = "", from_line: int = 0) -> None:
        rel = self.rel(path)
        if not path.is_file():
            self.problems.append(f"{from_file}:{from_line}: \\input 的文件不存在：{rel}")
            return
        if rel in self._stack:
            self.problems.append(f"{from_file}:{from_line}: \\input 循环：{' → '.join(self._stack + [rel])}")
            return
        self._stack.append(rel)
        if rel not in self.files:
            self.files.append(rel)
        self.expand_text(path.read_text(encoding="utf-8"), rel)
        self._stack.pop()


# ——————————————————————————— 主流程 ———————————————————————————

class _Body:
    """展开后的正文 + 行映射（所有变换都**不增删换行**，行号一直有效）。"""

    def __init__(self, lines: list[tuple[str, str, int]]) -> None:
        self.text = "\n".join(t for t, _, _ in lines)
        self.where = [(f, ln) for _, f, ln in lines]
        self.starts = [0]
        for i, ch in enumerate(self.text):
            if ch == "\n":
                self.starts.append(i + 1)

    def loc(self, offset: int) -> str:
        idx = max(bisect_right(self.starts, offset) - 1, 0)
        if idx < len(self.where):
            f, ln = self.where[idx]
            return f"{f}:{ln}"
        return "paper/main.tex:0"

    def set(self, text: str) -> None:
        if text.count("\n") != self.text.count("\n"):
            raise AssertionError("flatten 内部错误：变换改变了行数")
        self.text = text
        self.starts = [0] + [i + 1 for i, ch in enumerate(text) if ch == "\n"]


def _apply_edits(text: str, edits: list[tuple[int, int, str]]) -> str:
    for start, end, rep in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
        text = text[:start] + rep + text[end:]
    return text


def _replace_values(body: _Body, ev: dict[tuple[str, str], str], mf: dict[str, str],
                    problems: list[str]) -> None:
    def ev_sub(m: re.Match[str]) -> str:
        macro, view, key = m.group(1), m.group(2), m.group(3).strip()
        v = "delta" if macro == "EVd" else ((view or "").strip() or "default")
        got = ev.get((key, v))
        if got is None:
            problems.append(f"{body.loc(m.start())}: {m.group(0)} 在台账渲染结果里没有（键不存在、quarantined 或视图不允许）")
            return m.group(0)
        return got

    def mf_sub(m: re.Match[str]) -> str:
        key = m.group(1).strip()
        got = mf.get(key)
        if got is None:
            problems.append(f"{body.loc(m.start())}: {m.group(0)} 在方法事实表渲染结果里没有（键不存在或值不是数）")
            return m.group(0)
        return got

    body.set(MF_RE.sub(mf_sub, EV_RE.sub(ev_sub, body.text)))


def _replace_ieee(body: _Body) -> None:
    text = body.text
    dropcaps = 0
    for name, (nargs, tpl) in IEEE_TEXT_COMMANDS.items():
        rx = re.compile(r"\\" + name + r"(?![A-Za-z])")
        out: list[str] = []
        i = 0
        while True:
            m = rx.search(text, i)
            if not m:
                out.append(text[i:])
                break
            got = _args(text, m.end(), nargs) if nargs else ([], m.end())
            if got is None:
                out.append(text[i:m.end()])
                i = m.end()
                continue
            args, end = got
            seg = text[m.start():end]
            rep = tpl.format(*args)
            if name == "IEEEPARstart":
                # 首字下沉标记：IEEE 双栏版式（ieee_layout）据此做下沉两行的首字母；单栏由 harness.lua 去掉
                dropcaps += 1
                rep = f"\\label{{harness-dropcap-{dropcaps}}}{rep}\\label{{harness-dropcap-{dropcaps}-end}}"
            rep += "\n" * (seg.count("\n") - rep.count("\n")) if seg.count("\n") > rep.count("\n") else ""
            out.append(text[i:m.start()] + rep)
            i = end
        text = "".join(out)
    body.set(text)


_WIDE_BEGIN_RE = re.compile(r"\\begin\s*\{(figure|table)\*\}")
_WIDE_END_RE = re.compile(r"\\end\s*\{(figure|table)\*\}")


def _mark_wide_floats(body: _Body) -> int:
    """`figure*` / `table*` 前后各插一个独立段 `\\label{harness-wide-begin-N}` / `-end-N`（不增删换行）。

    IEEE 双栏版式（`ieee_layout`）在这两个标记段上挂连续分节符，把跨栏图表切成单栏节；单栏导出由 `harness.lua` 去掉。
    """
    n = 0

    def begin(m: re.Match[str]) -> str:
        nonlocal n
        n += 1
        # pandoc 3.11 的 LaTeX 读取器不认 table*（原样成了原始 TeX）：星号版的「跨栏」信息已由标记承载，这里换成 table
        env = "\\begin{table}" if m.group(1) == "table" else m.group(0)
        return f"\\par\\label{{harness-wide-begin-{n}}}\\par {env}"

    text = _WIDE_BEGIN_RE.sub(begin, body.text)
    k = 0

    def end(m: re.Match[str]) -> str:
        nonlocal k
        k += 1
        env = "\\end{table}" if m.group(1) == "table" else m.group(0)
        return f"{env}\\par\\label{{harness-wide-end-{k}}}\\par "

    body.set(_WIDE_END_RE.sub(end, text))
    return n


_ACCENT_DOTLESS_RE = re.compile(r"(\\['`^\"~=.uvH])\s*(?:\{\s*\\([ij])\s*\}|\\([ij])(?![A-Za-z])\s?)")


def _normalize_accents(body: _Body) -> None:
    """`\\'{\\i}` → `\\'{i}`：pandoc 把带重音的无点 i 转成「ı + 组合重音符」，Word 里搜不到 `í`（实测）。"""
    body.set(_ACCENT_DOTLESS_RE.sub(lambda m: f"{m.group(1)}{{{m.group(2) or m.group(3)}}}", body.text))


_CITE_RE = re.compile(r"\\cite(?:p)?\*?\s*(?:\[([^\]]*)\])?\s*\{([^{}]*)\}")


def _replace_cites(body: _Body, numbers: dict[str, int], problems: list[str], used: dict[str, int]) -> None:
    def sub(m: re.Match[str]) -> str:
        note = (m.group(1) or "").strip() or None
        keys = [k.strip() for k in m.group(2).split(",") if k.strip()]
        missing = [k for k in keys if k not in numbers]
        if missing:
            problems.append(
                f"{body.loc(m.start())}: \\cite 的键 {', '.join(missing)} 不在 build/main.bbl 里"
                f"（改了稿没重编？先跑 compile_paper.py）"
            )
            return m.group(0)
        for k in keys:
            used[k] = numbers[k]
        return B.format_cite([numbers[k] for k in keys], note)

    body.set(_CITE_RE.sub(sub, body.text))


def _replace_front(body: _Body) -> None:
    t = body.text
    t = re.sub(
        r"\\begin\s*\{abstract\}((?:\s|%)*)((?:\\label\{[^{}]*\}\s*)*)",
        lambda m: m.group(1) + m.group(2) + r"\label{harness-abstract}\textbf{\textit{Abstract}}---",
        t,
    )
    t = re.sub(r"\\end\s*\{abstract\}", r"\\par ", t)
    t = re.sub(
        r"\\begin\s*\{IEEEkeywords\}((?:\s|%)*)",
        lambda m: r"\par\label{harness-indexterms}\textbf{\textit{Index Terms}}---%" + m.group(1),
        t,
    )
    t = re.sub(r"\\end\s*\{IEEEkeywords\}", r"\\par ", t)
    t = re.sub(r"\\bibliographystyle\s*\{[^{}]*\}", "", t)
    body.set(t)


# —— 编号 ——

_NUMBER_EVENT_RE = re.compile(
    r"\\(?P<sec>section|subsection|subsubsection)(?P<secstar>\*?)\s*(?:\[[^\]]*\])?\s*\{"
    r"|\\(?P<appendix>appendix)(?![A-Za-z])"
    r"|\\begin\s*\{(?P<benv>[A-Za-z]+\*?)\}"
    r"|\\end\s*\{(?P<eenv>[A-Za-z]+\*?)\}"
    r"|\\label\s*\{(?P<label>[^{}]*)\}"
    r"|\\caption\s*(?:\[[^\]]*\])?\s*\{"
    r"|(?P<nonum>\\(?:nonumber|notag)(?![A-Za-z]))"
    r"|(?P<row>\\\\)"
)


def _number(body: _Body, warnings: list[str],
            numbers: list[str] | None = None) -> dict[str, tuple[str, str | None]]:
    """一遍扫：算节/式/图/表号，写标题与图表题前缀、式号，删数学环境里的 `\\label`；返回 `标签 → (类, 号)`。

    `numbers`：给了就按文档顺序追加每个陈列式号（`"(1)"`…；W3 的 check_docx 拿它核 Word 原生编号）。
    """
    text = body.text
    if numbers is None:
        numbers = []
    edits: list[tuple[int, int, str]] = []
    labels: dict[str, tuple[str, str | None]] = {}
    sec = sub = subsub = 0
    appendix = False
    eq = fig = tab = 0
    current: tuple[str, str | None] = ("section", None)
    stack: list[dict[str, Any]] = []

    def math_env() -> dict[str, Any] | None:
        for fr in reversed(stack):
            if fr["math"]:
                return fr
        return None

    def close_row(fr: dict[str, Any], end_pos: int) -> None:
        nonlocal eq
        content = text[fr["row_start"]:end_pos]
        content = re.sub(r"\\label\s*\{[^{}]*\}|\\(?:nonumber|notag)(?![A-Za-z])", "", content)
        if fr["row_nonumber"] or not content.strip():
            eq -= 1
        else:
            edits.append((end_pos, end_pos, f" \\qquad ({eq})"))
            numbers.append(f"({eq})")

    for m in _NUMBER_EVENT_RE.finditer(text):
        if m.group("sec"):
            if math_env():
                continue
            if m.group("secstar"):
                current = ("section", None)
                continue
            kind = m.group("sec")
            if kind == "section":
                sec += 1
                sub = subsub = 0
                num = _letter(sec) if appendix else roman(sec)
                prefix = f"Appendix~{num}: " if appendix else f"{num}.~"
            elif kind == "subsection":
                sub += 1
                subsub = 0
                num = f"{_letter(sec) if appendix else roman(sec)}-{_letter(sub)}"
                prefix = f"{_letter(sub)}.~"
            else:
                subsub += 1
                num = f"{_letter(sec) if appendix else roman(sec)}-{_letter(sub)}{subsub}"
                prefix = f"{subsub})~"
            edits.append((m.end(), m.end(), prefix))
            current = ("section", num)
        elif m.group("appendix"):
            appendix = True
            sec = 0
        elif m.group("benv"):
            env = m.group("benv")
            base = env.rstrip("*")
            starred = env.endswith("*")
            fr: dict[str, Any] = {"env": env, "math": False, "prev": current}
            if base in _MATH_NUMBERED_SINGLE or base in _MATH_NUMBERED_ROWS or base in (
                    "displaymath", "math", "eqnarray"):
                if math_env():
                    stack.append({"env": env, "math": False, "prev": current, "inner": True})
                    continue
                fr["math"] = True
                fr["rows"] = base in _MATH_NUMBERED_ROWS
                fr["numbered"] = not starred and (base in _MATH_NUMBERED_SINGLE or base in _MATH_NUMBERED_ROWS)
                fr["row_start"] = m.end()
                fr["row_nonumber"] = False
                if fr["numbered"]:
                    eq += 1
                    current = ("equation", str(eq))
            elif base == "figure":
                fig += 1
                fr["caption"] = f"Fig.~{fig}.~"
                current = ("figure", str(fig))
            elif base == "table":
                tab += 1
                fr["caption"] = f"TABLE~{roman(tab)}.~"
                current = ("table", roman(tab))
            stack.append(fr)
        elif m.group("eenv"):
            env = m.group("eenv")
            idx = next((k for k in range(len(stack) - 1, -1, -1) if stack[k]["env"] == env), None)
            if idx is None:
                continue
            fr = stack[idx]
            del stack[idx:]
            if fr.get("math") and fr.get("numbered"):
                if fr["rows"]:
                    close_row(fr, m.start())
                elif fr["row_nonumber"]:
                    eq -= 1
                else:
                    edits.append((m.start(), m.start(), f" \\qquad ({eq})"))
                    numbers.append(f"({eq})")
            current = fr["prev"]
        elif m.group("label") is not None:
            name = m.group("label").strip()
            fr = math_env()
            if fr is not None:
                edits.append((m.start(), m.end(), ""))   # 数学里的 \label 删掉（空行留在公式里 texmath 照认，实测）
            if name.startswith("P_") or name.startswith("harness-"):
                continue
            if name in labels:
                warnings.append(f"{body.loc(m.start())}: 标签 {name} 重复定义")
            labels[name] = current
        elif m.group(0).startswith("\\caption"):
            fr = next((f for f in reversed(stack) if "caption" in f), None)
            if fr is not None:
                edits.append((m.end(), m.end(), fr["caption"]))
        elif m.group("nonum"):
            fr = math_env()
            if fr is not None:
                fr["row_nonumber"] = True
                edits.append((m.start(), m.end(), ""))
        elif m.group("row"):
            # 只认直接属于 align/gather 的换行；嵌在 cases/aligned 里的 `\\` 不是新的一行式子
            fr = stack[-1] if stack and stack[-1].get("math") else None
            if fr is not None and fr.get("numbered") and fr["rows"]:
                close_row(fr, m.start())
                eq += 1
                current = ("equation", str(eq))
                fr["row_start"] = m.end()
                fr["row_nonumber"] = False
    body.set(_apply_edits(text, edits))
    return labels


_REF_RE = re.compile(r"\\(?P<cmd>ref|eqref|autoref|pageref|cref|Cref)\s*\{(?P<name>[^{}]*)\}")
_AUTOREF_PREFIX = {"section": "Section~", "figure": "Fig.~", "table": "Table~", "equation": "Eq.~"}


def _replace_refs(body: _Body, labels: dict[str, tuple[str, str | None]], warnings: list[str]) -> None:
    def sub(m: re.Match[str]) -> str:
        cmd, name = m.group("cmd"), m.group("name").strip()
        got = labels.get(name)
        if got is None or got[1] is None or cmd == "pageref":
            warnings.append(f"{body.loc(m.start())}: \\{cmd}{{{name}}} 无法解析（标签未定义或无编号）→ ??")
            return "??"
        kind, num = got
        if cmd == "eqref":
            return f"({num})"
        pre = _AUTOREF_PREFIX.get(kind, "") if cmd in ("autoref", "cref", "Cref") else ""
        if kind == "equation":
            return f"{pre}({num})" if pre else num
        return f"{pre}\\hyperref[{name}]{{{num}}}"

    body.set(_REF_RE.sub(sub, body.text))


# —— 图 ——

_GRAPHICS_RE = re.compile(r"\\includegraphics\s*(?:\[(?P<opts>[^\]]*)\])?\s*\{(?P<target>[^{}]*)\}")
_LEN_RE = re.compile(r"^\s*(?P<k>[0-9.]*)\s*\\(?P<unit>columnwidth|linewidth|textwidth|hsize)\s*$")


def _length_in(value: str, in_star: bool) -> str | None:
    m = _LEN_RE.match(value)
    if not m:
        v = value.strip()
        return v if re.match(r"^[0-9.]+\s*(?:in|cm|mm|pt|bp)$", v) else None
    k = float(m["k"]) if m["k"] else 1.0
    unit = m["unit"]
    base = TEXT_WIDTH_IN if unit == "textwidth" or (unit in ("linewidth", "hsize") and in_star) else COLUMN_WIDTH_IN
    return f"{min(k * base, PAGE_TEXT_WIDTH_IN):.2f}in"


def _replace_graphics(body: _Body, root: Path, fig_dirs: list[Path], problems: list[str],
                      warnings: list[str]) -> list[FigureInfo]:
    figures: list[FigureInfo] = []
    text = body.text
    star_spans = [(m.start(), m.end()) for m in re.finditer(r"\\begin\{figure\*\}.*?\\end\{figure\*\}", text, re.S)]

    def sub(m: re.Match[str]) -> str:
        target = m.group("target").strip()
        stem = Path(target).name
        if Path(stem).suffix.lower() in (".pdf", ".png", ".eps", ".jpg", ".jpeg"):
            stem = Path(stem).stem
        chosen: FigureInfo | None = None
        loc = body.loc(m.start())
        f, ln = loc.rsplit(":", 1)
        for d in fig_dirs:
            base = (d / target).parent if "/" in target else d
            for ext, raster in ((".png", False), (".jpg", False), (".jpeg", False), (".pdf", True)):
                p = base / f"{stem}{ext}"
                if p.is_file():
                    rel = p.resolve().relative_to(root.resolve()).as_posix()
                    chosen = FigureInfo(target=target, png_name=f"{stem}.png" if raster else p.name,
                                        source=rel, rasterize=raster, file=f, line=int(ln))
                    break
            if chosen:
                break
        if chosen is None:
            problems.append(f"{loc}: \\includegraphics{{{target}}} 找不到 PNG/PDF（查过 {', '.join(str(d) for d in fig_dirs)}）")
            return m.group(0)
        figures.append(chosen)
        in_star = any(a <= m.start() < b for a, b in star_spans)
        opts = []
        for part in (m.group("opts") or "").split(","):
            if "=" not in part:
                continue
            k, v = (s.strip() for s in part.split("=", 1))
            if k in ("width", "height"):
                val = _length_in(v, in_star)
                if val:
                    opts.append(f"{k}={val}")
                else:
                    warnings.append(f"{loc}: \\includegraphics 的 {k}={v} 折算不了，Word 里按图片原始尺寸")
        opt = f"[{','.join(opts)}]" if opts else ""
        return f"\\includegraphics{opt}{{{chosen.png_name}}}"

    body.set(_GRAPHICS_RE.sub(sub, text))
    return figures


# —— 未知命令 ——

_CS_RE = re.compile(r"\\(?:(?P<name>[A-Za-z]+)|(?P<sym>.))", re.S)
_ENV_ARG_RE = re.compile(r"\s*\{(?P<env>[^{}]*)\}")


def _scan_unknown(body: _Body) -> list[str]:
    text = body.text
    spans = math_spans(text)
    problems: list[str] = []
    seen: set[tuple[str, str]] = set()
    si = 0
    for m in _CS_RE.finditer(text):
        pos = m.start()
        while si < len(spans) and spans[si][1] <= pos:
            si += 1
        if si < len(spans) and spans[si][0] <= pos < spans[si][1]:
            continue
        name = m.group("name")
        if name is None:
            if m.group("sym") in _SYMBOL_CONTROLS:
                continue
            name = m.group("sym")
        elif name in ("begin", "end"):
            e = _ENV_ARG_RE.match(text, m.end())
            env = e["env"].strip() if e else ""
            if env and env not in KNOWN_ENVIRONMENTS:
                key = ("env", env)
                if key not in seen:
                    seen.add(key)
                    problems.append(f"{body.loc(pos)}: 环境 {{{env}}} 不认得（Word 导出不支持；改用标准环境或在 flatten 里登记转换）")
            continue
        if name in KNOWN_COMMANDS:
            continue
        key = ("cmd", name)
        if key not in seen:
            seen.add(key)
            problems.append(f"{body.loc(pos)}: 命令 \\{name} 不认得（自定义命令不静默丢：在 flatten 里登记转换，或改写正文）")
    return problems


def count_display_math(text: str) -> int:
    """（已去注释的）正文里的**陈列公式**个数：`\\[…\\]`、`$$…$$`、`\\begin{equation|align|…}`。"""
    return sum(1 for a, _ in math_spans(text) if text.startswith(("\\[", "$$", "\\begin"), a))


# —— 源扫描（flatten / check_docx / export 记录共用；不需要 .bbl，不做变换）——

@dataclass
class SourceScan:
    """`paper/main.tex` 正文展开后的样子（注释已去、`% @P` 锚点已插），外加序言信息。"""

    files: list[str]
    lines: list[tuple[str, str, int]]
    paragraph_order: list[tuple[str, str, int]]
    bookmarks: dict[str, str]
    figure_dirs: list[Path]
    problems: list[str]
    warnings: list[str]

    @property
    def body(self) -> str:
        return "\n".join(t for t, _, _ in self.lines)

    @property
    def display_equations(self) -> int:
        return count_display_math(self.body)

    @property
    def includegraphics(self) -> int:
        return len(_GRAPHICS_RE.findall(self.body))


def scan_sources(root: Path) -> SourceScan:
    """读 `paper/main.tex`：分出序言与正文、展开 `\\input`、插段落锚点。`main.tex` 坏了 → `FlattenError`。"""
    root = Path(root)
    P = paths.project_paths(root)
    main = P["paper"] / "main.tex"
    if not main.is_file():
        raise FlattenError(["paper/main.tex:0: 不存在（先跑 build_main_tex.py）"])
    text = main.read_text(encoding="utf-8")
    masked, _ = mask_comments(text)
    b = re.search(r"\\begin\s*\{document\}", masked)
    e = re.search(r"\\end\s*\{document\}", masked)
    if not b or not e or e.start() < b.end():
        raise FlattenError(["paper/main.tex:0: 找不到 \\begin{document} … \\end{document}"])
    problems: list[str] = []
    dirs, leftovers = _preamble(text[:b.start()])
    for lo in leftovers:
        problems.append(f"paper/main.tex:0: 序言里有认不得的内容 {lo[:80]!r}（序言只认模板生成的那几行）")
    fig_dirs = [P["paper"].resolve()] + [(P["paper"] / d).resolve() for d in dirs]

    ex = _Expander(root)
    ex.files.append("paper/main.tex")
    ex._stack.append("paper/main.tex")
    ex.expand_text(text[b.end():e.start()], "paper/main.tex", first_line=text.count("\n", 0, b.end()) + 1)
    problems.extend(ex.problems)
    return SourceScan(
        files=ex.files, lines=ex.lines, paragraph_order=ex.paragraph_order, bookmarks=ex.bookmarks,
        figure_dirs=fig_dirs, problems=problems, warnings=ex.warnings,
    )


def source_tex_files(root: Path) -> list[str]:
    """导出的 `.tex` 输入：`main.tex` 正文经 `\\input` 能到的全部 + 序言里的 `evidence.tex` / `method_facts.tex`。"""
    P = paths.project_paths(root)
    try:
        files = list(scan_sources(root).files)
    except FlattenError:
        files = ["paper/main.tex"] if (P["paper"] / "main.tex").is_file() else []
    for name in ("evidence.tex", "method_facts.tex"):
        rel = f"paper/{name}"
        if (P["paper"] / name).is_file() and rel not in files:
            files.append(rel)
    return files


def load_ev_map(root: Path) -> dict[tuple[str, str], str]:
    return ev_render_map(_load_ledger(root))


def load_mf_map(root: Path) -> dict[str, str]:
    return _load_facts(root)


def paragraph_infos(root: Path, scan: SourceScan, ev: dict[tuple[str, str], str],
                    mf: dict[str, str]) -> list[ParagraphInfo]:
    """每个 `% @P` 段的书签名与该段 `\\EV` / `\\MF` 的渲染值（按 `tex_kit.parse` 的分段，展开顺序）。"""
    by_pid = {pid: (f, ln) for pid, f, ln in scan.paragraph_order}
    found: dict[str, ParagraphInfo] = {}
    for rel in scan.files:
        parsed = parse_tex((Path(root) / rel).read_text(encoding="utf-8"), file=rel)
        for para in parsed.paragraphs:
            pid = para.paragraph_id
            if pid is None or pid not in by_pid or pid in found:
                continue
            vals: list[dict[str, str]] = []
            for r in para.ev_refs:
                tex = ev.get((r.key, r.view), "")
                vals.append({"macro": r.macro, "key": r.key, "view": r.view, "tex": tex, "text": plain_value(tex)})
            for r in para.mf_refs:
                tex = mf.get(r.key, "")
                vals.append({"macro": "MF", "key": r.key, "view": "", "tex": tex, "text": plain_value(tex)})
            f, ln = by_pid[pid]
            found[pid] = ParagraphInfo(pid, scan.bookmarks[pid], f, ln, vals)
    return [found[pid] for pid, _, _ in scan.paragraph_order if pid in found]


# —— 入口 ——

def _load_ledger(root: Path) -> dict[str, Any]:
    p = paths.project_paths(root)["evidence"] / "ledger.json"
    if not p.is_file():
        return {"entries": []}
    return json.loads(p.read_text(encoding="utf-8"))


def _load_facts(root: Path) -> dict[str, str]:
    from scripts.build_method_facts_tex import load_facts

    loaded = load_facts(paths.project_paths(root)["config"])
    if loaded is None:
        return {}
    doc, raw = loaded
    return mf_render_map(doc, raw)


def flatten(root: Path, *, bbl_path: Path | None = None) -> FlatResult:
    """展平。任何认不得、找不到、渲染不出的都进 `FlattenError.problems`，一次报全。"""
    root = Path(root)
    P = paths.project_paths(root)
    scan = scan_sources(root)
    problems = list(scan.problems)
    warnings = list(scan.warnings)
    body = _Body(scan.lines)

    try:
        ev = load_ev_map(root)
    except Exception as exc:  # noqa: BLE001 —— 台账渲染不了就是执行错误，带原因报
        raise FlattenError([f"evidence/ledger.json:0: 台账渲染失败：{exc}"]) from exc
    try:
        mf = load_mf_map(root)
    except Exception as exc:  # noqa: BLE001
        raise FlattenError([f"config/method_facts.json:0: 方法事实表渲染失败：{exc}"]) from exc
    try:
        entries = B.read_bbl(bbl_path or (P["build"] / "main.bbl"))
    except B.BblError as exc:
        raise FlattenError([f"build/main.bbl:0: {exc}"]) from exc

    display_equations = count_display_math(body.text)
    _replace_values(body, ev, mf, problems)
    _replace_ieee(body)
    _normalize_accents(body)
    used: dict[str, int] = {}
    _replace_cites(body, B.cite_numbers(entries), problems, used)
    _replace_front(body)
    eq_numbers: list[str] = []
    labels = _number(body, warnings, eq_numbers)
    _replace_refs(body, labels, warnings)
    figures = _replace_graphics(body, root, scan.figure_dirs, problems, warnings)
    _mark_wide_floats(body)
    has_bib = re.search(r"\\bibliography\s*\{[^{}]*\}", body.text) is not None
    body.set(re.sub(r"\\bibliography\s*\{[^{}]*\}", "", body.text))
    problems.extend(_scan_unknown(body))
    if problems:
        raise FlattenError(problems)

    flat = "\n".join([
        "% 由 lib/docx_kit/flatten.py 从 paper/main.tex 展平生成，给 pandoc 转 Word 用——请勿手改",
        "% （手改后只能用 export_docx.py --from-flat 转，且导出记录会标 from_flat）。",
        "\\documentclass{article}",
        "\\begin{document}",
        body.text,
        B.references_tex(entries) if has_bib else "",
        "\\end{document}",
        "",
    ])
    rootr = root.resolve()
    return FlatResult(
        text=flat,
        files=scan.files,
        paragraphs=paragraph_infos(root, scan, ev, mf),
        figures=figures,
        display_equations=display_equations,
        citations=dict(sorted(used.items(), key=lambda kv: kv[1])),
        references=entries if has_bib else [],
        labels={k: v[1] or "??" for k, v in labels.items()},
        warnings=warnings,
        figure_dirs=[d.relative_to(rootr).as_posix() if d.is_relative_to(rootr) else str(d)
                     for d in scan.figure_dirs],
        equation_numbers=eq_numbers,
    )


def equation_numbers(scan: SourceScan) -> list[str]:
    """当前源里按文档顺序的陈列式号（`["(1)", "(2)", …]`；与 flatten 同一套编号口径，不需要台账与 .bbl）。"""
    body = _Body(scan.lines)
    out: list[str] = []
    _number(body, [], out)
    return out
