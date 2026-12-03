"""`bib/kb/<key>/notes.md` 的约定与解析（W10-B）。

固定七个标题（任意级别的 Markdown 标题，标题文字以这些词开头即可，例如 `## 可引句（≤ 15 词）`）：

    问题 / 方法 / 数据 / 指标 / 关键数字 / 与本文主张的关系 / 可引句

- 前六节是**用自己的话**写的笔记（不许整段抄原文）；去掉 HTML 注释后为空 = 这一节没写。
- 「可引句」一行一条，形如 `- "<原句>" (<页码或节号>)`：引号可用 "…" “…” 「…」『…』，
  定位可用半角或全角括号，例如 `(p.3 §2)`、`(abstract)`、`（§IV-B）`。**每句 ≤ 15 词**
  （英文按词、汉字按字计，偏严）。可引句可以为空（真没有值得原样引的句子）。

本模块只读文本、不碰盘。`check_kb` 判 `kb_note_incomplete` / `kb_quote_too_long` /
`kb_quote_malformed`，`bib_confirm` / `check_bib` 按定位找 `support_from_kb` 指向的那一句。

**逐字比较的口径**（W10-D，`normalize_quote_text`）：NFC + 压空白（换行、制表、连续空格都算一个空格，首尾去掉）；
别的一律不放宽（大小写、标点、连字符、省略号都要一样）。`quote_digest` 就是这个规范形的 sha256，
所以「空白不同、字一样」的两句摘要相同。
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field

__all__ = [
    "REQUIRED_HEADINGS",
    "QUOTE_HEADING",
    "QUOTE_MAX_WORDS",
    "Quote",
    "Notes",
    "count_words",
    "normalize_location",
    "normalize_quote_text",
    "quote_digest",
    "parse_notes",
    "find_quote",
    "find_quote_by_digest",
    "template",
]

REQUIRED_HEADINGS: tuple[str, ...] = ("问题", "方法", "数据", "指标", "关键数字", "与本文主张的关系", "可引句")
QUOTE_HEADING = "可引句"
#: 可引句上限（W10 计划 §W10-B-3；合理使用：只引短句，不抄段落）。
QUOTE_MAX_WORDS = 15

_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_ITEM_RE = re.compile(r"^\s*[-*+]\s+(.*\S)\s*$")
_QUOTE_ITEM_RE = re.compile(
    r"^(?P<open>[\"“「『])(?P<text>.+?)(?P<close>[\"”」』])\s*[（(]\s*(?P<loc>[^()（）]+?)\s*[)）]\s*$"
)
_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:[.'’\-][A-Za-z0-9]+)*|[㐀-鿿豈-﫿]")


def count_words(text: str) -> int:
    """词数：英文/数字按词（连字符、撇号、小数点连成一个词），每个汉字算一个词（偏严）。"""
    return len(_WORD_RE.findall(unicodedata.normalize("NFKC", text or "")))


def normalize_location(s: str | None) -> str:
    """定位的规范形：NFKC（全角转半角）+ 压空白。`p.3  §2` 与 `p.3 §2` 相同。"""
    return " ".join(unicodedata.normalize("NFKC", s or "").split())


def normalize_quote_text(text: str | None) -> str:
    """逐字比较的规范形（W10-D）：NFC + 压空白。只放宽空白，别的都不放宽。"""
    return " ".join(unicodedata.normalize("NFC", text or "").split())


def quote_digest(text: str) -> str:
    """可引句的摘要（`support_from_kb.quote_sha256`）：`normalize_quote_text` 之后的 sha256。"""
    return hashlib.sha256(normalize_quote_text(text).encode("utf-8")).hexdigest()


@dataclass
class Quote:
    text: str
    location: str
    line: int

    @property
    def words(self) -> int:
        return count_words(self.text)

    @property
    def digest(self) -> str:
        return quote_digest(self.text)


@dataclass
class Notes:
    present: list[str] = field(default_factory=list)          # 出现了的固定标题（按固定顺序）
    sections: dict[str, str] = field(default_factory=dict)    # 标题 → 正文（去 HTML 注释）
    quotes: list[Quote] = field(default_factory=list)
    malformed: list[tuple[int, str]] = field(default_factory=list)   # (行号, 原样行)

    @property
    def missing(self) -> list[str]:
        return [h for h in REQUIRED_HEADINGS if h not in self.present]

    @property
    def empty(self) -> list[str]:
        """前六节里正文为空的（「可引句」允许为空）。"""
        return [h for h in REQUIRED_HEADINGS
                if h != QUOTE_HEADING and h in self.present and not self.sections.get(h, "").strip()]

    @property
    def complete(self) -> bool:
        return not self.missing and not self.empty


def _heading_name(text: str) -> str | None:
    t = unicodedata.normalize("NFKC", text).strip()
    # 长的先比：「与本文主张的关系」不会被别的前缀抢走
    for name in sorted(REQUIRED_HEADINGS, key=len, reverse=True):
        if t.startswith(name):
            return name
    return None


def parse_notes(text: str) -> Notes:
    """解析 notes.md。HTML 注释（模板里的提示）不算正文，也不参与可引句解析；行号保持原文行号。"""
    # 注释换成等行数的空行，行号不漂
    masked = _COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text or "")
    notes = Notes()
    current: str | None = None
    body: dict[str, list[str]] = {}
    for lineno, ln in enumerate(masked.split("\n"), start=1):
        m = _HEADING_RE.match(ln)
        if m:
            name = _heading_name(m.group(2))
            current = name
            if name is not None and name not in body:
                body[name] = []
            continue
        if current is None:
            continue
        body[current].append(ln)
        if current == QUOTE_HEADING:
            item = _ITEM_RE.match(ln)
            if not item:
                continue
            qm = _QUOTE_ITEM_RE.match(item.group(1))
            if qm and qm.group("text").strip() and len(normalize_location(qm.group("loc"))) >= 2:
                notes.quotes.append(Quote(text=qm.group("text").strip(),
                                          location=normalize_location(qm.group("loc")), line=lineno))
            else:
                notes.malformed.append((lineno, ln.strip()))
    notes.present = [h for h in REQUIRED_HEADINGS if h in body]
    notes.sections = {h: "\n".join(body[h]).strip() for h in notes.present}
    return notes


def find_quote(notes: Notes, location: str) -> Quote | None:
    """定位（规范化后）相同的第一条可引句。"""
    loc = normalize_location(location)
    for q in notes.quotes:
        if q.location == loc:
            return q
    return None


def find_quote_by_digest(notes: Notes, digest: str, location: str | None = None) -> Quote | None:
    """摘要（`quote_digest`）等于 `digest` 的可引句：定位也相同的优先，否则第一条（W10-D 回填 `quote` 用）。"""
    hits = [q for q in notes.quotes if q.digest == digest]
    if not hits:
        return None
    loc = normalize_location(location) if location else None
    return next((q for q in hits if q.location == loc), hits[0])


def template(key: str, title: str = "") -> str:
    """新笔记的模板：七个标题 + 提示注释（注释不算正文，没填的节仍判「空」）。"""
    hint = {
        "问题": "这篇要解决什么问题（用自己的话，1–3 句）",
        "方法": "核心做法（模型/算法/流程），不抄摘要",
        "数据": "数据集、时间范围、地区、规模",
        "指标": "评价指标与对照口径",
        "关键数字": "与本稿相关的数字，每个带页码/表号，如：MAPE 3.1%（Table 4, p.7）",
        "与本文主张的关系": "支持/对照/反驳本稿哪条主张（C1…），差在哪",
        "可引句": '每行一条：- "≤ 15 词的原句" (p.X §Y)；没有就留空',
    }
    lines = [f"# {key}" + (f" · {title}" if title else ""), ""]
    for h in REQUIRED_HEADINGS:
        lines += [f"## {h}", f"<!-- {hint[h]} -->", ""]
    return "\n".join(lines)
