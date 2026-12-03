#!/usr/bin/env python3
"""S6 篇幅闸（只读）：页数、摘要词数、Index Terms 个数按期刊画像判（切片 2 §3D / §6D-21）。

| rule | severity | 判什么 |
|---|---|---|
| `profile_uncalibrated` | review warn / submission block | 画像 `calibrated: false`：限值是占位值（正式覆盖切片 1 §8-1 的单目标表述） |
| `page_limit_exceeded` | block（画像已核定）/ warn（未核定） | `build/paper.pdf` 页数 > 画像 `page_limit` |
| `abstract_too_long` | 同上 | `paper/sections/abstract.tex` 去注释、去命令后的词数 > `abstract_word_limit` |
| `index_terms_count` | 同上 | `paper.json.index_terms[]` 个数不在画像 `index_terms` 的 `{min, max}`（或整数 = max）内 |
| `abstract_missing` | warn | 画像限了摘要词数，但 `paper/sections/abstract.tex` 不存在（缺节由 check_assembly 阻断） |
| `pdf_missing` | block | 没有 `build/paper.pdf`，页数无从判起 |

画像里某项限值为 `null` → 该项不判（没有限值不是「超限」，也不是「通过」——`profile_uncalibrated` 已经说明）。

**摘要词数口径**：`tex_kit.parse.mask_comments` 去注释 → `\\EV`/`\\EVd` 各记一个词（展开是一个数） →
`$…$` 各记一个词 → `strip_non_prose` 去命令名与不产正文命令的参数 → 按空白切分，含字母或数字的算一个词。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from pdf_kit import compile_log as CL  # noqa: E402
from pdf_kit import layout  # noqa: E402

__all__ = ["count_words", "main"]

_EV_RE = re.compile(r"\\EVd?\s*(?:\[[^\]\n]*\])?\s*\{[^{}\n]*\}")
_MATH_RE = re.compile(r"\$[^$]*\$")
_WORD_RE = re.compile(r"[A-Za-z0-9]")


def count_words(tex: str) -> int:
    """摘要词数（见模块说明）。"""
    from tex_kit.parse import mask_comments, strip_non_prose

    masked, _ = mask_comments(tex)
    masked = _EV_RE.sub(" NUM ", masked)
    masked = _MATH_RE.sub(" MATH ", masked)
    prose = strip_non_prose(masked).replace("{", " ").replace("}", " ").replace("~", " ")
    return sum(1 for tok in prose.split() if _WORD_RE.search(tok))


def _range(spec) -> tuple[int | None, int | None]:
    if spec is None:
        return None, None
    if isinstance(spec, bool):
        raise ValueError("画像 index_terms 不能是布尔值")
    if isinstance(spec, (int, float)):
        return None, int(spec)
    if isinstance(spec, dict):
        lo, hi = spec.get("min"), spec.get("max")
        return (int(lo) if lo is not None else None), (int(hi) if hi is not None else None)
    raise ValueError(f"画像 index_terms 只能是整数（上限）或 {{min, max}}，实际 {spec!r}")


def main(args: argparse.Namespace) -> GateResult:
    root = paths.data_root()
    P = paths.project_paths(root)
    result = GateResult(target=args.target)
    paper = layout.load_paper_config(root)
    profile, profile_rel = layout.load_profile(root, paper)
    calibrated = bool(profile.get("calibrated", False))
    limit_sev = "block" if calibrated else "warn"
    note = "" if calibrated else "（画像未核定：限值是占位值，按 warn 记）"

    if not calibrated:
        result.add(Finding(
            file=profile_rel, line=0, rule="profile_uncalibrated",
            severity="block" if args.target == "submission" else "warn",
            message=(
                "期刊画像 calibrated:false —— 页数/摘要词数/Index Terms 限值是占位值，按它判篇幅等于没判；"
                + ("投稿目标下阻断：先照官网核定画像" if args.target == "submission" else "审阅稿可继续，投稿前须核定")
            ),
            extra={"profile": profile_rel},
        ))

    # —— 页数 ——
    pdf = CL.build_files(root)["pdf"]
    if not pdf.is_file():
        result.add(Finding(file="build/paper.pdf", line=0, rule="pdf_missing", severity="block",
                           message="build/paper.pdf 不存在：先跑 compile_paper.py，页数无从判起"))
    else:
        from pdf_kit.pages import page_count

        pages = page_count(pdf)
        limit = profile.get("page_limit")
        if limit is not None and pages > int(limit):
            result.add(Finding(
                file="build/paper.pdf", line=0, rule="page_limit_exceeded", severity=limit_sev,
                message=f"{pages} 页 > 画像页数上限 {int(limit)}{note}",
                extra={"pages": pages, "limit": int(limit), "calibrated": calibrated},
            ))

    # —— 摘要词数 ——
    abstract = P["sections"] / "abstract.tex"
    wlimit = profile.get("abstract_word_limit")
    if abstract.is_file():
        words = count_words(abstract.read_text(encoding="utf-8"))
        if wlimit is not None and words > int(wlimit):
            result.add(Finding(
                file="paper/sections/abstract.tex", line=1, rule="abstract_too_long", severity=limit_sev,
                message=f"摘要 {words} 词 > 画像上限 {int(wlimit)}{note}",
                extra={"words": words, "limit": int(wlimit), "calibrated": calibrated},
            ))
    elif wlimit is not None:
        result.add(Finding(
            file="paper/sections/abstract.tex", line=0, rule="abstract_missing", severity="warn",
            message=f"画像限摘要 {int(wlimit)} 词，但 paper/sections/abstract.tex 不存在",
        ))

    # —— Index Terms ——
    lo, hi = _range(profile.get("index_terms"))
    if lo is not None or hi is not None:
        terms = paper.get("index_terms") or []
        n = len(terms) if isinstance(terms, list) else 0
        if (lo is not None and n < lo) or (hi is not None and n > hi):
            span = f"{lo if lo is not None else 0}–{hi if hi is not None else '∞'}"
            result.add(Finding(
                file="config/paper.json", line=0, rule="index_terms_count", severity=limit_sev,
                message=f"Index Terms {n} 个，不在画像要求的 {span} 个之内{note}",
                extra={"count": n, "min": lo, "max": hi, "calibrated": calibrated},
            ))
    return result


if __name__ == "__main__":
    run_gate_main(main, description="S6 篇幅闸：页数 / 摘要词数 / Index Terms 按期刊画像（只读）",
                  prog="check_limits.py")
