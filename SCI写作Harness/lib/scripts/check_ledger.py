#!/usr/bin/env python3
"""check_ledger.py —— 证据台账的**只读**三层核验（计划 §3.4，规则名见 §7 定稿表）。

| 层 | 查什么 | rule |
|---|---|---|
| 来源层 | 文件在不在、sha 一致、selector 唯一命中、`original_repr` 逐字符 | `source_missing` `source_sha_mismatch` `selector_no_match` `selector_ambiguous` `original_repr_mismatch` |
| 计算层 | 用**上游 `exact_value`** 重算并按 `precision` 量化比较；`value_kind` 与 `fn` 匹配 | `computation_mismatch` `value_kind_mismatch` |
| 表达层 | `allowed_views` × `value_kind` 相容、有 `baseline_id` 必须有 `better`、传播状态正确 | `view_not_allowed` `missing_better` `status_propagation_error` |

D6 修复轮补的四条（裁决 2/3/4/6/7/10）：

| 查什么 | rule |
|---|---|
| 产物结构：过 `ledger.schema.json`，numeric 必有 `exact_value`/`raw_value` | `ledger_schema_invalid`(block) |
| 声明真源：逐字段比对 spec 与 ledger（台账是产物，声明在 spec） | `spec_ledger_mismatch`(block) |
| 依赖表：`expression` 实际引用的键 == `derived_from` | `dependency_mismatch`(block) |
| 来源目录：`source.path` / `expression.args.file` 必须在 `evidence/data/` 内 | `source_outside_data_dir`(block) |
| 核验记录：scope 与 kind 相容；人工记录必须带 `material_sha256` 且对得上已登记材料（D7 裁决 3） | `invalid_verification_record`(block) |
| 宏文件：`paper/evidence.tex` 存在则与预期渲染**整文件逐行**比对，只豁免 `% 生成时间：` 一行（D7 裁决 1） | `evidence_tex_mismatch`(block) |

D7 裁决 2 另补一层：核验记录集合与状态**从 spec 重推**再与台账比（`derive_verification()`
是构建侧与核验侧共用的那一份），拿台账自带的核验记录当输入等于让待核验的台账自证晋级
→ 多出/缺少/改动一律 `spec_ledger_mismatch`(block)，状态对不上是 `status_propagation_error`(block)。

D8 裁决 1 再补一条：**继承来源记录只由 `build_ledger` 生成**。spec 的
`verification_records` 里出现 `inherited_from` → `spec_ledger_mismatch`(block)（声明里
写不出继承）；台账里的继承记录不是 `who: build_ledger` 的 `source`、或 `inherited_from`
≠ 从 spec 重推的那份上游表（指向不存在的键、无有效 source 的上游、或不相干的键）
→ `invalid_verification_record`(block)。

W6 再补一条（与 `check_research_readiness` 同一判定，S1 就拦，不等到 S2.5）：

| 查什么 | rule |
|---|---|
| `config/claims.json` 的 `supporting_evidence` 指向非预测证据键（其 `experiment_id` / `baseline_id` 是 `config/experiments.json` 里 `record_kind=non_forecast_outcome` 的实验，或经 `derived_from` 传递） | `claim_uses_non_forecast`(block) |

主张表或实验登记表不在 → 这一条不查（它们分别归 S0 的 `check_scoping` 与本阶段的 `experiments_missing`）；
在但不是合法 JSON → `execution_status=error`。

`evidence/ledger.json` 缺失、键集与 spec 不一致、或按另一份 spec 生成 → `ledger_out_of_date`。
`evidence/ledger_spec.json` 缺失或不过 schema → `execution_status=error`（两目标都 2）。

**这个闸一个字节都不写。** 要更新台账请跑 `build_ledger.py`。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/check_ledger.py \
        --target review|submission [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.paths import project_paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from evidence_kit import ledger as L  # noqa: E402
from scripts.check_experiment_protocol import (  # noqa: E402
    describe_non_forecast,
    load_non_forecast_experiments,
    non_forecast_keys,
)


def claims_on_non_forecast(config_dir: Path, ledger_doc: dict | None) -> list[Finding]:
    """W6：主张引了非预测证据键 → `claim_uses_non_forecast`（block）。与 S2.5 同一判定。"""
    claims_f = config_dir / "claims.json"
    if ledger_doc is None or not claims_f.is_file():
        return []
    try:
        claims_doc = json.loads(claims_f.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise L.LedgerError(f"{claims_f} 不是合法 JSON：{exc}") from exc
    entries = [e for e in ledger_doc.get("entries", []) if isinstance(e, dict)]
    non_forecast = non_forecast_keys(entries, load_non_forecast_experiments(config_dir))
    out: list[Finding] = []
    if not non_forecast:
        return out
    for claim in claims_doc.get("claims", []) if isinstance(claims_doc, dict) else []:
        if not isinstance(claim, dict):
            continue
        cid = claim.get("claim_id", "?")
        for key in claim.get("supporting_evidence") or []:
            nf = non_forecast.get(key)
            if nf is None:
                continue
            out.append(Finding(
                file="config/claims.json", line=0, rule="claim_uses_non_forecast", severity="block",
                message=(
                    f"主张 {cid} 的证据键 {key} 是非预测证据：{describe_non_forecast(key, nf)}。"
                    f"竞赛结果这类读数只能报告，不得支撑任何主张（S2.5 的 check_research_readiness 同样阻断）"
                ),
                extra={"claim_id": cid, "key": key, "experiment_id": nf["experiment_id"],
                       "field": nf["field"], "via": nf["via"]},
            ))
    return out


def main(args: argparse.Namespace) -> GateResult:
    paths = project_paths()
    evidence = paths["evidence"]
    spec_path = evidence / "ledger_spec.json"
    if not spec_path.is_file():
        raise L.LedgerError(
            f"没有证据台账声明：{spec_path}\n"
            f"  没有声明就没有可核验的东西——这不是「没问题」，是没查（用例 13-2）"
        )
    spec_bytes = spec_path.read_bytes()
    try:
        spec_doc = json.loads(spec_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise L.LedgerError(f"{spec_path} 不是合法 JSON：{exc}") from exc
    L.validate_against_schema(spec_doc, "ledger_spec.schema.json", what=str(spec_path))

    ledger_path = evidence / "ledger.json"
    ledger_doc = None
    if ledger_path.is_file():
        try:
            ledger_doc = json.loads(ledger_path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise L.LedgerError(f"{ledger_path} 不是合法 JSON：{exc}") from exc

    findings = L.verify_ledger(
        spec_doc,
        ledger_doc,
        evidence,
        spec_bytes=spec_bytes,
        ledger_path="evidence/ledger.json",
        spec_path="evidence/ledger_spec.json",
        evidence_tex=paths["paper"] / "evidence.tex",
        evidence_tex_path="paper/evidence.tex",
    )
    findings = [*findings, *claims_on_non_forecast(paths["config"], ledger_doc)]
    return GateResult(target=args.target, findings=findings)


if __name__ == "__main__":
    run_gate_main(
        main,
        description="证据台账三层核验（只读）：来源层 → 计算层 → 表达层",
        prog="check_ledger.py",
    )
