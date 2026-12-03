#!/usr/bin/env python3
"""build_citation_candidates.py —— 正文候选论断清单（切片 2 §7H-19：J9 输入去循环）。

扫 `paper/sections/*.tex`，找出**需要有人对照原文核一遍**的句子：

- 含 `\\cite` 且含比较性词（`outperform|superior|unlike|lacks|fails|cannot|first|only|novel|
  better than|worse than`，允许屈折变化；命令名与 `\\cite` 参数不参与匹配）；或
- 带 `[bib:key …]` 标记（句内，或写在句末同一行的注释里：`… \\cite{k}. % [bib:k p.3 §2]`）。

写 `台账/citation_candidates.json`：

```json
{"version": 1, "generator": "build_citation_candidates.py", "lexicon_version": "2e.1",
 "lexicon": [...], "candidates": [
   {"section": "related_work", "file": "paper/sections/related_work.tex", "line": 6,
    "claim_digest": "<sha256(规范化句子)>", "text": "…", "cite_keys": ["ke2017"],
    "marked": false, "bib_markers": [], "comparative_terms": ["unlike"]}]}
```

**只有内容，没有状态**：不含缺口状态、J9 结论、时间戳——它是 J9 section 复核的输入
（`审查判断项.json` J9 `required_inputs_by_phase.section` 的 `citation_candidates`），
若掺进 `check_citations` 的闸结果，J9 一通过就会改变自己的输入、把自己判失效（第 4 轮阻断）。
同一份正文重跑，输出逐字节相同。

S5 写作后、J9 复核前由 runner 调（接线在 2F），也可手跑。`check_citations.py` 在内存里用
同一函数（`tex_kit.bib.extract_candidates`）重算，不信任本文件是否最新。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/build_citation_candidates.py
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import store  # noqa: E402
from core.paths import project_paths  # noqa: E402
from core.protocol import GateResult, run_gate_main  # noqa: E402
from tex_kit import bib as B  # noqa: E402
from tex_kit.parse import iter_tex_files  # noqa: E402

OUTPUT_NAME = "citation_candidates.json"


def collect(root: Path, sections_dir: Path) -> list[B.Candidate]:
    """全部 `.tex` 的候选论断，按 (文件, 行) 排序。"""
    out: list[B.Candidate] = []
    for path in iter_tex_files(sections_dir):
        rel = path.resolve().relative_to(root.resolve()).as_posix()
        out.extend(B.extract_candidates(path.read_text(encoding="utf-8"), file=rel, section=path.stem))
    out.sort(key=lambda c: (c.file, c.line, c.claim_digest))
    return out


def build_doc(candidates: list[B.Candidate]) -> dict[str, Any]:
    return {
        "version": 1,
        "generator": "build_citation_candidates.py",
        "lexicon_version": B.LEXICON_VERSION,
        "lexicon": list(B.COMPARATIVE_TERMS),
        "candidates": [c.to_json() for c in candidates],
    }


def output_path(ledger_dir: Path) -> Path:
    return ledger_dir / OUTPUT_NAME


def main(args: argparse.Namespace) -> GateResult:
    P = project_paths()
    cands = collect(P["root"], P["sections"])
    doc = build_doc(cands)
    out = output_path(P["ledger_dir"])
    new_text = store.dump_json(doc)
    if not (out.is_file() and out.read_text(encoding="utf-8") == new_text):
        store.atomic_write_text(out, new_text)
    if not args.json:
        marked = sum(1 for c in cands if c.marked)
        print(f"写出 {out}（候选 {len(cands)} 条：带 [bib:] 标记 {marked}，未标记比较句 {len(cands) - marked}）")
    return GateResult(target=args.target)


if __name__ == "__main__":
    run_gate_main(
        main,
        description="扫正文生成候选论断清单 台账/citation_candidates.json（J9 section 复核输入；不含任何状态）",
        prog="build_citation_candidates.py",
    )
