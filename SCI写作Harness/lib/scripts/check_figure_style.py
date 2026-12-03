#!/usr/bin/env python3
"""check_figure_style.py —— S4 图风格机械闸（**只读**；计划 §3C / §6C-15~18 / §7C-7~9 / §7G-17；契约 §十四）。

对 `figures/figure_spec.json` 的每张图，拿 `figures/figure_manifest.json` 条目与盘上产物（PDF / PNG）双向核：

| rule | 级别 | 什么意思 |
|---|---|---|
| `manifest_missing` | block | 没有 manifest，或盘上有产物却没有该图的 manifest 条目 |
| `spec_without_figure` | block | 规格里的图既没有产物也没有 manifest 条目（没画） |
| `figure_missing` | block | manifest 登记的产物文件不在盘上 |
| `figure_not_in_spec` | block | manifest 条目或 `figures/out/` 里的产物不在规格里 |
| `manifest_mismatch` | block | 产物 sha / 实测尺寸 / 规格行 sha / 数据 sha / 脚本 sha / 图层计数与盘上不符，或 manifest 不过 schema |
| `width_mismatch` | block | PDF 页框宽与画像列宽差 > 0.05 in |
| `font_not_embedded` | block | 有字体未嵌入 |
| `font_family_mismatch` | block | 字体不在画像允许集合也不在数学豁免集合（契约 §六） |
| `font_too_small` | block | 正文字体 < 7 pt，数学上下标 < 4.9 pt |
| `raster_object_forbidden` | block | 零栅格图型（line/bar/scatter/multi-panel/schematic）含栅格对象 |
| `raster_in_text_layer` | block | 有栅格对象且可提取文字少于图应有的文字（文字进了栅格层） |
| `raster_dpi_low` | block | 照片栅格 < 300 dpi |
| `text_not_extractable` | block | 须有文字层的图型没有可提取文字（无字体或无字符），或文字被转成路径 |
| `style_version_mismatch` | block | 条目 `style_version` ≠ 契约 `version`，或同稿不一致 |
| `plot_data_mismatch` | block | 内存重算的预期绘图数据与 manifest 预期 / 实际不符，系列缺多，点数 / 排序不符 |
| `series_without_label` | block | 系列既无图例也无直接标签；或数据图元没有绑定规格系列 |
| `override_without_reason` | block | 生效的覆盖未在规格声明（键或值不同）或理由为空白 |
| `role_color_inconsistent` | block | 同一角色全稿不同色（契约 C-01） |
| `error_band_mismatch` | block | 画了误差带但规格未声明口径，或声明了口径却没画（契约 C-06） |
| `schematic_text_mismatch` | block | 示意图（契约 1.1 C-11，按 gid 逐个比）：规格节点没有恰好一个 `node:<id>` 文字或文字不逐字相等；面板字母 / 标题、带标签的边、图元文字不在规格里；图里有规格没有的 `node:` 或没绑定 gid 的自由文字；文字包围盒出画幅；PDF 在节点包围盒里提不出节点文字；manifest `schematic.resolved` 与按当前方法事实表 / 台账重算的占位值不同（事实改了，图必须重画） |
| `schematic_text_hidden` | block | 示意图文字颜色不是墨色 / 注释灰 / 角色色（白字、半透明等看不见或看不清的字） |
| `layout_lint_failed` | block | 版式 lint（W9-1，`figure_kit.lint`，`save()` 在复现运行里跑、记进 manifest `layout`）：有未放行的 finding（每条一行：出画幅 / 文字重叠 / 图例压数据 / 线穿文字 / 刻度标签重叠）；非占位条目没有 `layout` 记录或记录的规则不全（旧 lint）；放行记录在当前规格 `layout_allow` 里找不到依据。检查器没有活图，**不重跑** lint，只信 manifest（manifest 只由控制器复现写） |
| `layout_allow_without_reason` | block | 规格 `layout_allow[]` 的理由去空白后不足 5 字（与 `override_without_reason` 同口径，契约 §九） |
| `grayscale_low_contrast` | warn | ΔL* < 15 且无线型 / 标记 / 纹理双编码（契约 §十） |
| `highlight_overused` | warn | 强调色角色全稿出现多于 1 次（契约 C-01） |
| `series_per_axis_over_4` | warn | 单轴折线图 > 4 条（契约 C-05） |
| `stroke_width_out_of_range` | warn | 数据线不在 0.75–1.0 pt（有 `lines.linewidth` 覆盖时上限随之）或柱边不在 0.5–0.75 pt |
| `figure_placeholder`（缺口 `figure_placeholder:<name>`） | gap | manifest 条目 `placeholder: true`（`draw_figures --placeholder`，计划 §13）：只核产物完整性（`figure_missing` / `manifest_mismatch`），**跳过** plot_data / 风格 / 栅格 / 字体判定；review 1 / submission 2 |
| `figure_image_model`（缺口 `figure_image_model:<name>`） | gap | （W11）manifest 条目 `render: image_model`（`figure_mode: image_model`，Codex image_gen 出的位图）：**跳过**矢量 / 字体 / 字号 / 栅格策略 / 文字层 / 实测绘图数据 / 系列 / 覆盖 / 版式 lint / 示意图 gid 逐字（位图无从判）；**照核** `figure_missing`、`manifest_mismatch`（产物 sha 与 `image_model.png_sha256` / `pdf_sha256`、规格行 / 数据文件 / 提示词文件的绑定、PDF 只嵌一张与 PNG 同像素的图、`effective_dpi` 与盘上重算一致）、`width_mismatch`（PDF 页框宽 = 栏宽）、`plot_data_mismatch`（预期绘图数据摘要：规格或数据改了）、`schematic_text_mismatch`（示意图占位值：事实表 / 台账改了）、`style_version_mismatch`；每图记缺口「位图出图，数值与文字由复核核对，投稿前需矢量或 600 dpi 线稿」；review 1 / submission 2 |
| `figure_raster_low_dpi` | warn | （W11）图像模型图的有效分辨率（PNG 像素宽 / PDF 页框宽）< 300 dpi |
| `figure_known_issues`（缺口 `figure_known_issues:<name>`） | gap / block | （W12）manifest 条目 `accepted_with_issues: true`（`draw_figures --accept-best` 把自检没过、或复核 needs_fix 的存档尝试带着已知问题装进稿件）：`config/paper.json.figure_ship_policy = ship_with_issues` → 缺口（review 1 / submission 2），**不**因自检未过而 block，问题逐条写进 S6 的图问题清单；`strict`（缺省）→ block（改回 ship_with_issues 或重画）。其余照 `figure_image_model` 核 |

规格 / 画像缺失或坏 → 执行错误 2。**只读**：预期绘图数据在内存里重算，不写任何文件（不写灰度预览）。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/check_figure_style.py \\
        --target review|submission [--json]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.paths import project_paths  # noqa: E402
from core.protocol import Finding, Gap, GateResult, run_gate_main  # noqa: E402
from figure_kit import image_model as IM  # noqa: E402
from figure_kit import lint as layout_lint  # noqa: E402
from figure_kit import plot_data  # noqa: E402
from figure_kit import schematic_spec as SS  # noqa: E402
from figure_kit.manifest import Manifest, ManifestEntry  # noqa: E402
from figure_kit.spec import (  # noqa: E402
    RASTER_POLICY,
    contract_version,
    font_allowed,
    font_is_math,
    load_profile,
    read_json,
    schema_errors,
    sha256_file,
    spec_row_sha,
    spec_rows,
)
from pdf_kit import figure_probe, grayscale  # noqa: E402

SPEC_FILE = "figures/figure_spec.json"
MANIFEST_FILE = "figures/figure_manifest.json"
OUT_DIR = "figures/out"
WIDTH_TOL_IN = 0.05
SIZE_TOL_IN = 0.01
MIN_FONT_PT = 7.0
MATH_SCRIPT_FACTOR = 0.7
LINE_W_RANGE = (0.75, 1.0)
BAR_EDGE_RANGE = (0.5, 0.75)
EPS = 1e-6
DATA_ARTIST_TYPES = ("Line2D", "Rectangle", "PathCollection", "PolyCollection")
BBOX_TOL_IN = 0.01
TEXT_MISMATCH = "schematic_text_mismatch"
TEXT_HIDDEN = "schematic_text_hidden"
TEMPLATE_FAMILY = {"IEEEtran": "serif"}


def _family(profile: dict) -> str:
    t = profile.get("template")
    if t in TEMPLATE_FAMILY:
        return TEMPLATE_FAMILY[t]
    fam = profile.get("figure_font_family")
    if fam in ("serif", "sans"):
        return fam
    raise ValueError(f"画像模板 {t!r} 没有登记图字体族（画像写 figure_font_family: serif|sans）")


def _column_width(profile: dict, width: str) -> float:
    key = {"single": "column_width_in", "double": "double_column_width_in"}[width]
    v = profile.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
        raise ValueError(f"画像缺 {key}（或不是正数）：{v!r}")
    return float(v)


class Ctx:
    def __init__(self, result: GateResult, root: Path):
        self.result = result
        self.root = root

    def add(self, rule: str, severity: str, message: str, *, file: str = MANIFEST_FILE, line: int = 0,
            **extra: Any) -> None:
        self.result.add(Finding(file=file, line=line, rule=rule, severity=severity, message=message,
                                extra=extra))


def _out_files(root: Path) -> dict[str, list[Path]]:
    """`figures/out/` 顶层的 pdf / png 按 stem 分组（`_gray/` 等子目录不算）。"""
    d = root / OUT_DIR
    out: dict[str, list[Path]] = defaultdict(list)
    if d.is_dir():
        for p in sorted(d.iterdir()):
            if p.is_file() and p.suffix.lower() in (".pdf", ".png"):
                out[p.stem].append(p)
    return out


def _check_outputs(ctx: Ctx, name: str, entry: ManifestEntry) -> tuple[Path | None, Path | None]:
    pdf = png = None
    fmts = {o.format for o in entry.outputs}
    if fmts != {"pdf", "png"}:
        ctx.add("manifest_mismatch", "block", f"{name}：manifest 产物应恰好 pdf + png，登记的是 {sorted(fmts)}",
                figure=name)
    for o in entry.outputs:
        p = ctx.root / o.path
        if not p.is_file():
            ctx.add("figure_missing", "block", f"{name}：manifest 登记的产物 {o.path} 不在盘上", figure=name,
                    path=o.path)
            continue
        if sha256_file(p) != o.sha256:
            ctx.add("manifest_mismatch", "block",
                    f"{name}：{o.path} 的 sha256 与 manifest 不符（产物在画图之后被改过或换过）",
                    figure=name, path=o.path)
        if o.format == "pdf":
            pdf = p
            w, h = figure_probe.page_box_in(p)
        else:
            png = p
            from PIL import Image

            with Image.open(p) as im:
                px_w, px_h = im.size
            dpi = o.dpi or 600
            w, h = px_w / dpi, px_h / dpi
        if abs(w - o.width_in) > SIZE_TOL_IN or abs(h - o.height_in) > SIZE_TOL_IN:
            ctx.add("manifest_mismatch", "block",
                    f"{name}：{o.path} 实测 {w:.3f}×{h:.3f} in，manifest 记 {o.width_in}×{o.height_in} in",
                    figure=name, path=o.path)
    return pdf, png


def _check_bindings(ctx: Ctx, name: str, row: dict, entry: ManifestEntry, *,
                    script_note: str = "出图脚本 {path} 与 manifest 记录的 sha 不符（脚本改过但没重跑）") -> None:
    if entry.kind != row.get("kind"):
        ctx.add("manifest_mismatch", "block", f"{name}：manifest kind={entry.kind} 与规格 kind={row.get('kind')} 不符",
                figure=name)
    if entry.spec_sha256 != spec_row_sha(row):
        ctx.add("manifest_mismatch", "block",
                f"{name}：规格行在画图之后改过（manifest spec_sha256 与当前规格行不符）——重画", figure=name)
    want = {f"evidence/{d['file']}" for d in row.get("data") or []}
    have = {d.path for d in entry.data_files}
    if want != have:
        ctx.add("manifest_mismatch", "block",
                f"{name}：manifest 数据文件 {sorted(have)} 与规格 {sorted(want)} 不一致", figure=name)
    for d in entry.data_files:
        p = ctx.root / d.path
        if not p.is_file() or sha256_file(p) != d.sha256:
            ctx.add("manifest_mismatch", "block",
                    f"{name}：数据文件 {d.path} 在画图之后变了（或不在了）——重画", figure=name, path=d.path)
    sp = ctx.root / entry.script.path
    if not sp.is_file() or sha256_file(sp) != entry.script.sha256:
        ctx.add("manifest_mismatch", "block", f"{name}：" + script_note.format(path=entry.script.path),
                figure=name, path=entry.script.path)


def _check_placeholder(ctx: Ctx, name: str, row: dict, entry: ManifestEntry) -> None:
    """占位条目（计划 §13）：产物完整性 + 规格行 / 出图脚本绑定照核，其余判定跳过，记缺口。"""
    _check_outputs(ctx, name, entry)
    if entry.kind != row.get("kind"):
        ctx.add("manifest_mismatch", "block", f"{name}：占位条目 kind={entry.kind} 与规格 kind={row.get('kind')} 不符",
                figure=name)
    if entry.spec_sha256 != spec_row_sha(row):
        ctx.add("manifest_mismatch", "block",
                f"{name}：规格行在占位图生成之后改过——重跑 draw_figures --placeholder --redraw {name}", figure=name)
    sp = ctx.root / entry.script.path
    if not sp.is_file() or sha256_file(sp) != entry.script.sha256:
        ctx.add("manifest_mismatch", "block", f"{name}：占位出图脚本 {entry.script.path} 与 manifest 记录的 sha 不符",
                figure=name, path=entry.script.path)
    gap_id = f"figure_placeholder:{name}"
    ctx.add("figure_placeholder", "gap",
            f"{name}：这是占位图（Codex 额度用尽时的临时产物，不含任何数据），没有做 plot_data / 风格 / 栅格判定；"
            f"额度恢复后 draw_figures --go 换成真图", figure=name, gap_id=gap_id)
    ctx.result.add_gap(Gap(
        gap_id=gap_id, blocked_claims=[],
        closing_condition=f"Codex 额度恢复后跑 draw_figures.py --go（占位图不计为已有产物）画出 {name} 的真图，"
                          f"过 check_figure_style 与 review_figures --run",
        owner="控制器（Codex 画图：draw_figures.py --go）", status="open",
    ))


def _check_image_model(ctx: Ctx, name: str, row: dict, entry: ManifestEntry, profile: dict, evidence: Path,
                       sources) -> None:
    """图像模型条目（W11，契约「图像模型模式」节）：位图无从判矢量 / 字体 / 文字层 / 实测数据 / lint，改核产物与绑定、栏宽、
    有效分辨率、预期绘图数据与示意图占位值，记缺口 `figure_image_model:<name>`。"""
    from PIL import Image

    pdf, png = _check_outputs(ctx, name, entry)
    _check_bindings(ctx, name, row, entry,
                    script_note="提示词文件 {path} 与 manifest 记录的 sha 不符（出图之后被改过或删了）——重画或恢复")
    im = entry.image_model or {}
    outs = {o.format: o for o in entry.outputs}
    for fmt_, key in (("png", "png_sha256"), ("pdf", "pdf_sha256")):
        o = outs.get(fmt_)
        if o is not None and im.get(key) != o.sha256:
            ctx.add("manifest_mismatch", "block",
                    f"{name}：manifest image_model.{key} 与 outputs 里 {o.path} 的 sha256 不符（条目被改过）", figure=name)
    if im.get("prompt_sha256") != entry.script.sha256 or im.get("prompt_path") != entry.script.path:
        ctx.add("manifest_mismatch", "block",
                f"{name}：manifest image_model 的提示词（{im.get('prompt_path')}）与 script 记录（{entry.script.path}）不符",
                figure=name)
    if pdf is None:
        return _image_gap(ctx, name)
    rel = f"{OUT_DIR}/{pdf.name}"
    w, _h = figure_probe.page_box_in(pdf)
    want = _column_width(profile, row.get("width", "single"))
    if abs(w - want) > WIDTH_TOL_IN:
        ctx.add("width_mismatch", "block",
                f"{name}：PDF 页框宽 {w:.3f} in，画像 {row.get('width')} 栏宽 {want} in（差 > {WIDTH_TOL_IN} in）",
                file=rel, figure=name, width_in=round(w, 4), expected_in=want)
    if png is not None:
        with Image.open(png) as img:
            px_w, px_h = img.size
        rasters = figure_probe.raster_objects(pdf)
        if len(rasters) != 1 or (rasters[0].width, rasters[0].height) != (px_w, px_h):
            got = ", ".join(f"{r.width}×{r.height}" for r in rasters) or "无"
            ctx.add("manifest_mismatch", "block",
                    f"{name}：PDF 应只嵌一张与 PNG 同像素（{px_w}×{px_h}）的图，实测 {got}——PDF 不是 PNG 原样包的",
                    file=rel, figure=name)
        dpi = px_w / w if w > 0 else 0.0
        recorded = im.get("effective_dpi")
        if not isinstance(recorded, (int, float)) or abs(float(recorded) - dpi) > 0.5:
            ctx.add("manifest_mismatch", "block",
                    f"{name}：manifest effective_dpi={recorded}，盘上 PNG {px_w} px / PDF 页宽 {w:.3f} in = {dpi:.1f} dpi",
                    figure=name)
        if list(im.get("png_px") or []) != [px_w, px_h]:
            ctx.add("manifest_mismatch", "block",
                    f"{name}：manifest png_px={im.get('png_px')} 与盘上 PNG {px_w}×{px_h} 不符", figure=name)
        if dpi + EPS < IM.LOW_DPI:
            ctx.add("figure_raster_low_dpi", "warn",
                    f"{name}：位图有效分辨率 {dpi:.1f} dpi < {IM.LOW_DPI:g}（PNG {px_w} px 印成 {w:.2f} in 宽）——"
                    f"用 image_gen 的更高分辨率重出，或投稿前换矢量图", file=rel, figure=name, dpi=round(dpi, 1))
    _check_expected_plot_data(ctx, name, row, entry, evidence)
    if row.get("kind") == "schematic":
        _check_resolved(ctx, name, row, entry, sources)
    _image_gap(ctx, name)


def _image_gap(ctx: Ctx, name: str) -> None:
    gap_id = f"figure_image_model:{name}"
    ctx.add("figure_image_model", "gap",
            f"{name}：位图出图（图像模型 image_gen，render=image_model），数值与文字由复核核对（review_figures：逐字 / 逐边 / "
            f"逐值），投稿前需矢量或 600 dpi 线稿；本闸只核产物 sha、栏宽、有效分辨率与规格 / 数据 / 提示词绑定",
            figure=name, gap_id=gap_id)
    ctx.result.add_gap(Gap(
        gap_id=gap_id, blocked_claims=[],
        closing_condition=f"投稿前把 {name} 换成矢量图（figure_mode=script 重画）或 ≥ 600 dpi 的线稿，"
                          f"过 check_figure_style 与 review_figures",
        owner="研究团队（投稿前出矢量图或高分辨率线稿）", status="open",
    ))


def _known_issues(ctx: Ctx, name: str, entry: ManifestEntry, policy: str) -> None:
    """（W12）带已知问题接受的图：ship_with_issues → 缺口 `figure_known_issues:<name>`；strict → block。"""
    gap_id = f"figure_known_issues:{name}"
    what = (f"{name}：带已知问题出件（draw_figures --accept-best，第 {entry.accepted_attempt} 次存档尝试，自动评分 "
            f"{entry.accepted_score if entry.accepted_score is None else round(float(entry.accepted_score), 3)} / 3；"
            "自检没过或复核 needs_fix）")
    if policy != IM.SHIP_WITH_ISSUES:
        ctx.add("figure_known_issues", "block",
                what + f"，但 figure_ship_policy={policy}：改回 ship_with_issues，或重画到自检与复核都通过",
                figure=name, gap_id=gap_id)
        return
    ctx.add("figure_known_issues", "gap",
            what + "：按 figure_ship_policy=ship_with_issues 放行出件，问题逐条见 S6 的图问题清单（输出/审阅稿/图问题清单.md）",
            figure=name, gap_id=gap_id)
    ctx.result.add_gap(Gap(
        gap_id=gap_id, blocked_claims=[],
        closing_condition=f"重画 {name}（draw_figures --go --redraw {name}：ship_with_issues 下图只出一次，须点名重画；或改回脚本出图）到自检通过、"
                          f"review_figures 复核 pass",
        owner="研究团队（带已知问题出件的图）", status="open",
    ))


def _check_expected_plot_data(ctx: Ctx, name: str, row: dict, entry: ManifestEntry, evidence: Path) -> None:
    """图像模型条目只有**预期**绘图数据：按规格 / 数据现算的摘要与 manifest 记的比（规格或数据在出图之后改过 → 重画）。"""
    try:
        expected = plot_data.expected_series(row, evidence)
    except plot_data.PlotDataError as exc:
        ctx.add("plot_data_mismatch", "block", f"{name}：按规格算不出预期绘图数据——{exc}", figure=name)
        return
    have = {p.series: p for p in entry.plot_data}
    want = {e.series: e for e in expected}
    for s in sorted(set(want) - set(have)):
        ctx.add("plot_data_mismatch", "block", f"{name}：系列 {s} 在 manifest plot_data 里没有", figure=name, series=s)
    for s in sorted(set(have) - set(want)):
        ctx.add("plot_data_mismatch", "block", f"{name}：manifest plot_data 多出规格没有的系列 {s}", figure=name,
                series=s)
    for s in sorted(set(want) & set(have)):
        e, p = want[s], have[s]
        if p.expected_sha256 != e.sha256 or p.n_points != e.n_points or p.sorted_by != e.sorted_by:
            ctx.add("plot_data_mismatch", "block",
                    f"{name}：系列 {s} 的预期绘图数据变了（规格或数据在出图之后改过；现在 {e.n_points} 点）——按新数据重画",
                    figure=name, series=s)


def _check_resolved(ctx: Ctx, name: str, row: dict, entry: ManifestEntry, sources) -> None:
    """图像模型示意图：manifest 记的占位替换值与按当前事实表 / 台账重算的比（事实改了，图必须重画）。"""
    sch = row.get("schematic")
    if not isinstance(sch, dict):
        return
    if entry.schematic is None:
        ctx.add(TEXT_MISMATCH, "block", f"{name}：manifest 条目没有 schematic 占位记录（resolved）——重画", figure=name)
        return
    src = sources()
    mapping, errors = SS.resolve_tokens(SS.placeholders(sch), src.facts, src.ledger)
    bad = {e.token for e in errors}
    for e in errors:
        ctx.add(TEXT_MISMATCH, "block", f"{name}：占位 {e.token} 现在解析不了（{e.message}）——修规格或事实表 / 台账后重画",
                figure=name, placeholder=e.token)
    recorded = dict(entry.schematic.get("resolved") or {})
    changed = sorted(t for t in set(mapping) | set(recorded) if t not in bad and mapping.get(t) != recorded.get(t))
    if changed:
        detail = "；".join(f"{t}：图里 {recorded.get(t)!r} → 现在 {mapping.get(t)!r}" for t in changed[:6])
        ctx.add(TEXT_MISMATCH, "block", f"{name}：占位替换值与出图时不同（方法事实表 / 台账改了，图必须重画）：{detail}",
                figure=name, placeholders=changed)


def _check_pdf(ctx: Ctx, name: str, row: dict, entry: ManifestEntry, pdf: Path, family: str,
               profile: dict, extra_fonts: tuple[str, ...] = ()) -> None:
    kind = row.get("kind")
    policy = RASTER_POLICY[kind]
    rel = f"{OUT_DIR}/{pdf.name}"
    w, _ = figure_probe.page_box_in(pdf)
    want = _column_width(profile, row.get("width", "single"))
    if abs(w - want) > WIDTH_TOL_IN:
        ctx.add("width_mismatch", "block",
                f"{name}：PDF 页框宽 {w:.3f} in，画像 {row.get('width')} 栏宽 {want} in（差 > {WIDTH_TOL_IN} in）",
                file=rel, figure=name, width_in=round(w, 4), expected_in=want)

    fonts = figure_probe.fonts(pdf)
    for f in fonts:
        if not f.embedded:
            ctx.add("font_not_embedded", "block", f"{name}：字体 {f.base_name} 未嵌入", file=rel, figure=name,
                    font=f.base_name)
        if not font_allowed(f.base_name, family, extra_fonts) and not font_is_math(f.base_name, family, extra_fonts):
            ctx.add("font_family_mismatch", "block",
                    f"{name}：字体 {f.base_name} 不在画像允许集合（{family}）也不在数学豁免集合（契约 §六）",
                    file=rel, figure=name, font=f.base_name)

    runs = figure_probe.text_font_sizes(pdf)
    small = []
    for r in runs:
        floor = MIN_FONT_PT * (MATH_SCRIPT_FACTOR if font_is_math(r.font, family, extra_fonts) else 1.0)
        if r.size_pt + EPS < floor:
            small.append((r.size_pt, r.text, r.font, floor))
    if small:
        small.sort()
        s = small[0]
        ctx.add("font_too_small", "block",
                f"{name}：{len(small)} 段文字小于下限，最小 {s[0]:.2f} pt（{s[1]!r}，{s[2]}，下限 {s[3]:.1f} pt）",
                file=rel, figure=name, min_pt=s[0], count=len(small))

    rasters = figure_probe.raster_objects(pdf)
    if rasters and not policy.raster_allowed:
        ctx.add("raster_object_forbidden", "block",
                f"{name}：{kind} 图应零栅格，PDF 里有 {len(rasters)} 个栅格对象（契约 §七）",
                file=rel, figure=name, count=len(rasters))
    if policy.min_dpi is not None:
        for r in rasters:
            if r.min_ppi is not None and r.min_ppi + EPS < policy.min_dpi:
                ctx.add("raster_dpi_low", "block",
                        f"{name}：栅格对象 #{r.num} 只有 {r.min_ppi:g} dpi（{kind} 至少 {policy.min_dpi}）",
                        file=rel, figure=name, ppi=r.min_ppi)
    chars = figure_probe.text_chars(pdf)
    expected_chars = entry.layers.text_objects
    if policy.text_required and (not fonts or chars == 0):
        ctx.add("text_not_extractable", "block",
                f"{name}：{kind} 图必须有可提取文字层，实测字体 {len(fonts)} 个、可提取字符 {chars} 个",
                file=rel, figure=name, fonts=len(fonts), chars=chars)
    elif chars < expected_chars:
        if rasters:
            ctx.add("raster_in_text_layer", "block",
                    f"{name}：图应有 {expected_chars} 个文字字符，PDF 只能提取 {chars} 个且含栅格对象——文字进了栅格层",
                    file=rel, figure=name, chars=chars, expected=expected_chars)
        else:
            ctx.add("text_not_extractable", "block",
                    f"{name}：图应有 {expected_chars} 个文字字符，PDF 只能提取 {chars} 个（文字被转成路径？）",
                    file=rel, figure=name, chars=chars, expected=expected_chars)

    if entry.layers.raster_allowed != policy.raster_allowed or entry.layers.raster_objects != len(rasters):
        ctx.add("manifest_mismatch", "block",
                f"{name}：manifest 图层记录（raster_allowed={entry.layers.raster_allowed}, "
                f"raster_objects={entry.layers.raster_objects}）与策略 / 实测（{policy.raster_allowed}, {len(rasters)}）不符",
                figure=name)


def _check_plot_data(ctx: Ctx, name: str, row: dict, entry: ManifestEntry, evidence: Path) -> None:
    try:
        expected = plot_data.expected_series(row, evidence)
    except plot_data.PlotDataError as exc:
        ctx.add("plot_data_mismatch", "block", f"{name}：按规格算不出预期绘图数据——{exc}", figure=name)
        return
    have = {p.series: p for p in entry.plot_data}
    want = {e.series: e for e in expected}
    for s in sorted(set(want) - set(have)):
        ctx.add("plot_data_mismatch", "block", f"{name}：系列 {s} 在 manifest plot_data 里没有", figure=name, series=s)
    for s in sorted(set(have) - set(want)):
        ctx.add("plot_data_mismatch", "block", f"{name}：manifest plot_data 多出规格没有的系列 {s}", figure=name,
                series=s)
    for s in sorted(set(want) & set(have)):
        e, p = want[s], have[s]
        if plot_data.series_sha(p.series, list(p.x), list(p.y)) != p.actual_sha256:
            ctx.add("manifest_mismatch", "block", f"{name}：系列 {s} 的 plot_data x/y 与其 actual_sha256 不符",
                    figure=name, series=s)
        if p.expected_sha256 != e.sha256:
            ctx.add("plot_data_mismatch", "block",
                    f"{name}：系列 {s} 的预期绘图数据变了（规格或数据在画图之后改过）——重画", figure=name, series=s)
        if p.actual_sha256 != e.sha256:
            ctx.add("plot_data_mismatch", "block",
                    f"{name}：系列 {s} 实际画出的数据与规格预期不符（预期 {e.n_points} 点 y={list(e.y)[:6]}…，"
                    f"实际 {len(p.y)} 点 y={list(p.y)[:6]}…）",
                    figure=name, series=s, expected_sha256=e.sha256, actual_sha256=p.actual_sha256)
        if p.n_points != e.n_points or len(p.y) != e.n_points or p.sorted_by != e.sorted_by:
            ctx.add("plot_data_mismatch", "block",
                    f"{name}：系列 {s} 点数 / 排序不符（预期 n={e.n_points} sorted_by={e.sorted_by}，"
                    f"manifest n={p.n_points} 实画 {len(p.y)} sorted_by={p.sorted_by}）", figure=name, series=s)


def _check_series(ctx: Ctx, name: str, row: dict, entry: ManifestEntry) -> None:
    schematic_kind = row.get("kind") == "schematic"

    def structural(series: str) -> bool:
        """参考线 `ref:*`；示意图结构件 gid 只在 `kind: schematic` 里算（数据图里照样按系列判）。"""
        return series.startswith("ref:") or (schematic_kind and series.startswith(SS.GID_PREFIXES))

    labeled = {a.series for a in entry.artists if a.type == "Text" and a.series}
    for s in entry.series:
        if s.name not in labeled:
            ctx.add("series_without_label", "block",
                    f"{name}：系列 {s.name} 既没有图例项也没有直接标签（契约 §二、C-04）", figure=name, series=s.name)
    spec_names = {s.get("name") for s in row.get("series") or []}
    extra = sorted({a.series for a in entry.artists if a.type in DATA_ARTIST_TYPES and a.series
                    and not structural(a.series) and a.series not in spec_names})
    if extra:
        ctx.add("plot_data_mismatch", "block",
                f"{name}：图里画了规格没有的系列 {extra}（规格 series：{sorted(spec_names)}）", figure=name,
                series=extra)
    unbound = [a for a in entry.artists if a.type in DATA_ARTIST_TYPES and a.series is None]
    if unbound:
        types = sorted({a.type for a in unbound})
        ctx.add("series_without_label", "block",
                f"{name}：{len(unbound)} 个数据图元（{', '.join(types)}）没有绑定规格系列——只经 charts.* 画，"
                f"不要裸画（契约 §八）", figure=name, count=len(unbound))
    flags = {o.get("key"): o.get("value") for o in entry.overrides_applied}
    if not flags.get("grayscale.direct_labels"):
        for pair in grayscale.low_contrast_pairs([s.to_json() for s in entry.series]):
            ctx.add("grayscale_low_contrast", "warn",
                    f"{name}：系列 {pair.a} 与 {pair.b} 灰度 ΔL*={pair.delta_l} < {grayscale.DELTA_L_THRESHOLD:g} "
                    f"且线型 / 标记 / 纹理相同——改角色或加双编码，按实际尺寸看灰度预览", figure=name,
                    delta_l=pair.delta_l)
    if row.get("kind") == "line":
        n_lines = {a.series for a in entry.artists if a.type == "Line2D" and a.series and not a.series.startswith("ref:")}
        if len(n_lines) > 4:
            ctx.add("series_per_axis_over_4", "warn", f"{name}：单轴折线图 {len(n_lines)} 条 > 4（契约 C-05）",
                    figure=name)
    lw_hi = max(LINE_W_RANGE[1], float(flags.get("lines.linewidth") or 0.0))
    bad = []
    for a in entry.artists:
        if a.series is None or structural(a.series) or a.linewidth is None:
            continue
        if a.type == "Line2D" and not (LINE_W_RANGE[0] - EPS <= a.linewidth <= lw_hi + EPS):
            bad.append(f"线 {a.series} {a.linewidth:g} pt")
        if a.type == "Rectangle" and not (BAR_EDGE_RANGE[0] - EPS <= a.linewidth <= BAR_EDGE_RANGE[1] + EPS):
            bad.append(f"柱边 {a.series} {a.linewidth:g} pt")
    if bad:
        ctx.add("stroke_width_out_of_range", "warn",
                f"{name}：线宽不在契约范围（数据线 0.75–{lw_hi:g} pt、柱边 0.5–0.75 pt）：{'；'.join(sorted(set(bad))[:5])}",
                figure=name)
    band = any(a.type == "PolyCollection" and a.series and not structural(a.series) for a in entry.artists)
    eb = row.get("error_bars") or {}
    declared = eb.get("kind") not in (None, "none")
    if band and not declared:
        ctx.add("error_band_mismatch", "block",
                f"{name}：画了误差带但规格 error_bars 没声明口径（SD / SE / CI95，契约 C-06）", figure=name)
    if declared and not band:
        ctx.add("error_band_mismatch", "block",
                f"{name}：规格声明误差口径 {eb.get('kind')} 但图里没有误差带（用 charts.error_band）", figure=name)


def _check_overrides(ctx: Ctx, name: str, row: dict, entry: ManifestEntry) -> None:
    declared = {o.get("key"): o for o in row.get("style_overrides") or []}
    for key, o in declared.items():
        if len(str(o.get("reason", "")).strip()) < 5:
            ctx.add("override_without_reason", "block",
                    f"{name}：规格覆盖 {key} 的理由为空白或太短（契约 §九）", file=SPEC_FILE, figure=name, key=key)
    for o in entry.overrides_applied:
        key = o.get("key")
        d = declared.get(key)
        if d is None or d.get("value") != o.get("value"):
            ctx.add("override_without_reason", "block",
                    f"{name}：生效的覆盖 {key}={o.get('value')!r} 没有在规格 style_overrides 里声明"
                    f"（规格：{None if d is None else d.get('value')!r}）——覆盖必须在规格里写值与理由",
                    figure=name, key=key)
        elif len(str(o.get("reason", "")).strip()) < 5:
            ctx.add("override_without_reason", "block", f"{name}：生效的覆盖 {key} 没有理由", figure=name, key=key)


def _check_layout(ctx: Ctx, name: str, row: dict, entry: ManifestEntry) -> None:
    """版式 lint（W9-1）：只读 manifest 的 `layout` 记录（没有活图，不重跑），按当前规格的 `layout_allow` 复核放行。"""
    allow = list(row.get("layout_allow") or [])
    for j, a in enumerate(allow):
        if not isinstance(a, dict) or len(str(a.get("reason") or "").strip()) < layout_lint.LAYOUT_ALLOW_REASON_MIN:
            rule = a.get("rule") if isinstance(a, dict) else None
            ctx.add("layout_allow_without_reason", "block",
                    f"{name}：规格 layout_allow[{j}]（{rule}）的理由为空白或太短（去空白后 < "
                    f"{layout_lint.LAYOUT_ALLOW_REASON_MIN} 字，契约 §九）——不放行", file=SPEC_FILE, figure=name,
                    index=j)
    lay = entry.layout
    if lay is None:
        ctx.add("layout_lint_failed", "block",
                f"{name}：manifest 条目没有版式 lint 记录（layout）——lint 没跑过，检查器没有活图、不能重跑；"
                f"经 save() 重画（控制器复现时写入）", figure=name)
        return
    missing = [r for r in layout_lint.RULES if r not in (lay.get("rules") or [])]
    if missing:
        ctx.add("layout_lint_failed", "block",
                f"{name}：manifest 的版式 lint 记录没跑全规则（缺 {', '.join(missing)}，旧版 lint）——重画", figure=name,
                missing=missing)
    for f in lay.get("findings") or []:
        arts = ", ".join(f.get("artists") or [])
        ctx.add("layout_lint_failed", "block", f"{name}：版式 lint {f.get('rule')}：{f.get('message')}（{arts}）",
                figure=name, lint_rule=f.get("rule"), artists=list(f.get("artists") or []))
    for f in lay.get("allowed") or []:
        if layout_lint.match_allow(f.get("rule"), f.get("texts") or [], allow) is None:
            ctx.add("layout_lint_failed", "block",
                    f"{name}：manifest 记为放行的版式 lint {f.get('rule')}（{', '.join(f.get('artists') or [])}）"
                    f"在当前规格 layout_allow 里找不到依据（同 rule、text_contains 命中、理由 ≥ 5 字）——改规格或重画",
                    figure=name, lint_rule=f.get("rule"), artists=list(f.get("artists") or []))


_MATH_RE = re.compile(r"(?<!\\)\$.*?(?<!\\)\$", re.S)


def _plain_pieces(text: str) -> list[str]:
    """PDF 核字用：去掉 `$…$` 数学段（其字形另算）后的各段纯文字（去全部空白）。"""
    return [p for p in ("".join(seg.split()) for seg in _MATH_RE.split(text)) if p]


def _check_schematic(ctx: Ctx, name: str, row: dict, entry: ManifestEntry, pdf: Path | None, sources) -> None:
    """示意图文字逐 gid 核（契约 1.1 C-11；计划 §六-1 a/b/c/d、§六-2）。"""
    sch = row.get("schematic")
    if not isinstance(sch, dict):
        return  # 规格闸（check_figure_spec）负责
    if entry.schematic is None:
        ctx.add(TEXT_MISMATCH, "block",
                f"{name}：manifest 条目没有 schematic 文字记录——示意图用 figure_kit.schematic 原语画、经 save() 落盘后重画",
                figure=name)
        return
    src = sources()
    tokens = SS.placeholders(sch)
    mapping, errors = SS.resolve_tokens(tokens, src.facts, src.ledger)
    bad_tokens = {e.token for e in errors}
    for e in errors:
        ctx.add(TEXT_MISMATCH, "block", f"{name}：占位 {e.token} 现在解析不了（{e.message}）——修规格或事实表 / 台账后重画",
                figure=name, placeholder=e.token)
    recorded = dict(entry.schematic.get("resolved") or {})
    changed = sorted(t for t in set(mapping) | set(recorded)
                     if t not in bad_tokens and mapping.get(t) != recorded.get(t))
    if changed:
        detail = "；".join(f"{t}：图里 {recorded.get(t)!r} → 现在 {mapping.get(t)!r}" for t in changed[:6])
        ctx.add(TEXT_MISMATCH, "block",
                f"{name}：占位替换值与出图时不同（方法事实表 / 台账改了，图必须重画）：{detail}",
                figure=name, placeholders=changed)
    exp = SS.expected(SS.resolve_schematic(sch, mapping))
    texts = list(entry.schematic.get("texts") or [])
    pdf_out = next((o for o in entry.outputs if o.format == "pdf"), None)
    W = pdf_out.width_in if pdf_out else None
    H = pdf_out.height_in if pdf_out else None
    from figure_kit import sci_style

    allowed = sci_style.schematic_text_colors()
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)

    def mismatch(msg: str, **extra: Any) -> None:
        ctx.add(TEXT_MISMATCH, "block", f"{name}：{msg}", figure=name, **extra)

    for t in texts:
        gid, text, color = t.get("gid"), str(t.get("text", "")), str(t.get("color", "")).upper()
        shown = " ".join(text.split())
        if color not in allowed:
            ctx.add(TEXT_HIDDEN, "block",
                    f"{name}：文字 {shown!r}（{gid or '无 gid'}）颜色 {color} 不是墨色 / 注释灰 / 角色色——白字、半透明字不许用"
                    f"（契约 1.1 C-11）", figure=name, gid=gid, color=color)
        x0, y0, x1, y1 = (float(v) for v in t.get("bbox_in") or (0, 0, 0, 0))
        if W is not None and (x0 < -BBOX_TOL_IN or y0 < -BBOX_TOL_IN or x1 > W + BBOX_TOL_IN or y1 > H + BBOX_TOL_IN):
            mismatch(f"文字 {shown!r}（{gid or '无 gid'}）包围盒 [{x0:.3f}, {y0:.3f}, {x1:.3f}, {y1:.3f}] in 出了画幅"
                     f"（{W}×{H} in）", gid=gid)
        kind, ident = SS.gid_kind(gid)
        if kind is None:
            mismatch(f"文字 {shown!r} 没有绑定规格（gid={gid!r}）：示意图里的字只能经 schematic 原语按规格画", gid=gid)
            continue
        groups[(kind, ident)].append(t)

    def one(kind: str, ident: str, what: str) -> dict | None:
        got = groups.get((kind, ident), [])
        if len(got) != 1:
            mismatch(f"{what} 应恰好画一次，图里有 {len(got)} 处", gid=f"{kind}:{ident}")
            return None
        return got[0]

    pdf_checks: list[tuple[str, dict]] = []
    for nid, want in exp.nodes.items():
        rec = one("node", nid, f"规格节点 {nid}")
        if rec is None:
            continue
        if SS.norm_text(rec["text"]) != SS.norm_text(want):
            mismatch(f"节点 {nid} 画的是 {' '.join(str(rec['text']).split())!r}，规格是 {want!r}（逐字，C-11）",
                     gid=f"node:{nid}")
        else:
            pdf_checks.append((want, rec))
    for kind, ident in sorted(groups):
        if kind == "node" and ident not in exp.nodes:
            mismatch(f"图里有规格没有的节点 node:{ident}（{' '.join(str(groups[(kind, ident)][0]['text']).split())!r}）",
                     gid=f"node:{ident}")
        elif kind in ("panel", "panel_title") and ident not in exp.panels:
            mismatch(f"图里有规格没有的面板 {ident}", gid=f"panel:{ident}")
        elif kind == "edge" and ident not in exp.edges:
            mismatch(f"边 {ident} 画了标签 {' '.join(str(groups[(kind, ident)][0]['text']).split())!r}，规格里没有这条带标签的边"
                     f"（带标签的边 id 写 \"<from>-><to>\"）", gid=f"edge:{ident}")
        elif kind == "glyph":
            allowed_texts = exp.glyphs.get(ident)
            for rec in groups[(kind, ident)]:
                if allowed_texts is None:
                    mismatch(f"图元 {ident} 不在规格 glyphs 里却写了字 {rec['text']!r}", gid=f"glyph:{ident}")
                elif SS.norm_text(rec["text"]) not in allowed_texts:
                    mismatch(f"图元 {ident} 的文字 {' '.join(str(rec['text']).split())!r} 不在规格该图元的文字里"
                             f"（{sorted(allowed_texts)}）", gid=f"glyph:{ident}")
    for label, title in exp.panels.items():
        rec = one("panel", label, f"面板 {label} 的字母")
        if rec is not None:
            if str(rec["text"]).strip() != SS.panel_letter(label):
                mismatch(f"面板 {label} 的字母画成 {rec['text']!r}，应为 {SS.panel_letter(label)!r}", gid=f"panel:{label}")
            else:
                pdf_checks.append((SS.panel_letter(label), rec))
        titles = groups.get(("panel_title", label), [])
        if title is None:
            if titles:
                mismatch(f"面板 {label} 规格没有标题，图里却写了 {titles[0]['text']!r}", gid=f"panel:{label}:title")
            continue
        rec = one("panel_title", label, f"面板 {label} 的标题")
        if rec is not None:
            if SS.norm_text(rec["text"]) != SS.norm_text(title):
                mismatch(f"面板 {label} 的标题画的是 {rec['text']!r}，规格是 {title!r}", gid=f"panel:{label}:title")
            else:
                pdf_checks.append((title, rec))
    for ek, label in exp.edges.items():
        rec = one("edge", ek, f"带标签的边 {ek}（标签 {label!r}）")
        if rec is not None:
            if SS.norm_text(rec["text"]) != SS.norm_text(label):
                mismatch(f"边 {ek} 的标签画的是 {rec['text']!r}，规格是 {label!r}", gid=f"edge:{ek}")
            else:
                pdf_checks.append((label, rec))
    if pdf is None or H is None or not pdf_checks:
        return
    chars = figure_probe.page_chars(pdf)
    for want, rec in pdf_checks:
        x0, y0, x1, y1 = (float(v) for v in rec["bbox_in"])
        if x0 < -BBOX_TOL_IN or y0 < -BBOX_TOL_IN or x1 > W + BBOX_TOL_IN or y1 > H + BBOX_TOL_IN:
            continue  # 已按出画幅报过
        got = figure_probe.text_in_box(chars, rec["bbox_in"], H)
        missing = [p for p in _plain_pieces(want) if p not in got]
        if missing:
            mismatch(f"PDF 在 {rec.get('gid')} 的包围盒里提不出 {want!r}（提到 {got!r}）——文字被遮、转成路径或不在它说的位置",
                     gid=rec.get("gid"))


def main(args: argparse.Namespace) -> GateResult:
    P = project_paths()
    root = P["root"]
    ctx = Ctx(GateResult(target=args.target), root)
    spec = read_json(root / SPEC_FILE, what="图规格 figures/figure_spec.json ")
    rows = spec_rows(spec)
    profile, _ = load_profile(root)
    family = _family(profile)
    version = contract_version()
    outs = _out_files(root)
    extra_fonts: tuple[str, ...] = ()
    if profile.get("figure_font_cjk_fallback"):
        from figure_kit import sci_style

        extra_fonts = sci_style.cjk_font_keys(profile["figure_font_cjk_fallback"])
    _sources: list[Any] = []

    def policy() -> str:
        try:
            return IM.ship_policy(root)
        except ValueError:                         # 写错由 S0 invalid_figure_ship_policy 报；这里按缺省 strict
            return IM.DEFAULT_SHIP_POLICY

    def sources():
        if not _sources:
            _sources.append(SS.load_sources(root))
        return _sources[0]

    mpath = root / MANIFEST_FILE
    if not mpath.is_file():
        if rows or outs:
            ctx.add("manifest_missing", "block", "没有 figures/figure_manifest.json（只由 save() / draw_figures 写）")
        for name in rows:
            if name not in outs:
                ctx.add("spec_without_figure", "block", f"{name}：规格里有这张图，但没有产物", file=SPEC_FILE,
                        figure=name)
        for stem in sorted(set(outs) - set(rows)):
            ctx.add("figure_not_in_spec", "block", f"figures/out/ 里的 {stem} 不在规格里", file=OUT_DIR,
                    figure=stem)
        return ctx.result
    try:
        mdoc = json.loads(mpath.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        ctx.add("manifest_mismatch", "block", f"figure_manifest.json 不是合法 JSON：{exc.msg}")
        return ctx.result
    errs = schema_errors(mdoc, "figure_manifest.schema.json")
    if errs:
        for path, msg in errs[:10]:
            ctx.add("manifest_mismatch", "block", f"figure_manifest.json 不过 schema：{path}: {msg}")
        return ctx.result
    manifest = Manifest.from_json(mdoc)
    entries = {e.name: e for e in manifest.figures}

    for name in sorted(set(entries) - set(rows)):
        ctx.add("figure_not_in_spec", "block", f"manifest 条目 {name} 不在规格里", figure=name)
    for stem in sorted(set(outs) - set(rows) - set(entries)):
        ctx.add("figure_not_in_spec", "block", f"figures/out/ 里的 {stem} 不在规格里", file=OUT_DIR, figure=stem)

    if manifest.style_version != version:
        ctx.add("style_version_mismatch", "block",
                f"manifest style_version={manifest.style_version} ≠ 契约 version={version}——按新契约重画")
    versions = {e.style_version for e in manifest.figures}
    if len(versions) > 1:
        ctx.add("style_version_mismatch", "block", f"同稿图的 style_version 不一致：{sorted(versions)}（契约 C-08）")

    for name, row in rows.items():
        entry = entries.get(name)
        if entry is None:
            if name in outs:
                ctx.add("manifest_missing", "block", f"{name}：figures/out/ 有产物但 manifest 没有条目", figure=name)
            else:
                ctx.add("spec_without_figure", "block", f"{name}：规格里有这张图，但没有产物", file=SPEC_FILE,
                        figure=name)
            continue
        if entry.placeholder:
            _check_placeholder(ctx, name, row, entry)
            continue
        if entry.render == IM.IMAGE_MODEL:
            if entry.style_version != version:
                ctx.add("style_version_mismatch", "block",
                        f"{name}：style_version={entry.style_version} ≠ 契约 version={version}——按新契约重画", figure=name)
            _check_image_model(ctx, name, row, entry, profile, P["evidence"], sources)
            if entry.accepted_with_issues:
                _known_issues(ctx, name, entry, policy())
            continue
        if entry.style_version != version:
            ctx.add("style_version_mismatch", "block",
                    f"{name}：style_version={entry.style_version} ≠ 契约 version={version}——按新契约重画", figure=name)
        pdf, _png = _check_outputs(ctx, name, entry)
        _check_bindings(ctx, name, row, entry)
        if pdf is not None:
            _check_pdf(ctx, name, row, entry, pdf, family, profile, extra_fonts)
        _check_plot_data(ctx, name, row, entry, P["evidence"])
        _check_series(ctx, name, row, entry)
        _check_overrides(ctx, name, row, entry)
        _check_layout(ctx, name, row, entry)
        if row.get("kind") == "schematic":
            _check_schematic(ctx, name, row, entry, pdf, sources)

    role_colors: dict[str, set[str]] = defaultdict(set)
    highlights = 0
    for e in manifest.figures:
        if e.name not in rows:
            continue
        for s in e.series:
            if s.color.startswith("#"):
                role_colors[s.role].add(s.color.upper())
            if s.role == "highlight":
                highlights += 1
    for role, colors in sorted(role_colors.items()):
        if len(colors) > 1:
            ctx.add("role_color_inconsistent", "block",
                    f"角色 {role} 全稿用了 {len(colors)} 种颜色 {sorted(colors)}（契约 C-01：同一角色全稿同色）",
                    role=role)
    if highlights > 1:
        ctx.add("highlight_overused", "warn", f"强调色角色 highlight 全稿出现 {highlights} 次（契约 C-01：只用一次）")
    return ctx.result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="S4 图风格机械闸（只读）：manifest ↔ 盘上产物双向核、页框宽、字体、字号、栅格策略、文字层、"
                    "预期绘图数据、系列标注、覆盖理由、灰度、版式 lint 记录",
        prog="check_figure_style.py",
    )
