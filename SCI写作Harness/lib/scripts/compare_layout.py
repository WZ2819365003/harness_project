#!/usr/bin/env python3
"""compare_layout.py —— Word 稿实际渲染 vs LaTeX PDF 的版式比对（W3 · IEEE 双栏 Word 稿，计划 §5-3）。

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/compare_layout.py \\
        [--docx <docx>] [--latex-pdf <pdf>] [--renderer auto|word|libreoffice] [--dpi 60]

1. **渲染** docx → PDF：优先用真 Microsoft Word（`osascript` 驱动 Word 打开、另存为 PDF、关闭文档；
   AppleScript 被拒、出错或 60 s 没返回 → 回退 `soffice --headless --convert-to pdf`），见 `docx_kit.render`。
   输出里 `renderer` 写明**实际**用的渲染器（`word` / `libreoffice`），回退时 `fallback_reason` 写原因。
2. **量**两份 PDF（`docx_kit.geometry.measure_pdf`，同一口径）：页数、每页栏数、栏左右边界、栏间距、正文字号、上下边界。
3. **比**：页数差、栏几何（左右页边距、栏宽、栏间距）误差、上下边界差、字号差 → `build/docx/layout_compare.json`。
4. **并排对比图** `build/docx/layout_compare_p<N>.png`：左 LaTeX、右 Word，同 dpi（缺省 60）；渲染出的 PDF 留在
   `build/docx/layout_compare_render.pdf`。

缺省比的是导出记录里的 Word 稿（`输出/可编辑稿/paper_editable.docx`）与 `build/paper.pdf`（审阅稿 PDF 与它同一次编译）。
只写 `build/docx/layout_compare*`，不碰源与导出件。

**S6 后置构建器**（W5）：阶段表 S6 的 `post_pass_builders` 里排在 `export_docx.py` 之后；`config/paper.json.word_compare: true`
才真跑（真实项目缺省开启），否则什么都不做、退 0。手动比对（不看开关）：加 `--always`，或给 `--docx` / `--latex-pdf` /
`--renderer` 任一。**超出容差只是警告**（退 1 → runner 记 `builder_warned`，不阻断 S6）；Word 与 LibreOffice 都渲染不了、
渲染结果量不出 → warn `layout_render_failed`（同样不阻断）。

| rule | severity | 什么时候 |
|---|---|---|
| `layout_page_count` | warn | Word 页数与 LaTeX 相差 > 1 |
| `layout_geometry` | warn | 左右页边距、栏宽、栏间距任一与 LaTeX 相差 > 0.03 in（或 Word 渲染结果里量不出） |
| `layout_render_failed` | warn | Word 与 LibreOffice 都渲染失败，或 LaTeX PDF / 渲染出的 PDF 量不出版心 |
| `layout_columns` | warn | 某页 LaTeX 双栏、Word 不是（末页除外） |
| `layout_vertical` | warn | 正文上 / 下界与 LaTeX 相差 > 0.05 in |
| `layout_font_size` | warn | 正文字号相差 > 0.25 pt |
| `layout_renderer_fallback` | warn | 要的是 auto，但 Word 渲染失败、实际用了 LibreOffice |
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from core.store import atomic_write_json  # noqa: E402
from docx_kit import record as R  # noqa: E402
from docx_kit.geometry import MeasureError, measure_pdf  # noqa: E402
from docx_kit.render import RenderError, render  # noqa: E402

__all__ = ["GEOMETRY_TOL_IN", "VERTICAL_TOL_IN", "PAGE_TOL", "compare", "side_by_side", "word_compare_enabled", "main"]

GEOMETRY_TOL_IN = 0.03
VERTICAL_TOL_IN = 0.05
PAGE_TOL = 1
FONT_TOL_PT = 0.25
_KEYS = ("margin_left_in", "margin_right_in", "column_width_in", "column_gap_in")
_VKEYS = ("text_top_in", "text_bottom_in")


def _summary(g: dict[str, Any]) -> dict[str, Any]:
    keep = ("pages", "page_width_in", "page_height_in", "body_font_pt", "columns", "margin_left_in",
            "margin_right_in", "column_width_in", "right_column_width_in", "column_gap_in", "text_top_in",
            "text_bottom_in", "first_baseline_pt", "last_baseline_pt", "line_pitch_pt", "lines_per_column")
    return {k: g.get(k) for k in keep}


def _page_brief(p: dict[str, Any] | None) -> dict[str, Any] | None:
    if p is None:
        return None
    def edges(e):
        return None if not e else [round(e["x0"] / 72, 4), round(e["x1"] / 72, 4)]
    return {
        "columns": p.get("columns"),
        "left_in": edges(p.get("left")),
        "right_in": edges(p.get("right")),
        "full_in": edges(p.get("full")),
        "gap_in": None if p.get("gap_pt") is None else round(p["gap_pt"] / 72, 4),
        "top_in": None if p.get("top_pt") is None else round(p["top_pt"] / 72, 4),
        "bottom_in": None if p.get("bottom_pt") is None else round(p["bottom_pt"] / 72, 4),
        "lines": p.get("lines"),
    }


def compare(latex: dict[str, Any], word: dict[str, Any]) -> dict[str, Any]:
    """两份 `measure_pdf` 结果 → 差值与判定。"""
    diff: dict[str, Any] = {}
    for k in _KEYS + _VKEYS:
        a, b = latex.get(k), word.get(k)
        diff[k] = None if a is None or b is None else round(b - a, 4)
    col_errs = [abs(diff[k]) for k in _KEYS if diff[k] is not None]
    missing = [k for k in _KEYS if diff[k] is None]
    v_errs = [abs(diff[k]) for k in _VKEYS if diff[k] is not None]
    lp, wp = latex.get("per_page") or [], word.get("per_page") or []
    per_page = []
    for i in range(max(len(lp), len(wp))):
        a = _page_brief(lp[i]) if i < len(lp) else None
        b = _page_brief(wp[i]) if i < len(wp) else None
        per_page.append({"page": i + 1, "latex": a, "word": b})
    fa, fb = latex.get("body_font_pt"), word.get("body_font_pt")
    return {
        "pages": {"latex": latex.get("pages"), "word": word.get("pages"),
                  "diff": (word.get("pages") or 0) - (latex.get("pages") or 0)},
        "geometry_diff_in": diff,
        "max_column_geometry_error_in": round(max(col_errs), 4) if col_errs else None,
        "column_geometry_unmeasured": missing,
        "max_vertical_error_in": round(max(v_errs), 4) if v_errs else None,
        "body_font_pt": {"latex": fa, "word": fb, "diff": None if fa is None or fb is None else round(fb - fa, 3)},
        "per_page": per_page,
    }


def side_by_side(latex_pdf: Path, word_pdf: Path, out_dir: Path, *, dpi: int = 60,
                 labels: tuple[str, str] = ("LaTeX", "Word"), prefix: str = "layout_compare_p") -> list[Path]:
    """逐页并排图（左 LaTeX、右 Word，同 dpi）→ `out_dir/<prefix><N>.png`。旧的多余页图删掉。"""
    import tempfile

    from PIL import Image, ImageDraw

    from pdf_kit.common import run_pdftoppm

    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sci_cmp_") as td:
        tdp = Path(td)
        a = run_pdftoppm(latex_pdf, tdp / "latex", dpi=dpi)
        b = run_pdftoppm(word_pdf, tdp / "word", dpi=dpi)
        n = max(len(a), len(b))
        made: list[Path] = []
        head = max(14, dpi // 4)
        for i in range(n):
            ia = Image.open(a[i]).convert("RGB") if i < len(a) else None
            ib = Image.open(b[i]).convert("RGB") if i < len(b) else None
            ref = ia or ib
            w, h = ref.size
            gap = max(8, dpi // 6)
            canvas = Image.new("RGB", (2 * w + gap, h + head), "white")
            draw = ImageDraw.Draw(canvas)
            draw.rectangle([w, 0, w + gap - 1, h + head], fill=(200, 200, 200))
            for k, (img, lab) in enumerate(((ia, labels[0]), (ib, labels[1]))):
                x = k * (w + gap)
                draw.text((x + 4, 2), f"{lab}  p{i + 1}" + ("" if img is not None else "  (no such page)"),
                          fill=(0, 0, 0))
                if img is not None:
                    canvas.paste(img, (x, head))
                    draw.rectangle([x, head, x + img.width - 1, head + img.height - 1], outline=(150, 150, 150))
            dst = out_dir / f"{prefix}{i + 1}.png"
            canvas.save(dst)
            made.append(dst)
    for old in out_dir.glob(f"{prefix}*.png"):
        stem = old.stem[len(prefix):]
        if stem.isdigit() and int(stem) > n:
            old.unlink()
    return made


def _rel(p: Path, root: Path) -> str:
    p = p.resolve()
    rr = root.resolve()
    return p.relative_to(rr).as_posix() if p.is_relative_to(rr) else str(p)


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--docx", default=None, help="要比的 Word 稿（缺省：导出记录里的 docx）")
    parser.add_argument("--latex-pdf", default=None, help="LaTeX PDF（缺省 build/paper.pdf）")
    parser.add_argument("--renderer", choices=("auto", "word", "libreoffice"), default=None,
                        help="渲染器（缺省 auto：先真 Word，失败回退 LibreOffice；或设 SCI_LAYOUT_RENDERER）")
    parser.add_argument("--dpi", type=int, default=60, help="并排对比图 dpi（缺省 60）")
    parser.add_argument("--timeout", type=int, default=60, help="Word 渲染超时秒数（缺省 60；超时回退 LibreOffice）")
    parser.add_argument("--always", action="store_true",
                        help="不看 config/paper.json.word_compare 开关，照跑（手动比对用；给了 --docx/--latex-pdf/--renderer 也算）")


def word_compare_enabled(root: Path) -> bool:
    """`config/paper.json.word_compare`：S6 后置构建器是否跑版式比对（缺省关；真实项目开）。"""
    try:
        doc = json.loads((paths.project_paths(root)["config"] / "paper.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(doc, dict) and doc.get("word_compare") is True


def main(args: argparse.Namespace) -> GateResult:
    t0 = time.monotonic()
    root = paths.data_root()
    F = R.files(root)
    result = GateResult(target=args.target)
    manual = bool(args.always or args.docx or args.latex_pdf or args.renderer)
    if not manual and not word_compare_enabled(root):
        if not args.json:
            print("compare_layout：config/paper.json 没开 word_compare —— 跳过（手动比对加 --always）")
        return result
    rec = R.read_record(root)
    if args.docx:
        docx = Path(args.docx)
    elif rec and isinstance(rec.get("docx"), str):
        docx = root / rec["docx"]
    else:
        docx = F["docx"]
    if not docx.is_file():
        raise FileNotFoundError(f"没有 Word 稿 {docx}：先跑 export_docx.py")
    latex_pdf = Path(args.latex_pdf) if args.latex_pdf else F["pdf"]
    if not latex_pdf.is_file():
        raise FileNotFoundError(f"没有 LaTeX PDF {latex_pdf}：先跑 compile_paper.py")

    rel_docx = _rel(docx, root)
    try:
        info = render(docx, F["render_pdf"], renderer=args.renderer, timeout=args.timeout)
    except RenderError as exc:
        result.add(Finding(file=rel_docx, line=0, rule="layout_render_failed", severity="warn",
                           message=f"Word 稿渲染不了（{exc}）：这次没有版式比对"))
        return result
    try:
        latex = measure_pdf(latex_pdf)
    except MeasureError as exc:
        result.add(Finding(file=_rel(latex_pdf, root), line=0, rule="layout_render_failed", severity="warn",
                           message=f"量不出 LaTeX PDF 的双栏版心（{exc}）：这次没有版式比对"))
        return result
    try:
        word = measure_pdf(F["render_pdf"], require_two_column=False)
    except MeasureError as exc:
        result.add(Finding(file=_rel(F["render_pdf"], root), line=0, rule="layout_render_failed", severity="warn",
                           message=f"量不了渲染出的 PDF（{exc}）：这次没有版式比对"))
        return result
    cmp_ = compare(latex, word)
    images = side_by_side(latex_pdf, F["render_pdf"], F["build"], dpi=args.dpi,
                          labels=("LaTeX", f"Word docx ({info['renderer']})"))
    for pp, img in zip(cmp_["per_page"], images):
        pp["image"] = _rel(img, root)

    if info.get("fallback_reason"):
        result.add(Finding(file=rel_docx, line=0, rule="layout_renderer_fallback", severity="warn",
                           message=info["fallback_reason"]))
    pd = cmp_["pages"]
    if abs(pd["diff"]) > PAGE_TOL:
        result.add(Finding(file=rel_docx, line=0, rule="layout_page_count", severity="warn",
                           message=f"Word（{info['renderer']}）{pd['word']} 页，LaTeX {pd['latex']} 页，相差 > {PAGE_TOL}",
                           extra=pd))
    for k in _KEYS:
        d = cmp_["geometry_diff_in"][k]
        if d is None:
            result.add(Finding(file=rel_docx, line=0, rule="layout_geometry", severity="warn",
                               message=f"{k}：Word 渲染结果里量不出（多半不是双栏）", extra={"key": k}))
        elif abs(d) > GEOMETRY_TOL_IN:
            result.add(Finding(file=rel_docx, line=0, rule="layout_geometry", severity="warn",
                               message=f"{k}：Word {word.get(k)} in，LaTeX {latex.get(k)} in，差 {d:+.3f} in > {GEOMETRY_TOL_IN}",
                               extra={"key": k, "diff_in": d}))
    for k in _VKEYS:
        d = cmp_["geometry_diff_in"][k]
        if d is not None and abs(d) > VERTICAL_TOL_IN:
            result.add(Finding(file=rel_docx, line=0, rule="layout_vertical", severity="warn",
                               message=f"{k}：Word {word.get(k)} in，LaTeX {latex.get(k)} in，差 {d:+.3f} in",
                               extra={"key": k, "diff_in": d}))
    n = len(cmp_["per_page"])
    for pp in cmp_["per_page"]:
        a, b = pp["latex"], pp["word"]
        if a and b and a["columns"] == 2 and b["columns"] != 2 and pp["page"] < n:
            result.add(Finding(file=rel_docx, line=0, rule="layout_columns", severity="warn",
                               message=f"第 {pp['page']} 页 LaTeX 双栏，Word 渲染 {b['columns']} 栏",
                               extra={"page": pp["page"]}))
    fd = cmp_["body_font_pt"]["diff"]
    if fd is not None and abs(fd) > FONT_TOL_PT:
        result.add(Finding(file=rel_docx, line=0, rule="layout_font_size", severity="warn",
                           message=f"正文字号 Word {cmp_['body_font_pt']['word']} pt，LaTeX {cmp_['body_font_pt']['latex']} pt"))

    out = {
        "version": 1,
        "when": datetime.now().isoformat(timespec="seconds"),
        "elapsed_s": round(time.monotonic() - t0, 2),
        "renderer": info["renderer"],
        "renderer_detail": info.get("detail"),
        "renderer_requested": info.get("requested"),
        "fallback_reason": info.get("fallback_reason"),
        "render_seconds": info.get("seconds"),
        "docx": rel_docx,
        "docx_sha256": R.sha256_file(docx),
        "layout": R.layout_of(rec) if not args.docx else None,
        "latex_pdf": _rel(latex_pdf, root),
        "latex_pdf_sha256": R.sha256_file(latex_pdf),
        "word_pdf": _rel(F["render_pdf"], root),
        "dpi": args.dpi,
        "tolerance": {"column_geometry_in": GEOMETRY_TOL_IN, "vertical_in": VERTICAL_TOL_IN, "pages": PAGE_TOL,
                      "font_pt": FONT_TOL_PT},
        "latex": _summary(latex),
        "word": _summary(word),
        **{k: v for k, v in cmp_.items() if k != "per_page"},
        "verdict": {
            "pages_ok": abs(pd["diff"]) <= PAGE_TOL,
            "column_geometry_ok": (cmp_["max_column_geometry_error_in"] is not None
                                   and cmp_["max_column_geometry_error_in"] <= GEOMETRY_TOL_IN
                                   and not cmp_["column_geometry_unmeasured"]),
            "vertical_ok": cmp_["max_vertical_error_in"] is not None and cmp_["max_vertical_error_in"] <= VERTICAL_TOL_IN,
        },
        "per_page": cmp_["per_page"],
        "images": [_rel(p, root) for p in images],
    }
    atomic_write_json(F["compare"], out)
    if not args.json:
        print(json.dumps({k: out[k] for k in ("renderer", "renderer_detail", "pages", "max_column_geometry_error_in",
                                              "max_vertical_error_in", "verdict", "images")}, ensure_ascii=False))
    return result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="Word 稿实际渲染（优先真 Word）vs LaTeX PDF：页数、栏几何、并排对比图（只写 build/docx/layout_compare*）",
        prog="compare_layout.py",
        add_arguments=_add_arguments,
    )
