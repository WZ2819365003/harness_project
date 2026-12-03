#!/usr/bin/env python3
"""build_ledger.py —— 从 `evidence/ledger_spec.json` 算出 `evidence/ledger.json`（计划 §3.4）。

做三件事：

1. 读 spec（过 `ledger_spec.schema.json`），按 `derived_from` 拓扑排序（循环依赖 → 报错退 2）。
2. 逐条补 `source.sha256` / `source.original_repr`，算 `exact_value`（未量化）与
   `raw_value`（按 `precision` `ROUND_HALF_EVEN` 量化）；派生条目**一律读上游 `exact_value`**。
3. 自动写 `computation` 核验记录（`who: build_ledger`），派生条目从上游继承 `source`；
   状态按 `quarantined > pending > verified` 传播（派生不洗上游）。

   **继承记录只有这里写得出来**（D8 裁决 1）：`inherited_from` = 本条目的**实际依赖键**
   （`derived_from` ∪ expression 引用）里拥有**有效 source 记录**的上游，全部上游都有才写。
   `ledger_spec.json` 里写 `inherited_from` 一律无效，由 `check_ledger` 记
   `spec_ledger_mismatch`；台账里的继承记录与重推不符 → `invalid_verification_record`。

**本脚本不是闸**：`value_kind` 与 `fn` 不匹配这类判断题照样落盘，留给 `check_ledger.py` 判
（构建器兼判官 = 看不到判词）。只在**算不出来**时报错退 2。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/build_ledger.py [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.paths import project_paths  # noqa: E402
from core.protocol import GateResult, run_gate_main  # noqa: E402
from evidence_kit import ledger as L  # noqa: E402


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只算不写：核对台账能不能生成，不碰 evidence/ledger.json。",
    )


def main(args: argparse.Namespace) -> GateResult:
    paths = project_paths()
    evidence = paths["evidence"]
    spec_path = evidence / "ledger_spec.json"
    if not spec_path.is_file():
        raise L.LedgerError(
            f"没有证据台账声明：{spec_path}\n"
            f"  先写 evidence/ledger_spec.json（schema: assets/schemas/ledger_spec.schema.json）"
        )
    spec_bytes = spec_path.read_bytes()
    try:
        spec_doc = json.loads(spec_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise L.LedgerError(f"{spec_path} 不是合法 JSON：{exc}") from exc

    built = L.build_ledger(spec_doc, evidence, spec_bytes=spec_bytes)
    L.validate_against_schema(built.doc, "ledger.schema.json", what="evidence/ledger.json")

    if not args.dry_run:
        out = evidence / "ledger.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(built.doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        if not args.json:
            print(f"写出 {out}（{len(built.doc['entries'])} 条）")
            for entry in built.doc["entries"]:
                value = entry.get("raw_value", "—")
                print(f"  {entry['status']:<11} {entry['key']:<32} {value}")

    for note in built.notes:
        print(f"⚠ 留给 check_ledger 判的问题：{note}", file=sys.stderr)

    return GateResult(target=args.target)


if __name__ == "__main__":
    run_gate_main(
        main,
        description="从 evidence/ledger_spec.json 生成 evidence/ledger.json（证据台账）",
        prog="build_ledger.py",
        add_arguments=_add_arguments,
    )
