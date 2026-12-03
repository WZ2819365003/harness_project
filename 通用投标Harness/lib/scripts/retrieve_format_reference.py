#!/usr/bin/env python3
"""检索并生成块级“格式参考材料”包。

本脚本刻意不引入向量库：它用确定性的关键词重叠和结构特征排序，
保证每条召回都能被审计、复现和人工判断。
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT, HARNESS_ROOT  # noqa: E402


@dataclass(frozen=True)
class Snippet:
    source: str
    title: str
    content: str
    kind: str  # fact_source | format_reference


@dataclass(frozen=True)
class RankedSnippet:
    snippet: Snippet
    score: int
    matched_terms: tuple[str, ...]


STOPWORDS = {
    "方案",
    "系统",
    "平台",
    "项目",
    "建设",
    "管理",
    "服务",
    "功能",
}
FACT_SOURCE_FILES = ("业务素材库.md", "评分点清单.md", "需求清单.md", "需求覆盖表.md")
MAX_CONTENT_CHARS = 5000
APPROVED_SAMPLE_RE = re.compile(r"(sample_status:\s*approved|写法样板库|优质写法样板|内容成稿样板)")


def _rel(path: Path, base: Path) -> str:
    try:
        return str(path.relative_to(base))
    except ValueError:
        return str(path)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")[:MAX_CONTENT_CHARS]
    except Exception:
        return ""


def _first_title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        if line.startswith("#"):
            return line.strip("# ").strip() or fallback
    return fallback


def _tokenize(text: str) -> set[str]:
    terms: set[str] = set()
    for part in re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+", text):
        if re.fullmatch(r"[A-Za-z0-9_]+", part):
            if len(part) > 1:
                terms.add(part.lower())
            continue
        if len(part) <= 4:
            terms.add(part)
        for size in (2, 3, 4):
            for i in range(0, max(0, len(part) - size + 1)):
                terms.add(part[i : i + size])
    return {t for t in terms if len(t) > 1 and t not in STOPWORDS}


def _snippet_from_file(path: Path, source: str, kind: str) -> Snippet | None:
    text = _read_text(path)
    if not text.strip():
        return None
    return Snippet(source=source, title=_first_title(text, path.stem), content=text, kind=kind)


def _is_approved_writing_sample(snippet: Snippet) -> bool:
    return bool(APPROVED_SAMPLE_RE.search(f"{snippet.source}\n{snippet.title}\n{snippet.content[:800]}"))


def collect_snippets(harness_root: Path = HARNESS_ROOT, project_root: Path = DATA_ROOT) -> list[Snippet]:
    snippets: list[Snippet] = []

    for name in FACT_SOURCE_FILES:
        path = project_root / "config" / name
        if path.exists():
            snippet = _snippet_from_file(path, f"config/{name}", "fact_source")
            if snippet:
                snippets.append(snippet)

    for path in sorted((harness_root / "参考语料").glob("*/*.md")):
        if path.name == "_索引.md":
            continue
        snippet = _snippet_from_file(path, _rel(path, harness_root), "format_reference")
        if snippet:
            snippets.append(snippet)

    projects_dir = harness_root / "projects"
    current = project_root.resolve()
    if projects_dir.exists():
        for path in sorted(projects_dir.glob("*/草稿/*.md")):
            try:
                if current == path.resolve() or current in path.resolve().parents:
                    continue
            except Exception:
                pass
            snippet = _snippet_from_file(path, _rel(path, harness_root), "format_reference")
            if snippet:
                snippets.append(snippet)

    return snippets


def rank_snippets(query: str, snippets: list[Snippet], limit: int = 5) -> list[RankedSnippet]:
    query_terms = _tokenize(query)
    ranked: list[RankedSnippet] = []
    for snippet in snippets:
        text_terms = _tokenize(f"{snippet.title}\n{snippet.content}")
        matched = tuple(sorted(query_terms & text_terms, key=lambda x: (-len(x), x)))
        if not matched:
            continue
        structure_bonus = snippet.content.count("[TABLE:") + snippet.content.count("[IMAGE:")
        kind_bonus = 2 if snippet.kind == "fact_source" else 0
        metadata_terms = _tokenize("\n".join([snippet.source, snippet.title, *snippet.content.splitlines()[:12]]))
        sample_bonus = (
            16
            if snippet.kind == "format_reference"
            and _is_approved_writing_sample(snippet)
            and bool(query_terms & metadata_terms)
            else 0
        )
        content_table_bonus = 4 if "[TABLE:" in snippet.content and "内容成稿" in snippet.content else 0
        score = sum(len(t) for t in matched) + structure_bonus * 2 + kind_bonus + sample_bonus + content_table_bonus
        ranked.append(RankedSnippet(snippet=snippet, score=score, matched_terms=matched))
    ranked.sort(key=lambda r: (-r.score, r.snippet.kind != "fact_source", r.snippet.source))
    return ranked[:limit]


def _excerpt(text: str, max_chars: int = 420) -> str:
    compact = "\n".join(line.rstrip() for line in text.splitlines() if line.strip())
    return compact[:max_chars] + ("..." if len(compact) > max_chars else "")


def _render_items(items: list[RankedSnippet], kind: str) -> list[str]:
    lines: list[str] = []
    for idx, ranked in enumerate(items, start=1):
        snippet = ranked.snippet
        if kind == "fact_source":
            label = "内容事实"
        elif _is_approved_writing_sample(snippet):
            label = "优质写法样板"
        else:
            label = "格式参考"
        terms = "、".join(ranked.matched_terms[:8])
        lines.extend(
            [
                f"### {idx}. [{label}] {snippet.title}",
                f"- 来源：{snippet.source}",
                f"- 相似原因：匹配 `{terms}`；score={ranked.score}",
                "- 可借：标题层级、段落节奏、要素顺序、表格/图位承载方式、字段组织方式。",
                "- 禁用：不得照搬旧项目名称、客户名称、工程范围、数据结论；格式参考材料只借写法，不作为本项目事实。",
                "",
                "摘录：",
                "```markdown",
                _excerpt(snippet.content),
                "```",
                "",
            ]
        )
    return lines


def _writing_extraction_card(format_items: list[RankedSnippet]) -> list[str]:
    if not format_items:
        return []
    return [
        "## 写法提炼卡（先读这一段，再读摘录）",
        "",
        "- **专家阅读路径**：借摘录的展开方式时，优先判断它如何讲清“是什么、怎么干、能做什么”；当前项目也必须写出功能定位、监测/采集对象与指标、规则/接口/算法、异常闭环、业务输出或验收痕迹。",
        "- **清单入表**：摘录里的字段、对象、参数、权限、口径等可枚举内容，只借其表格承载方式；表格属于内容成稿的一部分，应和正文一起写入 md，正文不要照搬成“支持A、B、C”的长清单。",
        "- **正文说明**：每个自然段先给论点句，再展开机制/依据，最后收束到业务价值或验收效果；段落应像在解释准备怎么建设、如何运行、如何留痕，不像材料清单。",
        "- **为什么这样设计**：优先提炼成品里隐含的约束、边界、风险控制和闭环原因，再替换成本项目事实。",
        "- **结构随内容变**：复杂多功能点用总述加分述，单一功能自然铺陈，算法类按问题、方法、实现步骤、效果展开；不要让所有子功能长成一个模子。",
        "- **表图分工**：表展示字段、规则、口径、权限矩阵、计划与验收项，随内容成稿先完成；图片后置，用来讲数据流转、业务流程、界面布局或技术架构；正文负责讲清逻辑与价值。",
        "",
    ]


def build_reference_pack(
    query: str,
    ranked: list[RankedSnippet],
    forbidden_terms: list[str] | None = None,
) -> str:
    fact_items = [r for r in ranked if r.snippet.kind == "fact_source"]
    format_items = [r for r in ranked if r.snippet.kind == "format_reference"]

    lines = [
        f"# 格式参考材料 · {query}",
        "",
        "> 用途：写作者动笔前读取。本文件把当前项目事实来源和历史/参考格式材料分开；",
        "> 格式参考材料只借写法、层级、表格和要素组织，不得当成本项目事实。",
        "",
    ]
    if forbidden_terms:
        lines.extend(
            [
                "## 成品特有词黑名单",
                "",
                "以下词语来自旧项目或参考成品，写入当前草稿前必须替换或删除：",
                "",
                "- " + "\n- ".join(forbidden_terms),
                "",
            ]
        )

    lines.extend(_writing_extraction_card(format_items))

    lines.extend(["## 内容事实来源", ""])
    if fact_items:
        lines.extend(_render_items(fact_items, "fact_source"))
    else:
        lines.extend(["- 未召回当前项目事实来源；先补 `config/业务素材库.md` / `config/评分点清单.md`。", ""])

    lines.extend(["## 格式参考材料", ""])
    if format_items:
        lines.extend(_render_items(format_items, "format_reference"))
    else:
        lines.extend(["- 未召回格式参考材料；先检查 `参考语料/` 或历史优质草稿是否存在。", ""])

    return "\n".join(lines).rstrip() + "\n"


def _load_forbidden_terms(project_root: Path) -> list[str]:
    cfg_path = project_root / "config" / "成品特有词黑名单.txt"
    if not cfg_path.exists():
        return []
    return [line.strip() for line in cfg_path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> int:
    ap = argparse.ArgumentParser(description="为一个写作块生成可审计的格式参考材料包")
    ap.add_argument("query", help="检索查询，例如：'用户管理 权限 审计日志'")
    ap.add_argument("--project-root", default=str(DATA_ROOT), help="项目根目录，默认当前活动项目")
    ap.add_argument("--harness-root", default=str(HARNESS_ROOT), help="Harness 根目录")
    ap.add_argument("--task-id", help="块ID，例如 3.2.1；配合 --write 写入 retrieval_log")
    ap.add_argument("--limit", type=int, default=5, help="召回条数")
    ap.add_argument("--write", action="store_true", help="写入 config/retrieval_log/<task-id>.md")
    args = ap.parse_args()

    project_root = Path(args.project_root)
    harness_root = Path(args.harness_root)
    ranked = rank_snippets(args.query, collect_snippets(harness_root, project_root), limit=args.limit)
    pack = build_reference_pack(args.query, ranked, forbidden_terms=_load_forbidden_terms(project_root))
    if args.write:
        if not args.task_id:
            ap.error("--write 需要同时提供 --task-id")
        out = project_root / "config" / "retrieval_log" / f"{args.task_id}.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(pack, encoding="utf-8")
        print(out)
    else:
        print(pack, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
