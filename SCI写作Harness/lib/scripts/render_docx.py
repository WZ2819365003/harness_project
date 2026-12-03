#!/usr/bin/env python3
"""render_docx.py —— **Markdown 正文 + 样式参数文件 → Word**（W5）。不依赖 LaTeX：任给一份符合约定的 md 即可。

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/render_docx.py \\
        --md <paper.md> --style assets/word_styles/ieee_transactions.json --out <paper.docx> \\
        [--geometry build/docx/layout_geometry.json | --pdf build/paper.pdf]

1. 读样式参数文件（`docx_kit.word_style`）：`layout = ieee` 要版心几何——`--geometry` 给的实测几何 > `--pdf` 现量
   （样式 `geometry.source = measure_from_pdf` 时）> 样式文件的固定几何；`single` 不用几何。
2. 由样式文件**现生成** reference.docx（`make_reference_docx`）→ `pandoc -f markdown-smart -t docx --lua-filter harness.lua`
   → ieee 版式跑 `ieee_layout` 双栏后处理（`docx_kit.markdown.render_markdown`，`export_docx.py` 用的是同一个函数）。
3. 出稿后自检（只读）：残留命令、md 里每个 `[]{#P_<id>}` 都成了书签、ieee 版式的四条（双栏、几何、原生编号公式、式号序列）。

md 的约定写法（`export_docx.py` 生成的 `paper.md` 就是这样；手写照抄）：

| 写法 | 含义 |
|---|---|
| YAML 头 `title:` / `author:` | 题目 / 作者（通栏） |
| `::: abstract` … `:::`、`::: index-terms` … `:::` | 摘要 / Index Terms 段（「Abstract—」标签由样式文件加） |
| `# I. Introduction {#sec:intro}`、`## A. …`、`### 1) …` | 节标题（编号是文字，自己写） |
| `[]{#P_<id>}` 段首 | 段落书签（`word_diff` 对齐用） |
| `$$ … $$ {#eq:3}` | 带号陈列公式（式号 = 3）；多行 `\\begin{align} … \\tag{4} \\\\ … \\tag{5} \\end{align}` |
| `![Fig. 1. 题注](图.png){#fig:x width="3.15in"}` | 图（宽度以 IEEE 栏宽 3.5 in 为基准折算到实际栏宽） |
| `::: wide` … `:::` | 跨栏图表（单栏节） |
| 表 + `: TABLE I. 题注` | 表（三线表、表题在上） |
| `[Short]{.dropcap}-term …` | 首字下沉 |
| `# References {#harness-references}` + 编号列表 | 参考文献（每条 → 「[n] 正文」悬挂缩进） |
| 正文 `[n]` | 引用编号（纯文字） |

| rule | severity | 什么时候 |
|---|---|---|
| `docx_unresolved_command` | block | docx 文字里残留 `\\命令` 或 `??` |
| `docx_bookmark_missing` | block | md 里的 `[]{#P_<id>}` 没成为 docx 书签 |
| `docx_not_two_column` / `docx_geometry_mismatch` / `docx_equation_number_misaligned` | block | ieee 版式的版式四条（同 `check_docx`；期望几何 = 本次所用几何，式号序列 = md 里的式号） |
| `layout_geometry_nominal` | warn | 给了 `--pdf` 但量不出双栏版心：按样式文件的固定几何排 |
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from docx_kit import markdown as MD  # noqa: E402
from docx_kit import word_style as WS  # noqa: E402
from docx_kit.checks import ieee_layout_findings, residual_commands  # noqa: E402
from docx_kit.docx_read import read_docx  # noqa: E402
from docx_kit.geometry import MeasureError, measure_pdf, read_geometry  # noqa: E402

__all__ = ["md_equation_numbers", "main"]

_EQ_MARK_RE = re.compile(r"\{#eq:([\w.\-]+)\}|\\tag\s*\{\s*([^{}]*?)\s*\}")


def md_equation_numbers(md_text: str) -> list[str]:
    """md 里的式号（`{#eq:n}` 与 `\\tag{n}`，文档顺序）→ `["(1)", …]`。"""
    return [f"({a or b})" for a, b in _EQ_MARK_RE.findall(md_text)]


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--md", required=True, help="Markdown 正文（约定写法见本脚本说明）")
    parser.add_argument("--style", default=str(WS.IEEE_STYLE),
                        help=f"样式参数文件（缺省 {WS.style_label(WS.IEEE_STYLE)}）")
    parser.add_argument("--out", required=True, help="输出 docx")
    g = parser.add_mutually_exclusive_group()
    g.add_argument("--geometry", default=None, help="ieee 版式：版心几何 JSON（export_docx 写的 layout_geometry.json）")
    g.add_argument("--pdf", default=None, help="ieee 版式：从这份 PDF 现量版心（样式 geometry.source = measure_from_pdf 时）")
    parser.add_argument("--resource-path", action="append", default=[], metavar="DIR",
                        help="找图片的额外目录（缺省只找 md 所在目录）")
    parser.add_argument("--pandoc", default=None, help="pandoc 可执行文件（缺省 PATH；或设 PANDOC_BIN）")
    parser.add_argument("--timeout", type=int, default=300, help="pandoc 超时秒数（缺省 300）")


def main(args: argparse.Namespace) -> GateResult:
    from scripts.export_docx import find_pandoc

    result = GateResult(target=args.target)
    md = Path(args.md)
    if not md.is_file():
        raise FileNotFoundError(f"没有 md：{md}")
    style_path = Path(args.style)
    style = WS.load_style(style_path)
    out = Path(args.out)
    pandoc = find_pandoc(args.pandoc)

    geom = None
    if style["layout"] == "ieee":
        if args.geometry:
            geom = read_geometry(Path(args.geometry))
            if geom is None:
                raise FileNotFoundError(f"没有几何文件 {args.geometry}")
        elif args.pdf and WS.geometry_source(style) == "measure_from_pdf":
            try:
                geom = measure_pdf(Path(args.pdf))
            except MeasureError as exc:
                result.add(Finding(file=str(args.pdf), line=0, rule="layout_geometry_nominal", severity="warn",
                                   message=f"量不出 {args.pdf} 的双栏版心（{exc}）：按样式文件的固定几何排"))
        if geom is None:
            geom = WS.fixed_geometry(style)

    rep = MD.render_markdown(md, style_path, out, pandoc=pandoc, geometry=geom,
                             resource_paths=[Path(p) for p in args.resource_path], timeout=args.timeout)
    for w in rep["warnings"]:
        result.add(Finding(file=str(md), line=0, rule="pandoc_warning", severity="warn", message=w[:300]))

    # —— 自检（只读）——
    md_text = md.read_text(encoding="utf-8")
    view = read_docx(out)
    for lo in residual_commands(view):
        result.add(Finding(file=str(out), line=0, rule="docx_unresolved_command", severity="block",
                           message=f"docx 文字里残留 {lo.text!r}（…{lo.context}…）", extra={"text": lo.text}))
    for anchor in MD.md_anchors(md_text):
        if anchor not in view.bookmarks:
            result.add(Finding(file=str(md), line=0, rule="docx_bookmark_missing", severity="block",
                               message=f"md 里的段落锚点 {anchor} 在 docx 里没成为书签", extra={"bookmark": anchor}))
    if style["layout"] == "ieee":
        for f in ieee_layout_findings(out, str(out), geom, md_equation_numbers(md_text)):
            result.add(f)
    if not args.json:
        print(json.dumps({"docx": str(out), "layout": rep["layout"], "style": rep["style"]["path"],
                          "geometry_measured": rep["geometry_measured"],
                          "ieee_layout": {k: v for k, v in (rep["ieee_layout"] or {}).items() if k != "word_params"}},
                         ensure_ascii=False))
    return result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="Markdown 正文 + 样式参数文件 → Word（不依赖 LaTeX；出稿后自检）",
        prog="render_docx.py",
        add_arguments=_add_arguments,
    )
