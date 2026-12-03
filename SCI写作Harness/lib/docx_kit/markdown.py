#!/usr/bin/env python3
"""Markdown 中间稿（W5 · Word = Markdown 正文 + 样式参数文件 + 渲染脚本）。

两段，都是 pandoc + Lua 过滤器，都**不改文字**：

1. `tex_to_markdown(flat.tex → paper.md)`：`to_markdown.lua` 把 flatten 留下的标记换成人可读可改的约定写法
   （`[]{#P_<id>}` 段落书签、`::: abstract` / `::: index-terms`、`$$ … $$ {#eq:n}`、`\\tag{n}`、`[首词]{.dropcap}`、
   `::: wide`、参考文献编号列表、原样的 `[n]` 引用、相对 md 的图片路径）。
2. `render_markdown(paper.md + 样式参数文件 → docx)`：由样式文件现生成 reference.docx（`make_reference_docx`）→
   `pandoc -f markdown-smart -t docx --lua-filter harness.lua` → 样式文件 `layout = ieee` 时再跑 `ieee_layout`
   双栏后处理（几何：给了实测几何就用，否则用样式文件的固定几何）。**不依赖 LaTeX**：任给一份符合约定的 md + 样式文件即可。

Markdown 方言固定为 pandoc 的 `markdown-smart`（写、读都关掉 smart：弯引号、破折号、省略号直接是 Unicode 字符；
开着 smart 读，pandoc 会把 `pp. 679` 这类缩写后的空格改成不断行空格，文字就和 LaTeX 版不一样了）；写出时表格一律 pipe 表
（单元格放不下时 pandoc 自动改 grid 表）。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from . import word_style as WS

__all__ = [
    "MD_READER",
    "MD_WRITER",
    "RenderError",
    "to_markdown_filter",
    "render_filter",
    "parse_pandoc_log",
    "tex_to_markdown",
    "render_markdown",
    "md_anchors",
    "relink_images",
]

MD_READER = "markdown-smart"
#: 写出时再关掉 simple / multiline 表：表格一律写成 pipe 表（放不下就 grid 表），人改起来直观。
MD_WRITER = "markdown-smart-simple_tables-multiline_tables"
_HERE = Path(__file__).resolve().parent
_ANCHOR_RE = re.compile(r"\[\]\{#(P_[A-Za-z0-9_]+)\}")
_IMG_RE = re.compile(r"(!\[[^\]]*\]\()([^)\s]+)(\))", re.S)


class RenderError(RuntimeError):
    """pandoc 缺失 / 报错 / 超时、公式或图片转不了。消息里带逐条清单。"""


def to_markdown_filter() -> Path:
    return _HERE / "to_markdown.lua"


def render_filter() -> Path:
    return _HERE / "harness.lua"


def parse_pandoc_log(stderr: str) -> tuple[list[str], list[str]]:
    """pandoc stderr → `(致命问题, 其他警告)`。多行警告按 `[WARNING]` 起头拼回一条。"""
    entries: list[str] = []
    for line in stderr.splitlines():
        if line.startswith("["):
            entries.append(line)
        elif entries:
            entries[-1] += "\n" + line
    fatal, other = [], []
    for e in entries:
        if not e.startswith("[WARNING]"):
            continue
        body = e[len("[WARNING]"):].strip()
        if body.startswith("Could not convert TeX math") or body.startswith("Could not fetch resource"):
            fatal.append(body)
        else:
            other.append(body)
    return fatal, other


def _run(argv: list[str], cwd: Path, timeout: int) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, cwd=str(cwd), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RenderError(f"pandoc 超时（{timeout} s）") from exc
    except FileNotFoundError as exc:
        raise RenderError(f"pandoc 不能执行：{exc}") from exc


def tex_to_markdown(flat: Path, md_out: Path, *, pandoc: str, image_map: dict[str, str] | None = None,
                    timeout: int = 300) -> dict[str, Any]:
    """`flat.tex` → `md_out`（pandoc Markdown，`to_markdown.lua`）。返回 `{"argv", "stderr", "warnings"}`。

    `image_map`：flat.tex 里的图片文件名 → 相对 `md_out` 所在目录的路径（写进 md 的 `![…](路径)`）。
    """
    flat, md_out = Path(flat), Path(md_out)
    md_out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sci_md_") as td:
        mp = Path(td) / "image_map.json"
        mp.write_text(json.dumps(image_map or {}, ensure_ascii=False), encoding="utf-8")
        tmp = Path(td) / "paper.md"
        argv = [pandoc, str(flat), "-f", "latex+raw_tex", "-t", MD_WRITER, "-s", "--wrap=preserve",
                "--lua-filter", str(to_markdown_filter()), "-M", f"harness-image-map={mp}", "-o", str(tmp)]
        proc = _run(argv, flat.parent, timeout)
        if proc.returncode != 0 or not tmp.is_file():
            raise RenderError(f"pandoc（tex → md）退 {proc.returncode}：{(proc.stderr or '').strip()[:800]}")
        md_out.write_text(tmp.read_text(encoding="utf-8"), encoding="utf-8")
    fatal, other = parse_pandoc_log(proc.stderr or "")
    if fatal:
        raise RenderError("pandoc（tex → md）有不能静默放过的问题：\n  " + "\n  ".join(x[:300] for x in fatal))
    shown = [a if a != str(mp) else "<image_map.json>" for a in argv]
    return {"argv": [Path(shown[0]).name, *shown[1:]], "stderr": proc.stderr or "", "warnings": other}


def md_anchors(md_text: str) -> list[str]:
    """md 里的段落书签锚点 `[]{#P_<id>}`（文档顺序）。"""
    return _ANCHOR_RE.findall(md_text)


def relink_images(md_text: str, old_dir: Path, new_dir: Path) -> str:
    """md 从 `old_dir` 挪到 `new_dir` 时，相对路径的图片链接改成相对新位置（绝对路径、URL 不动）。"""
    old_dir, new_dir = Path(old_dir).resolve(), Path(new_dir).resolve()
    if old_dir == new_dir:
        return md_text

    def sub(m: re.Match[str]) -> str:
        src = m.group(2)
        if "://" in src or os.path.isabs(src):
            return m.group(0)
        target = (old_dir / src).resolve()
        return m.group(1) + Path(os.path.relpath(target, new_dir)).as_posix() + m.group(3)

    return _IMG_RE.sub(sub, md_text)


def render_markdown(md: Path, style_path: Path, out: Path, *, pandoc: str, geometry: dict[str, Any] | None = None,
                    resource_paths: list[Path] | None = None, timeout: int = 300,
                    work_dir: Path | None = None) -> dict[str, Any]:
    """`md` + 样式参数文件 → `out`（docx）。返回渲染报告（版式、样式、几何、pandoc 命令、警告、ieee_layout 报告）。

    `geometry`：ieee 版式用的版心几何（`measure_pdf` 实测，或 None = 样式文件的固定几何）；单栏版式不用。
    图片按 md 所在目录（再加 `resource_paths`）找；找不到 → `RenderError`（不静默丢图）。
    """
    from .ieee_layout import apply_ieee_layout
    from .make_reference_docx import build_reference_docx

    md, style_path, out = Path(md), Path(style_path), Path(out)
    style = WS.load_style(style_path)
    layout = style["layout"]
    geom = None
    if layout == "ieee":
        geom = geometry if geometry is not None else WS.fixed_geometry(style)
    res_dirs = [md.parent.resolve(), *[Path(p).resolve() for p in (resource_paths or [])]]
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sci_render_", dir=str(work_dir) if work_dir else None) as td:
        ref = Path(td) / "reference.docx"
        build_reference_docx(ref, style=style, pandoc=pandoc, geometry=geom)
        tmp = Path(td) / "render.docx"
        argv = [pandoc, str(md.resolve()), "-f", MD_READER, "-t", "docx", "--reference-doc", str(ref),
                "--resource-path", os.pathsep.join(str(d) for d in res_dirs),
                "--lua-filter", str(render_filter()), "-M", f"harness-layout={layout}",
                "-M", f"harness-style={style_path.resolve()}", "-o", str(tmp)]
        proc = _run(argv, md.parent, timeout)
        if proc.returncode != 0 or not tmp.is_file():
            raise RenderError(f"pandoc（md → docx）退 {proc.returncode}：{(proc.stderr or '').strip()[:800]}")
        fatal, other = parse_pandoc_log(proc.stderr or "")
        if fatal:
            raise RenderError(f"pandoc（md → docx）有 {len(fatal)} 处不能静默放过：\n  "
                              + "\n  ".join(x.replace("\n", " ")[:300] for x in fatal))
        rep: dict[str, Any] = {}
        if layout == "ieee":
            rep = apply_ieee_layout(tmp, tmp, geom, style)
        out.write_bytes(tmp.read_bytes())
    shown = [Path(argv[0]).name, *argv[1:]]
    shown[shown.index("--reference-doc") + 1] = f"<由 {WS.style_label(style_path)} 现生成>"
    return {
        "layout": layout,
        "style": {"path": WS.style_label(style_path), "style_id": style.get("style_id"),
                  "sha256": WS.sha256_file(style_path), "geometry_source": WS.geometry_source(style)},
        "geometry_measured": bool(geom and geom.get("measured")),
        "pandoc_argv": shown,
        "pandoc_stderr": proc.stderr or "",
        "warnings": other,
        "ieee_layout": rep,
    }
