#!/usr/bin/env python3
"""verify_bib.py —— 文献身份核验（S2；切片 2 §3E / §6E-25·26 / §7E-13；设计稿 §3.3）。

对 `paper/refs.bib` 每条：

| 情况 | 渠道 | 结论 |
|---|---|---|
| 有 DOI | `api.crossref.org/works/<doi>`；Crossref 404 再试 `api.datacite.org/dois/<doi>` | 逐字段（题名 ≥ 0.95、首作者姓、年份、出版物名同一性、出版物类型）全一致 → `verified`；任一可比字段不符 → `conflict`；有字段无从比对 → `unverified`；两处都查不到 → `conflict` |
| 无 DOI（期刊/会议/书/学位论文） | `works?query.bibliographic=<题名>&rows=3` | 召回 title ≥ 0.9；**自动核定**要唯一候选 ∧ title ≥ 0.95 ∧ 首作者姓 ∧ 年份 ∧ 类型 ∧ `container_identity_match` → `verified` 并**回填 DOI**；否则 `unverified` + `candidates[]` 转人工 |
| 无 DOI 的报告/标准/misc | 无自动渠道 | `unverified`，走 `bib_confirm.py` |
| 已有**有效**人工确认（`method=manual` 且 `entry_digest` 未变） | 不查 | 原样保留 |

- **网络与身份分开记**：HTTP 故障（连接失败、超时、5xx、429）→ `network.status=network_error`，
  身份**保留上次状态**（上次记录的 `entry_digest` 与当前一致时；条目已改则只能记 `unverified`）。
  `check_bib` 对它报 warn `bib_network_error`。Crossref 未命中（404/空检索）≠ 网络故障 ≠ 不存在。
- **缓存**：原始响应存 `bib/cache/<sha256(url)>.json`（信封 `{kind,url,http_status,fetched_at,response}`）；
  缺省先读缓存，`--refresh` 强制重取，`--offline` **只读缓存、一次网络也不发**。
  身份记录的 `response_sha256` = 信封 `response` 的规范 JSON 摘要，`check_bib` 据此离线复核。
- **User-Agent** 带 `config/paper.json.contact_email`（Crossref 礼貌池）；联网模式缺它 → 拒绝运行。
- **不覆盖已有 DOI、不改条目其他内容**：只对「无 DOI 且自动核定」的条目在条目头后插一行
  `doi = {…},`，插完重解析自检其余字段一字未变；身份记录的 `entry_digest` 按回填后的条目算。
- 写入：`refs.bib` 与 `bib/verification.json` 都在项目锁 `台账/.lock` 内原子替换；
  verification 写前过 `bib_verification.schema.json`，不过则一字不写（退 2）。

**本脚本不是闸**：`unverified`/`conflict` 照样落盘、退 0，留给 `check_bib.py` 判。
只有跑不下去（bib 解析失败/重复键、缺邮箱、写入自检失败）才退 2。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/verify_bib.py [--offline] [--refresh] [--key K …]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import store  # noqa: E402
from core.paths import project_paths  # noqa: E402
from core.protocol import GateResult, run_gate_main  # noqa: E402
from tex_kit import bib as B  # noqa: E402

HTTP_TIMEOUT_S = 20.0
#: 无 DOI 时只对这些出版物类型走 Crossref 题名检索（报告/标准/misc 没有可靠的自动渠道）。
SEARCHABLE_CLASSES = ("journal", "proceedings", "book", "thesis")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class VerifyBibError(RuntimeError):
    """跑不下去（→ execution_status=error → 2）。"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def http_get(url: str, *, headers: dict[str, str], timeout: float) -> tuple[int, str]:
    """唯一的网络出口（测试 monkeypatch 这里；`--offline` 时根本不会被调用）。"""
    import requests

    resp = requests.get(url, headers=headers, timeout=timeout)
    return resp.status_code, resp.text


@dataclass
class Fetched:
    env: dict[str, Any] | None       # 缓存信封；None = 没拿到响应
    via: str                          # cache | network | offline | network_error
    detail: str = ""


