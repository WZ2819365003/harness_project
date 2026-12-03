#!/usr/bin/env python3
"""阶段 runner：看状态、跑阶段（计划 §3.10）。

  harness_run.py status [--json]
  harness_run.py run <阶段> --target review|submission [--force --reason "…"] [--json]

**review 与 submission 是两个独立状态**（设计稿 §1.1）：`run X --target T` 只写 `X[T]`，
硬上游必须在**同一 T 槽** PASS。`status` 两列并排显示，另列按必要闭包算的发表资格。

**退出码 = 最坏闸码**，由 `core.protocol.exit_code()` 唯一实现（runner 不自己解释退出码）。
runner 自己**不做检查**：它只查同槽上游、起子进程跑闸、取最坏码，先落 `台账/gaps.<T>.json`，
再跑阶段表里的 PASS 后置构建器（S2.5 冻结主张表、S5 写落点索引、S6 出审阅稿），查本阶段
声明的非 glob 产物（缺 → `block product_missing` → FAIL），落盘 `台账/stages.json`，
S2.5 及之后每次 run 后写 `输出/证据缺口清单.<T>.md`。

状态里的 `STALE` 是算出来的：每次 `status` 对两槽的 PASS 重算指纹（闭包产物 + 规则输入 +
直接上游同槽结论），不一致就地标 STALE 并顺着 DAG 在**同槽**往下传（含 `enabled:false` 的节点）。
"""
from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core import state as st  # noqa: E402
from core.protocol import format_human  # noqa: E402

HEADERS = ("阶段", "名称", "review", "submission")
MARKS = {"PASS": "✅", "FAIL": "❌", "STALE": "♻️", "PENDING": "·", "SKIPPED": "—"}


def _w(s: str) -> int:
    """显示宽度：中文算 2 列，否则表格对不齐。"""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def _pad(s: str, width: int) -> str:
    return s + " " * max(0, width - _w(s))


def _shown(p: Path) -> str:
    """项目不一定在 harness 树下（测试、外部目录都合法），相对不了就打绝对路径。"""
    try:
        return p.relative_to(paths.HARNESS_ROOT).as_posix()
    except ValueError:
        return str(p)


def _cell(slot: dict) -> str:
    """一个槽的格子：`✅ PASS 3f2a1b9c`；强制过的加「⚠强制」。"""
    status = slot.get("status", "PENDING")
    out = f"{MARKS.get(status, '?')} {status}"
    fp = slot.get("fingerprint")
    if fp and status in ("PASS", "STALE"):
        out += f" {fp[:8]}"
    if slot.get("forced"):
        out += " ⚠强制"
    return out


def render_status(root: Path | None = None) -> str:
    """两列状态表（review / submission 是两个独立状态，设计稿 §1.1）+ 失效、资格、缺口摘要。"""
    table = st.load_stage_table()
    cur = st.status(root=root, table=table)
    elig = st.eligibility(table=table, current=cur)
    rows = []
    for sid in table.ids:
        stage = table.stage(sid)
        name = stage.name + ("（未实施）" if not stage.enabled else "")
        rows.append((sid, name, _cell(cur[sid]["review"]), _cell(cur[sid]["submission"])))
    widths = [max(_w(HEADERS[i]), *(_w(r[i]) for r in rows)) for i in range(len(HEADERS))]
    out = ["  ".join(_pad(HEADERS[i], widths[i]) for i in range(len(HEADERS))).rstrip(),
           "  ".join("-" * widths[i] for i in range(len(HEADERS)))]
    out += ["  ".join(_pad(r[i], widths[i]) for i in range(len(HEADERS))).rstrip() for r in rows]

    for slot in st.SLOTS:
        stale = [
            f"{sid}（{cur[sid][slot].get('stale_reason', '')}）"
            for sid in table.ids if cur[sid][slot]["status"] == "STALE"
        ]
        if stale:
            out.append(f"♻️  {slot} 槽失效（须以 --target {slot} 重跑）：{', '.join(stale)}")

    out.append("")
    for slot in st.SLOTS:
        ok = [sid for sid in table.ids if elig[slot][sid]]
        out.append(f"可发表资格 publication_eligible[{slot}]（按必要闭包）：{', '.join(ok) if ok else '无'}")
    forced = [
        f"{sid}[{slot}]" for sid in table.ids for slot in st.SLOTS if cur[sid][slot].get("forced")
    ]
    if forced:
        out.append(f"⚠ --force 跑出的槽（只能诊断，不可发表；下游记 forced_upstream）：{', '.join(forced)}")

    # 缺口按依赖闭包往下游汇总（→ upstream_gap:<阶段>），同槽才算：状态表要把它们亮出来。
    gapped = [
        (sid, slot, cur[sid][slot]["summary"]) for sid in table.ids for slot in st.SLOTS
        if (cur[sid][slot].get("summary") or {}).get("gap")
    ]
    if gapped:
        out.append("")
        out.append("缺口（同槽下游按依赖闭包汇总 → upstream_gap:<阶段>；清单见 输出/证据缺口清单.<槽>.md）：")
        for sid, slot, summary in gapped:
            ids = "、".join(summary.get("gap_ids") or []) or f"见 台账/gaps.{slot}.json"
            out.append(f"  {sid}[{slot}]  {summary['gap']} 条凭据  {ids}")
    return "\n".join(out)


