#!/usr/bin/env python3
"""LaTeX 片段的**一次解析**（计划 §3.7）：注释标记、豁免区、裸数字、段落分组。

`check_numbers.py` / `build_claim_index.py` 都只读这一份解析结果，不各自写正则——
同一份 `.tex` 被两套正则解释是家族踩过的坑（一个闸说有 3 个数字，另一个说 2 个）。

四件事：

1. **去注释但保留标记**。`%` 之前有奇数个反斜杠（`\\%`）不算注释起点。注释里的
   `@P <id>` / `@A <id>` 记成标记（带行号）；形如 `@keys …` / `allowed …` / `@authorize …`
   的注释记成**行内授权尝试**（授权只认 `outline/assertions.lock.json`，这类注释一律无效）。
2. **豁免区**。`\\EV[视图]{键}`、`\\EVd{键}`、`\\cite{}`、`\\ref{}`、`\\eqref{}`、`\\label{}`、
   `\\section*?{}`、`\\begin{tabular}{…}`、`\\includegraphics[…]{}` 的参数不算正文数字。

   **登记的扩展**（D6 附则；计划 §3.7 明列集合之外，需 fable 回填计划）：`\\citet`、
   `\\citep`（含带 `*` 与可选参数的形态）、`\\autoref`、`\\pageref`、`\\subsection`、
   `\\subsubsection`。都是**结构/引用参数**，里面的数字（`fig:3`、`sec:2.1`、`tab1`）
   不是结果数字；不豁免会把每一条交叉引用都报成 `naked_number`。
   边界：这些命令的**正文之外**的参数才豁免，命令后面的正文照旧查。

   **有效正文计数走另一条路**（D8 裁决 2）：`prose_letters()` 不靠这几条单行正则，
   它用 `strip_non_prose()` 按控制序列逐个扫——命令名一律不算正文，
   `NON_PROSE_COMMANDS` 里那几条连参数一起去掉，花括号按嵌套配对且**可以跨行**。
   这里的掩码只管「哪些数字不是正文数字」，两者口径分工不同，不要互相代替。
3. **裸数字**。其余文本——**包含 `$…$`、`\\[…\\]`、`equation` 环境**——里的数字 token
   （`(?<![A-Za-z_\\\\])[-+]?\\d+(?:[.,]\\d+)?%?`）。数学模式不豁免：结果数字写进公式里
   一样是手敲数字。
   **数学环境**（2G，计划 §15-3）：数字 token 另带 `in_math`（是否落在 `math_spans()` 给出的
   `$…$` / `$$…$$` / `\\(…\\)` / `\\[…\\]` / `equation` 等环境里）与 `structural`（`structural_kind()`：
   上下标里的整数 `script_integer`、`\\frac{整数}{整数}` 的 `frac_integer`、`\\tag{…}` 的 `tag`）。
   **这里只标注、不放行**：放不放行由 `check_numbers` 按 `assets/contracts/数学常数允许列表.json` 判，
   解析层对「数学模式不豁免」的口径不变（`numbers` 仍列出全部 token）。
   `\\MF{fact_id}`（方法事实宏）与 `\\EV` 一样是豁免区，引用记在 `mf_refs`。
4. **按段分组**。`% @P` 到下一个 `% @P` 为一段；每段给出它的 `\\EV` 引用、`% @A` 列表与裸数字。
   第一个 `% @P` 之前若有内容，单独成一段（`paragraph_id is None`）——那部分同样不免检。

偏移量口径：掩码文本 `masked_text` 与原文 `text` **等长**（注释与豁免区被替换成等长空格，
换行保留），所以任何 offset 在两者之间通用，`line_col()` 与 `sentence_at()` 都按它算。
"""
from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

__all__ = [
    "NUMBER_RE",
    "EV_RE",
    "MF_RE",
    "MATH_ENVIRONMENTS",
    "MIN_PROSE_LETTERS",
    "NON_PROSE_COMMANDS",
    "EvRef",
    "MfRef",
    "NumberToken",
    "Marker",
    "InlineAuthorization",
    "Paragraph",
    "ParsedTex",
    "parse_tex",
    "parse_tex_file",
    "mask_comments",
    "prose_letters",
    "strip_non_prose",
    "sentence_at",
    "iter_tex_files",
    "math_spans",
    "structural_kind",
]

