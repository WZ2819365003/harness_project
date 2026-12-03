#!/usr/bin/env python3
"""Word 导出的固定路径与**输入摘要**（`export_docx.py` 写记录、`check_docx.py` 重算比对，同一份口径）。

| 路径 | 是什么 |
|---|---|
| `输出/可编辑稿/paper_editable.docx` | 给人改的 Word 稿（缺省 IEEE 双栏版式，`--layout ieee`） |
| `输出/可编辑稿/paper_editable_single.docx` | 单栏版（`--layout single`，旧版直排可编辑稿，按需另存） |
| `输出/可编辑稿/README.md` | 导出时间、来源 PDF 摘要、使用说明、已知转换损失 |
| `输出/可编辑稿/paper.md` | 可编辑的 Markdown 中间稿（W5：md + 样式参数 + `render_docx.py` = Word；**导出件，重导会覆盖**——要改就复制一份） |
| `build/docx/flat.tex` | 展平后交给 pandoc 的单文件 |
| `build/docx/paper.md` | 由 flat.tex 转出的 Markdown 中间稿（`docx_kit.markdown.tex_to_markdown`），Word 由它渲染 |
| `build/docx/paper_editable.orig.docx` | 导出原件（`word_diff` 的对照基线；别改它） |
| `build/docx/export_segments.json` | 原件按书签切出的段落文字（排查用） |
| `build/docx/export_record.json` | 导出记录：输入摘要、pandoc 版本、docx 摘要、段落/书签/渲染值、统计 |
| `build/docx/figures/` | 只有 PDF 的图，600 dpi 栅格化到这里 |
| `build/docx/layout_geometry.json` | 从编译 PDF 实测的版心几何（ieee 版式按它排；`check_docx` 按它核） |
| `build/docx/layout_compare.json` / `layout_compare_p<N>.png` | `compare_layout.py`：Word 渲染 vs LaTeX PDF 的几何与页数比对、并排对比图 |

`build/docx/` 里的导出原件、段落切片与导出记录**只描述最近一次导出**（记录里 `layout` 字段说明是哪一版）。

**输入** = `paper/main.tex` 经 `\\input` 能到的 `.tex` + `paper/evidence.tex` / `paper/method_facts.tex`
+ `evidence/ledger.json` + `config/method_facts.json` + `build/main.bbl` + `figures/figure_manifest.json`
+ `figures/out/` 顶层文件 + harness 侧的**样式参数文件**（版式对应的那一份：ieee = 期刊画像的 `word_style`，single =
`assets/word_styles/single_column.json`）、`assets/templates/word/reference.docx`、两个 Lua 过滤器（`to_markdown.lua`、
`harness.lua`）与渲染代码（`markdown.py`、`make_reference_docx.py`、`word_style.py`、`ieee_layout.py`、`geometry.py`）。
缺的文件记 `MISSING`（出现/消失同样算变化）。比对复用 `pdf_kit.compile_log.diff_inputs`（与编译记录同一口径）。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core import paths
from pdf_kit.compile_log import diff_inputs, sha256_file

from .flatten import source_tex_files

__all__ = [
    "RECORD_VERSION",
    "DOCX_NAME",
    "DOCX_SINGLE_NAME",
    "MD_NAME",
    "style_path",
    "LAYOUTS",
    "files",
    "docx_for",
    "layout_of",
    "reference_docx",
    "lua_filter",
    "export_inputs",
    "diff_inputs",
    "sha256_file",
    "read_record",
]

RECORD_VERSION = 2
DOCX_NAME = "paper_editable.docx"
DOCX_SINGLE_NAME = "paper_editable_single.docx"
MD_NAME = "paper.md"
LAYOUTS = ("ieee", "single")


def files(root: Path) -> dict[str, Path]:
    P = paths.project_paths(root)
    d = P["build"] / "docx"
    out = P["output"] / "可编辑稿"
    return {
        "build": d,
        "flat": d / "flat.tex",
        "md": d / "paper.md",
        "orig": d / "paper_editable.orig.docx",
        "segments": d / "export_segments.json",
        "record": d / "export_record.json",
        "figures": d / "figures",
        "pandoc_log": d / "pandoc.log",
        "out_dir": out,
        "docx": out / DOCX_NAME,
        "docx_single": out / DOCX_SINGLE_NAME,
        "md_out": out / MD_NAME,
        "readme": out / "README.md",
        "bbl": P["build"] / "main.bbl",
        "pdf": P["build"] / "paper.pdf",
        "geometry": d / "layout_geometry.json",
        "compare": d / "layout_compare.json",
        "render_pdf": d / "layout_compare_render.pdf",
        "diff_dir": P["ledger_dir"] / "word_diff",
    }


def docx_for(root: Path, layout: str) -> Path:
    """某版式发布到哪：ieee → `paper_editable.docx`，single → `paper_editable_single.docx`。"""
    return files(root)["docx_single" if layout == "single" else "docx"]


def layout_of(rec: dict[str, Any] | None) -> str:
    """导出记录里的版式；W2 时代的记录没有这个字段 = 单栏。"""
    if not rec:
        return "ieee"
    return str(rec.get("layout") or "single")


def reference_docx() -> Path:
    return paths.templates_dir() / "word" / "reference.docx"


def lua_filter() -> Path:
    return Path(__file__).resolve().parent / "harness.lua"


def _item(root: Path, rel: str, scope: str = "project") -> dict[str, str]:
    p = (paths.HARNESS_ROOT / rel) if scope == "harness" else (root / rel)
    return {"scope": scope, "path": rel, "sha256": sha256_file(p) if p.is_file() else "MISSING"}


def style_path(root: Path, layout: str) -> Path:
    """版式 → 样式参数文件（`word_style.style_for_layout`：ieee = 期刊画像的 `word_style`）。"""
    from .word_style import style_for_layout

    return style_for_layout(root, layout)[0]


def export_inputs(root: Path, layout: str = "ieee") -> list[dict[str, str]]:
    """当前盘上的导出输入摘要（记录与核对同一口径；`layout` 决定核哪份样式参数文件）。"""
    root = Path(root)
    P = paths.project_paths(root)
    items = [_item(root, rel) for rel in source_tex_files(root)]
    for rel in ("evidence/ledger.json", "config/method_facts.json", "build/main.bbl",
                "figures/figure_manifest.json"):
        items.append(_item(root, rel))
    out_dir = P["figures"] / "out"
    if out_dir.is_dir():
        for p in sorted(out_dir.iterdir()):
            if p.is_file() and not p.name.startswith("."):
                items.append(_item(root, p.relative_to(root).as_posix()))
    here = Path(__file__).resolve().parent
    harness = [reference_docx(), lua_filter(), here / "to_markdown.lua", here / "markdown.py",
               here / "make_reference_docx.py", here / "word_style.py", here / "ieee_layout.py", here / "geometry.py"]
    for p in harness:
        items.append(_item(root, p.relative_to(paths.HARNESS_ROOT).as_posix(), scope="harness"))
    sp = style_path(root, layout)
    try:
        rel = sp.resolve().relative_to(paths.HARNESS_ROOT.resolve()).as_posix()
        items.append(_item(root, rel, scope="harness"))
    except ValueError:
        items.append({"scope": "external", "path": str(sp), "sha256": sha256_file(sp) if sp.is_file() else "MISSING"})
    return items


def read_record(root: Path) -> dict[str, Any] | None:
    p = files(root)["record"]
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{p} 不是合法 JSON（{exc}）；重跑 export_docx.py") from exc
    if not isinstance(doc, dict):
        raise ValueError(f"{p} 顶层不是对象；重跑 export_docx.py")
    return doc
