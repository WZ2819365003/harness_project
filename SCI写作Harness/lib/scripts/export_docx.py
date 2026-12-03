#!/usr/bin/env python3
"""export_docx.py —— 把论文导出成**可编辑的 Word 稿**（W2 · LaTeX→Word；W5 · Word = Markdown + 样式参数 + 脚本）。

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/export_docx.py [--layout ieee|single] [--from-flat]

**S6 的后置构建器**（W5，阶段表 `post_pass_builders`）：每次 S6 编译通过都自动重出 Word 稿与 Markdown 中间稿，
内含 `check_docx`——不合格退 2（runner 记 `builder_failed`，S6 FAIL）。先跑过 `compile_paper.py`
（它把 BibTeX 的 `main.bbl` 复制到 `build/main.bbl`，参考文献编号只认它）。

    export_docx = flatten(tex → flat.tex) → tex_to_markdown(flat.tex → paper.md) → render_docx(paper.md + 样式参数文件) → check_docx

1. `docx_kit.flatten`：`paper/main.tex` → `build/docx/flat.tex`（`\\EV`/`\\EVd`/`\\MF` 渲染成最终文字、`\\cite` → `[n]`、
   IEEE 编号、每个 `% @P` 段首一个 `\\label{P_<id>}` 书签锚点；认不得的命令 → 报错清单，退 2，一个字节不写）。
   `--from-flat`：不重新展平，直接转手工修过的 `build/docx/flat.tex`（记录标 `from_flat: true`）。
2. 图：`flat.tex` 里的 `x.png` 在 `\\graphicspath` 目录里找；只有 `x.pdf` 的，用 poppler 以 600 dpi 画到 `build/docx/figures/`。
3. **Markdown 中间稿**：`docx_kit.markdown.tex_to_markdown` → `build/docx/paper.md`（约定写法见 `lib/docx_kit/to_markdown.lua`
   与 skill「Word导出与回收」），另发布一份到 `输出/可编辑稿/paper.md`（图片路径改成相对它自己）。
4. **样式参数文件**（`--layout`）：`ieee` = 期刊画像的 `word_style`（TII：`assets/word_styles/ieee_transactions.json`；
   画像没写 → 缺省 IEEE 样式并记 warn `word_style_default`）；`single` = `assets/word_styles/single_column.json`。
   几何：样式 `geometry.source = measure_from_pdf` → 从 `build/paper.pdf` **实测**版心（量不出 → 样式文件的固定几何 + warn
   `layout_geometry_nominal`）；`fixed` → 样式文件的固定几何。写 `build/docx/layout_geometry.json`（ieee）。
5. **渲染**：`docx_kit.markdown.render_markdown`（= `lib/scripts/render_docx.py` 的同一个函数）：由样式文件现生成
   reference.docx → pandoc md → docx → ieee 版式的双栏后处理。pandoc 报「Could not convert TeX math」「Could not fetch
   resource」→ 报错退 2、不发布。
6. 发布：`输出/可编辑稿/<paper_editable.docx | paper_editable_single.docx>` + `paper.md` + `README.md`；原件留一份
   `build/docx/paper_editable.orig.docx`（`word_diff` 的对照基线）；按书签切出的段落文字 → `build/docx/export_segments.json`。
   `输出/可编辑稿/paper.md` 若在上次导出后被人改过（sha 与记录不符）→ 先另存为 `paper.edited-<时间>.md` 再覆盖，记 warn `md_edited_preserved`。
7. 记录 `build/docx/export_record.json`：版式、样式文件（路径、sha）、输入摘要（`docx_kit.record.export_inputs`）、pandoc 版本、
   md 与 docx 摘要、段落/书签/渲染值、图、统计、来源 PDF 摘要、几何与版式后处理报告。**只记最近一次导出**。
8. `check_docx`（进程内，同一套规则）：它的 findings 并入本结果。

| rule | severity | 什么时候 |
|---|---|---|
| `compile_stale` | warn | 编译记录的输入 ≠ 当前稿（参考文献编号来自上一次编译；改过稿先重编） |
| `bbl_mismatch` | warn | `build/main.bbl` 的摘要 ≠ 编译记录里的 `bbl_sha` |
| `flatten_warning` | warn | 展平时的提示（空段、未解析的 `\\ref` 等），逐条 |
| `pandoc_warning` | warn | pandoc 的其他警告，逐条 |
| `layout_geometry_nominal` | warn | ieee 版式、样式要实测，但量不出编译 PDF 的版心：按样式文件的固定几何排 |
| `word_style_default` | warn | 期刊画像没有 `word_style` 字段：用缺省 IEEE 样式 |
| `md_edited_preserved` | warn | 发布目录里的 `paper.md` 被人改过：另存后再覆盖 |
| `check_docx` 的各条 | block | 见 `check_docx.py`（如 `docx_unresolved_command`：docx 文字里残留 `\\命令` 或 `??`） |

**不写回 LaTeX**：Word / md 里的改动由 `word_diff.py` 出报告，人照报告改 `.tex`；数字先进台账。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from core.store import atomic_write_json, atomic_write_text  # noqa: E402
from docx_kit import bbl as B  # noqa: E402
from docx_kit import markdown as MD  # noqa: E402
from docx_kit import record as R  # noqa: E402
from docx_kit import word_style as WS  # noqa: E402
from docx_kit.docx_read import read_docx, segments  # noqa: E402
from docx_kit.geometry import MeasureError, measure_pdf, write_geometry  # noqa: E402
from docx_kit.flatten import (  # noqa: E402
    FlattenError,
    flatten,
    load_ev_map,
    load_mf_map,
    paragraph_infos,
    scan_sources,
)
from pdf_kit import compile_log as CL  # noqa: E402

__all__ = ["PANDOC_BIN_ENV", "RASTER_DPI", "ExportError", "find_pandoc", "pandoc_version", "prepare_figures",
           "parse_pandoc_log", "docx_stats", "LAYOUT_LABELS", "LAYOUT_LOSSES", "main"]

PANDOC_BIN_ENV = "PANDOC_BIN"
RASTER_DPI = 600
parse_pandoc_log = MD.parse_pandoc_log
_FLAT_GRAPHICS_RE = re.compile(r"\\includegraphics\s*(?:\[[^\]]*\])?\s*\{([^{}]*)\}")


class ExportError(RuntimeError):
    """导出失败（pandoc 缺失/报错、图找不到）。消息里带逐条清单。"""


def find_pandoc(explicit: str | None = None) -> str:
    cand = explicit or os.environ.get(PANDOC_BIN_ENV, "").strip()
    if cand:
        if Path(cand).is_file() and os.access(cand, os.X_OK):
            return cand
        raise FileNotFoundError(f"pandoc 不是可执行文件：{cand}")
    found = shutil.which("pandoc")
    if not found:
        raise FileNotFoundError("找不到 pandoc（PATH 里没有）。macOS：brew install pandoc；或设 PANDOC_BIN=<可执行文件>")
    return found


def pandoc_version(binary: str) -> str:
    proc = subprocess.run([binary, "--version"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    first = (proc.stdout or "").strip().splitlines()
    return first[0] if first else "unknown"


def prepare_figures(root: Path, flat_text: str, fig_dirs: list[Path], raster_dir: Path) -> list[dict[str, Any]]:
    """`flat.tex` 里引用的每张图 → 用到的文件（PNG 原件，或 PDF 栅格化出的 600 dpi PNG）。找不到 → `ExportError`。"""
    from pdf_kit.common import run_pdftoppm

    out: list[dict[str, Any]] = []
    missing: list[str] = []
    rootr = Path(root).resolve()
    for name in _FLAT_GRAPHICS_RE.findall(flat_text):
        name = name.strip()
        hit = next((d / name for d in fig_dirs if (d / name).is_file()), None)
        if hit is not None:
            out.append({"name": name, "source": _rel(hit, rootr), "rasterized": False,
                        "sha256": R.sha256_file(hit), "file": str(hit.resolve())})
            continue
        stem = Path(name).stem
        pdf = next((d / f"{stem}.pdf" for d in fig_dirs if (d / f"{stem}.pdf").is_file()), None)
        if pdf is None:
            missing.append(name)
            continue
        raster_dir.mkdir(parents=True, exist_ok=True)
        made = run_pdftoppm(pdf, raster_dir / f"_{stem}", dpi=RASTER_DPI, first=1, last=1)
        if not made:
            missing.append(f"{name}（{_rel(pdf, rootr)} 栅格化失败）")
            continue
        dst = raster_dir / f"{stem}.png"
        shutil.move(str(made[0]), dst)
        out.append({"name": name, "source": _rel(pdf, rootr), "rasterized": True, "dpi": RASTER_DPI,
                    "png": _rel(dst, rootr), "sha256": R.sha256_file(dst), "file": str(dst.resolve())})
    if missing:
        raise ExportError("图找不到（查过 " + ", ".join(str(d) for d in fig_dirs) + "）：" + "；".join(missing))
    return out


def _rel(p: Path, rootr: Path) -> str:
    p = p.resolve()
    return p.relative_to(rootr).as_posix() if p.is_relative_to(rootr) else str(p)


def docx_stats(view, pid_by_bookmark: dict[str, str]) -> dict[str, int]:
    return {
        "paragraphs": view.paragraphs,
        "nonempty_paragraphs": sum(1 for b in view.blocks if b.kind == "p" and b.text.strip()),
        "tables": view.tables,
        "equations_omath": view.omath,
        "equations_display": view.omath_para,
        "images": view.images,
        "references": len(view.styled("Bibliography")),
        "paragraph_bookmarks": sum(1 for n in view.bookmarks if n in pid_by_bookmark),
    }


def _compile_info(root: Path) -> dict[str, Any]:
    try:
        rec = CL.read_record(root)
    except ValueError:
        rec = None
    if rec is None:
        return {"pdf_sha": None, "when": None, "bbl_sha": None, "inputs_match": None}
    diff = CL.diff_inputs(rec.get("inputs") or [], CL.compile_inputs(root))
    return {
        "pdf_sha": rec.get("pdf_sha"),
        "when": rec.get("when"),
        "mode": rec.get("mode"),
        "bbl_sha": rec.get("bbl_sha"),
        "inputs_match": not any(diff.values()),
        "diff": diff,
    }


README_TEMPLATE = """# 可编辑稿（Word + Markdown）

