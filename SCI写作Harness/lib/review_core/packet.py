"""复核证据包：按判断项契约的 `required_inputs_by_phase` 收输入、算指纹、落带行号的副本
（设计稿 §5.3；切片 2 §3B / §6B-12 / §7B-6）。

**逻辑名 → 文件**（`LOGICAL_INPUTS`，路径一律经 `paths.project_paths`）：

| 逻辑名 | 文件 |
|---|---|
| claims / claims_lock | `config/claims.json` / `config/claims.lock.json` |
| ledger | `evidence/ledger.json` |
| method_facts / experiments / symbols | `config/{method_facts,experiments,symbols}.json` |
| sections | section 阶段：`paper/sections/<节>.tex`；final 阶段：`paper/sections/*.tex`（至少 1 个） |
| assertions_lock | `outline/assertions.lock.json` |
| figure_spec / figure_manifest | `figures/figure_spec.json` / `figures/figure_manifest.json` |
| bib / bib_verification / positioning | `paper/refs.bib` / `bib/verification.json` / `config/positioning.md` |
| reuse_sources | `config/reuse_sources.json` |
| near_duplicate_report / citation_candidates | `台账/near_duplicate.json` / `台账/citation_candidates.json` |
| profile | `config/paper.json` 指向的期刊画像（harness 层） |
| contract_paper | `assets/contracts/论文体契约.md`（harness 层） |

缺任一 → `insufficient_evidence{missing_inputs}`（执行错误 2）。**不截断**：包过大由调用方拆分。

**指纹**（§6B-12）= `sha256(canonical_json(fingerprint_inputs))`，前像只有
`{phase, section, item_ids, files:[(path, sha256)], schema_sha256, criteria_version, profile_sha256,
contract_sha256}`——不含包 id、时间、任何输出。所以：改稿一个字 / 改台账 / 升判据版本 /
改判断指引 / 换画像 / 改结果 schema，任一都让指纹变（用例 14）。

`build()` 只读、只在内存里算（`--check` 用它重算指纹）；`write()` 才落盘到
`台账/reviews/packets/<packet_id>/{manifest.json, files/<原路径>}`，副本每行带 `原路径:行号: ` 前缀，
复核人引用问题时直接写原文件与行号。

**知识库材料**（W10-D）：`section` 包、以及其他阶段里带 J9 的包（终审 G3），对包内正文 `\\cite{…}` 的每个键
（注释里的不算）附上 `bib/kb/<key>/notes.md`（逻辑名 `kb_notes`）、`abstract.txt`（`kb_abstract`）、
`fulltext.txt`（`kb_fulltext`，**≤ 200 KB** 才附）——在就附；键与目录名不同时按 `paper/refs.bib` 里该键的 DOI 找
`meta.json` 的 DOI 相同的条目。它们与其他文件一样进 `files` 与 `fingerprint_inputs.files`：改一条笔记 / 摘要 → 指纹变 →
引它的节复核记录失效。不是契约里的必需输入：没有笔记的被引键列进清单 `kb_missing`（复核人看得到缺口，不是
`missing_inputs`），超过 200 KB 没附的全文列进 `kb_omitted`。`preflight` 包没有正文、也没有 J9，不变。

**`missing_inputs` 的判定权归控制器**（§17-1）：`verify_record_packet()` 只读地核实一条记录的证据包
是否完整——`manifest.json` 在、指纹与记录一致、`item_ids` 里每项按当前契约 `required_inputs_by_phase`
要的每个逻辑名都有文件条目、且包内副本都在盘。核实为完整时，复核方返回的
`insufficient_evidence{missing_inputs}` 由 `verdict.aggregate` 降级为研究缺口；核实不了就不降级。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

from core import paths, store

from review_core import schemas as _schemas
from review_core.criteria import Criteria, load_criteria

__all__ = [
    "LOGICAL_INPUTS",
    "HARNESS_PREFIX",
    "RESULT_SCHEMA_NAME",
    "InsufficientEvidence",
    "PacketFile",
    "Packet",
    "build",
    "write",
    "fingerprint_of",
    "canonical_json",
    "reviews_dir",
    "packets_dir",
    "packet_file_path",
    "packet_manifest_path",
    "REL_PACKETS",
    "original_path",
    "writing_units",
    "verify_record_packet",
    "PENDING_FILES",
    "RESULT_FILE",
    "REL_PENDING",
    "REL_PENDING_DONE",
    "pending_dir",
    "pending_done_dir",
    "result_schema_for",
    "write_pending",
    "list_pending",
    "retire_pending",
    "KB_FILES",
    "KB_FULLTEXT_MAX_BYTES",
    "kb_applies",
]

#: 逻辑名 → (`paths.project_paths` 的键, 相对该目录的文件名或 glob)。
LOGICAL_INPUTS: dict[str, tuple[str, str]] = {
    "claims": ("config", "claims.json"),
    "claims_lock": ("config", "claims.lock.json"),
    "ledger": ("evidence", "ledger.json"),
    "method_facts": ("config", "method_facts.json"),
    "experiments": ("config", "experiments.json"),
    "symbols": ("config", "symbols.json"),
    "sections": ("sections", "*.tex"),
    "assertions_lock": ("outline", "assertions.lock.json"),
    "figure_spec": ("figures", "figure_spec.json"),
    "figure_manifest": ("figures", "figure_manifest.json"),
    "bib": ("paper", "refs.bib"),
    "bib_verification": ("bib", "verification.json"),
    "positioning": ("config", "positioning.md"),
    "reuse_sources": ("config", "reuse_sources.json"),
    "near_duplicate_report": ("ledger_dir", "near_duplicate.json"),
    "citation_candidates": ("ledger_dir", "citation_candidates.json"),
}
#: harness 层文件在包里的标签前缀（与项目文件区分；副本落在 `files/_harness/…`）。
HARNESS_PREFIX = "{harness}/"
RESULT_SCHEMA_NAME = "review_result.schema.json"
_UNRESOLVED_PROFILE = hashlib.sha256(b"PROFILE_UNRESOLVED").hexdigest()

#: W10-D：随包附上的知识库文件（文件名 → 逻辑名；按此顺序）。
KB_FILES: tuple[tuple[str, str], ...] = (("notes.md", "kb_notes"), ("abstract.txt", "kb_abstract"),
                                          ("fulltext.txt", "kb_fulltext"))
#: 全文超过这个字节数就不进证据包（列进 `kb_omitted`）。
KB_FULLTEXT_MAX_BYTES = 200 * 1024


def kb_applies(phase: str, item_ids: Sequence[str]) -> bool:
    """这个包要不要附知识库材料：`section` 包，或带 J9（引用忠实）的包。"""
    return phase == "section" or "J9" in item_ids


class InsufficientEvidence(Exception):
    """证据包缺必需输入：`insufficient_evidence{reason=missing_inputs}`（执行错误 2）。"""

    def __init__(self, missing: list[dict[str, Any]]) -> None:
        self.missing = missing
        names = ", ".join(f"{m['logical']}({m['path']})" for m in missing)
        super().__init__(f"insufficient_evidence{{missing_inputs}}：缺 {names}")


@dataclass(frozen=True)
class PacketFile:
    logical: str
    path: str          # 标签：项目文件 = 相对项目根；harness 文件 = `{harness}/assets/…`
    abs_path: Path
    sha256: str
    bytes: int


@dataclass
class Packet:
    phase: str
    section: str | None
    item_ids: tuple[str, ...]
    criteria_version: str
    files: list[PacketFile]
    missing: list[dict[str, Any]]
    fingerprint_inputs: dict[str, Any]
    fingerprint: str
    by_item: dict[str, list[str]] = field(default_factory=dict)   # item → 它要的逻辑名
    #: W10-D（只在 `kb_applies` 时不是 None）：正文引用的键 / 其中知识库里没有笔记的 / 超过上限没附的全文
    kb_cited: list[str] | None = None
    kb_missing: list[str] | None = None
    kb_omitted: list[dict[str, Any]] | None = None

    @property
    def complete(self) -> bool:
        return not self.missing

    def require_complete(self) -> None:
        if self.missing:
            raise InsufficientEvidence(self.missing)

    def manifest(self, packet_id: str, created_at: str) -> dict[str, Any]:
        return {
            "packet_id": packet_id,
            "phase": self.phase,
            "item_ids": list(self.item_ids),
            "criteria_version": self.criteria_version,
            "files": [
                {"logical": f.logical, "path": f.path, "sha256": f.sha256, "bytes": f.bytes}
                for f in self.files
            ],
            "fingerprint": self.fingerprint,
            "created_at": created_at,
            "fingerprint_inputs": self.fingerprint_inputs,
            **({"kb_missing": list(self.kb_missing), "kb_omitted": [dict(o) for o in self.kb_omitted or []]}
               if self.kb_missing is not None else {}),
        }


# ——————————————————————————— 路径 ———————————————————————————

def reviews_dir(root: Path) -> Path:
    return paths.project_paths(root)["ledger_dir"] / "reviews"


def packets_dir(root: Path) -> Path:
    return reviews_dir(root) / "packets"


#: 证据包目录相对项目根的写法（提示词与 `evidence_seen` 里用；由 `paths.project_paths` 推出）。
REL_PACKETS = (paths.project_paths(Path("."))["ledger_dir"] / "reviews" / "packets").as_posix()


def packet_file_path(packet_id: str, label: str) -> str:
    """包内副本相对项目根的路径（写进提示词、`evidence_seen` 要照抄的就是它）。"""
    inner = "_harness/" + label[len(HARNESS_PREFIX):] if label.startswith(HARNESS_PREFIX) else label
    return f"{REL_PACKETS}/{packet_id}/files/{inner}"


def packet_manifest_path(packet_id: str) -> str:
    return f"{REL_PACKETS}/{packet_id}/manifest.json"


def original_path(path: str) -> str:
    """把复核人可能引用的包内副本路径还原成原文件路径（`文件:行` 定位用）。"""
    p = path.strip()
    if p.startswith("./"):
        p = p[2:]
    marker = "/files/"
    if p.startswith(REL_PACKETS + "/") and marker in p:
        inner = p.split(marker, 1)[1]
        return inner[len("_harness/"):] if inner.startswith("_harness/") else inner
    if p.startswith(HARNESS_PREFIX):
        return p[len(HARNESS_PREFIX):]
    return p


# ——————————————————————————— 摘要 ———————————————————————————

def canonical_json(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def fingerprint_of(fingerprint_inputs: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(fingerprint_inputs)).hexdigest()


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _profile_path(root: Path) -> Path | None:
    try:
        paper = json.loads((paths.project_paths(root)["config"] / "paper.json").read_text(encoding="utf-8"))
        return paths.journal_profile(paper["journal"], paper["article_type"], paper["stage"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _harness_label(p: Path) -> str:
    try:
        return HARNESS_PREFIX + p.relative_to(paths.HARNESS_ROOT).as_posix()
    except ValueError:
        return HARNESS_PREFIX + p.resolve().relative_to(paths.HARNESS_ROOT.resolve()).as_posix()


# ——————————————————————————— 写作单元 ———————————————————————————

def writing_units(root: Path) -> list[str]:
    """应审写作单元（section 复核的范围）：`config/paper.json.sections[]` 有就按它
    （字符串或 `{name|file}`），否则 `paper/sections/*.tex` 的文件名（不含 .tex），排序。"""
    P = paths.project_paths(root)
    try:
        paper = json.loads((P["config"] / "paper.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        paper = {}
    declared = paper.get("sections") if isinstance(paper, dict) else None
    if isinstance(declared, list) and declared:
        units: list[str] = []
        for s in declared:
            name = s if isinstance(s, str) else (s.get("name") or s.get("file") if isinstance(s, dict) else None)
            if not name:
                continue
            name = Path(str(name)).name
            units.append(name[:-4] if name.endswith(".tex") else name)
        return list(dict.fromkeys(units))
    return sorted(p.stem for p in P["sections"].glob("*.tex") if p.is_file())


# ——————————————————————————— 组包 ———————————————————————————

def _resolve(root: Path, logical: str, *, phase: str, section: str | None) -> tuple[str, list[Path], list[str]]:
    """逻辑名 → (展示用的期望路径, 命中的文件, 标签)。命中为空 = 缺。"""
    P = paths.project_paths(root)
    if logical == "profile":
        prof = _profile_path(root)
        if prof is None:
            return "config/paper.json → 期刊画像（读不出 journal/article_type/stage）", [], []
        return _harness_label(prof), ([prof] if prof.is_file() else []), [_harness_label(prof)]
    if logical == "contract_paper":
        f = paths.contracts_dir() / "论文体契约.md"
        return _harness_label(f), ([f] if f.is_file() else []), [_harness_label(f)]
    if logical not in LOGICAL_INPUTS:
        raise ValueError(f"判断项契约里的逻辑名 {logical!r} 不认识（packet.LOGICAL_INPUTS 里没有）")
    key, pattern = LOGICAL_INPUTS[logical]
    base = P[key]
    if logical == "sections" and phase == "section":
        f = base / f"{section}.tex"
        rel = f.relative_to(root).as_posix()
        return rel, ([f] if f.is_file() else []), [rel]
    if any(c in pattern for c in "*?["):
        hits = sorted(h for h in base.glob(pattern) if h.is_file())
        return (base / pattern).relative_to(root).as_posix(), hits, [h.relative_to(root).as_posix() for h in hits]
    f = base / pattern
    rel = f.relative_to(root).as_posix()
    return rel, ([f] if f.is_file() else []), [rel]


def _cited_keys(section_files: Sequence[PacketFile]) -> list[str]:
    """包内正文的 `\\cite` 键（注释里的不算），去重、排序。"""
    from tex_kit import bib as _bib

    keys: set[str] = set()
    for f in section_files:
        keys.update(r.key for r in _bib.collect_cite_keys(f.abs_path.read_bytes().decode("utf-8", "replace")))
    return sorted(keys)


def _kb_dirs(root: Path, keys: Sequence[str]) -> dict[str, Path | None]:
    """被引键 → 知识库条目目录：同名目录有 notes.md 优先；否则按 refs.bib 里该键的 DOI 找 meta.json DOI 相同、
    有笔记的条目；都没有 → 同名目录（有就用，附得上摘要/全文）或 None。只读。"""
    from kb_kit import kb as _kb
    from tex_kit import bib as _bib

    P = paths.project_paths(root)
    kb_dir = P["bib"] / "kb"
    out: dict[str, Path | None] = {}
    rest: list[str] = []
    for k in keys:
        d = kb_dir / k
        if _kb.KEY_RE.match(k) and (d / "notes.md").is_file():
            out[k] = d
        else:
            rest.append(k)
    by_doi: dict[str, Path] = {}
    dois: dict[str, str] = {}
    bib_path = P["paper"] / "refs.bib"
    if rest and bib_path.is_file():
        bibf = _bib.read_bib(bib_path)
        for k in rest:
            e = bibf.by_key.get(k)
            nd = _bib.norm_doi(e.get("doi")) if e is not None else None
            if nd:
                dois[k] = nd
        if dois:
            for e in _kb.scan(kb_dir):
                if e.doi and e.has_notes:
                    by_doi.setdefault(e.doi, e.path)
    for k in rest:
        d = kb_dir / k
        out[k] = by_doi.get(dois.get(k, "")) or (d if _kb.KEY_RE.match(k) and d.is_dir() else None)
    return out


def _attach_kb(root: Path, files: dict[str, PacketFile]) -> tuple[list[str], list[str], list[dict[str, Any]]]:
    """W10-D：往 `files` 里加正文所引键的知识库文件。返回 `(被引键, 没有笔记的键, 没附的大全文)`。"""
    cited = _cited_keys([f for f in files.values() if f.logical == "sections"])
    missing: list[str] = []
    omitted: list[dict[str, Any]] = []
    for key, d in _kb_dirs(root, cited).items():
        if d is None or not (d / "notes.md").is_file():
            missing.append(key)
        if d is None:
            continue
        for name, logical in KB_FILES:
            f = d / name
            if not f.is_file():
                continue
            rel = f.relative_to(root).as_posix()
            size = f.stat().st_size
            if logical == "kb_fulltext" and size > KB_FULLTEXT_MAX_BYTES:
                if all(o["path"] != rel for o in omitted):
                    omitted.append({"path": rel, "bytes": size,
                                    "reason": f"fulltext.txt 超过 {KB_FULLTEXT_MAX_BYTES // 1024} KB，不进证据包（以摘要与笔记为准）"})
                continue
            if rel not in files:
                files[rel] = PacketFile(logical=logical, path=rel, abs_path=f, sha256=_sha256_file(f), bytes=size)
    return cited, sorted(missing), sorted(omitted, key=lambda o: o["path"])


def build(
    root: Path,
    phase: str,
    item_ids: Sequence[str],
    *,
    section: str | None = None,
    criteria: Criteria | None = None,
) -> Packet:
    """按契约为 `(phase, section, item_ids)` 组包并算指纹。**只读**：不写任何文件。

    缺输入不抛异常：记进 `missing`（调用方决定报 error 还是先 `require_complete()`）；
    缺输入时指纹仍按已有文件算（无意义，但确定）。
    """
    crit = criteria or load_criteria()
    root = Path(root)
    if phase == "section" and not section:
        raise ValueError("section 阶段必须指定写作单元（section）")
    if phase != "section" and section:
        raise ValueError(f"{phase} 阶段不按节组包（section 只给 section 阶段）")
    ids = crit.ordered(item_ids)
    if not ids:
        raise ValueError("证据包至少要有一个判断项")

    files: dict[str, PacketFile] = {}
    missing: list[dict[str, Any]] = []
    by_item: dict[str, list[str]] = {}
    for iid in ids:
        logicals = list(crit.item(iid).inputs_for(phase))
        by_item[iid] = logicals
        for logical in logicals:
            shown, hits, labels = _resolve(root, logical, phase=phase, section=section)
            if not hits:
                prior = next((m for m in missing if m["logical"] == logical), None)
                if prior is None:
                    missing.append({"logical": logical, "path": shown, "item_ids": [iid]})
                elif iid not in prior["item_ids"]:
                    prior["item_ids"].append(iid)
                continue
            for f, label in zip(hits, labels):
                if label not in files:
                    files[label] = PacketFile(logical=logical, path=label, abs_path=f,
                                              sha256=_sha256_file(f), bytes=f.stat().st_size)

    kb_cited = kb_missing = kb_omitted = None
    if kb_applies(phase, ids):
        kb_cited, kb_missing, kb_omitted = _attach_kb(root, files)

    ordered_files = [files[k] for k in sorted(files)]
    prof = _profile_path(root)
    fp_inputs = {
        "phase": phase,
        "section": section,
        "item_ids": list(ids),
        "files": [[f.path, f.sha256] for f in ordered_files],
        "schema_sha256": _sha256_file(paths.schemas_dir() / RESULT_SCHEMA_NAME),
        "criteria_version": crit.version,
        "profile_sha256": _sha256_file(prof) if prof is not None and prof.is_file() else _UNRESOLVED_PROFILE,
        "contract_sha256": crit.sha256,
    }
    return Packet(
        phase=phase,
        section=section,
        item_ids=ids,
        criteria_version=crit.version,
        files=ordered_files,
        missing=missing,
        fingerprint_inputs=fp_inputs,
        fingerprint=fingerprint_of(fp_inputs),
        by_item=by_item,
        kb_cited=kb_cited,
        kb_missing=kb_missing,
        kb_omitted=kb_omitted,
    )


def write(root: Path, packet: Packet, packet_id: str, *, created_at: str | None = None) -> Path:
    """落盘证据包（`--run` 才调；`--check` 不调）。缺输入 → `InsufficientEvidence`。

    写 `台账/reviews/packets/<id>/manifest.json`（过 `review_packet_manifest.schema.json`）与
    `files/<原路径>`（每行 `原路径:行号: ` 前缀）。返回包目录。
    """
    packet.require_complete()
    out = packets_dir(root) / packet_id
    if out.exists():
        raise FileExistsError(f"证据包 {packet_id} 已存在：包 id 必须唯一（每次调用一个新包）")
    for f in packet.files:
        dst = Path(root) / packet_file_path(packet_id, f.path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        text = f.abs_path.read_bytes().decode("utf-8", "replace")
        shown = f.path[len(HARNESS_PREFIX):] if f.path.startswith(HARNESS_PREFIX) else f.path
        lines = text.splitlines()
        body = "".join(f"{shown}:{n}: {line}\n" for n, line in enumerate(lines, 1))
        dst.write_text(body if lines else f"{shown}:0: （空文件）\n", encoding="utf-8")
    manifest = packet.manifest(packet_id, created_at or datetime.now().isoformat(timespec="seconds"))
    errors = _schemas.schema_errors_by_name(manifest, "review_packet_manifest.schema.json")
    if errors:
        raise ValueError("证据包清单不过 review_packet_manifest.schema.json：" + "；".join(errors))
    store.atomic_write_json(out / "manifest.json", manifest)
    return out


# ——————————————————————————— 控制器核实（§17-1）———————————————————————————

def verify_record_packet(
    root: Path,
    packet_id: str,
    *,
    criteria: Criteria | None = None,
    fingerprint: str | None = None,
) -> tuple[bool, str]:
    """只读核实 `台账/reviews/packets/<packet_id>/` 是否完整：`(是否完整, 不完整的原因)`。

    完整 = `manifest.json` 可读且过 schema；给了 `fingerprint` 时与之相等；manifest 的 `item_ids`
    里每一项按（当前）契约 `required_inputs_by_phase[phase]` 要的每个逻辑名都至少有一个文件条目；
    每个文件条目的包内副本都在盘。任何一条做不到 → 不完整（控制器核实不了「齐」，就不替复核方改判）。
    """
    crit = criteria or load_criteria()
    mf = packets_dir(Path(root)) / packet_id / "manifest.json"
    try:
        doc = json.loads(mf.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return False, f"证据包清单读不了：{packet_manifest_path(packet_id)}（{exc.__class__.__name__}）"
    errors = _schemas.schema_errors_by_name(doc, "review_packet_manifest.schema.json")
    if errors:
        return False, "证据包清单不过 review_packet_manifest.schema.json：" + "；".join(errors[:3])
    if fingerprint is not None and doc.get("fingerprint") != fingerprint:
        return False, "证据包清单的指纹与记录不一致"
    phase = doc.get("phase")
    have = {f.get("logical") for f in doc.get("files") or [] if isinstance(f, dict)}
    lacking: list[str] = []
    for iid in doc.get("item_ids") or []:
        try:
            need = crit.item(iid).inputs_for(phase)
        except KeyError as exc:
            return False, f"按当前契约核实不了 {iid} 的必需输入（{exc}）"
        lacking.extend(f"{iid}:{lg}" for lg in need if lg not in have and f"{iid}:{lg}" not in lacking)
    if lacking:
        return False, "证据包清单缺必需输入 " + ", ".join(lacking)
    gone = [f["path"] for f in doc.get("files") or []
            if not (Path(root) / packet_file_path(packet_id, f["path"])).is_file()]
    if gone:
        return False, f"证据包副本缺 {len(gone)} 个文件（如 {gone[:3]}）"
    return True, ""


# ——————————————————————————— 待作答的证据包（运行期后端 agent，W5）———————————————————————————
#
# 运行期复核交给**驱动 harness 的模型**（设计稿 §二「构建期与运行期分工不同」）：`--run` 只把证据包导出到
# `台账/reviews/pending/<record_id>/`（prompt.md、packet_manifest.json、result.schema.json、README.md），不起任何子进程；
# 驱动模型在**不带写作上下文的新会话（子代理）**里读 prompt.md 与包内文件作答，把 JSON 写到同目录 `result.json`，
# 再 `--ingest <record_id>` 回收。回收成功（或作答期间输入已变、记 superseded）后整个目录移到 `pending_done/`。

#: pending 目录里导出的四个文件（作答方写的是第五个：`result.json`）。
PENDING_FILES = ("prompt.md", "packet_manifest.json", "result.schema.json", "README.md")
RESULT_FILE = "result.json"
#: 相对项目根的写法（由 `paths.project_paths` 推出）。
REL_PENDING = (paths.project_paths(Path("."))["ledger_dir"] / "reviews" / "pending").as_posix()
REL_PENDING_DONE = (paths.project_paths(Path("."))["ledger_dir"] / "reviews" / "pending_done").as_posix()


def pending_dir(root: Path) -> Path:
    return reviews_dir(root) / "pending"


def pending_done_dir(root: Path) -> Path:
    return reviews_dir(root) / "pending_done"


def result_schema_for(record_id: str, item_ids: Sequence[str], evidence: Sequence[str], *,
                      schema_name: str = RESULT_SCHEMA_NAME) -> dict[str, Any]:
    """给作答方对照的结果 schema：`review_result.schema.json` 的**宽版**（`codex_call.schema_for_cli`：去掉条件约束、
    每个对象列全属性、可选属性可为 null——与当年交给 `codex exec --output-schema` 的是同一份），外加本次请求的说明
    （`x-harness-request`：记录 id、必须恰好各返回一次的 item_ids、evidence_seen 必须覆盖的文件）。
    宽版只放宽不收紧：`--ingest` 仍按**完整** schema 校验（条件约束如 insufficient_evidence 必须给 reason 在那里兜住）。
    `schema_name`：附图复核（W9-2）给 `figure_review_result.schema.json`（问题带 severity）；缺省 J 判断项的 `review_result`。"""
    from review_core.codex_call import schema_for_cli

    full = json.loads((paths.schemas_dir() / schema_name).read_text(encoding="utf-8"))
    doc = schema_for_cli(full)
    rule = ("insufficient_evidence 必须给 reason" if schema_name == RESULT_SCHEMA_NAME
            else "每条问题必须带 severity（block / minor），结论与分级一致（有 block → needs_fix + redraw；只有 minor → "
                 "pass + polish；没有问题 → pass + keep）")
    doc["$comment"] = (f"本文件 = assets/schemas/{schema_name} 的宽版（去条件约束）+ 本次请求的说明；"
                       f"--ingest 按完整 schema 校验：{rule}；"
                       f"items 必须恰好各一条：{', '.join(item_ids)}；evidence_seen 必须覆盖证据包全部 {len(evidence)} 个文件。")
    doc["x-harness-request"] = {"record_id": record_id, "item_ids": list(item_ids), "evidence": list(evidence)}
    return doc


def write_pending(root: Path, record_id: str, *, prompt: str, manifest: dict[str, Any], readme: str,
                  schema_doc: dict[str, Any]) -> Path:
    """写 `台账/reviews/pending/<record_id>/` 的四个文件（同名目录已存在 → FileExistsError）。返回目录。"""
    d = pending_dir(Path(root)) / record_id
    if d.exists():
        raise FileExistsError(f"待作答目录 {record_id} 已存在")
    d.mkdir(parents=True)
    (d / "prompt.md").write_text(prompt, encoding="utf-8")
    store.atomic_write_json(d / "packet_manifest.json", manifest)
    store.atomic_write_json(d / "result.schema.json", schema_doc)
    (d / "README.md").write_text(readme, encoding="utf-8")
    return d


def list_pending(root: Path, *, phase: str | None = None) -> list[dict[str, Any]]:
    """`台账/reviews/pending/` 下的待作答包：`[{"record_id", "dir", "manifest"（读不了 → None）, "answered"}]`，按 id 排序。"""
    base = pending_dir(Path(root))
    if not base.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for d in sorted(p for p in base.iterdir() if p.is_dir()):
        try:
            mf = json.loads((d / "packet_manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            mf = None
        if phase is not None and (not isinstance(mf, dict) or mf.get("phase") != phase):
            continue
        out.append({"record_id": d.name, "dir": d, "manifest": mf, "answered": (d / RESULT_FILE).is_file()})
    return out


def retire_pending(root: Path, record_id: str, reason: str) -> Path:
    """把待作答目录移到 `pending_done/<record_id>/`（已回收 / 输入已变作废），写一行原因。返回新目录。"""
    import shutil

    src = pending_dir(Path(root)) / record_id
    dst_base = pending_done_dir(Path(root))
    dst_base.mkdir(parents=True, exist_ok=True)
    dst = dst_base / record_id
    if dst.exists():
        dst = dst_base / f"{record_id}.{datetime.now().strftime('%Y%m%dT%H%M%S%f')}"
    shutil.move(str(src), str(dst))
    (dst / "RETIRED.txt").write_text(f"{datetime.now().isoformat(timespec='seconds')} {reason}\n", encoding="utf-8")
    return dst
