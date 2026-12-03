#!/usr/bin/env python3
"""S5 引用闸：正文 `\\cite` × `paper/refs.bib` × `bib/verification.json` × J9 section 复核记录
（切片 2 §6E-29 / §7E-15 / §7G-18 / §7H-19）。

**只读。** 不写任何文件（缺口由 runner 落盘到 `台账/gaps.<target>.json`，**不进** J9 的指纹前像）。

| rule | severity | 判什么 |
|---|---|---|
| `cite_key_unknown` | block | 正文 `\\cite{k}` 的 k 不在 refs.bib |
| `citation_claim_unsupported` | block | 带 `[bib:key …]` 标记的论断在 `claims_supported[]` 里没有同 `claim_digest`（给了定位时定位也要相同）的记录；或标记的键不在 bib |
| `citation_support_unreviewed` | review gap `citation_support_unreviewed:<section>:<行>` / submission block | 含 `\\cite` 的比较句**没有** `[bib:key]` 标记，且没有**有效** J9 section 记录覆盖它的 `claim_digest` |
| `unused_entry` | warn | refs.bib 里有条目正文一次都没引（`\\nocite{*}` 视为全引） |
| `bib_missing` / `bib_parse_error` | error | refs.bib 缺失或解析失败 |

「已复核」的判定（§7H-19）：`台账/reviews/*.json` 中 `phase=section`、`outcome=ok`、`status=valid`、
过 `review_record.schema.json`、`target_ids` 含 `claim:<digest>` 的记录里，**最新**（按 `when`）那一条的
J9 item 结论为 `pass`。不挑历史 pass：最新一条是 `needs_fix` 就不算复核过。记录的 `status` 由 runner
在跑闸前于锁内刷新（§7G-17，2B 的 `review_core.verdict.refresh_records`），本闸只读它。

候选论断与 `build_citation_candidates.py` 用同一函数（`tex_kit.bib.extract_candidates`）在内存里重算，
不读 `台账/citation_candidates.json`——那份文件是 J9 的输入，不是本闸的真源。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/check_citations.py --target review
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.paths import project_paths  # noqa: E402
from core.protocol import Finding, Gap, GateResult, run_gate_main  # noqa: E402
from tex_kit import bib as B  # noqa: E402
from tex_kit.parse import iter_tex_files  # noqa: E402

BIB_FILE = "paper/refs.bib"
VER_FILE = "bib/verification.json"
OWNER_CITE = "作者（引用支持性核对）"
J9 = "J9"


def j9_section_verdicts(reviews_dir: Path) -> dict[str, dict[str, Any]]:
    """`claim_digest` → 覆盖它的**最新**有效 J9 section 记录 `{verdict, record_id, when}`。"""
    latest: dict[str, dict[str, Any]] = {}
    if not reviews_dir.is_dir():
        return latest
    for p in sorted(reviews_dir.glob("*.json")):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if not isinstance(rec, dict) or rec.get("phase") != "section" or rec.get("outcome") != "ok" \
                or rec.get("status") != "valid":
            continue
        if B.schema_errors(rec, "review_record.schema.json"):
            continue
        j9 = [it for it in (rec.get("result") or {}).get("items") or [] if it.get("item_id") == J9]
        if len(j9) != 1:
            continue
        stamp = (str(rec.get("when") or ""), str(rec.get("record_id") or ""))
        for t in rec.get("target_ids") or []:
            if not isinstance(t, str) or not t.startswith("claim:"):
                continue
            digest = t[len("claim:"):]
            cur = latest.get(digest)
            if cur is None or stamp > cur["_stamp"]:
                latest[digest] = {"verdict": j9[0].get("verdict"), "record_id": rec.get("record_id"),
                                  "when": rec.get("when"), "_stamp": stamp}
    return latest


def main(args: argparse.Namespace) -> GateResult:
    P = project_paths()
    root = P["root"]
    target = args.target
    gap_sev = "gap" if target == "review" else "block"

    bib_path = P["paper"] / "refs.bib"
    if not bib_path.is_file():
        return GateResult.error(target, "bib_missing", f"没有 {BIB_FILE}", file=BIB_FILE)
    bibf = B.read_bib(bib_path)
    if bibf.parse_errors:
        res = GateResult(target=target, execution_status="error")
        for p in bibf.parse_errors:
            res.add(Finding(file=BIB_FILE, line=p.line, rule="bib_parse_error", severity="block",
                            message=f"解析失败：{p.message}"))
        return res
    known = set(bibf.by_key)

    ver_path = P["bib"] / "verification.json"
    entries_doc: dict[str, Any] = {}
    if ver_path.is_file():
        doc = json.loads(ver_path.read_text(encoding="utf-8"))
        entries_doc = doc.get("entries") if isinstance(doc, dict) and isinstance(doc.get("entries"), dict) else {}

    result = GateResult(target=target)
    used: set[str] = set()
    nocite_all = False
    candidates: list[B.Candidate] = []
    for path in iter_tex_files(P["sections"]):
        rel = path.resolve().relative_to(root.resolve()).as_posix()
        text = path.read_text(encoding="utf-8")
        for ref in B.collect_cite_keys(text):
            if ref.key == "*" and ref.command.startswith("\\nocite"):
                nocite_all = True
                continue
            used.add(ref.key)
            if ref.key not in known:
                result.add(Finding(file=rel, line=ref.line, rule="cite_key_unknown", severity="block",
                                   message=f"{ref.command}{{{ref.key}}}：键不在 {BIB_FILE}",
                                   extra={"key": ref.key}))
        candidates.extend(B.extract_candidates(text, file=rel, section=path.stem))

    reviewed = j9_section_verdicts(P["ledger_dir"] / "reviews")
    gaps: dict[str, Gap] = {}
    for c in candidates:
        if c.marked:
            for mk in c.bib_markers:
                key, loc = mk["key"], mk["location"]
                why = None
                if key not in known:
                    why = f"[bib:{key}] 的键不在 {BIB_FILE}"
                else:
                    rec = entries_doc.get(key) if isinstance(entries_doc.get(key), dict) else {}
                    if B.find_claim_support(rec.get("claims_supported") or [], c.claim_digest, loc or None) is None:
                        why = (f"[bib:{key}{' ' + loc if loc else ''}] 标记的论断没有对应的 claims_supported"
                               f"（claim_digest={c.claim_digest[:12]}…）；由人在 bib/confirmations/{key}.txt 写"
                               f"「论断: <本句原样>」「定位: …」后跑 bib_confirm.py --key {key}")
                if why:
                    result.add(Finding(file=c.file, line=c.line, rule="citation_claim_unsupported", severity="block",
                                       message=why, extra={"key": key, "claim_digest": c.claim_digest,
                                                           "claim_text": c.text}))
            continue
        seen = reviewed.get(c.claim_digest)
        if seen is not None and seen["verdict"] == "pass":
            continue
        gap_id = f"citation_support_unreviewed:{c.section}:{c.line}"
        state = "没有有效的 J9 section 复核记录覆盖它" if seen is None else \
            f"覆盖它的最新 J9 section 记录 {seen['record_id']} 结论是 {seen['verdict']}"
        result.add(Finding(
            file=c.file, line=c.line, rule="citation_support_unreviewed", severity=gap_sev,
            message=(f"比较性引用论断（{', '.join(c.comparative_terms)}；引 {', '.join(c.cite_keys)}）未登记"
                     f" [bib:key] 支持记录，且{state}"),
            extra={"gap_id": gap_id, "claim_digest": c.claim_digest, "cite_keys": c.cite_keys,
                   "claim_text": c.text},
        ))
        gaps.setdefault(gap_id, Gap(
            gap_id=gap_id, blocked_claims=[],
            closing_condition=("给该句加 [bib:key p.X §Y] 标记并由人登记 claims_supported（bib_confirm.py），"
                               "或经 J9 section 复核 pass（target_ids 含 claim:<digest>）"),
            owner=OWNER_CITE, status="open"))

    if not nocite_all:
        for e in bibf.entries:
            if e.key not in used:
                result.add(Finding(file=BIB_FILE, line=e.line, rule="unused_entry", severity="warn",
                                   message=f"{e.key} 正文一次都没引用", extra={"key": e.key}))
    for g in gaps.values():
        result.add_gap(g)
    return result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="S5 引用闸：\\cite 键存在、[bib:key] 论断有支持记录、比较性引用经 J9 复核（只读）",
        prog="check_citations.py",
    )
