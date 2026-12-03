#!/usr/bin/env python3
"""bib_confirm.py —— 把确认文件登记进 `bib/verification.json`（切片 2 §6E-27 / §7E-14；W1 调整）。

    bib_confirm.py --key K [--claims-only] [--by-agent | --trial]
    bib_confirm.py --backfill-quotes [--dry-run]        # W10-D：一次性回填旧记录缺的 support_from_kb.quote

只读 `bib/confirmations/<K>.txt`（**人或 agent 均可写**；用户 2026-09-23 决定：idea 与实验由作者本人完成时，
agent 起草文献确认可以。来源如实记录，见下「来源记录」）：

```text
姓名: 张三                             # 实际确认人：人名，或 agent（agent 起草时如实写代理名）
日期: 2026-09-20                      # YYYY-MM-DD，不得晚于今天
材料: bib/materials/k_首页.pdf         # 项目内的依据材料；只记 sha256，不解析内容
备注: 与出版社页面核对题名、作者、年份    # 可选

论断: <定位表那一行原样粘贴，或正文那一句原样粘贴>   # 可重复
定位: p.3 §2                           # 每条论断必填（≥ 3 个字符）
原文: <被引文献里的原句>                  # 可选
知识库: <KB 键> <可引句定位>             # 可选（W10-B）：该论断由 bib/kb/<KB 键>/notes.md 里这条可引句支撑
```

写入（在项目锁内，`store.locked_update`）：

- 身份（缺省；`--claims-only` 时不动）：`identity.method=manual`、`status=verified`、
  `verified_by={person, time=日期, material_sha256, note=确认文件与材料的路径和摘要[, by_agent]}`、
  `entry_digest` = 当前条目摘要（条目以后再改 → `check_bib` 判 `identity_record_stale`）。
- 论断：`claims_supported[]` **整份替换**为文件里的论断块（`claim_digest` = 规范化论断文本摘要，
  `location`、`quote`、`material_sha256`、`verified_by={person,time[,by_agent]}`）。文件是论断支持的唯一来源。
- 知识库支撑（W10-B，可选）：论断块里有「知识库: <KB 键> <定位>」→ 该条记录加
  `support_from_kb={key, location, quote, quote_sha256}`（W10-D 起 `quote` = 那一句可引句的原文，必填；
  `quote_sha256` = 它的摘要）。登记前先确认笔记与那一句存在，找不到 → 拒绝 `kb_support_unknown`。
  `check_bib` 之后复核那一句仍在、未改（`kb_support_unbacked`），记录的 `quote` 与 `quote_sha256` 一致、≤ 15 词
  （`kb_quote_mismatch`）。

拒绝（退 2，一字不写）——**格式要求，不是身份要求**：确认文件不存在（`confirmation_missing`）、缺姓名/日期/材料
或格式错（`confirmation_invalid`）、材料不存在或在项目外（`material_missing`）、键不在 refs.bib（`bib_key_unknown`）、
「知识库」行指向的笔记或可引句不存在（`kb_support_unknown`）。

**来源记录**（W1，计划 2026-09-23-Word导出与规则调整 §1；设计稿 §3.3「确认记录」行）：原「确认人是代理名 →
`confirmer_is_agent`」拒绝**废止**，也不再依赖 `trial_mode`。确认人名字是代理名（`tex_kit.bib.is_agent_name`：
agent/opus/codex/claude/gpt/ai/bot，按词元、大小写不敏感），或带 `--by-agent`（`--trial` 是它的兼容别名）时，
写入的 `identity.verified_by` 与每条 `claims_supported[].verified_by` 带 `by_agent: true`；人确认的不带。
这是记录不是闸：`check_bib` 不因来源报任何 finding，只在人类可读输出里给一行 `agent_confirmed_count`；
审阅稿 README 如实写「N 条由 agent 起草、M 条由人确认」，计入 AI 使用披露。

**回填**（W10-D，一次性）：`--backfill-quotes` 不读确认文件，只把 `bib/verification.json` 里缺 `quote` 的
`support_from_kb` 按 `quote_sha256` 从 `bib/kb/<key>/notes.md` 的「可引句」里找回原句填上（定位相同的优先）；
其余字节不动（锁内原子写）。填不上的（没有 `quote_sha256`、笔记没了、笔记里已没有摘要相符的句子——登记后被改过）
逐条报 `kb_quote_unfilled`（warn），原样留着，改用 `bib_confirm.py --key <键>` 重新登记。`--dry-run` 只报数、一字不写。
人类可读输出一行 `backfill: would_fill=N unfilled=M already=K`（写盘时是 `filled=N`）。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/bib_confirm.py --key csg2026
    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/bib_confirm.py --backfill-quotes --dry-run
"""
from __future__ import annotations