def cmd_status(args: argparse.Namespace) -> int:
    if args.json:
        table = st.load_stage_table()
        cur = st.status(table=table)
        doc = {"version": st.STATE_VERSION, **cur,
               "publication_eligible": st.eligibility(table=table, current=cur)}
        print(json.dumps(doc, ensure_ascii=False, indent=2))
    else:
        print(f"项目：{_shown(paths.data_root())}")
        print(render_status())
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    if args.force and not (args.reason or "").strip():
        print("❌ --force 必须同时给 --reason「越过的理由」：越过闸而不留理由，等于把闸关了", file=sys.stderr)
        return 2
    outcome = st.run(args.stage, args.target, force=args.force, reason=args.reason)
    if args.json:
        print(json.dumps(outcome.result.to_json(), ensure_ascii=False, indent=2))
    else:
        table = st.load_stage_table()
        stage = table.stage(args.stage)
        gates = ", ".join(st.gate_label(g) for g in stage.gates) or "（无）"
        print(f"阶段 {stage.id}（{stage.name}）· target={args.target}（只写 {args.target} 槽）· 闸 {gates}")
        print(format_human(outcome.result, args.target))
        for rid in outcome.refreshed_records:
            print(f"· 审查记录已刷新（superseded/invalidated）：{rid}")
        for script, rc in outcome.builders.items():
            # 0/1 是正常（`build_claim_lock` 在已冻结且一致时记 warn 退 1）；2 以上要看得见。
            print(f"{'·' if rc in (0, 1) else '⚠️ '} 后置构建 {script} exit={rc}")
        print(f"STAGE {stage.id} {outcome.status} exit={outcome.exit_code}"
              + (f" fingerprint={outcome.fingerprint[:8]}" if outcome.fingerprint else ""))
        root = paths.data_root()
        if outcome.gaps_path is not None:
            print(f"缺口台账 → {_rel(outcome.gaps_path, root)}（本次 {len(outcome.result.gaps)} 条）")
        if outcome.gap_report is not None:
            print(f"缺口清单 → {_rel(outcome.gap_report, root)}")
        if outcome.gap_report_error:
            print(f"⚠️  缺口清单没写成（不影响判定）：{outcome.gap_report_error}")
        if outcome.forced:
            print(f"⚠️  已 --force 越过未 PASS 的上游（本槽结论不可发表）；理由已写进 台账/stages.json：{outcome.forced['reason']}")
    return outcome.exit_code


def _rel(p: Path, root: Path) -> str:
    try:
        return p.relative_to(root).as_posix()
    except ValueError:
        return str(p)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="harness_run.py", description="阶段 runner：看状态、跑阶段")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("status", help="按阶段表列出状态（含失效传播）")
    s.add_argument("--json", action="store_true", help="输出状态 JSON")
    s.set_defaults(func=cmd_status)

    r = sub.add_parser("run", help="跑一个阶段的全部闸")
    r.add_argument("stage", help="阶段 id，例如 S0 / S2_5")
    r.add_argument("--target", choices=("review", "submission"), default="review",
                   help="交付目标（缺省 review）= 写哪个槽；研究缺口在 review 记 1、在 submission 记 2")
    r.add_argument("--force", action="store_true",
                   help="越过同槽未 PASS 的硬上游（必须配 --reason）；只能诊断：本槽记 forced_upstream 缺口，结论不可发表")
    r.add_argument("--reason", default=None, help="--force 的理由，写进 台账/stages.json 的 forced")
    r.add_argument("--json", action="store_true", help="输出完整 gate_result JSON")
    r.set_defaults(func=cmd_run)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except Exception as exc:  # noqa: BLE001 —— runner 出错一律 2；未捕获异常返 1 会被读成「提示」
        print(f"❌ {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
