"""三级独立复核的闸与执行（设计稿 §5.3；切片 2 §3B / §6B-11 / §7G-17；`review_judgment.py` 与
`check_research_readiness.py` 共用）。

**运行期谁来判**（W5，设计稿 §二「构建期与运行期分工不同」）：`config/paper.json.roles.reviewer`，缺省 `agent` =
**驱动 harness 的模型**（不指定基础模型）。`run()` 在 agent 后端下**不起任何子进程**：只把缺记录范围的证据包导出到
`台账/reviews/pending/<record_id>/`（`export_pending`），由驱动模型在不带写作上下文的新会话（子代理）里作答、写
`result.json`，再 `ingest()` 做全部校验并落记录（`reviewer.kind = "agent"`）。`reviewer: "codex"` 只作显式选项保留
（历史兼容：`_run_codex`，经 `codex_call` 调 `codex exec`）。两类记录的判定、失效、缓存规则完全相同。

| 阶段 | 范围（一次调用） | 判断项 |
|---|---|---|
| `preflight`（S2.5） | 每个判断项一次 | 契约里 `phases ∋ preflight` 的项（J1 / J3 / J8） |
| `section`（S5） | 每个写作单元一次、多项结论 | `phases ∋ section` 的项（J1 / J2 / J5 / J7 / J9） |
| `final`（S7 机制） | 四组各一次 | `final_groups`；`required_item_ids` = `phases ∋ final` 的全部项 |

`check()` **只读**：重算证据包指纹，只认指纹相符的记录（`verdict.decide`），不写任何文件、不取锁。
`run()` 对缺记录 / 只有 `call_failed` 的范围：agent 后端导出待作答包（gap `review_pending:<phase>:<范围>`，review 1 /
submission 2）；codex 后端起 `codex_call(kind="review")`、落证据包与记录。然后返回一次 `check()` 的结果（再加本次运行的
提示）。codex 后端同一次 `run()` 内任一调用 `auth_or_quota` 或调用器抛 `BudgetExhausted` → 其余范围不再发起，记 gap
`review_budget_exhausted`（§17-2）。`ingest(record_id)`：校验作答（schema、请求项恰好各一次、`evidence_seen` 覆盖证据包）、
核指纹（输入已变 → 记录记 `superseded`），按同一套聚合规则（含 §17-1 改判）落记录，待作答目录移到 `pending_done/`。

**`missing_inputs` 的判定权归控制器**（§17-1）：复核方报 `insufficient_evidence{missing_inputs}` 时，
控制器用 `packet.verify_record_packet` 核实该记录的证据包；完整 → 改记研究缺口（写新记录时落盘改判、
`--check` 读旧记录时只在内存里改判），核实不了 → 仍是 `missing_inputs` 执行错误。

规则名（`{phase}` ∈ preflight / section / final）：

| rule | severity | 何时 |
|---|---|---|
| `preflight_needs_fix` / `section_needs_fix` / `final_needs_fix` | block | 有效记录判 needs_fix（逐条 issue 定位到 `文件:行`） |
| `preflight_missing:<J>` | gap | preflight 该项无有效记录（没跑过 / 已失效） |
| `section_review_missing:<节>` | gap | 该写作单元无有效 section 记录 |
| `final_coverage_incomplete` | block | 终审 `required_item_ids ⊄` 有效记录覆盖（缺组 / 组失效） |
| `{phase}_call_failed` | block | 相符的只有 `call_failed` 记录 |
| `{phase}_missing_inputs` | block + error | 控制器组包缺必需输入，或复核人报 `missing_inputs` 而控制器**核实不了**该记录的证据包完整 |
| `{phase}_insufficient_research:<范围>` | gap | 复核人报 `insufficient_research_evidence`；或报 `missing_inputs` 但控制器已核实证据包完整（§17-1 改判，`extra.reviewer_reason_raw` 留原值） |
| `review_budget_exhausted` | gap | （codex 后端）Codex 预算用完，或本次 `--run` 遇 `auth_or_quota`（§17-2：其余范围不再发起），仍有范围没复核（保留待核） |
| `review_pending:<phase>:<范围>` | gap | 仅 `--run`（agent 后端）：证据包已导出到 `台账/reviews/pending/<record_id>/`，等驱动模型作答后 `--ingest` |
| `review_result_invalid` | block + error | 仅 `--ingest`：作答不过 schema、请求项不恰好各一次、`evidence_seen` 没覆盖证据包、`result.json` 缺或读不懂（不写记录，待作答目录保留） |
| `review_superseded` | warn | 仅 `--ingest`：作答期间证据包的输入已变——记录记 `superseded`（不生效），重新 `--run` 导出新包 |
| `review_record_invalid` | warn | `台账/reviews/` 里有读不懂 / 不过 schema 的记录（不计入结论） |
| `review_rerun_refused` | warn | 仅 `--run`：同一份输入已有学术结论（needs_fix 等），拒绝重抽 |
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Sequence

from core import paths
from core.protocol import Finding, Gap, GateResult

from review_core import FailureKind
from review_core import packet as _packet
from review_core import verdict as _verdict
from review_core.criteria import Criteria, load_criteria

__all__ = [
    "PHASES",
    "REVIEWERS",
    "DEFAULT_REVIEWER",
    "reviewer_backend",
    "export_pending",
    "ingest",
    "build_agent_prompt",
    "OWNER_REVIEW",
    "OWNER_RESEARCH",
    "OWNER_BUDGET",
    "scopes",
    "check",
    "run",
    "build_prompt",
    "kb_prompt_lines",
]

PHASES = ("preflight", "section", "final")
#: 运行期复核后端：agent = 驱动 harness 的模型（缺省，不指定基础模型）；codex = 显式选择（历史兼容）。
REVIEWERS = ("agent", "codex")
DEFAULT_REVIEWER = "agent"
#: 缺口 owner 文案（与 §3A-A2 的统一口径同风格）。运行期复核由驱动模型做，不写具体模型名。
OWNER_REVIEW = "驱动模型（--run 导出证据包 → 不带写作上下文的新会话作答 → --ingest）"
OWNER_RESEARCH = "研究团队（证据核验）"
OWNER_BUDGET = "fable（追加 Codex 预算）"

#: 相对项目根的展示路径（经 `paths.project_paths` 推出，不手拼）。
_LEDGER_REL = paths.project_paths(Path("."))["ledger_dir"]
REL_REVIEWS = (_LEDGER_REL / "reviews").as_posix()
REL_CALLS = (_LEDGER_REL / "codex_calls.jsonl").as_posix()

_PHASE_DESC = {
    "preflight": "S2.5 研究准入前置复核（一字正文未写：只看主张、方法事实、实验协议、定位与文献核验）",
    "section": "S5 节级复核（本写作单元与它依赖的证据）",
    "final": "S7 冻结稿终审（本组判断项；其他组另有独立会话）",
}

FIXED_HEADER = """【独立复核 · 固定头】
你是独立复核人。你没有参与这篇论文的任何撰写、分析或作图，也不了解项目进度与时间压力；
你唯一的依据是下面「证据包」里列出的文件（只读副本）。
- 只看证据包：不要去读证据包以外的项目文件，不要凭记忆或常识补全证据包里没有的事实。
  判断需要的材料不在包里 → 该项判 insufficient_evidence，reason=missing_inputs。
