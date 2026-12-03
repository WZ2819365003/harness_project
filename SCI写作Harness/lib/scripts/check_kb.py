#!/usr/bin/env python3
"""S1_5 知识库闸：`bib/kb/**` × `paper/refs.bib` × `bib/candidates.json` × `bib/queries.json`（W10-B）。

**只读、不联网。** 从 `bib/kb/` 重算，不信任 `bib/kb_index.json`（那是给人和写作阶段看的摘要）。

| rule | severity | 判什么 |
|---|---|---|
| `kb_note_missing`（缺口 `kb_note_missing:<key>`） | review gap / submission block | `paper/refs.bib` 的条目在知识库里没有笔记（`bib/kb/<key>/notes.md`；键不同时按 DOI 对上也算） |
| `kb_note_incomplete`（同一缺口） | review gap / submission block | 有笔记但缺固定标题，或前六节有空着的（问题/方法/数据/指标/关键数字/与本文主张的关系） |
| `kb_provenance_missing` | block | 知识库条目（不论引没引）没有 meta.json、坏 JSON、不过 `kb_meta.schema.json`、缺 source_url/retrieved_on；登记的文件缺失或 sha256 不符；目录里有未登记的取回文件 |
| `kb_fulltext_without_license` | block | 存了 `fulltext.txt`，但 `fulltext_allowed` 不是 true，或依据不成立（open_license 却不是开放许可；user_supplied 却没写材料） |
| `kb_quote_too_long` | block | 「可引句」某句 > 15 词（英文按词、汉字按字） |
| `kb_quote_malformed` | block | 「可引句」某行不是 `- "<原句>" (<页码或节号>)` 形（缺引号或缺定位） |
| `kb_quote_mismatch` | block | W10-D：「可引句」某句在存档原文里找不到（逐字，只放宽空白：`kb_kit.notes.normalize_quote_text`）——存了 `fulltext.txt` 的对摘要 ∪ 全文核；只存了 `abstract.txt` 的只核定位写成摘要（`abstract` / `摘要`）的句子。没存原文、或只存摘要而句子定位在正文页码的，无从核，不报（人类可读输出计数） |
| `bib_recent_share_low` | warn | 文献底（refs.bib 条目 ∪ 不在 refs.bib 里的知识库条目）近 5 年（参照年 − 年份 ≤ 5，与 W10-A 画像同口径）占比 < 阈值（`exemplar_profile.json` 的 `thresholds.bib_recent_share_min`，否则 `thresholds.refs_recent_share_min`，缺省 0.3；窗口 `thresholds.recent_window_years`，缺省 5） |
| `candidates_untriaged` | warn | `bib/candidates.json` 里还有没筛（无 `triage` 或 `pending`）的候选 |
| `queries_invalid` / `candidates_invalid` | block | 两份文件存在但不过 schema（不存在由 runner 的 `product_missing` 管） |

**可引句与存档原文**（W10-D）：`support_from_kb` 登记的是笔记里的可引句（`quote` + `quote_sha256`，S2 `check_bib`
核记录与笔记那一句一致）；本闸核那一句本身是存下来的摘要/全文里的原句——两段合起来，复核人在证据包里看到的引句
能一路追到取回的原文。本闸不读 `bib/verification.json`（S2 产物，不在 S1_5 指纹里）。

**为什么按 refs.bib 查而不读正文**：正文 `\\cite` 的键必在 refs.bib 里（否则 S5 `cite_key_unknown`），
所以「refs.bib 每条都有笔记」覆盖「每个被引的键都有笔记」；正文是 S5 产物，S1_5 的指纹不含它
（改一句正文不该把 S1_5–S4 全冲成 STALE）。refs.bib 是 S2 产物，经阶段表 `{project}/paper/refs.bib`
规则输入进 S1_5 指纹：refs.bib 加了条目，S1_5 当场 STALE。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/check_kb.py --target review
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.paths import project_paths  # noqa: E402
from core.protocol import Finding, Gap, GateResult, run_gate_main  # noqa: E402
from kb_kit import kb as K  # noqa: E402
from kb_kit import notes as N  # noqa: E402
from tex_kit import bib as B  # noqa: E402

BIB_FILE = "paper/refs.bib"
QUERIES_FILE = "bib/queries.json"
CANDIDATES_FILE = "bib/candidates.json"
OWNER_KB = "驱动模型/作者（文献知识库）"
DEFAULT_RECENT_SHARE = 0.3
DEFAULT_RECENT_WINDOW = 5
PROFILE_NAME = "exemplar_profile.json"


def current_year() -> int:
    """「近 5 年」的参照年（测试 monkeypatch 这里）。"""
    return date.today().year


def _read_json(p: Path) -> tuple[Any, str | None]:
    try:
        return json.loads(p.read_text(encoding="utf-8")), None
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        return None, f"不是合法 JSON（{exc}）"


def recent_share_threshold(config_dir: Path) -> tuple[float, int, str]:
    """`(阈值, 窗口年数, 出处)`。画像按 `config/paper.json` 的 journal/article_type 找
    `assets/journals/<J>/<type>/exemplar_profile.json`；读不到 → 缺省 0.3 / 5 年。"""
    try:
        paper = json.loads((config_dir / "paper.json").read_text(encoding="utf-8"))
        prof_path = paths.journals_dir() / paper["journal"] / paper["article_type"] / PROFILE_NAME
        prof = json.loads(prof_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError, TypeError):
        return DEFAULT_RECENT_SHARE, DEFAULT_RECENT_WINDOW, "default"
    th = prof.get("thresholds") if isinstance(prof, dict) and isinstance(prof.get("thresholds"), dict) else {}
    window = th.get("recent_window_years")
    window = window if isinstance(window, int) and window > 0 else DEFAULT_RECENT_WINDOW
    for name in ("bib_recent_share_min", "refs_recent_share_min"):
        v = th.get(name)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1:
            return float(v), window, f"assets/journals/{paper['journal']}/{paper['article_type']}/{PROFILE_NAME}"
    return DEFAULT_RECENT_SHARE, window, "default"


def main(args: argparse.Namespace) -> GateResult:
    P = project_paths()
    root = P["root"]
    target = args.target
    gap_sev = "gap" if target == "review" else "block"
    result = GateResult(target=target)
    gaps: dict[str, Gap] = {}

    entries = K.scan(root / K.KB_REL)
    quote_tally = {"found": 0, "mismatch": 0, "unverifiable": 0}
    by_key = {e.key: e for e in entries}
    by_doi = {e.doi: e for e in entries if e.doi}

    # —— 每条知识库条目：来源、许可、可引句（不论引没引）——
    for e in entries:
        rel_dir = f"{K.KB_REL}/{e.key}"
        for why in K.provenance_problems(e):
            result.add(Finding(file=f"{rel_dir}/meta.json", line=0, rule="kb_provenance_missing", severity="block",
                               message=f"{e.key}：{why}。知识库每条都要能追溯到从哪取、哪天取、什么许可、存下的是不是取回时那份",
                               extra={"key": e.key}))
        ft = K.fulltext_problems(e)
        if ft:
            result.add(Finding(file=f"{rel_dir}/fulltext.txt", line=0, rule="kb_fulltext_without_license",
                               severity="block",
                               message=f"{e.key}：{'；'.join(ft)}。没有开放许可或用户自备依据的全文不得存进项目——"
                                       f"删掉 fulltext.txt，只留摘要与笔记",
                               extra={"key": e.key, "problems": ft}))
        notes = e.notes()
        if notes is None:
            continue
        for q in notes.quotes:
            if q.words > N.QUOTE_MAX_WORDS:
                result.add(Finding(file=f"{rel_dir}/notes.md", line=q.line, rule="kb_quote_too_long", severity="block",
                                   message=f"{e.key} 的可引句（{q.location}）有 {q.words} 词，超过 {N.QUOTE_MAX_WORDS} 词："
                                           f"只原样引短句，长的用自己的话写进前六节",
                                   extra={"key": e.key, "words": q.words, "location": q.location}))
        sources = K.stored_sources(e.path)
        for q in notes.quotes:
            status, _hit = K.quote_source_status(q.text, q.location, sources)
            quote_tally[status] += 1
            if status != "mismatch":
                continue
            against = "摘要与全文" if "fulltext.txt" in sources else "摘要"
            result.add(Finding(file=f"{rel_dir}/notes.md", line=q.line, rule="kb_quote_mismatch", severity="block",
                               message=(f"{e.key} 的可引句（{q.location}）「{q.text[:60]}」在存档的{against}里找不到原句"
                                        f"（逐字比较，只放宽空白）：可引句只抄取回原文里的原句；改成原文那一句，"
                                        f"或写对定位"),
                               extra={"key": e.key, "location": q.location, "checked": sorted(sources)}))
        for line, raw in notes.malformed:
            result.add(Finding(file=f"{rel_dir}/notes.md", line=line, rule="kb_quote_malformed", severity="block",
                               message=f"{e.key} 的可引句行不合格式：{raw[:80]!r}；应为 - \"<原句>\" (<页码或节号>)",
                               extra={"key": e.key}))

    # —— refs.bib 的每条都要有完整笔记 ——
    bib_path = P["paper"] / "refs.bib"
    bib_entries: list[B.BibEntry] = []
    if bib_path.is_file():
        bib_entries = list(B.read_bib(bib_path).entries)
    matched: set[str] = set()

    def note_gap(key: str, rule: str, line: int, message: str) -> None:
        gid = f"kb_note_missing:{key}"
        result.add(Finding(file=BIB_FILE, line=line, rule=rule, severity=gap_sev, message=message,
                           extra={"key": key, "gap_id": gid}))
        gaps.setdefault(gid, Gap(
            gap_id=gid, blocked_claims=[],
            closing_condition=(f"为 {key} 建知识库笔记 bib/kb/{key}/（meta.json + abstract.txt + notes.md 七节齐全），"
                               f"再跑 build_kb_index.py 与 check_kb.py"),
            owner=OWNER_KB, status="open"))

    for be in bib_entries:
        e = by_key.get(be.key) or by_doi.get(B.norm_doi(be.get("doi")) or "")
        if e is not None:
            matched.add(e.key)
        notes = e.notes() if e is not None else None
        if e is None or notes is None:
            where = "没有 bib/kb/" + be.key + "/" if e is None else f"bib/kb/{e.key}/ 里没有 notes.md"
            note_gap(be.key, "kb_note_missing", be.line,
                     f"{be.key} 在 refs.bib 里，但知识库没有它的笔记（{where}）：被引的每篇都要先读过、记下问题/方法/数据/"
                     f"指标/关键数字/与本文主张的关系")
            continue
        if not notes.complete:
            parts = []
            if notes.missing:
                parts.append("缺标题 " + "、".join(notes.missing))
            if notes.empty:
                parts.append("空着的节 " + "、".join(notes.empty))
            note_gap(be.key, "kb_note_incomplete", be.line,
                     f"{be.key} 的笔记 bib/kb/{e.key}/notes.md 不完整：{'；'.join(parts)}")

    # —— 近 5 年占比 ——
    years: list[int] = [y for y in (B.entry_year(be) for be in bib_entries) if y]
    for e in entries:
        if e.key in matched:
            continue
        y = (e.meta or {}).get("year") if isinstance(e.meta, dict) else None
        if isinstance(y, int) and not isinstance(y, bool):
            years.append(y)
    if years:
        threshold, window, source = recent_share_threshold(P["config"])
        ref = current_year()
        # 与 W10-A 画像同口径（build_exemplar_profile：paper_year − ref_year ≤ 5，在印的未来年份也算）
        recent = sum(1 for y in years if ref - y <= window)
        share = recent / len(years)
        if share < threshold:
            result.add(Finding(
                file=BIB_FILE if bib_entries else K.KB_REL, line=0, rule="bib_recent_share_low", severity="warn",
                message=(f"文献底近 {window} 年（{ref - window} 年及以后）的只有 {recent}/{len(years)} = {share:.0%}，"
                         f"低于 {threshold:.0%}（{'缺省' if source == 'default' else source}）：补检近年工作"),
                extra={"share": round(share, 4), "recent": recent, "total": len(years), "threshold": threshold,
                       "threshold_source": source, "window_years": window, "reference_year": ref}))

    # —— 检索式与候选 ——
    for rel, schema, rule in ((QUERIES_FILE, "queries.schema.json", "queries_invalid"),
                              (CANDIDATES_FILE, "candidates.schema.json", "candidates_invalid")):
        p = root / rel
        if not p.is_file():
            continue
        doc, err = _read_json(p)
        errs = [((), err)] if err else B.schema_errors(doc, schema)
        for path, msg in errs[:10]:
            result.add(Finding(file=rel, line=0, rule=rule, severity="block",
                               message=f"{'/'.join(map(str, path)) or '(顶层)'}: {msg}"))
        if rel == CANDIDATES_FILE and not errs:
            pending = [c["id"] for c in doc["candidates"]
                       if (c.get("triage") or {}).get("decision", "pending") == "pending"]
            if pending:
                result.add(Finding(
                    file=rel, line=0, rule="candidates_untriaged", severity="warn",
                    message=(f"{len(pending)}/{len(doc['candidates'])} 条候选还没筛（无 triage 或 pending）：逐条写 "
                             f"triage {{decision: include|exclude, reason, by}}，纳入的建知识库笔记"),
                    extra={"count": len(pending), "ids": pending[:20]}))

    for g in gaps.values():
        result.add_gap(g)
    if not getattr(args, "json", False):
        complete = sum(1 for e in entries if (e.notes() or N.Notes()).complete)
        print(f"info: 知识库 {len(entries)} 条（笔记完整 {complete}）；refs.bib {len(bib_entries)} 条，"
              f"其中有笔记 {len(bib_entries) - len(gaps)} 条")
        print(f"info: 可引句 {sum(quote_tally.values())} 句：存档原文里逐字找到 {quote_tally['found']}，"
              f"找不到 {quote_tally['mismatch']}，无存档原文可核 {quote_tally['unverifiable']}")
    return result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="S1_5 知识库闸：refs.bib 每条有完整笔记、来源与许可可追溯、可引句 ≤ 15 词且是存档原文里的原句、近年占比、候选已筛（只读）",
        prog="check_kb.py",
    )
