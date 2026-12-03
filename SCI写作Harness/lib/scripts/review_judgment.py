#!/usr/bin/env python3
"""独立复核三级：S2.5 前置复核 / S5 节级复核 / S7 终审机制（设计稿 §5.3；切片 2 §3B；W5 运行期分工）。

**运行期谁来判**：`config/paper.json.roles.reviewer`，缺省 `agent` = **驱动 harness 的模型**（不指定基础模型）。
harness 自己**不调任何模型**：`--run` 只导出证据包，驱动模型在不带写作上下文的新会话（子代理）里作答，`--ingest` 回收。

  # 1) 导出待作答包（agent 后端：不起任何子进程）→ 台账/reviews/pending/<record_id>/{prompt.md, packet_manifest.json,
  #    result.schema.json, README.md}；每个待作答范围记 gap review_pending:<phase>:<范围>（review 1 / submission 2）
  uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/review_judgment.py \\
      --phase preflight --run
  uv run … review_judgment.py --phase section --run [--section experiments]
  uv run … review_judgment.py --phase final --run

  # 2) 驱动模型在新会话里读 prompt.md 作答 → 写 台账/reviews/pending/<record_id>/result.json
  # 3) 回收：校验 schema / 请求项恰好各一次 / evidence_seen 覆盖证据包 / 指纹仍等于当前（否则记 superseded），落记录
  uv run … review_judgment.py --ingest <record_id> [--result <path>] [--label <子代理标识>]

  # 闸（只读：不调用、不写任何文件；runner 在 S5 以 argv 条目调用，S2.5 由 check_research_readiness 内调）
  uv run … review_judgment.py --phase preflight --check --target review --json

| 阶段 | 一个范围 | 缺记录 | needs_fix | 调用失败（codex 后端） |
|---|---|---|---|---|
| preflight | 每个判断项（J1/J3/J8） | gap `preflight_missing:<J>` | block `preflight_needs_fix` | block `preflight_call_failed` |
| section | 每个写作单元（J1/J2/J5/J7/J9） | gap `section_review_missing:<节>` | block `section_needs_fix` | block `section_call_failed` |
| final | 四组 | block `final_coverage_incomplete` | block `final_needs_fix` | block `final_call_failed` |

待作答（导出了、还没 ingest）不改变 `--check`：仍是上表「缺记录」那一列（finding 的 message / extra 里注明待作答包在哪）。

共同：**`missing_inputs` 的判定权归控制器**（计划 §17-1）——控制器组包缺必需输入，或复核人报
`missing_inputs` 而控制器核实不了该记录的证据包完整 → error 2（`<phase>_missing_inputs`）；证据包已核实完整时
复核人报的 `missing_inputs`（项级或顶层）改记研究缺口，与复核人报 `insufficient_research_evidence` 一样 →
gap `<phase>_insufficient_research:<范围>`。规则全表见 `lib/review_core/judgment.py`。

`--run` 只对「没有有效记录」或「只有 call_failed」的范围导出（或 codex 后端起调用）；同一份输入上已有 needs_fix /
insufficient_evidence 的**拒绝重抽**（`review_rerun_refused` warn）——改输入（或收缩主张）再跑。
`roles.reviewer = "codex"`（或 `--reviewer codex`）：显式选择历史的 Codex 后端（`codex exec`，花钱；预算见 codex_budget）。
记录状态（valid/invalidated）的落盘只由 runner 做。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.protocol import GateResult, run_gate_main  # noqa: E402
from review_core import judgment  # noqa: E402


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--phase", default=None, choices=list(judgment.PHASES),
                        help="preflight（S2.5）/ section（S5）/ final（S7 终审机制）；--ingest 时可省（由 record_id 定）")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", action="store_true",
                      help="对缺有效记录的范围起复核：缺省（agent）只导出待作答证据包，不调任何模型")
    mode.add_argument("--check", action="store_true", help="闸模式：只读地判定当前记录是否覆盖、是否通过")
    mode.add_argument("--ingest", metavar="RECORD_ID", default=None,
                      help="回收驱动模型的作答（台账/reviews/pending/<RECORD_ID>/result.json），校验后落记录")
    parser.add_argument("--section", default=None,
                        help="只配合 --run --phase section：只复核这一个写作单元（--check 一律遍历全部）")
    parser.add_argument("--result", default=None, help="配合 --ingest：作答文件（缺省 pending 目录里的 result.json）")
    parser.add_argument("--label", default=None, help="配合 --ingest：复核方的自由标识（如子代理名；不要求写模型名）")
    parser.add_argument("--reviewer", default=None, choices=list(judgment.REVIEWERS),
                        help="配合 --run：显式指定后端（缺省读 config/paper.json.roles.reviewer，再缺省 agent）")
    parser.add_argument("--timeout", type=int, default=900, help="codex 后端每次 codex exec 的超时秒数（缺省 900）")


def main(args: argparse.Namespace) -> GateResult:
    root = paths.data_root()
    if args.ingest:
        if args.section or args.reviewer:
            raise ValueError("--ingest 不接 --section / --reviewer（范围与阶段由 record_id 定）")
        parsed = judgment._verdict.parse_record_id(args.ingest)
        if args.phase and parsed and parsed[0] != args.phase:
            raise ValueError(f"--phase {args.phase} 与 record_id 的阶段 {parsed[0]} 不一致")
        return judgment.ingest(args.ingest, root=root, target=args.target,
                               result_path=Path(args.result) if args.result else None, label=args.label)
    if args.phase is None:
        raise ValueError("--run / --check 必须给 --phase")
    if args.result or args.label:
        raise ValueError("--result / --label 只配合 --ingest")
    if args.section and not (args.run and args.phase == "section"):
        raise ValueError("--section 只用于 --run --phase section（--check 遍历全部应审写作单元）")
    if args.check:
        return judgment.check(args.phase, root=root, target=args.target)
    return judgment.run(args.phase, root=root, target=args.target, section=args.section, timeout=args.timeout,
                        reviewer=args.reviewer)


if __name__ == "__main__":
    run_gate_main(
        main,
        description="独立复核：--run 导出待作答证据包（缺省 agent 后端，不调模型）；--ingest 回收作答落记录；--check 只读判定（闸）",
        prog="review_judgment.py",
        add_arguments=_add_arguments,
    )
