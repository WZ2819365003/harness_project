#!/usr/bin/env python3
"""build_figure_issue_report.py —— S6 出件构建器：图问题清单（W12；计划 `2026-09-29-W12-带问题出件与图问题清单.md` §设计 5）。

用户 2026-09-29：「直接出件吧，把图有问题的地方写入同文件夹的一个 md 中一起输出」「把这个机制写到 harness 中」。
阶段表 S6 的 `post_pass_builders` 里排在 `export_docx.py` 之后（每次 S6 PASS 都重写）；也可手跑：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/build_figure_issue_report.py

写 `输出/审阅稿/图问题清单.md`，并原样复制一份到 `输出/可编辑稿/图问题清单.md`（与审阅稿 PDF、Word 稿一起交付）。**全部通过也写**
（写明无已知问题）；规格里没有图也写一行说明。只读 `figures/`、`台账/reviews/`、`paper/`、`evidence/`，不改它们；不调任何模型。

| 节 | 内容 |
|---|---|
| 一、总体说明 | 出图方式（图像模型位图 / 脚本矢量 / 占位 / 缺图各几张）、出件策略 `figure_ship_policy`、哪些图带已知问题、不得投稿的原因（位图、带已知问题、有效 dpi < 300、占位、缺图、未复核）、「以正文与正确参照为准」 |
| 二、一览 | 每图一行：图号、图名、内容（规格 `caption_draft`）、出图方式、状态、采用的尝试、有效 dpi |
| 三、逐图 | 按**论文图号**：`paper/main.tex` 经 `\\input` 展开后（注释已去）`figure` / `figure*` 环境里有 `\\includegraphics{<图名>}` 的出现顺序（同一张图只编第一次出现的号；正文没用到的图列在最后、不编号）。每张：状态（通过 / 带已知问题 / 占位 / 未复核 / 缺图）、出图方式、采用的尝试（第 k 次、共 N 次；带问题接受的写自动评分或人工指定的理由）、有效 dpi、Codex 自检行原文与说明、复核意见（block 与 minor 原文）、正确参照（数据图：期望数据表，表行多于 30 行只列前 30 行并注明来源 CSV；示意图：面板 / 节点逐字 / 编号边清单，占位已替换）、改正路径 |
| 四、后续如何改正 | 重试 / 改回脚本出图 / 复核的命令；出件记录文件 |

状态口径：manifest 条目 `placeholder` → 占位；`accepted_with_issues`（`draw_figures --accept-best`）→ 带已知问题；有效 needs_fix 复核记录
（指纹与当前产物相符，或记录只因规格 / 判据改动失效而图未变）→ 带已知问题；有效 pass → 通过；其余 → 未复核；没有产物 → 缺图。

退出码：0（写成）；规格 / manifest 坏了 → 执行错误 2。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.protocol import GateResult, run_gate_main  # noqa: E402
from core.store import atomic_write_text  # noqa: E402
from figure_kit import image_model as IM  # noqa: E402
from figure_kit import review as FR  # noqa: E402
from figure_kit.manifest import ManifestEntry  # noqa: E402
from figure_kit.spec import read_json, sha256_file, spec_rows  # noqa: E402

REPORT_NAME = "图问题清单.md"
REVIEW_DIR = "审阅稿"
EDIT_DIR = "可编辑稿"
#: 正确参照里一张表最多列几行（多了注明来源 CSV）。
MAX_TABLE_ROWS = 30
UV = "uv run --python 3.12 --with-requirements requirements.txt python lib/scripts"
STATUS_OK, STATUS_ISSUES, STATUS_PLACEHOLDER, STATUS_UNREVIEWED, STATUS_MISSING = (
    "通过", "带已知问题", "占位", "未复核", "缺图")
_FIG_ENV = re.compile(r"\\begin\s*\{(figure\*?)\}(.*?)\\end\s*\{\1\}", re.S)
_GRAPHICS = re.compile(r"\\includegraphics\s*(?:\[[^\]]*\])?\s*\{([^{}]*)\}")
_IMG_SUFFIXES = (".pdf", ".png", ".eps", ".jpg", ".jpeg")
SAME_IMAGE = "记录因规格 / 判据改动失效，图未变，意见仍适用"


# ——————————————————————————— 图号 ———————————————————————————

def figure_numbers(root: Path) -> tuple[dict[str, int], str | None]:
    """`{图名: 论文图号}`（`figure` / `figure*` 环境里有 `\\includegraphics` 的按出现顺序编号；同一张图取第一次）与说明
    （读不了 `paper/main.tex` 时写原因，图号为空）。"""
    from docx_kit.flatten import FlattenError, scan_sources

    try:
        scan = scan_sources(root)
    except (FlattenError, OSError, UnicodeDecodeError) as exc:
        detail = "；".join(getattr(exc, "problems", None) or [str(exc)])[:200]
        return {}, f"读不了 paper/main.tex（{detail}），图号按规格顺序、不编号"
    text = "\n".join(t for t, _f, _l in scan.lines)
    out: dict[str, int] = {}
    n = 0
    for env in _FIG_ENV.finditer(text):
        targets = _GRAPHICS.findall(env.group(2))
        if not targets:
            continue
        n += 1
        for t in targets:
            stem = Path(t.strip()).name
            for suf in _IMG_SUFFIXES:
                if stem.lower().endswith(suf):
                    stem = stem[: -len(suf)]
                    break
            out.setdefault(stem, n)
    return out, None


# ——————————————————————————— 复核 / 历史 ———————————————————————————

def review_state(root: Path, name: str) -> tuple[str, dict | None, str]:
    """`(状态, 记录, 说明)`：状态 ∈ missing / stale / needs_fix / pass（只读；口径同 `review_figures --check`，另认「只因规格 /
    判据改动失效、图未变」的记录——意见仍适用，按它的结论算，说明里注明）。"""
    rec = FR.load_record(paths.project_paths(root)["ledger_dir"] / "reviews" / f"figure_{name}.json", name)
    if rec is None:
        return "missing", None, "没有有效的复核记录"
    try:
        now = FR.figure_fingerprint(root, name)
    except Exception:  # noqa: BLE001 —— 算不出指纹：按失效处理
        now = None
    verdict = FR.effective_verdict(rec.get("result") or {})
    if rec.get("status") == "valid" and now is not None and rec.get("packet_fingerprint") == now:
        return ("pass" if verdict == "pass" else "needs_fix"), rec, "有效记录"
    try:
        old, cur = FR.record_inputs(root, rec), FR.current_binding(root, name)
    except Exception:  # noqa: BLE001
        old = cur = None
    if rec.get("status") != "superseded" and old is not None and cur is not None and FR.spec_only_change(old, cur, name):
        return ("pass" if verdict == "pass" else "needs_fix"), rec, SAME_IMAGE
    return "stale", rec, "有复核记录，但图 / 规格 / 判据已变，记录已失效"


def _read_json_or(p: Path, default: Any) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def used_attempt(entry: ManifestEntry, entries: list[dict], png: Path) -> int | None:
    """这张图用的是历史里第几次尝试：带问题接受的 → `accepted_attempt`；否则按存档 sha、再按 Codex 调用 id 找。"""
    if entry.accepted_with_issues and entry.accepted_attempt:
        return int(entry.accepted_attempt)
    digest = sha256_file(png) if png.is_file() else None
    for k, e in enumerate(entries, 1):
        if digest and e.get("attempt_sha256") == digest:
            return k
    cid = (entry.image_model or {}).get("codex_call_id")
    for k, e in enumerate(entries, 1):
        if cid and e.get("call_id") == cid and e.get("synced"):
            return k
    return None


# ——————————————————————————— 正确参照 ———————————————————————————

def cut_tables(md: str, limit: int = MAX_TABLE_ROWS) -> str:
    """复核包附件（`IM.review_docs`）→ 嵌进清单：标题降三级；表格多于 `limit` 行只留前 `limit` 行，注明总行数与来源 CSV。"""
    out: list[str] = []
    lines = md.split("\n")
    source = None
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("|"):
            j = i
            while j < len(lines) and lines[j].startswith("|"):
                j += 1
            table, body = lines[i:j], lines[i + 2:j]
            if len(body) > limit:
                out += table[:2 + limit]
                where = f"`{source}`" if source else "规格 data[] 的证据表"
                out.append(f"（共 {len(body)} 行，只列前 {limit} 行；完整数据见 {where}（按规格 transform 处理后））")
            else:
                out += table
            i = j
            continue
        m = re.search(r"evidence/[^\s`()（）|]+", ln)
        if m:
            source = m.group(0).rstrip(".,;:")
        out.append(("###" + ln) if ln.startswith("#") else ln)
        i += 1
    return "\n".join(out).strip("\n")


def reference(root: Path, row: dict) -> list[str]:
    docs = IM.review_docs(root, row)
    if row.get("kind") == "schematic":
        return ["- **正确参照**（示意图：面板 / 节点逐字、编号边「恰好 N 条」；占位按当前方法事实表 / 台账替换）：", "",
                cut_tables(docs["schematic_spec.md"]), ""]
    if row.get("kind") == "photo" or not row.get("data"):
        return []
    return ["- **正确参照**（期望数据表：按规格与证据现算，图里的每个数都应与它一致）：", "",
            cut_tables(docs["expected_data.md"]), ""]


# ——————————————————————————— 逐图 ———————————————————————————

def _indent(text: str, pad: str) -> str:
    return str(text).replace("\n", "\n" + pad)


def review_lines(name: str, state: str, rec: dict | None, why: str) -> list[str]:
    if state == "missing":
        return [f"- **复核意见**：{why}（`review_figures.py --run --figure {name}` 导出证据包 → 新会话看图作答 → `--ingest`）"]
    if state == "stale":
        return [f"- **复核意见**：{why}（记录 `{(rec or {}).get('record_id')}`），意见不列；需重新复核"]
    res = (rec or {}).get("result") or {}
    rv = (rec or {}).get("reviewer") or {}
    who = " / ".join(str(x) for x in (rv.get("kind"), rv.get("label")) if x) or "未记录"
    note = f"；{why}" if why == SAME_IMAGE else ""
    lines = [f"- **复核意见**：记录 `{rec.get('record_id')}`（{rec.get('when')}；复核方 {who}；结论 "
             f"{FR.effective_verdict(res)}，建议 {res.get('recommended_action')}{note}）"]
    issues: list[dict] = []
    for iss in [x for it in res.get("items") or [] for x in it.get("issues") or []] + list(res.get("issues") or []):
        if isinstance(iss, dict) and iss not in issues:
            issues.append(iss)
    blocks = [i for i in issues if FR.issue_blocks(i)]
    minors = [i for i in issues if not FR.issue_blocks(i)]
    for label, group in (("block（必须改）", blocks), ("minor（打磨）", minors)):
        if not group:
            continue
        lines.append(f"  - {label}：")
        for k, iss in enumerate(group, 1):
            lines.append(f"    {k}. [{iss.get('kind')}] {_indent(iss.get('message', ''), '       ')}")
    if not issues:
        lines.append("  - 没有问题")
    return lines


def render_desc(entry: ManifestEntry | None) -> str:
    if entry is None:
        return "—（没有产物）"
    if entry.placeholder:
        return "占位图（Codex 未画，不含数据）"
    if entry.render == IM.IMAGE_MODEL:
        return "Codex 内置图像生成（image_gen）直接生成的位图（不经绘图脚本，文字不可提取）"
    return "Codex 写脚本、控制器复现的矢量图"


def figure_block(root: Path, fig: dict, ctx: dict) -> list[str]:
    name, row, entry, status = fig["name"], fig["row"], fig["entry"], fig["status"]
    head = f"### 图 {fig['number']}　{name}" if fig["number"] else f"### 未编号　{name}（正文未引用）"
    width = {"single": "单栏", "double": "双栏"}.get(str(row.get("width")), str(row.get("width")))
    lines = [head, "", f"- **内容**：{row.get('caption_draft') or '（规格没写 caption_draft）'}（{row.get('kind')}，{width}）",
             f"- **状态**：{status}" + (f"——{fig['status_why']}" if fig.get("status_why") else ""),
             f"- **出图方式**：{render_desc(entry)}"]
    hist: list[dict] = fig.get("history") or []
    k = fig.get("attempt")
    acc = ctx["accepted"].get(name) if entry is not None and entry.accepted_with_issues else None
    if entry is not None and entry.render == IM.IMAGE_MODEL:
        total = f"（共 {len(hist)} 次）" if hist else ""
        if acc is not None or entry.accepted_with_issues:
            if (acc or {}).get("choice") == "manual":
                how = f"人工指定（`--accept-attempt`），理由「{acc.get('reason')}」；自动评分本会选第 {acc.get('auto_attempt')} 次"
            else:
                how = (acc or {}).get("reason") or "自动：存档尝试里分数最高，同分取较晚的一次"
            lines.append(f"- **采用的尝试**：第 {k} 次{total}，带已知问题接受；{how}")
        elif k:
            lines.append(f"- **采用的尝试**：第 {k} 次{total}，自检与控制器核验通过后同步")
        im = entry.image_model or {}
        dpi, px = im.get("effective_dpi"), im.get("png_px") or [None, None]
        low = "（低于 300 dpi，印刷偏糊）" if isinstance(dpi, (int, float)) and dpi < IM.LOW_DPI else ""
        lines.append(f"- **有效分辨率**：{dpi} dpi（PNG {px[0]} px 印成 {im.get('print_width_in')} in 宽）{low}")
        e = hist[k - 1] if k and 0 < k <= len(hist) else None
        line = (e or {}).get("line") or (im.get("selfcheck") or {}).get("line")
        if line:
            lines.append(f"- **Codex 自检行（原文）**：`{line}`")
            failed = [str(x) for x in (e or {}).get("failed") or []]
            if failed:
                lines.append(f"  - 自检未过的项：{', '.join(failed)}")
            for p in (e or {}).get("problems") or []:
                lines.append(f"  - 控制器判定：{_indent(p, '    ')}")
        else:
            lines.append("- **Codex 自检行**：（没有记录）")
    elif entry is not None and not entry.placeholder:
        lines.append("- **有效分辨率**：矢量（PDF）")
    lines += review_lines(name, fig["review_state"], fig["review"], fig["review_why"])
    lines += reference(root, row)
    lines.append(f"- **改正路径**：{fix_path(fig, ctx)}")
    lines.append("")
    return lines


def fix_path(fig: dict, ctx: dict) -> str:
    name, entry, status = fig["name"], fig["entry"], fig["status"]
    if status in (STATUS_MISSING, STATUS_PLACEHOLDER):
        return f"`{UV}/draw_figures.py --go --only {name}` 画出真图，再过 check_figure_style 与 review_figures"
    if status == STATUS_UNREVIEWED:
        return (f"`{UV}/review_figures.py --run --figure {name}`（导出证据包 → 新会话看图作答 → `--ingest`），"
                "拿到绑定当前产物的复核记录")
    if status == STATUS_OK:
        if entry is not None and entry.render == IM.IMAGE_MODEL:
            return "无需改正；投稿前换成矢量图（figure_mode=script 重画）或 ≥ 600 dpi 线稿"
        return "无"
    if entry is not None and entry.render == IM.IMAGE_MODEL:
        used, budget = len(fig.get("history") or []), ctx["budget"]
        redraw = f" --redraw {name}"   # W12-b：ship_with_issues 下图只出一次，已接受 / 已同步的图只有 --redraw 才会重画
        if used >= budget:
            retry = (f"图像尝试预算已用完（{used}/{budget}）：调高 `config/paper.json.image_attempt_budget` 后 "
                     f"`draw_figures.py --go --only {name}{redraw}`")
        else:
            retry = (f"继续用图像生成重试：`{UV}/draw_figures.py --go --only {name}{redraw}`（"
                     + f"图像尝试预算已用 {used}/{budget}，剩 {budget - used} 次；上一次的自检问题与复核意见会自动写进新提示词 / 任务书）")
        return (retry + "；或改回脚本出图（`config/paper.json` 的 `figure_mode` 改成 `script`，矢量、数值精确）后重画；"
                "重画后重新复核（review_figures --run）")
    return f"按复核意见重画：`{UV}/draw_figures.py --go --redraw {name}`，再重新复核"


def figure_status(entry: ManifestEntry | None, root: Path, name: str, state: str,
                  used: dict | None) -> tuple[str, str]:
    """`(状态, 为什么)`；`used` = 该图采用的那次尝试的历史条目（没有 → None）。"""
    if entry is None or not all((root / o.path).is_file() for o in entry.outputs):
        return STATUS_MISSING, "还没有完整产物（manifest 条目 + PNG + PDF）"
    if entry.placeholder:
        return STATUS_PLACEHOLDER, "占位图，不含任何数据"
    if entry.accepted_with_issues:
        why = [w for w, on in (("Codex 自检没过", used is not None and used.get("synced") is False),
                               ("复核判 needs_fix", state == "needs_fix")) if on] or ["自检没过或复核 needs_fix"]
        return STATUS_ISSUES, "、".join(why) + "；按 figure_ship_policy=ship_with_issues 带着已知问题出件"
    if state == "needs_fix":
        return STATUS_ISSUES, "复核判 needs_fix"
    if state == "pass":
        return STATUS_OK, "复核 pass"
    return STATUS_UNREVIEWED, "还没有绑定当前产物的有效复核记录"


# ——————————————————————————— 全文 ———————————————————————————

def build_report(root: Path) -> str:
    P = paths.project_paths(root)
    spec_file = P["figures"] / "figure_spec.json"
    when = datetime.now().isoformat(timespec="seconds")
    head = [f"# 图问题清单（{when[:10]}）", "",
            "> 由 `lib/scripts/build_figure_issue_report.py`（S6 出件构建器，排在 `export_docx.py` 之后）按 `figures/`、"
            "`台账/reviews/` 与 `paper/` 自动生成——请勿手改。本文件与同目录的审阅稿 PDF、`输出/可编辑稿/` 的 Word 稿一起交付"
            f"（`输出/可编辑稿/{REPORT_NAME}` 是同一份）。生成时间 {when}。", ""]
    rows = spec_rows(read_json(spec_file, what="图规格 figures/figure_spec.json ")) if spec_file.is_file() else {}
    if not rows:
        return "\n".join(head + ["本稿没有图（`figures/figure_spec.json` 里没有图），无图问题可列。", ""])
    manifest = FR.load_manifest(root)
    entries = {e.name: e for e in manifest.figures} if manifest is not None else {}
    history = _read_json_or(P["figures"] / "selfcheck_history.json", {})
    history = history if isinstance(history, dict) else {}
    acc_doc = _read_json_or(P["figures"] / "accepted_with_issues.json", {})
    try:
        policy = IM.ship_policy(root)
    except ValueError:
        policy = f"{IM.DEFAULT_SHIP_POLICY}（config/paper.json 的取值写错，按缺省）"
    try:
        budget = IM.image_attempt_budget(root)
    except ValueError:
        budget = IM.DEFAULT_IMAGE_ATTEMPT_BUDGET
    ctx = {"accepted": (acc_doc.get("figures") or {}) if isinstance(acc_doc, dict) else {}, "budget": budget}
    numbers, number_note = figure_numbers(root)

    figs: list[dict] = []
    for name, row in rows.items():
        entry = entries.get(name)
        state, rec, why = review_state(root, name)
        hist = [e for e in history.get(name) or [] if isinstance(e, dict)]
        attempt = used_attempt(entry, hist, root / "figures" / "out" / f"{name}.png") \
            if entry is not None and entry.render == IM.IMAGE_MODEL and not entry.placeholder else None
        used = hist[attempt - 1] if attempt and 0 < attempt <= len(hist) else None
        status, status_why = figure_status(entry, root, name, state, used)
        figs.append({"name": name, "row": row, "entry": entry, "status": status, "status_why": status_why,
                     "review_state": state, "review": rec, "review_why": why, "history": hist, "attempt": attempt,
                     "number": numbers.get(name)})
    figs.sort(key=lambda f: (f["number"] is None, f["number"] or 0))

    def label(f: dict) -> str:
        return f"图 {f['number']}（{f['name']}）" if f["number"] else f"{f['name']}（正文未引用）"

    image = [f for f in figs if f["entry"] is not None and f["entry"].render == IM.IMAGE_MODEL and not f["entry"].placeholder]
    script = [f for f in figs if f["entry"] is not None and f["entry"].render != IM.IMAGE_MODEL and not f["entry"].placeholder]
    by = {s: [f for f in figs if f["status"] == s] for s in
          (STATUS_OK, STATUS_ISSUES, STATUS_PLACEHOLDER, STATUS_UNREVIEWED, STATUS_MISSING)}
    low = [f for f in image if isinstance((f["entry"].image_model or {}).get("effective_dpi"), (int, float))
           and f["entry"].image_model["effective_dpi"] < IM.LOW_DPI]

    modes = []
    if image:
        modes.append(f"{len(image)} 张由 Codex 内置图像生成（image_gen）直接生成位图（render=image_model，不经绘图脚本；"
                     "图里的数值、位置和连线是图像模型「画出来的」，不是按数据逐点绘制的）")
    if script:
        modes.append(f"{len(script)} 张由 Codex 写脚本、控制器复现的矢量图")
    if by[STATUS_PLACEHOLDER]:
        modes.append(f"{len(by[STATUS_PLACEHOLDER])} 张占位图")
    if by[STATUS_MISSING]:
        modes.append(f"{len(by[STATUS_MISSING])} 张还没画")
    lines = head + ["## 一、总体说明", "",
                    f"- **出图方式**：共 {len(figs)} 张图——" + "；".join(modes) + "。",
                    f"- **出件策略**：`figure_ship_policy = {policy}`"
                    + ("（没通过的图可带着已知问题出件，问题逐张列在第三节）" if policy == IM.SHIP_WITH_ISSUES
                       else "（没通过的图不出件）")]
    if by[STATUS_ISSUES]:
        lines.append(f"- **带已知问题的图（{len(by[STATUS_ISSUES])} 张）**：" + "、".join(label(f) for f in by[STATUS_ISSUES])
                     + "——逐张的问题、正确参照与改正路径见第三节。")
    else:
        lines.append(f"- **已知问题**：无已知问题（{len(figs)} 张图里没有自检未过而接受、或复核判 needs_fix 的）。")
    if by[STATUS_OK]:
        lines.append(f"- **通过的图（{len(by[STATUS_OK])} 张）**：" + "、".join(label(f) for f in by[STATUS_OK]))
    reasons = []
    if by[STATUS_ISSUES]:
        reasons.append(f"{len(by[STATUS_ISSUES])} 张带已知问题：分析图表阶段（S4）对它们不通过，"
                       "只是按出件策略放行成审阅稿")
    if image:
        reasons.append(f"{len(image)} 张是图像模型位图：图上文字不可复制检索，数值与连线未经脚本逐点绘制；投稿前需矢量或 ≥ 600 dpi 线稿")
    if low:
        reasons.append("有效分辨率低于 300 dpi：" + "、".join(
            f"{label(f)} {f['entry'].image_model['effective_dpi']} dpi" for f in low))
    if by[STATUS_PLACEHOLDER]:
        reasons.append("占位图（不含数据）：" + "、".join(label(f) for f in by[STATUS_PLACEHOLDER]))
    if by[STATUS_MISSING]:
        reasons.append("还没有产物：" + "、".join(label(f) for f in by[STATUS_MISSING]))
    if by[STATUS_UNREVIEWED]:
        reasons.append("缺有效复核：" + "、".join(label(f) for f in by[STATUS_UNREVIEWED]))
    if reasons:
        lines.append("- **不得投稿的原因**：")
        lines += [f"  - {r}" for r in reasons]
    else:
        lines.append("- **不得投稿的原因**：图方面没有已知的（能否投稿仍以各阶段闸与缺口台账为准）。")
    lines.append("- **正文与图题**：凡图与图题或正文不一致的，以正文、图题和第三节列出的正确参照为准。")
    if number_note:
        lines.append(f"- **图号**：{number_note}")
    lines += ["", "## 二、一览", "", "| 图号 | 图名 | 内容 | 出图方式 | 状态 | 采用的尝试 | 有效 dpi |", "|---|---|---|---|---|---|---|"]
    for f in figs:
        e = f["entry"]
        cap = str(f["row"].get("caption_draft") or "").replace("|", "\\|")
        cap = cap if len(cap) <= 40 else cap[:39] + "…"
        how = ("位图" if e.render == IM.IMAGE_MODEL else "矢量") if e is not None and not e.placeholder else \
            ("占位" if e is not None else "—")
        att = f"第 {f['attempt']} 次" if f["attempt"] else "—"
        dpi = (e.image_model or {}).get("effective_dpi", "—") if e is not None and e.render == IM.IMAGE_MODEL else "—"
        num = f"图 {f['number']}" if f["number"] else "（正文未引用）"
        lines.append(f"| {num} | `{f['name']}` | {cap} | {how} | {f['status']} | {att} | {dpi} |")
    lines += ["", "## 三、逐图", ""]
    for f in figs:
        lines += figure_block(root, f, ctx)
    lines += ["## 四、后续如何改正", ""]
    if by[STATUS_ISSUES] or by[STATUS_PLACEHOLDER] or by[STATUS_MISSING]:
        lines += ["- **重画**（`ship_with_issues` 下每张图只出一次：带问题接受的图不会被 `--go` 自动重画，要重画须点名 "
                  f"`--redraw <图名>`；占位图、缺图 `--go` 直接画。图像模型模式每图受 `image_attempt_budget`（当前 {budget}）约束，"
                  "上一次的自检问题与复核意见会自动写进新提示词）：", "",
                  "  ```", f"  {UV}/draw_figures.py --go --target review --redraw <图名>", "  ```",
                  "- **改回脚本出图**（矢量、数值精确）：`config/paper.json` 的 `figure_mode` 改成 `script` 后重画。"]
    if by[STATUS_UNREVIEWED] or by[STATUS_ISSUES]:
        lines.append(f"- **复核**：重画后 `{UV}/review_figures.py --run`（导出证据包 → 新会话看图作答 → `--ingest`）。")
    lines += ["- **出件记录**：带问题接受的决定（每图采用的尝试、自动 / 人工与理由）在 `figures/accepted_with_issues.json`；"
              "逐次自检在 `figures/selfcheck_history.json`；每次尝试的原图在 `figures/attempts/<图名>/`。", ""]
    return "\n".join(lines)


def main(args: argparse.Namespace) -> GateResult:
    root = paths.data_root()
    P = paths.project_paths(root)
    result = GateResult(target=args.target)
    text = build_report(root)
    written = []
    for sub in (REVIEW_DIR, EDIT_DIR):
        p = P["output"] / sub / REPORT_NAME
        p.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(p, text)
        written.append(p.relative_to(root).as_posix())
    if not args.json:
        print(f"写出 {'、'.join(written)}")
    return result


if __name__ == "__main__":
    run_gate_main(main, description="S6 出件构建器：图问题清单（输出/审阅稿/ 与 输出/可编辑稿/ 各一份）",
                  prog="build_figure_issue_report.py")
