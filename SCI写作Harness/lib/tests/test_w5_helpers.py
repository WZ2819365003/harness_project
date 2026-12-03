"""W5（运行期复核改驱动模型 + Word = Markdown + 样式参数 + 脚本）测试的共用助手——**本文件没有测试用例**。

以 `test_w5_` 开头只是为了落在 W5 的文件所有权里。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Callable

__all__ = [
    "HAND_MD",
    "write_hand_md",
    "style_copy",
    "set_reviewer",
    "set_paper",
    "W",
    "M",
    "WP",
]

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"

#: 一份**手写**的 md（约定写法），不经 LaTeX：YAML 头、摘要 / Index Terms 围栏块、段落书签、首字下沉、
#: 带号公式（`{#eq:n}` 与多行 `\tag{n}`）、三线表 + 表题、图、参考文献编号列表、正文 [n] 引用。
HAND_MD = r"""---
title: A Hand-Written Manuscript Rendered Without LaTeX
author:
- Alice Example and Bob Sample
---

::: abstract
[]{#P_abs_p1}This manuscript is written directly in Markdown. It checks
that the style file and the render script alone produce a two-column
Word document with native numbered equations and hanging references.
:::

::: index-terms
Markdown, Word, style parameters
:::

# I. Introduction {#sec:intro}

[]{#P_intro_p1}[Short]{.dropcap}-term load forecasting is used here only
as a topic for a synthetic paragraph [1], [2]. The error measure is
$$e = \frac{1}{n}\sum_{t=1}^{n}\left|\frac{y_{t}-\hat{y}_{t}}{y_{t}}\right|,$$ {#eq:1}
computed over the test window, and the two relations
$$\begin{align}
a &= b + c, \tag{2} \\
d &= \frac{e}{f}. \tag{3}
\end{align}$$
are purely illustrative.

## A. Setup

[]{#P_intro_p2}Table [I](#tab:demo) lists the settings, and Fig. [1](#fig:demo)
shows the series.

  Item      Setting
  --------- ------------
  Window    four weeks
  Model     synthetic

  : TABLE I. Settings of the Demonstration {#tab:demo}

![Fig. 1. Synthetic demonstration series.](fig_demo.png){#fig:demo width="3.15in"}

# References {#harness-references}

1.  T. Hong and S. Fan, “Probabilistic electric load forecasting: a
    tutorial review,” *International Journal of Forecasting*, vol. 32,
    no. 3, pp. 914–938, 2016.
2.  R. J. Hyndman and A. B. Koehler, “Another look at measures of
    forecast accuracy,” *International Journal of Forecasting*, vol. 22,
    no. 4, pp. 679–688, 2006.
"""


def write_hand_md(d: Path, text: str = HAND_MD) -> Path:
    """在 `d` 写手写 md 与它引用的图（700×440 的白图），返回 md 路径。"""
    from PIL import Image

    d.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (700, 440), "white").save(d / "fig_demo.png", dpi=(200, 200))
    md = d / "paper.md"
    md.write_text(text, encoding="utf-8")
    return md


def style_copy(src: Path, dst: Path, edit: Callable[[dict[str, Any]], None] | None = None) -> Path:
    """复制一份样式参数文件，`edit(doc)` 就地改，写到 `dst`。"""
    doc = json.loads(Path(src).read_text(encoding="utf-8"))
    if edit is not None:
        edit(doc)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return dst


def set_paper(root: Path, **fields: Any) -> dict[str, Any]:
    """改 `config/paper.json` 的顶层字段（值为 None = 删掉该字段）。"""
    p = Path(root) / "config" / "paper.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    for k, v in fields.items():
        if v is None:
            doc.pop(k, None)
        else:
            doc[k] = v
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return doc


def set_reviewer(root: Path, kind: str | None) -> dict[str, Any]:
    """`config/paper.json.roles.reviewer = kind`（None = 去掉 roles，走缺省 agent）。"""
    if kind is None:
        return set_paper(root, roles=None)
    return set_paper(root, roles={"drawer": "codex", "reviewer": kind})


def copy_project(src: Path, dst: Path, *, skip: tuple[str, ...] = ("台账", "输出")) -> Path:
    shutil.copytree(src, dst, ignore=lambda d, names: [n for n in names if Path(d) == Path(src) and n in skip])
    return dst
