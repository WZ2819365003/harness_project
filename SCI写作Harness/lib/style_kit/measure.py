"""`Document` → 文风统计量；多篇合成画像；由画像定阈值（W10-A）。

统计量（范例与本稿同一套口径）：

| 键 | 口径 |
|---|---|
| `abstract_words` / `introduction_words` / `body_words` | 词 = 字母数字串（引用号 `[n]` 不计）；正文 = 引言 … 结论（不含附录、致谢、题注、表、公式、参考文献） |
| `contribution_bullets` / `_claims` / `_disclaimers` | 引言里最后一个提到 contribution 的段之后的列表条目（或段内 `1) … 2) …`）；条目最后一个分句含限定语 / 否定式 → 免责句 |
| `roadmap_sentence` | 引言里有没有 “organized as follows / the rest of the paper …” |
| `related_work_*` | 文献段 = 「相关工作」节的段 ∪ 引言里带引用的段（贡献条目、路线图段除外）；每段引用数 = 段内不同文献号数 |
| `figures` / `tables` / `equations` | 图、表、编号公式数 |
| `references*` | 条目数；年份 = 条目里最后一个年份（去掉 DOI / URL 后）；近五年 = `paper_year − year ≤ 5`（含在印的未来年份）；IEEE Trans 占比 |
| `mean_sentence_length` | 摘要 + 正文的词数 / 句数 |
| `hedge_per_1000_words` | 摘要 + 正文里含限定语的句数 / 词数 × 1000（清单见 `text.DEFAULT_HEDGE_PATTERNS`，画像记实际用的清单） |
| `spelling` | 美式 / 英式变体计数（只存数） |
"""
from __future__ import annotations

import math
import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Sequence

from . import text as T
from .document import Document, Paragraph

__all__ = [
    "RECENT_WINDOW_YEARS",
    "LISTY_DEFAULT_MIN_CITES",
    "DEFAULT_THRESHOLDS",
    "DEFAULT_BASIS",
    "Measures",
    "measure_document",
    "contribution_items",
    "literature_paragraphs",
    "reference_year",
    "aggregate",
    "derive_thresholds",
]

RECENT_WINDOW_YEARS = 5
LISTY_DEFAULT_MIN_CITES = 3

#: 没有范例画像时的缺省阈值（依据：`docs/审阅/试用稿_SCI写法审视_2026-09-27.md` 的 IEEE Transactions 通行写法对照）。
#: 画像里 `thresholds` 是**平铺的数**（W10-B `check_kb` 也读 `thresholds.refs_recent_share_min` / `recent_window_years`），
#: 依据另放 `threshold_basis`。
DEFAULT_THRESHOLDS: dict[str, Any] = {
    "abstract_words_max": 250,
    "hedge_per_1000_words_max": 3.0,
    "refs_min": 30,
    "refs_recent_share_min": 0.30,
    "recent_window_years": RECENT_WINDOW_YEARS,
    "related_work_listy_min_cites": LISTY_DEFAULT_MIN_CITES,
    "spelling_system": "US",
    "contribution_disclaimer_share_max": 0.0,
}
DEFAULT_BASIS: dict[str, str] = {
    "abstract_words_max": "harness 缺省（IEEE Transactions 通行 150–250 词）",
    "hedge_per_1000_words_max": "harness 缺省（审视稿建议每千词 ≤ 3 句）",
    "refs_min": "harness 缺省（IEEE Transactions 通行 30–50 篇）",
    "refs_recent_share_min": "harness 缺省（近五年占相当比例，取 30%）",
    "recent_window_years": "harness 缺省（近五年 = 论文年份 − 文献年份 ≤ 5）",
    "related_work_listy_min_cites": "harness 缺省（一段引 ≥ 3 篇且无比较词 = 罗列）",
    "spelling_system": "harness 缺省（IEEE 用美式拼写）",
    "contribution_disclaimer_share_max": "harness 缺省（贡献条目应是主张句）",
}


@dataclass
class Measures:
    numbers: dict[str, Any]                           # 进画像的数（范例）/ 与阈值比的数（本稿）
    contributions: list[tuple[Paragraph, bool, list[str]]] = field(default_factory=list)   # (条目, 免责?, 命中)
    literature: list[tuple[Paragraph, int, list[str]]] = field(default_factory=list)       # (段, 引用数, 比较词)
    hedge_hits: Counter = field(default_factory=Counter)
    hedge_locations: list[tuple[str, int, str]] = field(default_factory=list)              # (文件, 行, 模式)
    spelling: T.SpellingCount | None = None


# ——————————————————————————— 贡献条目 / 文献段 ———————————————————————————

_INLINE_ENUM_RE = re.compile(r"(?:(?<=\s)|^)\(?(?:\d|i{1,3}|iv|v)\)\s+")


