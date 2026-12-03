"""文献检索：请求 URL、四个源的响应解析、去重合并、带限速与退避的检索循环（W10-B · S1_5）。

**本模块不自己联网**：`search()` 的 `fetch(url, *, headers, timeout) -> (status, text)` 由调用方注入
（`search_literature.py` 的 `http_get`；测试注入读录制响应的假取回器），`sleep` / `monotonic` 同样注入。

| 源 | 接口 | 礼貌/鉴权 | 限速（两次请求最小间隔） |
|---|---|---|---|
| Crossref（主） | `api.crossref.org/works?query=…&rows=N&mailto=…` | User-Agent 与 `mailto` 带邮箱（polite pool） | 1.0 s |
| arXiv | `export.arxiv.org/api/query?search_query=all:w1 AND all:w2…`（Atom） | — | 3.0 s（arXiv API 使用约定） |
| OpenAlex | `api.openalex.org/works?search=…&per-page=N&mailto=…[&api_key=…]` | `mailto`；有 `OPENALEX_API_KEY` 带上（2026-09 匿名检索暂停，常 503） | 0.2 s |
| Semantic Scholar | `api.semanticscholar.org/graph/v1/paper/search?query=…` | **只在有 `S2_API_KEY` 时用**（无 key 必 429） | 1.1 s |

失败（传输异常、HTTP 429/5xx）按 2 s、4 s、8 s… 指数退避重试 `retries` 次；仍失败、或 4xx、或响应解析不了，
记一条 `failures`（脚本报 `source_unavailable` warn）——**源不可用不是执行错误**，其他源的结果照样合并落盘。

**记录**（一条命中）统一成 dict：`source doi arxiv_id title year venue authors abstract oa_url license cited_by`。
DOI 一律规范化为小写（去 `https://doi.org/` 前缀）；arXiv id 去版本号；许可未知记 `None`（未知 ≠ 开放）。

**去重合并**（`merge_candidates`）：DOI → arXiv id → 题名归一（两边都有 DOI 且不同 / 都有 arXiv id 且不同
→ 不是同一篇）。已有条目只**增补**：来源与检索式取并集、缺的字段补上、`cited_by` 取大、`retrieved_on`
更新为本次日期；`triage` 与 `kb_key` **永不触碰**；本次没命中的已有条目原样保留。
"""
from __future__ import annotations

import hashlib
import html
import re
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable
from urllib.parse import urlencode

__all__ = [
    "SOURCES",
    "SOURCE_ORDER",
    "MIN_INTERVAL_S",
    "RETRY_STATUSES",
    "normalize_title",
    "crossref_search_url",
    "arxiv_search_url",
    "openalex_search_url",
    "s2_search_url",
    "parse_crossref",
    "parse_arxiv",
    "parse_openalex",
    "parse_s2",
    "openalex_abstract",
    "candidate_id",
    "merge_candidates",
    "RateLimiter",
    "SearchOutcome",
    "search",
]

SOURCES: tuple[str, ...] = ("crossref", "arxiv", "openalex", "s2")
#: 合并后 `sources` 的排序（`manual` = 人手工加的条目）。
SOURCE_ORDER: tuple[str, ...] = ("crossref", "arxiv", "openalex", "s2", "manual")
MIN_INTERVAL_S: dict[str, float] = {"crossref": 1.0, "arxiv": 3.0, "openalex": 0.2, "s2": 1.1}
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
BACKOFF_BASE_S = 2.0

CROSSREF_API = "https://api.crossref.org/works"
ARXIV_API = "https://export.arxiv.org/api/query"
OPENALEX_API = "https://api.openalex.org/works"
S2_API = "https://api.semanticscholar.org/graph/v1/paper/search"
S2_FIELDS = "title,year,venue,authors,abstract,externalIds,openAccessPdf,citationCount"
CROSSREF_SELECT = "DOI,title,issued,container-title,author,abstract,license,link,is-referenced-by-count,type,URL"

_TAG_RE = re.compile(r"<[^>]+>")
_NON_WORD_RE = re.compile(r"[^\w]+", re.UNICODE)
_ARXIV_ID_RE = re.compile(r"arxiv\.org/abs/([^\s?#]+?)(?:v\d+)?$", re.IGNORECASE)
_DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
_ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