> 由 `lib/scripts/export_docx.py` 生成（S6 每次编译通过自动重出）——**这是导出件，不是真源**。真源仍是
> `paper/sections/*.tex`、证据台账（`evidence/`）与方法事实表（`config/method_facts.json`）。重导会覆盖本目录下的
> `{docx_name}` 与 `paper.md`。

| 项 | 值 |
|---|---|
| 导出时间 | {when} |
| 版式 | {layout_label} |
| 样式参数文件 | `{style_path}`（`{style_id}`，sha256 `{style_sha}`） |
| 来源 PDF | `build/paper.pdf` sha256 `{pdf_sha}`（编译于 {compiled}；{compile_state}） |
| 本 docx | `{docx_name}` sha256 `{docx_sha}` |
| Markdown 中间稿 | `paper.md` sha256 `{md_sha}` |
| 工具 | {pandoc}；python-docx {python_docx}；reference.docx 由样式参数文件现生成 |
| 统计 | 段落 {paragraphs}（非空 {nonempty}）、公式 {omath}（陈列 {display}）、图 {images}、表 {tables}、参考文献 {refs} 条、段落书签 {bookmarks} 个 |

## 三样东西

**Word = `paper.md`（正文）+ 样式参数文件（全部版式数值）+ `lib/scripts/render_docx.py`（脚本）。**