- 你不改任何文件、不运行会写盘的命令；你只给结论。
- 从严：判 pass 等于你愿意为它背书；拿不准就指出问题，写清需要作者补什么。
- 证据包每行都带「原文件:行号: 」前缀；报问题时 file 写前缀里的原文件相对路径，line 写行号（整文件问题写 0）。"""

OUTPUT_SPEC = """【输出要求】（结构化输出，schema = review_result；只输出这个 JSON 对象）
- items：上面 item_ids 里的每一项恰好一条——不多、不少、不重复。
- 每项 verdict ∈ pass | needs_fix | insufficient_evidence；insufficient_evidence 必须给 reason：
  missing_inputs（证据包缺判断所需的材料）或 insufficient_research_evidence（材料齐全，但研究本身的证据不足以支撑主张）。
- issues[]：{file, line, kind, message}。有任何 issue 的项不能判 pass。kind 用简短英文蛇形名
  （如 claim_unsupported / derivation_error / leakage_risk / overclaim / citation_unfaithful）；
  message 用中文写清问题、依据的证据行、以及最小修正建议（收缩措辞 / 补证据 / 改推导）。
- 顶层 verdict 取各项与顶层 issues 中最严者：needs_fix > insufficient_evidence(missing_inputs)
  > insufficient_evidence(insufficient_research_evidence) > pass；顶层 reason 同理（非 insufficient_evidence 时为 null）。
  顶层 issues 只放跨项问题。