# ——————————————————————————— 规范化 ———————————————————————————

def norm_doi(s: Any) -> str | None:
    if not isinstance(s, str) or not s.strip():
        return None
    t = _DOI_PREFIX_RE.sub("", s.strip()).strip().lower()
    return t or None


def _clean(s: Any) -> str | None:
    """远端文本：去 HTML/JATS 标签、还原实体、压空白。空 → None。"""
    if not isinstance(s, str):
        return None
    t = " ".join(html.unescape(_TAG_RE.sub(" ", s)).split())
    return t or None


def normalize_title(title: str | None) -> str:
    """题名归一（去重键）：去标签与实体、NFKD 去重音、小写、标点与下划线变空白、压空白。"""
    t = html.unescape(_TAG_RE.sub(" ", title or ""))
    t = "".join(ch for ch in unicodedata.normalize("NFKD", t) if not unicodedata.combining(ch))
    t = t.lower().replace("_", " ")
    return " ".join(_NON_WORD_RE.sub(" ", t).split())


def _record(source: str, **kw: Any) -> dict[str, Any]:
    rec = {"source": source, "doi": None, "arxiv_id": None, "title": None, "year": None, "venue": None,
           "authors": [], "abstract": None, "oa_url": None, "license": None, "cited_by": None}
    rec.update(kw)
    return rec


def _year(v: Any) -> int | None:
    try:
        y = int(v)
    except (TypeError, ValueError):
        return None
    return y if 1500 <= y <= 2200 else None


# ——————————————————————————— 请求 URL ———————————————————————————

def crossref_search_url(text: str, rows: int, mailto: str | None = None, *, year_from: int | None = None,
                        year_to: int | None = None) -> str:
    params: dict[str, Any] = {"query": text, "rows": rows, "select": CROSSREF_SELECT}
    filters = []
    if year_from:
        filters.append(f"from-pub-date:{year_from}")
    if year_to:
        filters.append(f"until-pub-date:{year_to}")
    if filters:
        params["filter"] = ",".join(filters)
    if mailto:
        params["mailto"] = mailto
    return f"{CROSSREF_API}?{urlencode(params)}"


def arxiv_search_url(text: str, rows: int) -> str:
    terms = [w for w in re.split(r"\s+", text.strip()) if w]
    query = " AND ".join(f"all:{w}" for w in terms)
    return f"{ARXIV_API}?{urlencode({'search_query': query, 'start': 0, 'max_results': rows})}"


def openalex_search_url(text: str, rows: int, mailto: str | None = None, api_key: str | None = None, *,
                        year_from: int | None = None, year_to: int | None = None) -> str:
    params: dict[str, Any] = {"search": text, "per-page": rows}
    filters = []
    if year_from:
        filters.append(f"from_publication_date:{year_from}-01-01")
    if year_to:
        filters.append(f"to_publication_date:{year_to}-12-31")
    if filters:
        params["filter"] = ",".join(filters)
    if mailto:
        params["mailto"] = mailto
    if api_key:
        params["api_key"] = api_key
    return f"{OPENALEX_API}?{urlencode(params)}"


def s2_search_url(text: str, rows: int, *, year_from: int | None = None, year_to: int | None = None) -> str:
    params: dict[str, Any] = {"query": text, "limit": rows, "fields": S2_FIELDS}
    if year_from or year_to:
        params["year"] = f"{year_from or ''}-{year_to or ''}"
    return f"{S2_API}?{urlencode(params)}"


# ——————————————————————————— 解析 ———————————————————————————

def parse_crossref(payload: Any) -> list[dict[str, Any]]:
    items = ((payload or {}).get("message") or {}).get("items") or []
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        title = _clean((it.get("title") or [None])[0])
        if not title:
            continue
        year = None
        for k in ("issued", "published", "published-print", "published-online"):
            try:
                year = _year((it.get(k) or {})["date-parts"][0][0])
            except (KeyError, IndexError, TypeError):
                year = None
            if year:
                break
        authors = []
        for a in it.get("author") or []:
            if isinstance(a, dict):
                name = ", ".join(x for x in (a.get("family"), a.get("given")) if x) or a.get("name")
                if name:
                    authors.append(_clean(name) or name)
        lic = None
        lics = [x for x in it.get("license") or [] if isinstance(x, dict) and x.get("URL")]
        if lics:
            vor = [x for x in lics if x.get("content-version") == "vor"]
            lic = (vor or lics)[0]["URL"]
        cb = it.get("is-referenced-by-count")
        out.append(_record(
            "crossref", doi=norm_doi(it.get("DOI")), title=title, year=year,
            venue=_clean((it.get("container-title") or [None])[0]), authors=authors,
            abstract=_clean(it.get("abstract")), license=lic,
            cited_by=cb if isinstance(cb, int) and cb >= 0 else None,
        ))
    return out