#: 一个控制序列：`\命令`（字母名）或 `\%` 这样的单字符控制符（含换行命令 `\\`）。
_CONTROL_SEQ_RE = re.compile(r"\\(?:[A-Za-z]+|.)", re.S)

#: **不产正文的命令** → 它还要吃掉几个花括号参数（D8 裁决 2）。
#:
#: 命令名本身一律不算正文（`strip_non_prose()` 一视同仁地去掉）；这张表管的是**参数**：
#: 表里的命令连参数一起去掉，表外的命令只去名字、参数里的字照数（`\\textbf{Important}`）。
#: 三类：交叉引用与文献（`label`/`ref`/`eqref`/`pageref`/`autoref`/`cite`/`citep`/`citet`）、
#: 排版命令（`relax`/`noindent`/`newline`/`\\`/`vspace`/`hspace`）、结构与证据宏
#: （`section` 族、`includegraphics`、`EV`/`EVd` —— 宏展开的是数字不是字）。
#: 可选参数 `[…]` 与星号形（`\\citep*`）一并吃掉；花括号按嵌套配对，**允许跨行**。
NON_PROSE_COMMANDS: dict[str, int] = {
    "label": 1, "ref": 1, "eqref": 1, "pageref": 1, "autoref": 1,
    "cite": 1, "citep": 1, "citet": 1,
    "relax": 0, "noindent": 0, "newline": 0, "\\": 0,
    "vspace": 1, "hspace": 1,
    "section": 1, "subsection": 1, "subsubsection": 1,
    "includegraphics": 1,
    "EV": 1, "EVd": 1, "MF": 1,
}

#: 一个 `% @P` 段算「有正文」的下限（D7 裁决 6）。
#:
#: 「有效正文」= 去注释、去**不产正文的命令**（`\\label` `\\ref` `\\cite` `\\citep`
#: `\\citet` `\\eqref` `\\pageref` `\\autoref` 与 `\\section` 族、`tabular` 表头、
#: `\\includegraphics`，以及展开成数字的 `\\EV` / `\\EVd`）之后，剩下的字母字符数。
#: D6 的判定只问「去注释后还剩不剩字符」，于是一段里只留一个 `\\label{empty}` 就算有正文，
#: `check_numbers` 退 0、`publication_eligible=true` —— 结构命令替正文冒了名。
MIN_PROSE_LETTERS = 20

#: 裸数字 token（计划 §3.7 逐字）。前面是字母/下划线/反斜杠的不算（`decimal_2`、`\\hline`）。
NUMBER_RE = re.compile(r"(?<![A-Za-z_\\])[-+]?\d+(?:[.,]\d+)?%?")

#: 证据宏。`\\EVd{键}` 等价于 `\\EV[delta]{键}`；可选参数**直接是视图名**（计划 §7-1）。
EV_RE = re.compile(r"\\(EVd|EV)\s*(?:\[([^\]\n]*)\])?\s*\{([^{}\n]*)\}")

#: 方法事实宏 `\\MF{fact_id}`（2G，设计稿 §3.2「合法数字分型」：参数类数字来自 `config/method_facts.json`）。
MF_RE = re.compile(r"\\MF\s*\{([^{}\n]*)\}")

#: 数学环境（`math_spans()` 缺省识别的 `\\begin{…}` 环境名；与数学常数允许列表契约的 `math_environments` 一致）。
MATH_ENVIRONMENTS: tuple[str, ...] = (
    "equation", "equation*", "align", "align*", "alignat", "alignat*", "flalign", "flalign*",
    "gather", "gather*", "multline", "multline*", "eqnarray", "eqnarray*", "math", "displaymath",
)

#: 其余豁免区：参数里的数字不是正文数字。
EXEMPT_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"\\(?:cite[tp]?\*?|ref|eqref|autoref|pageref|label)\s*(?:\[[^\]\n]*\])?\s*\{[^{}\n]*\}"),
    re.compile(r"\\(?:sub){0,2}section\*?\s*(?:\[[^\]\n]*\])?\s*\{[^{}\n]*\}"),
    re.compile(r"\\begin\s*\{tabular\}\s*(?:\[[^\]\n]*\])?\s*\{[^{}\n]*\}"),
    re.compile(r"\\includegraphics\s*(?:\[[^\]\n]*\])?\s*\{[^{}\n]*\}"),
)

