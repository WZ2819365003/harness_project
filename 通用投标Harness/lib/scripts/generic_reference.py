#!/usr/bin/env python3
"""通用保障章 → assets 写法参考自动路由（build_packs 未显式给 --reference 时调用）。

通用块（质量/安全/测试/培训/应急/运维/进度与组织/承诺）按标题链关键词映射到：
  ① assets/examples/通用保障章写法标尺.md 的对应"### 节"（必含机制 + 忌写法）；
  ② 参考语料/_块型索引.md 的对应块型下字数最多的 1~2 片认可稿切片（只借写法，非本项目事实）。
项目专属块（需求/架构/功能/接口/性能等）返回空串——写法参考只服务通用块。
"""
from __future__ import annotations
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RULER = REPO / "assets/examples/通用保障章写法标尺.md"
BLOCK_INDEX = REPO / "参考语料/_块型索引.md"

# (标题关键词正则, 标尺节标题前缀, 块型名) —— 顺序即优先级
ROUTES = [
    (r"培训", "### 培训与服务承诺", "块型6_培训方案"),
    (r"应急|突发|故障", "### 人员组织与应急", "块型7_应急故障响应"),
    (r"运维|售后|技术支持|服务响应|值守|巡检", "### 运维服务与保障措施", "块型8_运维服务保障"),
    (r"测试|验收", "### 质量保证", "块型4_测试及验收"),
    (r"质量|风险", "### 质量保证", "块型5_质量保证与风险"),
    (r"进度|实施计划|里程碑", "### 进度计划", "块型3_实施工作方案"),
    (r"组织|团队|人员|沟通|变更|配置管理|项目管理", "### 人员组织与应急", "块型3_实施工作方案"),
    (r"承诺|保密|知识产权|服务保障", "### 培训与服务承诺", None),
]
# 项目专属块：即使命中上面的词也不路由（如"性能测试"仍算测试；"系统功能/接口/架构/需求"不路由）
SPECIFIC = re.compile(r"需求分析|总体架构|功能|接口|性能保障技术|数据架构|技术架构")


def route(path_titles: list[str]) -> tuple[str, str | None] | None:
    chain = " / ".join(path_titles)
    if SPECIFIC.search(chain):
        return None
    for pat, ruler, block in ROUTES:
        if re.search(pat, chain):
            return ruler, block
    return None


def _ruler_section(head: str, text: str) -> str:
    i = text.find(head)
    if i < 0:
        return ""
    j = text.find("\n### ", i + 1)
    k = text.find("\n## ", i + 1)
    ends = [x for x in (j, k) if x > 0]
    return text[i: min(ends) if ends else len(text)].strip()


def _top_slices(block: str, index_text: str, pat: str = "", n: int = 2) -> list[Path]:
    """块型下按字数降序取前 n 片；块型标注有噪声，要求该行路径也命中路由关键词。"""
    m = re.search(rf"^## {re.escape(block)}.*?$(.*?)(?=^## |\Z)", index_text, re.S | re.M)
    if not m:
        return []
    out = []
    for row in m.group(1).splitlines():
        link = re.search(r"\]\(([^)]+\.md)\)", row)
        if link and (not pat or re.search(pat, row.split("](")[0])):
            out.append(BLOCK_INDEX.parent / link.group(1))
        if len(out) >= n:
            break
    return out


def reference_for(path_titles: list[str], budget: int = 3000) -> str:
    r = route(path_titles)
    if not r:
        return ""
    ruler_head, block = r
    pat = next(p for p, h, b in ROUTES if (h, b) == r)
    parts = []
    if RULER.exists():
        sec = _ruler_section(ruler_head, RULER.read_text(encoding="utf-8"))
        if sec:
            parts.append("【写法标尺】\n" + sec)
    if block and BLOCK_INDEX.exists():
        for f in _top_slices(block, BLOCK_INDEX.read_text(encoding="utf-8"), pat):
            if f.exists():
                parts.append(f"【认可稿切片·只借写法】{f.parent.name}/{f.name}\n" + f.read_text(encoding="utf-8")[:1200])
    return "\n\n".join(parts)[:budget]


if __name__ == "__main__":
    import sys
    t = sys.argv[1:] or ["项目实施管理方案", "质量保证措施"]
    print(route(t)); print(reference_for(t)[:800])