import argparse
import copy
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import store  # noqa: E402
from core.paths import project_paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from kb_kit import kb as K  # noqa: E402
from kb_kit import notes as N  # noqa: E402
from tex_kit import bib as B  # noqa: E402

VER_FILE = "bib/verification.json"


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--key", default=None, help="要登记的 bib 键（读 bib/confirmations/<key>.txt）；与 --backfill-quotes 二选一")
    parser.add_argument("--claims-only", action="store_true",
                        help="只登记论断支持（claims_supported），身份记录不动（身份已由 Crossref/DataCite 核定时用）")
    parser.add_argument("--by-agent", "--trial", dest="by_agent", action="store_true",
                        help="确认文件由 agent 起草（姓名写的是人名也照记）：记录带 by_agent: true。"
                             "确认人名字是代理名时自动记，不必加。--trial 是兼容别名（不再要求 trial_mode）")
    parser.add_argument("--backfill-quotes", dest="backfill_quotes", action="store_true",
                        help="W10-D 一次性回填：按 quote_sha256 从知识库笔记找回 support_from_kb 缺的 quote（不读确认文件）")
    parser.add_argument("--dry-run", dest="dry_run", action="store_true",
                        help="只配合 --backfill-quotes：只报能填几条、哪些填不上，一字不写")


def _refuse(target: str, rule: str, message: str, *, file: str = "") -> GateResult:
    return GateResult.error(target, rule, message, file=file)


def _missing_quote(sfk: Any) -> bool:
    return isinstance(sfk, dict) and not (isinstance(sfk.get("quote"), str) and sfk["quote"].strip())


def backfill_quotes(doc: Any, root: Path) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """W10-D：`(回填后的新文档, 填上的, 填不上的)`。不改传入的 `doc`；不碰盘以外的任何东西（只读笔记）。

    每条 `{"entry", "index", "kb_key", "location", "claim_text"}`（填上的另带 `quote`，填不上的另带 `why`）。
    """
    new = copy.deepcopy(doc) if isinstance(doc, dict) else {}
    filled: list[dict[str, Any]] = []
    unfilled: list[dict[str, Any]] = []
    notes_cache: dict[str, N.Notes | None] = {}
    entries = new.get("entries") if isinstance(new.get("entries"), dict) else {}
    for entry_key, rec in sorted(entries.items()):
        claims = rec.get("claims_supported") if isinstance(rec, dict) else None
        for i, c in enumerate(claims if isinstance(claims, list) else []):
            sfk = c.get("support_from_kb") if isinstance(c, dict) else None
            if not _missing_quote(sfk):
                continue
            kb_key = str(sfk.get("key") or "")
            item = {"entry": entry_key, "index": i, "kb_key": kb_key, "location": sfk.get("location"),
                    "claim_text": str(c.get("claim_text") or "")}
            want = sfk.get("quote_sha256")
            if not isinstance(want, str) or not want:
                unfilled.append({**item, "why": "记录没有 quote_sha256，无从按摘要找回原句"})
                continue
            if kb_key not in notes_cache:
                np_ = Path(root) / K.KB_REL / kb_key / "notes.md"
                notes_cache[kb_key] = (N.parse_notes(np_.read_text(encoding="utf-8"))
                                       if K.KEY_RE.match(kb_key) and np_.is_file() else None)
            notes = notes_cache[kb_key]
            if notes is None:
                unfilled.append({**item, "why": f"没有 {K.KB_REL}/{kb_key}/notes.md"})
                continue
            q = N.find_quote_by_digest(notes, want, sfk.get("location"))
            if q is None:
                unfilled.append({**item, "why": (f"{K.KB_REL}/{kb_key}/notes.md 的「可引句」里没有摘要为 {want[:12]}… 的句子"
                                                 f"（登记后被改过）")})
                continue
            # 字段顺序与 bib_confirm 新写的一致：key, location, quote, quote_sha256
            c["support_from_kb"] = {"key": sfk.get("key"), "location": sfk.get("location"), "quote": q.text,
                                    **{k: v for k, v in sfk.items() if k not in ("key", "location", "quote")}}
            filled.append({**item, "quote": q.text})
    return new, filled, unfilled


def _only_missing_quote_errors(errs: list[tuple[list[Any], str]]) -> list[tuple[list[Any], str]]:
    """回填后仍可容许的 schema 错误只有「support_from_kb 缺 quote」（填不上的那几条）；返回其余的。"""
    return [(path, msg) for path, msg in errs
            if not (path and path[-1] == "support_from_kb" and msg == "'quote' is a required property")]


