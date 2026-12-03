#!/usr/bin/env python3
"""阶段机 v2：阶段表、分槽状态、指纹、失效传播与跑阶段（设计稿 §1.1 / §四；切片 2 §3A-A1、§6A、§7A）。

**两个独立状态**（设计稿 §1.1）：`台账/stages.json` v2 每阶段两个槽，

```json
{"version": 2,
 "S1": {"review":     {"status": "PASS", "fingerprint": "…", "updated_at": "…", "forced": null, "summary": {…}},
        "submission": {"status": "PENDING", "fingerprint": null, "updated_at": null, "forced": null, "summary": null}}}
```

`run(X, T)` 只写 `X[T]`。v1 单槽文件读到就硬报错（`StateVersionError`），迁移走
`lib/scripts/migrate_stages.py`。

四件事，别的都不做：

1. **读阶段表**（`assets/contracts/阶段表.json` v2 是单一真源，本模块只读不改）：
   `gates` 条目是脚本名或 argv 数组；`rule_inputs[]` 与 `post_pass_builders[]` 都在表里。
2. **算指纹**（§6A-2）：`fingerprint(X, T)` = sha256 over
   - `P` 行：本阶段 + `depends` 递归闭包的 `products`（排除 `rebuildable_indexes`，缺失记 `MISSING`）；
   - `R` 行：本阶段 `rule_inputs`（相对 harness 根；`{profile}` = `config/paper.json` 指向的画像；
     `{project}/<相对路径或 glob>` = 活动项目里的文件，W10-B 起用于 S1_5 读下游/旁路的项目文件）；
   - `U` 行：**直接上游同槽**的 `{status, forced, summary}` 摘要（落盘值）。
   前两类是共享文件 → 一变两槽同时失效；第三类按槽 → 纯槽内的结果变化只在本槽传播。
3. **判状态**：`status()` 每次重评两槽。PASS 槽指纹不符 → STALE；STALE（算出的或落盘的）
   沿 DAG 把**下游同槽**原为 PASS 的一并标 STALE（含 `enabled:false` 节点）。祖先不动。
4. **跑阶段**：同槽硬上游必须 PASS（`upstream_not_passed`）；闭包内同槽上游带缺口 →
   `upstream_gap:<S>`；闭包内同槽上游被 `--force` 过（或本次就是 `--force`）→
   `forced_upstream:<S>`（gap：`--force` 只能诊断，结论不可发表）。
   顺序：审查记录刷新（锁内）→ 跑闸 → **先落 `台账/gaps.<T>.json`** → PASS 后置构建器 →
   查产物 → 写状态（锁内）→ S2.5 及之后阶段写 `输出/证据缺口清单.<T>.md`。

**资格**（§6A-1 / §7A-1）：`publication_eligible(X, T)` = X[T] 当前 PASS（未失效）∧ 未强制
∧ `summary.eligible`（= 那次 GateResult 本身无 error/block/gap）∧ 必要闭包（硬依赖递归）
里每个阶段同槽同样成立。review 阶段可以带缺口而 PASS，所以 **PASS ≠ eligible**。

几条踩过的线（切片 1 留下的，仍然成立）：

- **传播方向只朝下**；**传播穿过 `enabled:false` 节点**；**可重建索引不进指纹**。
- **runner 不做检查器的事**：判定在 `check_*.py`，退出码一律经 `protocol.exit_code()`。
- **子进程的输出与退出码都不可信**：输出先过 `gate_result.schema.json` 且 target 一致，
  退出码 ∉ {0,1,2} 归一为 2；后置构建器与产物检查之后**无条件**重算退出码。
- **闸绿不等于产物存在**：非 glob 产物缺 → `product_missing`；空 glob 不算缺。
- **读改写一律在 `台账/.lock` 里**，写一律原子替换（`core.store`，§6A-7）。
"""
from __future__ import annotations

import glob as _glob
import hashlib
import json
import os
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Sequence, Union

from core import paths
from core import store
from core.protocol import Finding, Gap, GateResult, exit_code

__all__ = [
    "MISSING",
    "UNRESOLVED",
    "STAGE_STATUSES",
    "SLOTS",
    "STATE_VERSION",
    "PROFILE_TOKEN",
    "PROJECT_TOKEN",
    "GateSpec",
    "Stage",
    "StageTable",
    "StageStateError",
    "StateVersionError",
    "UnknownStageError",
    "load_stage_table",
    "gate_argv",
    "gate_label",
    "fingerprint",
    "fingerprint_inputs",
    "rule_input_pairs",
    "rule_inputs_digest",
    "upstream_pairs",
    "state_path",
    "gaps_path",
    "blank_slot",
    "read_state",
    "write_state",
    "update_state",
    "init_state",
    "summarize",
    "status",
    "slot_eligible",
    "publication_eligible",
    "eligibility",
    "run",
    "RunOutcome",
    "gate_command",
    "missing_products",
    "run_post_pass_builders",
    "write_gaps",
]

MISSING = "MISSING"
UNRESOLVED = "UNRESOLVED"
STAGE_STATUSES: tuple[str, ...] = ("PENDING", "PASS", "FAIL", "SKIPPED", "STALE")
SLOTS: tuple[str, ...] = ("review", "submission")
STATE_VERSION = 2
#: `rule_inputs` 里的逻辑名：`config/paper.json` 的 journal/article_type/stage 指向的期刊画像。
PROFILE_TOKEN = "{profile}"
#: `rule_inputs` 里的前缀：`{project}/config/positioning.md` = **活动项目根**下的文件（或 glob），
#: 不是 harness 根下的（W10-B）。给「闸要读、但不是本阶段或其祖先产物」的项目文件用——
#: 例如 S1_5 的 `check_kb` 读 S2 的 `paper/refs.bib`：不把它记进指纹，refs.bib 加了新条目
#: S1_5 的 PASS 也不会失效（§6E-29 的同一条线：闸的输入必须进指纹）。
PROJECT_TOKEN = "{project}"

#: 槽里允许落盘的字段（`stages.v2.schema.json`，`additionalProperties: false`）。
SLOT_FIELDS: tuple[str, ...] = (
    "status", "fingerprint", "updated_at", "forced", "summary",
    "stale_reason", "migrated_from_v1", "rule_inputs_sha256",
)

_GLOB_CHARS = ("*", "?", "[")

#: 闸条目：脚本名，或 argv（首项脚本名，其余参数）。
GateSpec = Union[str, tuple[str, ...]]


class StageStateError(RuntimeError):
    """阶段表或状态文件坏了。"""


class StateVersionError(StageStateError):
    """状态文件不是 v2（多半是切片 1 的单槽 v1）。"""