- 改 Word 里的字 → 见下「怎么用」；
- 只想换版式（字号、栏距、题注……）→ 改一份样式参数文件的副本，用 `render_docx.py --md paper.md --style <副本> --out x.docx` 出稿；
- 手写或改过的 md 出 Word（不经 LaTeX）→ 同上命令；md 的约定写法见 skill「Word导出与回收」。

## 怎么用

1. **复制一份再改**（例如 `paper_editable_审稿人A.docx`、`paper_我的修改.md`）。原件留着别动：`check_docx` 把改过的原件判成
   `docx_stale`，`word_diff` 的对照基线是 `build/docx/paper_editable.orig.docx`（最近一次导出的原件）。
2. 在 Word 里改文字，可以开「修订」（按「接受全部修订」后的文字比对）。每个段落开头有一个书签 `P_<段 id>`
   （插入 → 书签 里能看到；文件 → 选项 → 高级 → 勾「显示书签」后段首有灰色标记）——**别删段首**，书签丢了这一段就对不回 LaTeX，只能在报告里单列。
   md 里对应的是段首的 `[]{{#P_<段 id>}}`，同样别删。
3. 改完出报告：
   `uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/word_diff.py --edited <你改过的.docx>`
   → `台账/word_diff/<时间>.md`（逐段：原文、改后、差异高亮；书签丢失的段单列）。改的是 md：先 `render_docx.py` 出 docx 再跑 `word_diff`。
