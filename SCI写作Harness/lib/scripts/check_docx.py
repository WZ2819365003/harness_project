#!/usr/bin/env python3
"""check_docx.py —— 可编辑 Word 稿的只读闸（W2 · LaTeX→Word，计划 §2-6；W5：`export_docx` 内也跑同一个 `check()`，S6 后置构建）。

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/check_docx.py [--json]

核**最近一次导出**的 Word 稿（导出记录 `layout` = `ieee` → `输出/可编辑稿/paper_editable.docx`；`single` →
`paper_editable_single.docx`）是不是**当前**稿件的忠实导出；IEEE 双栏版式另核版式（W3，表末四条）。不单独进阶段表（W5 起由 S6 的
后置构建器 `export_docx.py` 在导出后进程内调用，不合格 → 构建器退 2 → S6 FAIL）；
协议与其他闸相同（`--target/--json`，退出码只经 `protocol.exit_code`）。**一个字节都不写。**

| rule | severity | 判什么 |
|---|---|---|
| `docx_missing` | block | 没有 docx，或没有导出记录 `build/docx/export_record.json` |
| `docx_stale` | block | 记录里的输入摘要 ≠ 当前（`.tex`、台账、方法事实表、`.bbl`、图、模板改了没重导），或 docx 在导出后被改过（sha 不符） |
| `docx_unresolved_command` | block | docx 文字里残留 `\\命令` 或 `??`（未解析的交叉引用、pandoc 没认出的原始 TeX、没转成公式的数学） |
| `docx_citation_unresolved` | block | 残留 `[@key]`、`[?]` 或裸文献键（引用没转成 `[n]`） |
| `docx_figure_count` | block | docx 里的图数 ≠ `figures/figure_manifest.json` 的图数（无 manifest 时对比源里的 `\\includegraphics` 数） |
| `docx_equation_count` | block | docx 里的陈列公式（OMML `m:oMathPara`）数 < 源里的陈列公式环境数（`equation`/`align`/`\\[…\\]`…）；数学转不成 OMML 时 pandoc 会退成文字，这条就会少 |
| `docx_value_missing` | block | 正文引用的每个台账值（`\\EV` / `\\EVd`，按当前台账渲染）在 docx 对应段落（按书签切段；段外的查全文）里找不到 |
| `docx_bookmark_missing` | block | 当前源里每个 `% @P` 段在 docx 里都要有书签 `P_<id>`（两种版式都核） |
| `docx_not_two_column` | block | （ieee）摘要所在的节（第 2 节；没有摘要则第一个一级标题所在节）不是双栏 `w:cols w:num="2"` |
| `docx_geometry_mismatch` | block | （ieee）任一节的纸张、左右页边距，或双栏节的栏宽、栏间距与期望几何相差 > 0.03 in：期望几何**以样式参数文件为准**——`geometry.source = fixed` 时是样式文件的固定几何，`measure_from_pdf` 时是导出时实测的 `build/docx/layout_geometry.json`；没有几何文件也算 |
| `docx_equation_number_misaligned` | block | （ieee）陈列公式不是 **Word 原生带编号陈列公式**（`m:oMathPara > m:eqArr`，带号行以 `#` + `(n)` 结尾）：式号写在公式末尾、旧的「制表位 + 行内公式」结构、`#` 后不是 `(n)`；或原生编号的式号序列与源里的式号不一致 |
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from docx_kit import bbl as B  # noqa: E402
from docx_kit import record as R  # noqa: E402
from docx_kit import word_style as WS  # noqa: E402
from docx_kit.checks import GEOMETRY_TOL_IN, citation_leftovers, ieee_layout_findings, residual_commands  # noqa: E402
from docx_kit.docx_read import normalize, read_docx, segments  # noqa: E402
from docx_kit.geometry import read_geometry  # noqa: E402
from docx_kit.flatten import (  # noqa: E402
    FlattenError,
    equation_numbers,
    load_ev_map,
    plain_value,
    scan_sources,
)
from tex_kit.parse import parse_tex  # noqa: E402

DOCX_REL = f"输出/可编辑稿/{R.DOCX_NAME}"
__all__ = ["DOCX_REL", "GEOMETRY_TOL_IN", "check", "main"]


def _summ(diff: dict[str, list[str]]) -> str:
    out = []
    for k, label in (("changed", "改动"), ("added", "新增"), ("removed", "删除")):
        if diff.get(k):
            items = diff[k]
            out.append(f"{label} {', '.join(items[:5])}{' …' if len(items) > 5 else ''}")
    return "；".join(out)


def _cite_keys(root: Path, rec: dict) -> list[str]:
    keys = [r.get("key", "") for r in rec.get("references") or [] if isinstance(r, dict)]
    bbl = R.files(root)["bbl"]
    if bbl.is_file():
        try:
            keys += [e.key for e in B.read_bbl(bbl)]
        except B.BblError:
            pass
    return sorted({k for k in keys if k})


def _expected_figures(root: Path, scan) -> tuple[int, str]:
    mf = paths.project_paths(root)["figures"] / "figure_manifest.json"
    if mf.is_file():
        try:
            doc = json.loads(mf.read_text(encoding="utf-8"))
            figs = doc.get("figures") if isinstance(doc, dict) else None
            if isinstance(figs, list):
                return len(figs), "figures/figure_manifest.json"
        except (UnicodeDecodeError, json.JSONDecodeError):
            pass
    return (scan.includegraphics if scan is not None else 0), "源里的 \\includegraphics"


def main(args: argparse.Namespace) -> GateResult:
    return check(paths.data_root(), args.target)


def check(root: Path, target: str = "review") -> GateResult:
    """只读核对最近一次导出（`export_docx` 导出后在进程内调同一个函数）。"""
    root = Path(root)
    F = R.files(root)
    result = GateResult(target=target)

    rec = R.read_record(root)
    layout = R.layout_of(rec)
    docx_file = (root / rec["docx"]) if rec and isinstance(rec.get("docx"), str) else R.docx_for(root, layout)
    docx_rel = docx_file.relative_to(root).as_posix() if docx_file.is_relative_to(root) else str(docx_file)
    if not docx_file.is_file():
        result.add(Finding(file=docx_rel, line=0, rule="docx_missing", severity="block",
                           message="没有可编辑 Word 稿：先跑 compile_paper.py，再跑 export_docx.py"))
        return result
    if rec is None:
        result.add(Finding(file="build/docx/export_record.json", line=0, rule="docx_missing", severity="block",
                           message="有 docx 但没有导出记录：说不清它是哪一版源导出的；重跑 export_docx.py"))
        return result

    # —— 1. 过期：输入摘要 + docx 自身 ——
    diff = R.diff_inputs(rec.get("inputs") or [], R.export_inputs(root, layout))
    if any(diff.values()):
        result.add(Finding(
            file="build/docx/export_record.json", line=0, rule="docx_stale", severity="block",
            message=f"导出之后源变了（{_summ(diff)}）：Word 稿不是当前稿件导出的；重跑 export_docx.py"
                    f"（改了 .tex 还要先重编 compile_paper.py，参考文献编号取自 build/main.bbl）",
            extra=diff,
        ))
    actual = R.sha256_file(docx_file)
    if rec.get("docx_sha") != actual:
        result.add(Finding(
            file=docx_rel, line=0, rule="docx_stale", severity="block",
            message=f"{docx_file.name} 在导出之后被改过（sha256 与导出记录不符）：改稿请在副本上改，"
                    "用 word_diff.py 出改动报告；要干净的导出件就重跑 export_docx.py",
            extra={"recorded": rec.get("docx_sha"), "actual": actual},
        ))

    view = read_docx(docx_file)

    # —— 2. 残留命令 / 引用 ——
    grouped: "OrderedDict[str, list]" = OrderedDict()
    for lo in residual_commands(view):
        grouped.setdefault(lo.text, []).append(lo)
    for text, los in grouped.items():
        result.add(Finding(
            file=docx_rel, line=0, rule="docx_unresolved_command", severity="block",
            message=f"docx 文字里残留 {text!r} {len(los)} 处（首处：…{los[0].context}…）",
            extra={"text": text, "count": len(los)},
        ))
    cgroup: "OrderedDict[str, list]" = OrderedDict()
    for lo in citation_leftovers(view, _cite_keys(root, rec)):
        cgroup.setdefault(lo.text, []).append(lo)
    for text, los in cgroup.items():
        result.add(Finding(
            file=docx_rel, line=0, rule="docx_citation_unresolved", severity="block",
            message=f"引用没转成编号：{text!r} {len(los)} 处（首处：…{los[0].context}…）",
            extra={"text": text, "count": len(los)},
        ))

    # —— 3. 当前源：段落、陈列公式、图 ——
    try:
        scan = scan_sources(root)
    except FlattenError as exc:
        scan = None
        result.add(Finding(file="paper/main.tex", line=0, rule="docx_stale", severity="block",
                           message=f"读不了当前源来核对：{exc}"))
    expected_figs, fig_src = _expected_figures(root, scan)
    if view.images != expected_figs:
        result.add(Finding(
            file=docx_rel, line=0, rule="docx_figure_count", severity="block",
            message=f"docx 里有 {view.images} 张图，{fig_src} 有 {expected_figs} 张",
            extra={"docx": view.images, "expected": expected_figs, "source": fig_src},
        ))
    if scan is not None:
        src_eq = scan.display_equations
        if view.omath_para < src_eq:
            result.add(Finding(
                file=docx_rel, line=0, rule="docx_equation_count", severity="block",
                message=f"docx 里只有 {view.omath_para} 个陈列公式（OMML m:oMathPara；m:oMath 共 {view.omath}），"
                        f"源里有 {src_eq} 个陈列公式环境：有公式没转成 Word 公式",
                extra={"omath_para": view.omath_para, "omath": view.omath, "source": src_eq},
            ))

        # —— 4. 书签 ——
        for pid, f, ln in scan.paragraph_order:
            bm = scan.bookmarks[pid]
            if bm not in view.bookmarks:
                result.add(Finding(
                    file=f, line=ln, rule="docx_bookmark_missing", severity="block",
                    message=f"段 {pid} 在 docx 里没有书签 {bm}（Word 改动回收靠它对齐）",
                    extra={"paragraph_id": pid, "bookmark": bm},
                ))

        # —— 5. 台账值 ——
        ev = load_ev_map(root)
        pid_by_bm = {scan.bookmarks[pid]: pid for pid, _, _ in scan.paragraph_order}
        segs = segments(view, pid_by_bm)
        whole = normalize(view.text)
        for rel in scan.files:
            parsed = parse_tex((root / rel).read_text(encoding="utf-8"), file=rel)
            for para in parsed.paragraphs:
                seg = segs.get(para.paragraph_id) if para.paragraph_id else None
                hay = normalize(seg.text) if seg is not None else whole
                for r in para.ev_refs:
                    tex = ev.get((r.key, r.view))
                    if tex is None:
                        continue      # 键/视图不存在：check_numbers / flatten 的事
                    needle = normalize(plain_value(tex))
                    if needle and needle in hay:
                        continue
                    where = f"段 {para.paragraph_id} 里" if seg is not None else "全文里"
                    result.add(Finding(
                        file=rel, line=r.line, rule="docx_value_missing", severity="block",
                        message=f"{r.raw} 应渲染成 {needle!r}，docx {where}找不到",
                        extra={"key": r.key, "view": r.view, "expected": needle,
                               "paragraph_id": para.paragraph_id},
                    ))

    # —— 6. IEEE 双栏版式（W3）——
    if layout == "ieee":
        _check_ieee(root, F, docx_file, docx_rel, result, scan)
    return result


def _expected_geometry(root: Path, F: dict[str, Path], layout: str) -> dict | None:
    """期望几何以样式参数文件为准：`fixed` → 样式文件的固定几何；`measure_from_pdf` → 导出时实测的 layout_geometry.json。"""
    try:
        style = WS.load_style(R.style_path(root, layout))
    except WS.StyleError:
        style = None
    if style is not None and WS.geometry_source(style) == "fixed":
        return WS.fixed_geometry(style)
    return read_geometry(F["geometry"])


def _check_ieee(root: Path, F: dict[str, Path], docx_file: Path, docx_rel: str, result: GateResult,
                scan) -> None:
    geom = _expected_geometry(root, F, "ieee")
    lost = any(f.rule == "docx_equation_count" for f in result.findings)
    want = equation_numbers(scan) if scan is not None else None
    for f in ieee_layout_findings(docx_file, docx_rel, geom, want, skip_numbers=lost):
        result.add(f)


if __name__ == "__main__":
    run_gate_main(main, description="可编辑 Word 稿闸（只读）：docx 是否为当前稿件的忠实导出",
                  prog="check_docx.py")