def parse_arxiv(xml_text: str) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    out = []
    for e in root.findall("a:entry", _ATOM):
        raw_id = (e.findtext("a:id", default="", namespaces=_ATOM) or "").strip()
        m = _ARXIV_ID_RE.search(raw_id)
        if not m:
            continue
        aid = m.group(1)
        title = _clean(e.findtext("a:title", default="", namespaces=_ATOM))
        if not title:
            continue
        authors = [n.strip() for n in (a.findtext("a:name", default="", namespaces=_ATOM)
                                       for a in e.findall("a:author", _ATOM)) if n and n.strip()]
        out.append(_record(
            "arxiv", doi=norm_doi(e.findtext("arxiv:doi", default="", namespaces=_ATOM)), arxiv_id=aid,
            title=title, year=_year((e.findtext("a:published", default="", namespaces=_ATOM) or "")[:4]),
            venue=_clean(e.findtext("arxiv:journal_ref", default="", namespaces=_ATOM)) or "arXiv",
            authors=authors, abstract=_clean(e.findtext("a:summary", default="", namespaces=_ATOM)),
            oa_url=f"https://arxiv.org/abs/{aid}", license=None,
        ))
    return out


def openalex_abstract(inv: Any) -> str | None:
    """OpenAlex 的 `abstract_inverted_index`（词 → 位置列表）还原成文本。"""
    if not isinstance(inv, dict) or not inv:
        return None
    pos: dict[int, str] = {}
    for word, places in inv.items():
        for p in places or []:
            if isinstance(p, int):
                pos[p] = word
    return " ".join(pos[i] for i in sorted(pos)) or None


def parse_openalex(payload: Any) -> list[dict[str, Any]]:
    out = []
    for w in (payload or {}).get("results") or []:
        if not isinstance(w, dict):
            continue
        title = _clean(w.get("display_name") or w.get("title"))
        if not title:
            continue
        prim = w.get("primary_location") or {}
        best = w.get("best_oa_location") or {}
        oa = w.get("open_access") or {}
        authors = [((a.get("author") or {}).get("display_name")) for a in w.get("authorships") or []
                   if isinstance(a, dict)]
        cb = w.get("cited_by_count")
        out.append(_record(
            "openalex", doi=norm_doi(w.get("doi")), title=title, year=_year(w.get("publication_year")),
            venue=_clean(((prim.get("source") or {}) if isinstance(prim, dict) else {}).get("display_name")),
            authors=[a for a in authors if a], abstract=openalex_abstract(w.get("abstract_inverted_index")),
            oa_url=oa.get("oa_url") if isinstance(oa, dict) else None,
            license=(best.get("license") if isinstance(best, dict) else None)
            or (prim.get("license") if isinstance(prim, dict) else None),
            cited_by=cb if isinstance(cb, int) and cb >= 0 else None,
        ))
    return out


def parse_s2(payload: Any) -> list[dict[str, Any]]:
    out = []
    for p in (payload or {}).get("data") or []:
        if not isinstance(p, dict):
            continue
        title = _clean(p.get("title"))
        if not title:
            continue
        ext = p.get("externalIds") or {}
        pdf = p.get("openAccessPdf") or {}
        cb = p.get("citationCount")
        out.append(_record(
            "s2", doi=norm_doi(ext.get("DOI")), arxiv_id=(ext.get("ArXiv") or None), title=title,
            year=_year(p.get("year")), venue=_clean(p.get("venue")),
            authors=[a.get("name") for a in p.get("authors") or [] if isinstance(a, dict) and a.get("name")],
            abstract=_clean(p.get("abstract")),
            oa_url=pdf.get("url") if isinstance(pdf, dict) else None,
            license=pdf.get("license") if isinstance(pdf, dict) else None,
            cited_by=cb if isinstance(cb, int) and cb >= 0 else None,
        ))
    return out


