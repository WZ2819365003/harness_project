#!/usr/bin/env python3
"""子功能级拼接：把写作子代理产出（含一个或多个 ##### 子功能）按标题精确拼回草稿。

逐块撰写控制器收到子代理产出后，用本脚本落盘——按 ##### 标题在草稿里定位同名小节、
整块替换（标题行到下一个同级/更高级标题前），不碰其它小节。避免手写替换脚本、避免整节
误替换把已插入的图/表冲掉。幂等：同一产出重复拼接结果一致。

用法：
  python3 lib/scripts/assemble_subsections.py --draft 草稿/技术标_5.5-5.9.md \
      --parts /tmp/wave1/采集.md /tmp/wave1/驾驶舱.md ...
  # 干跑（只报告命中/未命中，不写盘）：加 --dry-run
"""
from __future__ import annotations
import re
import sys
import argparse
from pathlib import Path

H_RE = re.compile(r"^(#{2,6})\s+(.*)$")


def split_subsections(text: str) -> dict[str, str]:
    """把一份含多个 ##### 标题的文本切成 {子功能标题: 该小节完整内容(不含标题行)}。"""
    parts = re.split(r"(?m)^#####\s+(.+?)\s*$", text)
    out: dict[str, str] = {}
    for i in range(1, len(parts), 2):
        title = parts[i].strip()
        body = parts[i + 1].strip("\n")
        out[title] = body
    return out


def level(line: str) -> int | None:
    m = H_RE.match(line.strip())
    return len(m.group(1)) if m else None


def replace_subsection(lines: list[str], title: str, new_body: str) -> tuple[list[str], bool]:
    marker = f"##### {title}"
    start = next((i for i, l in enumerate(lines) if l.strip() == marker), None)
    if start is None:
        return lines, False
    # 结束边界：下一个 ≤5 级标题（##### / #### / ### / ##）
    end = len(lines)
    for j in range(start + 1, len(lines)):
        lv = level(lines[j])
        if lv is not None and lv <= 5:
            end = j
            break
    new_block = [lines[start], ""] + new_body.split("\n")
    return lines[:start] + new_block + lines[end:], True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--draft", required=True, help="草稿 md 路径")
    ap.add_argument("--parts", nargs="+", required=True, help="子代理产出 md（可多份）")
    ap.add_argument("--dry-run", action="store_true", help="只报告命中/未命中，不写盘")
    args = ap.parse_args()

    draft = Path(args.draft)
    if not draft.exists():
        print(f"❌ 草稿不存在: {draft}", file=sys.stderr)
        return 1
    lines = draft.read_text(encoding="utf-8").split("\n")

    ok, miss = [], []
    for fp in args.parts:
        p = Path(fp)
        if not p.exists():
            print(f"⚠ 产出不存在，跳过: {fp}", file=sys.stderr)
            continue
        for title, body in split_subsections(p.read_text(encoding="utf-8")).items():
            lines, done = replace_subsection(lines, title, body)
            (ok if done else miss).append(title)

    if not args.dry_run:
        draft.write_text("\n".join(lines), encoding="utf-8")
    print(f"{'（干跑）' if args.dry_run else '✓'} 替换 {len(ok)} 个子功能" + ("，未命中 %d 个" % len(miss) if miss else ""))
    for t in miss:
        print(f"   ⚠ 草稿中无此子功能标题（未替换）: {t}")
    return 1 if miss else 0


if __name__ == "__main__":
    sys.exit(main())