_MARKER_RE = re.compile(r"^\s*@(P|A)\s+(\S+)\s*$")

#: 行内授权尝试的形状。一律忽略并记 `warn ignored_inline_authorization`。
_INLINE_AUTH_RE = re.compile(
    r"^\s*(@keys|keys|@allowed|allowed|@allow|allow|@authorize[ds]?|authorize[ds]?|@auth)\b",
    re.IGNORECASE,
)

_SENTENCE_END_RE = re.compile(r"[.!?](?=\s|$)")
_BLANK_LINE_RE = re.compile(r"\n[ \t]*\n")


@dataclass
class EvRef:
    """一次 `\\EV` / `\\EVd` 引用。"""

    key: str
    view: str            # 显式视图名；`\\EV{k}` → "default"；`\\EVd{k}` → "delta"
    macro: str           # "EV" | "EVd"
    line: int
    col: int
    offset: int
    raw: str

    @property
    def explicit_view(self) -> bool:
        """是不是正文里写死的视图名（`default` 与 `delta` 由宏定义保证存在）。"""
        return self.macro == "EV" and self.view != "default"


@dataclass
class MfRef:
    """一次 `\\MF{fact_id}` 引用（方法事实宏）。"""

    key: str
    line: int
    col: int
    offset: int
    raw: str


@dataclass
class NumberToken:
    """豁免区之外的一个数字 token —— `check_numbers` 的 `naked_number`（数学环境里的由它按允许列表再判）。"""

    text: str
    line: int
    col: int
    offset: int
    context: str
    #: 是否落在数学环境里（`math_spans()`）。
    in_math: bool = False
    #: 结构常数的种类（`script_integer` / `frac_integer` / `tag`）；不是结构常数 → None。只在数学环境里判。
    structural: str | None = None


@dataclass
class Marker:
    """`% @P <id>` 或 `% @A <id>`。"""

    kind: str            # "P" | "A"
    id: str
    line: int
    raw: str


@dataclass
class InlineAuthorization:
    """`.tex` 里企图扩大授权的注释（`% @keys …` / `% allowed …` / `% @authorize …`）。"""

    line: int
    keyword: str
    text: str


@dataclass
class Paragraph:
    """一段：`% @P` 到下一个 `% @P`。`paragraph_id is None` = 第一个标记之前的段前区。"""

    paragraph_id: str | None
    line: int
    assertion_markers: list[Marker] = field(default_factory=list)
    ev_refs: list[EvRef] = field(default_factory=list)
    numbers: list[NumberToken] = field(default_factory=list)
    mf_refs: list[MfRef] = field(default_factory=list)
    #: 本段在**掩码文本**里的那几行（注释、`\\EV`、豁免区都已被抹成等长空格）。
    masked_body: str = ""

    @property
    def assertion_ids(self) -> list[str]:
        return [m.id for m in self.assertion_markers]

    @property
    def is_preamble(self) -> bool:
        return self.paragraph_id is None

    @property
    def prose_letters(self) -> int:
        """本段的**有效正文**字母数（D7 裁决 6 + D8 裁决 2）。"""
        return prose_letters(self.masked_body)


@dataclass
class ParsedTex:
    """一份 `.tex` 的解析结果。"""

    file: str
    text: str
    masked_text: str
    paragraphs: list[Paragraph] = field(default_factory=list)
    markers: list[Marker] = field(default_factory=list)
    inline_authorizations: list[InlineAuthorization] = field(default_factory=list)

    @property
    def paragraph_markers(self) -> list[Marker]:
        return [m for m in self.markers if m.kind == "P"]

    @property
    def ev_refs(self) -> list[EvRef]:
        return [r for p in self.paragraphs for r in p.ev_refs]

    @property
    def numbers(self) -> list[NumberToken]:
        return [n for p in self.paragraphs for n in p.numbers]

    @property
    def mf_refs(self) -> list[MfRef]:
        return [r for p in self.paragraphs for r in p.mf_refs]

    def paragraph(self, paragraph_id: str) -> Paragraph | None:
        for p in self.paragraphs:
            if p.paragraph_id == paragraph_id:
                return p
        return None

    def sentence_at(self, offset: int) -> str:
        return sentence_at(self.masked_text, offset)