# ——————————————————————————— 去重合并 ———————————————————————————

def candidate_id(rec: dict[str, Any]) -> str:
    if rec.get("doi"):
        return f"doi:{rec['doi']}"
    if rec.get("arxiv_id"):
        return f"arxiv:{rec['arxiv_id']}"
    return "t:" + hashlib.sha256(normalize_title(rec.get("title")).encode("utf-8")).hexdigest()[:16]


_FILL = ("doi", "arxiv_id", "year", "venue", "abstract", "oa_url", "license")


def _same_work(c: dict[str, Any], rec: dict[str, Any]) -> bool:
    if c.get("doi") and rec.get("doi") and c["doi"] != rec["doi"]:
        return False
    if c.get("arxiv_id") and rec.get("arxiv_id") and c["arxiv_id"] != rec["arxiv_id"]:
        return False
    return True


def merge_candidates(
    doc: dict[str, Any] | None,
    hits: Iterable[tuple[str, dict[str, Any]]],
    *,
    retrieved_on: str,
) -> tuple[dict[str, Any], dict[str, int]]:
    """把 `(query_id, 记录)` 并进候选文档。返回 `(新文档, {"new": n, "merged": m})`。不改入参。"""
    import copy

    old = copy.deepcopy(doc) if isinstance(doc, dict) else {}
    cands: list[dict[str, Any]] = list(old.get("candidates") or [])
    stats = {"new": 0, "merged": 0}

    def find(rec: dict[str, Any]) -> dict[str, Any] | None:
        tn = normalize_title(rec.get("title"))
        for key, val in (("doi", rec.get("doi")), ("arxiv_id", rec.get("arxiv_id"))):
            if val:
                for c in cands:
                    if c.get(key) == val:
                        return c
        for c in cands:
            if tn and c.get("title_norm") == tn and _same_work(c, rec):
                return c
        return None

    for qid, rec in hits:
        c = find(rec)
        if c is None:
            c = {
                "id": candidate_id(rec), "doi": rec.get("doi"), "arxiv_id": rec.get("arxiv_id"),
                "title": rec["title"], "title_norm": normalize_title(rec["title"]), "year": rec.get("year"),
                "venue": rec.get("venue"), "authors": list(rec.get("authors") or []),
                "abstract": rec.get("abstract"), "oa_url": rec.get("oa_url"), "license": rec.get("license"),
                "cited_by": rec.get("cited_by"), "sources": [rec["source"]], "queries": [qid],
                "retrieved_on": retrieved_on,
            }
            cands.append(c)
            stats["new"] += 1
            continue
        stats["merged"] += 1
        for k in _FILL:
            if c.get(k) in (None, "") and rec.get(k) not in (None, ""):
                c[k] = rec[k]
        if not c.get("authors") and rec.get("authors"):
            c["authors"] = list(rec["authors"])
        if isinstance(rec.get("cited_by"), int):
            c["cited_by"] = max(c.get("cited_by") or 0, rec["cited_by"])
        srcs = set(c.get("sources") or []) | {rec["source"]}
        c["sources"] = [s for s in SOURCE_ORDER if s in srcs] + sorted(srcs - set(SOURCE_ORDER))
        c["queries"] = sorted(set(c.get("queries") or []) | {qid})
        c["retrieved_on"] = retrieved_on
    out = {"version": 1, "generator": "search_literature.py", "candidates": cands}
    return out, stats


# ——————————————————————————— 检索循环 ———————————————————————————

class RateLimiter:
    """每个源一把：`wait()` 保证与上一次请求相隔 ≥ `interval` 秒（时钟与 sleep 注入）。"""

    def __init__(self, interval: float, monotonic: Callable[[], float], sleep: Callable[[float], None]) -> None:
        self.interval = interval
        self.monotonic = monotonic
        self.sleep = sleep
        self.last: float | None = None

    def wait(self) -> None:
        if self.last is not None:
            gap = self.last + self.interval - self.monotonic()
            if gap > 0:
                self.sleep(round(gap, 3))
        self.last = self.monotonic()