4. 回收：照报告**手工**改 `paper/sections/*.tex`，再走 S5→S6。报告里标 ⚠ 的**新数字**不能直接敲进 `.tex`：
   结果类先登记 `evidence/ledger_spec.json` → `build_ledger` → `build_evidence_tex`，正文写 `\\EV{{键}}`；
   参数类先登记 `config/method_facts.json` → `build_method_facts_tex`，正文写 `\\MF{{fact_id}}`。

**为什么不自动写回 LaTeX**：Word / md 里的数字只是文字，写回就绕开了证据台账这道防火墙（`check_numbers` 只认宏，
手敲数字进 `.tex` 会被拦，靠「自动写回」把它们塞回去等于替防火墙开后门）；而且 Word 的段落、公式、交叉引用
与 LaTeX 源不是一一对应的，自动合并会悄悄改坏宏、标签与式号。

## 已知转换损失（与审阅稿 PDF 的差别）

{layout_losses}
- 节号、图号、表号、式号、`\\ref` 都是导出时按 IEEE 口径算好的**纯文字**（节/图/表的 `\\ref` 是可点的内部链接），
  Word / md 里增删图表或小节**不会自动重编号**。
- 引用 `[n]` 与参考文献表是纯文字（编号取自 `build/main.bbl`），不是 Word 的引文域；参考文献条目格式照 IEEEtran.bst 的输出，
  小型大写、`\\url` 断行等细节不保留。
- review 水印不进 Word。
- `\\EV` / `\\MF` 宏在 Word / md 里是**已渲染的数字文字**，与宏的联系只保留在导出记录里（`build/docx/export_record.json`）。
"""

LAYOUT_LABELS = {
    "ieee": "IEEE 双栏（`--layout ieee`，缺省）：版心几何实测自 `build/paper.pdf`（`build/docx/layout_geometry.json`），其余版式数值取样式参数文件",
    "single": "单栏直排（`--layout single`，样式参数文件 `assets/word_styles/single_column.json`）",
}

LAYOUT_LOSSES = {
    "ieee": """- **版式高度一致、断行不一致**：页面、页边距、栏宽、栏间距、字号、行距按编译 PDF 实测；标题区通栏、摘要起双栏、
  页眉页码、自动断字、节标题小型大写、表题在上的三线表、参考文献悬挂缩进都照 IEEEtran 做了。但 Word 与 TeX 是两套
  排版引擎，**逐行断行、断字、分页不会一样**；用 `lib/scripts/compare_layout.py` 看 Word 实际渲染与 LaTeX 的几何差和并排对比图。
- **浮动体就地放置**：LaTeX 把 `[!t]` 图表浮到栏顶，Word 里图表留在源里出现的位置（题注跟着图/表走）。`figure*`/`table*`
  用连续分节符切出单栏节放在原位（LaTeX 放到下一页顶），分节符前的双栏文字会被 Word 平衡分栏。
- **陈列公式**是 Word 原生带编号陈列公式（`式子#(n)`：按陈列尺寸排、式号右对齐，OMML 可编辑；`align` 多行各带号）。
  一栏放不下的长式在导出时断成两行（LaTeX 是整式一行、式号落到下一行）。**Word 里改公式时别删行末的式号 `#(n)`。**
  公式字体是 Word 的 Cambria Math（LaTeX 是 Computer Modern），数学字形不同；用 LibreOffice 打开时原生编号可能显示不对，以 Word 为准。
- 作者脚注（`\\thanks`）是带编号的 Word 脚注（IEEEtran 不编号）。""",
    "single": """- 单栏、Letter 页面；不是 IEEEtran 双栏版式（要双栏用缺省的 `--layout ieee`）。图按 PDF 里的物理宽度放（`\\columnwidth` = 3.5 in），浮动体就地放置。
