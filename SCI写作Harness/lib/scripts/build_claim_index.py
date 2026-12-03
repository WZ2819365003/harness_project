#!/usr/bin/env python3
"""build_claim_index.py —— 主张落点索引（计划 §8「D3 补充交付」）。

扫 `paper/sections/*.tex` 的 `% @P <paragraph_id>`，经**授权源**
`outline/assertions.lock.json` 里该段的断言映到 `claim_id`，写：

```json
{"C_syn": [{"section": "experiments", "paragraph_id": "exp.p1",
            "file": "paper/sections/experiments.tex", "line": 3}]}
```

落到 `build/claim_locations.json`。它是**可重建索引**（`阶段表.json` 的
`rebuildable_indexes`）：重生成它不会让任何阶段 STALE，所以贡献贯通检查可以随时重算落点，
不必担心把刚 PASS 的阶段冲掉。

`% @P` 不在授权源里的段**跳过**（那是 `check_numbers.py` 的 `unknown_paragraph` 该报的事，
索引器不重复报，也不假装那段有主张）。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/build_claim_index.py [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.paths import project_paths  # noqa: E402
from core.protocol import GateResult, run_gate_main  # noqa: E402
from tex_kit import binding  # noqa: E402
from tex_kit.parse import iter_tex_files, parse_tex_file  # noqa: E402


def build_index(sections_dir: Path, root: Path, source: binding.AuthorizationSource
                ) -> tuple[dict[str, list[dict]], list[str]]:
    """返回 `({claim_id: [落点…]}, 跳过的段 id)`。落点按 (file, line) 排序。"""
    index: dict[str, list[dict]] = {}
    skipped: list[str] = []
    for path in iter_tex_files(sections_dir):
        rel = path.relative_to(root).as_posix()
        parsed = parse_tex_file(path, file=rel)
        for para in parsed.paragraphs:
            if para.paragraph_id is None:
                continue
            authp = source.paragraph(para.paragraph_id)
            if authp is None:
                skipped.append(para.paragraph_id)
                continue
            claim_ids: list[str] = []
            for a in authp.assertions:
                if a.claim_id and a.claim_id not in claim_ids:
                    claim_ids.append(a.claim_id)
            for cid in claim_ids:
                index.setdefault(cid, []).append({
                    "section": authp.section,
                    "paragraph_id": para.paragraph_id,
                    "file": rel,
                    "line": para.line,
                })
    for cid in index:
        index[cid].sort(key=lambda loc: (loc["file"], loc["line"]))
    return {cid: index[cid] for cid in sorted(index)}, skipped


def main(args: argparse.Namespace) -> GateResult:
    P = project_paths()
    source = binding.load_authorization_source(P["outline"])
    index, skipped = build_index(P["sections"], P["root"], source)

    out = P["build"] / "claim_locations.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if not args.json:
        total = sum(len(v) for v in index.values())
        print(f"写出 {out.relative_to(P['root']).as_posix()}：{len(index)} 条主张 / {total} 个落点")
        if skipped:
            print(f"  跳过不在授权源里的段：{', '.join(sorted(set(skipped)))}"
                  f"（这由 check_numbers.py 报 unknown_paragraph）")
    return GateResult(target=args.target)


if __name__ == "__main__":
    run_gate_main(
        main,
        description="扫 paper/sections/*.tex 的 % @P，写主张落点索引 build/claim_locations.json",
        prog="build_claim_index.py",
    )
