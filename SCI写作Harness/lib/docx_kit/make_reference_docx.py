#!/usr/bin/env python3
"""由**样式参数文件**生成 pandoc 的 `--reference-doc`（W2 计划 §2-4；W5：数值一律读样式文件，本文件不写样式数值）。

    uv run --python 3.12 --with-requirements requirements.txt python lib/docx_kit/make_reference_docx.py \\
        [--style assets/word_styles/single_column.json] [--out assets/templates/word/reference.docx]

**本地生成，不下载**：先 `pandoc -o <tmp> --print-default-data-file reference.docx` 取 pandoc 自带的默认模板
（样式名与 pandoc 的 docx 写出器一一对应），再按样式文件改：

- 文档缺省（docDefaults）：`fonts.body` 四个字体槽（去掉主题字体）、`body.size`；
- 样式文件里每个 `word_styles` 目标（Normal、Body Text、Title、Author、Abstract、Index Terms、Heading 1–3、题注、
  Bibliography、Footnote Text……；reference 里没有的按 `name` / `based_on` 新建）：字号、粗/斜/小型大写、行距、段前段后、
  对齐、缩进、与下段同页、断字——见 `docx_kit.word_style`；这些样式一律清掉主题色（黑字）；
- 页面：`page.size`、`page.margin`（ieee 版式的上/下边距由几何基线反推，见 `geometry.word_params`）。

`render_docx.py` 每次渲染都按**当次**的样式文件（与实测几何）现生成一份，放在临时目录里；入库的
`assets/templates/word/reference.docx` 是 `single_column.json` 的生成物，留给想直接用 pandoc 的人
（`pandoc x.md --reference-doc assets/templates/word/reference.docx`）。输出**不是逐字节确定的**（docx 是 zip，含时间戳）。
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from docx_kit import word_style as WS  # noqa: E402

__all__ = ["OUTPUT", "DEFAULT_STYLE", "build_reference_docx", "main"]

OUTPUT = paths.templates_dir() / "word" / "reference.docx"
#: 入库 reference.docx 的来源样式（单栏）。
DEFAULT_STYLE = WS.SINGLE_STYLE


def _pandoc_default(dst: Path, pandoc: str = "pandoc") -> None:
    proc = subprocess.run([pandoc, "-o", str(dst), "--print-default-data-file", "reference.docx"],
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0 or not dst.is_file():
        raise RuntimeError(f"pandoc 取默认 reference.docx 失败（rc={proc.returncode}）：{proc.stderr.strip()}")


def _doc_defaults(d, eff: dict[str, Any]) -> None:
    from docx.oxml.ns import qn

    defaults = d.styles.element.find(qn("w:docDefaults"))
    rpr = defaults.find(qn("w:rPrDefault")).find(qn("w:rPr"))
    WS._set_fonts(rpr, (eff.get("fonts") or {}).get("body") or {})
    size = WS.resolve(eff["body"]["size"], WS.style_refs(eff))
    for tag in ("w:sz", "w:szCs"):
        el = rpr.find(qn(tag))
        if el is not None:
            el.set(qn("w:val"), str(size))


def _page(d, eff: dict[str, Any]) -> None:
    from docx.shared import Twips

    page = eff["page"]
    sec = d.sections[0]
    sec.page_width = Twips(page["size"]["w"])
    sec.page_height = Twips(page["size"]["h"])
    for side in ("left", "right", "top", "bottom", "header", "footer"):
        v = (page.get("margin") or {}).get(side)
        if isinstance(v, int):
            attr = {"header": "header_distance", "footer": "footer_distance"}.get(side, f"{side}_margin")
            setattr(sec, attr, Twips(v))


def build_reference_docx(out: Path, *, style: dict[str, Any] | Path | str | None = None, pandoc: str = "pandoc",
                         geometry: dict[str, Any] | None = None) -> Path:
    """按样式（文件路径或已读入的 dict；缺省单栏样式）生成 reference.docx 到 `out`。

    ieee 版式：几何参数（`geometry.word_params`）从 `geometry`（实测）或样式的固定几何算，写进生效样式再落样式表。
    """
    import docx

    from docx_kit.geometry import word_params

    st = WS.load_style(style if style is not None else DEFAULT_STYLE) if not isinstance(style, dict) else style
    P = None
    if st["layout"] == "ieee":
        P = word_params(geometry if geometry is not None else WS.fixed_geometry(st), st)
    eff = WS.effective_style(st, P)
    WS.fill_auto(eff)
    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "default_reference.docx"
        _pandoc_default(base, pandoc)
        d = docx.Document(str(base))
    _doc_defaults(d, eff)
    WS.apply_word_styles(d, eff, fonts=True, clear_color=True)
    _page(d, eff)
    out.parent.mkdir(parents=True, exist_ok=True)
    d.save(str(out))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="由样式参数文件生成 pandoc 的 reference.docx")
    ap.add_argument("--style", default=str(DEFAULT_STYLE),
                    help=f"样式参数文件（缺省 {DEFAULT_STYLE.relative_to(paths.HARNESS_ROOT)}）")
    ap.add_argument("--out", default=str(OUTPUT), help=f"输出路径（缺省 {OUTPUT.relative_to(paths.HARNESS_ROOT)}）")
    ap.add_argument("--pandoc", default="pandoc", help="pandoc 可执行文件（缺省 PATH 里的 pandoc）")
    args = ap.parse_args(argv)
    out = build_reference_docx(Path(args.out), style=Path(args.style), pandoc=args.pandoc)
    print(f"写出 {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