# ——————————————————————————— 去注释 ———————————————————————————

def _comment_start(line: str) -> int:
    """行内第一个**未转义**的 `%` 的下标；没有则 -1。"""
    i = 0
    while True:
        i = line.find("%", i)
        if i < 0:
            return -1
        backslashes = 0
        j = i - 1
        while j >= 0 and line[j] == "\\":
            backslashes += 1
            j -= 1
        if backslashes % 2 == 0:
            return i
        i += 1


def mask_comments(text: str) -> tuple[str, list[tuple[int, str]]]:
    """把注释替换成等长空格。返回 `(掩码文本, [(行号, 注释正文), …])`。

    等长替换是为了让 offset 在原文与掩码文本之间通用——否则报出来的 `file:line` 会错位。
    """
    out: list[str] = []
    comments: list[tuple[int, str]] = []
    for lineno, line in enumerate(text.split("\n"), start=1):
        i = _comment_start(line)
        if i < 0:
            out.append(line)
            continue
        body = line[i + 1:]
        comments.append((lineno, body))
        out.append(line[:i] + " " * (len(line) - i))
    return "\n".join(out), comments


def _skip_blanks(text: str, i: int) -> int:
    """跳过命令与它的参数之间的空白（**含换行**：`\\label` 与 `{…}` 可以不在同一行）。"""
    while i < len(text) and text[i] in " \t\r\n":
        i += 1
    return i


def _group_end(text: str, i: int, open_ch: str, close_ch: str) -> int:
    """`text[i] == open_ch` 时返回配对的收尾符之后的下标。**跨行**、计嵌套、认转义。

    根本没有收尾符（`\\label{neverClosed`）就一路吃到末尾：这种片段本来就编译不过，
    把剩下的命令名当正文数出 16 个字母才是更糟的答案。
    """
    depth = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:      # `\{` / `\}` 是字符，不是分组符
            i += 2
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def strip_non_prose(text: str) -> str:
    """剔除控制序列名与**不产正文命令**的参数，留下真写出来的那些字（D8 裁决 2）。

    两步：

    1. 任何 `\\命令` 的**名字**都不是正文（`\\textbf` 这三个字没人读）——一律去掉，
       它后面花括号里的内容照旧当正文（`\\textbf{Important}` 里的 `Important` 是正文）；
    2. `NON_PROSE_COMMANDS` 里那几条连**参数**一起去掉，花括号按嵌套配对、**可以跨行**。

    D7 的实现靠一串单行正则打掩码，于是 Codex 第 3 轮实测的两条绕法都退 0：
    `\\label{aVeryLongReferenceIdentifier` 写一行、`}` 换到下一行 → 正则匹配不到，
    命令名加参数被数成 **33 个字母**；只写五个 `\\relax` → 它不在豁免集合里，
    命令名被数成 **25 个字母**。两段都「够 20 个字母」，于是「这一段写过了」。
    """
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        m = _CONTROL_SEQ_RE.match(text, i)
        if m is None:                      # 末尾一个孤零零的反斜杠
            i += 1
            continue
        name = m.group(0)[1:]
        i = m.end()
        if i < n and text[i] == "*":       # `\\citep*` / `\\section*`
            i += 1
        if name not in NON_PROSE_COMMANDS:
            continue                       # 只去名字，参数里的正文照数
        j = _skip_blanks(text, i)
        while j < n and text[j] == "[":    # 可选参数（`\\citet[见][]{…}`、`\\\\[2ex]`）
            j = _skip_blanks(text, _group_end(text, j, "[", "]"))
        for _ in range(NON_PROSE_COMMANDS[name]):
            if j < n and text[j] == "{":
                j = _skip_blanks(text, _group_end(text, j, "{", "}"))
            else:
                break
        i = j
    return "".join(out)


def prose_letters(masked: str) -> int:
    """**有效正文**的度量：剔除命令之后剩下的字母字符数（D7 裁决 6 + D8 裁决 1 的口径）。

    注释已经在 `mask_comments()` 里变成等长空格；命令由 `strip_non_prose()` 去掉——
    包括跨行写的参数。`\\EV` 展开的是一个数字，不是字，因此它也不算：
    「一段里只有一个宏」不是正文，「一段里只有五个 `\\relax`」更不是。

    字母按 Unicode `str.isalpha()` 数（D7 裁决：中文稿不误判）。
    """
    return sum(1 for ch in strip_non_prose(masked) if ch.isalpha())


