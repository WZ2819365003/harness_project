"""知识库目录约定、来源复核、许可判定、索引与家族缓存（W10-B · S1_5）。

**目录约定**（项目内）::

    bib/kb/<key>/
      meta.json       来源记录（kb_meta.schema.json）：doi、题名、年份、source_url、license、retrieved_on、
                      stored_files{文件名: sha256}、fulltext_allowed + fulltext_basis{kind, detail}
      abstract.txt    取回的摘要（有则存；登记进 stored_files）
      fulltext.txt    全文——**只在** fulltext_allowed 且依据成立时存：开放许可（CC BY/CC0/公有领域…）
                      或用户自备（basis.kind = user_supplied，detail 写清材料）；登记进 stored_files
      notes.md        笔记（kb_kit.notes 的七个固定标题）；驱动模型写，不登记 sha256

`<key>` 与 `paper/refs.bib` 的键一致最好；不一致时 `check_kb` 按 DOI 对上也算。

**家族缓存** `~/.sci_harness/kb/<sha256(规范化 DOI)>/`（环境变量 `SCI_HARNESS_KB_CACHE` 可改根目录）：
同一套文件，跨项目复用取回的摘要/全文与笔记底稿。**策略（缺省）**：拉进项目时 meta + abstract + notes
**复制**（项目要改自己的「与本文主张的关系」、meta 的 key 随项目），fulltext **软链**到缓存（大、不改、
不在项目里重复存一份受许可约束的原文）；`--copy-fulltext` 可改为复制。推回缓存时一律复制真实文件
（软链解引用）。没有 DOI 的条目（内部材料、网页）不进家族缓存。

本模块不联网；写盘只有 `push` / `pull`（`kb_cache.py` 调）。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from kb_kit import notes as N

__all__ = [
    "KB_REL",
    "INDEX_REL",
    "CACHE_ENV",
    "KEY_RE",
    "Entry",
    "scan",
    "sha256_file",
    "is_open_license",
    "provenance_problems",
    "fulltext_problems",
    "build_index",
    "family_cache_root",
    "cache_dir_for",
    "push",
    "pull",
    "KbCacheError",
    "resolve_quote",
    "SOURCE_FILES",
    "stored_sources",
    "is_abstract_location",
    "quote_source_status",
]

KB_REL = "bib/kb"
INDEX_REL = "bib/kb_index.json"
CACHE_ENV = "SCI_HARNESS_KB_CACHE"
KEY_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
#: 目录里被当作「取回的原文」、必须登记进 stored_files 的文件：除 meta.json / notes.md 之外的一切普通文件。
AUTHORED = frozenset({"meta.json", "notes.md"})

_OPEN_LICENSE_RE = re.compile(
    r"creativecommons\.org/(?:licenses/by|publicdomain)"
    r"|^\s*cc[\s_-]*(?:by|0|zero)\b"
    r"|^\s*ccby"
    r"|public[\s_-]*domain",
    re.IGNORECASE,
)


class KbCacheError(RuntimeError):
    """家族缓存操作做不了（没有 DOI、缓存里没有、目标已存在…）。"""


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_open_license(lic: str | None) -> bool:
    """开放许可（可以在项目里存全文）：Creative Commons 各变体、CC0、公有领域。未知/出版社 TDM/arXiv 缺省许可 → False。"""
    return bool(lic) and bool(_OPEN_LICENSE_RE.search(str(lic)))


@dataclass
class Entry:
    key: str
    path: Path
    meta: dict[str, Any] | None = None
    meta_error: str | None = None           # meta.json 缺失/坏 JSON 的说明
    notes_text: str | None = None
    files: list[str] = field(default_factory=list)   # 目录里的普通文件（含软链指向的），不含 meta/notes

    @property
    def has_meta(self) -> bool:
        return (self.path / "meta.json").is_file()

    @property
    def has_notes(self) -> bool:
        return self.notes_text is not None

    @property
    def has_abstract(self) -> bool:
        return (self.path / "abstract.txt").is_file()

    @property
    def has_fulltext(self) -> bool:
        return (self.path / "fulltext.txt").is_file() or (self.path / "fulltext.txt").is_symlink()

    @property
    def fulltext_link(self) -> str | None:
        p = self.path / "fulltext.txt"
        if p.is_symlink():
            return "symlink"
        return "copy" if p.is_file() else None

    @property
    def doi(self) -> str | None:
        from tex_kit.bib import norm_doi

        return norm_doi((self.meta or {}).get("doi")) if isinstance(self.meta, dict) else None

    def notes(self) -> N.Notes | None:
        return N.parse_notes(self.notes_text) if self.notes_text is not None else None


def scan(kb_dir: Path) -> list[Entry]:
    """`bib/kb/*/` 的全部条目（按键排序）。目录不存在 → 空。只读。"""
    out: list[Entry] = []
    if not kb_dir.is_dir():
        return out
    for d in sorted(p for p in kb_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
        e = Entry(key=d.name, path=d)
        mp = d / "meta.json"
        if mp.is_file():
            try:
                e.meta = json.loads(mp.read_text(encoding="utf-8"))
                if not isinstance(e.meta, dict):
                    e.meta, e.meta_error = None, "meta.json 顶层不是对象"
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                e.meta_error = f"meta.json 不是合法 JSON（{exc}）"
        else:
            e.meta_error = "没有 meta.json"
        np_ = d / "notes.md"
        if np_.is_file():
            e.notes_text = np_.read_text(encoding="utf-8")
        e.files = sorted(p.name for p in d.iterdir()
                         if p.name not in AUTHORED and not p.name.startswith(".")
                         and (p.is_file() or p.is_symlink()))
        out.append(e)
    return out


def provenance_problems(entry: Entry) -> list[str]:
    """来源记录的问题（`kb_provenance_missing`）：meta 缺/坏/不过 schema、键不合规、登记的文件缺失或
    sha256 不符、目录里有未登记的取回文件。空 = 来源可追溯。"""
    from tex_kit.bib import schema_errors

    probs: list[str] = []
    if not KEY_RE.match(entry.key):
        probs.append(f"目录名 {entry.key!r} 不是合法键（只许字母数字与 _ . -）")
    if entry.meta is None:
        probs.append(entry.meta_error or "没有 meta.json")
        return probs
    for path, msg in schema_errors(entry.meta, "kb_meta.schema.json"):
        probs.append(f"meta.json {'/'.join(map(str, path)) or '(顶层)'}: {msg}")
    meta = entry.meta
    if not str(meta.get("source_url") or "").strip():
        probs.append("meta.json 缺 source_url（从哪取的）")
    if not str(meta.get("retrieved_on") or "").strip():
        probs.append("meta.json 缺 retrieved_on（哪天取的）")
    stored = meta.get("stored_files") if isinstance(meta.get("stored_files"), dict) else {}
    for name, sha in sorted(stored.items()):
        f = entry.path / str(name)
        if not f.is_file():
            probs.append(f"meta.json 登记了 {name}，目录里没有（或软链断了）")
        elif sha256_file(f) != sha:
            probs.append(f"{name} 的 sha256 与 meta.json 登记的不符（取回后被改过）")
    for name in entry.files:
        if name not in stored:
            probs.append(f"目录里的 {name} 没有登记进 meta.json 的 stored_files（来源与摘要不可追溯）")
    return probs


def fulltext_problems(entry: Entry) -> list[str]:
    """存了全文却没有依据（`kb_fulltext_without_license`）。没存全文 → 空。"""
    if not entry.has_fulltext:
        return []
    meta = entry.meta if isinstance(entry.meta, dict) else {}
    basis = meta.get("fulltext_basis") if isinstance(meta.get("fulltext_basis"), dict) else {}
    kind, detail = basis.get("kind"), str(basis.get("detail") or "").strip()
    probs: list[str] = []
    if meta.get("fulltext_allowed") is not True:
        probs.append("存了 fulltext.txt，但 meta.json 的 fulltext_allowed 不是 true")
    if kind == "open_license":
        if not is_open_license(meta.get("license")):
            probs.append(f"依据写的是开放许可，但 license={meta.get('license')!r} 不是开放许可（CC BY/CC0/公有领域…）")
    elif kind == "user_supplied":
        if not detail:
            probs.append("依据写的是用户自备，但 fulltext_basis.detail 没写是哪份材料、谁提供的")
    else:
        probs.append(f"fulltext_basis.kind={kind!r}：全文只在开放许可（open_license）或用户自备（user_supplied）时存")
    return probs


def build_index(kb_dir: Path) -> dict[str, Any]:
    """`bib/kb_index.json` 的内容（确定性、无时间戳）。判定不在这里。"""
    from tex_kit.bib import schema_errors

    entries: dict[str, Any] = {}
    for e in scan(kb_dir):
        meta = e.meta if isinstance(e.meta, dict) else {}
        valid = e.meta is not None and not schema_errors(e.meta, "kb_meta.schema.json")
        notes = e.notes()
        basis = meta.get("fulltext_basis") if isinstance(meta.get("fulltext_basis"), dict) else {}
        year = meta.get("year")
        entries[e.key] = {
            "doi": e.doi,
            "title": meta.get("title") if isinstance(meta.get("title"), str) else None,
            "year": year if isinstance(year, int) and not isinstance(year, bool) else None,
            "venue": meta.get("venue") if isinstance(meta.get("venue"), str) else None,
            "license": meta.get("license") if isinstance(meta.get("license"), str) else None,
            "source_url": meta.get("source_url") if isinstance(meta.get("source_url"), str) else None,
            "retrieved_on": meta.get("retrieved_on") if isinstance(meta.get("retrieved_on"), str) else None,
            "meta_valid": bool(valid),
            "fulltext_allowed": meta.get("fulltext_allowed") if isinstance(meta.get("fulltext_allowed"), bool) else None,
            "fulltext_basis": basis.get("kind") if isinstance(basis.get("kind"), str) else None,
            "files": {"meta": e.has_meta, "abstract": e.has_abstract, "fulltext": e.has_fulltext,
                      "notes": e.has_notes},
            "fulltext_link": e.fulltext_link,
            "notes_headings": list(notes.present) if notes else [],
            "notes_complete": bool(notes and notes.complete),
            "quote_count": len(notes.quotes) if notes else 0,
        }
    return {"version": 1, "generator": "build_kb_index.py", "entries": entries}


def resolve_quote(root: Path, kb_key: str, location: str) -> tuple[N.Quote | None, str]:
    """`support_from_kb` 指向的可引句：`(Quote, "")`，或 `(None, 为什么找不到)`。只读。

    `bib_confirm` 登记前用它确认目标存在，`check_bib` 复核时用它确认笔记与那一句仍在、未改。"""
    if not KEY_RE.match(kb_key or ""):
        return None, f"知识库键 {kb_key!r} 不合法"
    notes_path = root / KB_REL / kb_key / "notes.md"
    if not notes_path.is_file():
        return None, f"没有 {KB_REL}/{kb_key}/notes.md"
    notes = N.parse_notes(notes_path.read_text(encoding="utf-8"))
    q = N.find_quote(notes, location)
    if q is None:
        locs = "、".join(x.location for x in notes.quotes) or "（一条都没有）"
        return None, f"{KB_REL}/{kb_key}/notes.md 的「可引句」里没有定位为 {location!r} 的句子（现有：{locs}）"
    return q, ""


# ——————————————————————————— 可引句 × 存档原文（W10-D）———————————————————————————

#: 可引句要能逐字找到的存档原文（取回时登记进 meta.stored_files 的那两份）。
SOURCE_FILES: tuple[str, ...] = ("abstract.txt", "fulltext.txt")
_ABSTRACT_LOC_RE = re.compile(r"^\s*(?:abstract|摘要)", re.IGNORECASE)


def stored_sources(entry_dir: Path) -> dict[str, str]:
    """条目目录里存档的原文 `{文件名: normalize_quote_text 之后的全文}`（在就读，软链跟随；读不了的跳过）。只读。"""
    out: dict[str, str] = {}
    for name in SOURCE_FILES:
        p = Path(entry_dir) / name
        if p.is_file():
            try:
                out[name] = N.normalize_quote_text(p.read_bytes().decode("utf-8", "replace"))
            except OSError:
                continue
    return out


def is_abstract_location(location: str | None) -> bool:
    """可引句定位写的是摘要（`abstract` / `Abstract …` / `摘要`）。"""
    return bool(_ABSTRACT_LOC_RE.match(N.normalize_location(location)))


def quote_source_status(text: str, location: str | None, sources: dict[str, str]) -> tuple[str, str | None]:
    """一句可引句能否在存档原文里逐字找到（口径 `notes.normalize_quote_text`：只放宽空白）。

    返回 `(状态, 命中的文件)`：`found`（在某份存档原文里）/ `mismatch`（有能核它的原文却找不到：
    存了全文，或定位写的是摘要而存了摘要）/ `unverifiable`（没存原文；或只存了摘要、句子定位在正文页码——无从核）。
    """
    q = N.normalize_quote_text(text)
    if not sources:
        return "unverifiable", None
    for name, body in sources.items():
        if q and q in body:
            return "found", name
    if "fulltext.txt" in sources or (is_abstract_location(location) and "abstract.txt" in sources):
        return "mismatch", None
    return "unverifiable", None


# ——————————————————————————— 家族缓存 ———————————————————————————

def family_cache_root() -> Path:
    env = os.environ.get(CACHE_ENV, "").strip()
    return Path(env).expanduser() if env else Path("~/.sci_harness/kb").expanduser()


def cache_dir_for(doi: str) -> Path:
    from tex_kit.bib import norm_doi

    nd = norm_doi(doi)
    if not nd:
        raise KbCacheError("没有 DOI 的条目不进家族缓存（缓存目录按 sha256(规范化 DOI) 命名）")
    return family_cache_root() / hashlib.sha256(nd.encode("utf-8")).hexdigest()


def push(entry_dir: Path) -> Path:
    """项目条目 → 家族缓存（复制；软链解引用）。要求 meta.json 合法且有 DOI。返回缓存目录。"""
    entries = [e for e in scan(entry_dir.parent) if e.path == entry_dir]
    if not entries:
        raise KbCacheError(f"不是知识库条目目录：{entry_dir}")
    e = entries[0]
    if e.meta is None:
        raise KbCacheError(f"{e.key}：{e.meta_error}")
    probs = provenance_problems(e) + fulltext_problems(e)
    if probs:
        raise KbCacheError(f"{e.key} 的来源/许可有问题，不推进家族缓存：" + "；".join(probs))
    if not e.doi:
        raise KbCacheError(f"{e.key} 没有 DOI：不进家族缓存")
    dest = cache_dir_for(e.doi)
    dest.mkdir(parents=True, exist_ok=True)
    for name in ["meta.json", "notes.md", *e.files]:
        src = entry_dir / name
        if src.is_file():
            tmp = dest / f".{name}.tmp"
            shutil.copyfile(src, tmp)            # copyfile 跟随软链：缓存里存真实文件
            os.replace(tmp, dest / name)
    return dest


def pull(doi: str, dest_dir: Path, key: str, *, fulltext: str = "symlink") -> Path:
    """家族缓存 → 项目 `bib/kb/<key>/`。meta/abstract/notes 等复制，fulltext 缺省软链（`fulltext="copy"` 复制）。

    目标目录已存在 → 拒绝（不覆盖项目里已有的笔记）。meta.json 的 `key` 改成项目里的键。"""
    if fulltext not in ("symlink", "copy"):
        raise ValueError(f"fulltext 只能是 symlink/copy，实际 {fulltext!r}")
    if not KEY_RE.match(key):
        raise KbCacheError(f"键 {key!r} 不合法（只许字母数字与 _ . -）")
    src = cache_dir_for(doi)
    if not (src / "meta.json").is_file():
        raise KbCacheError(f"家族缓存里没有 DOI {doi} 的条目（{src}）")
    target = dest_dir / key
    if target.exists():
        raise KbCacheError(f"项目里已有 {target}；不覆盖（要重拉先自己挪走）")
    target.mkdir(parents=True)
    for p in sorted(src.iterdir()):
        if not p.is_file() or p.name.startswith("."):
            continue
        if p.name == "fulltext.txt" and fulltext == "symlink":
            os.symlink(p.resolve(), target / p.name)
        elif p.name == "meta.json":
            meta = json.loads(p.read_text(encoding="utf-8"))
            meta["key"] = key
            (target / p.name).write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        else:
            shutil.copyfile(p, target / p.name)
    return target
