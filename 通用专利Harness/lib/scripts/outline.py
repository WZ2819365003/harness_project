#!/usr/bin/env python3
"""大纲/草稿解析器（覆盖闸、贯通闸、任务书生成、终审共用）。

大纲与草稿都用同一套锚标记体系，所以同一个解析器两处复用：
  [P1]     该行属于支柱 P1
  [P1-2]   该行属于支柱 P1 的第 2 个小点
  [D1]     该行是现有技术缺陷 D1 的落点
锚写在标题行或条目行末尾，一行可挂多个（多对多是合法的）。

章号从 `## N.<章名>` 提取，节号从 `### N.M`，小点从 `#### （n）`。
"""
from __future__ import annotations

import re
from pathlib import Path

CHAPTER_RE = re.compile(r"^##\s+(\d)\s*[.．、]\s*(.*)$")
SECTION_RE = re.compile(r"^###\s+(\d)\.(\d+)\s*(.*)$")
SUBPOINT_RE = re.compile(r"^####\s*[（(](\d+)[)）]\s*(.*)$")
ANCHOR_RE = re.compile(r"\[(P\d+(?:-\d+)?|D\d+)\]")
# 贪婪到行尾，与渲染器口径一致（图名/提示词可能含方括号）
FIGURE_RE = re.compile(r"\[(?:FIGURE|IMAGE|IMAGE_ASSET)\s*[:：]\s*(.+)\]\s*$")
TABLE_RE = re.compile(r"\[TABLE\s*[:：]\s*(.+)\]\s*$")
# 贪婪到行尾：公式体内可能含方括号
FORMULA_RE = re.compile(r"\[FORMULA\s*[:：]\s*(.+)\]\s*$")

CHAPTER_NAMES = {
    1: "发明名称",
    2: "所属技术领域",
    3: "背景技术",
    4: "发明目的",
    5: "技术方案",
    6: "实施例",
    7: "发明效果",
}


# 条目的合法形式，按范例的真实体例定：
#   markdown 列表 `- ` `* `；数字序号 `1.` `1、`；中文括号序号 `（1）`；
#   以及第 7 章效果条目的固定句式「一是/二是/三是…」——它是自然段不是列表项，
#   漏掉这一种会把范例自己的写法判成"无落点"。
ITEM_RE = re.compile(
    r"^\s*(?:[-*]\s|\d+[.、)]\s*|[（(][0-9一二三四五六七八九十]+[)）]\s*|[一二三四五六七八九十]是)\S*"
)


def _new_anchor() -> dict:
    # 章：锚出现过的章（任意位置）；落点章：锚出现在**标题行或列表条目**上的章。
    # 闸门只认落点章——否则正文里随口一句「如 [P1] 所述」也会被当成该支柱有落点，
    # 章节被删光也能过闸（codex 审计复现的绕过路径）。
    return {"章": set(), "落点章": set(), "子点": set(), "行": []}


