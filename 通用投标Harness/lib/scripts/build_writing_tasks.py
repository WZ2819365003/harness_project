#!/usr/bin/env python3
"""从大纲生成块级写作任务清单。

任务清单用于约束写作者一次只推进一个 active 块，避免把整章或多个
功能模块一次性泛写完。
"""
from __future__ import annotations

import argparse
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa: E402
from check_refined_outline import check as check_refined_outline  # noqa: E402
from project_route import load_project_config, requires_outline_refinement  # noqa: E402


@dataclass(frozen=True)
class WritingTask:
    task_id: str
    title: str
    block_type: str
    requirement_slice: str = ""
    allowed_scope: str = ""


LINE_RE = re.compile(r"^\s*(?P<prefix>#{2,6}|[-*])\s*(?P<body>.+?)\s*$")
ID_RE = re.compile(r"^(?P<id>\d+(?:\.\d+)+)[\s、.．\-:：]*(?P<title>.+?)\s*$")
# 单级编号行（"1. 项目目标"式）：不满足两级编号、不会自动成块——静默漏块是真实踩坑
# （二期项目 20 块只识别出 13，1.1/2.1/2.5-2.7/3.1/4.1 全靠人工补），须显式提醒。
SINGLE_NUM_RE = re.compile(r"^\d+\s*[、.．\-:：]\s*\S")


def _clean_title(title: str) -> str:
    return title.strip().strip("#").strip()


def _block_type(task_id: str) -> str:
    return "H5" if task_id.count(".") >= 2 else "H4"


_HEAD_RE = re.compile(r"^\s*(#{2,6})\s+(.+?)\s*$")
BARE_NOTE = ("本大纲为裸标题（无两级数字编号），块ID 按标题层级位置自动派生（同渲染时的编号规则）；"
             "大纲增删小节会使 ID 漂移——重建清单后按【标题】核对论证安排与 retrieval_log 的迁移，别按旧 ID 硬套。")


def is_bare_outline(outline_text: str) -> bool:
    """大纲里没有任何“两级数字编号”标题 → 裸标题大纲（软件类常态：'## （一）需求分析' / '#### 运营中心大屏'）。"""
    for line in outline_text.splitlines():
        m = LINE_RE.match(line)
        if m and ID_RE.match(_clean_title(m.group("body"))):
            return False
    return True


def _synthesize_bare_tasks(outline_text: str) -> list[WritingTask]:
    """裸标题大纲的任务派生：按标题层级【位置】自动编号（同 generate_docx 渲染派生规则）。
    只认 '#' 标题、不认列表项（'- 写作要素：…' 是写作指引不是块）。
    为什么要它：Codex 的“写前论证安排”挂在 config/写作任务清单.md 上，而软件类大纲多为裸标题——
    汝州实测 build_writing_tasks 对裸标题大纲吐 0 个任务，论证安排无处可挂，机制建在够不着的地方。"""
    heads: list[tuple[int, str]] = []
    for line in outline_text.splitlines():
        m = _HEAD_RE.match(line)
        if not m:
            continue
        title = _clean_title(m.group(2))
        if title:
            heads.append((len(m.group(1)), title))
    if not heads:
        return []
    base = min(d for d, _ in heads)
    counters: dict[int, int] = {}
    out: list[WritingTask] = []
    for depth, title in heads:
        counters[depth] = counters.get(depth, 0) + 1
        for deeper in [k for k in counters if k > depth]:
            counters[deeper] = 0
        task_id = ".".join(str(counters.get(k, 0)) for k in range(base, depth + 1))
        out.append(WritingTask(task_id=task_id, title=title, block_type=_block_type(task_id),
                               requirement_slice=f"待绑定评分点/需求切片：{task_id} {title}",
                               allowed_scope=f"草稿/待定.md#{task_id}"))
    return out


def extract_tasks(outline_text: str) -> list[WritingTask]:
    """Extract leaf-like numbered blocks from Markdown outline text."""
    candidates: list[WritingTask] = []
    for line in outline_text.splitlines():
        m = LINE_RE.match(line)
        if not m:
            continue
        body = _clean_title(m.group("body"))
        id_match = ID_RE.match(body)
        if not id_match:
            continue
        task_id = id_match.group("id")
        title = _clean_title(id_match.group("title"))
        if not title:
            continue
        candidates.append(
            WritingTask(
                task_id=task_id,
                title=title,
                block_type=_block_type(task_id),
                requirement_slice=f"待绑定评分点/需求切片：{task_id} {title}",
                allowed_scope=f"草稿/待定.md#{task_id}",
            )
        )

    if not candidates:
        # 裸标题大纲（无两级数字编号）：按层级位置派生 ID，别让软件类拿到一张空表。
        # 有编号时以编号为准、不与裸标题混用（混用会撞号）。
        candidates = _synthesize_bare_tasks(outline_text)
        if not candidates:
            return []

    # 叶子节点 = 没有任何更深编号以它为前缀的块（树形判断）。
    # （单级编号行的漏块提醒见 suspicious_leaves——放 main 里做，不混进任务提取。）
    # 这样混合层级（如同时有 7.1、7.3.1、7.4.1）下，浅层叶子 7.1/7.2 也不会被漏掉，
    # 而父节点 7.3、7.4（有子节点）不作为任务。
    ids = [t.task_id for t in candidates]

    def is_leaf(tid: str) -> bool:
        prefix = tid + "."
        return not any(other != tid and other.startswith(prefix) for other in ids)

    return [t for t in candidates if is_leaf(t.task_id)]