def contribution_items(doc: Document) -> list[Paragraph]:
    """引言里的贡献条目：最后一个「提到 contribution 且后面跟着列表条目」的段之后的连续条目；
    没有列表时，看该段里 `1) … 2) …` 形式的行内枚举。最后一条若含路线图句，从那句起截掉。"""
    intro = doc.section("introduction")
    if intro is None:
        return []
    paras = intro.paragraphs
    for i in range(len(paras) - 1, -1, -1):
        p = paras[i]
        if p.kind != "body" or not T.CONTRIBUTION_LEAD_RE.search(p.text):
            continue
        items: list[Paragraph] = []
        for q in paras[i + 1:]:
            if q.kind != "item":
                break
            items.append(q)
        if not items:
            m = T.CONTRIBUTION_LEAD_RE.search(p.text)
            tail = p.text[m.end():] if m else ""
            parts = [s.strip() for s in _INLINE_ENUM_RE.split(tail)[1:] if s.strip()]
            if len(parts) >= 2:
                items = [Paragraph(text=s, kind="item", file=p.file, line=p.line) for s in parts]
        if items:
            last = items[-1]
            sents = T.split_sentences(last.text)
            for k, s in enumerate(sents):
                if T.has_roadmap(s):
                    kept = " ".join(sents[:k]).strip()
                    items[-1] = Paragraph(text=kept or last.text, kind="item", file=last.file, line=last.line)
                    break
            return items
    return []


def literature_paragraphs(doc: Document, *, max_ref: int | None) -> tuple[list[Paragraph], str]:
    """文献综述段：「相关工作」节全部段 ∪ 引言里带引用的段（贡献条目、路线图段除外）。"""
    out: list[Paragraph] = []
    src: list[str] = []
    rw = doc.section("related_work")
    if rw is not None:
        out.extend(p for p in rw.paragraphs if T.word_count(p.text) >= 5)
        src.append("section")
    intro = doc.section("introduction")
    if intro is not None:
        contrib = {id(p) for p in contribution_items(doc)}
        added = False
        for p in intro.paragraphs:
            if id(p) in contrib or T.has_roadmap(p.text):
                continue
            if T.cited_numbers(p.text, max_ref=max_ref):
                out.append(p)
                added = True
        if added:
            src.append("introduction")
    return out, "+".join(src) if src else "none"


# ——————————————————————————— 参考文献 ———————————————————————————

_DOI_URL_RE = re.compile(r"(?:https?://\S+|doi:\s*\S+|\b10\.\d{4,9}/\S+)", re.IGNORECASE)
_YEAR_RE = re.compile(r"(?<![\d.])(19[5-9]\d|20[0-4]\d)(?![\d])")
_IEEE_TRANS_RE = re.compile(r"\bIEEE\s+Trans(?:actions|\.|\b)", re.IGNORECASE)


def reference_year(entry: str, *, latest: int | None = None) -> int | None:
    clean = _DOI_URL_RE.sub(" ", entry)
    years = [int(y) for y in _YEAR_RE.findall(clean)]
    if latest is not None:
        years = [y for y in years if y <= latest + 1]
    return years[-1] if years else None


def _age_bucket(age: int) -> str:
    if age <= 2:
        return "0-2"
    if age <= 5:
        return "3-5"
    if age <= 10:
        return "6-10"
    return "11+"


# ——————————————————————————— 主函数 ———————————————————————————

def _median(xs: Sequence[float]) -> float | None:
    return float(statistics.median(xs)) if xs else None


