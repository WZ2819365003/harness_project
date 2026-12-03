#!/usr/bin/env python3
"""检查深化大纲的章内直接小节是否全部进入对应正文草稿。"""
from __future__ import annotations

import argparse
from difflib import SequenceMatcher
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa: E402
from project_route import load_project_config, requires_outline_refinement  # noqa: E402

HEADING_RE = re.compile(r"^(#{2,6})\s+(?:(\d+(?:\.\d+)*)\s+)?(.+?)\s*$")


@dataclass(frozen=True)
class CoverageResult:
    passed: bool
    missing: tuple[str, ...]
    checked: int
    warnings: tuple[str, ...] = ()


def _norm(text: str) -> str:
    text = re.sub(r"^第?[一二三四五六七八九十百]+[章节、.．\s]*", "", text.strip())
    text = re.sub(r"\s*正文\s*[:：].*$", "", text)
    text = re.sub(r"\s*\+(?:\[TABLE]|\[IMAGE]).*$", "", text, flags=re.I)
    text = re.sub(r"[〔【（(].*?[〕】）)]", "", text)
    return re.sub(r"[\s、，,。.：:；;（）()\-—·/＋+]+", "", text).lower()


def _matches(expected: str, actual: str) -> bool:
    left, right = _norm(expected), _norm(actual)
    if not left or not right:
        return False
    if left == right or left in right or right in left:
        return True
    return SequenceMatcher(None, left, right).ratio() >= 0.58


def _outline_chapters(text: str) -> list[tuple[str, list[str]]]:
    chapters: list[tuple[str, list[str]]] = []
    current_title: str | None = None
    current_sections: list[str] = []
    for line in text.splitlines():
        match = HEADING_RE.match(line)
        if not match:
            continue
        hashes, unit_id, title = match.groups()
        if len(hashes) == 2:
            if current_title is not None:
                chapters.append((current_title, current_sections))
            current_title, current_sections = title, []
        elif current_title is not None and len(hashes) == 3 and unit_id and len(unit_id.split(".")) == 2:
            current_sections.append(title)
    if current_title is not None:
        chapters.append((current_title, current_sections))
    return chapters


def _draft_sections(path: Path) -> list[str]:
    if not path.exists():
        return []
    sections: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = HEADING_RE.match(line)
        if match and len(match.group(1)) == 2:
            sections.append(match.group(3))
    return sections


def check(project_root: Path) -> CoverageResult:
    cfg = load_project_config(project_root)
    if not requires_outline_refinement(cfg):
        return CoverageResult(True, (), 0)
    outline = project_root / "config" / "深化大纲.md"
    if not outline.exists():
        return CoverageResult(False, ("缺少config/深化大纲.md",), 0)

    chapters = _outline_chapters(outline.read_text(encoding="utf-8"))
    draft_root = project_root / str(cfg.get("草稿目录", "草稿"))
    missing: list[str] = []
    checked = 0
    warnings: list[str] = []
    for chapter in cfg.get("章节", {}).values():
        chapter_title = str(chapter.get("标题", "")).strip()
        draft_name = str(chapter.get("draft", "")).strip()
        matched = next(((title, sections) for title, sections in chapters if _matches(chapter_title, title)), None)
        if not matched:
            continue
        _, expected_sections = matched
        actual_sections = _draft_sections(draft_root / draft_name)
        if not (draft_root / draft_name).exists():
            warnings.append(f"草稿不存在，暂不核对：{draft_name}")
            continue
        for section in dict.fromkeys(expected_sections):
            checked += 1
            if not any(_matches(section, actual) for actual in actual_sections):
                missing.append(f"{chapter_title}→{section}")
    return CoverageResult(not missing, tuple(missing), checked, tuple(warnings))


def coverage_ok(result: CoverageResult, allow_missing_draft: bool = False) -> bool:
    """出件闸口径：缺章内小节固然失败；整章草稿缺失默认也失败，
    仅在过程期显式 --allow-missing-draft 时降级为告警。"""
    if not result.passed:
        return False
    if result.warnings and not allow_missing_draft:
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="核对深化大纲章内小节是否全部进入正文")
    parser.add_argument("--project-root", default=str(DATA_ROOT))
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--allow-missing-draft", action="store_true",
                        help="过程期降级：整章草稿尚未生成时只告警不失败（出件闸勿加）")
    args = parser.parse_args()
    result = check(Path(args.project_root))
    ok = coverage_ok(result, allow_missing_draft=args.allow_missing_draft)
    payload = {
        "passed": ok,
        "checked": result.checked,
        "missing": list(result.missing),
        "warnings": list(result.warnings),
        "allow_missing_draft": args.allow_missing_draft,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"深化大纲→正文覆盖：{result.checked - len(result.missing)}/{result.checked}")
        for item in result.missing:
            print(f"❌ 正文缺少：{item}")
        for item in result.warnings:
            print(f"{'⚠️' if args.allow_missing_draft else '❌'} {item}")
        if ok:
            print("✅ 深化大纲章内小节已进入正文")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