def _blank(match: re.Match[str]) -> str:
    """把一段匹配替换成等长空格（换行保留，行号不受影响）。"""
    return "".join("\n" if ch == "\n" else " " for ch in match.group(0))


# ——————————————————————————— 数学环境（2G）———————————————————————————

_BEGIN_ENV_RE = re.compile(r"\\begin\s*\{([^{}\n]*)\}")
_FRAC_BEFORE_RE = re.compile(r"\\[dtc]?frac\s*$")
_TAG_BEFORE_RE = re.compile(r"\\tag\*?\s*$")
_INT_TOKEN_RE = re.compile(r"^[-+]?\d+$")


def _dollar_close(text: str, start: int, delim: str) -> int | None:
    """从 `start` 起找收尾的 `$` / `$$`；遇到空行（段落结束）或文末 → None（没配对，不算数学环境）。"""
    i, n = start, len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2                          # `\$` 是字符，不是定界符
            continue
        if ch == "\n" and _BLANK_LINE_RE.match(text, i):
            return None
        if text.startswith(delim, i):
            return i
        i += 1
    return None


def math_spans(text: str, environments: tuple[str, ...] | list[str] | set[str] = MATH_ENVIRONMENTS
               ) -> list[tuple[int, int]]:
    """（已去注释的）文本里的数学环境区间 `[start, end)`，含定界符本身。

    识别：`$…$`、`$$…$$`、`\\(…\\)`、`\\[…\\]` 与 `\\begin{env}…\\end{env}`（env ∈ `environments`）。
    `\\$` 是字符；没配对的 `$`（或跨空行才闭合的）不算数学环境——否则一个手滑的 `$` 会把后文全变成「数学」。
    不处理嵌套（`\\text{… $x$ …}` 这类在外层区间内，不影响「在不在数学环境里」的判断）。
    """
    envs = set(environments)
    spans: list[tuple[int, int]] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            nxt = text[i + 1] if i + 1 < n else ""
            if nxt in ("[", "("):
                close = "\\]" if nxt == "[" else "\\)"
                j = text.find(close, i + 2)
                if j >= 0:
                    spans.append((i, j + 2))
                    i = j + 2
                    continue
                i += 2
                continue
            m = _BEGIN_ENV_RE.match(text, i)
            if m and m.group(1).strip() in envs:
                name = m.group(1).strip()
                e = re.compile(r"\\end\s*\{" + re.escape(name) + r"\}").search(text, m.end())
                if e:
                    spans.append((i, e.end()))
                    i = e.end()
                    continue
            cs = _CONTROL_SEQ_RE.match(text, i)
            i = cs.end() if cs else i + 1
            continue
        if ch == "$":
            delim = "$$" if text.startswith("$$", i) else "$"
            j = _dollar_close(text, i + len(delim), delim)
            if j is not None:
                spans.append((i, j + len(delim)))
                i = j + len(delim)
                continue
            i += len(delim)
            continue
        i += 1
    return spans


def _in_spans(spans: list[tuple[int, int]], offset: int) -> bool:
    for a, b in spans:
        if a <= offset < b:
            return True
        if a > offset:
            break
    return False


def _open_brace_left(text: str, pos: int) -> int | None:
    """`pos` 左边最近的、把 `pos` 包在里面的 `{` 的下标（按嵌套配对）；没有 → None。"""
    depth = 0
    i = pos - 1
    while i >= 0:
        ch = text[i]
        if ch in "{}" and i > 0 and text[i - 1] == "\\":
            i -= 1
            continue
        if ch == "}":
            depth += 1
        elif ch == "{":
            if depth == 0:
                return i
            depth -= 1
        elif ch == "\n" and _BLANK_LINE_RE.match(text, i):
            return None
        i -= 1
    return None


def _close_brace_right(text: str, open_at: int) -> int | None:
    end = _group_end(text, open_at, "{", "}")
    return end - 1 if end <= len(text) and text[end - 1:end] == "}" else None