class Fetcher:
    def __init__(self, cache_dir: Path, *, offline: bool, refresh: bool, user_agent: str | None) -> None:
        self.cache_dir = cache_dir
        self.offline = offline
        self.refresh = refresh
        self.user_agent = user_agent
        self.network_calls = 0

    def get(self, url: str, kind: str) -> Fetched:
        path = self.cache_dir / B.cache_name(url)
        if path.is_file() and not (self.refresh and not self.offline):
            try:
                env = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise VerifyBibError(f"缓存文件坏了：{path}（{exc}）；删掉它再联网重取") from exc
            if env.get("url") != url or env.get("kind") != kind:
                raise VerifyBibError(f"缓存文件与请求不符：{path}（信封 url/kind 对不上）")
            return Fetched(env=env, via="cache", detail=f"cache:{path.name}")
        if self.offline:
            return Fetched(env=None, via="offline", detail=f"--offline 且无缓存（{kind}）")
        headers = {"User-Agent": self.user_agent or "", "Accept": "application/json"}
        self.network_calls += 1
        try:
            status, text = http_get(url, headers=headers, timeout=HTTP_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001 —— 任何传输层异常都是网络故障，不是「未命中」
            return Fetched(env=None, via="network_error", detail=f"{type(exc).__name__}: {exc}"[:300])
        if status == 200:
            try:
                response: Any = json.loads(text)
            except json.JSONDecodeError:
                return Fetched(env=None, via="network_error", detail=f"HTTP 200 但响应不是 JSON（{kind}）")
        elif status in (400, 404):
            response = None
        else:
            return Fetched(env=None, via="network_error", detail=f"HTTP {status}（{kind}）")
        env = {"kind": kind, "url": url, "http_status": status, "fetched_at": now_iso(), "response": response}
        if response is None:
            env["body_text"] = (text or "")[:300]
        store.atomic_write_json(path, env)
        return Fetched(env=env, via="network", detail=f"fetched:{path.name}")


def _baseline_identity(entry: B.BibEntry, digest: str, note: str | None) -> dict[str, Any]:
    return {
        "status": "unverified",
        "method": None,
        "doi": B.norm_doi(entry.get("doi")),
        "source_url": None,
        "matched": None,
        "checked_at": None,
        "verified_by": None,
        "conflict_note": note,
        "related_versions": [],
        "entry_digest": digest,
        "response_sha256": None,
        "matcher_version": B.MATCHER_VERSION,
        "candidates": [],
    }


@dataclass
class Outcome:
    record: dict[str, Any]
    backfill_doi: str | None
    summary: str


def _keep_previous(entry: B.BibEntry, digest: str, prev: dict[str, Any] | None, *, net_status: str,
                   detail: str, now: str) -> Outcome:
    """拿不到响应：身份保留上次（摘要一致时），网络状态单独记（§6E-25）。"""
    claims = list((prev or {}).get("claims_supported") or [])
    prev_id = (prev or {}).get("identity") or {}
    if prev_id.get("entry_digest") == digest:
        identity = prev_id
        kept = f"保留上次 {prev_id.get('status')}"
    else:
        identity = _baseline_identity(entry, digest, "尚未取得任何核验响应" if not prev_id else
                                      "条目已改动且本次未取得核验响应；上次记录不再适用")
        kept = "无可保留的上次记录 → unverified"
    network = {"status": net_status, "checked_at": now, "detail": detail}
    return Outcome(record={"identity": identity, "claims_supported": claims, "network": network},
                   backfill_doi=None, summary=f"{kept}（{net_status}: {detail}）")


def verify_entry(entry: B.BibEntry, prev: dict[str, Any] | None, fetcher: Fetcher, now: str) -> Outcome:
    digest = B.entry_digest(entry)
    prev_id = (prev or {}).get("identity") or {}
    claims = list((prev or {}).get("claims_supported") or [])

    if prev_id.get("method") == "manual" and prev_id.get("entry_digest") == digest:
        record = dict(prev)  # type: ignore[arg-type]
        record.setdefault("network", {"status": "not_attempted", "checked_at": None, "detail": None})
        return Outcome(record=record, backfill_doi=None, summary="人工确认有效（摘要未变），不重核")

    doi = B.norm_doi(entry.get("doi"))
    backfill: str | None = None
    if doi:
        url = B.crossref_work_url(doi)
        got = fetcher.get(url, "crossref_work")
        if got.env is None:
            return _keep_previous(entry, digest, prev, now=now, detail=got.detail,
                                  net_status="network_error" if got.via == "network_error" else "not_attempted")
        if got.env.get("http_status") == 200:
            _, works = B.remote_from_envelope(got.env)
            decision, method = B.decide_doi(entry, works[0]), "crossref"
        else:
            url = B.datacite_doi_url(doi)
            got = fetcher.get(url, "datacite_doi")
            if got.env is None:
                return _keep_previous(entry, digest, prev, now=now, detail=got.detail,
                                      net_status="network_error" if got.via == "network_error" else "not_attempted")
            if got.env.get("http_status") == 200:
                _, works = B.remote_from_envelope(got.env)
                decision, method = B.decide_doi(entry, works[0]), "datacite"
            else:
                decision = B.Decision(status="conflict", doi=doi,
                                      note=f"DOI {doi} 在 Crossref 与 DataCite 都查不到（HTTP {got.env.get('http_status')}）")
                method = None
    elif B.bib_type_class(entry.type) in SEARCHABLE_CLASSES:
        url = B.crossref_search_url(entry)
        got = fetcher.get(url, "crossref_search")
        if got.env is None:
            return _keep_previous(entry, digest, prev, now=now, detail=got.detail,
                                  net_status="network_error" if got.via == "network_error" else "not_attempted")
        if got.env.get("http_status") == 200:
            _, works = B.remote_from_envelope(got.env)
            decision = B.decide_search(entry, works)
        else:
            decision = B.Decision(status="unverified", note=f"检索返回 HTTP {got.env.get('http_status')}，转人工")
        method = "crossref"
        if decision.status == "verified":
            backfill = decision.doi
    else:
        identity = _baseline_identity(
            entry, digest,
            f"@{entry.type} 无 DOI，没有可靠的自动核验渠道（设计稿 §3.3：报告/标准/手册走人工）；"
            f"写 bib/confirmations/{entry.key}.txt（人或 agent 均可；agent 起草的记 by_agent）"
            f"后跑 bib_confirm.py --key {entry.key}",
        )
        if prev_id.get("entry_digest") == digest:
            identity["related_versions"] = list(prev_id.get("related_versions") or [])
        return Outcome(
            record={"identity": identity, "claims_supported": claims,
                    "network": {"status": "not_attempted", "checked_at": now, "detail": "无自动渠道"}},
            backfill_doi=None, summary="无自动渠道 → unverified（待人工确认）",
        )

    env = got.env
    if backfill:
        fields = dict(entry.fields)
        fields["doi"] = backfill
        digest = B.entry_digest(B.BibEntry(key=entry.key, type=entry.type, fields=fields, line=entry.line))
    identity = {
        "status": decision.status,
        "method": method,
        "doi": decision.doi or doi,
        "source_url": env.get("url"),
        "matched": decision.matched,
        "checked_at": now,
        "verified_by": None,
        "conflict_note": decision.note,
        "related_versions": list(prev_id.get("related_versions") or []),
        "entry_digest": digest,
        "response_sha256": B.response_sha256(env["response"]) if env.get("response") is not None else None,
        "matcher_version": B.MATCHER_VERSION,
        "candidates": decision.candidates,
    }
    network = {"status": "ok", "checked_at": now, "detail": got.detail}
    tail = f"，回填 DOI {backfill}" if backfill else ""
    return Outcome(record={"identity": identity, "claims_supported": claims, "network": network},
                   backfill_doi=backfill,
                   summary=f"{decision.status}（{method or '—'}，{got.via}{tail}）"
                           + (f"：{decision.note}" if decision.note and decision.status != "verified" else ""))


def _contact_email(config_dir: Path) -> str | None:
    p = config_dir / "paper.json"
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise VerifyBibError(f"config/paper.json 不是合法 JSON（{exc}）") from exc
    email = str(doc.get("contact_email") or "").strip()
    return email or None


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--offline", action="store_true",
                        help="只读 bib/cache/ 缓存，一次网络请求也不发；无缓存的条目记 network=not_attempted。")
    parser.add_argument("--refresh", action="store_true",
                        help="忽略缓存、联网重取（与 --offline 同给时以 --offline 为准）。")
    parser.add_argument("--key", action="append", default=[],
                        help="只核验这些键（可重复）；其余条目的记录原样保留。")