def measure_document(doc: Document, hedges: T.HedgeMatcher | None = None,
                     *, listy_min_cites: int = LISTY_DEFAULT_MIN_CITES) -> Measures:
    hedges = hedges or T.HedgeMatcher()
    body_secs = doc.body_sections()
    body_paras = [p for s in body_secs for p in s.paragraphs]
    intro = doc.section("introduction")

    abstract_words = T.word_count(doc.abstract)
    body_words = sum(T.word_count(p.text) for p in body_paras)
    intro_words = sum(T.word_count(p.text) for p in intro.paragraphs) if intro else 0

    # 句子、限定语
    units: list[tuple[str, str, int]] = []
    if doc.abstract:
        units.append((doc.abstract, doc.abstract_file, doc.abstract_line))
    units.extend((p.text, p.file, p.line) for p in body_paras)
    n_sent = 0
    n_sent_words = 0
    hedge_sents = 0
    hits_counter: Counter = Counter()
    locations: list[tuple[str, int, str]] = []
    for text, file, line in units:
        for s in T.split_sentences(text):
            n_sent += 1
            n_sent_words += T.word_count(s)
            hits = hedges.hits(s)
            if hits:
                hedge_sents += 1
                hits_counter.update(hits)
                locations.append((file, line, hits[0]))
    total_words = abstract_words + body_words
    hedge_density = round(hedge_sents / total_words * 1000, 2) if total_words else 0.0

    # 贡献条目
    items = contribution_items(doc)
    contrib = []
    for it in items:
        disc, hits = T.is_disclaimer(it.text, hedges)
        contrib.append((it, disc, hits))
    n_disc = sum(1 for _, d, _ in contrib if d)

    # 参考文献
    refs = doc.references
    n_refs = len(refs)
    raw_years = [reference_year(r) for r in refs]
    known = [y for y in raw_years if y is not None]
    paper_year = doc.year or (max(known) if known else None)
    years = [reference_year(r, latest=paper_year) for r in refs] if paper_year else raw_years
    dated = [y for y in years if y is not None]
    recent = [y for y in dated if paper_year is not None and paper_year - y <= RECENT_WINDOW_YEARS]
    ages = Counter(_age_bucket(max(0, paper_year - y)) for y in dated) if paper_year else Counter()
    ages["unknown"] = n_refs - len(dated)
    ieee_trans = sum(1 for r in refs if _IEEE_TRANS_RE.search(r))

    # 文献段
    lit, lit_source = literature_paragraphs(doc, max_ref=n_refs or None)
    lit_rows = []
    for p in lit:
        cites = len(T.cited_numbers(p.text, max_ref=n_refs or None))
        lit_rows.append((p, cites, T.comparison_terms(p.text)))
    cites_pp = [c for _, c, _ in lit_rows]
    with_cmp = sum(1 for _, _, terms in lit_rows if terms)
    listy = sum(1 for _, c, terms in lit_rows if c >= listy_min_cites and not terms)
    uncompared_max = max((c for _, c, terms in lit_rows if not terms), default=0)

    # 拼写
    sc = T.spelling_count(t for t, _, _ in units)

    numbers: dict[str, Any] = {
        "year": paper_year,
        "abstract_words": abstract_words,
        "introduction_words": intro_words,
        "body_words": body_words,
        "contribution_bullets": len(items),
        "contribution_claims": len(items) - n_disc,
        "contribution_disclaimers": n_disc,
        "roadmap_sentence": int(bool(intro and any(T.has_roadmap(p.text) for p in intro.paragraphs))),
        "related_work_source": lit_source,
        "related_work_paragraphs": len(lit_rows),
        "related_work_cites_per_paragraph_median": _median(cites_pp),
        "related_work_cites_per_paragraph_max": max(cites_pp) if cites_pp else 0,
        "related_work_comparison_share": round(with_cmp / len(lit_rows), 4) if lit_rows else None,
        "related_work_uncompared_cites_max": uncompared_max,
        "related_work_listy_paragraphs": listy,
        "figures": doc.figures,
        "tables": doc.tables,
        "equations": doc.equations,
        "references": n_refs,
        "references_with_year": len(dated),
        "references_year_median": _median(dated),
        "references_recent_share": round(len(recent) / n_refs, 4) if n_refs else None,
        "references_age_distribution": {k: ages.get(k, 0) for k in ("0-2", "3-5", "6-10", "11+", "unknown")},
        "references_ieee_trans_share": round(ieee_trans / n_refs, 4) if n_refs else None,
        "sentences": n_sent,
        "mean_sentence_length": round(n_sent_words / n_sent, 2) if n_sent else None,
        "hedge_sentences": hedge_sents,
        "hedge_per_1000_words": hedge_density,
        "spelling": {"us": sc.us, "uk": sc.uk, "system": sc.system, "us_share": sc.us_share,
                     "families": sc.families},
    }
    return Measures(numbers=numbers, contributions=contrib, literature=lit_rows,
                    hedge_hits=hits_counter, hedge_locations=locations, spelling=sc)


# ——————————————————————————— 合成与阈值 ———————————————————————————

AGG_KEYS = (
    "abstract_words", "introduction_words", "body_words", "contribution_bullets", "contribution_claims",
    "contribution_disclaimers", "roadmap_sentence", "related_work_paragraphs",
    "related_work_cites_per_paragraph_median", "related_work_cites_per_paragraph_max",
    "related_work_comparison_share", "related_work_uncompared_cites_max", "related_work_listy_paragraphs",
    "figures", "tables", "equations", "references", "references_year_median", "references_recent_share",
    "references_ieee_trans_share", "sentences", "mean_sentence_length", "hedge_sentences",
    "hedge_per_1000_words",
)


def _stat(xs: list[float]) -> dict[str, Any]:
    xs = [x for x in xs if x is not None]
    if not xs:
        return {"median": None, "min": None, "max": None, "n": 0}
    med = statistics.median(xs)
    return {"median": round(float(med), 4), "min": min(xs), "max": max(xs), "n": len(xs)}