- evidence_seen：逐条照抄你实际读过的证据包文件路径（上面反引号里的路径），必须覆盖证据包全部文件。
- recommended_action：本类复核填 null。"""


# ——————————————————————————— 范围 ———————————————————————————

def scopes(phase: str, root: Path, criteria: Criteria, *, section: str | None = None) -> list[tuple[str, tuple[str, ...], str | None]]:
    """`[(范围名, 判断项, section)]`。section 阶段的范围 = 写作单元（给了 `section` 就只那一个）。"""
    if phase == "preflight":
        return [(iid, (iid,), None) for iid in criteria.items_for("preflight")]
    if phase == "section":
        items = criteria.items_for("section")
        units = [section] if section else _packet.writing_units(root)
        return [(u, items, u) for u in units]
    if phase == "final":
        return [(g, tuple(ids), None) for g, ids in criteria.final_groups.items()]
    raise ValueError(f"未知复核阶段 {phase!r}（只能是 {'/'.join(PHASES)}）")


# ——————————————————————————— 闸（只读）———————————————————————————

def _record_file(root: Path, rec: _verdict.Record) -> str:
    return rec.rel(root)


def _issue_findings(phase: str, d: _verdict.Decision, root: Path) -> list[Finding]:
    rule = f"{phase}_needs_fix"
    out: list[Finding] = []
    for iss in d.issues:
        if iss.get("kind") == _verdict.RAW_NOTE_KIND:
            continue   # 控制器改判的注记（§17-1），不是复核意见
        where = _packet.original_path(str(iss.get("file") or ""))
        item = iss.get("item_id")
        out.append(Finding(
            file=where,
            line=int(iss.get("line") or 0),
            rule=rule,
            severity="block",
            message=(f"[{item or '跨项'}] {iss.get('kind')}: {iss.get('message')}"
                     f"（独立复核 {phase}·{d.scope}，记录 {iss.get('record_id')}）"),
            extra={"phase": phase, "scope": d.scope, "item_id": item, "kind": iss.get("kind"),
                   "record_id": iss.get("record_id")},
        ))
    if not out:
        for rec in d.deciding:
            out.append(Finding(
                file=_record_file(root, rec), line=0, rule=rule, severity="block",
                message=f"独立复核 {phase}·{d.scope} 判 needs_fix（记录未给定位；打开记录看结论）",
                extra={"phase": phase, "scope": d.scope, "record_id": rec.record_id},
            ))
    return out


def _stale_note(d: _verdict.Decision) -> str:
    if not d.stale:
        return "从未复核"
    reasons = sorted({why for _r, why in d.stale})
    return f"已有 {len(d.stale)} 条记录全部失效（{'；'.join(reasons)}）"


_RUN_HOW = "（缺省：导出证据包 → 不带写作上下文的新会话作答 → --ingest <record_id>）"


def _missing_gap(phase: str, d: _verdict.Decision, pending: Sequence[str] = ()) -> tuple[Finding, Gap] | None:
    if phase == "preflight":
        gid = f"preflight_missing:{d.scope}"
        closing = (f"跑 review_judgment.py --phase preflight --run{_RUN_HOW}，独立复核 {d.scope} 得到有效 pass，"
                   f"或按 needs_fix 结论收缩主张后重新准入；然后重跑 S2_5")
    elif phase == "section":
        gid = f"section_review_missing:{d.scope}"
        closing = (f"跑 review_judgment.py --phase section --run --section {d.scope}{_RUN_HOW} 得到有效记录后重跑 S5")
    else:
        return None
    note = (f"；证据包已导出待作答：{'、'.join(f'{_packet.REL_PENDING}/{rid}' for rid in pending)}"
            f"（作答后 review_judgment.py --ingest <record_id>）") if pending else ""
    finding = Finding(
        file=REL_REVIEWS, line=0, rule=gid, severity="gap",
        message=f"{phase} 复核 {d.scope}（{'/'.join(d.item_ids)}）没有有效记录：{_stale_note(d)}{note}",
        extra={"phase": phase, "scope": d.scope, "item_ids": list(d.item_ids),
               "stale_records": [r.record_id for r, _ in d.stale], "pending": list(pending)},
    )
    return finding, Gap(gap_id=gid, blocked_claims=[], closing_condition=closing, owner=OWNER_REVIEW, status="open")


def check(
    phase: str,
    *,
    root: Path | None = None,
    target: str = "review",
    section: str | None = None,
    criteria: Criteria | None = None,
) -> GateResult:
    """闸模式（只读）：按当前输入判三级复核的某一级。见模块说明的规则表。"""
    r = Path(root) if root is not None else paths.data_root()
    result = GateResult(target=target)  # type: ignore[arg-type]
    try:
        crit = criteria or load_criteria()
    except (OSError, ValueError) as exc:
        return GateResult.error(target, f"{phase}_missing_inputs",
                                f"判断项契约读不了：{exc}", file="assets/contracts/审查判断项.json")
    records, bad = _verdict.load_records(r, phase)
    for f, why in bad:
        result.add(Finding(
            file=f.relative_to(r).as_posix() if f.is_relative_to(r) else str(f), line=0,
            rule="review_record_invalid", severity="warn",
            message=f"审查记录读不懂，不计入任何结论：{why}", extra={"phase": phase},
        ))

    todo = scopes(phase, r, crit, section=section)
    if phase == "section" and not todo:
        return GateResult.error(target, "section_missing_inputs",
                                "没有应审的写作单元（paper/sections/*.tex 为空、config/paper.json.sections 也没列）："
                                "零个 .tex 不是「全部通过」", file="paper/sections")

    covered: set[str] = set()
    unreviewed = False
    errors = False
    findings: list[Finding] = []
    gaps: list[Gap] = []
    pending = _pending_by_fingerprint(r, phase)
    for scope, items, sec in todo:
        d = _verdict.decide(r, phase, scope, items, section=sec, criteria=crit, records=records)
        if d.unreadable:
            for rec in d.unreadable:
                findings.append(Finding(
                    file=_record_file(r, rec), line=0, rule="review_record_invalid", severity="warn",
                    message="记录的结果聚合不了（请求项不齐/重复），不计入结论", extra={"phase": phase},
                ))
        if d.state == "inputs_missing":
            errors = True
            miss = d.packet.missing
            findings.append(Finding(
                file=miss[0]["path"], line=0, rule=f"{phase}_missing_inputs", severity="block",
                message=(f"insufficient_evidence{{missing_inputs}}：{phase} 复核 {scope} 的证据包缺必需输入 "
                         + "、".join(f"{m['logical']}（{m['path']}，{'/'.join(m['item_ids'])} 要）" for m in miss)
                         + "——缺材料不能判，也不能当「没问题」"),
                extra={"phase": phase, "scope": scope, "missing_inputs": miss},
            ))
            continue
        if d.state in ("pass", "needs_fix", "research", "missing_inputs"):
            covered.update(d.item_ids)
        if d.state == "needs_fix":
            findings.extend(_issue_findings(phase, d, r))
        elif d.state == "missing_inputs":
            errors = True
            unverified = "；".join(f"{rid}：{why}" for rid, why in d.unverified_packets.items())
            findings.append(Finding(
                file=_record_file(r, d.deciding[0]), line=0, rule=f"{phase}_missing_inputs", severity="block",
                message=(f"独立复核 {phase}·{scope} 报 insufficient_evidence{{missing_inputs}}，且控制器核实不了该记录的"
                         f"证据包完整（{unverified or '未核实'}）：按缺材料的执行错误处理；补齐证据包后重跑"),
                extra={"phase": phase, "scope": scope, "record_id": d.deciding[0].record_id,
                       "issues": d.issues, "unverified_packets": d.unverified_packets},
            ))
        elif d.state == "research":
            gid = f"{phase}_insufficient_research:{scope}"
            rec0 = d.deciding[0]
            raw = d.reviewer_reason_raw.get(rec0.record_id) or next(iter(d.reviewer_reason_raw.values()), None)
            note = ("（复核方原报 insufficient_evidence{missing_inputs}；控制器已核实证据包按 required_inputs_by_phase "
                    "完整，缺的是项目的研究记录 → 改记研究缺口，§17-1）") if raw else ""
            findings.append(Finding(
                file=_record_file(r, rec0), line=0, rule=gid, severity="gap",
                message=(f"独立复核 {phase}·{scope} 判 insufficient_evidence{{insufficient_research_evidence}}："
                         f"研究本身的证据不足以支撑主张（review 可带缺口继续，submission 阻断）{note}"),
                extra={"phase": phase, "scope": scope, "record_id": rec0.record_id, "issues": d.issues,
                       **({"reviewer_reason_raw": raw} if raw else {})},
            ))
            gaps.append(Gap(gap_id=gid, blocked_claims=[],
                            closing_condition=f"补足 {scope} 所需的研究证据，或收缩相关主张后重新复核",
                            owner=OWNER_RESEARCH, status="open"))
        elif d.state == "call_failed":
            unreviewed = True
            rec = d.deciding[-1]
            fail = rec.doc.get("failure") or {}
            findings.append(Finding(
                file=_record_file(r, rec), line=0, rule=f"{phase}_call_failed", severity="block",
                message=(f"独立复核 {phase}·{scope} 调用失败（{fail.get('kind')}，{fail.get('attempts')} 次 attempt）："
                         f"调用失败始终阻断，不是学术结论；排除原因后 --run 重试"),
                extra={"phase": phase, "scope": scope, "record_id": rec.record_id, "failure": fail},
            ))
        elif d.state == "missing":
            unreviewed = True
            pair = _missing_gap(phase, d, pending.get(d.packet.fingerprint, ()))
            if pair is not None:
                findings.append(pair[0])
                gaps.append(pair[1])

    if phase == "final":
        required = set(crit.items_for("final"))
        lacking = sorted(required - covered, key=lambda i: crit.ordered([i]))
        if lacking:
            groups = sorted({crit.group_of(i) or "?" for i in lacking})
            findings.append(Finding(
                file=REL_REVIEWS, line=0, rule="final_coverage_incomplete", severity="block",
                message=(f"终审覆盖不全：required_item_ids 里 {lacking} 没有有效记录覆盖（组 {groups} 缺失或失效）；"
                         f"其他组的 pass 不能抵消"),
                extra={"missing_item_ids": lacking, "groups": groups},
            ))

    if unreviewed and _backend_or_default(r) == "codex":
        from review_core import codex_call as _cc

        try:
            budget = _cc.read_budget(r)
            why = budget.exhausted_reason()
        except Exception as exc:  # noqa: BLE001 —— 预算读不出来不改判定，只是不报这条
            why = None
            print(f"review_judgment: 读不了 Codex 预算（{exc}）", file=sys.stderr)
        if why:
            findings.append(_budget_finding(why))
            gaps.append(_budget_gap(phase))

    if errors:
        result.execution_status = "error"
    for f in findings:
        result.add(f)
    for g in gaps:
        result.add_gap(g)
    return result


def _budget_finding(why: str) -> Finding:
    return Finding(
        file="config/paper.json", line=0, rule="review_budget_exhausted", severity="gap",
        message=f"{why}；未复核的范围保留待核（不自动放行）",
        extra={},
    )


def _budget_gap(phase: str) -> Gap:
    return Gap(gap_id="review_budget_exhausted", blocked_claims=[],
               closing_condition=(f"在 config/paper.json.codex_budget 追加预算，或 Codex 额度 / 登录恢复（auth_or_quota）后，"
                                  f"重跑 review_judgment --phase {phase} --run"),
               owner=OWNER_BUDGET, status="open")


# ——————————————————————————— 提示词 ———————————————————————————

def build_prompt(
    phase: str, scope: str, pk: _packet.Packet, packet_id: str, criteria: Criteria, *, n_claims: int = 0,
) -> str:
    """固定头 + 判断指引 + 证据包路径清单 + 输出 schema 说明。"""
    lines = [FIXED_HEADER, ""]
    where = f"写作单元：{scope}（只审这一节；包里其他文件是它依赖的证据与契约）" if phase == "section" else f"范围：{scope}"
    lines += [f"阶段：{_PHASE_DESC[phase]}", where,
              f"判据版本：{criteria.version}（assets/contracts/审查判断项.json，sha256 {criteria.sha256[:12]}…）", ""]
    lines.append("【判断项与指引】")
    for iid in pk.item_ids:
        it = criteria.item(iid)
        lines.append(f"### {iid} {it.name}")
        lines.append(it.prompt_zh.strip() or "（契约未写判断指引）")
        if iid == "J9" and phase == "section":
            lines.append(f"（本节在 citation_candidates.json 里有 {n_claims} 条 section={scope} 的候选论断："
                         f"J9 判 pass 即表示你逐条核过它们。）")
        lines.append("")
    lines.append(f"【证据包】清单：`{_packet.packet_manifest_path(packet_id)}`")
    for f in pk.files:
        shown = f.path[len(_packet.HARNESS_PREFIX):] if f.path.startswith(_packet.HARNESS_PREFIX) else f.path
        lines.append(f"- `{_packet.packet_file_path(packet_id, f.path)}` ← 原件 {shown}"
                     f"（{f.logical}，sha256 {f.sha256[:12]}…，{f.bytes} 字节）")
    if pk.kb_missing is not None:
        lines += ["", *kb_prompt_lines(pk)]
    lines += ["", f"item_ids: {','.join(pk.item_ids)}", OUTPUT_SPEC]
    return "\n".join(lines) + "\n"


def kb_prompt_lines(pk: _packet.Packet) -> list[str]:
    """W10-D：告诉复核人证据包里的知识库材料是什么、怎么用、缺哪些（`build_prompt` 在带知识库材料的包里调）。"""
    kb = [f for f in pk.files if f.logical.startswith("kb_")]
    with_notes = sorted({Path(f.path).parent.name for f in kb if f.logical == "kb_notes"})
    cap = _packet.KB_FULLTEXT_MAX_BYTES // 1024
    out = [
        "【知识库材料】（正文 \\cite 的每个键在 bib/kb/<key>/ 下的笔记与存档原文，已随包附上，路径见上面清单）",
        f"- 本包正文引用 {len(pk.kb_cited or [])} 个键；附了 {len(with_notes)} 个键的笔记（kb_notes），"
        f"以及它们存下的摘要（kb_abstract）与 ≤ {cap} KB 的全文（kb_fulltext）。",
        "- 核对引用（J9）时，逐句对照这些材料：句子归给被引文献的内容（做了什么、用了什么数据、发现了什么）"
        "必须能在该键的存档摘要、全文或笔记里找到；引号里的原句，以及 bib/verification.json 里 support_from_kb.quote "
        "登记的可引句，必须与笔记「可引句」和存档摘要/全文逐字一致（只允许空白差异）。对不上的报 citation_unfaithful，"
        "写明正文的行与知识库文件的行。",
    ]
    if pk.kb_missing:
        out.append(f"- 知识库里没有笔记的被引键（清单 kb_missing）：{'、'.join(pk.kb_missing)}——这些键只能按题名层面核："
                   f"句子里超出题名的归属无从对照原文，报出。")
    else:
        out.append("- 知识库里没有笔记的被引键（清单 kb_missing）：无。")
    for o in pk.kb_omitted or []:
        out.append(f"- 全文过大未附（清单 kb_omitted）：{o['path']}（{o['bytes']} 字节）——该键以摘要与笔记为准。")
    return out


# ——————————————————————————— 执行（写记录）———————————————————————————

def _record_doc(
    *, record_id: str, phase: str, pk: _packet.Packet, res, model: str, superseded: bool, when: str,
    normalized: dict[str, Any] | None, failure_detail: str = "", extra_targets: Sequence[str] = (),
) -> dict[str, Any]:
    """codex 后端的记录（`reviewer.kind = "codex"`）。"""
    doc: dict[str, Any] = {
        "record_id": record_id,
        "phase": phase,
        "packet_fingerprint": pk.fingerprint,
        "criteria_version": pk.criteria_version,
        "outcome": res.outcome,
        "session_id": res.session_id,
        "model": model,
        "tokens": res.tokens,
        "elapsed_s": res.elapsed,
        "when": when,
        "target_ids": [*pk.item_ids, *extra_targets],
        "status": "superseded" if superseded else "valid",
        "reviewer": {"kind": "codex", "label": None},
    }
    if res.outcome == "ok":
        doc["result"] = normalized
        doc["failure"] = None
    else:
        doc["failure"] = {"kind": res.failure.value, "attempts": res.attempts, "detail": failure_detail}
    return doc


def reviewer_backend(root: Path) -> str:
    """`config/paper.json.roles.reviewer`：`agent`（缺省 = 驱动 harness 的模型）/ `codex`（显式选择）。写了别的 → ValueError。"""
    import json

    try:
        doc = json.loads((paths.project_paths(Path(root))["config"] / "paper.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DEFAULT_REVIEWER
    roles = doc.get("roles") if isinstance(doc, dict) else None
    kind = (roles or {}).get("reviewer") if isinstance(roles, dict) else None
    if kind is None:
        return DEFAULT_REVIEWER
    if kind not in REVIEWERS:
        raise ValueError(f"config/paper.json.roles.reviewer={kind!r} 不认得（只能是 {'/'.join(REVIEWERS)}；缺省 agent）")
    return kind


def _backend_or_default(root: Path) -> str:
    try:
        return reviewer_backend(root)
    except ValueError:
        return DEFAULT_REVIEWER


def run(
    phase: str,
    *,
    root: Path | None = None,
    target: str = "review",
    section: str | None = None,
    timeout: int = 900,
    model: str | None = None,
    criteria: Criteria | None = None,
    log=None,
    reviewer: str | None = None,
) -> GateResult:
    """`--run`：按后端（`reviewer` 参数 > `config/paper.json.roles.reviewer` > 缺省 agent）对缺记录范围起复核。

    agent → `export_pending`（只导出待作答包，**不起任何子进程**）；codex → `_run_codex`（`codex exec`）。
    """
    r = Path(root) if root is not None else paths.data_root()
    backend = reviewer or reviewer_backend(r)
    if backend not in REVIEWERS:
        raise ValueError(f"未知复核后端 {backend!r}（只能是 {'/'.join(REVIEWERS)}）")
    if backend == "agent":
        return export_pending(phase, root=r, target=target, section=section, criteria=criteria, log=log)
    return _run_codex(phase, root=r, target=target, section=section, timeout=timeout, model=model,
                      criteria=criteria, log=log)


def _run_codex(
    phase: str,
    *,
    root: Path | None = None,
    target: str = "review",
    section: str | None = None,
    timeout: int = 900,
    model: str | None = None,
    criteria: Criteria | None = None,
    log=None,
) -> GateResult:
    """codex 后端（显式 `roles.reviewer = codex`）：对缺有效记录 / 只有 `call_failed` 的范围起 `codex exec` 独立复核，
    落包与记录，返回之后的 `check()` 结果。"""
    import json
    from datetime import datetime

    from review_core import codex_call as _cc

    log = log or (lambda msg: print(msg, file=sys.stderr))
    r = Path(root) if root is not None else paths.data_root()
    crit = criteria or load_criteria()
    notes: list[Finding] = []
    budget_hit: str | None = None
    for scope, items, sec in scopes(phase, r, crit, section=section):
        records = _verdict.load_records(r, phase)[0]
        d = _verdict.decide(r, phase, scope, items, section=sec, criteria=crit, records=records)
        if d.state == "inputs_missing":
            log(f"[{phase}·{scope}] 证据包缺输入，不调用：" + ", ".join(m["path"] for m in d.packet.missing))
            continue
        if d.state == "pass":
            log(f"[{phase}·{scope}] 已有输入与判据均相同的有效 pass（{d.deciding[-1].record_id}），复用，不重跑")
            continue
        if d.state in ("needs_fix", "missing_inputs", "research"):
            notes.append(Finding(
                file=_record_file(r, d.deciding[-1]), line=0, rule="review_rerun_refused", severity="warn",
                message=(f"{phase}·{scope} 在同一份输入上已有结论 {d.state}（{d.deciding[-1].record_id}）："
                         f"拒绝重抽——改相关输入（或收缩主张）后再跑；只有 call_failed 才重试"),
                extra={"phase": phase, "scope": scope, "state": d.state},
            ))
            log(f"[{phase}·{scope}] 已有 {d.state} 结论，输入未变，拒绝重抽")
            continue
        if budget_hit:
            continue

        why = _cc.read_budget(r).exhausted_reason()
        if why:                                   # 先看预算：用完了就不落包、不调用（保留待核）
            budget_hit = why
            log(f"[{phase}·{scope}] {why}")
            continue
        pk = d.packet
        record_id = _verdict.new_record_id(phase, scope)
        _packet.write(r, pk, record_id)
        # J9 的 section 记录还要写明覆盖了本节哪些候选论断（`claim:<digest>`，check_citations 读）
        claims = _verdict.claim_targets(r, scope) if phase == "section" and "J9" in pk.item_ids else []
        prompt = build_prompt(phase, scope, pk, record_id, crit, n_claims=len(claims))
        evidence = [(f.path[len(_packet.HARNESS_PREFIX):] if f.path.startswith(_packet.HARNESS_PREFIX) else f.path,
                     _packet.packet_file_path(record_id, f.path)) for f in pk.files]
        requested = list(pk.item_ids)
        when = datetime.now().isoformat(timespec="microseconds")
        log(f"[{phase}·{scope}] 起独立复核（{'/'.join(requested)}，包 {record_id}）…")
        try:
            res = _cc.run_call(
                "review", prompt, cwd=r, schema=paths.schemas_dir() / _packet.RESULT_SCHEMA_NAME,
                sandbox="read-only", model=model, timeout=timeout, root=r, label=record_id,
                fingerprint=pk.fingerprint,
                validate=lambda payload, _req=requested, _ev=evidence: _verdict.result_problem(
                    payload, _req, evidence=_ev, root=r),
            )
        except _cc.BudgetExhausted as exc:
            budget_hit = str(exc)
            log(f"[{phase}·{scope}] {exc}")
            continue
        if res.attempts == 0:
            # 起进程前就被拦（缺图 / 同 session 占用）：没有复核发生，不写记录
            notes.append(Finding(
                file=REL_CALLS, line=0, rule=f"{phase}_call_failed", severity="block",
                message=f"{phase}·{scope} 调用在起进程前被拦（{res.failure.value if res.failure else '?'}），未复核",
                extra={"phase": phase, "scope": scope},
            ))
            continue
        normalized = None
        if res.outcome == "ok":
            payload = json.loads(Path(res.result_path).read_text(encoding="utf-8"))
            # §17-1：missing_inputs 的判定权归控制器——核实刚落盘的证据包完整，复核方的 missing_inputs 改记研究缺口
            complete, _why = _packet.verify_record_packet(r, record_id, criteria=crit, fingerprint=pk.fingerprint)
            normalized = _verdict.aggregate(payload, requested, packet_complete=complete,
                                            note_file=_packet.packet_manifest_path(record_id)).normalized
        after = _packet.build(r, phase, requested, section=sec, criteria=crit)
        superseded = after.fingerprint != pk.fingerprint
        doc = _record_doc(record_id=record_id, phase=phase, pk=pk, res=res,
                          model=model or _cc.DEFAULT_MODEL, superseded=superseded, when=when,
                          normalized=normalized,
                          failure_detail=_last_detail(r, record_id) if res.outcome != "ok" else "",
                          extra_targets=claims)
        _verdict.write_record(r, doc)
        verdict_txt = normalized["verdict"] if normalized else f"call_failed/{res.failure.value}"
        log(f"[{phase}·{scope}] → {verdict_txt}" + ("（调用期间输入已变：记录记为 superseded，不生效）" if superseded else ""))
        if res.outcome != "ok" and res.failure == FailureKind.AUTH_OR_QUOTA:
            # §17-2：登录失效 / 额度用尽——再起下一项只会白白再失败一次；其余范围本次不再发起
            budget_hit = (f"{phase}·{scope} 调用失败 auth_or_quota（登录失效或 Codex 额度用尽，记录 {record_id}）："
                          f"本次 --run 其余范围不再发起")
            log(f"[{phase}·{scope}] {budget_hit}")

    result = check(phase, root=r, target=target, section=section, criteria=crit)
    for f in notes:
        result.add(f)
    if budget_hit and "review_budget_exhausted" not in {g.gap_id for g in result.gaps}:
        result.add(_budget_finding(budget_hit))
        result.add_gap(_budget_gap(phase))
    return result


def _last_detail(root: Path, label: str) -> str:
    """从 `台账/codex_calls.jsonl` 取这次调用最后一次 attempt 的失败说明（写进记录）。"""
    import json

    from review_core import codex_call as _cc

    p = _cc.calls_ledger_path(root)
    if not p.is_file():
        return ""
    for line in reversed(p.read_text(encoding="utf-8").splitlines()):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("label") == label:
            log = row.get("attempt_log") or []
            return str(log[-1].get("detail") or "") if log else ""
    return ""


# ——————————————————————————— agent 后端：导出待作答包 / 回收（W5）———————————————————————————

AGENT_HEADER = """【独立复核 · 固定头（运行期：驱动模型在不带写作上下文的新会话里作答）】
你是独立复核人。你没有参与这篇论文的任何撰写、分析或作图，也不了解项目进度与时间压力；
你唯一的依据是下面「证据包」里列出的文件（只读副本，路径相对项目根 `{root}`）。
- 只看证据包：不要去读证据包以外的项目文件（尤其不要读 `paper/`、`台账/` 里的其他东西、此前的复核记录），不要凭记忆或常识
  补全证据包里没有的事实。判断需要的材料不在包里 → 该项判 insufficient_evidence，reason=missing_inputs。