def main(args: argparse.Namespace) -> GateResult:
    P = project_paths()
    root = P["root"]
    bib_path = P["paper"] / "refs.bib"
    ver_path = P["bib"] / "verification.json"
    if not bib_path.is_file():
        raise VerifyBibError(f"没有 paper/refs.bib：{bib_path}")
    bib_bytes = bib_path.read_bytes()
    bibf = B.parse_bib_text(bib_bytes.decode("utf-8"))
    if bibf.problems:
        detail = "；".join(f"第 {p.line} 行 {p.message}" for p in bibf.problems[:5])
        raise VerifyBibError(f"refs.bib 有解析错误或重复键，先修再核验（check_bib.py 看详情）：{detail}")

    offline = bool(args.offline)
    email = _contact_email(P["config"])
    if not offline:
        if not email or not _EMAIL_RE.match(email):
            raise VerifyBibError(
                "联网核验需要 config/paper.json 的 contact_email（Crossref 礼貌池要求 User-Agent 带联系邮箱）；"
                "补上后重跑，或用 --offline 只读缓存"
            )
    ua = f"SCI-Harness-verify_bib/{B.MATCHER_VERSION} (mailto:{email})" if email else None

    prev_doc: dict[str, Any] = {}
    if ver_path.is_file():
        try:
            prev_doc = json.loads(ver_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise VerifyBibError(f"bib/verification.json 不是合法 JSON（{exc}）；修好或删掉再跑") from exc
    prev_entries: dict[str, Any] = dict(prev_doc.get("entries") or {})

    wanted = list(args.key or [])
    unknown = [k for k in wanted if k not in bibf.by_key]
    if unknown:
        raise VerifyBibError(f"--key 指定的键不在 refs.bib：{unknown}")
    targets = [e for e in bibf.entries if not wanted or e.key in wanted]

    fetcher = Fetcher(P["bib"] / "cache", offline=offline, refresh=bool(args.refresh), user_agent=ua)
    now = now_iso()
    outcomes: dict[str, Outcome] = {}
    for entry in targets:
        outcomes[entry.key] = verify_entry(entry, prev_entries.get(entry.key), fetcher, now)

    notes: list[str] = []
    with store.project_lock(root):
        if bib_path.read_bytes() != bib_bytes:
            raise VerifyBibError("refs.bib 在核验期间被改动；重跑 verify_bib")
        backfills = [(bibf.by_key[k], o.backfill_doi) for k, o in outcomes.items() if o.backfill_doi]
        if backfills:
            text = bib_bytes.decode("utf-8")
            for entry, doi in sorted(backfills, key=lambda t: -t[0].line):
                text = B.insert_field(text, entry, "doi", doi)
            check = B.parse_bib_text(text)
            for entry, doi in backfills:
                got = check.by_key[entry.key]
                expect = B.entry_digest(got)
                if outcomes[entry.key].record["identity"]["entry_digest"] != expect:
                    raise VerifyBibError(f"{entry.key} 回填后摘要与记录不一致（内部错误），拒绝写")

        def mutate(current: Any) -> dict[str, Any]:
            doc = dict(current or {})
            entries = dict(doc.get("entries") or {})
            for key, o in outcomes.items():
                on_disk = entries.get(key)
                if on_disk != prev_entries.get(key):
                    notes.append(f"{key}：核验期间记录被他人改动（如 bib_confirm），保留盘上版本")
                    continue
                entries[key] = o.record
            new = {"version": 1, "checked_at": now, "entries": dict(sorted(entries.items()))}
            errs = B.schema_errors(new, "bib_verification.schema.json")
            if errs:
                detail = "\n".join(f"  {path}: {msg}" for path, msg in errs[:10])
                raise VerifyBibError(f"生成的 verification.json 不过 bib_verification.schema.json：\n{detail}")
            return new

        store.locked_update(ver_path, mutate, root=root, default={})
        if backfills:
            store.atomic_write_text(bib_path, text)

    lines = [f"verify_bib：{len(outcomes)} 条（{'离线' if offline else '联网'}，网络请求 {fetcher.network_calls} 次）"]
    for key, o in outcomes.items():
        lines.append(f"  {key:<24} {o.summary}")
    lines += [f"  ⚠ {n}" for n in notes]
    print("\n".join(lines), file=sys.stderr)
    return GateResult(target=args.target)


if __name__ == "__main__":
    run_gate_main(
        main,
        description="文献身份核验：Crossref/DataCite → bib/verification.json（只回填缺失的 DOI，不改条目其他内容）",
        prog="verify_bib.py",
        add_arguments=_add_arguments,
    )
