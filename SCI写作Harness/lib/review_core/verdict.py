"""复核结论：结果聚合、审查记录、失效判定与缓存复用（设计稿 §2.1 / §5.3；切片 2 §3B / §6B-11 /
§6B-12 / §7B-5 / §7G-17）。

**结论聚合**（`aggregate`，§6B-11）：

- 请求项必须**恰好**各返回一次：缺、多、重任一 → 结果不合格（调用器按 `schema_invalid` 失败并重试）；
- 本地语义校验：`pass` 却带 issues → 从严记 `needs_fix`；顶层 issues 非空 → 顶层至少 `needs_fix`；
- 顶层 verdict = 各项、顶层 issues、Codex 自报顶层三者的**最严者**：
  `needs_fix` > `insufficient_evidence{missing_inputs}` > `insufficient_evidence{insufficient_research_evidence}` > `pass`；
- `evidence_seen` 必须覆盖证据包里每个文件（写包内副本路径或原路径都认）。

**聚合前一步：`missing_inputs` 的判定权归控制器**（§17-1，`reclassify_missing_inputs`）：调用方用
`packet.verify_record_packet` 核实这条记录的证据包完整（manifest 里每个 `required_inputs_by_phase`
逻辑名都有文件、副本在盘）后传 `packet_complete=True`，复核方返回的 `insufficient_evidence{missing_inputs}`
（项级与顶层）一律改为 `insufficient_research_evidence`（研究缺口：review 1 / submission 2）。原始值记在
`Aggregate.reviewer_reason_raw`；落盘时 `review_record` / `review_result` 的 schema 都不允许
`reviewer_reason_raw` 字段，改记在 issues 的 message 前缀 `[reviewer_reason_raw=missing_inputs] `
（该项没有 issue → 补一条 `kind=reviewer_reason_raw` 的注记；顶层原判附在第一个非 pass 项上，前缀带
`(top)`；全部项都 pass 时顶层原判无处可放，只在内存里）。`--check` 读旧记录时照同一规则判，不改盘。
只有控制器自己发现缺文件（组包缺输入 / 核实不了）才是 `missing_inputs` 执行错误。

**审查记录** `台账/reviews/<record_id>.json`（`review_record.schema.json`），`record_id =
<phase>_<范围>_<时间>-<6 位十六进制>`：范围 = preflight 的判断项 / section 的写作单元 / final 的组名。
记录只增不删；`status`：

| status | 含义 | 谁定 |
|---|---|---|
| `valid` | 记录指纹 == 当前输入重算的指纹，判据版本一致 | 算出来的 |
| `invalidated` | 事后输入 / 判据 / 画像 / schema 变了（指纹不符）或输入已缺 | 算出来的；`refresh_records` 落盘 |
| `superseded` | 调用返回时输入已经变了（结论对应的不是当前稿），**终态** | 写记录时定 |

`--check` 只读地**重算**状态，不看落盘的 valid/invalidated（§7G-17）；落盘只由 runner 在锁内
调 `refresh_records` 完成。输入改回原样 → 指纹重新相符 → 重新 `valid`（结论针对的正是这份输入）。

**判定一个范围**（`decide`）只看指纹相符的记录，按**最严者**：任一 `needs_fix` → needs_fix；
否则任一 `missing_inputs`（控制器核实不了证据包完整时复核方报的）→ 执行错误；否则任一 `insufficient_research_evidence` → 缺口；否则有 `pass`
→ 通过；否则只有 `call_failed` → 调用失败（阻断）；否则 → 缺记录。所以**挑不出历史 pass**：
同一份输入上有过 needs_fix，之后再多的 pass 也盖不住它；`--run` 也拒绝在同一份输入上重抽
（只重试 `call_failed`）。缓存只复用输入与判据版本均相同的有效 `pass`。
"""
from __future__ import annotations

import copy
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Sequence

from core import store

__all__ = [
    "RECORD_PHASES",
    "LEVELS",
    "ResultInvalid",
    "Aggregate",
    "aggregate",
    "RAW_NOTE_KIND",
    "reclassify_missing_inputs",
    "result_problem",
    "Record",
    "new_record_id",
    "parse_record_id",
    "load_records",
    "write_record",
    "compute_status",
    "ITEM_ID_RE",
    "CLAIM_PREFIX",
    "claim_targets",
    "Decision",
    "decide",
    "refresh_records",
]