def _skip_left_blanks(text: str, i: int) -> int:
    while i >= 0 and text[i] in " \t":
        i -= 1
    return i


def structural_kind(text: str, start: int, end: int) -> str | None:
    """数学环境里 `text[start:end]` 这个数字 token 是不是**结构常数**（数学常数允许列表契约的 structural_rules）。

    - `tag`：落在 `\\tag{…}` / `\\tag*{…}` 的参数里（式号）。
    - `script_integer`：整数且是上下标——`^`/`_` 后直接跟它，或它独占 `^{…}` / `_{…}` 的花括号（可带符号）。
    - `frac_integer`：整数且独占 `\\frac` / `\\tfrac` / `\\dfrac` / `\\cfrac` 的一个参数。

    `text` 应为**已去注释、未抹豁免区**的文本（与 `math_spans()` 同一份）；偏移口径与掩码文本相同。
    """
    token = text[start:end]
    b = _open_brace_left(text, start)
    if b is not None:
        head = text[:b]
        if _TAG_BEFORE_RE.search(head):
            return "tag"
    if not _INT_TOKEN_RE.match(token):
        return None
    k = _skip_left_blanks(text, start - 1)
    if k >= 0 and text[k] in "^_":
        return "script_integer"
    if b is None:
        return None
    close = _close_brace_right(text, b)
    if close is None or text[b + 1:close].strip() != token:
        return None
    k = _skip_left_blanks(text, b - 1)
    if k >= 0 and text[k] in "^_":
        return "script_integer"
    head = text[:k + 1]
    if _FRAC_BEFORE_RE.search(head):
        return "frac_integer"                       # 第一个参数
    if k >= 0 and text[k] == "}":
        first_open = _open_brace_left(text, k)      # 第二个参数：前一个分组是 \frac 的第一个参数
        if first_open is not None and _FRAC_BEFORE_RE.search(text[:first_open]):
            return "frac_integer"
    return None


# ——————————————————————————— 主解析 ———————————————————————————

def _line_starts(text: str) -> list[int]:
    starts = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            starts.append(i + 1)
    return starts


def _line_col(starts: list[int], offset: int) -> tuple[int, int]:
    idx = bisect_right(starts, offset) - 1
    return idx + 1, offset - starts[idx] + 1


def parse_tex(text: str, *, file: str = "",
              math_environments: tuple[str, ...] | list[str] | set[str] = MATH_ENVIRONMENTS) -> ParsedTex:
    """解析一份 `.tex` 的**正文片段**（不做 LaTeX 展开，只认形状）。"""
    masked, comments = mask_comments(text)
    starts = _line_starts(masked)
    uncommented = masked                      # 去注释、未抹豁免区：数学环境与结构常数都在它上面判
    spans = math_spans(uncommented, math_environments)

    markers: list[Marker] = []
    inline_auth: list[InlineAuthorization] = []
    for lineno, body in comments:
        m = _MARKER_RE.match(body)
        if m:
            markers.append(Marker(kind=m.group(1), id=m.group(2), line=lineno, raw=body.strip()))
            continue
        a = _INLINE_AUTH_RE.match(body)
        if a:
            inline_auth.append(
                InlineAuthorization(line=lineno, keyword=a.group(1), text=body.strip())
            )

    # ① 先认 \EV / \EVd（要留下它们的位置），再把它们连同其余豁免区抹成空格。
    ev_refs: list[EvRef] = []
    for m in EV_RE.finditer(masked):
        macro = m.group(1)
        view = (m.group(2) or "").strip() if macro == "EV" else "delta"
        if macro == "EV" and not view:
            view = "default"
        line, col = _line_col(starts, m.start())
        ev_refs.append(
            EvRef(
                key=m.group(3).strip(),
                view=view,
                macro=macro,
                line=line,
                col=col,
                offset=m.start(),
                raw=m.group(0),
            )
        )
    mf_refs: list[MfRef] = []
    for m in MF_RE.finditer(masked):
        line, col = _line_col(starts, m.start())
        mf_refs.append(MfRef(key=m.group(1).strip(), line=line, col=col, offset=m.start(), raw=m.group(0)))
    masked = EV_RE.sub(_blank, masked)
    masked = MF_RE.sub(_blank, masked)
    for pattern in EXEMPT_RES:
        masked = pattern.sub(_blank, masked)

    # ② 其余文本里的数字 token（数学模式不豁免）。
    source_lines = text.split("\n")
    numbers: list[NumberToken] = []
    for m in NUMBER_RE.finditer(masked):
        line, col = _line_col(starts, m.start())
        in_math = _in_spans(spans, m.start())
        numbers.append(
            NumberToken(
                text=m.group(0),
                line=line,
                col=col,
                offset=m.start(),
                context=source_lines[line - 1].strip() if line <= len(source_lines) else "",
                in_math=in_math,
                structural=structural_kind(uncommented, m.start(), m.end()) if in_math else None,
            )
        )

    parsed = ParsedTex(
        file=file,
        text=text,
        masked_text=masked,
        markers=markers,
        inline_authorizations=inline_auth,
    )
    parsed.paragraphs = _group(markers, ev_refs, numbers, mf_refs)
    _attach_bodies(parsed.paragraphs, masked)
    return parsed


