#!/usr/bin/env python3
"""check_outline.py —— 大纲/断言表闸（**只读**；计划 §3.6 最小集 + §8 的冻结项）。

查 `outline/assertions.lock.json` 里**实际授权的那一份副本**，以及工作副本
`outline/assertions.json`（两份一致时结果相同，去重后报一次）：

| rule | severity | 什么意思 |
|---|---|---|
| `duplicate_assertion_id` | block | `assertion_id` 全表必须唯一——`% @A` 靠它定位，重名就没法判归属 |
| `unknown_claim` | block | `claim_id` / 段落主张锚不在 `config/claims.json` 里 |
| `unknown_key` | block | 证据键不在 `evidence/ledger.json` 里 |
| `quarantined_key` | block | 引了被隔离的证据键 |
| `wildcard_binding` | block | 有证据键的断言，其 `metric_id`/`experiment_id` 为空或通配 `*` |
| `assertion_mismatch` | block | 键的指标/实验口径与断言不符（集合成员规则，计划 §7-4） |
| `assertions_changed_after_freeze` | block | 冻结后改了 `assertions.json`（lock 的 sha 与当前文件字节不一致，用例 25） |
| `lock_copy_mismatch` | block | lock **内嵌的副本**与工作副本逐字段对不上（D6 裁决 5） |
| `non_forecast_in_claim_paragraph` | block | 断言授权了非预测证据键（W6：键挂在 `record_kind=non_forecast_outcome` 的实验上，判定同 `check_experiment_protocol.non_forecast_keys`），而该断言的 `relation` 不是 `outcome`，或所在段带主张锚——竞赛结果只能在无主张锚的 outcome 段里报告 |
| `pending:<键>` | gap | 断言引的键还是 pending（review 记缺口，submission 阻断） |
| `gap_statement_missing` | gap | W10-B：`outline/outline.md` 有引言或相关工作节（节 id 含 `intro` / `related`），却没有一段标成**空白陈述**（最接近工作做了什么、差在哪、本稿补哪一块）。标法：段 id 最后一截是 `gap`（`<!-- P: rw.gap -->`），或段内单独一行 `<!-- @GAP -->`（LaTeX 侧 `% @GAP`）。只有实验节的局部大纲不适用 |

`assertions.json` / `claims.json` / `ledger.json` 缺失或不是合法 JSON → `execution_status=error` → 2。
`config/experiments.json`（W6，判非预测键）缺 → 按没有非预测记录算（归 S1 的 `experiments_missing`），不是合法 JSON → 2。
断言表**不过 schema 校验**：schema 里 `metric_id` 写死了 `not: {const: "*"}`，先过 schema 的话
通配口径会变成执行错误，`wildcard_binding` 这条 block 就永远报不出来。结构由生成侧
（`build_assertions.py`）在落盘前把关，本闸查的是跨文件一致性与口径。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/check_outline.py \\
        --target review|submission [--json]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.paths import project_paths  # noqa: E402
from core.protocol import Finding, Gap, GateResult, run_gate_main  # noqa: E402
from tex_kit import binding  # noqa: E402
from scripts.check_experiment_protocol import (  # noqa: E402
    describe_non_forecast,
    load_non_forecast_experiments,
    non_forecast_keys,
)

WILDCARD = ("", "*", None)

#: W6：非预测证据键只能挂在这个 relation 的断言上（且所在段无主张锚）。
OUTCOME_RELATION = "outcome"

ASSERTIONS_FILE = "outline/assertions.json"
LOCK_FILE = "outline/assertions.lock.json"


def _line_finder(text: str):
    """在 `assertions.json` 原文里找某个 id 的行号——报 finding 要能把人带到现场。"""
    lines = text.split("\n")

    def find(*needles: str) -> int:
        for needle in needles:
            pattern = re.compile(re.escape(f'"{needle}"'))
            for i, line in enumerate(lines, start=1):
                if pattern.search(line):
                    return i
        return 0

    return find


def _doc_differences(want: object, got: object, path: str = "assertions") -> list[str]:
    """lock 内副本 vs 工作副本的**逐字段**差异（最多报前几条，够定位就行）。"""
    out: list[str] = []
    if isinstance(want, dict) and isinstance(got, dict):
        for k in sorted(set(want) | set(got)):
            if k not in want:
                out.append(f"{path}.{k}：lock 里没有，工作副本是 {got[k]!r}")
            elif k not in got:
                out.append(f"{path}.{k}：lock 里是 {want[k]!r}，工作副本里没有")
            else:
                out.extend(_doc_differences(want[k], got[k], f"{path}.{k}"))
    elif isinstance(want, list) and isinstance(got, list):
        if len(want) != len(got):
            out.append(f"{path}：lock 有 {len(want)} 项，工作副本有 {len(got)} 项")
        for i, (w, g) in enumerate(zip(want, got)):
            out.extend(_doc_differences(w, g, f"{path}[{i}]"))
    elif want != got:
        out.append(f"{path}：lock 里是 {want!r}，工作副本里是 {got!r}")
    return out


def _dedupe(findings: list[Finding]) -> list[Finding]:
    """两份副本各查一遍会把相同的问题报两次（两份一致时**必然**如此）。"""
    seen: set[tuple] = set()
    out: list[Finding] = []
    for f in findings:
        sig = (f.rule, f.file, f.line, f.message)
        if sig not in seen:
            seen.add(sig)
            out.append(f)
    return out


def check_source(
    source: binding.AuthorizationSource,
    claims: dict,
    ledger: dict,
    line_of,
    gaps: dict[str, Gap],
    non_forecast: dict | None = None,
) -> list[Finding]:
    """对**一份**断言表做全部语义校验（跨文件外键、口径、隔离、pending、非预测键的落段）。"""
    non_forecast = non_forecast or {}
    findings: list[Finding] = []
    seen: dict[str, str] = {}
    result = _Collector(findings)
    for para in source.paragraphs:
        for anchor in para.claims:
            if anchor not in claims:
                result.add(Finding(
                    file=ASSERTIONS_FILE, line=line_of(para.paragraph_id),
                    rule="unknown_claim", severity="block",
                    message=f"段 {para.paragraph_id} 的主张锚 [{anchor}] 不在 config/claims.json 里",
                    extra={"paragraph_id": para.paragraph_id, "claim_id": anchor},
                ))

        for a in para.assertions:
            line = line_of(a.assertion_id)
            if a.assertion_id in seen:
                result.add(Finding(
                    file=ASSERTIONS_FILE, line=line,
                    rule="duplicate_assertion_id", severity="block",
                    message=f"断言 id {a.assertion_id} 重复（已出现在段 {seen[a.assertion_id]}）："
                            f"`% @A` 靠它定位，重名就判不出归属",
                    extra={"assertion_id": a.assertion_id, "paragraph_id": para.paragraph_id},
                ))
            else:
                seen[a.assertion_id] = para.paragraph_id

            if a.claim_id not in claims:
                result.add(Finding(
                    file=ASSERTIONS_FILE, line=line,
                    rule="unknown_claim", severity="block",
                    message=f"断言 {a.assertion_id} 的 claim_id={a.claim_id!r} 不在 config/claims.json 里",
                    extra={"assertion_id": a.assertion_id, "claim_id": a.claim_id},
                ))

            if a.evidence_keys:
                bad = [
                    name for name, value in (
                        ("metric_id", a.metric_id),
                        ("experiment_id", a.experiment_id),
                    ) if value in WILDCARD
                ]
                if a.baseline_id == "*":
                    bad.append("baseline_id")
                if bad:
                    result.add(Finding(
                        file=ASSERTIONS_FILE, line=line,
                        rule="wildcard_binding", severity="block",
                        message=f"断言 {a.assertion_id} 有证据键却把 {', '.join(bad)} 写成空或通配 `*`："
                                f"有结果数字的断言，指标与对照口径不得为空或通配（设计稿 §3.2）",
                        extra={"assertion_id": a.assertion_id, "fields": bad},
                    ))

            for key in a.evidence_keys:
                entry = ledger.get(key)
                if entry is None:
                    result.add(Finding(
                        file=ASSERTIONS_FILE, line=line_of(key, a.assertion_id),
                        rule="unknown_key", severity="block",
                        message=f"断言 {a.assertion_id} 引的证据键 {key} 不在 evidence/ledger.json 里",
                        extra={"assertion_id": a.assertion_id, "key": key},
                    ))
                    continue
                nf = non_forecast.get(key)
                if nf is not None and (a.relation != OUTCOME_RELATION or para.claims):
                    why = []
                    if a.relation != OUTCOME_RELATION:
                        why.append(f"断言 {a.assertion_id} 的 relation={a.relation!r}（必须是 {OUTCOME_RELATION!r}）")
                    if para.claims:
                        why.append(f"段 {para.paragraph_id} 带主张锚 {' '.join('[' + c + ']' for c in para.claims)}")
                    result.add(Finding(
                        file=ASSERTIONS_FILE, line=line_of(key, a.assertion_id),
                        rule="non_forecast_in_claim_paragraph", severity="block",
                        message=(
                            f"{describe_non_forecast(key, nf)}，只能在无主张锚、断言 relation={OUTCOME_RELATION} "
                            f"的段里作为竞赛结果报告；这里{'，且'.join(why)}。"
                            f"把它移到单独一段（大纲里不写 [C…]），断言写 relation={OUTCOME_RELATION}"
                        ),
                        extra={"assertion_id": a.assertion_id, "paragraph_id": para.paragraph_id,
                               "key": key, "relation": a.relation, "claims": list(para.claims),
                               "experiment_id": nf["experiment_id"]},
                    ))
                status = entry.get("status", "pending")
                if status == "quarantined":
                    result.add(Finding(
                        file=ASSERTIONS_FILE, line=line_of(key, a.assertion_id),
                        rule="quarantined_key", severity="block",
                        message=f"断言 {a.assertion_id} 引了被隔离的键 {key}"
                                f"（{entry.get('quarantine_reason', '未写理由')}）：隔离的证据不得进正文",
                        extra={"assertion_id": a.assertion_id, "key": key},
                    ))
                    continue
                reason = binding.mismatch_reason(entry, a)
                if reason:
                    result.add(Finding(
                        file=ASSERTIONS_FILE, line=line_of(key, a.assertion_id),
                        rule="assertion_mismatch", severity="block",
                        message=f"{reason}（集合成员规则见计划 §7-4）",
                        extra={"assertion_id": a.assertion_id, "key": key},
                    ))
                if status == "pending":
                    gap_id = f"pending:{key}"
                    gaps.setdefault(gap_id, Gap(
                        gap_id=gap_id,
                        blocked_claims=[a.claim_id] if a.claim_id else [],
                        closing_condition=f"补齐 {key} 的核验记录（numeric 要 source + computation）"
                                          f"后重跑 build_ledger.py",
                        owner="研究团队（证据核验）",  # 切片 2 §3A-A2 统一文案
                        status="open",
                    ))

    return findings


#: W10-B：空白陈述段的两种标法（见模块说明表 `gap_statement_missing`）。
_SECTION_RE = re.compile(r"<!--\s*section\s*:\s*([^\s|>]+)\s*-->")
_PARAGRAPH_RE = re.compile(r"<!--\s*P\s*:\s*([^\s|>]+)\s*-->")
_GAP_TAG_RE = re.compile(r"^\s*(?:<!--\s*@GAP\s*-->|%\s*@GAP\b)", re.IGNORECASE)
OUTLINE_FILE = "outline/outline.md"


def gap_statement_problem(text: str) -> str | None:
    """大纲缺空白陈述段 → 说明；有、或不适用（没有引言/相关工作节）→ None。"""
    sections: list[str] = []
    current_para: str | None = None
    marked = False
    for ln in text.split("\n"):
        ms = _SECTION_RE.search(ln)
        if ms:
            sections.append(ms.group(1).lower())
            current_para = None
            continue
        mp = _PARAGRAPH_RE.search(ln)
        if mp:
            current_para = mp.group(1)
            if current_para.split(".")[-1].lower() == "gap":
                marked = True
            continue
        if current_para is not None and _GAP_TAG_RE.match(ln):
            marked = True
    relevant = [s for s in sections if "intro" in s or "related" in s]
    if not relevant or marked:
        return None
    return (f"大纲有 {'、'.join(relevant)} 节，却没有一段标成空白陈述（最接近工作做了什么、差在哪、本稿补哪一块）："
            f"把那一段的 id 写成 <x>.gap（如 <!-- P: rw.gap -->），或在段内加一行 <!-- @GAP -->")


class _Collector:
    """`check_source` 内部用：把原来写给 `GateResult` 的 `.add(...)` 收进一个列表。"""

    def __init__(self, sink: list[Finding]) -> None:
        self._sink = sink

    def add(self, finding: Finding) -> None:
        self._sink.append(finding)


def main(args: argparse.Namespace) -> GateResult:
    P = project_paths()
    outline_dir = P["outline"]
    working = binding.load_assertions_doc(outline_dir, validate_schema=False)
    claims = binding.load_claims(P["config"])
    ledger = binding.load_ledger(P["evidence"])
    try:
        non_forecast = non_forecast_keys(ledger.values(), load_non_forecast_experiments(P["config"]))
    except ValueError as exc:
        raise binding.BindingError(str(exc)) from exc
    line_of = _line_finder((outline_dir / "assertions.json").read_text(encoding="utf-8"))

    result = GateResult(target=args.target)
    gaps: dict[str, Gap] = {}
    sources = [working]

    lock_path = outline_dir / "assertions.lock.json"
    if lock_path.is_file():
        lock = binding.load_lock_doc(outline_dir, validate_schema=False)
        frozen = lock.get("sha256", "")
        if frozen != working.sha256:
            result.add(Finding(
                file=ASSERTIONS_FILE, line=0,
                rule="assertions_changed_after_freeze", severity="block",
                message=(
                    f"断言表在冻结后被改过：lock 里的摘要 {frozen[:16]}… 与当前文件字节 "
                    f"{working.sha256[:16]}… 不一致。授权源是 lock——要么把改动撤回，"
                    f"要么重新审定并跑 build_assertions.py --freeze（S3 及下游会一起 STALE）"
                ),
                extra={"lock_sha256": frozen, "assertions_sha256": working.sha256},
            ))

        # D6 裁决 5：lock **内嵌的副本**必须与工作副本逐字段一致。
        # 只比字节摘要拦不住「改 lock 内副本、摘要与工作副本都不动」——实测里这样
        # 把断言的 claim_id 改成一个不存在的主张，S3 照样 PASS，落点索引里真的出现了它。
        authorized = binding.source_from_doc(
            lock["assertions"], sha256=frozen, frozen_at=lock.get("frozen_at", ""),
            path=LOCK_FILE, what="授权源 outline/assertions.lock.json",
        )
        diffs = _doc_differences(lock["assertions"], working.doc)
        for detail in diffs[:10]:
            result.add(Finding(
                file=LOCK_FILE, line=0, rule="lock_copy_mismatch", severity="block",
                message=(
                    f"授权源里的副本与工作副本对不上 —— {detail}。"
                    f"授权只认 lock 里那一份；两份分家之后，未审定的断言就能只改 lock 溜进授权范围。"
                    f"重新审定并跑 build_assertions.py --freeze"
                ),
                extra={"detail": detail, "total": len(diffs)},
            ))
        # 语义校验对**实际授权的那一份**执行；工作副本照旧也查一遍，
        # 否则审定前改坏了什么就看不见了（两份一致时结果相同，去重即可）。
        sources.insert(0, authorized)

    findings: list[Finding] = []
    for source in sources:
        findings.extend(check_source(source, claims, ledger, line_of, gaps, non_forecast))
    for f in _dedupe(findings):
        result.add(f)

    outline_md = outline_dir / "outline.md"
    if outline_md.is_file():
        why = gap_statement_problem(outline_md.read_text(encoding="utf-8"))
        if why:
            result.add(Finding(file=OUTLINE_FILE, line=0, rule="gap_statement_missing", severity="gap",
                               message=why, extra={"gap_id": "gap_statement_missing"}))
            gaps.setdefault("gap_statement_missing", Gap(
                gap_id="gap_statement_missing", blocked_claims=[],
                closing_condition=("在相关工作（或引言）里写一段空白陈述并标成 <x>.gap / <!-- @GAP -->："
                                   "最接近的工作（知识库里有笔记的）做了什么、没做什么，本稿补哪一块；然后重跑 S3"),
                owner="驱动模型/作者（大纲）", status="open"))
    for gap in gaps.values():
        result.add_gap(gap)
    return result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="大纲/断言表闸（只读）：断言 id、主张外键、证据键、口径一致、冻结一致、非预测键只进 outcome 段",
        prog="check_outline.py",
    )