class UnknownStageError(StageStateError):
    """阶段表里没有这个阶段。"""


# ——————————————————————————— 阶段表 ———————————————————————————


def gate_argv(gate: GateSpec) -> tuple[str, ...]:
    """闸条目 → argv（首项是 `lib/scripts/` 下的脚本名）。"""
    return (gate,) if isinstance(gate, str) else tuple(gate)


def gate_label(gate: GateSpec) -> str:
    """给人看、也当 `gate_codes` 的键：`review_figures.py --check`。"""
    return " ".join(gate_argv(gate))


@dataclass(frozen=True)
class Stage:
    id: str
    name: str
    enabled: bool
    depends: tuple[str, ...]
    soft_depends: tuple[str, ...]
    products: tuple[str, ...]
    gates: tuple[GateSpec, ...]
    #: 进指纹的规则输入（相对 harness 根；`{profile}` 见 `PROFILE_TOKEN`；`{project}/…` 见 `PROJECT_TOKEN`）。
    rule_inputs: tuple[str, ...] = ()
    #: 阶段 PASS 后 runner 依次调用的构建器（原 `state.POST_PASS_BUILDERS`，已移进阶段表）。
    post_pass_builders: tuple[str, ...] = ()
    #: 跑闸**之前** runner 依次调用的构建器（2E 裁决 2 / 计划 §9-2；写产物，例如 台账/citation_candidates.json）。
    pre_gate_builders: tuple[str, ...] = ()

    @property
    def hard_depends(self) -> tuple[str, ...]:
        """硬上游 = `depends` − `soft_depends`：这些必须同槽 PASS 才能进本阶段。"""
        soft = set(self.soft_depends)
        return tuple(d for d in self.depends if d not in soft)


@dataclass(frozen=True)
class StageTable:
    version: int
    rebuildable_indexes: tuple[str, ...]
    stages: tuple[Stage, ...]

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(s.id for s in self.stages)

    def stage(self, stage_id: str) -> Stage:
        for s in self.stages:
            if s.id == stage_id:
                return s
        raise UnknownStageError(
            f"阶段表里没有阶段 {stage_id!r}；现有：{', '.join(self.ids)}"
        )

    def index(self, stage_id: str) -> int:
        return self.ids.index(self.stage(stage_id).id)

    def _closure(self, stage_id: str, edges: Callable[[Stage], Sequence[str]]) -> list[str]:
        seen: set[str] = set()
        stack = list(edges(self.stage(stage_id)))
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(edges(self.stage(cur)))
        return [sid for sid in self.ids if sid in seen]

    def ancestors(self, stage_id: str) -> list[str]:
        """`depends` 的**递归闭包**（不含自身），按阶段表顺序返回。"""
        return self._closure(stage_id, lambda s: s.depends)

    def hard_ancestors(self, stage_id: str) -> list[str]:
        """**必要闭包**：硬依赖（`depends` − `soft_depends`）的递归闭包，按表序。"""
        return self._closure(stage_id, lambda s: s.hard_depends)

    def descendants(self, stage_id: str) -> list[str]:
        """下游闭包（不含自身）：谁的 `depends` 闭包里有它。**含 `enabled:false` 的节点。**"""
        return [sid for sid in self.ids if sid != stage_id and stage_id in self.ancestors(sid)]

    def closure_products(self, stage_id: str) -> list[str]:
        """本阶段 + 祖先的 products（去重，保持声明顺序）。"""
        out: list[str] = []
        for sid in [*self.ancestors(stage_id), stage_id]:
            for p in self.stage(sid).products:
                if p not in out:
                    out.append(p)
        return out


def _parse_gate(item: Any, where: str) -> GateSpec:
    if isinstance(item, str) and item:
        return item
    if isinstance(item, list) and item and all(isinstance(a, str) and a for a in item):
        return tuple(item)
    raise StageStateError(f"{where}：闸条目必须是脚本名或非空字符串数组（argv），实际 {item!r}")


def load_stage_table(path: Path | str | None = None) -> StageTable:
    p = Path(path) if path is not None else paths.stage_table_path()
    if not p.exists():
        raise StageStateError(f"阶段表不存在：{p}")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise StageStateError(f"阶段表不是合法 JSON：{p}（{exc}）") from exc
    stages = []
    for item in raw.get("stages", []):
        sid = item["id"]
        stages.append(
            Stage(
                id=sid,
                name=item.get("name", sid),
                enabled=bool(item.get("enabled", True)),
                depends=tuple(item.get("depends", [])),
                soft_depends=tuple(item.get("soft_depends", [])),
                products=tuple(item.get("products", [])),
                gates=tuple(_parse_gate(g, f"{p} 的 {sid}") for g in item.get("gates", [])),
                rule_inputs=tuple(item.get("rule_inputs", [])),
                post_pass_builders=tuple(item.get("post_pass_builders", [])),
                pre_gate_builders=tuple(item.get("pre_gate_builders", [])),
            )
        )
    if not stages:
        raise StageStateError(f"阶段表里一个阶段都没有：{p}")
    return StageTable(
        version=int(raw.get("version", 1)),
        rebuildable_indexes=tuple(raw.get("rebuildable_indexes", [])),
        stages=tuple(stages),
    )


# ——————————————————————————— 指纹 ———————————————————————————


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _is_glob(pattern: str) -> bool:
    return any(c in pattern for c in _GLOB_CHARS)


def _expand(root: Path, pattern: str) -> list[Path]:
    """glob 展开成**文件**列表。命中目录的按 `rglob` 摊平（`revision/*` → `R1/response.tex`）。"""
    hits: list[Path] = []
    for m in sorted(root.glob(pattern)):
        if m.is_dir():
            hits.extend(sorted(f for f in m.rglob("*") if f.is_file()))
        elif m.is_file():
            hits.append(m)
    return hits


def fingerprint_inputs(
    stage_id: str,
    *,
    root: Path | None = None,
    table: StageTable | None = None,
) -> list[tuple[str, str]]:
    """产物部分的原料：排序后的 `(相对路径, sha256 或 MISSING)`（闭包产物，排除可重建索引）。"""
    tbl = table or load_stage_table()
    r = root if root is not None else paths.data_root()
    skip = set(tbl.rebuildable_indexes)

    pairs: dict[str, str] = {}
    for pattern in tbl.closure_products(stage_id):
        if pattern in skip:
            continue
        if _is_glob(pattern):
            hits = [h for h in _expand(r, pattern) if h.relative_to(r).as_posix() not in skip]
            if not hits:
                pairs[pattern] = MISSING
                continue
            for h in hits:
                pairs[h.relative_to(r).as_posix()] = _sha256_file(h)
        else:
            f = r / pattern
            pairs[pattern] = _sha256_file(f) if f.is_file() else MISSING
    return sorted(pairs.items())


