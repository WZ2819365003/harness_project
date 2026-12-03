#!/usr/bin/env python3
"""S6 版面闸（只读）：浮动体页位与插入后的有效字号（切片 2 §3D / §6D-20 / §7D-10）。

| rule | severity | 判什么 |
|---|---|---|
| `layout_unsupported` | review warn **+ gap `layout_unverified:<图>`**（eligible=false）/ submission block | `\\includegraphics` 的尺寸写法不在声明子集里（`scale=`、`height=`、`\\resizebox`、子图…），有效字号算不出来 |
| `effective_font_too_small` | block | manifest `base_font_pt` × 插入宽 / 源宽 < 画像 `min_font_pt`（缺省 7 pt） |
| `layout_manifest_missing` | warn | 插入的图在 manifest 里找不到源宽/源字号（`figure_not_planned` 由 check_assembly 阻断），有效字号没算 |
| `float_premature` | warn | 题注 `Fig. N.` 所在页 < 正文首次引用 `Fig. N` 的页（先现后引；同页允许） |
| `float_too_far` | warn | 题注页 > 首次引用页 + 1 |
| `float_unreferenced` | warn | 有题注的图在正文里一次都没被引用 |
| `pdf_missing` | block | 没有 `build/paper.pdf` |

声明子集、题注/正文作用域的口径见 `lib/pdf_kit/layout.py`；插入宽由子集解析，源宽与源字号取
`figures/figure_manifest.json`（对应产物条目的 `width_in` 与图条目的 `base_font_pt`）。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.protocol import Finding, Gap, GateResult, run_gate_main  # noqa: E402
from pdf_kit import compile_log as CL  # noqa: E402
from pdf_kit import layout  # noqa: E402

DEFAULT_MIN_FONT_PT = 7.0


def main(args: argparse.Namespace) -> GateResult:
    root = paths.data_root()
    result = GateResult(target=args.target)
    paper = layout.load_paper_config(root)
    profile, profile_rel = layout.load_profile(root, paper)
    column_in = float(profile.get("column_width_in") or 3.5)
    double_in = float(profile.get("double_column_width_in") or 7.16)
    min_font = float(profile.get("min_font_pt") or DEFAULT_MIN_FONT_PT)

    scan = layout.scan_tex(root)
    index = layout.manifest_index(layout.load_manifest(root))

    # —— 插入宽度 → 有效字号 ——
    for g in scan.graphics:
        spec = layout.parse_width(g, column_in=column_in, double_in=double_in)
        name = g.name
        if not spec.supported:
            sev = "block" if args.target == "submission" else "warn"
            result.add(Finding(
                file=g.file, line=g.line, rule="layout_unsupported", severity=sev,
                message=(
                    f"图 {name} 的插入写法不在声明子集里：{spec.reason}。只认 width=<n>in|cm|mm|pt 或 "
                    f"width=<f>\\columnwidth|\\linewidth|\\textwidth；有效字号没法核"
                    + ("（投稿目标下阻断）" if sev == "block" else "（审阅稿可继续，但不可发表：记缺口 layout_unverified）")
                ),
                extra={"figure": name, "options": g.options, "wrappers": g.wrappers},
            ))
            result.add_gap(Gap(
                gap_id=f"layout_unverified:{name}",
                blocked_claims=[],
                closing_condition=f"把 {g.file}:{g.line} 的插入写法改成声明子集（width=…），重编后重跑 S6",
                owner="opus",
                status="open",
            ))
            continue
        if not g.resolved:
            continue  # 找不到文件由 check_assembly 的 figure_file_missing 阻断
        hit = index.get(g.resolved)
        if hit is None:
            result.add(Finding(
                file=g.file, line=g.line, rule="layout_manifest_missing", severity="warn",
                message=f"图 {g.resolved} 不在 manifest 里：源宽与源字号未知，有效字号没算（check_assembly 另判 figure_not_planned）",
                extra={"figure": name},
            ))
            continue
        fig, out = hit
        src_w = float(out.get("width_in") or 0.0)
        base = fig.get("base_font_pt")
        if not src_w or base is None:
            result.add(Finding(
                file=g.file, line=g.line, rule="layout_manifest_missing", severity="warn",
                message=f"manifest 里 {g.resolved} 缺 width_in 或 base_font_pt，有效字号没算",
                extra={"figure": name},
            ))
            continue
        insert_w = spec.width_in if spec.width_in is not None else src_w
        eff = float(base) * insert_w / src_w
        if eff < min_font - 1e-9:
            result.add(Finding(
                file=g.file, line=g.line, rule="effective_font_too_small", severity="block",
                message=(
                    f"图 {name} 插入后有效字号 {eff:.2f} pt < {min_font:g} pt（源字号 {float(base):g} pt × "
                    f"插入宽 {insert_w:.2f} in / 源宽 {src_w:.2f} in；{spec.expr or '原尺寸'}）：按插入宽重画，别缩放"
                ),
                extra={"figure": name, "effective_pt": round(eff, 3), "base_font_pt": base,
                       "insert_width_in": round(insert_w, 4), "source_width_in": src_w,
                       "min_font_pt": min_font, "profile": profile_rel},
            ))

    # —— 浮动体页位（PDF）——
    pdf = CL.build_files(root)["pdf"]
    if not pdf.is_file():
        result.add(Finding(file="build/paper.pdf", line=0, rule="pdf_missing", severity="block",
                           message="build/paper.pdf 不存在：先跑 compile_paper.py，页位无从判起"))
        return result
    from pdf_kit.pages import body_font_size, page_lines

    pages = page_lines(pdf)
    placements = layout.float_placements(pages, body_font_size(pages))
    by_number = {f.number: f for f in scan.figures if f.number}
    for n, fig_env in sorted(by_number.items()):
        fp = placements.get(n)
        where = (fig_env.file, fig_env.line)
        if fp is None or fp.caption_page is None:
            continue  # 题注没在 PDF 里认出来：不猜（编译问题由 check_compile 判）
        first = fp.first_ref_page
        extra = {"figure": fig_env.name, "number": n, "caption_page": fp.caption_page, "first_ref_page": first}
        if first is None:
            result.add(Finding(
                file=where[0], line=where[1], rule="float_unreferenced", severity="warn",
                message=f"Fig. {n}（{fig_env.name}）在正文里一次都没被引用",
                extra=extra,
            ))
        elif fp.caption_page < first:
            result.add(Finding(
                file=where[0], line=where[1], rule="float_premature", severity="warn",
                message=f"Fig. {n}（{fig_env.name}）出现在第 {fp.caption_page} 页，正文首次引用在第 {first} 页：先现后引",
                extra=extra,
            ))
        elif fp.caption_page > first + 1:
            result.add(Finding(
                file=where[0], line=where[1], rule="float_too_far", severity="warn",
                message=f"Fig. {n}（{fig_env.name}）出现在第 {fp.caption_page} 页，离正文首次引用（第 {first} 页）超过一页",
                extra=extra,
            ))
    return result


if __name__ == "__main__":
    run_gate_main(main, description="S6 版面闸：浮动体页位 + 插入后的有效字号（只读）", prog="check_layout.py")
