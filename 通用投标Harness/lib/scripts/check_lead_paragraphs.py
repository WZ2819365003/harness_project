#!/usr/bin/env python3
"""引子自然段闸：每个标题下的第一段正文（引子）须书面化、总述本节，约 100 字（80~150）。

判据（机械）：
- 标题后紧跟下级标题（无引子）→ 不判；标题后第一段是表格/图/公式/列表/"招标要求："原文/致函抬头 → 不判；
- 承诺书/声明函类标题（渲染加框的信函）→ 不判；
- 引子中文字数 < 80 → 过短；> 150 → 过长（提示）；
- 含口语标记（咱们/其实/就是说/搞/啦/吧/呢/一下子/！/!）→ 口语。
用法：check_lead_paragraphs.py <草稿.md>…；--strict 时有问题退出 1。
"""
from __future__ import annotations
import re, sys
from pathlib import Path

LEAD_MIN, LEAD_MAX = 80, 150
COLLOQUIAL = re.compile(r"咱们|其实|就是说|搞|啦|吧|呢|一下子|！|!")
BOX_HEAD_RE = re.compile(r"(承诺书|承诺函|声明函|声明书|保密承诺)\s*$")
SKIP_START = re.compile(r"^(\[|\||[-•]\s|\d+[.、]\s|\*\*招标要求|招标要求|致：|>|〔待|"
                        r"\*\*[\d一二三四五六七八九十]|\*\*[^*]{1,24}\*\*\s*$)")   # 点对点条目编号/加粗短标签行不是引子


def cjk(s: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", s))


def leads(text: str):
    """yield (行号, 标题, 引子文本)。"""
    lines = text.split("\n")
    for i, ln in enumerate(lines):
        m = re.match(r"^(#{2,6})\s+(.*)$", ln)
        if not m or BOX_HEAD_RE.search(m.group(2)):
            continue
        j = i + 1
        while j < len(lines) and not lines[j].strip():
            j += 1
        if j >= len(lines) or lines[j].startswith("#"):
            continue
        first = lines[j].strip()
        if SKIP_START.match(first):
            continue
        yield i + 1, m.group(2).strip(), first


def check(text: str) -> list[tuple[int, str, str]]:
    """返回 [(行号, 标题, 问题)]，问题含"过短/过长/口语"。"""
    out = []
    for ln, head, p in leads(text):
        n = cjk(p)
        probs = []
        if n < LEAD_MIN:
            probs.append(f"过短{n}字")
        elif n > LEAD_MAX:
            probs.append(f"过长{n}字")
        col = sorted(set(COLLOQUIAL.findall(p)))
        if col:
            probs.append(f"口语{col}")
        if probs:
            out.append((ln, head, "；".join(probs)))
    return out


def blocking(problems) -> list:
    """阻断级：过短或口语（过长只提示）。"""
    return [p for p in problems if "过短" in p[2] or "口语" in p[2]]


def main() -> int:
    strict = "--strict" in sys.argv
    bad = 0
    for f in [a for a in sys.argv[1:] if not a.startswith("--")]:
        probs = check(Path(f).read_text(encoding="utf-8"))
        for ln, h, why in probs:
            print(f"{Path(f).name}:{ln} 〔{h[:20]}〕 {why}")
        bad += len(blocking(probs))
    print(f"引子不合格（过短/口语）：{bad} 处")
    return 1 if (strict and bad) else 0


if __name__ == "__main__":
    sys.exit(main())