- 你不改任何项目文件；唯一要写的是结论文件 `{result}`（一个 JSON 对象）。
- 从严：判 pass 等于你愿意为它背书；拿不准就指出问题，写清需要作者补什么。
- 证据包每行都带「原文件:行号: 」前缀；报问题时 file 写前缀里的原文件相对路径，line 写行号（整文件问题写 0）。"""


def _pending_by_fingerprint(root: Path, phase: str) -> dict[str, list[str]]:
    """待作答包按证据包指纹归组：`{fingerprint: [record_id, …]}`（只读）。"""
    out: dict[str, list[str]] = {}
    for it in _packet.list_pending(root, phase=phase):
        fp = (it["manifest"] or {}).get("fingerprint")
        if fp:
            out.setdefault(fp, []).append(it["record_id"])
    return out


def build_agent_prompt(phase: str, scope: str, pk: _packet.Packet, record_id: str, criteria: Criteria, *,
                       root: Path, n_claims: int = 0) -> str:
    """agent 后端的 prompt.md：固定头（运行期版）+ 判断项 `prompt_zh` + 证据包清单（`文件:行` 前缀副本路径）+ 输出要求。"""
    result = f"{_packet.REL_PENDING}/{record_id}/{_packet.RESULT_FILE}"
    body = build_prompt(phase, scope, pk, record_id, criteria, n_claims=n_claims)
    body = body.replace(FIXED_HEADER, AGENT_HEADER.format(root=Path(root).resolve(), result=result), 1)
    return (f"# 独立复核请求 {record_id}\n\n" + body
            + f"\n【写到哪】把上面要求的 JSON 对象写到 `{result}`（UTF-8，只有这一个对象；结构见同目录 `result.schema.json`）。\n")


def _agent_readme(phase: str, scope: str, pk: _packet.Packet, record_id: str, root: Path) -> str:
    return f"""# 待作答的独立复核：`{record_id}`

