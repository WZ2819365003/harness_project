#!/usr/bin/env python3
"""文献防火墙的**纯函数层**（切片 2 §3E / §6E / §7E / §7H-19；设计稿 §3.3）。

脚本（`verify_bib` / `check_bib` / `bib_confirm` / `build_citation_candidates` / `check_citations`）
都只经这一份代码解释 bib、身份比对与论断摘要——同一条文献被两套规则各算一遍摘要，
`identity_record_stale` 就会凭空冒出来或凭空消失。本模块**不联网、不写盘**（`insert_field`
只返回新文本，写盘由调用方在项目锁内做）。

六块：

1. **读 bib**：`bibtexparser` v2；重复键与解析失败分开报（`key_duplicate` ≠ `bib_parse_error`）；
   必填字段表按类型（`REQUIRED_FIELDS`，`a|b` = 任一即可）。
2. **规范化与 `entry_digest`**：LaTeX → 文本（pylatexenc）→ 去重音 → 小写 → 去标点；
   摘要 = `sha256(canonical_json({title, authors(全体作者姓), year, container, doi}))`。
3. **身份比对**（`MATCHER_VERSION`）：远端记录（Crossref work / DataCite doi）归一成 `RemoteWork`；
   `compare()` 给出 `matched` 六项；`decide_doi()`（已有 DOI：逐字段比对 → verified / conflict /
   无法比对时 unverified）与 `decide_search()`（无 DOI：召回 title ≥ 0.9；**自动核定**需唯一候选 ∧
   title ≥ 0.95 ∧ 首作者姓 ∧ 年份 ∧ 出版物类型 ∧ `container_identity_match`）。
4. **正文引用**：`\\cite` 族键收集（去注释后；复用 `tex_kit.parse.mask_comments`）；
   `[bib:key p.X §Y]` 标记；断句；比较性词表；候选论断抽取（`build_citation_candidates` 与
   `check_citations` 共用，保证两边 `claim_digest` 同口径）。
5. **定位表与人工确认文件**：`config/positioning.md` 表格行；`bib/confirmations/<key>.txt` 的
   「姓名/日期/材料/论断/定位/原文」格式；代理名识别（只用于如实记录 `by_agent`，不设门禁）与确认来源计数。
6. **小工具**：`canonical_json`、`sha256_*`、schema 校验器（本地 registry，不联网）、`insert_field`
   （只插一行 `doi = {…},`，其余字节原样）。
"""
from __future__ import annotations

import difflib
import hashlib
import html
import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Sequence

from tex_kit.parse import mask_comments, strip_non_prose

__all__ = [
    "MATCHER_VERSION",
    "LEXICON_VERSION",
    "RECALL_THRESHOLD",
    "AUTO_TITLE_THRESHOLD",
    "AGENT_NAMES",
    "COMPARATIVE_TERMS",
    "REQUIRED_FIELDS",
    "BibEntry",
    "BibProblem",
    "BibFile",
    "BibEditError",
    "parse_bib_text",
    "read_bib",
    "missing_required",
    "latex_to_text",
    "norm_text",
    "split_authors",
    "family_name",
    "author_families",
    "first_author_family",
    "entry_year",
    "entry_title",
    "container_of",
    "norm_doi",
    "entry_digest",
    "title_score",
    "container_stems",
    "container_identity",
    "bib_type_class",
    "remote_type_class",
    "RemoteWork",
    "crossref_work",
    "datacite_work",
    "compare",
    "Decision",
    "decide_doi",
    "decide_search",
    "CiteRef",
    "collect_cite_keys",
    "BibMarker",
    "find_bib_markers",
    "normalize_claim",
    "claim_digest",
    "normalize_location",
    "split_sentences",
    "Candidate",
    "extract_candidates",
    "PositioningRow",
    "parse_positioning",
    "ClaimDecl",
    "Confirmation",
    "parse_confirmation",
    "is_agent_name",
    "confirmer_by_agent",
    "confirmation_counts",
    "confirmation_path",
    "resolve_material",
    "load_confirmation",
    "find_claim_support",
    "insert_field",
    "CROSSREF_API",
    "DATACITE_API",
    "crossref_work_url",
    "datacite_doi_url",
    "crossref_search_url",
    "cache_name",
    "response_sha256",
    "remote_from_envelope",
    "comparative_terms",
    "canonical_json",
    "sha256_bytes",
    "sha256_file",
    "schema_errors",
]

#: 匹配器版本。改了规范化、阈值、缩写表、类型映射中任何一处都要升——
#: `check_bib` 对自动核定记录按它判 `identity_record_stale`（旧规则下的「verified」不再作数）。
MATCHER_VERSION = "2e.1"
#: 比较性词表版本（写进 `citation_candidates.json`，不是状态字段）。
LEXICON_VERSION = "2e.1"

#: 召回阈值：title 相似度 ≥ 0.9 才算候选（§6E-25 / 第 1 轮裁决 13：0.9 是召回，不是核定）。
RECALL_THRESHOLD = 0.9
#: 自动核定阈值：唯一候选且 title ≥ 0.95（其余四项另判）。
AUTO_TITLE_THRESHOLD = 0.95

#: 代理名词表：确认人名字含这些词元（大小写不敏感，按词元判：`opus5`、`Claude Opus`、`AI助手` 都算）→ 记
#: `verified_by.by_agent: true`。**只是来源记录，不是门禁**（用户 2026-09-23 决定：idea 与实验由作者本人完成时，
#: agent 起草文献确认可以；原 §6E-27「确认人不得是代理名」废止）。按词元而不是子串：`Aidan`、`Kai Li`、`Abbot` 不算。
AGENT_NAMES = frozenset({"opus", "codex", "agent", "ai", "bot", "claude", "gpt"})

#: 比较性词表（§7E-15）。允许屈折变化（outperforms / lacked / failing …）。
COMPARATIVE_TERMS: tuple[str, ...] = (
    "outperform", "superior", "unlike", "lacks", "fails", "cannot", "first", "only",
    "novel", "better than", "worse than",
)
_COMPARATIVE_RE = re.compile(
    r"\b(outperform(?:s|ed|ing)?|superior|unlike|lack(?:s|ed|ing)?|fail(?:s|ed|ing)?|cannot"
    r"|first|only|novel|better\s+than|worse\s+than)\b",
    re.IGNORECASE,
)

