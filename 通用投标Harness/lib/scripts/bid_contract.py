"""技术标冻结契约的读写零件；只做结构匹配，不代替成稿语义审查。"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

MAP_NAME = "要素大纲对照.json"
FACT_NAME = "事实基线.json"
SNAPSHOT_NAME = "流程冻结.json"


def read_json(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def entries(document, key="elements") -> list[dict]:
    if isinstance(document, list):
        return document
    if isinstance(document, dict):
        return document.get(key, [])
    return []


def technical_clause(clause: dict) -> bool:
    """只排除明确的采购商务事项；交易策略/市场报价仍是技术业务功能。"""
    if clause.get("范围") in ("商务", "附件"):
        return False
    raw = clause.get("规范书原文", clause.get("原文", ""))
    return not re.search(r"履约保证金|响应担保|付款要求|付款方式|税率|电子印章|CA证书|报价覆盖全部费用", raw)


def title_text(title: str) -> str:
    title = re.sub(r"^\s*(?:第[一二三四五六七八九十百\d]+[章节]\s*|\d+(?:[.．]\d+)*[、.．\s]+)", "", title)
    return re.sub(r"[（(](?:[^）)]*分|表格回填[^）)]*|技术方案主容器[^）)]*)[）)]", "", title).strip()


def normalize(title: str) -> str:
    # 标题归一化只有一个实现（覆盖闸的 _norm）；这里只多剥章前缀/分值括注并转小写。
    from check_outline_coverage import _norm
    return _norm(title_text(title)).lower()


@dataclass
class Section:
    title: str
    path: list[str]
    level: int
    line: int
    body: str = ""


def sections(text: str) -> list[Section]:
    lines = text.splitlines()
    result, stack = [], []
    for i, line in enumerate(lines):
        m = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if not m:
            continue
        level, title = len(m[1]), title_text(m[2])
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        end = next((j for j in range(i + 1, len(lines))
                    if (h := re.match(r"^(#{1,6})\s", lines[j])) and len(h[1]) <= level), len(lines))
        result.append(Section(title, [t for _, t in stack], level, i + 1,
                              "\n".join(lines[i + 1:end])))
    return result


def path_matches(expected: list[str], actual: list[str]) -> bool:
    """允许省略章根标题；不以相似度把不同小节当成同一响应。"""
    a, b = [normalize(x) for x in expected], [normalize(x) for x in actual]
    return bool(a) and len(a) <= len(b) and a == b[-len(a):]


def location(element: dict) -> tuple[str, list[str]]:
    loc = element.get("主响应位置", {})
    if isinstance(loc, str):
        return element.get("草稿", ""), [s.strip() for s in re.split(r"[/>＞]", loc) if s.strip()]
    path = loc.get("标题路径", [])
    if isinstance(path, str):
        path = [s.strip() for s in re.split(r"[/>＞]", path) if s.strip()]
    return loc.get("草稿", ""), path


def draft_files(root: Path) -> list[Path]:
    cfg = read_json(root / "config/项目配置.json", {})
    directory = root / cfg.get("草稿目录", "草稿")
    return [p for p in sorted(directory.glob("*.md")) if not p.name.startswith(("_", "~"))]


def find_section(root: Path, element: dict) -> tuple[Path | None, Section | None]:
    name, path = location(element)
    files = draft_files(root)
    if name:
        files = [f for f in files if f.name == Path(name).name]
    texts = {f: sections(f.read_text(encoding="utf-8")) for f in files}
    hits = [(f, s) for f in files for s in texts[f] if path_matches(path, s.path)]
    if not hits and len(path) > 1:
        # 分章草稿不含章根标题（章标题由框架一级标题提供），大纲路径却以章根开头；
        # 按草稿名（缺省时按路径根=章标题）锁定该章草稿，去掉章根再匹配。
        cfg = read_json(root / "config/项目配置.json", {})
        def owns(c):
            if name:
                return Path(c.get("draft", "")).name == Path(name).name
            return normalize(c.get("标题", "")) == normalize(path[0])
        chap = next((c for c in cfg.get("章节", {}).values() if owns(c)), {})
        if chap and normalize(chap.get("标题", "")) == normalize(path[0]):
            own = [f for f in files if f.name == Path(chap.get("draft", "")).name]
            hits = [(f, s) for f in own for s in texts[f] if path_matches(path[1:], s.path)]
    return hits[0] if len(hits) == 1 else (None, None)


def validate_mapping(document, outline: str) -> list[str]:
    items, errors, seen = entries(document), [], set()
    if not items:
        return ["要素大纲对照为空，请在大纲审查时补齐技术要素"]
    heads = sections(outline)
    for item in items:
        ident = item.get("要素ID", "")
        if not ident or ident in seen:
            errors.append(f"要素ID缺失或重复：{ident}")
        seen.add(ident)
        _, path = location(item)
        if sum(path_matches(path, h.path) for h in heads) != 1:
            errors.append(f"{ident}：主响应位置须唯一对应冻结大纲标题：{' / '.join(path)}")
    return errors


def seed_mapping(root: Path, outline: str) -> dict:
    """产生可编辑候选，不臆造招标原文编号；未定位项留给两次大纲审确定。"""
    heads, rows = sections(outline), []
    cfg = read_json(root / "config/项目配置.json", {})
    chapters = list(cfg.get("章节", {}).values())

    def add(name, quote, source, number="", kind="机制应答"):
        candidates = [h for h in heads if normalize(name) == normalize(h.title)]
        h = candidates[-1] if candidates else None
        chapter = next((c for c in chapters if h and normalize(c.get("标题", "")) == normalize(h.path[0])), {})
        ident = "E-" + hashlib.sha256(f"{source}|{number}|{name}|{quote}".encode()).hexdigest()[:10]
        rows.append({"要素ID": ident, "来源": source, "原文编号": number,
                     "原文摘句": quote, "名称": name,
                     "主响应位置": {"草稿": chapter.get("draft", ""), "标题路径": h.path if h else []},
                     "证据位置": [], "应答类型": kind})

    for module in entries(read_json(root / "config/需求清单.json", [])):
        for child in module.get("功能子项", []):
            add(child.get("name", ""), child.get("desc", ""), "技术条款：config/需求清单.json")
    for chapter in chapters:
        for name in chapter.get("评分项标题", []):
            if not any(row["名称"] == name for row in rows):
                add(name, name, "技术评分：config/项目配置.json", kind="声明承诺")
    # 点对点是技术义务的另一种主响应载体，允许多条原文共享一个标题，
    # 用原文编号定位条目，避免为每条要求另造标题。
    point_head = next((h for h in heads if "点对点" in h.title or "逐条应答" in h.title), None)
    p2p = read_json(root / "config/点对点应答清单.json", {})
    for clause in p2p.get("条款", []):
        if not technical_clause(clause):
            continue
        number, quote = clause.get("条款编号", ""), clause.get("规范书原文", "")
        add(number, quote, "技术条款：config/点对点应答清单.json", number)
        if point_head:
            rows[-1]["主响应位置"]["标题路径"] = point_head.path
        rows[-1]["点对点"] = True
    # 不带点对点材料的项目也须保留已提取的技术约束，不仅生成软件功能树。
    constraints = read_json(root / "config/项目约束.json", {})
    for c in entries(constraints, "constraints"):
        quote = c.get("quote", "")
        if quote and not any(quote in row["原文摘句"] for row in rows) and technical_clause({"原文": quote}):
            add(c.get("subject") or c.get("value", "")[:40], quote,
                "技术约束：config/项目约束.json", str(c.get("id", "")))
    return {"version": 1, "说明": "候选映射；请对照招标原文补原文编号、★技术条款及未定位项后冻结", "elements": rows}


def render_views(root: Path, mapping, facts):
    lines = ["# 技术标评审索引", "", "| 要素ID | 原文编号 | 要素 | 主响应位置 |", "|---|---|---|---|"]
    for e in entries(mapping):
        name, path = location(e)
        cells = [e.get("要素ID", ""), e.get("原文编号", ""), e.get("名称", e.get("原文摘句", "")),
                 name + " / " + " / ".join(path)]
        lines.append("| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in cells) + " |")
    (root / "config/评审索引表.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    lines = ["# 事实基线", "", "> 由事实基线.json生成；修改真源后重新冻结。", ""]
    for f in entries(facts, "facts"):
        lines += [f"## {f.get('事实ID', '')} {f.get('主体', '')}",
                  f"{f.get('比较符', '=')} {f.get('值', '')}{f.get('单位', '')}",
                  f"依据：{f.get('来源', '')}；适用条件：{f.get('适用条件', '')}；阶段：{f.get('阶段', '')}", ""]
    (root / "config/事实基线.md").write_text("\n".join(lines), encoding="utf-8")