@dataclass
class SearchOutcome:
    hits: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    failures: list[dict[str, Any]] = field(default_factory=list)       # {source, query_id, detail, attempts}
    counts: dict[str, int] = field(default_factory=dict)               # "source:query_id" → 命中条数


Fetch = Callable[..., tuple[int, str]]


def _request(source: str, q: dict[str, Any], *, per_query: int, mailto: str | None,
             keys: dict[str, str | None]) -> tuple[str, dict[str, str]]:
    ua = "SCI-Harness/0.1 (literature search" + (f"; mailto:{mailto}" if mailto else "") + ")"
    headers = {"User-Agent": ua, "Accept": "application/json"}
    yf, yt = q.get("year_from"), q.get("year_to")
    if source == "crossref":
        return crossref_search_url(q["text"], per_query, mailto, year_from=yf, year_to=yt), headers
    if source == "arxiv":
        return arxiv_search_url(q["text"], per_query), {**headers, "Accept": "application/atom+xml"}
    if source == "openalex":
        return openalex_search_url(q["text"], per_query, mailto, keys.get("openalex"), year_from=yf, year_to=yt), headers
    if source == "s2":
        return s2_search_url(q["text"], per_query, year_from=yf, year_to=yt), {**headers, "x-api-key": keys.get("s2") or ""}
    raise ValueError(f"未知源 {source!r}")


def _parse(source: str, text: str) -> list[dict[str, Any]]:
    import json

    if source == "arxiv":
        return parse_arxiv(text)
    payload = json.loads(text)
    return {"crossref": parse_crossref, "openalex": parse_openalex, "s2": parse_s2}[source](payload)


def search(
    queries: list[dict[str, Any]],
    sources: list[str],
    *,
    fetch: Fetch,
    sleep: Callable[[float], None],
    monotonic: Callable[[], float],
    per_query: int = 10,
    mailto: str | None = None,
    keys: dict[str, str | None] | None = None,
    timeout: float = 20.0,
    retries: int = 3,
) -> SearchOutcome:
    """逐条检索式 × 逐源检索。`keys` = `{"s2": S2_API_KEY, "openalex": OPENALEX_API_KEY}`。

    `s2` 没有 key → 不发请求，记一条 failure（`S2_API_KEY 未设置`）。检索式自带 `sources` 时只跑其交集。
    """
    keys = keys or {}
    limiters = {s: RateLimiter(MIN_INTERVAL_S[s], monotonic, sleep) for s in SOURCES}
    out = SearchOutcome()
    for q in queries:
        wanted = [s for s in sources if not q.get("sources") or s in q["sources"]]
        for source in wanted:
            if source == "s2" and not keys.get("s2"):
                out.failures.append({"source": "s2", "query_id": q["id"], "attempts": 0,
                                     "detail": "S2_API_KEY 未设置：Semantic Scholar 无 key 必 429，不查"})
                continue
            url, headers = _request(source, q, per_query=per_query, mailto=mailto, keys=keys)
            detail, attempts, recs = "", 0, None
            for attempt in range(retries + 1):
                attempts = attempt + 1
                limiters[source].wait()
                try:
                    status, text = fetch(url, headers=headers, timeout=timeout)
                except Exception as exc:  # noqa: BLE001 —— 传输层任何异常都是「源不可用」，不是执行错误
                    status, text, detail = None, "", f"{type(exc).__name__}: {exc}"[:300]
                else:
                    detail = f"HTTP {status}"
                if status == 200:
                    try:
                        recs = _parse(source, text)
                    except Exception as exc:  # noqa: BLE001 —— 解析不了 = 这个源这次没给出可用结果
                        detail = f"HTTP 200 但响应解析失败（{type(exc).__name__}: {exc}）"[:300]
                    break
                if status is not None and status not in RETRY_STATUSES:
                    break                      # 4xx（非 429）：重试也一样
                if attempt < retries:
                    sleep(BACKOFF_BASE_S * (2 ** attempt))
            if recs is None:
                snippet = (text or "").strip().replace("\n", " ")[:160]
                out.failures.append({"source": source, "query_id": q["id"], "attempts": attempts,
                                     "detail": detail + (f"；响应：{snippet}" if snippet and status != 200 else "")})
                continue
            out.counts[f"{source}:{q['id']}"] = len(recs)
            out.hits.extend((q["id"], r) for r in recs)
    return out