def aggregate(papers: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """每个数值统计量 → 中位数 + 最小 / 最大；拼写按全部变体合计；年龄分布合计。"""
    agg: dict[str, Any] = {k: _stat([p.get(k) for p in papers]) for k in AGG_KEYS}
    us = sum(p["spelling"]["us"] for p in papers)
    uk = sum(p["spelling"]["uk"] for p in papers)
    systems = Counter(p["spelling"]["system"] for p in papers)
    agg["spelling"] = {
        "us": us, "uk": uk, "us_share": round(us / (us + uk), 4) if us + uk else None,
        "systems": dict(systems),
        "dominant": "US" if us >= 4 * max(uk, 0.25) else ("UK" if uk >= 4 * max(us, 0.25) else "mixed"),
    }
    dist: Counter = Counter()
    for p in papers:
        dist.update(p["references_age_distribution"])
    total = sum(dist.values())
    agg["references_age_distribution"] = {
        "counts": {k: dist.get(k, 0) for k in ("0-2", "3-5", "6-10", "11+", "unknown")},
        "shares": {k: round(dist.get(k, 0) / total, 4) if total else None
                   for k in ("0-2", "3-5", "6-10", "11+", "unknown")},
    }
    return agg


def derive_thresholds(agg: dict[str, Any], n_papers: int) -> tuple[dict[str, Any], dict[str, str]]:
    """画像 → `(thresholds, threshold_basis)`（写进 `exemplar_profile.json`，可人工改；没法从范例定的键不写，检查时回落缺省）。

    - 摘要上限 = 范例最大值 × 1.10（向上取整）：三篇样本的上沿加一成余量；
    - 限定语密度上限 = max(范例最大值 × 1.5, 范例中位数 × 2)：范例里的限定句多是正常的 is not / cannot，给一半余量；
    - 引用数下限 = 范例最小值；近五年占比下限 = 范例最小值 × 0.75（样本年代不一，放宽一档）；
    - 罗列段引用数下限 = max(3, 范例「无比较词文献段」的最大引用数 + 1)：范例自己也有的写法不报；
    - 拼写体系 = 范例主导体系；贡献条目免责占比上限 = 范例最大值。
    """
    tag = f"范例 {n_papers} 篇"
    th: dict[str, Any] = {}
    basis: dict[str, str] = {}
    a = agg["abstract_words"]
    if a["max"] is not None:
        th["abstract_words_max"] = int(math.ceil(a["max"] * 1.10))
        basis["abstract_words_max"] = f"{tag}摘要词数最大值 {a['max']} × 1.10"
    h = agg["hedge_per_1000_words"]
    if h["max"] is not None:
        th["hedge_per_1000_words_max"] = round(max(h["max"] * 1.5, (h["median"] or 0) * 2), 2)
        basis["hedge_per_1000_words_max"] = f"{tag}限定句密度 max(最大值 {h['max']} × 1.5, 中位数 {h['median']} × 2)"
    r = agg["references"]
    if r["min"] is not None:
        th["refs_min"] = int(r["min"])
        basis["refs_min"] = f"{tag}参考文献数最小值"
    rs = agg["references_recent_share"]
    if rs["min"] is not None:
        th["refs_recent_share_min"] = round(rs["min"] * 0.75, 4)
        basis["refs_recent_share_min"] = f"{tag}近五年占比最小值 {rs['min']} × 0.75"
    th["recent_window_years"] = RECENT_WINDOW_YEARS
    basis["recent_window_years"] = "论文年份 − 文献年份 ≤ 5 算近五年（范例的论文年份取 PDF CreationDate）"
    u = agg["related_work_uncompared_cites_max"]
    if u["max"] is not None:
        th["related_work_listy_min_cites"] = int(max(LISTY_DEFAULT_MIN_CITES, u["max"] + 1))
        basis["related_work_listy_min_cites"] = f"max(3, {tag}无比较词文献段的最大引用数 {u['max']} + 1)"
    sp = agg.get("spelling") or {}
    if sp.get("dominant") in ("US", "UK"):
        th["spelling_system"] = sp["dominant"]
        basis["spelling_system"] = f"{tag}拼写变体合计 美式 {sp['us']} / 英式 {sp['uk']}"
    cb = agg["contribution_bullets"]
    cd = agg["contribution_disclaimers"]
    if cb["max"]:
        th["contribution_disclaimer_share_max"] = round((cd["max"] or 0) / cb["max"], 4)
        basis["contribution_disclaimer_share_max"] = (
            f"{tag}贡献条目里的免责句（最多 {cd['max']} 条 / 条目最多 {cb['max']} 条）")
    return th, basis