def parse(md: str) -> dict:
    """解析大纲/草稿 Markdown。返回结构见模块 docstring 上方的字段说明。"""
    out: dict = {
        "章": {},            # 章号 -> [该章所有非标题内容行]
        "章标题": {},         # 章号 -> 标题文本
        "节": {},            # 章号 -> [(节号, 标题, 锚集合)]
        "锚": {},            # 锚ID -> {"章": set, "子点": set, "行": [...]}
        "章内支柱序": {},     # 章号 -> [支柱ID 首次出现顺序]
        "图": [],
        "表": [],
        "公式": [],
        "图按章": {},
        "表按章": {},
        "公式按章": {},
        "空条目": [],
        "标题层级": [],       # [(层级, 标题文本, 章号)]
    }

    cur_ch: int | None = None
    cur_heading: str | None = None
    heading_has_body = True

    def close_heading():
        nonlocal cur_heading, heading_has_body
        if cur_heading is not None and not heading_has_body:
            out["空条目"].append(cur_heading)
        cur_heading = None
        heading_has_body = True

    for raw in md.splitlines():
        line = raw.rstrip()
        stripped = line.strip()

        m = CHAPTER_RE.match(stripped)
        if m:
            close_heading()
            cur_ch = int(m.group(1))
            out["章"].setdefault(cur_ch, [])
            out["章标题"][cur_ch] = m.group(2).strip()
            out["节"].setdefault(cur_ch, [])
            out["章内支柱序"].setdefault(cur_ch, [])
            out["图按章"].setdefault(cur_ch, [])
            out["表按章"].setdefault(cur_ch, [])
            out["公式按章"].setdefault(cur_ch, [])
            cur_heading = stripped
            heading_has_body = False
            _collect_anchors(out, stripped, cur_ch, is_landing=True)
            out["标题层级"].append((2, m.group(2).strip(), cur_ch))
            continue

        m = SECTION_RE.match(stripped)
        if m:
            close_heading()
            cur_ch = int(m.group(1))
            out["章"].setdefault(cur_ch, [])
            out["节"].setdefault(cur_ch, [])
            out["章内支柱序"].setdefault(cur_ch, [])
            out["图按章"].setdefault(cur_ch, [])
            out["表按章"].setdefault(cur_ch, [])
            out["公式按章"].setdefault(cur_ch, [])
            # 锚保持出现顺序（串位判定要取每节的"首个"支柱锚）
            anchors = ANCHOR_RE.findall(stripped)
            out["节"][cur_ch].append((f"{m.group(1)}.{m.group(2)}", m.group(3).strip(), anchors))
            cur_heading = stripped
            heading_has_body = False
            _collect_anchors(out, stripped, cur_ch, is_landing=True)
            out["标题层级"].append((3, m.group(3).strip(), cur_ch))
            continue

        m = SUBPOINT_RE.match(stripped)
        if m:
            close_heading()
            cur_heading = stripped
            heading_has_body = False
            _collect_anchors(out, stripped, cur_ch, is_landing=True)
            out["标题层级"].append((4, m.group(2).strip(), cur_ch))
            continue

        if stripped.startswith("#"):
            # 文档大标题等，不参与章节体系
            continue

        if stripped:
            heading_has_body = True
            if cur_ch is not None:
                out["章"][cur_ch].append(stripped)
            _collect_anchors(out, stripped, cur_ch,
                             is_landing=bool(ITEM_RE.match(stripped)))

        for name in FIGURE_RE.findall(stripped):
            n = name.split("|")[-1].strip() if "|" in name else name.strip()
            out["图"].append(n)
            if cur_ch is not None:
                out["图按章"].setdefault(cur_ch, []).append(n)
        for name in TABLE_RE.findall(stripped):
            n = name.strip()
            out["表"].append(n)
            if cur_ch is not None:
                out["表按章"].setdefault(cur_ch, []).append(n)
        for src in FORMULA_RE.findall(stripped):
            out["公式"].append(src.strip())
            if cur_ch is not None:
                out["公式按章"].setdefault(cur_ch, []).append(src.strip())

    close_heading()
    return out


def _collect_anchors(out: dict, line: str, ch: int | None, is_landing: bool = False) -> None:
    for a in ANCHOR_RE.findall(line):
        base = a.split("-")[0]
        rec = out["锚"].setdefault(a if "-" not in a else base, _new_anchor())
        if "-" in a:
            rec["子点"].add(a)
        if ch is not None:
            rec["章"].add(ch)
            if is_landing:
                rec["落点章"].add(ch)
        rec["行"].append(line)
        if ch is not None and base.startswith("P"):
            seq = out["章内支柱序"].setdefault(ch, [])
            if base not in seq:
                seq.append(base)


def parse_file(path: Path | str) -> dict:
    return parse(Path(path).read_text(encoding="utf-8"))


def find_outline(config_dir_parent: Path) -> Path | None:
    """在项目里找大纲：草稿/00_大纲.md。"""
    p = config_dir_parent / "草稿" / "00_大纲.md"
    return p if p.exists() else None