#: 本模块管的记录阶段（`figure_*` 的判定归 2C 的 review_figures；`refresh_records` 只按 2C 口径刷它们的 status，2F）。
RECORD_PHASES = ("preflight", "section", "final")
RECORD_ID_RE = re.compile(r"^(preflight|section|final)_(.+)_(\d{8}T\d{6}\d{0,6})-([0-9a-f]{6})$")
#: `target_ids` 里的判断项（其余如 `claim:<claim_digest>` 是 J9 覆盖的候选论断，§7H-19 / 2E 约定）。
ITEM_ID_RE = re.compile(r"^J([1-9]|10)$")
CLAIM_PREFIX = "claim:"

#: 结论严重度：数字越大越严。
LEVELS = {"pass": 0, "research": 1, "missing_inputs": 2, "needs_fix": 3}
_LEVEL_NAMES = {v: k for k, v in LEVELS.items()}


class ResultInvalid(ValueError):
    """结果过了 schema 但语义不合格（请求项缺/多/重等）。"""


def _level(verdict: str, reason: Any) -> int:
    if verdict == "needs_fix":
        return LEVELS["needs_fix"]
    if verdict == "insufficient_evidence":
        return LEVELS["missing_inputs"] if reason == "missing_inputs" else LEVELS["research"]
    return LEVELS["pass"]


def _as_verdict(level: int) -> tuple[str, str | None]:
    name = _LEVEL_NAMES[level]
    if name == "needs_fix":
        return "needs_fix", None
    if name == "missing_inputs":
        return "insufficient_evidence", "missing_inputs"
    if name == "research":
        return "insufficient_evidence", "insufficient_research_evidence"
    return "pass", None


@dataclass(frozen=True)
class Aggregate:
    level: int
    verdict: str
    reason: str | None
    item_levels: dict[str, int]
    issues: list[dict[str, Any]]       # 每条带 `item_id`（顶层 issue 为 None）
    normalized: dict[str, Any]
    #: 被控制器改判前复核方的原始 reason（§17-1）：`{"top": 原顶层 reason | None, "items": {item_id: 原 reason}}`
    reviewer_reason_raw: dict[str, Any] = field(default_factory=lambda: {"top": None, "items": {}})

    @property
    def name(self) -> str:
        return _LEVEL_NAMES[self.level]

    @property
    def reclassified(self) -> bool:
        return bool(self.reviewer_reason_raw.get("top") or self.reviewer_reason_raw.get("items"))


# ——————————————————————————— 聚合前一步：控制器改判（§17-1）———————————————————————————

#: 注记 issue 的 kind（项里没有 issue 时补的那条；`judgment` 不把它当 needs_fix 定位）。
RAW_NOTE_KIND = "reviewer_reason_raw"
_RAW = "missing_inputs"
_TO = "insufficient_research_evidence"


def _raw_prefix(top: bool = False) -> str:
    return f"[reviewer_reason_raw{'(top)' if top else ''}={_RAW}] "


def _note(file: str, top: bool) -> dict[str, Any]:
    who = "顶层" if top else "本项"
    return {"file": file, "line": 0, "kind": RAW_NOTE_KIND,
            "message": (f"{_raw_prefix(top)}复核方{who}原判 insufficient_evidence{{{_RAW}}}；控制器已核实证据包按"
                        f" required_inputs_by_phase 完整 → 改记 {_TO}（研究记录缺口，计划 §17-1）")}


