#!/usr/bin/env python3
"""块级拼接：把写作子代理的产出按标题精确拼回草稿。

逐块撰写控制器收到子代理产出后，用本脚本落盘——按标题在草稿里定位同名小节、整块替换
（标题行到下一个同级/更高级标题前），不碰其它小节。避免手写替换脚本、避免整节误替换把
已插入的图/表冲掉。幂等：同一产出重复拼接结果一致。

🔥 **标题层级自适应**：本脚本从投标 Harness 移植而来，那边的最小写作单元是 `##### 子功能`，
而专利交底书的最小写作单元是 `#### （n）小点`。移植时层级没改，导致拼接一个都命中不了
（codex 审计发现，且此前无测试覆盖）。现在改为**从产出文件里自动识别最浅标题层级**，
也可用 --level 显式指定。

用法：
  python3 lib/scripts/assemble_subsections.py --draft 草稿/05_技术方案.md \
      --parts /tmp/wave1/P1-1.md /tmp/wave1/P1-2.md ...
  # 干跑（只报告命中/未命中，不写盘）：加 --dry-run
  # 显式指定层级：--level 4
"""
from __future__ import annotations
import re
import sys
import argparse
from pathlib import Path

H_RE = re.compile(r"^(#{2,6})\s+(.*)$")
# 扫描整篇时必须带 MULTILINE，否则 ^ 只锚到字符串开头、一个标题都扫不到，
# 结果静默落到 default——看起来"能跑"，实际层级识别完全失效
H_SCAN_RE = re.compile(r"^(#{2,6})\s+(.*)$", re.M)


def detect_level(text: str, default: int = 4) -> int:
    """取文本中**最浅**（# 最少）的标题层级——那就是这份产出的块级标题。"""
    levels = [len(m.group(1)) for m in H_SCAN_RE.finditer(text) if m.group(2).strip()]
    return min(levels) if levels else default


def split_subsections(text: str, level: int | None = None) -> dict[str, str]:
    """切成 {块标题: 该小节完整内容(不含标题行)}。层级未给则自动识别。"""
    lv = level or detect_level(text)
    pat = re.compile(rf"(?m)^#{{{lv}}}\s+(.+?)\s*$")
    parts = pat.split(text)
    out: dict[str, str] = {}
    for i in range(1, len(parts), 2):
        out[parts[i].strip()] = parts[i + 1].strip("\n")
    return out


def level_of(line: str) -> int | None:
    m = H_RE.match(line.strip())
    return len(m.group(1)) if m else None


def replace_subsection(lines: list[str], title: str, new_body: str,
                       level: int = 5) -> tuple[list[str], bool]:
    """把草稿里 `#{level} title` 这一节的正文整块换成 new_body。"""
    marker = f"{'#' * level} {title}"
    start = next((i for i, l in enumerate(lines) if l.strip() == marker), None)
    if start is None:
        return lines, False

    end = len(lines)
    for j in range(start + 1, len(lines)):
        lv = level_of(lines[j])
        if lv is not None and lv <= level:
            end = j
            break

    body = new_body.strip("\n").splitlines()
    return lines[: start + 1] + [""] + body + [""] + lines[end:], True


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="按标题把子代理产出拼回草稿")
    ap.add_argument("--draft", required=True, help="草稿 md 路径")
    ap.add_argument("--parts", nargs="+", required=True, help="子代理产出 md（可多份）")
    ap.add_argument("--level", type=int, default=None,
                    help="块级标题层级（默认从产出自动识别；专利小点为 4）")
    ap.add_argument("--dry-run", action="store_true", help="只报告命中/未命中，不写盘")
    a = ap.parse_args(argv)

    draft = Path(a.draft)
    if not draft.exists():
        print(f"❌ 草稿不存在: {draft}")
        return 1
    lines = draft.read_text(encoding="utf-8").splitlines()

    hit, miss = [], []
    for part in a.parts:
        p = Path(part)
        if not p.exists():
            print(f"❌ 产出不存在: {p}")
            return 1
        text = p.read_text(encoding="utf-8")
        lv = a.level or detect_level(text)
        for title, body in split_subsections(text, lv).items():
            lines, ok = replace_subsection(lines, title, body, lv)
            (hit if ok else miss).append(f"{title}（{'#' * lv}）")

    for t in hit:
        print(f"  ✅ 命中 {t}")
    for t in miss:
        print(f"  ❌ 未命中 {t}")

    if miss:
        print(f"\n❌ {len(miss)} 个块在草稿里找不到同名标题——检查标题文字与层级是否一致")
        print("   （常见原因：产出的标题层级与草稿不一致，可用 --level 显式指定）")
        return 1

    if a.dry_run:
        print(f"\n（干跑）{len(hit)} 个块可拼接，未写盘")
        return 0

    draft.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n✅ 已拼接 {len(hit)} 个块 → {draft}")
    print("   🔥 拼接绕过写后闸，必须补跑: check_draft_scope.py <草稿> --stage text")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