- 公式是 Word 原生公式（OMML），式号以 `(n)` 写在公式末尾（不是右对齐的题注域）；`\\eqref` 是纯文字 `(n)`。
- 标题、作者、摘要、Index Terms 用 Word 段落样式近似 IEEE 版式。""",
}


def _geometry(root: Path, F: dict[str, Path], style: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """版心几何：样式要实测就量 `build/paper.pdf`；量不出或样式写 fixed → 样式文件的固定几何（+ 说明）。"""
    fixed = WS.fixed_geometry(style)
    if WS.geometry_source(style) == "fixed":
        return fixed, None
    pdf = F["pdf"]
    if not pdf.is_file():
        return fixed, "没有 build/paper.pdf（先跑 compile_paper.py）：Word 版式按样式文件的固定几何排，未实测"
    try:
        geom = measure_pdf(pdf)
    except MeasureError as exc:
        return fixed, f"量不出 build/paper.pdf 的双栏版心（{exc}）：Word 版式按样式文件的固定几何排"
    geom["source"] = _rel(pdf, root.resolve())
    return geom, None


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--layout", choices=R.LAYOUTS, default="ieee",
                        help="版式：ieee（缺省，IEEE 双栏，样式 = 期刊画像的 word_style，发布 paper_editable.docx）或 "
                             "single（单栏直排，样式 single_column.json，发布 paper_editable_single.docx）")
    parser.add_argument("--from-flat", action="store_true",
                        help="不重新展平：直接转 build/docx/flat.tex（手工修过 flat 时用；记录标 from_flat）")
    parser.add_argument("--pandoc", default=None, help=f"pandoc 可执行文件（缺省 PATH；或设 {PANDOC_BIN_ENV}）")
    parser.add_argument("--timeout", type=int, default=300, help="每次 pandoc 调用的超时秒数（缺省 300）")


def _publish_md(root: Path, F: dict[str, Path], prev: dict[str, Any] | None, result: GateResult) -> str:
    """`build/docx/paper.md` → `输出/可编辑稿/paper.md`（图片路径改成相对它自己）；被人改过的旧稿先另存。返回发布件 sha。"""
    dst = F["md_out"]
    old_sha = ((prev or {}).get("markdown") or {}).get("published_sha256")
    if dst.is_file() and old_sha and R.sha256_file(dst) != old_sha:
        keep = dst.with_name(f"paper.edited-{datetime.now().strftime('%Y%m%dT%H%M%S')}.md")
        shutil.copyfile(dst, keep)
        result.add(Finding(
            file=dst.relative_to(root).as_posix(), line=0, rule="md_edited_preserved", severity="warn",
            message=f"paper.md 在上次导出后被改过：已另存为 {keep.name} 再覆盖（md 是导出件，改动请照 word_diff 报告回收到 .tex）",
            extra={"saved_as": keep.relative_to(root).as_posix()},
        ))
    text = MD.relink_images(F["md"].read_text(encoding="utf-8"), F["md"].parent, dst.parent)
    dst.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(dst, text)
    return R.sha256_file(dst)


def main(args: argparse.Namespace) -> GateResult:
    t0 = time.monotonic()
    root = paths.data_root()
    F = R.files(root)
    result = GateResult(target=args.target)
    layout = getattr(args, "layout", None) or "ieee"
    style_path, style_note = WS.style_for_layout(root, layout)
    style = WS.load_style(style_path)
    if style["layout"] != layout:
        raise WS.StyleError(f"--layout {layout} 用的样式 {WS.style_label(style_path)} 是 layout={style['layout']!r}")
    if style_note:
        result.add(Finding(file="config/paper.json", line=0, rule="word_style_default", severity="warn",
                           message=style_note))
    out_docx = R.docx_for(root, layout)
    out_rel = out_docx.relative_to(root).as_posix()
    pandoc = find_pandoc(getattr(args, "pandoc", None))
    pver = pandoc_version(pandoc)
    try:
        prev = R.read_record(root)
    except ValueError:
        prev = None

    # —— 1. 展平（或沿用手工修过的 flat.tex）——
    scan = scan_sources(root)
    if scan.problems and args.from_flat:
        raise FlattenError(scan.problems)
    ev, mf = load_ev_map(root), load_mf_map(root)
    F["build"].mkdir(parents=True, exist_ok=True)
    flat_warnings: list[str] = []
    if args.from_flat:
        if not F["flat"].is_file():
            raise FileNotFoundError("--from-flat：build/docx/flat.tex 不存在（先不带 --from-flat 导出一次）")
        flat_text = F["flat"].read_text(encoding="utf-8")
        entries = B.read_bbl(F["bbl"]) if F["bbl"].is_file() else []
        paragraphs = paragraph_infos(root, scan, ev, mf)
        display_equations = scan.display_equations
        citations: dict[str, int] = {}
    else:
        fr = flatten(root)
        flat_text = fr.text
        atomic_write_text(F["flat"], flat_text)
        entries, paragraphs = fr.references, fr.paragraphs
        display_equations, citations = fr.display_equations, fr.citations
        flat_warnings = fr.warnings
    for w in flat_warnings:
        f, _, rest = w.partition(": ")
        file, _, line = f.rpartition(":")
        result.add(Finding(file=file or f, line=int(line) if line.isdigit() else 0, rule="flatten_warning",
                           severity="warn", message=rest or w))

    # —— 2. 图 ——
    figures = prepare_figures(root, flat_text, scan.figure_dirs, F["figures"])
    md_dir = F["md"].parent
    image_map = {f["name"]: Path(os.path.relpath(f["file"], md_dir.resolve())).as_posix() for f in figures}

    # —— 3. flat.tex → paper.md ——
    try:
        to_md = MD.tex_to_markdown(F["flat"], F["md"], pandoc=pandoc, image_map=image_map, timeout=args.timeout)
    except MD.RenderError as exc:
        raise ExportError(str(exc)) from exc

    # —— 4. 几何（ieee）——
    geom = None
    layout_rec: dict[str, Any] = {}
    if style["layout"] == "ieee":
        geom, note = _geometry(root, F, style)
        if note:
            result.add(Finding(file="build/paper.pdf", line=0, rule="layout_geometry_nominal", severity="warn",
                               message=note))
        write_geometry(F["geometry"], geom)

    # —— 5. paper.md + 样式参数文件 → docx ——
    tmp_out = F["build"] / "paper_editable.docx"
    if tmp_out.exists():
        tmp_out.unlink()
    try:
        rendered = MD.render_markdown(F["md"], style_path, tmp_out, pandoc=pandoc, geometry=geom,
                                      timeout=args.timeout)
    except MD.RenderError as exc:
        raise ExportError(str(exc)) from exc
    F["pandoc_log"].write_text(to_md["stderr"] + rendered["pandoc_stderr"], encoding="utf-8")
    for w in [*to_md["warnings"], *rendered["warnings"]]:
        result.add(Finding(file="build/docx/pandoc.log", line=0, rule="pandoc_warning", severity="warn",
                           message=w.replace("\n", " ")[:300]))
    if style["layout"] == "ieee":
        layout_rec = {
            "geometry": {"file": "build/docx/layout_geometry.json", "sha256": R.sha256_file(F["geometry"]),
                         "measured": bool(geom.get("measured")), "source": geom.get("source"),
                         "source_sha256": geom.get("source_sha256")},
            "ieee_layout": rendered["ieee_layout"],
        }

    # —— 6. 读回、发布 ——
    pid_by_bm = {p.bookmark: p.paragraph_id for p in paragraphs}
    view = read_docx(tmp_out)
    F["out_dir"].mkdir(parents=True, exist_ok=True)
    shutil.copyfile(tmp_out, F["orig"])
    shutil.copyfile(tmp_out, out_docx)
    tmp_out.unlink()
    md_pub_sha = _publish_md(root, F, prev, result)
    segs = segments(view, pid_by_bm)
    atomic_write_json(F["segments"], {
        "version": 1,
        "docx_sha": R.sha256_file(F["orig"]),
        "segments": [{"key": s.key, "bookmark": s.bookmark, "text": s.text} for s in segs.values()],
    })
    stats = docx_stats(view, pid_by_bm)
    docx_sha = R.sha256_file(out_docx)
    comp = _compile_info(root)
    if comp["inputs_match"] is False:
        result.add(Finding(
            file="build/compile_record.json", line=0, rule="compile_stale", severity="warn",
            message="编译记录的输入与当前稿不一致：参考文献编号与「来源 PDF」都来自上一次编译；改过稿先重跑 compile_paper.py",
            extra=comp.get("diff") or {},
        ))
    bbl_sha = R.sha256_file(F["bbl"]) if F["bbl"].is_file() else None
    if comp.get("bbl_sha") and bbl_sha and comp["bbl_sha"] != bbl_sha:
        result.add(Finding(file="build/main.bbl", line=0, rule="bbl_mismatch", severity="warn",
                           message="build/main.bbl 与编译记录里的 bbl_sha 不符（被替换过？）；重跑 compile_paper.py"))

    when = datetime.now().isoformat(timespec="seconds")
    import importlib.metadata as md

    try:
        pdx = md.version("python-docx")
    except md.PackageNotFoundError:
        pdx = "unknown"
    compile_state = ("编译记录与当前源一致" if comp["inputs_match"] else
                     ("**编译记录与当前源不一致**：先重编" if comp["inputs_match"] is False else "没有编译记录"))
    md_sha = R.sha256_file(F["md"])
    atomic_write_text(F["readme"], README_TEMPLATE.format(
        docx_name=out_docx.name, layout_label=LAYOUT_LABELS[layout], layout_losses=LAYOUT_LOSSES[layout],
        style_path=rendered["style"]["path"], style_id=rendered["style"]["style_id"],
        style_sha=rendered["style"]["sha256"],
        when=when, pdf_sha=comp.get("pdf_sha") or "—", compiled=comp.get("when") or "—", compile_state=compile_state,
        docx_sha=docx_sha, md_sha=md_pub_sha, pandoc=pver, python_docx=pdx, paragraphs=stats["paragraphs"],
        nonempty=stats["nonempty_paragraphs"], omath=stats["equations_omath"], display=stats["equations_display"],
        images=stats["images"], tables=stats["tables"], refs=stats["references"],
        bookmarks=stats["paragraph_bookmarks"],
    ))

    def _strip_root(a: str) -> str:
        return a.replace(str(root) + "/", "").replace(str(paths.HARNESS_ROOT) + "/", "")

    record = {
        "version": R.RECORD_VERSION,
        "when": when,
        "layout": layout,
        "style": rendered["style"],
        "elapsed_s": round(time.monotonic() - t0, 2),
        "from_flat": bool(args.from_flat),
        "pandoc": {"path": pandoc, "version": pver},
        "python_docx": pdx,
        "commands": {"tex_to_markdown": [_strip_root(a) for a in to_md["argv"]],
                     "render": [_strip_root(a) for a in rendered["pandoc_argv"]]},
        "inputs": R.export_inputs(root, layout),
        "flat_sha": R.sha256_file(F["flat"]),
        "markdown": {"file": F["md"].relative_to(root).as_posix(), "sha256": md_sha,
                     "published": F["md_out"].relative_to(root).as_posix(), "published_sha256": md_pub_sha},
        "docx": out_rel,
        "docx_sha": docx_sha,
        "source_pdf": {"pdf_sha": comp.get("pdf_sha"), "compiled": comp.get("when"),
                       "inputs_match": comp.get("inputs_match")},
        "bbl_sha": bbl_sha,
        "paragraphs": [
            {"paragraph_id": p.paragraph_id, "bookmark": p.bookmark, "file": p.file, "line": p.line,
             "values": p.values}
            for p in paragraphs
        ],
        "figures": [{k: v for k, v in f.items() if k != "file"} for f in figures],
        "display_equations": display_equations,
        "citations": citations,
        "references": [{"key": e.key, "number": e.number} for e in entries],
        "stats": stats,
        **layout_rec,
    }
    atomic_write_json(F["record"], record)

    # —— 8. check_docx（同一套规则，进程内）——
    from scripts import check_docx as CD

    checked = CD.check(root, args.target)
    for f in checked.findings:
        result.add(f)
    for g in checked.gaps:
        result.add_gap(g)
    if checked.execution_status == "error":
        result.execution_status = "error"
    if not args.json:
        print(json.dumps({"docx": record["docx"], "markdown": record["markdown"]["published"], "layout": layout,
                          "style": record["style"]["path"], "elapsed_s": record["elapsed_s"], **stats},
                         ensure_ascii=False))
    return result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="把论文导出成可编辑 Word 稿：flatten → Markdown 中间稿 → render_docx（md + 样式参数文件）→ check_docx"
                    "（发布 输出/可编辑稿/paper_editable.docx 与 paper.md；不写回 LaTeX）",
        prog="export_docx.py",
        add_arguments=_add_arguments,
    )
