"""W3（Word 稿 IEEE 双栏版式）测试的共用助手——**本文件没有测试用例**。

以 `test_w3_` 开头只是为了落在 W3 的文件所有权里（计划 §5）；`conftest.py` 的 `w3_*` 夹具从这里取函数。

两种夹具工程：

- `w2_project`（W2 已有）：`fixtures/tex` + W2 补丁，编译并以**缺省版式（ieee）**导出过。
- `w3_rich`：在 W2 夹具上再补 IEEE 版式要覆盖的东西——`\\IEEEPARstart`（首字下沉）、`figure*`（跨栏图 → 单栏节）、
  带题注的 booktabs 表（表题在上、三线表）、两行带号的 `align`（同一个原生编号数组、每行一个号）、
  一栏放不下的长式（在数组里断行）、三级标题（行内标题）——
  然后真跑 `build_main_tex` → `compile_paper`（tectonic）→ `export_docx`（pandoc + ieee_layout）。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from test_2d_helpers import TEX_FIXTURE, build_and_compile, run
from test_w2_helpers import export, patch_fixture

__all__ = [
    "W", "M", "A", "WP",
    "INTRO_PARSTART",
    "RICH_EXPERIMENTS",
    "patch_rich",
    "make_rich_base",
    "body_paragraphs",
    "style_of",
    "sections",
    "display_equations",
    "text_of",
]

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"

INTRO_PARSTART = ("Short-term load forecasting supports", "\\IEEEPARstart{S}{hort}-term load forecasting supports")

RICH_EXPERIMENTS = r"""\section{Experiments}
\label{sec:exp}
% @P exp.p1
Fig.~\ref{fig:demo} shows the synthetic series used in the demonstration. The
model error, measured with the usual scale-dependent accuracy
measures~\cite{hyndman2006another}, is \EV[decimal_2]{td.demo.mape}.
\begin{figure*}[!t]
\centering
\includegraphics[width=\textwidth]{fig_demo}
\caption{Synthetic demonstration series drawn across both columns.}
\label{fig:demo}
\end{figure*}
The figure spans both columns of the page.

\subsection{Setup}
% @P exp.p2
Table~\ref{tab:demo} lists the settings of the demonstration, and the two
quantities obey
\begin{align}
a &= b + c, \\
d &= \frac{e}{f}.
\end{align}
Both relations are only illustrative, and so is the longer one
\begin{equation}
q = \sum_{k=1}^{7} r_{k}\,\ell_{k},\qquad d = \log\frac{q}{b},\qquad
\log\tilde{b} = \log b + \omega\left(d - \bar{d}\right),
\end{equation}
which does not fit on one line of a column.

\begin{table}[!t]
\caption{Settings of the Demonstration Fixture}
\label{tab:demo}
\centering
\begin{tabular}{lc}
\toprule
Item & Setting \\
\midrule
Window & four weeks \\
Model & synthetic \\
\bottomrule
\end{tabular}
\end{table}

\subsubsection{Details}
% @P exp.p3
A short paragraph follows the third-level heading and runs in after it. It is
long enough to fill the second column of the first page with ordinary body text,
so that the geometry of both columns can be measured from the compiled document.
The sentences carry no content beyond their length: they describe the fixture,
the order of its sections, the role of the table and of the wide figure, and the
reason why a third-level heading appears at all. A third-level heading in the
journal style runs into its paragraph, and the export must reproduce that shape
in the word processor while keeping the paragraph bookmark in place. The wide
figure must receive a section of its own, the table must keep its three rules,
and the two numbered relations must each end with a number that sits at the
right edge of the column. None of this changes the text itself, which is why the
paragraph is allowed to be as plain as it is, and why it may run on for several
more lines without any harm to the fixture or to the gates that inspect it.
"""


def patch_rich(root: Path) -> Path:
    sec = root / "paper" / "sections"
    intro = sec / "introduction.tex"
    intro.write_text(intro.read_text(encoding="utf-8").replace(*INTRO_PARSTART), encoding="utf-8")
    (sec / "experiments.tex").write_text(RICH_EXPERIMENTS, encoding="utf-8")
    return root


def make_rich_base(dst: Path) -> Path:
    root = dst / "w3_tex"
    shutil.copytree(TEX_FIXTURE, root)
    patch_fixture(root)
    patch_rich(root)
    code, res = run("build_method_facts_tex", root=root)
    assert code == 0, res
    code, res = build_and_compile(root)
    assert code == 0, f"W3 夹具编译失败：{json.dumps(res, ensure_ascii=False)[:2000]}"
    code, res = export(root)
    assert code == 0, f"W3 夹具导出失败：{json.dumps(res, ensure_ascii=False)[:3000]}"
    return root


# ——————————————————————————— 读 docx 的小工具 ———————————————————————————

def _w(tag: str) -> str:
    return f"{{{W}}}{tag}"


def body_paragraphs(d) -> list:
    return [c for c in d.element.body if c.tag == _w("p")]


def style_of(p) -> str:
    ps = p.find(f"{_w('pPr')}/{_w('pStyle')}")
    return ps.get(_w("val")) if ps is not None else ""


def text_of(el) -> str:
    out = []
    for t in el.iter():
        if t.tag in (_w("t"), f"{{{M}}}t"):
            out.append(t.text or "")
        elif t.tag == _w("tab"):
            out.append("\t")
    return "".join(out)


def sections(d) -> list[dict[str, Any]]:
    """文档顺序的分节：`{cols, space, type, styles, pgMar, pgSz}`。"""
    out: list[dict[str, Any]] = []
    styles: list[str] = []

    def info(sp) -> dict[str, Any]:
        cols = sp.find(_w("cols"))
        typ = sp.find(_w("type"))
        mar = sp.find(_w("pgMar"))
        sz = sp.find(_w("pgSz"))
        return {
            "cols": int(cols.get(_w("num"), "1")) if cols is not None else 1,
            "space": int(cols.get(_w("space"), "0")) if cols is not None else 0,
            "type": typ.get(_w("val")) if typ is not None else "nextPage",
            "pgMar": {k.split("}")[1]: int(v) for k, v in mar.attrib.items()} if mar is not None else {},
            "pgSz": {k.split("}")[1]: int(v) for k, v in sz.attrib.items()} if sz is not None else {},
        }

    for c in d.element.body:
        if c.tag == _w("p"):
            styles.append(style_of(c))
            sp = c.find(f"{_w('pPr')}/{_w('sectPr')}")
            if sp is not None:
                out.append({**info(sp), "styles": styles})
                styles = []
        elif c.tag == _w("tbl"):
            styles.append("<table>")
        elif c.tag == _w("sectPr"):
            out.append({**info(c), "styles": styles})
    return out


def display_equations(d) -> list:
    return [p for p in d.element.body.iter(_w("p")) if style_of(p) == "DisplayEquation"]