def reclassify_missing_inputs(
    result: dict[str, Any], *, packet_complete: bool, note_file: str = "",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """证据包已由控制器核实完整时，把复核方的 `insufficient_evidence{missing_inputs}` 改为研究缺口。

    返回 `(新结果（深拷贝，不改入参）, {"top": 原顶层 reason | None, "items": {item_id: 原 reason}})`。
    `packet_complete=False` → 原样返回（不拷贝）。幂等：已改过的结果里不再有 `missing_inputs`。
    """
    raw: dict[str, Any] = {"top": None, "items": {}}
    if not packet_complete or not isinstance(result, dict):
        return result, raw
    out = copy.deepcopy(result)
    items = [it for it in (out.get("items") or []) if isinstance(it, dict)]
    for it in items:
        if it.get("verdict") == "insufficient_evidence" and it.get("reason") == _RAW:
            it["reason"] = _TO
            raw["items"][it.get("item_id")] = _RAW
            its = it.get("issues")
            if its:
                for iss in its:
                    msg = str(iss.get("message") or "")
                    if not msg.startswith(_raw_prefix()):
                        iss["message"] = _raw_prefix() + msg
            else:
                it["issues"] = [_note(note_file, top=False)]
    if out.get("verdict") == "insufficient_evidence" and out.get("reason") == _RAW:
        out["reason"] = _TO
        raw["top"] = _RAW
        # 顶层 issues 会把结论抬成 needs_fix，不能放；附到第一个非 pass 项（insufficient 优先）
        host = (next((it for it in items if it.get("verdict") == "insufficient_evidence"), None)
                or next((it for it in items if it.get("verdict") == "needs_fix"), None))
        if host is not None:
            host.setdefault("issues", []).append(_note(note_file, top=True))
    return out, raw


def _raw_from_markers(result: dict[str, Any]) -> dict[str, Any]:
    """已落盘改判过的记录：从 issues 的 message 前缀还原复核方原判（新记录的原值只在这里）。"""
    raw: dict[str, Any] = {"top": None, "items": {}}
    for it in result.get("items") or []:
        if not isinstance(it, dict):
            continue
        for iss in it.get("issues") or []:
            msg = str((iss or {}).get("message") or "")
            if msg.startswith(_raw_prefix(top=True)):
                raw["top"] = _RAW
            elif msg.startswith(_raw_prefix()):
                raw["items"][it.get("item_id")] = _RAW
    return raw


def aggregate(
    result: dict[str, Any],
    requested: Sequence[str],
    *,
    packet_complete: bool = False,
    note_file: str = "",
) -> Aggregate:
    """§6B-11 聚合。`result` 须已过 `review_result.schema.json`；请求项不恰好各一次 → `ResultInvalid`。

    `packet_complete=True`（调用方已用 `packet.verify_record_packet` 核实该记录的证据包完整）→ 聚合前先
    `reclassify_missing_inputs`（§17-1）；缺省 False = 行为不变。`note_file` = 注记 issue 的 file（证据包清单路径）。
    """
    result, raw = reclassify_missing_inputs(result, packet_complete=packet_complete, note_file=note_file)
    if not (raw["top"] or raw["items"]) and isinstance(result, dict):
        raw = _raw_from_markers(result)
    items = result.get("items")
    if not isinstance(items, list):
        raise ResultInvalid("结果缺 items")
    ids = [it.get("item_id") for it in items if isinstance(it, dict)]
    want = list(dict.fromkeys(requested))
    dup = sorted({i for i in ids if ids.count(i) > 1})
    lack = [i for i in want if i not in ids]
    extra = sorted({i for i in ids if i not in want})
    problems = []
    if lack:
        problems.append(f"缺请求项 {lack}")
    if dup:
        problems.append(f"重复返回 {dup}")
    if extra:
        problems.append(f"多出未请求的项 {extra}")
    if problems:
        raise ResultInvalid("请求项必须恰好各返回一次：" + "；".join(problems))

    normalized = copy.deepcopy(result)
    item_levels: dict[str, int] = {}
    issues: list[dict[str, Any]] = []
    for it in normalized["items"]:
        lvl = _level(it.get("verdict"), it.get("reason"))
        its = it.get("issues") or []
        if its and lvl < LEVELS["needs_fix"] and it.get("verdict") == "pass":
            lvl = LEVELS["needs_fix"]              # pass 却带 issues → 从严记 needs_fix
        v, r = _as_verdict(lvl)
        it["verdict"] = v
        if r is not None:
            it["reason"] = r
        elif "reason" in it:
            it["reason"] = None
        item_levels[it["item_id"]] = lvl
        issues.extend({**iss, "item_id": it["item_id"]} for iss in its)
    top_issues = normalized.get("issues") or []
    issues.extend({**iss, "item_id": None} for iss in top_issues)
    levels = [*item_levels.values(), _level(result.get("verdict"), result.get("reason"))]
    if top_issues:
        levels.append(LEVELS["needs_fix"])
    top = max(levels)
    v, r = _as_verdict(top)
    normalized["verdict"] = v
    normalized["reason"] = r
    return Aggregate(level=top, verdict=v, reason=r, item_levels=item_levels, issues=issues, normalized=normalized,
                     reviewer_reason_raw=raw)


def _norm_path(p: str, root: Path | None) -> str:
    s = str(p).strip()
    if s.startswith("./"):
        s = s[2:]
    if root is not None and Path(s).is_absolute():
        try:
            s = Path(s).resolve().relative_to(Path(root).resolve()).as_posix()
        except ValueError:
            pass
    return s


def result_problem(
    payload: Any,
    requested: Sequence[str],
    *,
    evidence: Iterable[tuple[str, str]] = (),
    root: Path | None = None,
) -> str | None:
    """给 `codex_call.run_call(validate=…)` 用的语义校验：`None` = 合格，否则是问题描述。

    `evidence` = `[(原路径, 包内副本路径)]`；`evidence_seen` 每个文件至少写对其一。
    （schema 由调用器先校验，这里只看语义。）
    """
    if not isinstance(payload, dict):
        return "结果不是对象"
    try:
        aggregate(payload, requested)
    except ResultInvalid as exc:
        return str(exc)
    seen = {_norm_path(p, root) for p in payload.get("evidence_seen") or [] if isinstance(p, str)}
    lacking = [orig for orig, inpacket in evidence if orig not in seen and inpacket not in seen]
    if lacking:
        return f"evidence_seen 没覆盖证据包（缺 {len(lacking)} 个文件，如 {lacking[:3]}）"
    return None


# ——————————————————————————— 记录 ———————————————————————————

def claim_targets(root: Path, section: str) -> list[str]:
    """section 复核记录要额外写进 `target_ids` 的 `claim:<claim_digest>`（2E 约定，§7H-19）：
    `台账/citation_candidates.json` 里 `section == 本写作单元` 的候选论断，去重、排序。
    文件缺失/坏了 → 空（J9 的必需输入缺失由证据包先报 error，走不到这里）。"""
    import json

    from core import paths as _paths
    from review_core.packet import LOGICAL_INPUTS

    key, name = LOGICAL_INPUTS["citation_candidates"]
    f = _paths.project_paths(root)[key] / name
    try:
        doc = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    digests = {
        str(c["claim_digest"])
        for c in (doc.get("candidates") or [])
        if isinstance(c, dict) and c.get("claim_digest") and c.get("section") == section
    }
    return [f"{CLAIM_PREFIX}{d}" for d in sorted(digests)]


def new_record_id(phase: str, scope: str) -> str:
    if phase not in RECORD_PHASES:
        raise ValueError(f"未知复核阶段 {phase!r}")
    if not scope or "/" in scope:
        raise ValueError(f"记录范围不合法：{scope!r}")
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S%f")
    return f"{phase}_{scope}_{stamp}-{secrets.token_hex(3)}"


def parse_record_id(record_id: str) -> tuple[str, str] | None:
    """`record_id` → `(phase, 范围)`；不是本模块生成的 id → None。"""
    m = RECORD_ID_RE.match(record_id or "")
    return (m.group(1), m.group(2)) if m else None


@dataclass
class Record:
    path: Path
    doc: dict[str, Any]
    phase: str
    scope: str

    @property
    def record_id(self) -> str:
        return self.doc["record_id"]

    @property
    def status(self) -> str:
        return self.doc["status"]

    @property
    def outcome(self) -> str:
        return self.doc["outcome"]

    @property
    def fingerprint(self) -> str:
        return self.doc["packet_fingerprint"]

    @property
    def target_ids(self) -> tuple[str, ...]:
        return tuple(self.doc.get("target_ids") or ())

    @property
    def item_ids(self) -> tuple[str, ...]:
        """`target_ids` 里的判断项（去掉 `claim:<digest>` 等覆盖标记）。"""
        return tuple(t for t in self.target_ids if ITEM_ID_RE.match(t))

    @property
    def claim_digests(self) -> tuple[str, ...]:
        """J9 section 记录覆盖的候选论断（`claim:<claim_digest>`，`check_citations` 读它）。"""
        return tuple(t[len(CLAIM_PREFIX):] for t in self.target_ids if t.startswith(CLAIM_PREFIX))

    @property
    def when(self) -> str:
        return self.doc.get("when") or ""

    def rel(self, root: Path) -> str:
        try:
            return self.path.relative_to(root).as_posix()
        except ValueError:
            return str(self.path)


def _reviews_dir(root: Path) -> Path:
    from review_core.packet import reviews_dir

    return reviews_dir(root)


def load_records(
    root: Path, phase: str | None = None
) -> tuple[list[Record], list[tuple[Path, str]]]:
    """读 `台账/reviews/<phase>_*.json`：返回 `(合格记录, [(坏文件, 原因)])`，按 `when` 排序。

    不是本模块格式的文件（如 DAG 夹具占位、2C 的 `figure_*`）不算坏、不返回。
    """
    import json

    from review_core import schemas as _schemas

    rd = _reviews_dir(root)
    if not rd.is_dir():
        return [], []
    phases = (phase,) if phase else RECORD_PHASES
    good: list[Record] = []
    bad: list[tuple[Path, str]] = []
    for ph in phases:
        for f in sorted(rd.glob(f"{ph}_*.json")):
            try:
                doc = json.loads(f.read_text(encoding="utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                bad.append((f, f"不是合法 JSON（{exc}）"))
                continue
            if not isinstance(doc, dict) or "record_id" not in doc:
                continue   # 占位/别的格式：不是复核记录
            parsed = parse_record_id(doc.get("record_id", ""))
            if parsed is None or parsed[0] != ph or doc.get("phase") != ph or f.stem != doc["record_id"]:
                bad.append((f, "record_id 与文件名/阶段对不上（不是 review_judgment 写的记录）"))
                continue
            errors = _schemas.schema_errors_by_name(doc, "review_record.schema.json")
            if errors:
                bad.append((f, "不过 review_record.schema.json：" + "；".join(errors[:3])))
                continue
            good.append(Record(path=f, doc=doc, phase=ph, scope=parsed[1]))
    good.sort(key=lambda r: (r.when, r.record_id))
    return good, bad


def write_record(root: Path, doc: dict[str, Any]) -> Path:
    """校验并原子写一条新记录（锁内）；同名已存在 → FileExistsError（记录只增不改写）。"""
    from review_core import schemas as _schemas

    errors = _schemas.schema_errors_by_name(doc, "review_record.schema.json")
    if errors:
        raise ValueError("审查记录不过 review_record.schema.json：" + "；".join(errors))
    parsed = parse_record_id(doc["record_id"])
    if parsed is None or parsed[0] != doc["phase"]:
        raise ValueError(f"record_id 不合格式：{doc['record_id']!r}")
    p = _reviews_dir(root) / f"{doc['record_id']}.json"
    with store.project_lock(root):
        if p.exists():
            raise FileExistsError(f"审查记录 {p.name} 已存在（记录只增不改写）")
        store.atomic_write_json(p, doc)
    return p


def _section_of(rec: Record) -> str | None:
    return rec.scope if rec.phase == "section" else None


def compute_status(root: Path, rec: Record, *, criteria=None, cache: dict | None = None) -> tuple[str, str]:
    """重算一条记录的状态与原因（只读）。`superseded` 是终态。"""
    from review_core import packet as _packet
    from review_core.criteria import load_criteria

    if rec.status == "superseded":
        return "superseded", "调用返回时输入已变：结论对应的不是当时的稿"
    crit = criteria or load_criteria()
    if rec.doc.get("criteria_version") != crit.version:
        return "invalidated", f"判据版本已变（记录 {rec.doc.get('criteria_version')} → 当前 {crit.version}）"
    key = (rec.phase, _section_of(rec), tuple(sorted(rec.item_ids)))
    if cache is not None and key in cache:
        pk = cache[key]
    else:
        try:
            pk = _packet.build(root, rec.phase, rec.item_ids, section=_section_of(rec), criteria=crit)
        except (KeyError, ValueError) as exc:
            return "invalidated", f"按当前契约组不出这条记录的证据包（{exc}）"
        if cache is not None:
            cache[key] = pk
    if pk.missing:
        return "invalidated", "输入已缺：" + ", ".join(m["path"] for m in pk.missing)
    if pk.fingerprint != rec.fingerprint:
        return "invalidated", "输入、判据、画像或结果 schema 已变（指纹不符）"
    return "valid", ""


# ——————————————————————————— 判定一个范围 ———————————————————————————

@dataclass
class Decision:
    phase: str
    scope: str
    item_ids: tuple[str, ...]
    #: pass | needs_fix | missing_inputs（Codex 报缺材料）| research | call_failed | missing（无有效记录）
    #: | inputs_missing（控制器组包就缺输入）
    state: str
    packet: Any
    deciding: list[Record] = field(default_factory=list)   # 定下这个结论的记录
    stale: list[tuple[Record, str]] = field(default_factory=list)   # 本范围里已失效的记录与原因
    issues: list[dict[str, Any]] = field(default_factory=list)
    unreadable: list[Record] = field(default_factory=list)   # 过了 schema 但聚合不了的记录
    #: 定结论的记录里被控制器改判的（§17-1）：`{record_id: {"top": …, "items": {…}}}`
    reviewer_reason_raw: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: 复核方报了 missing_inputs 但证据包核实不了完整的原因：`{record_id: 原因}`
    unverified_packets: dict[str, str] = field(default_factory=dict)


def decide(
    root: Path,
    phase: str,
    scope: str,
    item_ids: Sequence[str],
    *,
    section: str | None = None,
    criteria=None,
    records: Sequence[Record] | None = None,
) -> Decision:
    """按当前输入重算指纹，只用指纹相符的记录定这个范围的结论（最严者；见模块说明）。只读。"""
    from review_core import packet as _packet
    from review_core.criteria import load_criteria

    crit = criteria or load_criteria()
    pk = _packet.build(root, phase, item_ids, section=section, criteria=crit)
    ids = pk.item_ids
    if pk.missing:
        return Decision(phase=phase, scope=scope, item_ids=ids, state="inputs_missing", packet=pk)
    recs = records if records is not None else load_records(root, phase)[0]
    mine = [r for r in recs if r.phase == phase and r.scope == scope]
    matching: list[Record] = []
    stale: list[tuple[Record, str]] = []
    for r in mine:
        if r.status == "superseded":
            stale.append((r, "superseded：调用返回时输入已变"))
        elif r.doc.get("criteria_version") != crit.version:
            stale.append((r, "判据版本已变"))
        elif r.fingerprint != pk.fingerprint:
            stale.append((r, "输入或判据已变（指纹不符）"))
        elif set(r.item_ids) != set(ids):
            stale.append((r, "覆盖的判断项与当前契约不一致"))
        else:
            matching.append(r)

    by_level: dict[int, list[tuple[Record, Aggregate]]] = {}
    unreadable: list[Record] = []
    failed: list[Record] = []
    unverified: dict[str, str] = {}
    for r in matching:
        if r.outcome != "ok":
            failed.append(r)
            continue
        # §17-1：复核方报了 missing_inputs 时，由控制器核实该记录的证据包是否完整（只读，不改盘）
        complete = False
        if _mentions_missing_inputs(r.doc.get("result")):
            complete, why = _packet.verify_record_packet(root, r.record_id, criteria=crit, fingerprint=r.fingerprint)
            if not complete:
                unverified[r.record_id] = why
        try:
            agg = aggregate(r.doc["result"], r.item_ids, packet_complete=complete,
                            note_file=_packet.packet_manifest_path(r.record_id))
        except ResultInvalid:
            unreadable.append(r)
            continue
        by_level.setdefault(agg.level, []).append((r, agg))

    d = Decision(phase=phase, scope=scope, item_ids=ids, state="missing", packet=pk, stale=stale,
                 unreadable=unreadable)
    if by_level:
        top = max(by_level)
        chosen = by_level[top]
        d.state = {3: "needs_fix", 2: "missing_inputs", 1: "research", 0: "pass"}[top]
        d.deciding = [r for r, _ in chosen]
        d.reviewer_reason_raw = {r.record_id: agg.reviewer_reason_raw for r, agg in chosen if agg.reclassified}
        d.unverified_packets = {r.record_id: unverified[r.record_id] for r, _ in chosen if r.record_id in unverified}
        if top > 0:
            d.issues = [dict(iss, record_id=r.record_id) for r, agg in chosen for iss in agg.issues]
        return d
    if failed:
        d.state = "call_failed"
        d.deciding = failed
    return d


def _mentions_missing_inputs(result: Any) -> bool:
    if not isinstance(result, dict):
        return False
    if result.get("reason") == _RAW:
        return True
    return any(isinstance(it, dict) and it.get("reason") == _RAW for it in result.get("items") or [])


# ——————————————————————————— runner 钩子 ———————————————————————————

def refresh_records(root: Path, target: str) -> list[str]:
    """刷新 `台账/reviews/*.json` 的 `status`，返回**新被标为** `invalidated` 的记录 id。

    **签名冻结**（2A）。由 runner（`core.state.run`）在跑闸前、`台账/.lock` 内调用（§7G-17）：
    逐条重算（`compute_status`），与落盘值不同就原子改写 `status`（`superseded` 是终态，不动）；
    输入改回原样的记录会被改回 `valid`。记录与 target 无关（两槽共用一份复核），`target` 只为签名一致。
    `figure_*` 记录（2C 的 `review_figures`，每图一条 `台账/reviews/figure_<name>.json`）按 2C 的口径重算：
    `figure_kit.review_fingerprint(record, root)` ≠ 记录的 `packet_fingerprint` → `invalidated`，相符 → `valid`
    （2F 接线，计划 §11-6 / §12 2C 验收段）。不是复核记录格式的文件（占位等）跳过。
    **只改 `status`**：`target_ids`（含 J9 的 `claim:<digest>`）原样保留，记录不删——正文或
    `台账/citation_candidates.json` 一变，相关 section 记录的指纹就不符 → `invalidated`，
    `check_citations` 读到的就不再是「已复核」。
    """
    from review_core.criteria import load_criteria

    rd = _reviews_dir(Path(root))
    if not rd.is_dir():
        return []
    try:
        crit = load_criteria()
    except (OSError, ValueError):
        return []   # 契约坏了：由 review_judgment 闸报 error，这里不替它判
    changed: list[str] = []
    with store.project_lock(root):
        records, _bad = load_records(root)
        cache: dict = {}
        for rec in records:
            new_status, _why = compute_status(root, rec, criteria=crit, cache=cache)
            if new_status == rec.status:
                continue
            doc = dict(rec.doc)
            doc["status"] = new_status
            store.atomic_write_json(rec.path, doc)
            if new_status == "invalidated":
                changed.append(rec.record_id)
        changed.extend(_refresh_figure_records(Path(root), rd))
    return changed


def _refresh_figure_records(root: Path, rd: Path) -> list[str]:
    """`台账/reviews/figure_*.json` 的 `status` 刷新（调用方已持有项目锁）。返回新被标 `invalidated` 的 record_id。

    口径全在 2C 的 `figure_kit.review`：`review_fingerprint(record, root)` 用盘上**当前**的规格行 / PNG / PDF /
    manifest 条目 / 判据版本 / 画像 / 契约重算；图已不在规格或产物不全时它返回永不相等的哨兵，照「不等 → 失效」处理。
    `superseded` 是终态不动；读不懂 / 不是图记录 / 不过 schema 的文件跳过（`review_figures --check` 自己判它们缺记录）。
    """
    import json

    from figure_kit.review import review_fingerprint
    from figure_kit.spec import SpecError
    from review_core import schemas as _schemas

    out: list[str] = []
    for f in sorted(rd.glob("figure_*.json")):
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(doc, dict) or doc.get("phase") != "figure" or doc.get("status") == "superseded":
            continue
        if _schemas.schema_errors_by_name(doc, "review_record.schema.json"):
            continue
        try:
            fp = review_fingerprint(doc, root)
        except (SpecError, ValueError, KeyError, OSError):
            continue   # 规格读不出来等：由 review_figures / check_figure_style 报错，这里不替它判
        new_status = "valid" if fp == doc.get("packet_fingerprint") else "invalidated"
        if new_status == doc.get("status"):
            continue
        store.atomic_write_json(f, {**doc, "status": new_status})
        if new_status == "invalidated":
            out.append(str(doc.get("record_id") or f.stem))
    return out