| 项 | 值 |
|---|---|
| 阶段 / 范围 | {phase} / {scope} |
| 判断项 | {' / '.join(pk.item_ids)} |
| 项目根 | `{Path(root).resolve()}` |
| 证据包 | `{_packet.REL_PACKETS}/{record_id}/`（`manifest.json` + `files/` 下带「原文件:行号: 」前缀的只读副本，{len(pk.files)} 个文件） |
| 证据包指纹 | `{pk.fingerprint}` |

## 给驱动模型的操作说明

1. **开一个不带写作上下文的新会话（子代理）来答**——不要在写这篇论文的会话里自己答：复核的意义在于换一个没写过这份稿、
   不知道进度压力的上下文。**不指定基础模型**：用驱动 harness 的那个模型即可。
2. 把本目录的 `prompt.md` 整个交给它；它只读 `prompt.md` 里列出的证据包文件（路径相对项目根），逐项对照包内证据给结论，
   每条问题写 `文件:行`。
3. 让它把**一个 JSON 对象**写到本目录的 `{_packet.RESULT_FILE}`（结构见 `result.schema.json`，与
   `assets/schemas/review_result.schema.json` 同一份约束；`items` 恰好各一条 {', '.join(pk.item_ids)}；`evidence_seen` 覆盖证据包全部文件）。
