#!/usr/bin/env python3
"""证据缺口清单生成器：`台账/gaps.<T>.json` → `输出/证据缺口清单.<T>.md`（切片 2 §3A-A2 / §6A-6）。

runner 在 S2.5 及之后每次 `run` 后自动写一份（`core.gap_report.write_report`）；这里是手跑入口。

  uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/build_gap_report.py --target review

规则（详见 `lib/core/gap_report.py`）：按 `gap_id` 去重分组、列出现阶段、闭合条件与责任取最早阶段；
`upstream_gap:<S>` 展开为 S 的源缺口并合并「出现阶段」；未重验（STALE/PENDING）阶段在报告头标出；
`not_implemented:*` 单独一段。**清单不是放行真源。**
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import gap_report, paths  # noqa: E402
from core.protocol import GateResult, run_gate_main  # noqa: E402


def main(args: argparse.Namespace) -> GateResult:
    root = paths.data_root()
    out = gap_report.write_report(root, args.target)
    if not args.json:
        try:
            shown = out.relative_to(root).as_posix()
        except ValueError:
            shown = str(out)
        print(f"写出 {shown}")
    return GateResult(target=args.target)


if __name__ == "__main__":
    run_gate_main(
        main,
        description="证据缺口清单：台账/gaps.<T>.json → 输出/证据缺口清单.<T>.md（不是放行真源）",
        prog="build_gap_report.py",
    )