def _backfill(args: argparse.Namespace, root: Path, ver_path: Path) -> GateResult:
    import json

    result = GateResult(target=args.target)
    if not ver_path.is_file():
        raise ValueError(f"没有 {VER_FILE}：没有可回填的记录")
    doc = json.loads(ver_path.read_text(encoding="utf-8"))
    already = sum(1 for rec in (doc.get("entries") or {}).values() if isinstance(rec, dict)
                  for c in rec.get("claims_supported") or [] if isinstance(c, dict)
                  and isinstance(c.get("support_from_kb"), dict) and not _missing_quote(c["support_from_kb"]))
    outcome: dict[str, Any] = {}

    if args.dry_run:
        _new, filled, unfilled = backfill_quotes(doc, root)
    else:
        def mutate(current: Any) -> dict[str, Any] | None:
            new, filled_, unfilled_ = backfill_quotes(current or {}, root)
            outcome.update(filled=filled_, unfilled=unfilled_)
            if not filled_:
                return None                                      # 一条也填不上：不写（字节不动）
            bad = _only_missing_quote_errors(B.schema_errors(new, "bib_verification.schema.json"))
            if bad:
                detail = "\n".join(f"  {path}: {msg}" for path, msg in bad[:10])
                raise ValueError(f"回填后的 verification.json 仍有与 quote 无关的 schema 错误（先修这些）：\n{detail}")
            return new

        if any(_missing_quote(c.get("support_from_kb")) for rec in (doc.get("entries") or {}).values()
               if isinstance(rec, dict) for c in rec.get("claims_supported") or [] if isinstance(c, dict)):
            store.locked_update(ver_path, mutate, root=root, default={})
            filled, unfilled = outcome["filled"], outcome["unfilled"]
        else:
            filled, unfilled = [], []

    for u in unfilled:
        result.add(Finding(
            file=VER_FILE, line=0, rule="kb_quote_unfilled", severity="warn",
            message=(f"{u['entry']} 的论断支持记录（{u['claim_text'][:40]}…）的 support_from_kb（{u['kb_key']} "
                     f"{u['location']}）缺 quote，回填不了：{u['why']}；核对笔记后重跑 bib_confirm.py --key {u['entry']}"),
            extra={"key": u["entry"], "kb_key": u["kb_key"], "location": u["location"], "index": u["index"]}))
    if not args.json:
        verb = "would_fill" if args.dry_run else "filled"
        print(f"backfill: {verb}={len(filled)} unfilled={len(unfilled)} already={already}"
              + ("（--dry-run：一字未写）" if args.dry_run else ""))
        for f in filled:
            print(f"  {'+' if not args.dry_run else '~'} {f['entry']}[{f['index']}] ← {f['kb_key']} {f['location']}: "
                  f"\"{f['quote']}\"")
        for u in unfilled:
            print(f"  ! {u['entry']}[{u['index']}] {u['kb_key']} {u['location']}: {u['why']}")
    return result


