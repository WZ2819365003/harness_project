#!/usr/bin/env python3
"""S6 拼装闸（只读）：章节、图、占位符、水印、证据宏与 `main.tex` 是否与真源一致（切片 2 §3D / §6D-22 / §7D-12）。

| rule | severity | 判什么 |
|---|---|---|
| `sections_unconfigured` | block | `config/paper.json` 缺 `sections[]`（章节顺序的唯一真源） |
| `section_missing` | block | `sections[]` 列的 `paper/sections/<name>.tex` 不存在 |
| `main_tex_stale` | block | `paper/main.tex` ≠ 用当前 `paper.json`/`authorship.json`/模板重渲染的结果（手改或没重建） |
| `figure_manifest_missing` | block | 没有 `figures/figure_manifest.json`（2C 交付；图是否规划过无从对照） |
| `figure_file_missing` | block | `\\includegraphics` 的目标解析不到文件（按 graphicx 的查找顺序） |
| `figure_not_planned` | block | 插入的图不在 manifest 的 `outputs[].path` 里（没经 S4 规格/画图就进了稿） |
| `planned_figure_unused` | warn | manifest 里的图一张都没被插入 |
| `placeholder_left` | block | 去注释后正文/`main.tex` 里还有 `TODO` `TBD` `XXX` `??` |
| `watermark_missing` | block | review 模式：首页 `pdftotext -raw` 去空白后不含 `NOTFORSUBMISSION`，**或**首页 50 dpi 渲染图的中部 45° 斜带「水印灰」比例不够（文字在、看不见也算缺） |
| `watermark_present` | block | final 模式：首页文字层里还有 `NOT FOR SUBMISSION` |
| `evidence_tex_stale` | block | `paper/evidence.tex` ≠ 用 `evidence/ledger.json` 按 S1 同一规则重渲染的结果 |
| `authorship_missing` | warn | 没有 `config/authorship.json`（作者块是退回值或占位） |
| `pdf_missing` | block | 没有 `build/paper.pdf` / 编译记录，水印无从判起 |

**水印可见性阈值**（`pdf_kit.pages` 实测，2026-09-23，50 dpi，灰度 185–225）：有水印时斜带比例
0.36–0.42、比对照带高 0.30–0.32；无水印 / 白色水印时比对照带高 −0.01–0.01。取
`斜带比例 ≥ 0.15 且 斜带 − 对照 ≥ 0.15`（两组实测的中点附近，留足余量）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from pdf_kit import compile_log as CL  # noqa: E402
from pdf_kit import layout  # noqa: E402

__all__ = ["WATERMARK_TEXT", "BAND_MIN_RATIO", "BAND_MIN_EXCESS", "RENDER_DPI", "watermark_probe", "main"]

WATERMARK_TEXT = "NOTFORSUBMISSION"
#: 见模块说明（阈值来源：本机实测；需 fable 记入契约）。
BAND_MIN_RATIO = 0.15
BAND_MIN_EXCESS = 0.15
RENDER_DPI = 50


def watermark_probe(pdf: Path) -> dict:
    """首页水印的两路证据：文字层（`-raw` 去空白）与渲染像素（斜带 vs 对照带）。"""
    from pdf_kit.pages import compact, diagonal_band_stats, page_text_raw, render_page_gray

    text_found = WATERMARK_TEXT in compact(page_text_raw(pdf, 1, 1))
    stats = diagonal_band_stats(render_page_gray(pdf, 1, dpi=RENDER_DPI), dpi=RENDER_DPI)
    visible = stats.band_ratio >= BAND_MIN_RATIO and stats.excess >= BAND_MIN_EXCESS
    return {"text_found": text_found, "pixels_visible": visible, **stats.to_json(),
            "thresholds": {"band_min_ratio": BAND_MIN_RATIO, "band_min_excess": BAND_MIN_EXCESS, "dpi": RENDER_DPI}}


def _evidence_tex_findings(root: Path) -> list[Finding]:
    from evidence_kit.tex import render_tex, tex_diff

    P = paths.project_paths(root)
    ev = P["paper"] / "evidence.tex"
    ledger = P["evidence"] / "ledger.json"
    if not ev.is_file():
        return [Finding(file="paper/evidence.tex", line=0, rule="evidence_tex_stale", severity="block",
                        message="paper/evidence.tex 不存在：先跑 build_evidence_tex.py（S1 产物）")]
    if not ledger.is_file():
        return [Finding(file="evidence/ledger.json", line=0, rule="evidence_tex_stale", severity="block",
                        message="没有 evidence/ledger.json：paper/evidence.tex 无从核对（S1 产物缺）")]
    try:
        doc = json.loads(ledger.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"evidence/ledger.json 不是合法 JSON（{exc}）") from exc
    expected, _ = render_tex(doc)
    diffs = tex_diff(expected, ev.read_text(encoding="utf-8"))
    if not diffs:
        return []
    d = diffs[0]
    return [Finding(
        file="paper/evidence.tex", line=d.line, rule="evidence_tex_stale", severity="block",
        message=(
            f"paper/evidence.tex 与台账按 S1 规则重渲染的结果不一致（{len(diffs)} 行不同；首处第 {d.line} 行）："
            f"手改过，或台账变了没重跑 build_evidence_tex.py"
        ),
        extra={"differing_lines": len(diffs), "expected": d.expected, "actual": d.actual},
    )]


def main(args: argparse.Namespace) -> GateResult:
    root = paths.data_root()
    P = paths.project_paths(root)
    result = GateResult(target=args.target)
    paper = layout.load_paper_config(root)

    # —— 章节 ——
    secs = paper.get("sections")
    if not isinstance(secs, list) or not secs:
        result.add(Finding(
            file="config/paper.json", line=0, rule="sections_unconfigured", severity="block",
            message="config/paper.json 缺非空 sections[]：章节顺序只认这一处真源，拼不出稿件",
        ))
        secs = []
    for s in secs:
        if not isinstance(s, str) or not (P["sections"] / f"{s}.tex").is_file():
            result.add(Finding(
                file=f"paper/sections/{s}.tex", line=0, rule="section_missing", severity="block",
                message=f"config/paper.json 的 sections[] 列了 {s!r}，但 paper/sections/{s}.tex 不存在",
                extra={"section": s},
            ))

    if not (P["config"] / "authorship.json").is_file():
        result.add(Finding(
            file="config/authorship.json", line=0, rule="authorship_missing", severity="warn",
            message="没有 config/authorship.json：作者块是 paper.json.authors[] 退回值或占位（署名视图以它为准）",
        ))

    # —— main.tex 与真源一致 ——
    main_tex = P["paper"] / "main.tex"
    if not main_tex.is_file():
        result.add(Finding(file="paper/main.tex", line=0, rule="main_tex_stale", severity="block",
                           message="paper/main.tex 不存在：先跑 build_main_tex.py"))
        scan = None
    else:
        disk = main_tex.read_text(encoding="utf-8")
        mode = CL.read_mode(disk)
        if mode is None:
            result.add(Finding(
                file="paper/main.tex", line=1, rule="main_tex_stale", severity="block",
                message="paper/main.tex 没有 `% harness-mode:` 标记：不是 build_main_tex.py 生成的",
            ))
        elif secs:
            from scripts.build_main_tex import render_main_tex

            try:
                expected, _ = render_main_tex(root, mode)
            except (ValueError, FileNotFoundError) as exc:
                expected = None
                result.add(Finding(file="paper/main.tex", line=0, rule="main_tex_stale", severity="block",
                                   message=f"按当前配置渲染不出 main.tex：{exc}"))
            if expected is not None and expected != disk:
                exp_lines, act_lines = expected.split("\n"), disk.split("\n")
                first = next((i for i in range(max(len(exp_lines), len(act_lines)))
                              if (exp_lines[i] if i < len(exp_lines) else None)
                              != (act_lines[i] if i < len(act_lines) else None)), 0)
                result.add(Finding(
                    file="paper/main.tex", line=first + 1, rule="main_tex_stale", severity="block",
                    message=(
                        f"paper/main.tex 与按当前 paper.json/authorship.json/模板重渲染的结果不一致（首处第 {first + 1} 行）："
                        f"手改过，或配置/模板变了没重建。重跑 build_main_tex.py --mode {mode} 与 compile_paper.py"
                    ),
                ))
        scan = layout.scan_tex(root)

    # —— 图 ——
    manifest = layout.load_manifest(root)
    if manifest is None:
        result.add(Finding(
            file="figures/figure_manifest.json", line=0, rule="figure_manifest_missing", severity="block",
            message="没有 figures/figure_manifest.json（S4 产物）：插入的图是否经过规格与画图无从对照",
        ))
    index = layout.manifest_index(manifest)
    used_figs: set[str] = set()
    if scan is not None:
        for w, ln, target in scan.missing_inputs:
            result.add(Finding(file=w, line=ln, rule="section_missing", severity="block",
                               message=f"\\input{{{target}}} 解析不到文件"))
        for g in scan.graphics:
            if not g.resolved:
                result.add(Finding(
                    file=g.file, line=g.line, rule="figure_file_missing", severity="block",
                    message=f"\\includegraphics{{{g.target}}} 找不到文件（查了 paper/ 与 \\graphicspath {scan.graphic_dirs}）",
                    extra={"target": g.target},
                ))
                continue
            hit = index.get(g.resolved)
            if hit is None:
                if manifest is not None:
                    result.add(Finding(
                        file=g.file, line=g.line, rule="figure_not_planned", severity="block",
                        message=f"插入的图 {g.resolved} 不在 figures/figure_manifest.json 里（没经 S4 规格与画图）",
                        extra={"target": g.target, "resolved": g.resolved},
                    ))
            else:
                used_figs.add(str(hit[0].get("name")))
    if manifest is not None:
        for fig in manifest.get("figures") or []:
            name = str(fig.get("name"))
            if name not in used_figs:
                result.add(Finding(
                    file="figures/figure_manifest.json", line=0, rule="planned_figure_unused", severity="warn",
                    message=f"manifest 里的图 {name} 没有被任何 \\includegraphics 插入",
                    extra={"figure": name},
                ))

    # —— 占位符（去注释后）——
    if scan is not None:
        for f in scan.files:
            if f.rel == "paper/evidence.tex":
                continue
            for i, line in enumerate(f.masked.split("\n"), start=1):
                for m in layout.PLACEHOLDER_RE.finditer(line):
                    result.add(Finding(
                        file=f.rel, line=i, rule="placeholder_left", severity="block",
                        message=f"占位符 {m.group(0)!r} 还在正文里：{line.strip()[:120]}",
                        extra={"token": m.group(0)},
                    ))

    # —— 证据宏 ——
    for f in _evidence_tex_findings(root):
        result.add(f)

    # —— 水印 ——
    record = CL.read_record(root)
    pdf = CL.build_files(root)["pdf"]
    if record is None or not pdf.is_file():
        result.add(Finding(
            file="build/paper.pdf", line=0, rule="pdf_missing", severity="block",
            message="没有编译记录或 build/paper.pdf：水印无从判起；先跑 compile_paper.py",
        ))
        return result
    mode = record.get("mode")
    probe = watermark_probe(pdf)
    if mode == "review":
        if not (probe["text_found"] and probe["pixels_visible"]):
            why = []
            if not probe["text_found"]:
                why.append("首页文字层（pdftotext -raw 去空白）里没有 NOTFORSUBMISSION")
            if not probe["pixels_visible"]:
                why.append(
                    f"首页 {RENDER_DPI} dpi 渲染图中部斜带的水印灰比例 {probe['band_ratio']:.3f}"
                    f"（对照带 {probe['control_ratio']:.3f}）不到阈值——文字在、看不见也算缺"
                )
            result.add(Finding(
                file="build/paper.pdf", line=1, rule="watermark_missing", severity="block",
                message="review 模式的审阅稿首页水印不可见：" + "；".join(why),
                extra=probe,
            ))
    elif mode == "final":
        if probe["text_found"]:
            result.add(Finding(
                file="build/paper.pdf", line=1, rule="watermark_present", severity="block",
                message="final 模式的 PDF 首页还有 NOT FOR SUBMISSION 水印文字",
                extra=probe,
            ))
    else:
        raise ValueError(f"build/compile_record.json 的 mode={mode!r} 不认识（只能是 review/final）")
    return result


if __name__ == "__main__":
    run_gate_main(main, description="S6 拼装闸：章节/图/占位符/水印/证据宏/main.tex 与真源一致（只读）",
                  prog="check_assembly.py")
