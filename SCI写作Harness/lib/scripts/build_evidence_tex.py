#!/usr/bin/env python3
"""build_evidence_tex.py —— 从 `evidence/ledger.json` 生成 `paper/evidence.tex`（计划 §3.5 + §7-1）。

宏语法（计划 §7-1 定稿）：**可选参数直接是视图名**，无参 = `default` = `allowed_views[0]`：

```tex
\\EV{syn.mape.baseline}            % default 视图
\\EV[percent_1]{syn.mape.baseline} % 8.8\\%
\\EVd{t1.city_monthly.delta}       % delta 视图：+0.392~分
```

每个键生成 `default` + 每个 `allowed_views` + （有 `baseline_id` 时）`delta`。
一律从 `exact_value` 再量化（先算后舍），`ROUND_HALF_EVEN`。

两条状态规矩：

- `quarantined` 条目**不生成任何宏** —— 正文引用它就是 LaTeX 编译错，这是最后一道防线。
- `pending` 条目照常生成宏，但在文件顶部注释里逐条列出 —— 能写进审阅稿，不能进投稿包。

**渲染规则本身在 `lib/evidence_kit/tex.py`**（D6 裁决 4）：`check_ledger.py` 要用同一份
规则算出「应该是什么」再与盘上的逐宏比对，两边各写一份就会出现「生成器认、检查器不认」
的等价写法（`\\EVd{k}` vs `\\EV[delta]{k}` 就栽在这上面）。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/build_evidence_tex.py [--json]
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
from evidence_kit.tex import PREAMBLE, entry_views, render_tex  # noqa: E402,F401


def main(args: argparse.Namespace) -> GateResult:
    paths = project_paths()
    ledger_path = paths["evidence"] / "ledger.json"
    if not ledger_path.is_file():
        raise L.LedgerError(
            f"没有证据台账：{ledger_path}\n  先跑 lib/scripts/build_ledger.py"
        )
    try:
        ledger_doc = json.loads(ledger_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise L.LedgerError(f"{ledger_path} 不是合法 JSON：{exc}") from exc

    text, buckets = render_tex(ledger_doc)
    out = paths["paper"] / "evidence.tex"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")

    if not args.json:
        print(f"写出 {out}")
        print(
            f"  verified {len(buckets['verified'])} 条 / "
            f"pending {len(buckets['pending'])} 条（已在文件顶部列出） / "
            f"quarantined {len(buckets['quarantined'])} 条（不生成宏）"
        )
    return GateResult(target=args.target)


if __name__ == "__main__":
    run_gate_main(
        main,
        description="从 evidence/ledger.json 生成 paper/evidence.tex（证据宏）",
        prog="build_evidence_tex.py",
    )
