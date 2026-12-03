#!/usr/bin/env python3
"""build_review_pdf.py —— S6 PASS 后置构建器：把审阅稿交到 `输出/审阅稿/`（切片 2 §3D / §6D-24）。

runner 在 S6 的闸全过（0/1）且**已把本次缺口落进 `台账/gaps.<T>.json` 之后**调它
（阶段表 `post_pass_builders`，命令只带 `--json`）；也可手跑。

1. 只接受 `build/compile_record.json` 的 `mode == review`（final 模式的 PDF 不是审阅稿）→ 否则 block `not_review_build`；
2. 盘上 `build/paper.pdf` 的 sha 必须等于记录的 `pdf_sha` → 否则 block `pdf_sha_mismatch`；
3. 复制为 `输出/审阅稿/paper_REVIEW_ONLY.pdf`（复制后再核一次 sha）；
4. 生成缺口清单 `输出/证据缺口清单.review.md`（与 `build_gap_report.py --target review` 同一函数）；
5. 写 `输出/审阅稿/README.md`：标题如实写「审阅稿｜未满足投稿条件」，绑定 `pdf_sha`、`mode=review`、
   `台账/gaps.review.json` 的 sha256 与去重后的缺口数、编译时间 / tectonic / bundle / 页数；
   另附「状态摘要」（2F，计划 §13-5）：从缺口 id 与 `台账/stages.json` 自动归类——占位图几张、哪些复核缺有效记录、
   pending 证据与待人工确认的文献各几条、review 槽未 PASS 的阶段、`--force` 越过的槽与理由（例如「S2 定位论断待用户手写确认」）。
   2I（计划 §17 步骤 4）补已有结论的复核：图复核已通过几张（2C 口径重算指纹仍相符、结论 pass）；preflight / section
   复核调用失败未复核的范围（call_failed 是阻断不是缺口，缺口 id 里看不到）；判研究证据不足的范围（注明复核方原报
   missing_inputs、经控制器改判的，§17-1）。

审阅稿**永远**不是投稿件：README 不说「通过」，只说这份 PDF 是哪次编译、带着哪份缺口台账。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import gap_report, paths  # noqa: E402
from core import state as st  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from core.store import atomic_write_text  # noqa: E402
from pdf_kit import compile_log as CL  # noqa: E402

REVIEW_DIR = "审阅稿"
REVIEW_PDF = "paper_REVIEW_ONLY.pdf"


def _gap_summary(root: Path) -> tuple[str | None, int, list[str]]:
    """`(gaps.review.json 的 sha256, 去重缺口数, 缺口 id 列表)`；台账不存在 → `(None, 0, [])`。"""
    p = st.gaps_path(root, "review")
    if not p.is_file():
        return None, 0, []
    data = p.read_bytes()
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{p} 不是合法 JSON（{exc}）") from exc
    ids: list[str] = []
    for g in doc.get("gaps") or []:
        gid = g.get("gap_id") if isinstance(g, dict) else None
        if gid and gid not in ids:
            ids.append(gid)
    return CL.sha256_bytes(data), len(ids), ids


def _names(ids: list[str], prefix: str) -> list[str]:
    return [g[len(prefix):] for g in ids if g.startswith(prefix)]


def _confirmation_counts(root: Path) -> tuple[int, int] | None:
    """`(agent 起草的确认记录数, 人确认的记录数)`（身份 + 论断支持；`bib/verification.json` 读不出 / 一条人工确认
    都没有 → None）。W1（计划 2026-09-23-Word导出与规则调整 §1-3）：信息性，不依赖 `trial_mode`；计数口径与
    `check_bib` 的 `agent_confirmed_count` 同一个函数 `tex_kit.bib.confirmation_counts`（只读、确定性）。
    """
    from tex_kit import bib as B

    try:
        doc = json.loads((paths.project_paths(root)["bib"] / "verification.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    c = B.confirmation_counts(doc)
    n_agent, n_human = c["agent_identity"] + c["agent_claims"], c["human_identity"] + c["human_claims"]
    return (n_agent, n_human) if n_agent + n_human else None


def _passed_figures(root: Path) -> list[str]:
    """`台账/reviews/figure_*.json` 里按 2C 口径（`figure_kit.review.review_fingerprint`）重算指纹仍相符、
    outcome ok、结论 pass、未 superseded 的图名（只读；读不懂 / 算不出指纹的跳过，不算通过）。"""
    import figure_kit.review as fig_review

    rd = paths.project_paths(root)["ledger_dir"] / "reviews"
    names: list[str] = []
    for f in sorted(rd.glob("figure_*.json")) if rd.is_dir() else []:
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(doc, dict) or doc.get("phase") != "figure" or doc.get("status") == "superseded":
            continue
        if doc.get("outcome") != "ok" or (doc.get("result") or {}).get("verdict") != "pass":
            continue
        try:
            if fig_review.review_fingerprint(doc, root) != doc.get("packet_fingerprint"):
                continue
        except Exception:  # noqa: BLE001 —— 算不出指纹：不算通过（review_figures --check 自己报）
            continue
        for t in doc.get("target_ids") or []:
            if isinstance(t, str) and t.startswith("fig:") and t[4:] not in names:
                names.append(t[4:])
    return names


def _review_outcomes(root: Path) -> tuple[list[str], list[str], list[str]]:
    """preflight / section 复核的只读闸（与 `review_judgment --check` 同一个函数）里：
    `(调用失败未复核的范围, 判研究证据不足的范围, 其中复核方原报 missing_inputs 经控制器改判的范围)`。"""
    from review_core import judgment

    failed: list[str] = []
    research: list[str] = []
    reclassified: list[str] = []
    for phase in ("preflight", "section"):
        try:
            res = judgment.check(phase, root=root, target="review")
        except Exception:  # noqa: BLE001 —— 摘要不是放行真源，读不出来就不写这两行
            continue
        for f in res.findings:
            scope = (f.extra or {}).get("scope")
            if f.rule == f"{phase}_call_failed" and scope:
                kind = ((f.extra or {}).get("failure") or {}).get("kind") or "?"
                failed.append(f"{phase} {scope}（{kind}，记录 `{(f.extra or {}).get('record_id')}`）")
            elif f.rule.startswith(f"{phase}_insufficient_research:") and scope:
                research.append(f"{phase} {scope}")
                if (f.extra or {}).get("reviewer_reason_raw"):
                    reclassified.append(f"{phase} {scope}")
    return failed, research, reclassified


def status_summary(root: Path, gap_ids: list[str]) -> list[str]:
    """README 的「状态摘要」：按缺口 id 前缀归类 + review 槽的阶段状态与强制记录（只读、确定性）。"""
    lines = ["", "## 状态摘要（由缺口 id 与 台账/stages.json 自动归类；不是放行真源）", ""]
    ph = _names(gap_ids, "figure_placeholder:")
    if ph:
        lines.append(f"- **占位图 {len(ph)} 张**（Codex 未画，图里只有图名与绘图提示词，不含数据）：{', '.join(ph)}")
    reviews = [(label, _names(gap_ids, pre)) for label, pre in (
        ("preflight 前置复核", "preflight_missing:"), ("节级复核", "section_review_missing:"),
        ("图复核", "figure_review_missing:"))]
    missing = [f"{label} {len(n)} 项（{', '.join(n)}）" for label, n in reviews if n]
    if missing:
        lines.append("- **复核缺有效记录**：" + "；".join(missing))
    passed = _passed_figures(root)
    if passed:
        lines.append(f"- **图复核已通过 {len(passed)} 张**（Codex 独立复核有效记录、结论 pass）：{', '.join(passed)}")
    failed, research, reclassified = _review_outcomes(root)
    if failed:
        lines.append("- **复核调用失败、未复核**（call_failed 阻断，不是学术结论）：" + "；".join(failed))
    if research:
        note = (f"；其中 {'、'.join(reclassified)} 复核方原报 insufficient_evidence{{missing_inputs}}，证据包经控制器核实完整 → "
                f"改记研究缺口（计划 §17-1）") if reclassified else ""
        lines.append(f"- 复核判研究证据不足（研究缺口，review 可带缺口继续、submission 阻断）：{'、'.join(research)}{note}")
    pend = _names(gap_ids, "pending:")
    if pend:
        lines.append(f"- 证据仍是 pending（只有 source 记录）{len(pend)} 个键：{', '.join(pend)}")
    bib = _names(gap_ids, "bib:")
    if bib:
        lines.append(f"- 文献身份待人工确认 {len(bib)} 条：{', '.join(bib)}")
    conf = _confirmation_counts(root)
    if conf is not None:
        lines.append(f"- 文献确认：{conf[0]} 条由 agent 起草、{conf[1]} 条由人确认（by_agent 记录，计入 AI 使用披露）")
    try:
        cur = st.status(root=root)
        table = st.load_stage_table()
    except Exception as exc:  # noqa: BLE001 —— 摘要不是放行真源，读不出来就写明
        lines.append(f"- （读不出 台账/stages.json：{type(exc).__name__}）")
        return lines
    # 本构建器是 S6 的后置构建器：runner 调它时 S6 槽的 PASS 还没落盘（按旧指纹会算成 STALE/FAIL），
    # 把 S6 自己列进「未 PASS」会写出自相矛盾的一行（2G 真跑时出现过），所以不列 S6。
    not_pass = [f"{sid}（{cur[sid]['review'].get('status')}）" for sid in table.ids
                if sid != "S6" and table.stage(sid).enabled and cur[sid]["review"].get("status") != "PASS"]
    if not_pass:
        lines.append("- review 槽未 PASS 的已启用阶段：" + "、".join(not_pass))
    forced = [f"{sid}：「{(cur[sid]['review'].get('forced') or {}).get('reason')}」" for sid in table.ids
              if cur[sid]["review"].get("forced")]
    if forced:
        lines.append("- `--force` 越过上游的槽（只能诊断，下游记 `forced_upstream`）：" + "；".join(forced))
    return lines


def main(args: argparse.Namespace) -> GateResult:
    root = paths.data_root()
    P = paths.project_paths(root)
    B = CL.build_files(root)
    result = GateResult(target=args.target)

    record = CL.read_record(root)
    if record is None:
        raise FileNotFoundError("没有 build/compile_record.json：先跑 compile_paper.py")
    if record.get("mode") != "review":
        result.add(Finding(
            file="build/compile_record.json", line=0, rule="not_review_build", severity="block",
            message=f"编译记录 mode={record.get('mode')!r}：审阅稿只接受 review 模式（带首页水印）的编译；"
                    f"先跑 build_main_tex.py --mode review 与 compile_paper.py",
        ))
        return result
    if not B["pdf"].is_file():
        raise FileNotFoundError("build/paper.pdf 不存在：先跑 compile_paper.py")
    pdf_sha = CL.sha256_file(B["pdf"])
    if pdf_sha != record.get("pdf_sha"):
        result.add(Finding(
            file="build/paper.pdf", line=0, rule="pdf_sha_mismatch", severity="block",
            message="build/paper.pdf 的 sha256 与编译记录不符：不把来历不明的 PDF 交成审阅稿；重跑 compile_paper.py",
        ))
        return result

    out_dir = P["output"] / REVIEW_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / REVIEW_PDF
    tmp = out_dir / f".{REVIEW_PDF}.tmp"
    shutil.copyfile(B["pdf"], tmp)
    if CL.sha256_file(tmp) != pdf_sha:
        tmp.unlink(missing_ok=True)
        raise OSError("复制后的审阅稿 sha256 与源 PDF 不符（磁盘问题？）")
    tmp.replace(dst)

    report = gap_report.write_report(root, "review")
    gaps_sha, n_gaps, gap_ids = _gap_summary(root)
    bundle = record.get("bundle") or {}
    rel_report = report.relative_to(root).as_posix()
    lines = [
        "# 审阅稿｜未满足投稿条件",
        "",
        "> 本目录由 `lib/scripts/build_review_pdf.py`（S6 PASS 后置构建器）生成——请勿手改。",
        "> 这份 PDF 首页带 **NOT FOR SUBMISSION** 水印，只供内部审阅；投稿包走切片 3 的 `build_submission`。",
        "",
        "| 项 | 值 |",
        "|---|---|",
        f"| 文件 | `{REVIEW_PDF}` |",
        f"| pdf_sha | `{pdf_sha}` |",
        f"| mode | `{record.get('mode')}` |",
        f"| 页数 | {record.get('pages')} |",
        f"| 编译时间 | {record.get('when')} |",
        f"| tectonic | {record.get('tectonic_version')} |",
        f"| bundle | `{bundle.get('url')}`（{bundle.get('source')}；摘要 `{bundle.get('digest')}`） |",
        f"| gaps.review.json sha256 | `{gaps_sha}` |" if gaps_sha else "| gaps.review.json sha256 | （台账/gaps.review.json 不存在） |",
        f"| 缺口数（按 gap_id 去重） | {n_gaps} |",
        f"| 缺口清单 | `{rel_report}` |",
        "",
        "缺口不为零或画像未核定时，这份稿件**不满足投稿条件**；缺口逐条见上面的缺口清单（不是放行真源——放行只看闸与闭包资格）。",
    ]
    lines += status_summary(root, gap_ids)
    if gap_ids:
        lines += ["", "## 缺口 id", ""] + [f"- `{g}`" for g in gap_ids]
    atomic_write_text(out_dir / "README.md", "\n".join(lines) + "\n")
    if not args.json:
        print(f"写出 {dst.relative_to(root).as_posix()}（pdf_sha {pdf_sha[:12]}…，缺口 {n_gaps}）")
    return result


if __name__ == "__main__":
    run_gate_main(main, description="S6 后置构建器：复制审阅稿到 输出/审阅稿/ 并写 README 与缺口清单",
                  prog="build_review_pdf.py")
