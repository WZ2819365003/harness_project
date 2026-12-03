#!/usr/bin/env python3
"""证据宏的**渲染与回读**：`build_evidence_tex.py` 生成它，`check_ledger.py` 照它核对。

D6 裁决 4：`paper/evidence.tex` 一旦生成，展开值就再没有任何一道闸核过内容——
把 `+0.392~分` 手改成 `+9.999~分`，重跑 S1→S5 全绿，指纹只发现「文件变了」，
发现不了「变得对不对」。所以渲染逻辑必须从生成器里抽出来放在这里，让**只读闸**
也能用同一份规则算出「应该是什么」，再与盘上的逐宏比对。

生成仍然只由 `build_evidence_tex.py` 做（闸一个字节都不写）。

D7 裁决 1：核验是**确定性整文件比对**，不再解析回读。逐宏回读栽在三处：
`MACRO_RE.search(line)` 把注释里的一行旧定义也当成定义（后写的赢，错值被盖住）；
序言里的 `\\EV` / `\\EVd` 公共定义根本没进比对；文件末尾追加
`\\renewcommand{\\EV}…` 这类额外可执行内容也看不见。现在的口径是：
预期正文 = `render_tex(已核验台账)`，与磁盘逐行比，**只允许 `% 生成时间：` 一行不同**，
多余/缺失/不同的行一律 `evidence_tex_mismatch`。

宏语法（计划 §7-1 定稿）：可选参数**直接是视图名**，无参 = `default` = `allowed_views[0]`。

```tex
\\EV{syn.mape.baseline}            % default 视图
\\EV[percent_1]{syn.mape.baseline} % 8.8\\%
\\EVd{t1.city_monthly.delta}       % = \\EV[delta]{…}：+0.392~分
```
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping

from . import ledger as L

__all__ = [
    "PREAMBLE",
    "GENERATED_AT_PREFIX",
    "MACRO_RE",
    "TexLineDiff",
    "entry_views",
    "macro_line",
    "macro_label",
    "tex_diff",
    "render_tex",
]

PREAMBLE = r"""\makeatletter
\newcommand{\EV}[2][default]{\@ifundefined{EV@#2@#1}{\PackageError{evidence}{Unknown evidence key/view #2/#1}{}}{\csname EV@#2@#1\endcsname}}
\newcommand{\EVd}[1]{\EV[delta]{#1}}"""

#: 整文件比对里**唯一**允许两边不同的那一行（D7 裁决 1）。渲染用的是台账自己记的
#: `generated_at`，所以正常情况下它也是逐字相等的；豁免只是不让「重生成过一次」变成阻断。
GENERATED_AT_PREFIX = "% 生成时间："

#: **只用来给不一致的那一行配个名字**（finding 的 `extra.key` / `extra.view`）。
#: 它不是核验路径——核验是 `tex_diff()` 的整文件逐行比对。拿正则回读当核验正是 D7 问题 1：
#: 注释里的旧定义会被当成定义，序言与额外可执行内容则根本不进比对。
MACRO_RE = re.compile(
    r"^\\expandafter\\def\\csname EV@(?P<key>[^@]+)@(?P<view>[^\\]+)\\endcsname\{(?P<body>.*)\}$"
)


@dataclass
class TexLineDiff:
    """磁盘上的 `evidence.tex` 与预期正文在某一行上的分歧。

    `expected is None` = 磁盘多出这一行；`actual is None` = 磁盘少了这一行。
    """

    line: int
    expected: str | None
    actual: str | None

    @property
    def label(self) -> tuple[str, str] | None:
        """这一行涉及的 `(键, 视图)`（两边都不是宏定义行时为 None）。"""
        return macro_label(self.actual) or macro_label(self.expected)


def macro_label(line: str | None) -> tuple[str, str] | None:
    m = MACRO_RE.match(line.strip()) if isinstance(line, str) else None
    return (m["key"], m["view"]) if m else None


def tex_diff(expected_text: str, actual_text: str) -> list[TexLineDiff]:
    """预期正文与磁盘正文的**逐行**分歧（D7 裁决 1）。

    按行号对位比，不做模糊对齐：`evidence.tex` 是逐字确定的生成物，
    「插了一行」本来就该让后面全部错位报出来——那正是有人手动编辑过的形状。
    """
    exp = expected_text.split("\n")
    act = actual_text.split("\n")
    out: list[TexLineDiff] = []
    for i in range(max(len(exp), len(act))):
        e = exp[i] if i < len(exp) else None
        a = act[i] if i < len(act) else None
        if e == a:
            continue
        if (
            isinstance(e, str) and isinstance(a, str)
            and e.startswith(GENERATED_AT_PREFIX) and a.startswith(GENERATED_AT_PREFIX)
        ):
            continue
        out.append(TexLineDiff(line=i + 1, expected=e, actual=a))
    return out


def entry_views(entry: Mapping[str, Any]) -> list[str]:
    """一条台账要生成的全部视图名。**与检查器共用** `ledger.allowed_view_names()`。"""
    return L.allowed_view_names(entry)


def macro_line(key: str, view: str, body: str) -> str:
    return f"\\expandafter\\def\\csname EV@{key}@{view}\\endcsname{{{body}}}"


def render_tex(ledger_doc: Mapping[str, Any]) -> tuple[str, dict[str, list[str]]]:
    """返回 `(evidence.tex 正文, {状态: [键]})`。

    - `quarantined` 条目**不生成**任何宏，在顶部注释里连隔离理由一起列出。
    - `pending` 条目照常生成宏，但在顶部注释里逐条列出——能写进审阅稿，不能进投稿包。
    """
    entries = [e for e in ledger_doc.get("entries", []) if isinstance(e, Mapping)]
    buckets: dict[str, list[str]] = {"verified": [], "pending": [], "quarantined": []}
    for e in entries:
        buckets.setdefault(e.get("status", "pending"), []).append(e["key"])

    lines: list[str] = [
        "% 本文件由 lib/scripts/build_evidence_tex.py 从 evidence/ledger.json 生成——**请勿手改**。",
        "% 正文里每一个结果类数字只能以 \\EV / \\EVd 宏出现；手敲数字会被 check_numbers 拦下。",
        "% 手改这份文件（哪怕只是加一行注释）会被 check_ledger 的 evidence_tex_mismatch 拦下"
        "（D7 裁决 1：整文件比对）。",
        f"% 生成时间：{ledger_doc.get('generated_at', '—')}",
        f"% 台账声明指纹：{(ledger_doc.get('spec_sha256') or '—')[:16]}…",
        "%",
    ]
    lines.append("% —— pending 证据键（宏照生成；研究缺口未闭合，投稿目标下阻断）——")
    for key in buckets["pending"] or []:
        lines.append(f"%   {key}")
    if not buckets["pending"]:
        lines.append("%   （无）")
    lines.append("% —— quarantined 证据键（**不生成宏**；正文引用即编译错）——")
    for e in entries:
        if e.get("status") == "quarantined":
            reason = e.get("quarantine_reason", "（未写理由）")
            lines.append(f"%   {e['key']} —— {reason}")
    if not buckets["quarantined"]:
        lines.append("%   （无）")
    lines.append("")
    lines.append(PREAMBLE)

    for entry in entries:
        if entry.get("status") == "quarantined":
            continue
        if entry.get("kind") != "numeric":
            continue
        key = entry["key"]
        unit = entry.get("unit") or "—"
        lines.append(
            f"% {key}（{entry.get('status')}；{entry.get('value_kind')}；单位 {unit}；"
            f"precision {entry.get('precision')}）"
        )
        for view in entry_views(entry):
            lines.append(macro_line(key, view, L.render_view(entry, view)))
    lines.append(r"\makeatother")
    return "\n".join(lines) + "\n", buckets
