#!/usr/bin/env python3
"""S2.5 研究准入闸（MVP 最小版，计划 §3.8）：主张站不站得住，在**一字正文未写**之前判。

输入 `config/claims.json` + `evidence/ledger.json`（都必需；缺一 → `error` → 2）；`config/experiments.json`
（W6：判哪些键是非预测证据；缺 → 按没有非预测记录算，登记表在不在归 S1 的 `experiments_missing`；
不是合法 JSON → error 2）。**只读。**

| rule | severity | 判什么 |
|---|---|---|
| `claim_without_evidence` | block | 主张的 `supporting_evidence` 是空的 |
| `dangling_evidence_key`  | block | 证据键不在台账里（完整性错误，**两目标都 2**） |
| `quarantined_evidence`   | block | 证据键是隔离条目 |
| `claims_changed_after_freeze` | block | `config/claims.lock.json` 在，但与当前 `claims.json` 的字节摘要不一致 |
| `claim_uses_non_forecast` | block | 证据键挂在非预测记录上（`config/experiments.json` 里 `record_kind=non_forecast_outcome` 的实验是该键的 `experiment_id` / `baseline_id`，或经 `derived_from` 传递；W6）：竞赛结果这类读数不是起点上的预测，不得支撑任何主张 |
| `pending_evidence`       | gap（`pending:<key>`）    | 证据键已登记但只到 `pending`：review 1 / submission 2 |
| `scope_incomplete`       | gap（`scope:<主张>:<键>`）| 键的**有效**核验记录的范围 ⊉ 主张的 `required_verification_scopes`（owner 按缺的 scope 定：缺 `generalization` → `研究团队（补泛化评估）`，缺其余 → `研究团队（证据核验）`；切片 2 §8-8） |
| `not_implemented:journal_scope` / `:baseline_fairness` | gap（固定两条） | 未实施的必要检查（owner `未实施（切片 3）`） |
| `preflight_*`（来自 `review_judgment --phase preflight --check`） | 见下 | J1/J3/J8 的 Codex 前置复核：无有效记录 → gap `preflight_missing:<J>`；needs_fix → block `preflight_needs_fix`；调用失败 → block `preflight_call_failed`；复核人判研究证据不足（含证据包已由控制器核实完整时复核人报的 `missing_inputs`，§17-1）→ gap `preflight_insufficient_research:<J>`；控制器发现缺 preflight 输入 → error `preflight_missing_inputs` |

「有效核验记录」的判定与 `check_ledger` 共用 `evidence_kit.ledger.valid_verification_records()`
（D6 裁决 10）：一条记录在一个闸里无效、在另一个闸里被算进覆盖，等于没有判定。

**那两条固定缺口是「待核」标记，不是 bug。** 期刊范围、对照公平是设计稿 §四 列给 S2.5 的必要检查，
尚未实现；不把它们记成缺口，`publication_eligible` 就会在「从没被检查过」的情况下变成 true——
未执行的必要检查不能被其他通过记录覆盖（设计稿 §1.1）。第三项 preflight 复核由切片 2（2B）接入：
本闸**进程内**调用 `review_core.judgment.check("preflight")`（与 `review_judgment.py --phase preflight
--check` 同一个函数，不起子进程），结果原样并入。

用法：
  uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/check_research_readiness.py --target review
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.protocol import Finding, Gap, GateResult, run_gate_main  # noqa: E402
from evidence_kit import ledger as L  # noqa: E402
from review_core import judgment as review_judgment  # noqa: E402
from scripts.check_experiment_protocol import (  # noqa: E402
    describe_non_forecast,
    load_non_forecast_experiments,
    non_forecast_keys,
)

#: 缺口 `owner` 统一文案（切片 2 §3A-A2；`check_outline` / `check_numbers` 同一口径）。
OWNER_PENDING = "研究团队（证据核验）"
OWNER_SCOPE = "研究团队（补泛化评估）"


def owner_not_implemented(slice_no: int) -> str:
    return f"未实施（切片 {slice_no}）"


#: 尚未实施、但 S2.5 必需的检查（设计稿 §四 S2.5 行）。gap_id 即 rule 名；第三项是预计落地的切片。
#: 期刊范围与对照公平不在切片 2 计划内，记切片 3。preflight 复核已由 2B 接入（见 `main` 末尾），
#: 不再是固定缺口。
NOT_IMPLEMENTED_GAPS = (
    ("not_implemented:journal_scope",
     "实现期刊范围判定（需要 S2 文献与定位的产物），或由 fable 出具书面范围裁决",
     owner_not_implemented(3)),
    ("not_implemented:baseline_fairness",
     "实现对照公平检查（同数据、同信息集、同指标口径），或由 fable 逐条裁决基线可比性",
     owner_not_implemented(3)),
)


def scope_owner(lacking: list[str]) -> str:
    """scope 缺口的责任方按**缺的 scope** 定（切片 2 §8-8）：缺 `generalization` → 补泛化评估；
    缺其余（`source` / `computation` / …）→ 证据核验；两类都缺 → 两个都写。"""
    owners = []
    if any(s != "generalization" for s in lacking):
        owners.append(OWNER_PENDING)
    if "generalization" in lacking:
        owners.append(OWNER_SCOPE)
    return "；".join(owners) or OWNER_PENDING


def read_json(p: Path, what: str):
    if not p.exists():
        raise FileNotFoundError(f"{what} 不存在：{p}（S2.5 的必需输入；先跑完 S0 与 S1）")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{what} 不是合法 JSON：{p}（{exc}）") from exc


def main(args: argparse.Namespace) -> GateResult:
    P = paths.project_paths()
    result = GateResult(target=args.target)

    claims_f = P["config"] / "claims.json"
    ledger_f = P["evidence"] / "ledger.json"
    claims_doc = read_json(claims_f, "config/claims.json")
    ledger_doc = read_json(ledger_f, "evidence/ledger.json")

    # —— 冻结校验（与 runner 的 STALE 双保险，用例 18）——
    lock_f = P["config"] / "claims.lock.json"
    if lock_f.exists():
        lock = read_json(lock_f, "config/claims.lock.json")
        actual = hashlib.sha256(claims_f.read_bytes()).hexdigest()
        if lock.get("sha256") != actual:
            result.add(Finding(
                file="config/claims.json", line=0, rule="claims_changed_after_freeze", severity="block",
                message=(
                    f"主张表在 S2.5 冻结后被改过：lock 记 {str(lock.get('sha256'))[:12]}…，"
                    f"当前 {actual[:12]}…。改主张必须**重新准入**（设计稿 §1.1），"
                    f"不是改完接着往下写"
                ),
                extra={"locked_sha256": lock.get("sha256"), "actual_sha256": actual,
                       "frozen_at": lock.get("frozen_at")},
            ))

    entries = {e["key"]: e for e in ledger_doc.get("entries", []) if isinstance(e, dict) and "key" in e}
    gaps: dict[str, Gap] = {}
    # W6：挂在非预测记录（竞赛结果等）上的键——与 check_ledger / check_outline / check_numbers 同一个判定。
    non_forecast = non_forecast_keys(entries.values(), load_non_forecast_experiments(P["config"]))

    # 已登记材料的摘要集合（D6 裁决 10）：核验记录的 `material_sha256` 必须对得上其中之一。
    # 本闸只读 `ledger.json`，材料文件本身与台账的一致性由 `check_ledger` 的来源层负责——
    # 这里要防的是**另一种**假绿：`check_ledger` 已经判无效的记录，被这个闸当成覆盖算进去。
    known_materials = {
        (e.get("source") or {}).get("sha256")
        for e in entries.values()
        if (e.get("source") or {}).get("sha256")
    }

    # 每条目**允许**出现的继承来源表（D8 裁决 1）：与 `build_ledger` / `check_ledger`
    # 同一条规则推。少了它，一条手写进台账、签着 `who: build_ledger`、指向某个不相干
    # 键的「继承」记录就能在这里点亮 source 范围——而 `check_ledger` 判它无效。
    inheritable = L.inheritable_upstream(list(entries.values()), material_shas=known_materials)

    def add_gap(gap_id: str, claim_id: str, closing: str, owner: str) -> None:
        g = gaps.get(gap_id)
        if g is None:
            gaps[gap_id] = Gap(gap_id=gap_id, blocked_claims=[claim_id] if claim_id else [],
                               closing_condition=closing, owner=owner, status="open")
        elif claim_id and claim_id not in g.blocked_claims:
            g.blocked_claims.append(claim_id)

    for claim in claims_doc.get("claims", []):
        cid = claim.get("claim_id", "?")
        keys = claim.get("supporting_evidence") or []
        if not keys:
            result.add(Finding(
                file="config/claims.json", line=0, rule="claim_without_evidence", severity="block",
                message=f"主张 {cid} 没有任何支撑证据；S2.5 起每条主张至少要有 1 条证据键",
                extra={"claim_id": cid},
            ))
            continue

        required = set(claim.get("required_verification_scopes") or [])
        for key in keys:
            entry = entries.get(key)
            if entry is None:
                result.add(Finding(
                    file="config/claims.json", line=0, rule="dangling_evidence_key", severity="block",
                    message=(
                        f"主张 {cid} 引用的证据键 {key} 不在 evidence/ledger.json 里（悬空引用 = 完整性错误，两目标都阻断）"
                    ),
                    extra={"claim_id": cid, "key": key},
                ))
                continue

            nf = non_forecast.get(key)
            if nf is not None:
                result.add(Finding(
                    file="config/claims.json", line=0, rule="claim_uses_non_forecast", severity="block",
                    message=(
                        f"主张 {cid} 的证据键 {key} 是非预测证据：{describe_non_forecast(key, nf)}。"
                        f"用了预测起点之后信息的读数（竞赛结果）只能作为结果报告，不得支撑任何主张——"
                        f"换成起点上的预测记录的键，或收缩主张"
                    ),
                    extra={"claim_id": cid, "key": key, "experiment_id": nf["experiment_id"],
                           "field": nf["field"], "via": nf["via"]},
                ))

            status = entry.get("status", "pending")
            if status == "quarantined":
                result.add(Finding(
                    file="evidence/ledger.json", line=0, rule="quarantined_evidence", severity="block",
                    message=(
                        f"主张 {cid} 的证据键 {key} 是隔离条目"
                        f"（{entry.get('quarantine_reason', '未写隔离理由')}）；"
                        f"隔离条目不得支撑任何主张——要么解除隔离，要么收缩主张"
                    ),
                    extra={"claim_id": cid, "key": key, "quarantine_reason": entry.get("quarantine_reason")},
                ))
                continue
            if status == "pending":
                result.add(Finding(
                    file="evidence/ledger.json", line=0, rule="pending_evidence", severity="gap",
                    message=f"主张 {cid} 的证据键 {key} 只到 pending（核验未齐备）",
                    extra={"claim_id": cid, "key": key},
                ))
                add_gap(
                    f"pending:{key}", cid,
                    f"补齐 {key} 的核验记录使其晋级 verified（或改用已核验的证据键），重跑 S1 与 S2.5",
                    OWNER_PENDING,
                )

            # **只按有效记录算覆盖**（D6 裁决 10）。直接收 scope 字符串的话，
            # 一条 `material_sha256` 写 64 个零的 generalization 记录就能把
            # 「未见数据性能」这一范围点亮——而 check_ledger 早就判它无效了。
            valid = L.valid_verification_records(
                entry, material_shas=known_materials, inherited_from=inheritable.get(key)
            )
            have = {r.get("scope") for r in valid}
            lack = sorted(required - have)
            if lack:
                result.add(Finding(
                    file="config/claims.json", line=0, rule="scope_incomplete", severity="gap",
                    message=(
                        f"主张 {cid} 要求核验范围 {sorted(required)}，证据键 {key} 的**有效**记录只有 "
                        f"{sorted(have)}，缺 {lack}（无效记录不计入覆盖）"
                    ),
                    extra={"claim_id": cid, "key": key, "missing_scopes": lack},
                ))
                add_gap(
                    f"scope:{cid}:{key}", cid,
                    f"为 {key} 补 {', '.join(lack)} 核验记录，或把主张 {cid} 的措辞收缩到已观察样本",
                    scope_owner(lack),
                )

    for gap_id, closing, owner in NOT_IMPLEMENTED_GAPS:
        result.add(Finding(
            file="lib/scripts/check_research_readiness.py", line=0, rule=gap_id, severity="gap",
            message=f"S2.5 的必要检查「{gap_id.split(':', 1)[1]}」本切片未实施，按待核记缺口（设计稿 §1.1：未执行的必要检查不能被其他通过记录覆盖）",
            extra={"mvp": True},
        ))
        gaps[gap_id] = Gap(gap_id=gap_id, blocked_claims=[], closing_condition=closing,
                           owner=owner, status="open")

    # —— preflight 复核（2B）：与 `review_judgment --phase preflight --check` 同一个只读函数 ——
    pre = review_judgment.check("preflight", root=P["root"], target=args.target)
    if pre.execution_status == "error":
        result.execution_status = "error"
    for f in pre.findings:
        result.add(f)
    for g in pre.gaps:
        gaps.setdefault(g.gap_id, g)

    for g in gaps.values():
        result.add_gap(g)
    return result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="S2.5 研究准入闸（最小版）：主张 ↔ 证据的完整性、状态与核验范围（只读）",
        prog="check_research_readiness.py",
    )
