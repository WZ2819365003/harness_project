#!/usr/bin/env python3
"""`build/main.bbl` → 编号参考文献与 `\\cite` 编号（W2 · LaTeX→Word）。

编号**只认** BibTeX（IEEEtran.bst）产出的 `\\bibitem` 顺序：IEEEtran 按首次引用排序，
`compile_paper.py` 编译后把 `main.bbl` 复制到 `build/main.bbl`。这样 Word 里的 `[n]` 与审阅稿 PDF 逐号一致，
不在这里另排一遍（另排一遍就会出现「PDF 是 [3]、Word 是 [5]」）。

- `parse_bbl(text)` → `[BblEntry]`（`\\bibitem[可选标签]{键}` 到下一个 `\\bibitem` / `\\end{thebibliography}`）；
- `entry_tex(body)`：去掉 `\\newblock`、`\\BIBentry…spacing`、`\\hskip … \\relax` 这类排版指令，
  `\\bibinfo{字段}{值}` / `\\BIBforeignlanguage{语言}{值}` 只留值；`\\emph` / `\\url` 原样留给 pandoc（斜体、链接）；
- `format_cite(nums)`：`[n]`、`[n], [m]`，连续 ≥3 个压成 `[n]–[m]`（与 `cite` 宏包的 IEEE 口径一致）；
  输出用 `{[}n{]}` 写法——裸 `[` 紧跟在 `\\item`、`\\\\` 之后会被 LaTeX / pandoc 当成可选参数。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "BblError",
    "BblEntry",
    "parse_bbl",
    "read_bbl",
    "entry_tex",
    "cite_numbers",
    "compress",
    "format_cite",
    "format_cite_text",
    "references_tex",
]


class BblError(ValueError):
    """`.bbl` 缺失或形状不对。"""


@dataclass
class BblEntry:
    key: str
    number: int
    body: str            # `\bibitem{…}` 之后的原始 TeX
    line: int            # `\bibitem` 在 .bbl 里的行号（1 起）

    @property
    def tex(self) -> str:
        return entry_tex(self.body)


_BEGIN_RE = re.compile(r"\\begin\s*\{thebibliography\}\s*\{[^{}]*\}")
_END_RE = re.compile(r"\\end\s*\{thebibliography\}")
_BIBITEM_RE = re.compile(r"\\bibitem\s*(?:\[[^\]]*\])?\s*\{([^{}]*)\}")


def parse_bbl(text: str) -> list[BblEntry]:
    """解析 `.bbl` 正文。没有 `thebibliography` 环境 → `BblError`。"""
    b = _BEGIN_RE.search(text)
    if not b:
        raise BblError("main.bbl 里没有 \\begin{thebibliography}：不是 BibTeX 产出的 .bbl")
    e = _END_RE.search(text, b.end())
    end = e.start() if e else len(text)
    items = list(_BIBITEM_RE.finditer(text, b.end(), end))
    out: list[BblEntry] = []
    seen: set[str] = set()
    for i, m in enumerate(items):
        key = m.group(1).strip()
        if key in seen:
            raise BblError(f"main.bbl 里 \\bibitem{{{key}}} 重复")
        seen.add(key)
        body_end = items[i + 1].start() if i + 1 < len(items) else end
        out.append(BblEntry(
            key=key, number=i + 1, body=text[m.end():body_end].strip(),
            line=text.count("\n", 0, m.start()) + 1,
        ))
    return out


def read_bbl(path: Path) -> list[BblEntry]:
    if not Path(path).is_file():
        raise BblError(
            f"没有 {path}：参考文献编号只认 BibTeX 的 .bbl。先跑 compile_paper.py（它把 main.bbl 复制到 build/）"
        )
    return parse_bbl(Path(path).read_text(encoding="utf-8", errors="replace"))


# —— 条目正文清洗 ——

_DROP_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"\\newblock\b\s*"),
    re.compile(r"\\BIBentry(?:ALT|STD)interwordspacing\b\s*"),
    re.compile(r"\\BIBdecl\b\s*"),
    re.compile(r"\\providecommand\s*\{[^{}]*\}(?:\[\d\])?\s*\{[^{}]*\}"),
)
#: `3rd~ed.\hskip 1em plus 0.5em minus 0.4em\relax Melbourne`（IEEEtran 的句间距）→ 一个空格。
_HSKIP_RE = re.compile(r"\\hskip\s+[-+\d.]+\s*[a-z]{2}(?:\s+plus\s+[-+\d.]+\s*[a-z]{2})?(?:\s+minus\s+[-+\d.]+\s*[a-z]{2})?\s*(?:\\relax\b\s*)?")


def _unwrap_two_arg(text: str, name: str) -> str:
    """`\\name{a}{b}` → `b`（只处理两个参数都是不含嵌套花括号或一层嵌套的简单形）。"""
    pat = re.compile(r"\\" + name + r"\s*\{[^{}]*\}\s*\{((?:[^{}]|\{[^{}]*\})*)\}")
    prev = None
    while prev != text:
        prev = text
        text = pat.sub(lambda m: m.group(1), text)
    return text


def entry_tex(body: str) -> str:
    """一条 `\\bibitem` 的正文 → 给 pandoc 的 TeX（一行，保留 `\\emph`、`\\url`、引号与 `~`）。"""
    t = body
    for rx in _DROP_RES:
        t = rx.sub("", t)
    t = _HSKIP_RE.sub(" ", t)
    t = _unwrap_two_arg(t, "bibinfo")
    t = _unwrap_two_arg(t, "BIBforeignlanguage")
    t = re.sub(r"(?<!\\)%[^\n]*", "", t)
    t = " ".join(t.split())
    return t


# —— 引用编号 ——

def cite_numbers(entries: list[BblEntry]) -> dict[str, int]:
    return {e.key: e.number for e in entries}


def compress(nums: list[int]) -> list[tuple[int, int]]:
    """排序去重后分段：连续 ≥3 个成一段 `(a, b)`，其余各自 `(n, n)`。"""
    ns = sorted(set(nums))
    out: list[tuple[int, int]] = []
    i = 0
    while i < len(ns):
        j = i
        while j + 1 < len(ns) and ns[j + 1] == ns[j] + 1:
            j += 1
        if j - i >= 2:
            out.append((ns[i], ns[j]))
        else:
            out.extend((n, n) for n in ns[i:j + 1])
        i = j + 1
    return out


def _fmt(parts: list[tuple[int, int]], lb: str, rb: str, note: str | None) -> str:
    items: list[str] = []
    for k, (a, b) in enumerate(parts):
        tail = f", {note}" if note and k == len(parts) - 1 else ""
        if a == b:
            items.append(f"{lb}{a}{tail}{rb}")
        else:
            items.append(f"{lb}{a}{rb}\u2013{lb}{b}{tail}{rb}")
    return ", ".join(items)


def format_cite(nums: list[int], note: str | None = None) -> str:
    """给 flat.tex 的写法：`{[}1{]}, {[}2{]}` / `{[}1{]}–{[}3{]}`（`–` 是 U+2013）。"""
    return _fmt(compress(nums), "{[}", "{]}", note)


def format_cite_text(nums: list[int], note: str | None = None) -> str:
    """同一编号在 Word 里显示成的纯文本：`[1], [2]` / `[1]–[3]`。"""
    return _fmt(compress(nums), "[", "]", note)


def references_tex(entries: list[BblEntry], *, heading: str = "References",
                   anchor: str = "harness-references") -> str:
    """参考文献段：一个不编号的节标题 + 每条一段 `[n] 正文`（段落样式由 Lua 过滤器设为 Bibliography）。"""
    lines = [f"\\section*{{{heading}}}\\label{{{anchor}}}", ""]
    for e in entries:
        lines.append(f"{{[}}{e.number}{{]}}~{e.tex}")
        lines.append("")
    return "\n".join(lines)