#: 必填字段表（§3E）。元组里每一项是一个「要求」：`("institution", "howpublished")` = 任一即可。
REQUIRED_FIELDS: dict[str, tuple[tuple[str, ...], ...]] = {
    "article": (("author",), ("title",), ("journal",), ("year",)),
    "inproceedings": (("author",), ("title",), ("booktitle",), ("year",)),
    "conference": (("author",), ("title",), ("booktitle",), ("year",)),
    "proceedings": (("title",), ("year",)),
    "book": (("author", "editor"), ("title",), ("publisher",), ("year",)),
    "inbook": (("author", "editor"), ("title",), ("chapter", "pages"), ("publisher",), ("year",)),
    "incollection": (("author",), ("title",), ("booktitle",), ("publisher",), ("year",)),
    "phdthesis": (("author",), ("title",), ("school",), ("year",)),
    "mastersthesis": (("author",), ("title",), ("school",), ("year",)),
    "techreport": (("title",), ("institution", "howpublished"), ("year",), ("url", "note")),
    "misc": (("title",), ("institution", "howpublished"), ("year",), ("url", "note")),
    "online": (("title",), ("institution", "howpublished", "organization"), ("year",), ("url", "note")),
    "manual": (("title",), ("institution", "organization", "howpublished"), ("year",), ("url", "note")),
    "standard": (("title",), ("institution", "organization", "howpublished"), ("year",), ("url", "note")),
    "unpublished": (("author",), ("title",), ("note",)),
}
_DEFAULT_REQUIRED: tuple[tuple[str, ...], ...] = (("title",), ("year",))


# ——————————————————————————— 1. 读 bib ———————————————————————————

@dataclass
class BibEntry:
    key: str
    type: str                       # 小写：article / inproceedings / …
    fields: dict[str, str]          # 字段名小写 → 去外层括号后的值
    line: int                       # 1 起
    raw: str = ""

    def get(self, name: str) -> str:
        return (self.fields.get(name) or "").strip()


@dataclass
class BibProblem:
    kind: str                       # "parse_error" | "duplicate"
    line: int
    key: str | None
    message: str


@dataclass
class BibFile:
    text: str
    entries: list[BibEntry] = field(default_factory=list)
    problems: list[BibProblem] = field(default_factory=list)

    @property
    def by_key(self) -> dict[str, BibEntry]:
        """键 → **第一次出现**的条目（重复键由 `problems` 报，不在这里静默覆盖）。"""
        out: dict[str, BibEntry] = {}
        for e in self.entries:
            out.setdefault(e.key, e)
        return out

    @property
    def parse_errors(self) -> list[BibProblem]:
        return [p for p in self.problems if p.kind == "parse_error"]

    @property
    def duplicates(self) -> list[BibProblem]:
        return [p for p in self.problems if p.kind == "duplicate"]


class BibEditError(RuntimeError):
    """回填字段后重解析，发现除目标字段外还有别的东西变了——拒绝写。"""


def parse_bib_text(text: str) -> BibFile:
    """解析 bib 文本。bibtexparser 的解析告警走 logging，这里临时压掉（问题由 `problems` 报）。"""
    import bibtexparser
    from bibtexparser.model import DuplicateBlockKeyBlock, ParsingFailedBlock

    logger = logging.getLogger("bibtexparser")
    old = logger.level
    logger.setLevel(logging.CRITICAL)
    try:
        lib = bibtexparser.parse_string(text)
    finally:
        logger.setLevel(old)

    out = BibFile(text=text)
    for e in lib.entries:
        out.entries.append(BibEntry(
            key=e.key,
            type=e.entry_type.lower(),
            fields={f.key.lower(): ("" if f.value is None else str(f.value)) for f in e.fields},
            line=int(e.start_line) + 1,
            raw=e.raw or "",
        ))
    for b in lib.failed_blocks:
        line = int(getattr(b, "start_line", 0) or 0) + 1
        if isinstance(b, DuplicateBlockKeyBlock):
            out.problems.append(BibProblem(
                kind="duplicate", line=line, key=b.key,
                message=f"键 {b.key} 重复定义（第 {line} 行）",
            ))
        else:
            err = getattr(b, "error", None)
            detail = f"{type(err).__name__}: {err}" if err else type(b).__name__
            if isinstance(b, ParsingFailedBlock) and not str(err or "").strip():
                detail = "条目语法错误（括号不配对或意外到达文件末尾）"
            out.problems.append(BibProblem(kind="parse_error", line=line, key=None, message=detail))
    out.entries.sort(key=lambda e: e.line)
    out.problems.sort(key=lambda p: p.line)
    return out


def read_bib(path: Path) -> BibFile:
    return parse_bib_text(Path(path).read_text(encoding="utf-8"))


def missing_required(entry: BibEntry) -> list[str]:
    """缺的必填要求（`"institution|howpublished"` 形式）。空串算缺。"""
    reqs = REQUIRED_FIELDS.get(entry.type, _DEFAULT_REQUIRED)
    return ["|".join(alts) for alts in reqs if not any(entry.get(a) for a in alts)]


# ——————————————————————————— 2. 规范化与摘要 ———————————————————————————

_TAG_RE = re.compile(r"<[^>]+>")
_NON_WORD_RE = re.compile(r"[^\w]+", re.UNICODE)


@lru_cache(maxsize=4096)
def latex_to_text(s: str) -> str:
    """LaTeX 片段 → Unicode 文本（`{\\'\\i}` → í，`\\&` → &，去花括号）。解析失败退回去括号原文。"""
    if not s:
        return ""
    try:
        from pylatexenc.latex2text import LatexNodes2Text

        out = LatexNodes2Text(math_mode="text").latex_to_text(s)
    except Exception:  # noqa: BLE001 —— 规范化不能因一个怪字符串让整个闸 error
        out = s.replace("{", "").replace("}", "")
    return " ".join(out.split())


def _strip_accents(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))


def norm_text(s: str | None, *, latex: bool = True) -> str:
    """小写、去重音、去标点、压空白。`latex=False` 用于远端（Crossref 可能带 HTML 标签与实体）。"""
    if not s:
        return ""
    t = latex_to_text(s) if latex else html.unescape(_TAG_RE.sub(" ", s))
    t = _strip_accents(t).lower().replace("_", " ")
    return " ".join(_NON_WORD_RE.sub(" ", t).split())


