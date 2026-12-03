#!/usr/bin/env python3
"""S2 文献闸：`paper/refs.bib` × `bib/verification.json` × `config/positioning.md`（切片 2 §3E / §6E / §7E）。

**只读。** 不联网（自动核定记录用 `bib/cache/` 里的原始响应离线复核）。

| rule | severity | 判什么 |
|---|---|---|
| `bib_parse_error` | error | refs.bib 有解析失败的块（→ `execution_status=error`） |
| `key_duplicate` | block | 同一键定义两次 |
| `required_field_missing` | block | 必填字段缺（按类型；`a\\|b` 任一即可） |
| `identity_unverified` | review gap `bib:<key>` / submission block | 没有核验记录，或记录 `unverified`（未命中/歧义/无自动渠道，待人工） |
| `identity_conflict` | review gap `bib:<key>` / submission block | 记录 `conflict`（DOI 取回的元数据与条目不符）（§6E-28） |
| `identity_record_stale` | block | 记录的 `entry_digest` ≠ 当前条目重算值；或自动核定记录的 `matcher_version` 已过期 |
| `identity_record_unbacked` | block | 自动核定的 verified 记录找不到对应缓存响应、`response_sha256` 不符，或用缓存离线重判不是同一结论/同一 DOI；或 verified 却没有核验渠道（method 不是 crossref/datacite/manual） |
| `manual_record_incomplete` | block | 人工记录缺 人/时/材料摘要（确认人是谁不判：人或 agent 均可，见下「确认来源」） |
| `manual_record_unbacked` | block | 人工身份记录或 `claims_supported` 与 `bib/confirmations/<key>.txt` 对不上（文件缺、人/日期/材料摘要/论断不符） |
| `positioning_claim_unsupported` | block | `config/positioning.md` 某行没有 `[bib:key p.X §Y]`、键不在 bib、缺定位，或无对应 `claims_supported`（论断摘要 + 定位） |
| `positioning_empty` | block | 定位表一行数据都没有 |
| `bib_verification_invalid` | block | verification.json 不过 `bib_verification.schema.json`（人工记录缺字段另报 `manual_record_incomplete`） |
| `bib_network_error` | warn | 该条上次核验遇到网络故障（身份沿用更早的记录） |
| `kb_support_unbacked` | block | W10-B：论断记录的 `support_from_kb` 指向的知识库笔记没了、那一句可引句没了或改过（`quote_sha256` 不符） |
| `kb_quote_mismatch` | block | W10-D：`support_from_kb` 缺 `quote`（旧记录：`bib_confirm.py --backfill-quotes` 回填）或 `quote_sha256`、记录的 `quote` 与 `quote_sha256` 不符（手改过），或 `quote` 超过 15 词（`kb_kit.notes.count_words`）。schema 的「缺 quote / quote_sha256」并进这一条，不另报 `bib_verification_invalid` |

**知识库支撑**（W10-B；W10-D 加 `quote`）：`claims_supported[]` 可带 `support_from_kb={key, location, quote,
quote_sha256}`（由 `bib_confirm` 从确认文件的「知识库: <KB 键> <定位>」行登记），指向 `bib/kb/<key>/notes.md`
「可引句」里的一句原文，`quote` 就是那一句（复核人在证据包里直接看到）。两道核对串起来：记录自身
`quote_digest(quote) == quote_sha256`（`kb_quote_mismatch`），`quote_sha256` == 笔记里定位为 `location` 的那一句的摘要
（`kb_support_unbacked`）——都过 = 记录的 `quote` 与笔记那一句逐字相同（只放宽空白）；那一句是存档摘要/全文里的原句
由 S1_5 `check_kb` 核（`kb_quote_mismatch`）。本闸复核它仍成立，并把它算作**超出题名层面**的支持：人类可读输出多一行
`info: 论断支持层级 kb_backed_claims=N … other_claims=M`（其余记录只有确认文件与材料，层级取决于材料——
定位表里写着「据已核定题名」的就是题名层面）。它与 `manual_record_unbacked` 同口径：记录里的
`support_from_kb` 必须与确认文件里声明的一致，手写的不算。知识库（`bib/kb/**`）是 S1_5 产物，在 S2 指纹闭包里。

**确认来源**（W1，用户 2026-09-23 决定；计划 2026-09-23-Word导出与规则调整 §1、设计稿 §3.3「确认记录」行）：
idea 与实验由作者本人完成时，agent 起草文献确认可以。原「确认人是代理名 → `manual_record_incomplete`」与
2G 的 warn `trial_confirmation` **废止**，不依赖 `trial_mode`。来源只做记录：`verified_by.by_agent: true`
（2G 旧记录的 `trial: true`、或确认人是代理名，同样算 agent 起草）——**不产生任何 finding、不影响退出码**；
人类可读输出多一行 `info: … agent_confirmed_count=N … human_confirmed_count=M`（`GateResult` 没有顶层 extra 字段，
`--json` 输出里不带这行；计数口径 `tex_kit.bib.confirmation_counts`，审阅稿 README 用同一个函数）。

`\\cite` 键存在性与 `unused_entry` **不在这里判**：S2 的指纹不含正文（§6E-29），它们归 S5 的
`check_citations.py`。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/check_bib.py --target review
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.paths import project_paths  # noqa: E402
from core.protocol import Finding, Gap, GateResult, run_gate_main  # noqa: E402
from kb_kit import kb as K  # noqa: E402
from kb_kit import notes as N  # noqa: E402
from tex_kit import bib as B  # noqa: E402

OWNER_BIB = "作者（文献人工核验）"
BIB_FILE = "paper/refs.bib"
VER_FILE = "bib/verification.json"
POS_FILE = "config/positioning.md"
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


class CheckBibError(RuntimeError):
    pass


def _read_json(p: Path, what: str) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CheckBibError(f"{what} 不是合法 JSON：{exc}") from exc


def _backing_problem(entry: B.BibEntry, ident: dict[str, Any], cache_dir: Path) -> str | None:
    """自动核定的 verified 记录能否由缓存里的原始响应**离线重判**出同一结论。能 → None。"""
    url = ident.get("source_url")
    if not url:
        return "记录没有 source_url，无从找到原始响应"
    cp = cache_dir / B.cache_name(url)
    if not cp.is_file():
        return f"缓存里没有这次核验的原始响应（bib/cache/{cp.name}）；联网重跑 verify_bib.py"
    try:
        env = json.loads(cp.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return f"缓存 bib/cache/{cp.name} 不是合法 JSON"
    if env.get("url") != url or env.get("response") is None:
        return f"缓存 bib/cache/{cp.name} 与记录的 source_url 不符或没有响应体"
    if B.response_sha256(env["response"]) != ident.get("response_sha256"):
        return "response_sha256 与缓存里的原始响应不符（记录不是由这份响应得出的）"
    try:
        kind, works = B.remote_from_envelope(env)
    except ValueError as exc:
        return str(exc)
    if kind == "crossref_search":
        decision = B.decide_search(entry, works)
    elif works:
        decision = B.decide_doi(entry, works[0])
    else:
        return "缓存响应里没有可比对的记录"
    if decision.status != "verified":
        return f"用缓存响应按当前匹配器重判得到 {decision.status}（{decision.note}），不是 verified"
    rec_doi = B.norm_doi(ident.get("doi"))
    if B.norm_doi(decision.doi) != rec_doi or B.norm_doi(entry.get("doi")) != rec_doi:
        return f"重判得到的 DOI {decision.doi!r} 与记录 {ident.get('doi')!r} / 条目 {entry.get('doi')!r} 不一致"
    return None


def _manual_incomplete(vb: Any) -> list[str]:
    """人工记录的**格式**完整性（人/时/材料摘要）。确认人是谁不判：人或 agent 均可（W1）。"""
    if not isinstance(vb, dict):
        return ["缺 verified_by"]
    lack = [k for k in ("person", "time", "material_sha256") if not str(vb.get(k) or "").strip()]
    out = [f"缺 verified_by.{k}" for k in lack]
    if vb.get("material_sha256") and not _SHA_RE.match(str(vb["material_sha256"])):
        out.append("verified_by.material_sha256 不是 64 位小写十六进制")
    return out


def _kb_pair(obj: Any) -> tuple[str, str] | None:
    """`support_from_kb` 的比较形 `(key, 规范化定位)`；没有 → None。"""
    if not isinstance(obj, dict) or not obj.get("key"):
        return None
    return str(obj["key"]), B.normalize_location(str(obj.get("location") or ""))


#: schema 里「support_from_kb 缺这两个字段」由 `kb_quote_mismatch` 报（带回填指引），不另报 `bib_verification_invalid`。
_KB_REQUIRED_MSGS = frozenset({"'quote' is a required property", "'quote_sha256' is a required property"})


def _quote_problem(sfk: dict[str, Any]) -> str | None:
    """`support_from_kb` 记录自身的 quote 问题（W10-D，`kb_quote_mismatch`）；没问题 → None。"""
    q = sfk.get("quote")
    if not isinstance(q, str) or not q.strip():
        return ("缺 quote（W10-D 起必填：那一句可引句的原文，复核人要对照它）；旧记录跑 "
                "bib_confirm.py --backfill-quotes（先 --dry-run 看能填几条）按 quote_sha256 从笔记回填")
    want = sfk.get("quote_sha256")
    if not isinstance(want, str) or not want:
        return "缺 quote_sha256（无从核 quote 是登记时那一句）；重跑 bib_confirm.py 登记"
    if N.quote_digest(q) != want:
        return ("记录的 quote 与 quote_sha256 不符（逐字比较，只放宽空白）：quote 被手改过或登记后换过；"
                "verification.json 只由脚本写")
    words = N.count_words(q)
    if words > N.QUOTE_MAX_WORDS:
        return f"quote 有 {words} 词，超过 {N.QUOTE_MAX_WORDS} 词（可引句只引短句）"
    return None


def support_level_info(ver_doc: Any) -> str:
    """人类可读输出里的论断支持层级（不是 finding，不影响退出码）。"""
    kb = other = 0
    entries = ver_doc.get("entries") if isinstance(ver_doc, dict) else None
    for rec in (entries or {}).values() if isinstance(entries, dict) else []:
        for c in (rec.get("claims_supported") or []) if isinstance(rec, dict) else []:
            if isinstance(c, dict):
                if _kb_pair(c.get("support_from_kb")):
                    kb += 1
                else:
                    other += 1
    return (f"info: 论断支持层级（信息，不影响退出码）：kb_backed_claims={kb}（知识库可引句支撑，超出题名层面）；"
            f"other_claims={other}（只有确认文件与材料，层级取决于材料）")


def agent_confirmation_info(ver_doc: Any) -> str:
    """人类可读输出里的那一行信息（不是 finding，不影响退出码）。"""
    c = B.confirmation_counts(ver_doc)
    return (f"info: 文献确认来源（by_agent 记录，信息，不影响退出码）："
            f"agent_confirmed_count={c['agent_identity'] + c['agent_claims']}"
            f"（身份 {c['agent_identity']}、论断支持 {c['agent_claims']}）；"
            f"human_confirmed_count={c['human_identity'] + c['human_claims']}"
            f"（身份 {c['human_identity']}、论断支持 {c['human_claims']}）")


def main(args: argparse.Namespace) -> GateResult:
    P = project_paths()
    root = P["root"]
    target = args.target
    gap_sev = "gap" if target == "review" else "block"
    gaps: dict[str, Gap] = {}

    bib_path = P["paper"] / "refs.bib"
    if not bib_path.is_file():
        return GateResult.error(target, "bib_missing", f"没有 {BIB_FILE}（S2 产物）", file=BIB_FILE)
    pos_path = P["config"] / "positioning.md"
    if not pos_path.is_file():
        return GateResult.error(target, "positioning_missing", f"没有 {POS_FILE}（S2 产物：最接近工作定位表）",
                                file=POS_FILE)
    ver_path = P["bib"] / "verification.json"
    ver_doc: dict[str, Any] = _read_json(ver_path, VER_FILE) if ver_path.is_file() else {"version": 1, "entries": {}}
    if not isinstance(ver_doc, dict):
        raise CheckBibError(f"{VER_FILE} 顶层必须是对象")
    entries_doc = ver_doc.get("entries") if isinstance(ver_doc.get("entries"), dict) else {}

    bibf = B.read_bib(bib_path)
    # 解析失败 = 输出不可信的必需输入 → error（两目标都 2）；其余检查照跑，一次把问题报全。
    result = GateResult(target=target, execution_status="error" if bibf.parse_errors else "ok")

    # —— bib 本身 ——
    for p in bibf.parse_errors:
        result.add(Finding(file=BIB_FILE, line=p.line, rule="bib_parse_error", severity="block",
                           message=f"解析失败：{p.message}"))
    for p in bibf.duplicates:
        result.add(Finding(file=BIB_FILE, line=p.line, rule="key_duplicate", severity="block",
                           message=f"{p.message}；同一键两条定义，引用会解析到哪一条取决于工具", extra={"key": p.key}))
    for e in bibf.entries:
        for req in B.missing_required(e):
            result.add(Finding(file=BIB_FILE, line=e.line, rule="required_field_missing", severity="block",
                               message=f"@{e.type}{{{e.key}}} 缺必填字段 {req}", extra={"key": e.key, "field": req}))

    # —— verification.json 结构 ——
    manual_keys = {k for k, v in entries_doc.items()
                   if isinstance(v, dict) and isinstance(v.get("identity"), dict)
                   and v["identity"].get("method") == "manual"}
    for path, msg in B.schema_errors(ver_doc, "bib_verification.schema.json"):
        if len(path) >= 3 and path[0] == "entries" and path[1] in manual_keys and path[2] == "identity" \
                and (len(path) == 3 or path[3] == "verified_by"):
            continue  # 人工记录缺字段 → 下面报 manual_record_incomplete
        if path and path[-1] == "support_from_kb" and msg in _KB_REQUIRED_MSGS:
            continue  # 缺 quote / quote_sha256 → 下面报 kb_quote_mismatch（带回填指引）
        result.add(Finding(file=VER_FILE, line=0, rule="bib_verification_invalid", severity="block",
                           message=f"{'/'.join(map(str, path)) or '(顶层)'}: {msg}"))

    # —— 逐条身份 ——
    cache_dir = P["bib"] / "cache"

    def add_gap(key: str, rule: str, message: str, closing: str, line: int) -> None:
        result.add(Finding(file=BIB_FILE, line=line, rule=rule, severity=gap_sev, message=message,
                           extra={"key": key, "gap_id": f"bib:{key}"}))
        gaps.setdefault(f"bib:{key}", Gap(gap_id=f"bib:{key}", blocked_claims=[], closing_condition=closing,
                                          owner=OWNER_BIB, status="open"))

    for key, entry in bibf.by_key.items():
        rec = entries_doc.get(key)
        ident = rec.get("identity") if isinstance(rec, dict) else None
        if not isinstance(ident, dict):
            add_gap(key, "identity_unverified", f"{key} 没有身份核验记录",
                    f"跑 verify_bib.py；自动核定不了的写 bib/confirmations/{key}.txt（人或 agent 均可）后跑 bib_confirm.py --key {key}",
                    entry.line)
            continue
        net = rec.get("network") if isinstance(rec.get("network"), dict) else {}
        if net.get("status") == "network_error":
            result.add(Finding(file=VER_FILE, line=0, rule="bib_network_error", severity="warn",
                               message=f"{key} 上次核验遇到网络故障（{net.get('detail')}）；身份沿用更早的记录，联网后重跑 verify_bib.py",
                               extra={"key": key}))
        digest = B.entry_digest(entry)
        if ident.get("entry_digest") != digest:
            result.add(Finding(file=BIB_FILE, line=entry.line, rule="identity_record_stale", severity="block",
                               message=f"{key} 的核验记录绑定的条目摘要与当前条目不符（题名/作者/年份/出版物/DOI 改过）；"
                                       f"重跑 verify_bib.py（人工确认的须重新 bib_confirm）",
                               extra={"key": key, "recorded": ident.get("entry_digest"), "current": digest}))
            continue
        method, status = ident.get("method"), ident.get("status")
        if method == "manual":
            problems = _manual_incomplete(ident.get("verified_by"))
            if problems:
                result.add(Finding(file=VER_FILE, line=0, rule="manual_record_incomplete", severity="block",
                                   message=f"{key} 的人工身份记录不完整：" + "；".join(problems),
                                   extra={"key": key}))
                continue
            vb = ident["verified_by"]
            cp, conf, material = B.load_confirmation(root, P["bib"], key)
            why = None
            if conf is None:
                why = f"没有确认文件 bib/confirmations/{key}.txt（人工记录只承认由确认文件登记的记录）"
            elif conf.errors:
                why = "确认文件格式不全：" + "；".join(conf.errors)
            elif conf.person != vb.get("person") or conf.date != vb.get("time"):
                why = f"确认文件写的是 {conf.person}/{conf.date}，记录是 {vb.get('person')}/{vb.get('time')}"
            elif material is None:
                why = f"确认文件写的材料 {conf.material!r} 找不到"
            elif B.sha256_file(material) != vb.get("material_sha256"):
                why = "材料文件的 sha256 与记录不符（材料被换过）"
            if why:
                result.add(Finding(file=VER_FILE, line=0, rule="manual_record_unbacked", severity="block",
                                   message=f"{key} 的人工身份记录没有确认文件支撑：{why}；重跑 bib_confirm.py --key {key}",
                                   extra={"key": key}))
                continue
        elif status == "verified" and method not in ("crossref", "datacite"):
            result.add(Finding(file=VER_FILE, line=0, rule="identity_record_unbacked", severity="block",
                               message=f"{key} 记为 verified 却没有核验渠道（method={method!r}）；"
                                       f"只有 verify_bib（crossref/datacite）或 bib_confirm（manual）能写 verified",
                               extra={"key": key}))
            continue
        elif method in ("crossref", "datacite") and status == "verified":
            if ident.get("matcher_version") != B.MATCHER_VERSION:
                result.add(Finding(file=VER_FILE, line=0, rule="identity_record_stale", severity="block",
                                   message=f"{key} 的自动核定按匹配器 {ident.get('matcher_version')} 做出，"
                                           f"当前是 {B.MATCHER_VERSION}；重跑 verify_bib.py",
                                   extra={"key": key}))
                continue
            why = _backing_problem(entry, ident, cache_dir)
            if why:
                result.add(Finding(file=VER_FILE, line=0, rule="identity_record_unbacked", severity="block",
                                   message=f"{key} 的 verified 记录无法由原始响应复核：{why}", extra={"key": key}))
                continue

        if status == "unverified":
            note = ident.get("conflict_note") or "未自动核定"
            ncand = len(ident.get("candidates") or [])
            add_gap(key, "identity_unverified",
                    f"{key} 身份未核定：{note}" + (f"（候选 {ncand} 个，见 verification.json）" if ncand else ""),
                    f"核对原文后写 bib/confirmations/{key}.txt（人或 agent 均可）并跑 bib_confirm.py --key {key}；或修正条目后重跑 verify_bib.py",
                    entry.line)
        elif status == "conflict":
            add_gap(key, "identity_conflict",
                    f"{key} 身份冲突：{ident.get('conflict_note') or 'DOI 元数据与条目不符'}",
                    f"核对原文后修正条目（或 DOI）重跑 verify_bib.py；确属同一文献的写确认文件（人或 agent 均可）后 bib_confirm.py --key {key}",
                    entry.line)
        elif status != "verified":
            result.add(Finding(file=VER_FILE, line=0, rule="bib_verification_invalid", severity="block",
                               message=f"{key} 的 identity.status={status!r} 不认识", extra={"key": key}))

    # —— claims_supported 的来源 ——
    for key, rec in sorted(entries_doc.items()):
        claims = rec.get("claims_supported") if isinstance(rec, dict) else None
        if not claims or not isinstance(claims, list):
            continue
        cp, conf, material = B.load_confirmation(root, P["bib"], key)
        declared = {(c.digest, c.location, _kb_pair({"key": c.kb_key, "location": c.kb_location}))
                    for c in conf.claims} if conf and not conf.errors else set()
        mat_sha = B.sha256_file(material) if material is not None else None
        for c in claims:
            if not isinstance(c, dict):
                continue
            sfk = c.get("support_from_kb")
            qwhy = _quote_problem(sfk) if isinstance(sfk, dict) else None
            if qwhy:
                result.add(Finding(file=VER_FILE, line=0, rule="kb_quote_mismatch", severity="block",
                                   message=f"{key} 的论断支持记录（{str(c.get('claim_text'))[:40]}…）的 support_from_kb"
                                           f"（{sfk.get('key')} {sfk.get('location')}）：{qwhy}",
                                   extra={"key": key, "claim_digest": c.get("claim_digest"), "support_from_kb": sfk}))
            vb = c.get("verified_by") if isinstance(c.get("verified_by"), dict) else {}
            if not str(vb.get("person") or "").strip():
                result.add(Finding(file=VER_FILE, line=0, rule="manual_record_incomplete", severity="block",
                                   message=f"{key} 的论断支持记录缺确认人（verified_by.person）",
                                   extra={"key": key, "claim_digest": c.get("claim_digest")}))
                continue
            kb = _kb_pair(c.get("support_from_kb"))
            ok = (conf is not None
                  and (c.get("claim_digest"), B.normalize_location(c.get("location")), kb) in declared
                  and c.get("material_sha256") == mat_sha and vb.get("person") == conf.person
                  and vb.get("time") == conf.date)
            if not ok:
                result.add(Finding(file=VER_FILE, line=0, rule="manual_record_unbacked", severity="block",
                                   message=f"{key} 的论断支持记录（{str(c.get('claim_text'))[:40]}…）与 "
                                           f"bib/confirmations/{key}.txt 对不上（文件缺、论断/定位/知识库/人/日期/材料不符）；"
                                           f"重跑 bib_confirm.py --key {key}",
                                   extra={"key": key, "claim_digest": c.get("claim_digest")}))
                continue
            if kb is not None:
                q, why = K.resolve_quote(root, kb[0], kb[1])
                want = (c.get("support_from_kb") or {}).get("quote_sha256")
                if q is None or (want and q.digest != want):
                    why = why or f"bib/kb/{kb[0]}/notes.md 里定位为 {kb[1]!r} 的可引句登记后被改过（quote_sha256 不符）"
                    result.add(Finding(file=VER_FILE, line=0, rule="kb_support_unbacked", severity="block",
                                       message=f"{key} 的论断支持记录（{str(c.get('claim_text'))[:40]}…）引知识库可引句，"
                                               f"但{why}；核对后重跑 bib_confirm.py --key {key}",
                                       extra={"key": key, "claim_digest": c.get("claim_digest"),
                                              "support_from_kb": c.get("support_from_kb")}))

    # —— 定位表 ——
    rows = B.parse_positioning(pos_path.read_text(encoding="utf-8"))
    if not rows:
        result.add(Finding(file=POS_FILE, line=0, rule="positioning_empty", severity="block",
                           message="定位表没有数据行（格式：| 最接近工作 | 数据 | 方法 | 指标 | 与我们的区别 | 依据 [bib:key p.X §Y] |）"))
    for row in rows:
        if not row.markers:
            result.add(Finding(file=POS_FILE, line=row.line, rule="positioning_claim_unsupported", severity="block",
                               message="该行没有依据标记 [bib:key p.X §Y]；每一行定位论断都必须有原文支持"))
            continue
        for mk in row.markers:
            why = None
            if mk.key not in bibf.by_key:
                why = f"键 {mk.key} 不在 refs.bib"
            elif len(mk.location) < 3:
                why = f"[bib:{mk.key}] 缺原文定位（页/节/句）"
            else:
                rec = entries_doc.get(mk.key) if isinstance(entries_doc.get(mk.key), dict) else {}
                if B.find_claim_support(rec.get("claims_supported") or [], row.claim_digest, mk.location) is None:
                    why = (f"{mk.key} 没有与本行论断（claim_digest={row.claim_digest[:12]}…，定位 {mk.location}）"
                           f"对应的 claims_supported；在 bib/confirmations/{mk.key}.txt 写「论断: <本行原样>」"
                           f"「定位: {mk.location}」后跑 bib_confirm.py --key {mk.key}")
            if why:
                result.add(Finding(file=POS_FILE, line=row.line, rule="positioning_claim_unsupported", severity="block",
                                   message=why, extra={"key": mk.key, "claim_digest": row.claim_digest,
                                                       "claim_text": row.claim_text}))

    for g in gaps.values():
        result.add_gap(g)
    if not getattr(args, "json", False):
        print(agent_confirmation_info(ver_doc))
        print(support_level_info(ver_doc))
    return result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="S2 文献闸：bib 结构、身份核验记录、人工确认来源、定位论断支持性、知识库可引句（只读、不联网）",
        prog="check_bib.py",
    )