def _attach_bodies(paragraphs: list[Paragraph], masked: str) -> None:
    """给每段挂上它在掩码文本里的那几行（`% @P` 那一行到下一个 `% @P` 之前）。

    `check_numbers` 的 `empty_section` 要**逐段**判有效正文：整份文件非空拦不住
    「第一段写得好好的、第二段只有一个 `\\label`」。
    """
    lines = masked.split("\n")
    for i, p in enumerate(paragraphs):
        start = max(p.line, 1)
        end = paragraphs[i + 1].line - 1 if i + 1 < len(paragraphs) else len(lines)
        p.masked_body = "\n".join(lines[start - 1:max(end, start - 1)])


def _group(
    markers: list[Marker],
    ev_refs: list[EvRef],
    numbers: list[NumberToken],
    mf_refs: list[MfRef] | None = None,
) -> list[Paragraph]:
    """按 `% @P` 分组。段前区（第一个 `% @P` 之前）只在真有内容时才成段。"""
    p_markers = [m for m in markers if m.kind == "P"]
    paragraphs: list[Paragraph] = [Paragraph(paragraph_id=None, line=0)]
    for m in p_markers:
        paragraphs.append(Paragraph(paragraph_id=m.id, line=m.line))

    def bucket(line: int) -> Paragraph:
        chosen = paragraphs[0]
        for p in paragraphs[1:]:
            if p.line <= line:
                chosen = p
            else:
                break
        return chosen

    for m in markers:
        if m.kind == "A":
            bucket(m.line).assertion_markers.append(m)
    for ref in ev_refs:
        bucket(ref.line).ev_refs.append(ref)
    for num in numbers:
        bucket(num.line).numbers.append(num)
    for mf in mf_refs or []:
        bucket(mf.line).mf_refs.append(mf)

    head = paragraphs[0]
    if not (head.assertion_markers or head.ev_refs or head.numbers or head.mf_refs):
        paragraphs = paragraphs[1:]
    return paragraphs


def parse_tex_file(path: Path, *, file: str | None = None) -> ParsedTex:
    """读文件并解析。`file` 是报 finding 时用的相对路径（缺省用 `path` 的字符串）。"""
    return parse_tex(path.read_text(encoding="utf-8"), file=file if file is not None else str(path))


# ——————————————————————————— 句子 ———————————————————————————

def sentence_at(text: str, offset: int) -> str:
    """offset 所在的句子（方向词检查用）。句界：`.`/`!`/`?` 后跟空白，或空行。"""
    start = 0
    for m in _SENTENCE_END_RE.finditer(text, 0, max(offset, 0)):
        start = m.end()
    for m in _BLANK_LINE_RE.finditer(text, 0, max(offset, 0)):
        start = max(start, m.end())

    end = len(text)
    m = _SENTENCE_END_RE.search(text, offset)
    if m:
        end = m.end()
    b = _BLANK_LINE_RE.search(text, offset)
    if b and b.start() < end:
        end = b.start()
    return text[start:end].strip()


def iter_tex_files(sections_dir: Path) -> Iterator[Path]:
    """`paper/sections/*.tex`，按文件名排序（报告顺序稳定，diff 才有意义）。"""
    if not sections_dir.is_dir():
        return iter(())
    return iter(sorted(sections_dir.glob("*.tex")))
