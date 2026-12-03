"""纯文本度量（W10-A）：词、句、引用号、限定语、拼写体系、贡献条目形态、路线图句、比较词。

PDF 读入与 TeX 读入都先变成纯文本段落（引用一律写成 IEEE 的 `[n]` 形），再由这里的函数计量——
范例画像与本稿用**同一份**计量代码，阈值才有可比性。

本模块不读盘、不写盘。
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Sequence

__all__ = [
    "DEFAULT_HEDGE_PATTERNS",
    "DISCLAIMER_EXTRA_PATTERNS",
    "COMPARISON_TERMS",
    "SPELLING_FAMILIES",
    "ROADMAP_RE",
    "CONTRIBUTION_LEAD_RE",
    "strip_citations",
    "words",
    "word_count",
    "split_sentences",
    "cited_numbers",
    "HedgeMatcher",
    "SpellingCount",
    "spelling_count",
    "last_clause",
    "is_disclaimer",
    "has_roadmap",
    "comparison_terms",
]

#: 限定语清单（缺省；可由 `build_exemplar_profile.py --hedge-patterns <json>` 换掉，画像里记下实际用的清单，
#: `check_style` 用画像里的清单计量本稿——两边同一把尺子）。一句含任一模式即算一个「限定句」。
DEFAULT_HEDGE_PATTERNS: tuple[str, ...] = (
    "not recorded", "cannot", "can not", "no claim", "is not", "are not", "was not", "were not",
    "not available", "not inspected", "unknown", "not an independent", "not attributed",
    "not recomputed", "not rebuilt", "not reconstructed", "not compared", "not comparable",
    "not verified", "not released", "not claimed", "not established", "not estimated",
    "not tested", "neither", "does not claim", "do not claim",
)

#: 判贡献条目「免责」时，在限定语清单之外再认的否定形（只看条目最后一个分句）。
DISCLAIMER_EXTRA_PATTERNS: tuple[str, ...] = (
    r"\bneither\b",
    r"\bnor\b",
    r"\b(?:is|are|was|were|be|been|has|have|had|does|do|did|can|could|will|would|may|might|must|should)\s+not\b",
    r"\b\w+n[’']t\b",
    r"\bcannot\b",
    r"\bno\s+(?:claim|attempt|causal|comparison|attribution|guarantee)\b",
)

#: 相关工作的「比较 / 综合」词：一段引了很多文献、却一个比较词都没有 → 逐条罗列（`related_work_listy`）。
#: 刻意不收 but / while / yet（太常见，收了就几乎不会报）。
COMPARISON_TERMS: tuple[str, ...] = (
    "however", "whereas", "unlike", "in contrast", "by contrast", "compared with", "compared to",
    "in comparison", "nevertheless", "nonetheless", "although", "though", "rather than", "instead",
    "outperform", "outperforms", "outperformed", "superior", "inferior", "drawback", "drawbacks",
    "limitation", "limitations", "limited", "shortcoming", "shortcomings", "fail to", "fails to",
    "failed to", "suffer", "suffers", "suffered", "lack", "lacks", "lacking", "overlook", "overlooked",
    "neglect", "neglected", "ignore", "ignored", "differ", "differs", "difference", "differences",
    "gap", "similar to", "similarly", "likewise", "on the other hand", "in common",
)

# ——————————————————————————— 拼写体系 ———————————————————————————

_IZE_STEMS = (
    "organ", "optim", "normal", "character", "minim", "maxim", "util", "recogn", "real", "general",
    "standard", "initial", "regular", "summar", "parameter", "visual", "categor", "emphas", "priorit",
    "penal", "stabil", "synchron", "discret", "digit", "linear", "local", "random", "custom", "final",
    "special", "author", "harmon", "capital", "central", "decentral", "quant", "token", "vector",
    "serial", "modern", "symbol", "hypothes", "synthes", "critic", "legal", "memor", "neutral", "equal",
    "familiar", "formal", "global", "polar", "magnet", "energ", "mobil", "sensit", "econom", "theor",
    "apolog", "individual", "contextual", "conceptual", "operational", "parallel", "virtual", "rational",
    "industrial", "commercial", "personal", "revolution", "sympath", "fertil", "steril", "subsid",
    "organ", "prioritis",
)
_IZE_SUFFIX = r"(?:e|es|ed|ing|ation|ations|er|ers|able)"

#: 族名 → (美式正则, 英式正则)。英式正则为 None 的族只有美式（反之亦然）。计数只存数，不存词。
SPELLING_FAMILIES: dict[str, tuple[str | None, str | None]] = {
    "ize_ise": (
        r"\b(?:" + "|".join(sorted(set(_IZE_STEMS))) + r")iz" + _IZE_SUFFIX + r"\b",
        r"\b(?:" + "|".join(sorted(set(_IZE_STEMS))) + r")is" + _IZE_SUFFIX + r"\b",
    ),
    "yze_yse": (
        r"\b(?:analy|paraly|cataly|dialy|electroly|hydroly)z(?:e|ed|ing|er|ers)\b",
        r"\b(?:analy|paraly|cataly|dialy|electroly|hydroly)s(?:e|ed|ing|er|ers)\b",
    ),
    "or_our": (
        r"\b(?:behavio|colo|neighbo|favo|labo|hono|harbo|rumo|vapo|humo|flavo|vigo|endeavo|odo|savo|armo|"
        r"tumo|valo|fervo|demeano)r(?:s|ed|ing|al|ally|able|ably|ite|ites|hood|hoods|less|ful|ist|ists)?\b",
        r"\b(?:behavio|colo|neighbo|favo|labo|hono|harbo|rumo|vapo|humo|flavo|vigo|endeavo|odo|savo|armo|"
        r"tumo|valo|fervo|demeano)ur(?:s|ed|ing|al|ally|able|ably|ite|ites|hood|hoods|less|ful|ist|ists)?\b",
    ),
    "l_ll": (
        r"\b(?:model|label|travel|signal|cancel|fuel|level|tunnel|channel|total|counsel|marshal|dial|"
        r"equal|jewel|pedal|quarrel|rival|shovel)(?:ed|ing|er|ers)\b",
        r"\b(?:model|label|travel|signal|cancel|fuel|level|tunnel|channel|total|counsel|marshal|dial|"
        r"equal|jewel|pedal|quarrel|rival|shovel)l(?:ed|ing|er|ers)\b",
    ),
    "er_re": (
        r"\b(?:cent|fib|lit|theat|spect)er(?:s|ed|ing)?\b",
        r"\b(?:cent|fib|lit|theat|spect)(?:re|res|red|ring)\b",
    ),
    "ense_ence": (
        r"\b(?:defen|offen|preten)ses?\b",
        r"\b(?:defen|offen|preten)ces?\b",
    ),
    "ment_ement": (
        r"\b(?:judg|acknowledg)ments?\b",
        r"\b(?:judg|acknowledg)ements?\b",
    ),
    "uk_only": (
        None,
        r"\b(?:programmes?|aluminium|learnt|spelt|whilst|amongst)\b",
    ),
}

_SPELLING_RES: dict[str, tuple[re.Pattern[str] | None, re.Pattern[str] | None]] = {
    fam: (re.compile(us, re.IGNORECASE) if us else None, re.compile(uk, re.IGNORECASE) if uk else None)
    for fam, (us, uk) in SPELLING_FAMILIES.items()
}

# ——————————————————————————— 结构句式 ———————————————————————————

ROADMAP_RE = re.compile(
    r"\b(?:organi[sz]ed|structured|arranged|outlined)\s+as\s+follows\b"
    r"|\b(?:remainder|rest)\s+of\s+(?:this|the)\s+(?:paper|article|manuscript|work)\b"
    r"|\bthis\s+(?:paper|article|manuscript)\s+is\s+(?:organi[sz]ed|structured)\b",
    re.IGNORECASE,
)

CONTRIBUTION_LEAD_RE = re.compile(r"\bcontribution", re.IGNORECASE)

# ——————————————————————————— 词与句 ———————————————————————————

_CITE_BETWEEN_RE = re.compile(r"\[\s*(\d{1,3})\s*\]\s*[-–—]\s*\[\s*(\d{1,3})\s*\]")
_CITE_GROUP_RE = re.compile(r"\[\s*(\d{1,3}(?:\s*[-–—,]\s*\d{1,3})*)\s*,?\s*\]")
_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:[.'’\-][A-Za-z0-9]+)*")


def strip_citations(text: str) -> str:
    """去掉 `[n]` / `[1-3]` / `[4]–[6]` 引用号（词数不计引用号）。"""
    text = _CITE_BETWEEN_RE.sub(" ", text)
    return _CITE_GROUP_RE.sub(" ", text)


def words(text: str) -> list[str]:
    return _WORD_RE.findall(strip_citations(text))


def word_count(text: str) -> int:
    return len(words(text))


_ABBREVIATIONS = (
    "et al.", "e.g.", "i.e.", "Fig.", "Figs.", "Eq.", "Eqs.", "Ref.", "Refs.", "Sec.", "Secs.", "No.",
    "no.", "vs.", "cf.", "approx.", "Vol.", "vol.", "pp.", "resp.", "Prof.", "Dr.", "Tab.", "a.k.a.",
    "w.r.t.", "Ch.", "Eqn.", "Mr.", "Ms.",
)
_ABBR_RE = re.compile("|".join(re.escape(a) for a in sorted(_ABBREVIATIONS, key=len, reverse=True)))
_PLACEHOLDER = "․"      # one dot leader：句点的替身，断句后换回
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])[\"'”’)\]]*\s+(?=[\"'“‘(\[]?[A-Z0-9])")


def split_sentences(text: str) -> list[str]:
    """断句（句末 `.!?` + 空白 + 大写/数字开头）；常见缩写（et al.、Fig.、e.g. …）不断。"""
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    protected = _ABBR_RE.sub(lambda m: m.group(0).replace(".", _PLACEHOLDER), text)
    parts = _SENT_SPLIT_RE.split(protected)
    out = []
    for p in parts:
        s = p.replace(_PLACEHOLDER, ".").strip()
        if s and word_count(s) > 0:
            out.append(s)
    return out


def cited_numbers(text: str, *, max_ref: int | None = None) -> set[int]:
    """段内引用到的文献号集合（`[1-3]` 展开；`[4]–[6]` 展开）。`max_ref` 给了就丢掉越界号。"""
    nums: set[int] = set()

    def add_range(a: int, b: int) -> None:
        if a <= b and b - a <= 50:
            nums.update(range(a, b + 1))
        else:
            nums.update((a, b))

    def between(m: re.Match[str]) -> str:
        add_range(int(m.group(1)), int(m.group(2)))
        return " "

    rest = _CITE_BETWEEN_RE.sub(between, text)
    for m in _CITE_GROUP_RE.finditer(rest):
        for part in re.split(r"\s*,\s*", m.group(1)):
            bounds = re.split(r"\s*[-–—]\s*", part)
            if len(bounds) == 2 and bounds[0] and bounds[1]:
                add_range(int(bounds[0]), int(bounds[1]))
            elif bounds and bounds[0]:
                nums.add(int(bounds[0]))
    nums.discard(0)
    if max_ref is not None:
        nums = {n for n in nums if n <= max_ref}
    return nums


# ——————————————————————————— 限定语 ———————————————————————————

def _phrase_re(p: str) -> str:
    return r"\b" + r"\s+".join(re.escape(w) for w in p.split()) + r"\b"


class HedgeMatcher:
    """限定语匹配器：一句里命中了哪些模式（大小写不敏感、按词边界）。"""

    def __init__(self, patterns: Sequence[str] = DEFAULT_HEDGE_PATTERNS) -> None:
        pats = [p.strip() for p in patterns if p and p.strip()]
        if not pats:
            raise ValueError("限定语清单是空的")
        self.patterns: tuple[str, ...] = tuple(pats)
        self._res = [(p, re.compile(_phrase_re(p), re.IGNORECASE)) for p in self.patterns]

    def hits(self, sentence: str) -> list[str]:
        return [p for p, rx in self._res if rx.search(sentence)]


# ——————————————————————————— 拼写体系 ———————————————————————————

@dataclass
class SpellingCount:
    us: int = 0
    uk: int = 0
    families: dict[str, dict[str, int]] = field(default_factory=dict)
    uk_words: Counter = field(default_factory=Counter)      # 只给本稿的告警用；画像不存词
    us_words: Counter = field(default_factory=Counter)

    @property
    def system(self) -> str:
        if self.us and self.uk:
            return "mixed"
        if self.us:
            return "US"
        if self.uk:
            return "UK"
        return "none"

    @property
    def us_share(self) -> float | None:
        total = self.us + self.uk
        return round(self.us / total, 4) if total else None


def spelling_count(texts: Iterable[str]) -> SpellingCount:
    sc = SpellingCount(families={fam: {"us": 0, "uk": 0} for fam in SPELLING_FAMILIES})
    for text in texts:
        for fam, (us_re, uk_re) in _SPELLING_RES.items():
            if us_re is not None:
                for m in us_re.finditer(text):
                    sc.families[fam]["us"] += 1
                    sc.us += 1
                    sc.us_words[m.group(0).lower()] += 1
            if uk_re is not None:
                for m in uk_re.finditer(text):
                    sc.families[fam]["uk"] += 1
                    sc.uk += 1
                    sc.uk_words[m.group(0).lower()] += 1
    return sc


# ——————————————————————————— 贡献条目 / 路线图 / 比较词 ———————————————————————————

_TRAILING_PAREN_RE = re.compile(r"\s*\([^()]*\)\s*([.;:]?)\s*$")


def last_clause(text: str) -> str:
    """条目最后一句的最后一个分句（去掉句末的 `(Section …)` 括注）。分句界：`; , : — –`。"""
    sents = split_sentences(text)
    last = sents[-1] if sents else text.strip()
    prev = None
    while prev != last:
        prev = last
        last = _TRAILING_PAREN_RE.sub(r"\1", last).strip()
    parts = [p.strip() for p in re.split(r"[;,:]\s+|\s+[—–]\s+|—", last) if p.strip()]
    return parts[-1] if parts else last


def is_disclaimer(text: str, hedges: HedgeMatcher) -> tuple[bool, list[str]]:
    """条目以否定 / 免责分句结尾 → `(True, 命中的模式)`。"""
    clause = last_clause(text)
    hits = list(hedges.hits(clause))
    for pat in DISCLAIMER_EXTRA_PATTERNS:
        m = re.search(pat, clause, re.IGNORECASE)
        if m and m.group(0).lower() not in (h.lower() for h in hits):
            hits.append(m.group(0).lower())
    return bool(hits), hits


def has_roadmap(text: str) -> bool:
    return bool(ROADMAP_RE.search(text))


_COMPARISON_RES = [(t, re.compile(_phrase_re(t), re.IGNORECASE)) for t in COMPARISON_TERMS]


def comparison_terms(text: str) -> list[str]:
    return [t for t, rx in _COMPARISON_RES if rx.search(text)]