def _split_top_level(s: str, sep_re: re.Pattern[str]) -> list[str]:
    """按分隔符切，但不切花括号里面的（`{Barnes and Noble}` 是一个机构名）。"""
    parts: list[str] = []
    depth, start, i = 0, 0, 0
    while i < len(s):
        ch = s[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        elif depth == 0:
            m = sep_re.match(s, i)
            if m:
                parts.append(s[start:i])
                start = i = m.end()
                continue
        i += 1
    parts.append(s[start:])
    return [p.strip() for p in parts if p.strip()]


_AND_RE = re.compile(r"\s+and\s+", re.IGNORECASE)


def split_authors(value: str) -> list[str]:
    """`author` 字段 → 作者列表（原始 LaTeX）。`and others` 去掉。"""
    return [a for a in _split_top_level(value or "", _AND_RE) if a.lower() != "others"]


def family_name(author: str) -> str:
    """一个作者的姓（规范化后）。`{机构名}` 整体算姓；`Last, First` 取逗号前；`First Last` 取末词。"""
    a = author.strip()
    if a.startswith("{") and a.endswith("}") and a.count("{") == 1:
        return norm_text(a)
    parts = _split_top_level(a, re.compile(r","))
    if len(parts) >= 2:
        return norm_text(parts[0])
    words = _split_top_level(a, re.compile(r"\s+"))
    return norm_text(words[-1]) if words else ""


def author_families(entry: BibEntry) -> list[str]:
    raw = entry.get("author") or entry.get("editor")
    return [f for f in (family_name(a) for a in split_authors(raw)) if f]


def first_author_family(entry: BibEntry) -> str | None:
    fams = author_families(entry)
    return fams[0] if fams else None


_YEAR_RE = re.compile(r"(1[5-9]\d\d|20\d\d|21\d\d)")


def entry_year(entry: BibEntry) -> int | None:
    m = _YEAR_RE.search(entry.get("year") or entry.get("date"))
    return int(m.group(1)) if m else None


def entry_title(entry: BibEntry) -> str:
    """bib 题名的纯文本（用于检索与显示；不做小写/去标点）。"""
    return latex_to_text(entry.get("title"))


_CONTAINER_FIELDS = ("journal", "journaltitle", "booktitle", "institution", "publisher",
                     "howpublished", "school", "organization")


def container_of(entry: BibEntry) -> str | None:
    for f in _CONTAINER_FIELDS:
        v = entry.get(f)
        if v:
            return v
    return None


_DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
_DOI_SHAPE_RE = re.compile(r"^10\.\d{4,9}/\S+$")


def norm_doi(s: str | None) -> str | None:
    """DOI 规范形：去 `https://doi.org/` / `doi:` 前缀，小写。空 → None。"""
    if not s:
        return None
    t = _DOI_PREFIX_RE.sub("", s.strip()).strip()
    return t.lower() or None


def canonical_json(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def entry_digest(entry: BibEntry) -> str:
    """身份记录绑定的条目摘要（§6E-26）：规范化 title / 全体作者姓 / 年份 / container / doi。

    改题名一个词、换作者、改年份、换刊名、改 DOI → 摘要变 → `identity_record_stale`。
    改 `pages`/`volume`/`note` 这类不影响身份的字段不变。
    """
    payload = {
        "title": norm_text(entry.get("title")),
        "authors": author_families(entry),
        "year": entry_year(entry),
        "container": norm_text(container_of(entry)),
        "doi": norm_doi(entry.get("doi")),
    }
    return sha256_bytes(canonical_json(payload))


def title_score(a: str, b: str) -> float:
    """两个**已规范化**题名的相似度（difflib）。"""
    if not a or not b:
        return 0.0
    return round(difflib.SequenceMatcher(None, a, b, autojunk=False).ratio(), 4)


# —— 出版物名同一性（§7E-13）——

#: 词干表：全称与缩写（ISO 4 常见）归到同一词干，两边都归一再比。**有歧义的缩写不进表**
#: （宁可转人工，也不猜）。改表 = 升 `MATCHER_VERSION`。
_STEM_TABLE: dict[str, tuple[str, ...]] = {
    "int": ("international", "int", "intl"),
    "j": ("journal", "j", "jour"),
    "trans": ("transactions", "transaction", "trans"),
    "proc": ("proceedings", "proceeding", "proc"),
    "conf": ("conference", "conf"),
    "adv": ("advances", "adv"),
    "inf": ("information", "inf"),
    "inform": ("informatics", "inform"),
    "process": ("processing", "process"),
    "syst": ("systems", "system", "syst", "sys"),
    "sci": ("science", "sciences", "sci"),
    "eng": ("engineering", "eng"),
    "res": ("research", "res"),
    "rev": ("review", "reviews", "rev"),
    "lett": ("letters", "lett"),
    "appl": ("applications", "application", "applied", "appl"),
    "electr": ("electrical", "electric", "electr"),
    "forecast": ("forecasting", "forecast"),
    "stat": ("statistics", "statistical", "stat"),
    "ann": ("annals", "ann"),
    "am": ("american", "am"),
    "assoc": ("association", "assoc"),
    "mach": ("machine", "mach"),
    "learn": ("learning", "learn"),
    "comput": ("computing", "computer", "computers", "computational", "computation", "comput"),
    "soc": ("society", "soc"),
    "math": ("mathematics", "mathematical", "math"),
    "oper": ("operations", "operational", "oper"),
    "manag": ("management", "manag"),
    "intell": ("intelligence", "intelligent", "intell"),
    "artif": ("artificial", "artif"),
    "sustain": ("sustainable", "sustainability", "sustain"),
    "renew": ("renewable", "renew"),
    "technol": ("technology", "technologies", "technol"),
    "ind": ("industrial", "industry", "ind"),
    "sol": ("solar", "sol"),
    "sel": ("selected", "sel"),
    "top": ("topics", "top"),
    "obs": ("observations", "obs"),
    "sens": ("sensing", "sens"),
    "neural": ("neural", "neur"),
}
_STEM_OF: dict[str, str] = {form: stem for stem, forms in _STEM_TABLE.items() for form in forms}
_STOPWORDS = frozenset({"of", "the", "and", "on", "in", "for", "a", "an", "at", "to"})


def container_stems(name: str | None, *, latex: bool = True) -> tuple[str, ...]:
    """出版物名 → 词干序列：小写、去标点、`&`→and、去虚词、缩写/全称归同一词干。"""
    if not name:
        return ()
    t = latex_to_text(name) if latex else html.unescape(_TAG_RE.sub(" ", name))
    t = _strip_accents(t).lower().replace("&", " and ")
    words = _NON_WORD_RE.sub(" ", t).split()
    return tuple(_STEM_OF.get(w, w) for w in words if w not in _STOPWORDS)


def container_identity(bib_container: str | None, remote_names: Sequence[str]) -> bool | None:
    """规范化后相等（任一远端名：全称或短名）→ True；两边都有但都不等 → False；缺一边 → None。"""
    mine = container_stems(bib_container)
    theirs = [container_stems(n, latex=False) for n in remote_names if n]
    theirs = [t for t in theirs if t]
    if not mine or not theirs:
        return None
    return any(mine == t for t in theirs)


def _container_fuzzy(bib_container: str | None, remote_names: Sequence[str]) -> bool | None:
    mine = norm_text(bib_container)
    theirs = [norm_text(n, latex=False) for n in remote_names if n]
    theirs = [t for t in theirs if t]
    if not mine or not theirs:
        return None
    return max(title_score(mine, t) for t in theirs) >= 0.9


# —— 出版物类型（journal / proceedings / book / …）——

_BIB_TYPE_CLASS = {
    "article": "journal",
    "inproceedings": "proceedings", "conference": "proceedings", "proceedings": "proceedings",
    "book": "book", "inbook": "book", "incollection": "book",
    "phdthesis": "thesis", "mastersthesis": "thesis",
    "techreport": "report",
    "standard": "standard",
    "misc": "other", "online": "other", "manual": "other", "unpublished": "other",
}
_REMOTE_TYPE_CLASS = {
    # Crossref `type`
    "journal-article": "journal",
    "proceedings-article": "proceedings", "proceedings": "proceedings",
    "book": "book", "book-chapter": "book", "monograph": "book", "edited-book": "book",
    "reference-book": "book", "book-part": "book", "book-section": "book", "book-set": "book",
    "book-series": "book", "reference-entry": "book",
    "dissertation": "thesis",
    "report": "report", "report-component": "report", "report-series": "report",
    "standard": "standard", "standard-series": "standard",
    "posted-content": "other", "dataset": "other", "other": "other",
    # DataCite `resourceTypeGeneral`（小写）
    "journalarticle": "journal",
    "conferencepaper": "proceedings", "conferenceproceeding": "proceedings",
    "bookchapter": "book",
    "report": "report",
    "preprint": "other", "text": "other", "software": "other",
}


def bib_type_class(t: str) -> str | None:
    return _BIB_TYPE_CLASS.get((t or "").lower())


def remote_type_class(t: str | None) -> str | None:
    return _REMOTE_TYPE_CLASS.get((t or "").lower()) if t else None


# ——————————————————————————— 3. 身份比对 ———————————————————————————

@dataclass
class RemoteWork:
    source: str                     # "crossref" | "datacite"
    doi: str | None
    titles: list[str]               # 远端题名（含「题名: 副题名」拼接形）
    first_author: str | None        # 规范化后的首作者姓
    years: list[int]
    containers: list[str]           # 全称 + 短名（原文，未规范化）
    type_raw: str | None

    @property
    def type_class(self) -> str | None:
        return remote_type_class(self.type_raw)

    @property
    def display_title(self) -> str:
        return self.titles[0] if self.titles else ""


def _date_year(obj: Any) -> int | None:
    try:
        y = obj["date-parts"][0][0]
    except (KeyError, IndexError, TypeError):
        return None
    return y if isinstance(y, int) else None


def crossref_work(message: dict[str, Any]) -> RemoteWork:
    """Crossref `works/<doi>` 的 `message`，或 `works?query…` 的一个 `items[i]`。"""
    titles = [t for t in (message.get("title") or []) if isinstance(t, str) and t.strip()]
    subtitles = [t for t in (message.get("subtitle") or []) if isinstance(t, str) and t.strip()]
    if titles and subtitles:
        titles = titles + [f"{titles[0]}: {subtitles[0]}"]
    authors = [a for a in (message.get("author") or []) if isinstance(a, dict)]
    first = next((a for a in authors if a.get("sequence") == "first"), authors[0] if authors else None)
    first_family = None
    if first is not None:
        first_family = norm_text(first.get("family") or first.get("name"), latex=False) or None
    years: list[int] = []
    for k in ("issued", "published", "published-print", "published-online"):
        y = _date_year(message.get(k))
        if y is not None and y not in years:
            years.append(y)
    containers = [c for c in (message.get("container-title") or []) + (message.get("short-container-title") or [])
                  if isinstance(c, str) and c.strip()]
    type_raw = message.get("type")
    if not containers and remote_type_class(type_raw) in ("book", "report", "standard", "thesis"):
        pub = message.get("publisher")
        if isinstance(pub, str) and pub.strip():
            containers = [pub]
    return RemoteWork(source="crossref", doi=norm_doi(message.get("DOI")), titles=titles,
                      first_author=first_family, years=years, containers=containers, type_raw=type_raw)


def datacite_work(doc: dict[str, Any]) -> RemoteWork:
    """DataCite `dois/<doi>` 响应（JSON:API：`data.attributes`）。"""
    a = ((doc or {}).get("data") or {}).get("attributes") or {}
    titles = [t.get("title") for t in (a.get("titles") or []) if isinstance(t, dict) and t.get("title")]
    creators = [c for c in (a.get("creators") or []) if isinstance(c, dict)]
    first_family = None
    if creators:
        c = creators[0]
        fam = c.get("familyName") or (c.get("name") or "").split(",")[0]
        first_family = norm_text(fam, latex=False) or None
    years: list[int] = []
    py = a.get("publicationYear")
    try:
        if py is not None:
            years.append(int(py))
    except (TypeError, ValueError):
        pass
    for d in a.get("dates") or []:
        if isinstance(d, dict) and d.get("dateType") in ("Issued", "Available"):
            m = _YEAR_RE.match(str(d.get("date") or ""))
            if m and int(m.group(1)) not in years:
                years.append(int(m.group(1)))
    containers: list[str] = []
    cont = a.get("container") or {}
    if isinstance(cont, dict) and cont.get("title"):
        containers.append(cont["title"])
    pub = a.get("publisher")
    if isinstance(pub, dict):
        pub = pub.get("name")
    if isinstance(pub, str) and pub.strip() and not containers:
        containers.append(pub)
    types = a.get("types") or {}
    return RemoteWork(source="datacite", doi=norm_doi(a.get("doi") or (doc.get("data") or {}).get("id")),
                      titles=titles, first_author=first_family, years=years, containers=containers,
                      type_raw=types.get("resourceTypeGeneral"))


def compare(entry: BibEntry, work: RemoteWork) -> dict[str, Any]:
    """逐字段比对 → schema 的 `matched` 对象（六项）。"""
    mine_title = norm_text(entry.get("title"))
    score = max((title_score(mine_title, norm_text(t, latex=False)) for t in work.titles), default=0.0)
    fa = first_author_family(entry)
    year = entry_year(entry)
    bib_cls, remote_cls = bib_type_class(entry.type), work.type_class
    return {
        "title_score": score,
        "first_author_match": bool(fa and work.first_author and fa == work.first_author),
        "year_match": bool(year is not None and year in work.years),
        "container_match": _container_fuzzy(container_of(entry), work.containers),
        "container_identity_match": container_identity(container_of(entry), work.containers),
        "type_match": (None if bib_cls is None or remote_cls is None else bib_cls == remote_cls),
    }


def _candidate(work: RemoteWork, matched: dict[str, Any]) -> dict[str, Any]:
    return {
        "doi": work.doi,
        "title": work.display_title,
        "title_score": matched["title_score"],
        "first_author": work.first_author,
        "year": work.years[0] if work.years else None,
        "container": work.containers[0] if work.containers else None,
        "type": work.type_raw,
    }


@dataclass
class Decision:
    status: str                              # verified | unverified | conflict
    matched: dict[str, Any] | None = None
    doi: str | None = None
    candidates: list[dict[str, Any]] = field(default_factory=list)
    note: str | None = None


_FIELD_ZH = {
    "title_score": "题名", "first_author_match": "首作者姓", "year_match": "年份",
    "container_identity_match": "出版物名", "type_match": "出版物类型",
}


def decide_doi(entry: BibEntry, work: RemoteWork) -> Decision:
    """已有 DOI：取回的元数据逐字段比对（§6E-25）。

    全部可比且一致 → verified；任一可比字段不一致 → conflict（附哪几项不符）；
    有字段无从比对（远端缺出版物名 / 类型未知）而其余一致 → unverified（转人工，不冒充核定）。
    """
    m = compare(entry, work)
    wrong: list[str] = []
    unknown: list[str] = []
    if m["title_score"] < AUTO_TITLE_THRESHOLD:
        wrong.append(f"题名相似度 {m['title_score']:.3f} < {AUTO_TITLE_THRESHOLD}（远端：{work.display_title!r}）")
    if not m["first_author_match"]:
        wrong.append(f"首作者姓 bib={first_author_family(entry)!r} 远端={work.first_author!r}")
    if not m["year_match"]:
        wrong.append(f"年份 bib={entry_year(entry)} 远端={work.years}")
    ci = m["container_identity_match"]
    if ci is False:
        wrong.append(f"出版物名 bib={container_of(entry)!r} 远端={work.containers}")
    elif ci is None and container_of(entry):
        unknown.append("远端记录没有出版物名，无从核对")
    tm = m["type_match"]
    if tm is False:
        wrong.append(f"出版物类型 bib=@{entry.type} 远端={work.type_raw!r}")
    elif tm is None:
        unknown.append(f"出版物类型无从比对（bib=@{entry.type}，远端={work.type_raw!r}）")
    if wrong:
        return Decision(status="conflict", matched=m, doi=work.doi, note="；".join(wrong))
    if unknown:
        return Decision(status="unverified", matched=m, doi=work.doi,
                        candidates=[_candidate(work, m)], note="；".join(unknown))
    return Decision(status="verified", matched=m, doi=work.doi)


def decide_search(entry: BibEntry, works: Sequence[RemoteWork]) -> Decision:
    """无 DOI：按题名检索的结果判定（§6E-25 / §7E-13）。

    召回 = title ≥ 0.9；**自动核定**要求召回恰好 1 个，且它 title ≥ 0.95 ∧ 首作者姓一致 ∧
    年份一致 ∧ 出版物类型一致 ∧ `container_identity_match`。否则 `unverified` + `candidates[]`
    （有召回列召回，没召回列原始前几条供人工参考）。
    """
    scored = [(w, compare(entry, w)) for w in works]
    scored.sort(key=lambda wm: (-wm[1]["title_score"], wm[0].doi or ""))
    recalled = [(w, m) for w, m in scored if m["title_score"] >= RECALL_THRESHOLD]
    shown = recalled if recalled else scored[:3]
    candidates = [_candidate(w, m) for w, m in shown]
    if not recalled:
        return Decision(status="unverified", candidates=candidates,
                        note=f"检索无 title ≥ {RECALL_THRESHOLD} 的候选（Crossref 未命中 ≠ 不存在，转人工）")
    if len(recalled) > 1:
        return Decision(status="unverified", candidates=candidates,
                        note=f"{len(recalled)} 个候选 title ≥ {RECALL_THRESHOLD}，不唯一，转人工")
    work, m = recalled[0]
    fails = []
    if m["title_score"] < AUTO_TITLE_THRESHOLD:
        fails.append(f"题名相似度 {m['title_score']:.3f} < {AUTO_TITLE_THRESHOLD}")
    if not m["first_author_match"]:
        fails.append(f"首作者姓不符（bib={first_author_family(entry)!r} 候选={work.first_author!r}）")
    if not m["year_match"]:
        fails.append(f"年份不符（bib={entry_year(entry)} 候选={work.years}）")
    if m["type_match"] is not True:
        fails.append(f"出版物类型不一致或无从比对（bib=@{entry.type} 候选={work.type_raw!r}）")
    if m["container_identity_match"] is not True:
        fails.append(f"出版物名规范化后不等（bib={container_of(entry)!r} 候选={work.containers}）")
    if not work.doi:
        fails.append("候选没有 DOI")
    if fails:
        return Decision(status="unverified", matched=m, candidates=candidates,
                        note="唯一候选但未满足自动核定条件：" + "；".join(fails))
    return Decision(status="verified", matched=m, doi=work.doi, candidates=candidates)


# —— 请求 URL 与缓存键（verify_bib 写缓存、check_bib 读缓存复核，同一份构造）——

CROSSREF_API = "https://api.crossref.org"
DATACITE_API = "https://api.datacite.org"
SEARCH_ROWS = 3


def crossref_work_url(doi: str) -> str:
    from urllib.parse import quote

    return f"{CROSSREF_API}/works/{quote(norm_doi(doi) or '', safe='/')}"


def datacite_doi_url(doi: str) -> str:
    from urllib.parse import quote

    return f"{DATACITE_API}/dois/{quote(norm_doi(doi) or '', safe='/')}"


def crossref_search_url(entry: BibEntry) -> str:
    """`works?query.bibliographic=<题名纯文本>&rows=3`（§3E：只用题名检索）。"""
    from urllib.parse import urlencode

    return f"{CROSSREF_API}/works?" + urlencode({"query.bibliographic": entry_title(entry), "rows": SEARCH_ROWS})


def cache_name(url: str) -> str:
    """缓存文件名 `bib/cache/<sha256(url)>.json`。"""
    return sha256_bytes(url.encode("utf-8")) + ".json"


def response_sha256(response: Any) -> str:
    """身份记录里的 `response_sha256`：缓存信封中 `response` 的规范 JSON 摘要（与空白/键序无关）。"""
    return sha256_bytes(canonical_json(response))


def remote_from_envelope(env: dict[str, Any]) -> tuple[str, list[RemoteWork]]:
    """缓存信封 → `(kind, [RemoteWork…])`。kind ∈ crossref_work / crossref_search / datacite_doi。"""
    kind = env.get("kind")
    resp = env.get("response") or {}
    if kind == "crossref_work":
        return kind, [crossref_work(resp.get("message") or {})]
    if kind == "crossref_search":
        items = ((resp.get("message") or {}).get("items")) or []
        return kind, [crossref_work(it) for it in items if isinstance(it, dict)]
    if kind == "datacite_doi":
        return kind, [datacite_work(resp)]
    raise ValueError(f"未知缓存类型 {kind!r}")


# ——————————————————————————— 4. 正文引用 ———————————————————————————

_CITE_RE = re.compile(
    r"\\(?:[Nn]o)?(?:cite[a-zA-Z]*|parencite|textcite|autocite|footcite|supercite|smartcite)\*?"
    r"\s*(?:\[[^\]]*\]\s*){0,2}\{([^{}]*)\}"
)


@dataclass
class CiteRef:
    key: str
    line: int
    col: int
    offset: int
    command: str


def _line_starts(text: str) -> list[int]:
    starts = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            starts.append(i + 1)
    return starts


def _line_col(starts: list[int], offset: int) -> tuple[int, int]:
    from bisect import bisect_right

    idx = bisect_right(starts, offset) - 1
    return idx + 1, offset - starts[idx] + 1


def collect_cite_keys(text: str) -> list[CiteRef]:
    """`\\cite{a,b}` / `\\citep[…][…]{…}` / `\\citet*` / `\\nocite` … 的键（注释里的不算）。"""
    masked, _ = mask_comments(text)
    starts = _line_starts(masked)
    refs: list[CiteRef] = []
    for m in _CITE_RE.finditer(masked):
        cmd = re.match(r"\\[A-Za-z]+\*?", masked[m.start():]).group(0)
        base = m.start(1)
        for part in re.finditer(r"[^,]+", m.group(1)):
            key = part.group(0).strip()
            if not key:
                continue
            off = base + part.start() + (len(part.group(0)) - len(part.group(0).lstrip()))
            line, col = _line_col(starts, off)
            refs.append(CiteRef(key=key, line=line, col=col, offset=off, command=cmd))
    return refs


#: `[bib:key]` / `[bib:key p.3 §2]`。键不含空白与 `]`。
_BIB_MARK_RE = re.compile(r"\[bib:([^\s\]]+)(?:\s+([^\]]*?))?\s*\]")


@dataclass
class BibMarker:
    key: str
    location: str                   # 规范化后的定位（可空）
    offset: int
    raw: str


def normalize_location(s: str | None) -> str:
    return " ".join((s or "").split())


def find_bib_markers(text: str) -> list[BibMarker]:
    return [BibMarker(key=m.group(1), location=normalize_location(m.group(2)), offset=m.start(), raw=m.group(0))
            for m in _BIB_MARK_RE.finditer(text)]


def _strip_comments_keep_len(text: str) -> str:
    return mask_comments(text)[0]


def normalize_claim(text: str) -> str:
    """论断文本的规范形（`claim_digest` 的前像）。

    去 LaTeX 注释、去 `[bib:…]` 标记、NFC、压空白；像 Markdown 表格行（以 `|` 开头）时
    按格拆开、去空格、丢空格子，再用 ` | ` 连——人把定位表那一行原样粘进确认文件也能对上。
    """
    t = unicodedata.normalize("NFC", text or "")
    t = _BIB_MARK_RE.sub(" ", _strip_comments_keep_len(t))
    if t.strip().startswith("|"):
        cells = [" ".join(c.split()) for c in _split_table_cells(t.strip())]
        return " | ".join(c for c in cells if c)
    return " ".join(t.split())


def claim_digest(text: str) -> str:
    return sha256_bytes(normalize_claim(text).encode("utf-8"))


#: 不结束句子的缩写（`et al.`、`Fig.`、`e.g.` …）。
_ABBREV_BEFORE_DOT = re.compile(
    r"(?:\bet\s+al|\be\.g|\bi\.e|\bFigs?|\bEqs?|\bSecs?|\bTabs?|\bvs|\bcf|\betc|\bNo|\bRefs?|\bapprox"
    r"|\bresp|\bDr|\bProf|\bSt|\bJr|(?<![A-Za-z])[A-Z])$"
)
_ENDER_RE = re.compile(r"[.!?](?=\s|$)|[。！？]")
_BLANK_RE = re.compile(r"\n[ \t]*\n")
#: 纯结构行（整行抹掉并在其前后断句）：`\\section{…}`、`\\begin{…}`、`\\label{…}` 等。
_STRUCT_LINE_RE = re.compile(
    r"^[ \t]*\\(?:(?:sub)*section\*?|paragraph|chapter|begin|end|label)\b[^\n]*$", re.M
)
#: `\\item` 开一个新句（只断句，不抹内容）。
_ITEM_RE = re.compile(r"\\item\b")


def split_sentences(masked: str) -> list[tuple[int, int]]:
    """掩码文本（注释已抹成等长空格）→ 句子区间 `[start, end)`。

    句界：`. ! ?` 后跟空白（`et al.`、`Fig.`、`e.g.`、单字母首字母等缩写除外）、中文句号类、
    空行、`\\item`、纯结构行（`\\section{…}`、`\\begin{…}`、`\\label{…}` 整行，抹掉不成句）。
    区间首尾去空白；空区间丢掉。
    """
    work = masked
    cuts: set[int] = {0, len(masked)}
    for m in _STRUCT_LINE_RE.finditer(masked):
        cuts.update((m.start(), m.end()))
        work = work[:m.start()] + " " * (m.end() - m.start()) + work[m.end():]
    for m in _ITEM_RE.finditer(work):
        cuts.add(m.start())
    for m in _ENDER_RE.finditer(work):
        if m.group(0) == "." and _ABBREV_BEFORE_DOT.search(work[max(0, m.start() - 12):m.start()]):
            continue
        cuts.add(m.end())
    for m in _BLANK_RE.finditer(work):
        cuts.update((m.start(), m.end()))
    points = sorted(cuts)
    spans: list[tuple[int, int]] = []
    for a, b in zip(points, points[1:]):
        seg = work[a:b]
        if not seg.strip():
            continue
        lead = len(seg) - len(seg.lstrip())
        trail = len(seg) - len(seg.rstrip())
        spans.append((a + lead, b - trail))
    return spans


@dataclass
class Candidate:
    """正文中的一条候选论断（§7H-19）。**只有内容，没有状态**。"""

    section: str
    file: str
    line: int
    claim_digest: str
    text: str
    cite_keys: list[str]
    marked: bool
    bib_markers: list[dict[str, str]]
    comparative_terms: list[str]

    def to_json(self) -> dict[str, Any]:
        return {
            "section": self.section,
            "file": self.file,
            "line": self.line,
            "claim_digest": self.claim_digest,
            "text": self.text,
            "cite_keys": list(self.cite_keys),
            "marked": self.marked,
            "bib_markers": [dict(m) for m in self.bib_markers],
            "comparative_terms": list(self.comparative_terms),
        }


def comparative_terms(sentence: str) -> list[str]:
    """句中出现的比较性词（去掉命令名与 `\\cite` 参数之后再找，键名里的 `only` 不算）。"""
    prose = strip_non_prose(sentence)
    found: list[str] = []
    for m in _COMPARATIVE_RE.finditer(prose):
        w = " ".join(m.group(1).lower().split())
        if w not in found:
            found.append(w)
    return found


def extract_candidates(text: str, *, file: str, section: str) -> list[Candidate]:
    """一份 `.tex` 的候选论断：(含 `\\cite` ∧ 含比较性词) ∨ 带 `[bib:key]` 标记。

    标记可以写在句内，也可以写在句末同一行的注释里（`… \\cite{k}. % [bib:k p.3 §2]`）——
    标记归属于**起点不晚于它的最后一句**，即紧挨在它前面的那一句。
    """
    masked, _ = mask_comments(text)
    starts = _line_starts(masked)
    spans = split_sentences(masked)
    if not spans:
        return []
    cites = collect_cite_keys(text)
    markers = find_bib_markers(text)                 # 原文里找：注释中的标记也要
    span_starts = [s for s, _ in spans]

    from bisect import bisect_right

    def owner(offset: int) -> int | None:
        i = bisect_right(span_starts, offset) - 1
        return i if i >= 0 else None

    cites_by: dict[int, list[str]] = {}
    for c in cites:
        i = owner(c.offset)
        if i is not None and c.offset < spans[i][1]:
            lst = cites_by.setdefault(i, [])
            if c.key not in lst:
                lst.append(c.key)
    marks_by: dict[int, list[BibMarker]] = {}
    for mk in markers:
        i = owner(mk.offset)
        if i is not None:
            marks_by.setdefault(i, []).append(mk)

    out: list[Candidate] = []
    for i, (a, b) in enumerate(spans):
        sentence = masked[a:b]
        keys = cites_by.get(i, [])
        marks = marks_by.get(i, [])
        terms = comparative_terms(sentence) if keys else []
        if not ((keys and terms) or marks):
            continue
        line, _ = _line_col(starts, a)
        out.append(Candidate(
            section=section,
            file=file,
            line=line,
            claim_digest=claim_digest(sentence),
            text=normalize_claim(sentence),
            cite_keys=keys,
            marked=bool(marks),
            bib_markers=[{"key": mk.key, "location": mk.location} for mk in marks],
            comparative_terms=terms,
        ))
    return out


# ——————————————————————————— 5. 定位表与人工确认 ———————————————————————————

def _split_table_cells(row: str) -> list[str]:
    """Markdown 表格行 → 格子（`\\|` 不算分隔）。"""
    s = row.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.strip() for c in re.split(r"(?<!\\)\|", s)]


_SEP_CELL_RE = re.compile(r"^:?-{3,}:?$")


@dataclass
class PositioningRow:
    line: int
    raw: str
    cells: list[str]
    markers: list[BibMarker]

    @property
    def claim_text(self) -> str:
        return normalize_claim(self.raw)

    @property
    def claim_digest(self) -> str:
        return claim_digest(self.raw)


def parse_positioning(text: str) -> list[PositioningRow]:
    """`config/positioning.md` 的表格**数据行**（表头与 `|---|` 分隔行除外）。"""
    lines = text.split("\n")
    rows: list[PositioningRow] = []
    header_idx: set[int] = set()
    for i, ln in enumerate(lines):
        if not ln.strip().startswith("|"):
            continue
        cells = _split_table_cells(ln)
        if cells and all(_SEP_CELL_RE.match(c.replace(" ", "")) for c in cells if c) and any(cells):
            if i > 0 and lines[i - 1].strip().startswith("|"):
                header_idx.add(i - 1)
            header_idx.add(i)
    for i, ln in enumerate(lines):
        if i in header_idx or not ln.strip().startswith("|"):
            continue
        rows.append(PositioningRow(line=i + 1, raw=ln.strip(), cells=_split_table_cells(ln),
                                   markers=find_bib_markers(ln)))
    return rows


@dataclass
class ClaimDecl:
    text: str
    location: str
    quote: str | None
    line: int
    #: W10-B：「知识库: <KB 键> <可引句定位>」——该论断由 bib/kb/<kb_key>/notes.md 里定位为 kb_location 的可引句支撑。
    kb_key: str | None = None
    kb_location: str | None = None

    @property
    def digest(self) -> str:
        return claim_digest(self.text)


@dataclass
class Confirmation:
    person: str | None = None
    date: str | None = None
    material: str | None = None
    note: str | None = None
    claims: list[ClaimDecl] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


_CONF_KEYS = {
    "person": ("姓名", "核验人", "确认人", "person", "name"),
    "date": ("日期", "date"),
    "material": ("材料", "依据", "依据材料", "material"),
    "note": ("备注", "note"),
    "claim": ("论断", "claim"),
    "location": ("定位", "location"),
    "quote": ("原文", "quote"),
    "kb": ("知识库", "kb"),
}
_CONF_LOOKUP = {alias.lower(): k for k, aliases in _CONF_KEYS.items() for alias in aliases}
_CONF_LINE_RE = re.compile(r"^\s*([^\s:：]+)\s*[:：]\s*(.*?)\s*$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_confirmation(text: str, *, today: date | None = None) -> Confirmation:
    """`bib/confirmations/<key>.txt`（§7E-14；人或 agent 均可写，agent 起草的由 `bib_confirm` 记 `by_agent`）。

    识别的行（`键: 值` 或 `键：值`）：`姓名` `日期`(YYYY-MM-DD) `材料`(项目内文件路径) `备注`，
    以及可重复的论断块 `论断` → `定位` → `原文`（可选）→ `知识库`（可选，W10-B：`<KB 键> <可引句定位>`，
    指向 `bib/kb/<KB 键>/notes.md` 里的一条可引句）。`#` 开头是注释；其余行是散文，忽略。
    """
    conf = Confirmation()
    current: dict[str, Any] | None = None
    pending: list[dict[str, Any]] = []
    for lineno, ln in enumerate(text.splitlines(), start=1):
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        m = _CONF_LINE_RE.match(ln)
        if not m:
            continue
        kind = _CONF_LOOKUP.get(m.group(1).lower())
        value = m.group(2).strip()
        if kind is None:
            continue
        if kind == "claim":
            current = {"text": value, "location": "", "quote": None, "line": lineno, "kb": None}
            pending.append(current)
        elif kind == "kb":
            if current is None:
                conf.errors.append(f"第 {lineno} 行：「{m.group(1)}」前面没有「论断」")
                continue
            parts = value.split(None, 1)
            if len(parts) < 2 or len(normalize_location(parts[1])) < 2:
                conf.errors.append(f"第 {lineno} 行的「{m.group(1)}」要写成 `<KB 键> <可引句定位>`（如 `ke2017 p.3 §2`）")
                continue
            current["kb"] = (parts[0], normalize_location(parts[1]))
        elif kind in ("location", "quote"):
            if current is None:
                conf.errors.append(f"第 {lineno} 行：「{m.group(1)}」前面没有「论断」")
            else:
                current[kind] = (value or None) if kind == "quote" else value
        else:
            if getattr(conf, kind) is not None:
                conf.errors.append(f"第 {lineno} 行：「{m.group(1)}」重复")
            setattr(conf, kind, value or None)
    if not conf.person:
        conf.errors.append("缺「姓名」")
    if not conf.date:
        conf.errors.append("缺「日期」")
    elif not _ISO_DATE_RE.match(conf.date):
        conf.errors.append(f"「日期」须为 YYYY-MM-DD，实为 {conf.date!r}")
    else:
        try:
            d = date.fromisoformat(conf.date)
            if d > (today or date.today()):
                conf.errors.append(f"「日期」{conf.date} 在未来")
        except ValueError:
            conf.errors.append(f"「日期」{conf.date!r} 不是有效日期")
    if not conf.material:
        conf.errors.append("缺「材料」（依据材料的文件路径）")
    for c in pending:
        if not c["text"]:
            conf.errors.append(f"第 {c['line']} 行：「论断」为空")
            continue
        loc = normalize_location(c["location"])
        if len(loc) < 3:
            conf.errors.append(f"第 {c['line']} 行的论断缺「定位」（页/节/句，至少 3 个字符）")
            continue
        kb_key, kb_loc = c["kb"] if c.get("kb") else (None, None)
        conf.claims.append(ClaimDecl(text=c["text"], location=loc, quote=c["quote"], line=c["line"],
                                     kb_key=kb_key, kb_location=kb_loc))
    return conf


_NAME_TOKEN_RE = re.compile(r"[a-z]+|[0-9]+|[\u3400-\u9fff]+")


def is_agent_name(person: str | None) -> bool:
    """确认人是不是代理：按词元比对 `AGENT_NAMES`（`Claude Opus 5`、`opus5`、`GPT-5.5`、`AI助手` 都算）。

    只用来如实记录 `by_agent`，不拒绝任何人。空名字也返回 True（不是人名；空姓名另由格式检查拦）。
    """
    if not person or not person.strip():
        return True
    toks = _NAME_TOKEN_RE.findall(_strip_accents(person).lower())
    return any(t in AGENT_NAMES for t in toks)


def confirmer_by_agent(verified_by: Any) -> bool:
    """这条确认记录是不是 agent 起草的（信息，不设门禁）：`by_agent: true`；或 2G 试用稿写下的旧记录
    `trial: true`；或确认人是代理名（`is_agent_name`）。不是 dict / 没有确认人 → False。"""
    if not isinstance(verified_by, dict):
        return False
    if verified_by.get("by_agent") is True or verified_by.get("trial") is True:
        return True
    person = str(verified_by.get("person") or "")
    return bool(person.strip()) and is_agent_name(person)


def confirmation_counts(ver_doc: Any) -> dict[str, int]:
    """`bib/verification.json` 里人工确认记录按来源计数（只读、确定性；信息，不影响任何闸）。

    身份 = `method == "manual"` 且有 `verified_by` 的 `identity`；论断支持 = 每条 `claims_supported[]`
    （有 `verified_by` 的）。`agent_*` 按 `confirmer_by_agent` 判，其余记 `human_*`。
    """
    out = {"agent_identity": 0, "agent_claims": 0, "human_identity": 0, "human_claims": 0}
    entries = ver_doc.get("entries") if isinstance(ver_doc, dict) else None
    for rec in (entries or {}).values() if isinstance(entries, dict) else []:
        if not isinstance(rec, dict):
            continue
        ident = rec.get("identity")
        if isinstance(ident, dict) and ident.get("method") == "manual" and isinstance(ident.get("verified_by"), dict):
            out["agent_identity" if confirmer_by_agent(ident["verified_by"]) else "human_identity"] += 1
        for c in rec.get("claims_supported") or []:
            if isinstance(c, dict) and isinstance(c.get("verified_by"), dict):
                out["agent_claims" if confirmer_by_agent(c["verified_by"]) else "human_claims"] += 1
    return out


def confirmation_path(bib_dir: Path, key: str) -> Path:
    """人工确认文件 `bib/confirmations/<key>.txt`。"""
    return Path(bib_dir) / "confirmations" / f"{key}.txt"


def resolve_material(root: Path, conf_path: Path, material: str) -> Path | None:
    """确认文件里的材料路径：先按项目根、再按确认文件所在目录解析；必须是项目内的普通文件。"""
    root_r = Path(root).resolve()
    for base in (Path(root), Path(conf_path).parent):
        p = (base / material).resolve()
        try:
            p.relative_to(root_r)
        except ValueError:
            continue
        if p.is_file() and p != Path(conf_path).resolve():
            return p
    return None


def load_confirmation(root: Path, bib_dir: Path, key: str) -> tuple[Path, Confirmation | None, Path | None]:
    """`(确认文件路径, 解析结果 | None = 文件不存在, 材料路径 | None)`。只读。

    `bib_confirm` 登记时用它，`check_bib` 复核人工记录（`manual_record_unbacked`）也用它——
    同一份解析，登记与复核不会各说各话。
    """
    cp = confirmation_path(bib_dir, key)
    if not cp.is_file():
        return cp, None, None
    conf = parse_confirmation(cp.read_text(encoding="utf-8"))
    mat = resolve_material(root, cp, conf.material) if conf.material else None
    return cp, conf, mat


def find_claim_support(records: Iterable[dict[str, Any]], digest: str, location: str | None = None
                       ) -> dict[str, Any] | None:
    """`claims_supported[]` 里论断摘要相同（且给了定位时定位也相同）的那一条。"""
    loc = normalize_location(location) if location else ""
    for r in records or []:
        if not isinstance(r, dict) or r.get("claim_digest") != digest:
            continue
        if loc and normalize_location(r.get("location")) != loc:
            continue
        return r
    return None


# ——————————————————————————— 6. 小工具 ———————————————————————————

def insert_field(text: str, entry: BibEntry, name: str, value: str) -> str:
    """在条目头 `@type{key,` 之后插一行 `name = {value},`，**其余字节原样**。

    插完重解析自检：所有条目的键与字段除目标条目多了 `name` 之外一字不差，否则 `BibEditError`。
    """
    if entry.get(name):
        raise BibEditError(f"{entry.key} 已有 {name} 字段，拒绝覆盖")
    if any(ch in value for ch in "{}\n"):
        raise BibEditError(f"{name} 的值含非法字符：{value!r}")
    starts = _line_starts(text)
    begin = starts[min(max(entry.line - 1, 0), len(starts) - 1)]
    head = re.compile(r"@\s*" + re.escape(entry.type) + r"\s*[{(]\s*" + re.escape(entry.key) + r"\s*,",
                      re.IGNORECASE)
    m = head.search(text, begin)
    if not m:
        raise BibEditError(f"在 bib 里找不到条目头 @{entry.type}{{{entry.key},")
    rest = text[m.end():]
    nxt = re.search(r"\n([ \t]+)\S", rest)
    indent = nxt.group(1) if nxt else "  "
    new = text[:m.end()] + f"\n{indent}{name} = {{{value}}}," + text[m.end():]

    before, after = parse_bib_text(text), parse_bib_text(new)
    if [e.key for e in before.entries] != [e.key for e in after.entries] or \
            len(before.problems) != len(after.problems):
        raise BibEditError("回填后条目集合或解析问题数变了，拒绝写")
    for e0, e1 in zip(before.entries, after.entries):
        expect = dict(e0.fields)
        if e0.key == entry.key and e0.line == entry.line:
            expect[name] = value
        if e1.fields != expect or e1.type != e0.type:
            raise BibEditError(f"回填后条目 {e0.key} 的字段有意外变化，拒绝写")
    return new


@lru_cache(maxsize=None)
def _registry():
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012

    from core import paths

    resources = []
    for f in sorted(paths.schemas_dir().glob("*.schema.json")):
        contents = json.loads(f.read_text(encoding="utf-8"))
        resources.append((contents["$id"], Resource.from_contents(contents, default_specification=DRAFT202012)))
    return Registry().with_resources(resources)


def schema_errors(instance: Any, schema_name: str) -> list[tuple[list[Any], str]]:
    """过 `assets/schemas/<schema_name>`，返回 `[(路径, 消息)]`（空 = 过）。不抛异常、不联网。"""
    from jsonschema import Draft202012Validator

    from core import paths

    contents = json.loads((paths.schemas_dir() / schema_name).read_text(encoding="utf-8"))
    validator = Draft202012Validator({"$ref": contents["$id"]}, registry=_registry())
    return [(list(e.absolute_path), e.message)
            for e in sorted(validator.iter_errors(instance), key=lambda e: list(e.absolute_path))]