def _harness_label(p: Path) -> str:
    """规则输入的标签：相对 harness 根的路径。先按字面算（软链接的 assets/ 也得到同一标签，
    指纹不随「从哪条路径看过去」而变），不行再按解析后的真实路径算，最后退回绝对路径。"""
    try:
        return p.relative_to(paths.HARNESS_ROOT).as_posix()
    except ValueError:
        pass
    try:
        return p.resolve().relative_to(paths.HARNESS_ROOT.resolve()).as_posix()
    except ValueError:
        return str(p)


def _profile_path(root: Path) -> Path | None:
    """`config/paper.json` 指向的期刊画像路径；读不出来返回 None。"""
    try:
        paper = json.loads((paths.project_paths(root)["config"] / "paper.json").read_text(encoding="utf-8"))
        return paths.journal_profile(paper["journal"], paper["article_type"], paper["stage"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def rule_input_pairs(
    stage_id: str,
    *,
    root: Path | None = None,
    table: StageTable | None = None,
) -> list[tuple[str, str]]:
    """规则输入的原料：排序后的 `(标签, sha256 或 MISSING/UNRESOLVED)`。

    相对路径以 harness 根为基（测试可以写绝对路径）；glob 按文件展开；`{profile}` 解析成
    `{profile}=assets/journals/<j>/<t>/<s>.json`，`config/paper.json` 读不出 → `UNRESOLVED`。
    `{project}/<路径>` 以**项目根**为基，标签保持 `{project}/<项目内相对路径>`（glob 按文件展开、
    目录摊平，同产物口径；命中 0 个或文件不存在 → `MISSING`）。
    """
    tbl = table or load_stage_table()
    r = root if root is not None else paths.data_root()
    pairs: dict[str, str] = {}
    project_prefix = PROJECT_TOKEN + "/"
    for item in tbl.stage(stage_id).rule_inputs:
        if item.startswith(project_prefix):
            rel = item[len(project_prefix):]
            if _is_glob(rel):
                hits = _expand(r, rel)
                if not hits:
                    pairs[item] = MISSING
                for h in hits:
                    pairs[project_prefix + h.relative_to(r).as_posix()] = _sha256_file(h)
            else:
                f = r / rel
                pairs[item] = _sha256_file(f) if f.is_file() else MISSING
            continue
        if item == PROFILE_TOKEN:
            prof = _profile_path(r)
            if prof is None:
                pairs[PROFILE_TOKEN] = UNRESOLVED
            else:
                pairs[f"{PROFILE_TOKEN}={_harness_label(prof)}"] = (
                    _sha256_file(prof) if prof.is_file() else MISSING
                )
            continue
        base = Path(item) if Path(item).is_absolute() else paths.HARNESS_ROOT / item
        if _is_glob(item):
            hits = sorted(Path(h) for h in _glob.glob(str(base)) if Path(h).is_file())
            if not hits:
                pairs[item] = MISSING
            for h in hits:
                pairs[_harness_label(h)] = _sha256_file(h)
        else:
            pairs[item] = _sha256_file(base) if base.is_file() else MISSING
    return sorted(pairs.items())


def rule_inputs_digest(
    stage_id: str,
    *,
    root: Path | None = None,
    table: StageTable | None = None,
) -> str:
    """规则输入摘要（落进槽的 `rule_inputs_sha256`，用来说清 STALE 的原因）。"""
    body = "\n".join(f"{k}\t{v}" for k, v in rule_input_pairs(stage_id, root=root, table=table))
    return sha256_bytes(body.encode("utf-8"))


def upstream_pairs(
    stage_id: str,
    target: str,
    *,
    state: dict[str, Any],
    table: StageTable,
) -> list[tuple[str, str]]:
    """直接上游同槽的结论摘要：`(上游 id, sha256({status, forced, summary}))`。用**落盘值**。"""
    out: list[tuple[str, str]] = []
    for up in table.stage(stage_id).depends:
        slot = (state.get(up) or {}).get(target) or blank_slot()
        digest = sha256_bytes(_canonical({
            "status": slot.get("status"),
            "forced": bool(slot.get("forced")),
            "summary": slot.get("summary"),
        }))
        out.append((up, digest))
    return out


def fingerprint(
    stage_id: str,
    target: str,
    *,
    root: Path | None = None,
    table: StageTable | None = None,
    state: dict[str, Any] | None = None,
) -> str:
    """阶段 X 在槽 T 的指纹（§6A-2）：闭包产物 + 本阶段规则输入 + 直接上游同槽结论摘要。"""
    if target not in SLOTS:
        raise StageStateError(f"未知槽 {target!r}（只能是 {'/'.join(SLOTS)}）")
    tbl = table or load_stage_table()
    r = root if root is not None else paths.data_root()
    st = state if state is not None else read_state(r, tbl)
    lines = [f"P\t{k}\t{v}" for k, v in fingerprint_inputs(stage_id, root=r, table=tbl)]
    lines += [f"R\t{k}\t{v}" for k, v in rule_input_pairs(stage_id, root=r, table=tbl)]
    lines += [f"U\t{k}\t{v}" for k, v in upstream_pairs(stage_id, target, state=st, table=tbl)]
    return sha256_bytes("\n".join(lines).encode("utf-8"))


# ——————————————————————————— 状态文件 ———————————————————————————


def state_path(root: Path | None = None) -> Path:
    r = root if root is not None else paths.data_root()
    return paths.project_paths(r)["ledger_dir"] / "stages.json"


def gaps_path(root: Path | None, target: str) -> Path:
    """缺口台账按槽分文件：`台账/gaps.<target>.json`（§3A-A1）。"""
    if target not in SLOTS:
        raise StageStateError(f"未知槽 {target!r}")
    r = root if root is not None else paths.data_root()
    return paths.project_paths(r)["ledger_dir"] / f"gaps.{target}.json"


def blank_slot(status_value: str = "PENDING") -> dict[str, Any]:
    return {
        "status": status_value,
        "fingerprint": None,
        "updated_at": None,
        "forced": None,
        "summary": None,
    }


def _normalize(raw: Any, table: StageTable, where: Path) -> dict[str, Any]:
    """落盘文档 → 内存状态 `{阶段: {review: 槽, submission: 槽}}`。v1 / 坏文件 → 硬报错。"""
    if raw is None:
        return {sid: {slot: blank_slot() for slot in SLOTS} for sid in table.ids}
    if not isinstance(raw, dict):
        raise StageStateError(f"状态文件顶层必须是对象：{where}")
    if raw.get("version") != STATE_VERSION:
        raise StateVersionError(
            f"{where} 不是 v2 分槽状态（version={raw.get('version')!r}；切片 1 的单槽 v1 没有 version 字段）。"
            f"请重建项目或运行 migrate_stages.py：\n"
            f"  uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/migrate_stages.py"
        )
    state: dict[str, Any] = {}
    for sid in table.ids:
        entry = raw.get(sid) or {}
        if not isinstance(entry, dict):
            raise StageStateError(f"{where} 里 {sid} 必须是对象")
        slots: dict[str, Any] = {}
        for slot_name in SLOTS:
            s = blank_slot()
            got = entry.get(slot_name) or {}
            if not isinstance(got, dict):
                raise StageStateError(f"{where} 里 {sid}.{slot_name} 必须是对象")
            s.update({k: v for k, v in got.items() if k in SLOT_FIELDS})
            if s.get("status") not in STAGE_STATUSES:
                raise StageStateError(
                    f"{where} 里 {sid}.{slot_name} 的 status={s.get('status')!r} "
                    f"不是 {'/'.join(STAGE_STATUSES)} 之一"
                )
            slots[slot_name] = s
        state[sid] = slots
    return state


def _serialize(state: dict[str, Any]) -> dict[str, Any]:
    doc: dict[str, Any] = {"version": STATE_VERSION}
    for sid, slots in state.items():
        doc[sid] = {
            slot_name: {k: v for k, v in slots[slot_name].items() if k in SLOT_FIELDS}
            for slot_name in SLOTS
        }
    return doc


def read_state(root: Path | None = None, table: StageTable | None = None) -> dict[str, Any]:
    """读 `台账/stages.json`（v2）。文件不存在 → 全 PENDING（只读不写）。v1 → `StateVersionError`。"""
    tbl = table or load_stage_table()
    p = state_path(root)
    raw: Any = None
    if p.exists():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise StageStateError(f"状态文件不是合法 JSON：{p}（{exc}）") from exc
    return _normalize(raw, tbl, p)


def write_state(state: dict[str, Any], root: Path | None = None) -> Path:
    """整份写（锁内 + 原子替换）。读改写请用 `update_state`。"""
    r = root if root is not None else paths.data_root()
    p = state_path(r)
    with store.project_lock(r):
        store.atomic_write_json(p, _serialize(state))
    return p


def update_state(
    root: Path,
    table: StageTable,
    mutate: Callable[[dict[str, Any]], None],
) -> dict[str, Any]:
    """在 `台账/.lock` 内读改写状态文件（§6A-7）。`mutate` 就地改内存状态。"""
    p = state_path(root)

    def fn(raw: Any) -> dict[str, Any]:
        state = _normalize(raw, table, p)
        mutate(state)
        return _serialize(state)

    doc = store.locked_update(p, fn, root=root)
    return _normalize(doc, table, p)


def init_state(root: Path | None = None, table: StageTable | None = None) -> dict[str, Any]:
    """全 PENDING 的 v2 初始状态（`harness_start.py` 建项目时落盘）。"""
    tbl = table or load_stage_table()
    state = {sid: {slot: blank_slot() for slot in SLOTS} for sid in tbl.ids}
    write_state(state, root=root)
    return state


def summarize(result: GateResult, target: str) -> dict[str, Any]:
    """一次 `run()` 的结果摘要，落进 `X[T].summary`。

    - `eligible` = 这次 GateResult 本身无 error/block/gap（§7A-1）；闭包那一半由
      `publication_eligible()` 另算——review 阶段可以带缺口而 PASS，PASS ≠ eligible。
    - **缺口口径与 `GateResult.has_gap` 同一份**（D7 裁决 4）：gap 级 finding 或非空 `gaps`，
      任一都算。`gap = count("gap") + len(gaps)` 是**缺口凭据条数**，不是去重缺口数。
    - `gap_ids` 合并 `Gap.gap_id` 与 gap 级 finding 的 rule，按出现顺序去重。
    """
    gap_ids: list[str] = []
    for name in [g.gap_id for g in result.gaps] + [
        f.rule for f in result.findings if f.severity == "gap"
    ]:
        if name and name not in gap_ids:
            gap_ids.append(name)
    return {
        "target": target,
        "block": result.count("block"),
        "gap": result.count("gap") + len(result.gaps),
        "warn": result.count("warn"),
        "eligible": bool(result.publication_eligible),
        "gap_ids": gap_ids,
        "warn_rules": sorted({f.rule for f in result.findings if f.severity == "warn"}),
    }


# ——————————————————————————— 失效传播 ———————————————————————————


def status(
    *,
    root: Path | None = None,
    table: StageTable | None = None,
    state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """当前有效状态（**纯函数，不落盘**），两槽都重评。

    每槽 T：
    1. `X[T]` 为 PASS 且指纹（闭包产物 + 规则输入 + 直接上游 T 槽结论）≠ 记录 → STALE；
       原因：`rule_inputs_changed`（规则输入摘要也变了）/ `migrated_from_v1:fingerprint_v2`
       （v1 迁来的记录，按 v2 指纹重算对不上）/ `fingerprint_changed`。
    2. 算出的 STALE 与**落盘的** STALE（迁移写的）都作种子，把下游 T 槽原为 PASS 的标 STALE
       （`upstream_stale:<S>`），含 `enabled:false` 节点；祖先不动。
    """
    tbl = table or load_stage_table()
    r = root if root is not None else paths.data_root()
    recorded = state if state is not None else read_state(r, tbl)
    cur = {sid: {slot: dict(recorded[sid][slot]) for slot in SLOTS} for sid in tbl.ids}

    rule_digest_cache: dict[str, str] = {}

    def rule_digest(sid: str) -> str:
        if sid not in rule_digest_cache:
            rule_digest_cache[sid] = rule_inputs_digest(sid, root=r, table=tbl)
        return rule_digest_cache[sid]

    for slot in SLOTS:
        seeds: list[str] = []
        for sid in tbl.ids:
            s = cur[sid][slot]
            if s.get("status") == "STALE":
                seeds.append(sid)
                continue
            if s.get("status") != "PASS":
                continue
            recorded_fp = s.get("fingerprint")
            if recorded_fp and recorded_fp == fingerprint(sid, slot, root=r, table=tbl, state=recorded):
                continue
            s["status"] = "STALE"
            if s.get("rule_inputs_sha256") and s["rule_inputs_sha256"] != rule_digest(sid):
                s["stale_reason"] = "rule_inputs_changed"
            elif s.get("migrated_from_v1"):
                s["stale_reason"] = "migrated_from_v1:fingerprint_v2"
            else:
                s["stale_reason"] = "fingerprint_changed"
            seeds.append(sid)
        for sid in seeds:
            for down in tbl.descendants(sid):
                d = cur[down][slot]
                if d.get("status") == "PASS":
                    d["status"] = "STALE"
                    d["stale_reason"] = f"upstream_stale:{sid}"
    return cur


def slot_eligible(slot: dict[str, Any]) -> bool:
    """单槽自身：当前 PASS、未强制、那次结论本身无 error/block/gap。"""
    return (
        slot.get("status") == "PASS"
        and not slot.get("forced")
        and bool((slot.get("summary") or {}).get("eligible"))
    )


def publication_eligible(
    stage_id: str,
    target: str,
    *,
    root: Path | None = None,
    table: StageTable | None = None,
    current: dict[str, Any] | None = None,
) -> bool:
    """`publication_eligible(X, T)`（§6A-1 / §7A-1）：X 与其必要闭包里每个阶段的 T 槽都 `slot_eligible`。"""
    tbl = table or load_stage_table()
    cur = current if current is not None else status(root=root, table=tbl)
    return all(
        slot_eligible(cur[sid][target])
        for sid in [*tbl.hard_ancestors(stage_id), stage_id]
    )


def eligibility(
    *,
    root: Path | None = None,
    table: StageTable | None = None,
    current: dict[str, Any] | None = None,
) -> dict[str, dict[str, bool]]:
    """`{槽: {阶段: publication_eligible}}`（`harness_run.py status` 用）。"""
    tbl = table or load_stage_table()
    cur = current if current is not None else status(root=root, table=tbl)
    return {
        slot: {sid: publication_eligible(sid, slot, table=tbl, current=cur) for sid in tbl.ids}
        for slot in SLOTS
    }


# ——————————————————————————— 跑阶段 ———————————————————————————


def gate_command(gate: GateSpec, target: str) -> list[str]:
    """闸的子进程命令。**一律 uv**（计划 §1）：系统 python 里没有 jsonschema。

    argv 条目的参数原样排在脚本名后面，runner 再统一追加 `--target <T> --json`。
    """
    argv = gate_argv(gate)
    return [
        "uv", "run", "--python", "3.12",
        "--with-requirements", "requirements.txt",
        "python", f"lib/scripts/{argv[0]}", *argv[1:],
        "--target", target, "--json",
    ]


def missing_products(stage: Stage, root: Path) -> list[str]:
    """本阶段声明的**非 glob** 产物里，盘上不存在的那些（`product_missing`）。

    glob 产物（`evidence/data/*`、`台账/reviews/preflight_*.json`）命中 0 个不在此列：
    「几个才算够」由闸自己判（§7A-2：空 glob 不算缺失）。只看本阶段的产物，不看祖先的。
    """
    return [rel for rel in stage.products if not _is_glob(rel) and not (root / rel).is_file()]


def _run_builder(script: str, root: Path, *, timeout: int = 600, target: str | None = None) -> int:
    """跑一个构建器（闸前或 PASS 后置），返回退出码。脚本不存在 → 127（该切片未交付）。

    `--target` 透传（2D 裁决 6 / 计划 §10-6）：构建器可据此决定 review/final 行为。"""
    if not (paths.HARNESS_ROOT / "lib" / "scripts" / script).exists():
        return 127
    argv = ["uv", "run", "--python", "3.12", "--with-requirements", "requirements.txt",
            "python", f"lib/scripts/{script}", "--json"]
    if target:
        argv += ["--target", target]
    proc = subprocess.run(
        argv,
        cwd=str(paths.HARNESS_ROOT),
        env=_gate_env(root),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return proc.returncode


def run_post_pass_builders(stage: Stage, root: Path, target: str | None = None) -> dict[str, int]:
    """阶段 PASS 后依次跑阶段表 `post_pass_builders` 里的构建器，返回 `{脚本名: 退出码}`。"""
    return {script: _run_builder(script, root, target=target) for script in stage.post_pass_builders}


def run_pre_gate_builders(stage: Stage, root: Path, target: str | None = None) -> dict[str, int]:
    """跑闸之前依次跑阶段表 `pre_gate_builders` 里的构建器（计划 §9-2），返回 `{脚本名: 退出码}`。"""
    return {script: _run_builder(script, root, target=target) for script in stage.pre_gate_builders}


@dataclass
class RunOutcome:
    """一次 `run()` 的全部结果。`exit_code` 是最坏闸码，也是 `harness_run.py` 的退出码。"""

    stage_id: str
    target: str
    status: str
    exit_code: int
    result: GateResult
    gate_codes: dict[str, int] = field(default_factory=dict)
    forced: dict[str, Any] | None = None
    fingerprint: str | None = None
    gaps_path: Path | None = None
    ran_gates: bool = False
    #: PASS 后置构建器的退出码（`{脚本名: rc}`）。非 0 要看得见：静默失败等于没跑。
    builders: dict[str, int] = field(default_factory=dict)
    #: 本阶段声明的**非 glob** 产物里盘上找不到的那些（`product_missing` 的现场）。
    missing: list[str] = field(default_factory=list)
    #: 跑闸前在锁内被刷新（superseded/invalidated）的审查记录 id（§7G-17，2B 实现）。
    refreshed_records: list[str] = field(default_factory=list)
    #: `输出/证据缺口清单.<T>.md`（S2.5 及之后每次 run 后写）；写失败时 `gap_report_error` 说原因。
    gap_report: Path | None = None
    gap_report_error: str | None = None


def _gate_env(root: Path) -> dict[str, str]:
    env = dict(os.environ)
    env[paths.ENV_VAR] = str(root)  # 子进程一律吃 SCI_PROJECT，不碰 .current_project
    return env


def _run_one_gate(
    gate: GateSpec,
    target: str,
    root: Path,
    *,
    timeout: int = 600,
) -> tuple[int, GateResult]:
    label = gate_label(gate)
    script_name = gate_argv(gate)[0]
    script = paths.HARNESS_ROOT / "lib" / "scripts" / script_name
    if not script.exists():
        # 阶段表里列了闸、盘上却没有这个文件：**报错，不跳过**（「没查」不是「没问题」）。
        return 2, GateResult(
            target=target,  # type: ignore[arg-type]
            execution_status="error",
            findings=[
                Finding(
                    file="assets/contracts/阶段表.json",
                    line=0,
                    rule="gate_missing",
                    severity="block",
                    message=f"阶段表里列了闸 {label}，但 lib/scripts/{script_name} 不存在（该切片未实施？）",
                    extra={"gate": label},
                )
            ],
        )
    proc = subprocess.run(
        gate_command(gate, target),
        cwd=str(paths.HARNESS_ROOT),
        env=_gate_env(root),
        capture_output=True,
        text=True,
        timeout=timeout,
    )

    def invalid(message: str, **extra: Any) -> tuple[int, GateResult]:
        return 2, GateResult(
            target=target,  # type: ignore[arg-type]
            execution_status="error",
            findings=[
                Finding(
                    file=f"lib/scripts/{script_name}",
                    line=0,
                    rule="gate_output_invalid",
                    severity="block",
                    message=message,
                    extra={"gate": label, "returncode": proc.returncode, **extra},
                )
            ],
        )

    try:
        payload = json.loads(proc.stdout)
    except Exception as exc:  # noqa: BLE001 —— 输出不可解析 = 执行错误，归一为 2
        return invalid(
            f"闸 {label} 的 --json 输出读不出来（{type(exc).__name__}: {exc}）；"
            f"rc={proc.returncode} stderr={proc.stderr.strip()[:400]}"
        )

    # D6 裁决 11：**先严格过 schema，再谈结果**——缺字段不许被补成成功。
    errors = _gate_result_schema_errors(payload)
    if errors:
        return invalid(
            f"闸 {label} 的 --json 输出不过 gate_result.schema.json："
            f"{'；'.join(errors[:5])}。缺字段不许被补成成功——补出来的是「没查」，不是「没问题」",
            schema_errors=errors[:5],
        )
    if payload.get("target") != target:
        return invalid(
            f"闸 {label} 按 --target {target} 调用，返回的却是 target={payload.get('target')!r} 的结果："
            f"目标不一致就不是本次的结论（review 的通过不能当 submission 的通过用）",
            reported_target=payload.get("target"),
        )

    try:
        result = GateResult(
            target=payload["target"],
            execution_status=payload["execution_status"],
            findings=[Finding(**f) for f in payload["findings"]],
            gaps=[Gap(**g) for g in payload["gaps"]],
        )
    except Exception as exc:  # noqa: BLE001
        return invalid(f"闸 {label} 的输出过了 schema 却装不进 GateResult（{type(exc).__name__}: {exc}）")

    # D6 裁决 11：退出码 ∉ {0,1,2} 一律归一为 2（负数 = 被信号杀掉）。
    if proc.returncode not in (0, 1, 2):
        result.add(
            Finding(
                file=f"lib/scripts/{script_name}",
                line=0,
                rule="gate_output_invalid",
                severity="block",
                message=(
                    f"闸 {label} 的退出码是 {proc.returncode}（不在 0/1/2 里）：进程没有正常走完协议"
                    f"（负数 = 被信号杀掉）。归一为执行错误；stderr={proc.stderr.strip()[:200]}"
                ),
                extra={"gate": label, "returncode": proc.returncode},
            )
        )
        return 2, result

    return proc.returncode, result


def _gate_result_schema_errors(payload: Any) -> list[str]:
    """子进程输出过 `gate_result.schema.json`，返回错误描述（空 = 过了）。"""
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012

    schemas = paths.schemas_dir()
    resources = []
    for name in ("$defs.schema.json", "gate_result.schema.json"):
        contents = json.loads((schemas / name).read_text(encoding="utf-8"))
        resources.append(
            (contents["$id"], Resource.from_contents(contents, default_specification=DRAFT202012))
        )
    registry = Registry().with_resources(resources)
    root = json.loads((schemas / "gate_result.schema.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator({"$ref": root["$id"]}, registry=registry)
    return [
        f"{list(e.path) or '(顶层)'}: {e.message}"
        for e in sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
    ]


def _refresh_review_records(root: Path, target: str) -> list[str]:
    """跑闸前在 `台账/.lock` 内刷新审查记录状态（§7G-17；实现在 2B 的 `review_core.verdict`）。

    `--check` 类闸只读；审查记录的 `superseded/invalidated` 持久化只由 runner 在锁内做。
    延迟导入：`review_core` 可能反过来用 `core.*`，放在模块顶层会循环导入。
    """
    from review_core import verdict

    with store.project_lock(root):
        return list(verdict.refresh_records(root, target))


def _gap_report_applies(stage_id: str, table: StageTable) -> bool:
    """S2.5 起（按阶段表顺序）每次 run 后写缺口清单（§3A-A2）。表里没有 S2_5 → 不写。"""
    if "S2_5" not in table.ids:
        return False
    return table.index(stage_id) >= table.index("S2_5")


def run(
    stage_id: str,
    target: str = "review",
    *,
    root: Path | None = None,
    table: StageTable | None = None,
    force: bool = False,
    reason: str | None = None,
    write: bool = True,
) -> RunOutcome:
    """跑阶段 X 的 T 槽：查同槽上游 → 刷新审查记录 → 跑闸 → 落缺口 → 后置构建 → 查产物 → 落状态。

    - `enabled:false` → `block stage_not_enabled`，退 2，**不动状态文件**。
    - 同槽硬上游未 PASS → `block upstream_not_passed`（不跑闸）；带 `--force --reason` →
      每个未 PASS 的上游记 `warn upstream_forced`，本阶段记 **gap `forced_upstream:<X>`**
      （强制过的结论不可发表），`{reason, at}` 写进 `X[T].forced`。
    - 必要闭包内同槽上游被强制过 → gap `forced_upstream:<S>`；闭包内同槽上游 `summary.gap>0`
      → gap `upstream_gap:<S>`。`upstream_target_mismatch` 已废止（同槽要求取代它）。
    - `soft_depends` 未 PASS → `warn upstream_not_implemented`（v2 阶段表已无软依赖，保留给自造表）。
    - 0/1 → PASS 并写指纹；2 → FAIL。
    """
    if target not in SLOTS:
        raise StageStateError(f"未知 target {target!r}（只能是 {'/'.join(SLOTS)}）")
    tbl = table or load_stage_table()
    stage = tbl.stage(stage_id)
    r = root if root is not None else paths.data_root()
    if force and not (reason or "").strip():
        raise StageStateError("--force 必须同时给 --reason：越过闸而不留理由，等于把闸关了")

    result = GateResult(target=target)  # type: ignore[arg-type]

    if not stage.enabled:
        result.add(
            Finding(
                file="assets/contracts/阶段表.json",
                line=0,
                rule="stage_not_enabled",
                severity="block",
                message=f"阶段 {stage.id}（{stage.name}）在阶段表里是 enabled:false —— 本切片未实施",
                extra={"stage": stage.id},
            )
        )
        return RunOutcome(
            stage_id=stage.id,
            target=target,
            status=read_state(r, tbl)[stage.id][target].get("status", "PENDING"),
            exit_code=exit_code(result, target),
            result=result,
        )

    current = status(root=r, table=tbl)
    forced: dict[str, Any] | None = None

    for up in stage.hard_depends:
        up_status = current[up][target].get("status")
        if up_status == "PASS":
            continue
        if force:
            forced = {"reason": reason, "at": datetime.now().isoformat(timespec="seconds")}
            result.add(
                Finding(
                    file="台账/stages.json",
                    line=0,
                    rule="upstream_forced",
                    severity="warn",
                    message=f"上游 {up} 的 {target} 槽状态 {up_status}，已用 --force 越过；理由：{reason}",
                    extra={"stage": stage.id, "upstream": up, "upstream_status": up_status,
                           "target": target, "forced": True},
                )
            )
        else:
            result.add(
                Finding(
                    file="台账/stages.json",
                    line=0,
                    rule="upstream_not_passed",
                    severity="block",
                    message=(
                        f"上游 {up}（{tbl.stage(up).name}）的 {target} 槽状态是 {up_status}，不是 PASS；"
                        f"先跑 harness_run.py run {up} --target {target}"
                        f"（两个目标是两个独立状态：review 的 PASS 不算 submission 的 PASS），"
                        f"或 --force --reason \"…\" 越过（只能诊断，结论不可发表）"
                    ),
                    extra={"stage": stage.id, "upstream": up, "upstream_status": up_status,
                           "target": target},
                )
            )

    def add_forced_gap(forced_stage: str, why: str) -> None:
        result.add_gap(
            Gap(
                gap_id=f"forced_upstream:{forced_stage}",
                blocked_claims=[],
                closing_condition=(
                    f"让 {forced_stage}（{tbl.stage(forced_stage).name}）的上游在 {target} 槽 PASS 后，"
                    f"去掉 --force 重跑 {forced_stage} --target {target}"
                ),
                owner="opus",
                status="open",
            )
        )
        result.add(
            Finding(
                file="台账/stages.json", line=0, rule="forced_upstream", severity="gap",
                message=why,
                extra={"stage": stage.id, "forced_stage": forced_stage, "target": target},
            )
        )

    if forced is not None:
        add_forced_gap(
            stage.id,
            f"{stage.id} 本次以 --force 越过了未 PASS 的上游：--force 只能诊断，"
            f"这次结论不可发表（§6A-1），下游会记 forced_upstream:{stage.id}",
        )

    for up in tbl.hard_ancestors(stage.id):
        if current[up][target].get("forced"):
            add_forced_gap(
                up,
                f"必要闭包里的 {up} 在 {target} 槽是 --force 跑出来的：强制过的上游不可发表，"
                f"本阶段资格随之为 false（§6A-1）",
            )

    # 资格按**依赖闭包**汇总（D6 裁决 1），只看**同槽**（§3A-A1）。
    for up in tbl.ancestors(stage.id):
        if not tbl.stage(up).enabled:
            continue  # 未实施的节点由 soft_depends 的 upstream_not_implemented 负责
        summary = current[up][target].get("summary") or {}
        if summary.get("gap"):
            gap_id = f"upstream_gap:{up}"
            result.add_gap(
                Gap(
                    gap_id=gap_id,
                    blocked_claims=[],
                    closing_condition=(
                        f"闭合 {up}（{tbl.stage(up).name}）在 {target} 槽的 {summary['gap']} 条缺口凭据"
                        f"（{'、'.join(summary.get('gap_ids') or []) or f'见 台账/gaps.{target}.json'}）后重跑 {up}"
                    ),
                    owner="研究团队（证据核验）",
                    status="open",
                )
            )
            result.add(
                Finding(
                    file="台账/stages.json", line=0, rule="upstream_gap", severity="gap",
                    message=(
                        f"上游 {up} 在 {target} 槽最近一次结论带 {summary['gap']} 条研究缺口凭据："
                        f"缺口不会因为下游闸绿了就闭合（依赖闭包汇总，设计稿 §1.1）"
                    ),
                    extra={"stage": stage.id, "upstream": up, "target": target,
                           "gap_ids": summary.get("gap_ids") or []},
                )
            )

    for soft in stage.soft_depends:
        if current[soft][target].get("status") != "PASS":
            result.add(
                Finding(
                    file="assets/contracts/阶段表.json",
                    line=0,
                    rule="upstream_not_implemented",
                    severity="warn",
                    message=(
                        f"软上游 {soft}（{tbl.stage(soft).name}）的 {target} 槽未 PASS"
                        f"（enabled={tbl.stage(soft).enabled}）；不阻断 {stage.id}，但这一环的检查没有做"
                    ),
                    extra={"stage": stage.id, "upstream": soft, "target": target},
                )
            )

    if result.has_block:
        # 上游没过就不跑闸：闸跑出来的「通过」会被人读成「这个阶段没问题」。
        code = exit_code(result, target)
        outcome = RunOutcome(
            stage_id=stage.id, target=target, status="FAIL", exit_code=code,
            result=result, forced=forced,
        )
        if write:
            _persist(outcome, root=r, table=tbl)
            _write_gap_report(outcome, root=r, table=tbl)
        return outcome

    refreshed: list[str] = []
    pre_builders: dict[str, int] = {}
    if write:
        refreshed = _refresh_review_records(r, target)
        # 闸前构建器（计划 §9-2）：顺序 refresh_records → pre_gate_builders → gates。
        pre_builders = run_pre_gate_builders(stage, r, target)
        for script, rc in pre_builders.items():
            if rc == 1:
                result.add(Finding(file=f"lib/scripts/{script}", line=0, rule="builder_warned", severity="warn",
                                   message=f"闸前构建器 {script} 退 1（提示级）", extra={"stage": stage.id, "rc": rc, "phase": "pre_gate"}))
            elif rc != 0:
                result.add(Finding(file=f"lib/scripts/{script}", line=0, rule="builder_failed", severity="block",
                                   message=f"闸前构建器 {script} 退 {rc}：本阶段的闸前产物没做出来，不跑闸、阶段判 FAIL", extra={"stage": stage.id, "rc": rc, "phase": "pre_gate"}))
        if result.has_block:
            code = exit_code(result, target)
            outcome = RunOutcome(stage_id=stage.id, target=target, status="FAIL", exit_code=code,
                                 result=result, forced=forced, builders=dict(pre_builders))
            _persist(outcome, root=r, table=tbl)
            _write_gap_report(outcome, root=r, table=tbl)
            return outcome

    gate_codes: dict[str, int] = {}
    worst = 0
    for gate in stage.gates:
        code, gate_result = _run_one_gate(gate, target, r)
        gate_codes[gate_label(gate)] = code
        # 每个子进程码**先各自归一**再取最坏（D6 裁决 11）。
        worst = max(worst, code if code in (0, 1, 2) else 2)
        for f in gate_result.findings:
            result.add(f)
        for g in gate_result.gaps:
            result.add_gap(g)
        if gate_result.execution_status == "error":
            result.execution_status = "error"

    worst = max(worst, exit_code(result, target))
    stage_status = "PASS" if worst in (0, 1) else "FAIL"

    outcome = RunOutcome(
        stage_id=stage.id,
        target=target,
        status=stage_status,
        exit_code=worst,
        result=result,
        gate_codes=gate_codes,
        forced=forced,
        ran_gates=True,
        refreshed_records=refreshed,
    )

    # §6A-6：**先**把本次缺口落进 `台账/gaps.<T>.json`，再跑后置构建器——构建器
    # （S6 的 build_review_pdf → build_gap_report）读的正是这份缺口台账。
    if write:
        outcome.gaps_path = write_gaps(outcome, root=r)

    if stage_status == "PASS":
        if write:
            outcome.builders = {**pre_builders, **run_post_pass_builders(stage, r, target)}
            for script, rc in outcome.builders.items():
                # rc==1 是构建器自己的提示级（如 claims_already_frozen）→ warn；其余非 0 → block。
                if rc == 1:
                    result.add(Finding(file=f"lib/scripts/{script}", line=0, rule="builder_warned", severity="warn",
                                       message=f"后置构建器 {script} 退 1（提示级），阶段照常 PASS",
                                       extra={"stage": stage.id, "rc": rc}))
                elif rc != 0:
                    result.add(Finding(file=f"lib/scripts/{script}", line=0, rule="builder_failed", severity="block",
                                       message=f"后置构建器 {script} 退 {rc}：本阶段产物没做出来，阶段判 FAIL"
                                               + ("（脚本不存在：该切片未交付）" if rc == 127 else ""),
                                       extra={"stage": stage.id, "rc": rc}))
        outcome.missing = missing_products(stage, r)
        for rel in outcome.missing:
            result.add(
                Finding(
                    file=rel,
                    line=0,
                    rule="product_missing",
                    severity="block",
                    message=(
                        f"阶段 {stage.id}（{stage.name}）的闸全过了，但声明的产物 {rel} 不在盘上："
                        f"闸通过不等于东西做出来了。先跑对应的 build_*.py 再重跑本阶段"
                    ),
                    extra={"stage": stage.id, "product": rel},
                )
            )
    # D6 裁决 12：后置构建器与产物检查之后**无条件**经 protocol.exit_code 重算。
    worst = max(worst, exit_code(result, target))
    outcome.exit_code = worst
    outcome.status = "PASS" if worst in (0, 1) else "FAIL"

    if write:
        _persist(outcome, root=r, table=tbl)
        _write_gap_report(outcome, root=r, table=tbl)
    return outcome


def _persist(outcome: RunOutcome, *, root: Path, table: StageTable) -> None:
    """锁内读改写 `台账/stages.json`，**只写 `X[T]`**（§3A-A1）。

    PASS ⇒ `fingerprint`、`summary` 非 null 且 `summary.target == T`（§7A-3 schema 约束）。
    指纹在锁内、用锁内读到的上游槽算，排在所有产物落盘之后，否则刚写的产物会让本阶段当场 STALE。
    """
    sid, target = outcome.stage_id, outcome.target
    rule_digest = rule_inputs_digest(sid, root=root, table=table)
    now = datetime.now().isoformat(timespec="seconds")

    def mutate(state: dict[str, Any]) -> None:
        slot = blank_slot(outcome.status)
        slot["updated_at"] = now
        slot["forced"] = outcome.forced
        slot["summary"] = summarize(outcome.result, target)
        slot["rule_inputs_sha256"] = rule_digest
        slot["fingerprint"] = (
            fingerprint(sid, target, root=root, table=table, state=state)
            if outcome.status == "PASS" else None
        )
        state[sid][target] = slot

    new_state = update_state(root, table, mutate)
    outcome.fingerprint = new_state[sid][target]["fingerprint"]


def write_gaps(outcome: RunOutcome, *, root: Path) -> Path:
    """缺口台账由 **runner** 落盘到 `台账/gaps.<T>.json`（锁内读改写 + 原子替换）。

    **按阶段汇总，不是按次覆盖**：每条缺口打上 `extra.stage`；重跑某阶段只换掉该阶段的那几条。
    它不是放行真源——放行只看闸的 gate_result 与闭包资格。
    """
    p = gaps_path(root, outcome.target)

    def fn(old: Any) -> dict[str, Any]:
        kept: list[dict[str, Any]] = []
        if isinstance(old, dict):
            kept = [
                g for g in old.get("gaps", [])
                if isinstance(g, dict) and (g.get("extra") or {}).get("stage") != outcome.stage_id
            ]
        mine = []
        for g in outcome.result.gaps:
            item = g.to_json()
            item["extra"] = {**item.get("extra", {}), "stage": outcome.stage_id}
            mine.append(item)
        return {
            "version": 2,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "target": outcome.target,
            "generated_by": f"harness_run.py run {outcome.stage_id} --target {outcome.target}",
            "gaps": kept + mine,
            "note": (
                f"由 runner 按阶段汇总（每条带 extra.stage），只含 {outcome.target} 槽；"
                f"输出/证据缺口清单.{outcome.target}.md 由它生成。放行只看闸的 gate_result 与闭包资格。"
            ),
        }

    try:
        store.locked_update(p, fn, root=root)
    except store.LockTimeout:
        raise                               # 拿不到锁不是「文件坏了」，不许走下面的重写
    except store.StoreError:
        # 坏了的缺口台账（不是合法 JSON）就重写；它不是放行真源，不值得为它中断一次 run。
        with store.project_lock(root):
            store.atomic_write_json(p, fn(None))
    return p


def _write_gap_report(outcome: RunOutcome, *, root: Path, table: StageTable) -> None:
    """S2.5 及之后：每次 run 后写 `输出/证据缺口清单.<T>.md`。失败不改判定，但要看得见。"""
    if not _gap_report_applies(outcome.stage_id, table):
        return
    from core import gap_report

    try:
        outcome.gap_report = gap_report.write_report(root, outcome.target, table=table)
    except Exception as exc:  # noqa: BLE001 —— 清单不是放行真源；失败记下来由 harness_run 亮出
        outcome.gap_report_error = f"{type(exc).__name__}: {exc}"
