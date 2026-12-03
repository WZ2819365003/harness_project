#!/usr/bin/env python3
"""检查 Markdown 图片的前置说明段（结构硬闸：图前必须有解释段——不许紧跟标题、
不许图组之间无承上正文）。图之后是否再接读图解读段属内容质量期望（成果应用类结果图应
"定位段→图→读图解读段→结果表"，见 refinement-contract/新题材立项 颗粒度基线），本闸不做结构强制。"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

IMAGE_RE = re.compile(r"^\s*\[(?:IMAGE|IMAGE_ASSET):")
HEADING_RE = re.compile(r"^\s*#{1,6}\s+")
TABLE_RE = re.compile(r"^\s*(?:\[TABLE:|\|)")


def _table_block_end(lines: list[str], index: int) -> int:
    """返回图片后紧随结果表的末行；表格可作为图的紧邻证据，不必强制插空话。"""
    pos = index + 1
    while pos < len(lines) and not lines[pos].strip():
        pos += 1
    if pos >= len(lines) or not TABLE_RE.match(lines[pos].strip()):
        return index
    while pos < len(lines) and (not lines[pos].strip() or TABLE_RE.match(lines[pos].strip())):
        pos += 1
    return pos - 1


@dataclass(frozen=True)
class AnchorIssue:
    code: str
    line: int
    message: str


def _previous_content(lines: list[str], index: int) -> str:
    for pos in range(index - 1, -1, -1):
        if lines[pos].strip():
            return lines[pos].strip()
    return ""


def _previous_prose_in_section(lines: list[str], index: int) -> str:
    """图片可紧随结果表/同组图；回溯本节最近正文，确认它不是无说明插图。"""
    for pos in range(index - 1, -1, -1):
        line = lines[pos].strip()
        if HEADING_RE.match(line):
            return ""
        if not line or IMAGE_RE.match(line) or TABLE_RE.match(line):
            continue
        return line
    return ""


def check_text(text: str) -> list[AnchorIssue]:
    lines = text.splitlines()
    issues: list[AnchorIssue] = []
    for index, line in enumerate(lines):
        if not IMAGE_RE.match(line):
            continue
        previous = _previous_content(lines, index)
        if not previous or HEADING_RE.match(previous):
            issues.append(AnchorIssue(
                "image_before_first_paragraph",
                index + 1,
                "图片紧跟标题，必须先用正文说明本节结论、对象或读图目的",
            ))
        elif (IMAGE_RE.match(previous) or TABLE_RE.match(previous)) and not _previous_prose_in_section(lines, index):
            issues.append(AnchorIssue(
                "image_without_lead_paragraph",
                index + 1,
                "图片前是另一视觉对象，缺少承上解释段",
            ))
        # 本闸只硬性保证“图前有解释段”（不许紧跟标题、不许图组无承上正文）。图之后是否再接
        # 读图解读段属内容质量期望（成果应用类结果图应“图→解读段”，见 refinement-contract/新题材立项
        # 颗粒度基线），但结构上允许“说明段→图”收尾一节，不强塞解读以免图文臃肿——见下方测试基线。
    return issues


def check_file(path: Path) -> list[AnchorIssue]:
    return check_text(path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="检查图片的前置说明段（图前须有解释段，不许紧跟标题/图组无承上正文）")
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    findings: dict[str, list[AnchorIssue]] = {}
    for path in args.files:
        if not path.exists():
            findings[str(path)] = [AnchorIssue("file_missing", 0, "文件不存在")]
        else:
            findings[str(path)] = check_file(path)
    if args.json:
        print(json.dumps({name: [asdict(item) for item in items] for name, items in findings.items()}, ensure_ascii=False, indent=2))
    else:
        for name, items in findings.items():
            for item in items:
                print(f"❌ {name}:{item.line} [{item.code}] {item.message}")
        if not any(findings.values()):
            print("✅ 图片均有前置解释段（未紧跟标题、无图组缺承上正文）")
    return 2 if any(findings.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
