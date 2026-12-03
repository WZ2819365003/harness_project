#!/usr/bin/env python3
"""build_kb_index.py —— 扫 `bib/kb/<key>/` 写 `bib/kb_index.json`（W10-B · S1_5 闸前构建器）。

runner 跑 S1_5 的闸之前调它（阶段表 `pre_gate_builders`），也可手跑。每条知识库一行摘要：
来源摘要（doi / 题名 / 年份 / 出版物 / 许可 / source_url / 取回日期）、meta 是否过 schema、
四个文件有无（meta / abstract / fulltext / notes）、全文是复制还是软链、笔记里出现了哪些固定标题、
笔记是否完整、可引句条数。

- **只汇总，不判定**：meta 坏了照样写一行（`meta_valid: false`）；判定在 `check_kb.py`，它从 `bib/kb/`
  重算、不信任本文件。
- **确定性**：没有时间戳，同一份知识库重建逐字节相同（它是可重建索引，阶段表 `rebuildable_indexes`）。
- `bib/kb/` 不存在 → 写空索引（`entries: {}`），退 0。

目录约定、notes.md 七个标题与家族缓存策略见 `kb_kit/kb.py`、`kb_kit/notes.py` 与
`skills/文献检索与知识库/SKILL.md`。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/build_kb_index.py
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import store  # noqa: E402
from core.paths import project_paths  # noqa: E402
from core.protocol import GateResult, run_gate_main  # noqa: E402
from kb_kit import kb as K  # noqa: E402


def main(args: argparse.Namespace) -> GateResult:
    P = project_paths()
    root = P["root"]
    doc = K.build_index(root / K.KB_REL)
    out = root / K.INDEX_REL
    text = store.dump_json(doc)
    if not (out.is_file() and out.read_text(encoding="utf-8") == text):
        with store.project_lock(root):
            store.atomic_write_text(out, text)
    if not args.json:
        n = len(doc["entries"])
        complete = sum(1 for e in doc["entries"].values() if e["notes_complete"])
        print(f"写出 {K.INDEX_REL}（知识库 {n} 条，笔记完整 {complete} 条）")
    return GateResult(target=args.target)


if __name__ == "__main__":
    run_gate_main(
        main,
        description="扫 bib/kb/<key>/ 写 bib/kb_index.json（S1_5 闸前构建器；只汇总不判定，确定性）",
        prog="build_kb_index.py",
    )