4. 回收（在项目根的 harness 目录下）：

   ```bash
   uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/review_judgment.py \\
       --ingest {record_id} [--label <子代理标识，可选>]
   ```

   校验 schema、请求项恰好各一次、`evidence_seen` 覆盖证据包、证据包指纹仍等于当前（输入变了 → 记 `superseded`，不生效）；
   通过则落 `台账/reviews/{record_id}.json`（`reviewer.kind = "agent"`），本目录移到 `{_packet.REL_PENDING_DONE}/`。
5. 作答不合格（缺项、多项、`evidence_seen` 不全、不过 schema）→ `--ingest` 退 2、不写记录、本目录保留：改好 `{_packet.RESULT_FILE}` 再 ingest。
6. 回收之后重跑对应阶段（preflight → S2_5，section → S5）；`--check` 只认指纹相符的记录。
"""


def export_pending(
    phase: str,
    *,
    root: Path | None = None,
    target: str = "review",
    section: str | None = None,
    criteria: Criteria | None = None,
    log=None,
) -> GateResult:
    """agent 后端的 `--run`：对缺有效记录 / 只有 `call_failed` 的范围导出待作答包，**不起任何子进程**。

    同一份输入（指纹相同）已有待作答包 → 复用，不重复导出；指纹已变的旧包 → 作废（移到 `pending_done/`）后导新包。
    已有有效 pass → 复用；同一份输入已有学术结论（needs_fix 等）→ `review_rerun_refused`（不重抽）。
    返回 `check()` 的结果 + 每个待作答范围一条 gap `review_pending:<phase>:<范围>`（review 1 / submission 2）。
    """
    log = log or (lambda msg: print(msg, file=sys.stderr))
    r = Path(root) if root is not None else paths.data_root()
    crit = criteria or load_criteria()
    notes: list[Finding] = []
    exported: list[tuple[str, str, bool]] = []          # (范围, record_id, 是否本次新导出)
    for scope, items, sec in scopes(phase, r, crit, section=section):
        records = _verdict.load_records(r, phase)[0]
        d = _verdict.decide(r, phase, scope, items, section=sec, criteria=crit, records=records)
        if d.state == "inputs_missing":
            log(f"[{phase}·{scope}] 证据包缺输入，不导出：" + ", ".join(m["path"] for m in d.packet.missing))
            continue
        if d.state == "pass":
            log(f"[{phase}·{scope}] 已有输入与判据均相同的有效 pass（{d.deciding[-1].record_id}），复用")
            continue
        if d.state in ("needs_fix", "missing_inputs", "research"):
            notes.append(Finding(
                file=_record_file(r, d.deciding[-1]), line=0, rule="review_rerun_refused", severity="warn",
                message=(f"{phase}·{scope} 在同一份输入上已有结论 {d.state}（{d.deciding[-1].record_id}）："
                         f"拒绝重抽——改相关输入（或收缩主张）后再跑"),
                extra={"phase": phase, "scope": scope, "state": d.state},
            ))
            log(f"[{phase}·{scope}] 已有 {d.state} 结论，输入未变，拒绝重抽")
            continue
        pk = d.packet
        reuse = None
        for it in _packet.list_pending(r, phase=phase):
            parsed = _verdict.parse_record_id(it["record_id"])
            if parsed is None or parsed[1] != scope:
                continue
            if (it["manifest"] or {}).get("fingerprint") == pk.fingerprint and reuse is None:
                reuse = it["record_id"]
            else:
                _packet.retire_pending(r, it["record_id"], "superseded：输入已变，旧证据包作废（未回收）")
                log(f"[{phase}·{scope}] 旧的待作答包 {it['record_id']} 指纹已不符，作废")
        if reuse is not None:
            exported.append((scope, reuse, False))
            log(f"[{phase}·{scope}] 同一份输入已有待作答包 {reuse}，不重复导出")
            continue
        record_id = _verdict.new_record_id(phase, scope)
        _packet.write(r, pk, record_id)
        claims = _verdict.claim_targets(r, scope) if phase == "section" and "J9" in pk.item_ids else []
        evidence = [_packet.packet_file_path(record_id, f.path) for f in pk.files]
        manifest = json.loads((_packet.packets_dir(r) / record_id / "manifest.json").read_text(encoding="utf-8"))
        _packet.write_pending(
            r, record_id,
            prompt=build_agent_prompt(phase, scope, pk, record_id, crit, root=r, n_claims=len(claims)),
            manifest=manifest,
            readme=_agent_readme(phase, scope, pk, record_id, r),
            schema_doc=_packet.result_schema_for(record_id, pk.item_ids, evidence),
        )
        exported.append((scope, record_id, True))
        log(f"[{phase}·{scope}] 证据包已导出待作答：{_packet.REL_PENDING}/{record_id}/（不起任何子进程）")

    result = check(phase, root=r, target=target, section=section, criteria=crit)
    for f in notes:
        result.add(f)
    for scope, record_id, fresh in exported:
        gid = f"review_pending:{phase}:{scope}"
        result.add(Finding(
            file=f"{_packet.REL_PENDING}/{record_id}", line=0, rule=gid, severity="gap",
            message=(f"{phase}·{scope} 的证据包{'已导出' if fresh else '仍在'}待作答（{record_id}）：驱动模型在不带写作上下文的"
                     f"新会话里读 prompt.md 作答、写 result.json，再 review_judgment.py --ingest {record_id}"),
            extra={"phase": phase, "scope": scope, "record_id": record_id, "fresh": fresh,
                   "files": list(_packet.PENDING_FILES)},
        ))
        result.add_gap(Gap(gap_id=gid, blocked_claims=[],
                           closing_condition=(f"按 {_packet.REL_PENDING}/{record_id}/README.md 作答后 "
                                              f"review_judgment.py --ingest {record_id}"),
                           owner=OWNER_REVIEW, status="open"))
    return result


def _invalid(target: str, record_id: str, why: str, file: str) -> GateResult:
    res = GateResult.error(target, "review_result_invalid", f"{record_id}：{why}（不写记录；待作答目录保留，改好后再 --ingest）",
                           file=file)
    return res


def ingest(
    record_id: str,
    *,
    root: Path | None = None,
    target: str = "review",
    result_path: Path | None = None,
    label: str | None = None,
    criteria: Criteria | None = None,
) -> GateResult:
    """`--ingest <record_id>`：回收驱动模型的作答，做全部校验后落 `台账/reviews/<record_id>.json`（`reviewer.kind = agent`）。

    校验：`review_result.schema.json`；请求项恰好各一次（`verdict.aggregate`）；`evidence_seen` 覆盖证据包（原路径或包内副本
    路径都认）。不合格 → error `review_result_invalid`（退 2），不写记录、待作答目录保留。
    证据包指纹 ≠ 按当前输入重算的指纹 → 记录记 `superseded`（不生效）+ warn `review_superseded`。§17-1 改判照旧
    （`verify_record_packet` 核实证据包完整时，复核方的 missing_inputs 改记研究缺口）。成功后待作答目录移到 `pending_done/`。
    """
    from datetime import datetime

    from review_core import schemas as _schemas

    r = Path(root) if root is not None else paths.data_root()
    crit = criteria or load_criteria()
    parsed = _verdict.parse_record_id(record_id)
    if parsed is None:
        return GateResult.error(target, "review_result_invalid",
                                f"{record_id!r} 不是 preflight / section / final 的复核记录 id", file=_packet.REL_PENDING)
    phase, scope = parsed
    pdir = _packet.pending_dir(r) / record_id
    rel_dir = f"{_packet.REL_PENDING}/{record_id}"
    if not pdir.is_dir():
        done = _packet.pending_done_dir(r) / record_id
        why = "已经回收过（在 pending_done/ 里）" if done.is_dir() else "没有这个待作答目录（先 --run 导出）"
        return GateResult.error(target, "review_result_invalid", f"{record_id}：{why}", file=rel_dir)
    try:
        manifest = json.loads((pdir / "packet_manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return _invalid(target, record_id, f"packet_manifest.json 读不了（{exc.__class__.__name__}）", rel_dir)
    rp = Path(result_path) if result_path is not None else pdir / _packet.RESULT_FILE
    rel_result = rp.relative_to(r).as_posix() if rp.is_relative_to(r) else str(rp)
    if not rp.is_file():
        return _invalid(target, record_id, f"还没有作答：{rel_result} 不存在", rel_result)
    try:
        payload = json.loads(rp.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return _invalid(target, record_id, f"作答不是合法 JSON（{exc}）", rel_result)
    errs = _schemas.schema_errors_by_name(payload, _packet.RESULT_SCHEMA_NAME)
    if errs:
        return _invalid(target, record_id, "作答不过 review_result.schema.json：" + "；".join(errs[:3]), rel_result)
    requested = list(manifest.get("item_ids") or [])
    evidence = [((f["path"][len(_packet.HARNESS_PREFIX):] if f["path"].startswith(_packet.HARNESS_PREFIX) else f["path"]),
                 _packet.packet_file_path(record_id, f["path"])) for f in manifest.get("files") or []]
    problem = _verdict.result_problem(payload, requested, evidence=evidence, root=r)
    if problem:
        return _invalid(target, record_id, problem, rel_result)

    section = (manifest.get("fingerprint_inputs") or {}).get("section")
    now = _packet.build(r, phase, requested, section=section, criteria=crit)
    superseded = bool(now.missing) or now.fingerprint != manifest.get("fingerprint")
    complete, _why = _packet.verify_record_packet(r, record_id, criteria=crit, fingerprint=manifest.get("fingerprint"))
    normalized = _verdict.aggregate(payload, requested, packet_complete=complete,
                                    note_file=_packet.packet_manifest_path(record_id)).normalized
    claims = _verdict.claim_targets(r, scope) if phase == "section" and "J9" in requested else []
    doc = {
        "record_id": record_id,
        "phase": phase,
        "packet_fingerprint": manifest["fingerprint"],
        "criteria_version": manifest.get("criteria_version"),
        "outcome": "ok",
        "result": normalized,
        "failure": None,
        "session_id": None,
        "model": None,
        "tokens": None,
        "elapsed_s": None,
        "when": datetime.now().isoformat(timespec="microseconds"),
        "target_ids": [*requested, *claims],
        "status": "superseded" if superseded else "valid",
        "reviewer": {"kind": "agent", "label": label},
    }
    _verdict.write_record(r, doc)
    _packet.retire_pending(r, record_id, "superseded：作答期间输入已变" if superseded else "已回收（--ingest）")
    result = check(phase, root=r, target=target, criteria=crit)
    if superseded:
        result.add(Finding(
            file=f"{REL_REVIEWS}/{record_id}.json", line=0, rule="review_superseded", severity="warn",
            message=(f"{record_id}：作答期间证据包的输入已变（指纹不符）——记录记 superseded、不生效；"
                     f"重新 review_judgment.py --phase {phase} --run 导出新包"),
            extra={"record_id": record_id, "phase": phase, "scope": scope},
        ))
    return result
