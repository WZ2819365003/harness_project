#!/usr/bin/env python3
"""kb_cache.py —— 知识库条目与家族缓存 `~/.sci_harness/kb/<sha256(doi)>/` 之间搬运（W10-B）。

    kb_cache.py --push <key>                          # 项目 bib/kb/<key>/ → 家族缓存（复制；软链解引用）
    kb_cache.py --pull <key> --doi <doi> [--copy-fulltext]   # 家族缓存 → 项目 bib/kb/<key>/

**策略（缺省）**：拉进项目时 meta.json、abstract.txt、notes.md（及其他登记文件）**复制**——项目要改
自己的「与本文主张的关系」、meta 的 key 随项目；fulltext.txt **软链**到缓存（不在每个项目里重复存一份
受许可约束的原文）。`--copy-fulltext` 改为复制（例如项目要整体打包带走）。

- 推：来源/许可有问题（`check_kb` 会报 `kb_provenance_missing` / `kb_fulltext_without_license` 的）→ 拒绝；
  没有 DOI → 拒绝（缓存目录按 DOI 命名；内部材料、网页不进家族缓存）。同 DOI 已在缓存 → 覆盖为项目这份。
- 拉：缓存里没有 → 拒绝；项目里已有同键目录 → 拒绝（不覆盖项目笔记）。拉完请跑 `build_kb_index.py`。
- 缓存根目录可用环境变量 `SCI_HARNESS_KB_CACHE` 改（测试用）。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/kb_cache.py --push hong2016probabilistic
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.paths import project_paths  # noqa: E402
from core.protocol import GateResult, run_gate_main  # noqa: E402
from kb_kit import kb as K  # noqa: E402


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    g = parser.add_mutually_exclusive_group(required=True)
    g.add_argument("--push", metavar="KEY", help="把 bib/kb/<KEY>/ 推进家族缓存")
    g.add_argument("--pull", metavar="KEY", help="从家族缓存拉到 bib/kb/<KEY>/（要 --doi）")
    parser.add_argument("--doi", help="--pull 时：缓存条目的 DOI")
    parser.add_argument("--copy-fulltext", action="store_true", help="--pull 时全文复制而不是软链")


def main(args: argparse.Namespace) -> GateResult:
    P = project_paths()
    kb_dir = P["root"] / K.KB_REL
    try:
        if args.push:
            d = kb_dir / args.push
            if not d.is_dir():
                return GateResult.error(args.target, "kb_entry_missing", f"没有知识库条目 {K.KB_REL}/{args.push}/")
            dest = K.push(d)
            msg = f"推进家族缓存：{K.KB_REL}/{args.push}/ → {dest}"
        else:
            if not args.doi:
                return GateResult.error(args.target, "kb_cache_usage", "--pull 需要 --doi")
            kb_dir.mkdir(parents=True, exist_ok=True)
            dest = K.pull(args.doi, kb_dir, args.pull, fulltext="copy" if args.copy_fulltext else "symlink")
            msg = f"从家族缓存拉到 {K.KB_REL}/{args.pull}/（全文{'复制' if args.copy_fulltext else '软链'}）；接着跑 build_kb_index.py"
    except K.KbCacheError as exc:
        return GateResult.error(args.target, "kb_cache_refused", str(exc))
    if not args.json:
        print(msg)
    return GateResult(target=args.target)


if __name__ == "__main__":
    run_gate_main(
        main,
        description="知识库条目 ⇄ 家族缓存 ~/.sci_harness/kb/<sha256(doi)>/（缺省：复制 meta/abstract/notes，软链 fulltext）",
        prog="kb_cache.py",
        add_arguments=_add_arguments,
    )
