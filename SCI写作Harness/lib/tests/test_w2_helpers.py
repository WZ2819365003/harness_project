"""W2（LaTeX→Word 导出与回收）测试的共用助手——**本文件没有测试用例**。

以 `test_w2_` 开头只是为了落在 W2 的文件所有权里（计划 §3）；`conftest.py` 的 `w2_*` 夹具从这里取函数。

夹具工程 = `fixtures/tex/`（2D 的最小可编译 IEEEtran 工程）的**副本**，再补上 Word 导出要覆盖的东西
（原件不动）：每段一个 `% @P` 标记、一个带 `\\label` 的编号公式与 `\\eqref`、同时引两篇文献的 `\\cite{a,b}`、
一条方法事实 `\\MF{…}`（新建 `config/method_facts.json` → `paper/method_facts.tex`）、节标签与 `\\ref`。
然后真跑 `build_main_tex` → `compile_paper`（tectonic）→ `export_docx`（pandoc）。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Callable

from test_2d_helpers import TEX_FIXTURE, build_and_compile, project_env, run

__all__ = [
    "W2_FACTS",
    "patch_fixture",
    "make_exported_base",
    "export",
    "check",
    "word_diff",
    "rules",
    "findings",
    "docx_path",
    "record_path",
    "read_record",
    "mutate_docx",
    "snapshot",
]

W2_FACTS = {
    "version": 1,
    "facts": [
        {"fact_id": "td.window_days", "category": "hyperparameter", "name": "夹具 · 演示窗口长度（SYNTHETIC）",
         "value": "28", "unit": "days"},
    ],
    "note": "W2 夹具（SYNTHETIC）：只为 Word 导出测 \\MF 渲染。",
}

ABSTRACT = r"""% 摘要：check_limits 按「去注释、去命令」后的词数数这里。
% @P abs.p1
This fixture exercises the assembly and compilation gates of the writing harness.
It contains two short sections, one figure drawn with matplotlib and two
bibliography entries. The demonstration model reaches an error of
\EV{td.demo.mape} on a synthetic series, which is reported only to show that
evidence macros survive the compilation.
"""

INTRODUCTION = r"""\section{Introduction}
\label{sec:intro}
% @P intro.p1
Short-term load forecasting supports the daily operation of power systems, and
probabilistic formulations have become common in recent practice~\cite{hong2016probabilistic}.
This document is not a paper: it is a small, fully synthetic project whose only
purpose is to be compiled by the harness and inspected by the assembly, limit,
layout and anonymization gates.

% @P intro.p2
The demonstration error is the mean absolute percentage error
\begin{equation}
e = \frac{1}{n}\sum_{t=1}^{n}\left|\frac{y_{t}-\hat{y}_{t}}{y_{t}}\right|,
\label{eq:mape}
\end{equation}
computed over a window of \MF{td.window_days} days; Section~\ref{sec:exp} reports it through
\eqref{eq:mape}, following the usual accuracy measures~\cite{hyndman2006another,hong2016probabilistic}.
"""

EXPERIMENTS = r"""\section{Experiments}
\label{sec:exp}
% @P exp.p1
Fig.~\ref{fig:demo} shows the synthetic series used in the demonstration. The
model error, measured with the usual scale-dependent accuracy
measures~\cite{hyndman2006another}, is \EV[decimal_2]{td.demo.mape}.
\begin{figure}[!t]
\centering
\includegraphics[width=0.9\columnwidth]{fig_demo}
\caption{Synthetic demonstration series drawn for the compilation fixture.}
\label{fig:demo}
\end{figure}
The figure is inserted at nine tenths of the column width, so its effective font
size stays above the seven point floor required by the layout gate.
"""


def patch_fixture(root: Path) -> Path:
    """把 2D 夹具副本改成 W2 要的样子（只改副本）。"""
    sec = root / "paper" / "sections"
    (sec / "abstract.tex").write_text(ABSTRACT, encoding="utf-8")
    (sec / "introduction.tex").write_text(INTRODUCTION, encoding="utf-8")
    (sec / "experiments.tex").write_text(EXPERIMENTS, encoding="utf-8")
    (root / "config" / "method_facts.json").write_text(json.dumps(W2_FACTS, ensure_ascii=False, indent=2),
                                                     encoding="utf-8")
    return root


def make_exported_base(dst: Path) -> Path:
    """复制 2D 夹具、补 W2 内容、生成 method_facts.tex、编译、导出（会话级复用）。"""
    root = dst / "w2_tex"
    shutil.copytree(TEX_FIXTURE, root)
    patch_fixture(root)
    code, res = run("build_method_facts_tex", root=root)
    assert code == 0, res
    code, res = build_and_compile(root)
    assert code == 0, f"W2 夹具编译失败：{json.dumps(res, ensure_ascii=False)[:2000]}"
    code, res = export(root)
    assert code == 0, f"W2 夹具导出失败：{json.dumps(res, ensure_ascii=False)[:3000]}"
    return root


def export(root: Path, *extra: str) -> tuple[int, dict]:
    return run("export_docx", list(extra), root=root)


def check(root: Path) -> tuple[int, dict]:
    return run("check_docx", root=root)


def word_diff(root: Path, edited: Path, *extra: str) -> tuple[int, dict]:
    return run("word_diff", ["--edited", str(edited), *extra], root=root)


def rules(result: dict) -> list[str]:
    return [f["rule"] for f in result["findings"]]


def findings(result: dict, rule: str) -> list[dict]:
    return [f for f in result["findings"] if f["rule"] == rule]


def docx_path(root: Path) -> Path:
    return root / "输出" / "可编辑稿" / "paper_editable.docx"


def record_path(root: Path) -> Path:
    return root / "build" / "docx" / "export_record.json"


def read_record(root: Path) -> dict[str, Any]:
    return json.loads(record_path(root).read_text(encoding="utf-8"))


def mutate_docx(root: Path, fn: Callable[[Any], None], *, resign: bool = True, dst: Path | None = None) -> Path:
    """用 python-docx 打开导出的 docx、交给 `fn` 改、存回（或存到 `dst`）。

    `resign=True`：把导出记录里的 `docx_sha` 改成新文件的摘要——模拟「导出器自己产出了这样的 docx」，
    这样测的是内容规则本身，不被 `docx_stale` 盖住。
    """
    import docx

    from pdf_kit.compile_log import sha256_file

    src = docx_path(root)
    d = docx.Document(str(src))
    fn(d)
    out = dst or src
    d.save(str(out))
    if resign and dst is None:
        rec = read_record(root)
        rec["docx_sha"] = sha256_file(out)
        record_path(root).write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def snapshot(root: Path, sub: str = "") -> dict[str, bytes]:
    base = root / sub if sub else root
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(base.rglob("*")) if p.is_file()}


def env(root: Path):
    return project_env(root)