def suspicious_leaves(outline_text: str) -> list[str]:
    """带单级编号（"1. 项目目标"式）却不满足两级编号、因而不会成为写作任务的行。
    这些多半是真实写作单元——只报出来供人工核对，不猜测其块型。"""
    out: list[str] = []
    for line in outline_text.splitlines():
        m = LINE_RE.match(line)
        if not m:
            continue
        body = _clean_title(m.group("body"))
        if ID_RE.match(body):
            continue
        if SINGLE_NUM_RE.match(body):
            out.append(body[:34])
    return out


def render_tasks(tasks: list[WritingTask], active_id: str | None = None, note: str | None = None) -> str:
    lines = [
        "# 写作任务清单",
        "",
        "> 每次只允许一个 `active` 块。写作者必须先生成该块的 `config/retrieval_log/<块ID>.md`，再写草稿。",
        "> 派发前由控制器在本清单按块ID补充论证安排：核心问题、依据与必保事实、本块新增信息、展开方式及理由、共性机制主述位置与本节差异、前后承接。已有深化大纲的安排直接引用并附原文，不另定一套。",
        "> 本脚本只生成任务骨架，不自动选择写法；未绑定安排不进入写作。重建时自动备份旧清单到 config/写作任务备份/，控制器须按新大纲核对迁回论证安排，不得将旧安排不加核对地复用。",
        *([f"> {note}"] if note else []),
        "",
        "| 状态 | 块ID | 标题 | 块型 | 需求切片 | 格式参考 | 允许写入范围 |",
        "|---|---|---|---|---|---|---|",
    ]
    for task in tasks:
        status = "active" if active_id and task.task_id == active_id else "pending"
        reference = f"config/retrieval_log/{task.task_id}.md" if status == "active" else ""
        lines.append(
            f"| {status} | {task.task_id} | {task.title} | {task.block_type} | "
            f"{task.requirement_slice} | {reference} | {task.allowed_scope} |"
        )
    return "\n".join(lines) + "\n"


def select_outline(project_root: Path, outline_path: Path | None = None) -> Path:
    if outline_path is not None:
        return outline_path
    if requires_outline_refinement(load_project_config(project_root)):
        return project_root / "config" / "深化大纲.md"
    return project_root / "config" / "大纲.md"


def validate_outline_source(project_root: Path, outline: Path) -> None:
    cfg = load_project_config(project_root)
    if requires_outline_refinement(cfg):
        if outline.resolve() == (project_root / "config/大纲.md").resolve():
            raise ValueError("当前路由要求深化大纲，不能通过--outline改用三级骨架绕过")
        result = check_refined_outline(project_root, outline)
        if not result.passed:
            raise ValueError("当前路由深化大纲未通过：" + "；".join(result.errors))


def save_task_list(project_root: Path, rendered: str) -> Path:
    """Keep manual planning recoverable when rebuilding the task skeleton."""
    out = project_root / "config" / "写作任务清单.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and out.read_text(encoding="utf-8") != rendered:
        backups = out.parent / "写作任务备份"
        backups.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=backups, prefix="写作任务清单-", suffix=".md", delete=False) as backup:
            backup.write(out.read_bytes())
    out.write_text(rendered, encoding="utf-8")
    return out


def write_tasks(project_root: Path, active_id: str | None = None, outline_path: Path | None = None) -> Path:
    outline = select_outline(project_root, outline_path)
    validate_outline_source(project_root, outline)
    text = outline.read_text(encoding="utf-8")
    tasks = extract_tasks(text)
    return save_task_list(project_root, render_tasks(tasks, active_id=active_id, note=BARE_NOTE if is_bare_outline(text) else None))


def main() -> int:
    ap = argparse.ArgumentParser(description="按项目路由从大纲/深化大纲生成写作任务清单")
    ap.add_argument("--project-root", default=str(DATA_ROOT), help="项目根目录，默认当前活动项目")
    ap.add_argument("--outline", help="显式指定大纲；已接入大纲深化的路由默认取深化大纲，其余取大纲")
    ap.add_argument("--activate", help="生成时设为 active 的块ID，例如 3.2.1")
    ap.add_argument("--write", action="store_true", help="写入 config/写作任务清单.md；未指定时只打印")
    args = ap.parse_args()

    project_root = Path(args.project_root)
    outline = select_outline(project_root, Path(args.outline) if args.outline else None)
    try:
        validate_outline_source(project_root, outline)
    except ValueError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 2
    if not outline.exists():
        print(f"❌ 写作任务真源不存在：{outline}", file=sys.stderr)
        return 2
    text = outline.read_text(encoding="utf-8")
    tasks = extract_tasks(text)
    rendered = render_tasks(tasks, active_id=args.activate,
                            note=BARE_NOTE if is_bare_outline(text) else None)
    missed = suspicious_leaves(text)
    if missed:
        print(f"⚠ 识别出 {len(tasks)} 个任务，但另有 {len(missed)} 行带单级编号未纳入"
              "（只有 4.1 式两级编号才自动成块）——多半是真实写作单元，"
              "请人工核对并补进 写作任务清单.md：", file=sys.stderr)
        for s in missed[:10]:
            print(f"   · {s}", file=sys.stderr)
        if len(missed) > 10:
            print(f"   … 等共 {len(missed)} 行", file=sys.stderr)
    if args.write:
        out = save_task_list(project_root, rendered)
        print(f"{out}（来源：{outline}）")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