def main(args: argparse.Namespace) -> GateResult:
    P = project_paths()
    root = P["root"]
    if getattr(args, "backfill_quotes", False):
        if args.key or args.claims_only or getattr(args, "by_agent", False):
            raise ValueError("--backfill-quotes 不接 --key / --claims-only / --by-agent（它只按 quote_sha256 回填 quote）")
        return _backfill(args, root, P["bib"] / "verification.json")
    if getattr(args, "dry_run", False):
        raise ValueError("--dry-run 只配合 --backfill-quotes")
    if not args.key:
        raise ValueError("要么 --key <键>（登记确认文件），要么 --backfill-quotes [--dry-run]")
    key = args.key
    rel = lambda p: p.resolve().relative_to(root.resolve()).as_posix()  # noqa: E731

    bib_path = P["paper"] / "refs.bib"
    if not bib_path.is_file():
        return _refuse(args.target, "bib_missing", f"没有 paper/refs.bib：{bib_path}")
    bibf = B.read_bib(bib_path)
    entry = bibf.by_key.get(key)
    if entry is None:
        return _refuse(args.target, "bib_key_unknown", f"键 {key} 不在 paper/refs.bib 里", file="paper/refs.bib")

    cp, conf, material = B.load_confirmation(root, P["bib"], key)
    if conf is None:
        return _refuse(
            args.target, "confirmation_missing",
            f"没有确认文件 {rel(cp.parent)}/{cp.name}。写 bib/confirmations/{key}.txt（人或 agent 均可；"
            f"姓名写实际确认人，agent 起草的如实写代理名或加 --by-agent，记录会带 by_agent: true）"
            f"——姓名、日期、依据材料文件名缺一不可；写好后再跑 bib_confirm.py --key {key}",
            file=f"bib/confirmations/{key}.txt",
        )
    cfile = rel(cp)
    if conf.errors:
        return _refuse(args.target, "confirmation_invalid", f"{cfile} 格式不全：" + "；".join(conf.errors), file=cfile)
    by_agent = bool(getattr(args, "by_agent", False)) or B.is_agent_name(conf.person)
    if material is None:
        return _refuse(args.target, "material_missing",
                       f"{cfile} 写的依据材料 {conf.material!r} 在项目里找不到（须是项目内的文件）", file=cfile)

    kb_support: dict[int, dict[str, str]] = {}
    for i, c in enumerate(conf.claims):
        if not c.kb_key:
            continue
        q, why = K.resolve_quote(root, c.kb_key, c.kb_location or "")
        if q is None:
            return _refuse(args.target, "kb_support_unknown",
                           f"{cfile} 第 {c.line} 行起的论断写了「知识库: {c.kb_key} {c.kb_location}」，但{why}；"
                           f"先把那一句写进笔记的「可引句」（- \"<原句>\" (<定位>)），或改对键与定位", file=cfile)
        kb_support[i] = {"key": c.kb_key, "location": c.kb_location or "", "quote": q.text, "quote_sha256": q.digest}

    material_sha = B.sha256_file(material)
    conf_sha = B.sha256_file(cp)
    note = f"confirmation={cfile} sha256={conf_sha}; material={rel(material)}"
    if by_agent:
        note = "by_agent（agent 起草的确认，计入 AI 使用披露）; " + note
    if conf.note:
        note += f"; 备注={conf.note}"
    digest = B.entry_digest(entry)
    checked_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    claims = [{
        "claim_text": c.text,
        "claim_digest": c.digest,
        "location": c.location,
        "quote": c.quote,
        "material_sha256": material_sha,
        "verified_by": ({"person": conf.person, "time": conf.date, "by_agent": True} if by_agent
                        else {"person": conf.person, "time": conf.date}),
        **({"support_from_kb": kb_support[i]} if i in kb_support else {}),
    } for i, c in enumerate(conf.claims)]

    ver_path = P["bib"] / "verification.json"

    def mutate(current: Any) -> dict[str, Any]:
        doc = dict(current or {})
        entries = dict(doc.get("entries") or {})
        prev = entries.get(key) or {}
        prev_id = prev.get("identity") or {}
        if args.claims_only:
            if not prev_id:
                raise ValueError(f"{key} 还没有身份记录；先跑 verify_bib.py（或去掉 --claims-only 做人工身份确认）")
            identity = prev_id
        else:
            identity = {
                "status": "verified",
                "method": "manual",
                "doi": B.norm_doi(entry.get("doi")),
                "source_url": entry.get("url") or None,
                "matched": None,
                "checked_at": checked_at,
                "verified_by": {"person": conf.person, "time": conf.date,
                                "material_sha256": material_sha, "note": note,
                                **({"by_agent": True} if by_agent else {})},
                "conflict_note": None,
                "related_versions": list(prev_id.get("related_versions") or []),
                "entry_digest": digest,
                "response_sha256": None,
                "matcher_version": B.MATCHER_VERSION,
                "candidates": list(prev_id.get("candidates") or []),
            }
        network = prev.get("network") or {"status": "not_attempted", "checked_at": None, "detail": "人工确认"}
        entries[key] = {"identity": identity, "claims_supported": claims, "network": network}
        new = {"version": int(doc.get("version") or 1), "checked_at": doc.get("checked_at") or checked_at,
               "entries": dict(sorted(entries.items()))}
        errs = B.schema_errors(new, "bib_verification.schema.json")
        if errs:
            detail = "\n".join(f"  {path}: {msg}" for path, msg in errs[:10])
            raise ValueError(f"写入后的 verification.json 不过 bib_verification.schema.json：\n{detail}")
        return new

    store.locked_update(ver_path, mutate, root=root, default={})

    if not args.json:
        what = "论断支持" if args.claims_only else "身份（manual）+ 论断支持"
        if by_agent:
            what += "【agent 起草 by_agent】"
        print(f"登记 {key}：{what}；确认人 {conf.person}，日期 {conf.date}，材料 {rel(material)}"
              f"（sha256 {material_sha[:12]}…），论断 {len(claims)} 条（其中知识库可引句支撑 {len(kb_support)} 条）")
    return GateResult(target=args.target)


if __name__ == "__main__":
    run_gate_main(
        main,
        description=("把 bib/confirmations/<key>.txt（人或 agent 均可写，来源记 by_agent）登记为人工身份确认与论断支持；"
                     "--backfill-quotes [--dry-run] 按 quote_sha256 从知识库笔记回填 support_from_kb.quote（W10-D）"),
        prog="bib_confirm.py",
        add_arguments=_add_arguments,
    )
