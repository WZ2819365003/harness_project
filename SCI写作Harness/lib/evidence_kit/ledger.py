#!/usr/bin/env python3
"""证据台账：构建（`build_ledger`）与**只读**三层核验（`check_ledger`）的全部逻辑。

计划 §3.4 + §7 修订。三层的分工：

| 层 | 查什么 | 规则名（计划 §7 定稿） |
|---|---|---|
| 来源层 | 文件在不在、sha 对不对、selector 唯一命中、`original_repr` 逐字符 | `source_missing` `source_sha_mismatch` `selector_no_match` `selector_ambiguous` `original_repr_mismatch` |
| 计算层 | 用**上游 `exact_value`** 重算；`value_kind` 与 `fn` 是否匹配 | `computation_mismatch` `value_kind_mismatch` |
| 表达层 | `allowed_views` × `value_kind` 相容、`baseline_id` 必须有 `better`、传播状态 | `view_not_allowed` `missing_better` `status_propagation_error` |

D6 修复轮补的（裁决 2/3/4/6/7/10）：`ledger_schema_invalid` `spec_ledger_mismatch`
`dependency_mismatch` `source_outside_data_dir` `invalid_verification_record`
`evidence_tex_mismatch`（全部 block）。`verification_scope_incomplete`(warn) 已被
`invalid_verification_record`(block) 取代——同一条记录在一个闸里无效、在另一个闸里
被算进主张覆盖，等于没有判定（Codex 实测的假绿路径 10）。

两个值（计划 §7-5）：

- `exact_value` —— 未量化的规范值。来源条目 = `original_repr` 归一化；计算条目 = 全精度结果。
  **派生计算与重算一律读它**，不读 `raw_value`。
- `raw_value`   —— 按 `precision` `ROUND_HALF_EVEN` 量化后的值，给人看、给视图再量化。

**显示精度 ≠ 计算精度**：`0.10004` 与 `0.10049` 的 3 位显示都是 `0.100`，计算层按
`Decimal` 判不一致。显示舍入只在表达层最后校验，绝不参与计算层比较。

**状态**：`quarantined > pending > verified`；派生条目的状态 = 上游与自身中最差者
（「派生不洗上游」）。`computation` 记录由构建器自动写（`who: build_ledger`），
`source` 从上游继承——**平台返回过此分数只算 source**，不会自己变成 computation。

D8 修复轮补的（裁决 1）：继承 `source` 记录**只由 `build_ledger` 按实际依赖生成**，
`inherited_from` == 依赖键里拥有有效 source 记录的上游。spec 里写 `inherited_from`
→ `spec_ledger_mismatch`；台账里的继承记录与重推不符、或指向不存在 / 无有效 source
的键 → `invalid_verification_record`。D7 只问「标记非不非空」，于是
`inherited_from: ["DOES_NOT_EXIST"]` 就把一条没有材料的人工记录洗成了合法继承。
"""
from __future__ import annotations

import csv
import copy
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable, Mapping, Sequence

from core.paths import HARNESS_ROOT, schemas_dir
from core.protocol import Finding

from . import metrics
from .metrics import (
    MetricError,
    Table,
    format_decimal,
    quantize,
    to_decimal,
    to_ratio,
)

__all__ = [
    "LedgerError",
    "STATUS_ORDER",
    "worst_status",
    "sha256_file",
    "sha256_bytes",
    "read_table",
    "select_rows",
    "topo_order",
    "BuildResult",
    "build_ledger",
    "render_view",
    "default_view",
    "parse_view",
    "verify_ledger",
    "validate_against_schema",
    "schema_errors",
    "allowed_view_names",
    "expression_key_dependencies",
    "entry_dependencies",
    "referenced_files",
    "outside_data_dir",
    "material_digests",
    "source_digests",
    "record_invalid_reason",
    "is_builder_computation",
    "is_inherited_source",
    "valid_verification_records",
    "inheritable_upstream",
    "DerivedVerification",
    "derive_verification",
    "verification_record_mismatches",
    "spec_field_mismatches",
    "INHERITED_FROM",
    "DATA_DIR",
    "entry_form",
    "harness_version",
    "PENDING_SCHEMA_EXTENSIONS",
]

LEDGER_VERSION = 1
BUILDER = "build_ledger"

#: 继承来的 `source` 核验记录上的标记字段（D7 裁决 2/3）。只由 `build_ledger` 写。
INHERITED_FROM = "inherited_from"

#: 传播序：数字越大越差。派生状态 = 上游与自身中最差者。
STATUS_ORDER = {"verified": 0, "pending": 1, "quarantined": 2}

#: 各 kind 晋级 `verified` 的最低核验范围（设计稿 §3.2 的表）。
MIN_SCOPES: dict[str, frozenset[str]] = {
    "numeric": frozenset({"source", "computation"}),
    "derivation": frozenset({"derivation_checked"}),
    "algorithm": frozenset({"implementation_located"}),
    "resource": frozenset({"resource_located"}),
}

#: 各 kind 允许出现的核验范围；不相容的记录不计入晋级，并记 block
#: `invalid_verification_record`（D6 裁决 10）。
ALLOWED_SCOPES: dict[str, frozenset[str]] = {
    "numeric": frozenset({"source", "computation", "generalization"}),
    "derivation": frozenset({"derivation_checked"}),
    "algorithm": frozenset({"implementation_located"}),
    "resource": frozenset({"resource_located"}),
}

#: MVP 限定的来源目录（D6 裁决 6）。`source.path` 与 `expression.args.file` 都相对
#: 项目的 `evidence/`，所以「在 `evidence/data/` 里」= 相对路径的第一段是 `data`。
#:
#: 为什么要限定：S1 的指纹展开的是阶段表里声明的产物（`evidence/data/*` 在列），
#: 声明到 `evidence/predictions/` 之类目录的来源文件改了不会让 S1 失效——
#: 数据一换、台账照旧 PASS。限定目录是 MVP 切片里最省事又不留洞的那个选项。
DATA_DIR = "data"

#: `build_ledger` 负责补/改写的字段：它们不参与「以 spec 为声明真源」的逐字段比对。
#: `source` 另行逐子字段比（builder 只补 `sha256` / `original_repr`）。
BUILDER_WRITTEN_FIELDS: frozenset[str] = frozenset(
    {"status", "verification_records", "source", "raw_value", "exact_value", "computed_by"}
)

#: spec 声明、builder 逐字抄进 ledger 的字段（`ledger_spec.schema.json#/$defs/entry_properties`）。
DECLARED_FIELDS: tuple[str, ...] = (
    "key", "kind", "label", "quarantine_reason", "statement",
    "metric_id", "experiment_id", "baseline_id", "dataset_id", "split_id", "better",
    "unit", "value_kind", "allowed_views", "precision", "aggregation",
    "derived_from", "expression", "note",
)

#: `source` 里由人声明的子字段（`sha256` / `original_repr` 是 builder 补的）。
DECLARED_SOURCE_FIELDS: tuple[str, ...] = ("path", "selector", "read_options", "note")

_SHA_RE = re.compile(r"^[0-9a-f]{64}$")

#: `value_kind` → 允许的视图族（计划 §7-3：`percentage_point` 只允许 decimal_N）。
VIEW_RULES: dict[str, frozenset[str]] = {
    "value": frozenset({"decimal"}),
    "ratio": frozenset({"decimal", "percent"}),
    "percent": frozenset({"decimal", "percent"}),
    "percentage_point": frozenset({"decimal"}),
    "count": frozenset({"decimal", "int"}),
}


class LedgerError(RuntimeError):
    """台账不可恢复的错误 → `execution_status=error` → 两目标都 2。"""


# ——————————————————————— schema ———————————————————————

#: **待 fable 落进 `assets/schemas/` 的 schema 扩展**：`{schema 文件名: (说明, …)}`。
#: 机制：某条已裁决、但还没落进磁盘 schema 的扩展，在这里登记说明、在 `_SCHEMA_PATCHES`
#: 里给出补丁函数，`_registry()` 只在**内存副本**上补；磁盘 schema 一字不动，fable 落盘后删掉
#: 登记即可。切片 1 登记的三条（`nrows`、`inherited_from`、`exact_value`）都已落盘
#: （切片 2 §3A-A3 清理），当前没有待落盘的扩展。
PENDING_SCHEMA_EXTENSIONS: dict[str, tuple[str, ...]] = {}

#: 与 `PENDING_SCHEMA_EXTENSIONS` 配对的补丁函数（就地改内存副本）。只对登记了的文件生效。
_SCHEMA_PATCHES: dict[str, Callable[[dict], None]] = {}

_SCHEMA_FILES = (
    "$defs.schema.json",
    "gate_result.schema.json",
    "ledger_spec.schema.json",
    "ledger.schema.json",
    "claims.schema.json",
    "method_facts.schema.json",
    "assertions.schema.json",
    "gaps.schema.json",
)


def _patch_schema(name: str, contents: dict) -> dict:
    """对登记在 `PENDING_SCHEMA_EXTENSIONS` 里的 schema 打内存补丁；没登记的原样返回。"""
    patch = _SCHEMA_PATCHES.get(name)
    if patch is not None and name in PENDING_SCHEMA_EXTENSIONS:
        patch(contents)
    return contents


def _registry():
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012

    resources = []
    for name in _SCHEMA_FILES:
        contents = json.loads((schemas_dir() / name).read_text(encoding="utf-8"))
        contents = _patch_schema(name, contents)
        resources.append(
            (contents["$id"], Resource.from_contents(contents, default_specification=DRAFT202012))
        )
    return Registry().with_resources(resources)


def schema_errors(instance: Any, schema_name: str) -> list[tuple[list[Any], str]]:
    """过 schema，返回 `[(路径, 消息), …]`（空 = 过了）。**不抛异常**。

    `check_ledger` 要把「产物结构不合法」报成 `block ledger_schema_invalid` 而不是
    `execution_status=error`：台账缺 `source.sha256` 是可修的内容问题，不是闸跑不起来。
    """
    from jsonschema import Draft202012Validator

    contents = json.loads((schemas_dir() / schema_name).read_text(encoding="utf-8"))
    validator = Draft202012Validator({"$ref": contents["$id"]}, registry=_registry())
    errs = sorted(validator.iter_errors(instance), key=lambda e: list(e.path))
    return [(list(e.path), e.message) for e in errs]


def validate_against_schema(instance: Any, schema_name: str, *, what: str) -> None:
    """过 schema，不过就 `LedgerError`（→ error → 2）。"""
    errors = schema_errors(instance, schema_name)
    if errors:
        detail = "\n".join(f"  {path}: {msg}" for path, msg in errors[:10])
        raise LedgerError(f"{what} 不过 {schema_name}：\n{detail}")


# ——————————————————————— 小工具 ———————————————————————

def harness_version() -> str:
    try:
        return (HARNESS_ROOT / "VERSION").read_text(encoding="utf-8").splitlines()[0].strip()
    except OSError:
        return "unknown"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def worst_status(*statuses: str) -> str:
    """传播序里最差的那个。没有输入就是 `verified`。"""
    worst = "verified"
    for s in statuses:
        if STATUS_ORDER.get(s, 1) > STATUS_ORDER[worst]:
            worst = s if s in STATUS_ORDER else "pending"
    return worst


def read_table(path: Path, read_options: Mapping[str, Any] | None = None) -> Table:
    """读 CSV。`read_options.comment_prefix` 的说明行在**认表头之前**就被丢掉——
    真实素材的 CSV 常带 `#` 说明行，不声明就会把注释当表头。"""
    opts = dict(read_options or {})
    encoding = opts.get("encoding", "utf-8-sig")
    delimiter = opts.get("delimiter", ",")
    comment = opts.get("comment_prefix")
    try:
        text = path.read_text(encoding=encoding)
    except OSError as exc:
        raise LedgerError(f"读不了来源文件 {path}：{exc}") from exc
    lines = text.splitlines()
    if comment:
        lines = [ln for ln in lines if not ln.lstrip().startswith(comment)]
    rows: Table = []
    for raw in csv.DictReader(lines, delimiter=delimiter):
        row = {
            (k or "").strip(): ("" if v is None else v)
            for k, v in raw.items()
            if k is not None
        }
        if any(v.strip() for v in row.values()):
            rows.append(row)
    return rows


def select_rows(table: Table, row_selector: Mapping[str, str]) -> list[dict[str, str]]:
    """行键逐字符匹配（不做数值归一：`'5'` 与 `'5.0'` 不是同一行）。"""
    hits = []
    for row in table:
        if all(row.get(col, None) == want for col, want in row_selector.items()):
            hits.append(row)
    return hits


def entry_form(entry: Mapping[str, Any]) -> str:
    """条目的四种形态：`derived` / `file_calc` / `source_cell` / `asset`（非数值）。"""
    if entry.get("kind") != "numeric":
        return "asset"
    if "derived_from" in entry:
        return "derived"
    if "expression" in entry:
        return "file_calc"
    return "source_cell"


def allowed_view_names(entry: Mapping[str, Any]) -> list[str]:
    """一条台账的**有效视图集合**——生成器与检查器共用这一个函数（D6 裁决 13）。

    `default` 是 `allowed_views[0]` 的别名，`delta` 只给有 `baseline_id` 的条目自动生成。
    两边各写一份的后果是实测过的：`\\EVd{k}` 与 `\\EV[delta]{k}` 按宏定义完全等价，
    生成器给 delta 生成了宏，检查器却只查 `allowed_views`，于是等价写法被误阻断。
    """
    views = ["default"]
    for v in entry.get("allowed_views") or []:
        if v not in views:
            views.append(v)
    if entry.get("baseline_id") and "delta" not in views:
        views.append("delta")
    return views


# ——————————————————————— 依赖与来源目录 ———————————————————————

def expression_key_dependencies(entry: Mapping[str, Any]) -> list[str]:
    """`expression.args` 里 `key:<键>` 形参**实际**引用的上游键（保持声明顺序、去重）。"""
    expr = entry.get("expression")
    if not isinstance(expr, Mapping):
        return []
    args = expr.get("args") or {}
    if not isinstance(args, Mapping):
        return []
    keys: list[str] = []
    for raw in args.values():
        if isinstance(raw, str) and raw.startswith(metrics.KEY_PREFIX):
            k = raw[len(metrics.KEY_PREFIX):].strip()
            if k and k not in keys:
                keys.append(k)
    return keys


def entry_dependencies(entry: Mapping[str, Any]) -> list[str]:
    """拓扑、状态传播、来源继承统一用这一份依赖集合（D6 裁决 3）。

    = `derived_from` ∪ `expression` 实际解析出的键。两者不一致本身是 block
    （`dependency_mismatch`），但传播必须按**并集**走：只看 `derived_from`
    会让 expression 真正读过的 pending 上游被洗成 verified。
    """
    out = [k for k in (entry.get("derived_from") or []) if isinstance(k, str)]
    for k in expression_key_dependencies(entry):
        if k not in out:
            out.append(k)
    return out


def _inside_data_dir(rel: Any) -> bool:
    if not isinstance(rel, str) or not rel.strip():
        return False
    text = rel.replace("\\", "/")
    if text.startswith("/"):
        return False
    parts = PurePosixPath(text).parts
    return bool(parts) and parts[0] == DATA_DIR and ".." not in parts


def referenced_files(entry: Mapping[str, Any]) -> list[str]:
    """本条目读的全部来源文件（相对 `evidence/`）：`source.path` + `expression` 的文件形参。"""
    out: list[str] = []
    src = entry.get("source") or {}
    if isinstance(src, Mapping) and isinstance(src.get("path"), str):
        out.append(src["path"])
    expr = entry.get("expression") or {}
    args = expr.get("args") if isinstance(expr, Mapping) else None
    if isinstance(args, Mapping):
        try:
            spec = metrics.fn_spec(str(expr.get("fn", "")))
        except MetricError:
            spec = None
        names = (
            [n for n, role, _ in spec.params if role == metrics.FILE] if spec is not None else ["file"]
        )
        for name in names:
            if isinstance(args.get(name), str):
                out.append(args[name])
    return [rel for i, rel in enumerate(out) if rel not in out[:i]]


def outside_data_dir(entry: Mapping[str, Any]) -> list[str]:
    """本条目里越出 `evidence/data/` 的来源路径（空 = 都在界内）。"""
    return [rel for rel in referenced_files(entry) if not _inside_data_dir(rel)]


def material_digests(
    entries: Iterable[Mapping[str, Any]], evidence_dir: Path
) -> set[str]:
    """**已登记材料**的摘要集合：台账里每条引用过的来源文件的真实 sha256。

    `verification_records.material_sha256` 必须等于其中之一（或本条目的 `source.sha256`），
    否则这条记录核的是一份谁也说不清来历的材料——不计入覆盖，并且记 block。
    """
    out: set[str] = set()
    for e in entries:
        for rel in referenced_files(e):
            p = evidence_dir / rel
            if p.is_file():
                out.add(sha256_file(p))
    return out


def topo_order(entries: Sequence[Mapping[str, Any]]) -> list[str]:
    """按 `entry_dependencies()`（`derived_from` ∪ expression 引用）拓扑排序。

    循环依赖或上游键不存在 → `LedgerError`。
    """
    by_key: dict[str, Mapping[str, Any]] = {}
    for e in entries:
        k = e["key"]
        if k in by_key:
            raise LedgerError(f"台账里有重复的键：{k}")
        by_key[k] = e
    order: list[str] = []
    state: dict[str, int] = {}  # 0=未访问 1=在栈上 2=完成

    def visit(key: str, stack: list[str]) -> None:
        st = state.get(key, 0)
        if st == 2:
            return
        if st == 1:
            cycle = " → ".join(stack[stack.index(key):] + [key])
            raise LedgerError(f"台账有循环依赖：{cycle}")
        state[key] = 1
        for up in entry_dependencies(by_key[key]):
            if up not in by_key:
                raise LedgerError(f"条目 {key} 的上游键不存在：{up}")
            visit(up, stack + [key])
        state[key] = 2
        order.append(key)

    for e in entries:
        visit(e["key"], [])
    return order


# ——————————————————————— 核验记录与状态 ———————————————————————

def is_builder_computation(record: Mapping[str, Any]) -> bool:
    """`build_ledger` 自动写的 `computation` 记录 —— 它核的是算式，没有材料可绑。"""
    return record.get("who") == BUILDER and record.get("scope") == "computation"


def is_inherited_source(record: Mapping[str, Any]) -> bool:
    """从上游继承来的 `source` 记录 —— 它核的是**上游那份材料**，摘要记在上游条目上。

    **只认构建器签名**（D8 裁决 1）。D7 只问「`inherited_from` 非不非空」，于是
    Codex 第 3 轮实测的绕法是：在 spec 里写
    `who=fable、scope=source、inherited_from=["DOES_NOT_EXIST"]` —— 一个不存在的键
    把一条没有任何材料的人工记录洗成了合法继承，三个证据键全部晋级 verified。
    继承是**推**出来的：谁继承、继承自谁，只有 `build_ledger` 按实际依赖说了算。
    """
    return (
        record.get("who") == BUILDER
        and record.get("scope") == "source"
        and bool(record.get(INHERITED_FROM))
    )


def _inheritance_invalid_reason(
    record: Mapping[str, Any], inheritable: Sequence[str] | None
) -> str | None:
    """带 `inherited_from` 的记录哪里不对（D8 裁决 1）；没毛病返回 None。"""
    marker = record.get(INHERITED_FROM)
    if not isinstance(marker, list) or not marker or not all(
        isinstance(k, str) and k for k in marker
    ):
        return f"{INHERITED_FROM}={marker!r} 不是非空的键名数组"
    if not is_inherited_source(record):
        return (
            f"带 {INHERITED_FROM} 的记录只能是 who={BUILDER} 的 source 记录"
            f"（这条是 who={record.get('who')!r}、scope={record.get('scope')!r}）："
            f"继承由构建器按实际依赖推出来，声明里写不出来"
        )
    if inheritable is not None and list(marker) != list(inheritable):
        return (
            f"{INHERITED_FROM}={list(marker)} 与本条目可继承的上游 "
            f"{list(inheritable) or '（无）'} 不符：只能继承**实际依赖键**里"
            f"拥有有效 source 记录的那几个上游"
        )
    return None


def record_invalid_reason(
    record: Mapping[str, Any],
    kind: str,
    *,
    source_sha: str | None = None,
    material_shas: Iterable[str] = (),
    inherited_from: Sequence[str] | None = None,
) -> str | None:
    """记录**无效**就返回原因，有效返回 None（D6 裁决 10 + D7 裁决 3 + D8 裁决 1）。

    四件事：

    1. `scope` 与 `kind` 相容；
    2. **带 `inherited_from` 的记录只能是 `who: build_ledger` 的 `source`**，且标记必须
       == 本条目实际依赖里可继承的那几个上游（`inherited_from` 形参，D8 裁决 1）。
       调用方给不出这份上游表时（`None`）只核形状，不核指向；
    3. **人工核验记录必须有 `material_sha256`**（D7 裁决 3）。例外只有两种自动记录：
       `who: build_ledger` 的 `computation`，与 2 里那种合法继承 `source`；
    4. `material_sha256` 必须是 64 位十六进制，且等于本条目来源文件的指纹或台账里
       任何一份已登记材料的指纹。

    为什么第 3 条非加不可：D6 只在「写了 `material_sha256`」时才核它对不对，于是
    Codex 第 2 轮实测的绕法就是**把这个字段删掉**——一条没有任何材料的 generalization
    记录照样计进主张覆盖，`check_research_readiness` 连 `scope_incomplete` 都不报了。
    「核过」得说得出核的是哪一份东西，说不出就是没核。第 2 条是同一句话的另一半：
    说得出「核的是上游那份」，就得真有那个上游。
    """
    scope = record.get("scope")
    allowed = ALLOWED_SCOPES.get(kind, frozenset())
    if scope not in allowed:
        return f"scope={scope} 与 kind={kind} 不相容（只允许 {'/'.join(sorted(allowed)) or '（无）'}）"
    if INHERITED_FROM in record:
        why = _inheritance_invalid_reason(record, inherited_from)
        if why:
            return why
    mat = record.get("material_sha256")
    if not mat:
        if is_builder_computation(record) or is_inherited_source(record):
            return None
        return (
            f"人工核验记录（who={record.get('who')}、scope={scope}）没有 material_sha256："
            f"核过得说得出核的是哪一份材料。只有 who={BUILDER} 的 computation "
            f"与带 {INHERITED_FROM} 的 source 可以省"
        )
    if not _SHA_RE.match(str(mat)):
        return f"material_sha256={mat!r} 不是 64 位小写十六进制"
    known = set(material_shas)
    if source_sha:
        known.add(source_sha)
    if mat not in known:
        return (
            f"material_sha256={str(mat)[:12]}… 不是台账里任何一份已登记材料的指纹"
            f"（本条来源 {(source_sha or '—')[:12]}…；已登记 {len(known)} 份）"
        )
    return None


def valid_verification_records(
    entry: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]] | None = None,
    *,
    source_sha: str | None = None,
    material_shas: Iterable[str] = (),
    inherited_from: Sequence[str] | None = None,
) -> list[Mapping[str, Any]]:
    """本条目里**有效**的核验记录。`check_ledger` 与 `check_research_readiness` 共用。

    `inherited_from` = 本条目**允许**出现的继承上游表（`inheritable_upstream()` 给），
    `None` = 调用方给不出，只核继承记录的形状不核指向（D8 裁决 1）。
    """
    kind = entry.get("kind", "numeric")
    mats = set(material_shas)
    if source_sha is None:
        source_sha = (entry.get("source") or {}).get("sha256")
    recs = list(entry.get("verification_records", []) if records is None else records)
    return [
        r for r in recs
        if isinstance(r, Mapping)
        and record_invalid_reason(
            r, kind, source_sha=source_sha, material_shas=mats, inherited_from=inherited_from
        ) is None
    ]


def effective_scopes(
    records: Iterable[Mapping[str, Any]],
    kind: str,
    source_sha: str | None = None,
    material_shas: Iterable[str] = (),
    inherited_from: Sequence[str] | None = None,
) -> set[str]:
    mats = set(material_shas)
    return {
        r["scope"]
        for r in records
        if "scope" in r
        and record_invalid_reason(
            r, kind, source_sha=source_sha, material_shas=mats, inherited_from=inherited_from
        ) is None
    }


def self_status(
    entry: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    *,
    inherited_scopes: Iterable[str] = (),
    source_sha: str | None = None,
    material_shas: Iterable[str] = (),
    declared: str | None = None,
    inherited_from: Sequence[str] | None = None,
) -> str:
    """条目**自身**的状态（还没和上游取最差）。

    `declared` 是 **spec 声明**的状态。核验时必须从 spec 传进来：拿 `ledger.json` 里
    那一格当「声明」会绕成一个圈——把状态手改成 `quarantined` 自己就把自己解释圆了。
    """
    if declared is None:
        declared = entry.get("status")
    if declared == "quarantined":
        return "quarantined"
    kind = entry.get("kind", "numeric")
    scopes = effective_scopes(
        records, kind, source_sha, material_shas, inherited_from=inherited_from
    ) | set(inherited_scopes)
    computed = "verified" if MIN_SCOPES.get(kind, frozenset()) <= scopes else "pending"
    return worst_status(computed, declared or "verified")


# ——————————— 核验记录与状态的**唯一**推导（build 与 check 共用，D7 裁决 2）———————————

@dataclass
class DerivedVerification:
    """一条目按 **spec 声明** 推导出来的核验记录集合与状态。"""

    records: list[dict[str, Any]]
    status: str
    scopes: set[str]
    inherited: set[str]
    #: 本条目**允许**继承的上游键表（= 构建器写进 `inherited_from` 的那一份；空 = 不许有继承记录）。
    inherited_from: list[str] = field(default_factory=list)


def builder_computation_record(entry: Mapping[str, Any], when: str) -> dict[str, Any]:
    return {
        "who": BUILDER,
        "when": when,
        "scope": "computation",
        "note": f"由 {BUILDER} 按 expression.fn={entry['expression']['fn']} 重算并记录",
    }


def inherited_source_record(upstream: Sequence[str], when: str) -> dict[str, Any]:
    return {
        "who": BUILDER,
        "when": when,
        "scope": "source",
        INHERITED_FROM: list(upstream),
        "note": "继承自上游：" + "、".join(upstream),
    }


def derive_verification(
    entries: Sequence[Mapping[str, Any]],
    *,
    source_sha: Mapping[str, str | None],
    material_shas: Iterable[str],
    when: str,
) -> dict[str, DerivedVerification]:
    """按 **spec 声明**推出每条的核验记录集合与状态。`build_ledger` 与 `check_ledger` 共用。

    记录集合 = spec 声明的那几条 ∪ `who: build_ledger` 的 `computation`（有 expression 时）
    ∪ 带 `inherited_from` 的 `source`（全部上游都有有效 `source` 范围时）。

    **spec 声明里出现的 `inherited_from` 一概丢掉**（D8 裁决 1）：继承是照实际依赖推出来的，
    不是声明出来的；声明里写了就是越权，由 `check_ledger` 记 `spec_ledger_mismatch`。
    不丢掉的话，一条「签着构建器名、指着真实上游」的声明记录会被原样收进预期集合，
    与构建器自己生成的那条并存也照样比对通过。

    为什么核验侧非得自己推一遍（D7 裁决 2）：D6 的状态重算把 `ledger.json` **自带的**
    核验记录当输入，于是「spec 里删掉来源记录 → 重建 → 只往台账补一条来源记录并改状态」
    这条路整条是绿的——待核验的台账把自己晋级了。声明在 spec 里，判词就得照 spec 推。
    """
    order = topo_order(entries)
    by_key = {e["key"]: e for e in entries}
    mats = set(material_shas)
    out: dict[str, DerivedVerification] = {}

    for key in order:
        entry = by_key[key]
        records: list[dict[str, Any]] = [
            dict(r) for r in (entry.get("verification_records") or [])
            if isinstance(r, Mapping) and INHERITED_FROM not in r
        ]
        if "expression" in entry:
            records.append(builder_computation_record(entry, when))
        # `topo_order()` 已经保证上游都在 `out` 里（上游键不存在会当场抛错）。
        upstream = entry_dependencies(entry)
        inherited: set[str] = set()
        inherited_from: list[str] = []
        if upstream and all("source" in out[u].scopes for u in upstream):
            inherited.add("source")
            inherited_from = list(upstream)
            records.append(inherited_source_record(upstream, when))

        sha = source_sha.get(key)
        kind = entry.get("kind", "numeric")
        scopes = effective_scopes(
            records, kind, sha, mats, inherited_from=inherited_from
        ) | inherited
        own = self_status(
            entry, records, inherited_scopes=inherited, source_sha=sha,
            material_shas=mats, declared=entry.get("status"), inherited_from=inherited_from,
        )
        status = worst_status(own, *[out[u].status for u in upstream])
        out[key] = DerivedVerification(
            records=records, status=status, scopes=scopes, inherited=inherited,
            inherited_from=inherited_from,
        )
    return out


def inheritable_upstream(
    entries: Sequence[Mapping[str, Any]],
    *,
    source_sha: Mapping[str, str | None] | None = None,
    material_shas: Iterable[str] = (),
) -> dict[str, list[str]]:
    """每条目**允许**出现的 `inherited_from` 表（空表 = 这条不许有继承记录）。

    与 `derive_verification()` 生成继承记录用的是同一条规则，给只读到 `ledger.json`
    的闸（`check_research_readiness`）用：一条记录在一个闸里无效、在另一个闸里被算进
    主张覆盖，等于没有判定（D6 裁决 10 的老账，D8 裁决 1 的继承记录同理）。

    键集残缺 / 有环（上游键不存在）时返回 `{}`——那种台账的毛病由 `check_ledger` 的
    `ledger_out_of_date` / `dependency_mismatch` 去报，这里不越俎代庖，也不因此炸掉别的闸。
    """
    try:
        order = topo_order(entries)
    except LedgerError:
        return {}
    by_key = {e["key"]: e for e in entries}
    mats = set(material_shas)
    out: dict[str, list[str]] = {}
    has_source: dict[str, bool] = {}
    for key in order:
        entry = by_key[key]
        upstream = entry_dependencies(entry)
        expected = list(upstream) if upstream and all(
            has_source.get(u, False) for u in upstream
        ) else []
        out[key] = expected
        sha = (
            source_sha.get(key) if source_sha is not None
            else (entry.get("source") or {}).get("sha256")
        )
        records = [
            r for r in (entry.get("verification_records") or []) if isinstance(r, Mapping)
        ]
        scopes = effective_scopes(
            records, entry.get("kind", "numeric"), sha, mats, inherited_from=expected
        )
        has_source[key] = "source" in scopes
    return out


def _record_signature(record: Mapping[str, Any]) -> tuple:
    """比对用的规范形。

    `build_ledger` 自动写的两种记录只比 `(who, scope, inherited_from)`——`when` 是生成
    当天的日期、`note` 是它自己拼的话，核验侧无从也无需复现；人工声明的记录逐字段比。
    """
    if record.get("who") == BUILDER:
        return (BUILDER, record.get("scope"), tuple(record.get(INHERITED_FROM) or ()))
    return ("declared", json.dumps(record, sort_keys=True, ensure_ascii=False))


def _brief_record(record: Mapping[str, Any] | None) -> str:
    if record is None:
        return "（无）"
    bits = [f"who={record.get('who')!r}", f"scope={record.get('scope')!r}"]
    mat = record.get("material_sha256")
    if mat:
        bits.append(f"material={str(mat)[:12]}…")
    if record.get(INHERITED_FROM):
        bits.append(f"{INHERITED_FROM}={list(record[INHERITED_FROM])}")
    return "（" + "，".join(bits) + "）"


def verification_record_mismatches(
    expected: Sequence[Mapping[str, Any]], actual: Sequence[Any]
) -> list[str]:
    """预期记录集合（从 spec 推）与台账里那一份的差异；空 = 一致。"""
    exp_sig = [_record_signature(r) for r in expected]
    act_sig = [
        _record_signature(r) if isinstance(r, Mapping) else ("raw", repr(r)) for r in actual
    ]
    if exp_sig == act_sig:
        return []
    out: list[str] = []
    for i in range(max(len(exp_sig), len(act_sig))):
        e = expected[i] if i < len(expected) else None
        a = actual[i] if i < len(actual) else None
        if i < len(exp_sig) and i < len(act_sig) and exp_sig[i] == act_sig[i]:
            continue
        if e is None:
            out.append(f"verification_records[{i}]：预期没有这条，台账里多出 {_brief_record(a)}")
        elif a is None:
            out.append(f"verification_records[{i}]：预期 {_brief_record(e)}，台账里没有")
        else:
            out.append(
                f"verification_records[{i}]：预期 {_brief_record(e)}，"
                f"台账里是 {_brief_record(a if isinstance(a, Mapping) else None)}"
            )
    return out


def source_digests(
    entries: Sequence[Mapping[str, Any]], evidence_dir: Path, *, strict: bool
) -> dict[str, str | None]:
    """每条的 `source.path` 在盘上的真实 sha256（没有 `source` 的条目不进表）。

    `strict=True`（构建侧）文件缺失直接 `LedgerError`；`strict=False`（核验侧）记 None，
    缺失由 `source_missing` 那条规则去报。
    """
    out: dict[str, str | None] = {}
    cache: dict[str, str] = {}
    for entry in entries:
        src = entry.get("source")
        if not isinstance(src, Mapping) or not isinstance(src.get("path"), str):
            continue
        rel = src["path"]
        if rel not in cache:
            path = evidence_dir / rel
            if not path.is_file():
                if strict:
                    raise LedgerError(f"条目 {entry.get('key')} 的来源文件不存在：{path}")
                out[entry["key"]] = None
                continue
            cache[rel] = sha256_file(path)
        out[entry["key"]] = cache[rel]
    return out


# ——————————————————————— spec ↔ ledger 逐字段 ———————————————————————

def spec_field_mismatches(
    spec_entry: Mapping[str, Any], entry: Mapping[str, Any]
) -> list[str]:
    """以 **spec 为声明真源**，逐字段比出 `ledger.json` 被改过的地方（D6 裁决 2）。

    只排除 `build_ledger` 自己写的东西（两个值、`computed_by`、状态、核验记录，
    以及 `source` 里补的 `sha256`/`original_repr`）——其余一个字都不许差。

    为什么非这样不可：计算层核的是「台账里那条算式自身自不自洽」。把
    `diff(final, baseline)` 改成 `diff("9.999", "0")` 并把两个值同步改掉，
    它当然自洽，闸返 0。声明在 spec 里，判词就得照 spec 来。
    """
    out: list[str] = []
    for f in DECLARED_FIELDS:
        if f in BUILDER_WRITTEN_FIELDS:      # 防御：两张表将来分了家也不会误报
            continue
        want, got = spec_entry.get(f), entry.get(f)
        if want != got:
            out.append(f"{f}：spec 声明 {want!r}，台账里是 {got!r}")

    spec_src, got_src = spec_entry.get("source"), entry.get("source")
    if (spec_src is None) != (got_src is None):
        out.append(f"source：spec {'有' if spec_src else '没有'}来源声明，台账{'有' if got_src else '没有'}")
    elif isinstance(spec_src, Mapping) and isinstance(got_src, Mapping):
        for f in DECLARED_SOURCE_FIELDS:
            if spec_src.get(f) != got_src.get(f):
                out.append(f"source.{f}：spec 声明 {spec_src.get(f)!r}，台账里是 {got_src.get(f)!r}")
        if "original_repr" in spec_src and spec_src["original_repr"] != got_src.get("original_repr"):
            out.append(
                f"source.original_repr：spec 声明 {spec_src['original_repr']!r}，"
                f"台账里是 {got_src.get('original_repr')!r}"
            )

    declared = spec_entry.get("status")
    if declared and STATUS_ORDER.get(entry.get("status"), 1) < STATUS_ORDER.get(declared, 1):
        out.append(
            f"status：spec 声明 {declared}，台账里是 {entry.get('status')}"
            f"（声明的状态只能更差、不能被洗好）"
        )
    return out


# ——————————————————————— 构建 ———————————————————————

@dataclass
class BuildResult:
    doc: dict[str, Any]
    notes: list[str] = field(default_factory=list)


def build_ledger(
    spec_doc: Mapping[str, Any],
    evidence_dir: Path,
    *,
    spec_bytes: bytes,
    now: datetime | None = None,
) -> BuildResult:
    """算出 `evidence/ledger.json` 的内容。

    **不因为类型错误而罢工**：`value_kind` 与 `fn` 不匹配这类问题记进 `notes`，值照算照写，
    由 `check_ledger` 当 block 报——构建器兼判官会让人看不到闸的判词。
    真正算不出来的（文件缺失、selector 命中不唯一、循环依赖）才抛 `LedgerError`。
    """
    validate_against_schema(spec_doc, "ledger_spec.schema.json", what="evidence/ledger_spec.json")
    entries = list(spec_doc.get("entries", []))
    stray = [(e.get("key"), rel) for e in entries for rel in outside_data_dir(e)]
    if stray:
        detail = "；".join(f"{k} → {rel}" for k, rel in stray)
        raise LedgerError(
            f"来源路径越出 evidence/data/（D6 裁决 6：MVP 限定来源目录）：{detail}\n"
            f"  只有 evidence/data/* 进 S1 指纹——别的目录改了不会让台账失效，"
            f"等于核过一次就永远算核过。把材料移进 evidence/data/ 再改 ledger_spec.json"
        )
    order = topo_order(entries)
    by_key = {e["key"]: e for e in entries}
    stamp = (now or datetime.now()).replace(microsecond=0)
    today = stamp.date().isoformat()
    version = harness_version()
    material_shas = material_digests(entries, evidence_dir)

    # 核验记录与状态由**共用**的推导函数一次算完（D7 裁决 2）：构建侧与核验侧各写一份
    # 的后果实测过——核验侧改拿台账自带的记录当输入，pending 证据就能自己把自己晋级。
    derived = derive_verification(
        entries,
        source_sha=source_digests(entries, evidence_dir, strict=True),
        material_shas=material_shas,
        when=today,
    )

    out_by_key: dict[str, dict[str, Any]] = {}
    notes: list[str] = []

    for key in order:
        spec_entry = by_key[key]
        out = copy.deepcopy(dict(spec_entry))
        form = entry_form(out)
        source_sha: str | None = None

        # —— 来源层：补 sha256 与 original_repr ——
        if "source" in out:
            src = out["source"]
            path = evidence_dir / src["path"]
            if not path.is_file():
                raise LedgerError(f"条目 {key} 的来源文件不存在：{path}")
            source_sha = sha256_file(path)
            src["sha256"] = source_sha
            if "selector" in src:
                table = read_table(path, src.get("read_options"))
                hits = select_rows(table, src["selector"]["row"])
                if len(hits) != 1:
                    raise LedgerError(
                        f"条目 {key} 的 selector 命中 {len(hits)} 行（必须唯一）："
                        f"{src['selector']['row']}"
                    )
                col = src["selector"]["col"]
                if col not in hits[0]:
                    raise LedgerError(f"条目 {key} 的 selector 列不存在：{col}")
                src["original_repr"] = hits[0][col]
            else:
                # 文件计算 / 非数值条目没有单一原文格：留空串，来源层只核 sha。
                src.setdefault("original_repr", "")

        # —— 计算层：算 exact_value / raw_value ——
        if out.get("kind") == "numeric":
            upstream = entry_dependencies(out)
            if "expression" in out:
                fn_name = out["expression"]["fn"]
                args = out["expression"].get("args", {})
                try:
                    metrics.check_value_kind(
                        fn_name,
                        out.get("value_kind"),
                        [
                            out_by_key.get(u, {}).get("value_kind")
                            for u in expression_key_dependencies(out)
                        ],
                    )
                except MetricError as exc:
                    notes.append(f"{key}: [{exc.rule}] {exc}")
                exact = _evaluate(key, out, args, evidence_dir, out_by_key)
                out["computed_by"] = {
                    "fn": fn_name,
                    "upstream": upstream,
                    "at": stamp.isoformat(),
                    "harness_version": version,
                }
            elif form == "source_cell":
                exact = to_decimal(
                    out["source"]["original_repr"], what=f"条目 {key} 的 original_repr"
                )
                out["computed_by"] = {"fn": "source", "at": stamp.isoformat(), "harness_version": version}
            else:  # pragma: no cover —— schema 的 oneOf 已经挡住了
                raise LedgerError(f"条目 {key} 既没有 expression 也没有 selector，算不出值")
            precision = int(out.get("precision", 0))
            out["exact_value"] = format_decimal(exact)
            out["raw_value"] = format_decimal(quantize(exact, precision))

        # —— 核验记录与状态：照 spec 推（自动写 computation；派生条目从上游继承 source）——
        if derived[key].records:
            out["verification_records"] = [dict(r) for r in derived[key].records]
        out["status"] = derived[key].status
        out_by_key[key] = out

    doc = {
        "version": LEDGER_VERSION,
        "generated_at": stamp.isoformat(),
        "spec_sha256": sha256_bytes(spec_bytes),
        "harness_version": version,
        "entries": [out_by_key[e["key"]] for e in entries],
    }
    return BuildResult(doc=doc, notes=notes)


def _evaluate(
    key: str,
    entry: Mapping[str, Any],
    args: Mapping[str, Any],
    evidence_dir: Path,
    resolved: Mapping[str, Mapping[str, Any]],
) -> Decimal:
    """把 `expression.args` 解析成实参再调注册表函数。上游一律读 `exact_value`。"""
    fn_name = entry["expression"]["fn"]
    try:
        spec = metrics.fn_spec(fn_name)
    except MetricError as exc:
        raise LedgerError(f"条目 {key}：{exc}") from exc
    call_args: dict[str, Any] = {}
    for name, role, _py in spec.params:
        if name not in args:
            raise LedgerError(f"条目 {key} 的 {fn_name} 缺参数 {name}")
        raw = args[name]
        if role == metrics.FILE:
            path = evidence_dir / str(raw)
            if not path.is_file():
                raise LedgerError(f"条目 {key} 的来源文件不存在：{path}")
            read_options = (entry.get("source") or {}).get("read_options")
            call_args[name] = read_table(path, read_options)
        elif role == metrics.COLUMN:
            call_args[name] = str(raw)
        else:
            try:
                what, val = metrics.parse_operand(raw)
            except MetricError as exc:
                raise LedgerError(f"条目 {key}：{exc}") from exc
            if what == "key":
                if val not in resolved:
                    raise LedgerError(f"条目 {key} 引用了未解析的上游键：{val}")
                up = resolved[val]
                if "exact_value" not in up:
                    raise LedgerError(f"上游 {val} 没有 exact_value，无法派生 {key}")
                d = to_decimal(up["exact_value"], what=f"{val}.exact_value")
                if spec.normalize_operands_to == "ratio":
                    d = to_ratio(d, up.get("value_kind"))
                call_args[name] = d
            else:
                call_args[name] = val
    try:
        return metrics.call(fn_name, call_args)
    except MetricError as exc:
        raise LedgerError(f"条目 {key} 算不出来：{exc}") from exc


# ——————————————————————— 只读三层核验 ———————————————————————

def verify_ledger(
    spec_doc: Mapping[str, Any],
    ledger_doc: Mapping[str, Any] | None,
    evidence_dir: Path,
    *,
    spec_bytes: bytes,
    ledger_path: str = "evidence/ledger.json",
    spec_path: str = "evidence/ledger_spec.json",
    evidence_tex: Path | None = None,
    evidence_tex_path: str = "paper/evidence.tex",
) -> list[Finding]:
    """三层核验，返回 `Finding` 列表。**只读**：一个字节都不写。"""
    findings: list[Finding] = []

    def block(rule: str, message: str, *, key: str = "", file: str = "", line: int = 0,
              extra: dict | None = None) -> None:
        payload = dict(extra or {})
        if key:
            payload.setdefault("key", key)
        findings.append(
            Finding(file=file or ledger_path, line=line, rule=rule, severity="block",
                    message=message, extra=payload)
        )

    if ledger_doc is None:
        block("ledger_out_of_date",
              f"{ledger_path} 不存在：先跑 build_ledger.py 生成（台账是正文数字的唯一来源）")
        return findings

    # —— 结构层：产物本身要过 ledger.schema.json（D6 裁决 7）——
    #
    # 「缺 source.sha256 也能返 0」是实测出来的：来源层只在 `src.get("sha256")` 为真时
    # 才比对，字段一删就整条跳过。schema 早就写着它必填，只是从没人在闸里跑过。
    raw_entries = ledger_doc.get("entries")
    raw_entries = raw_entries if isinstance(raw_entries, list) else []
    for path, message in schema_errors(ledger_doc, "ledger.schema.json"):
        key = ""
        if len(path) >= 2 and path[0] == "entries" and isinstance(path[1], int):
            hit = raw_entries[path[1]] if path[1] < len(raw_entries) else None
            if isinstance(hit, Mapping):
                key = str(hit.get("key") or "")
        block("ledger_schema_invalid",
              f"{ledger_path} 不过 ledger.schema.json：{path} {message}",
              key=key, extra={"schema_path": [str(p) for p in path]})
    for e in raw_entries:
        if not isinstance(e, Mapping) or e.get("kind") != "numeric":
            continue
        missing = [f for f in ("exact_value", "raw_value") if e.get(f) in (None, "")]
        if missing:
            block("ledger_schema_invalid",
                  f"numeric 条目缺 {', '.join(missing)}：计划 §7-5 的双值产物约定"
                  f"（exact_value 未量化、raw_value 按 precision 量化），缺一样就没法重算比对",
                  key=str(e.get("key") or ""), extra={"missing": missing})
    if any(not isinstance(e, Mapping) or not isinstance(e.get("key"), str) for e in raw_entries):
        # 条目连键都不是字符串，后面的 by_key / 拓扑全无从谈起。
        return findings

    spec_entries = list(spec_doc.get("entries", []))
    spec_keys = [e["key"] for e in spec_entries]
    ledger_entries = list(ledger_doc.get("entries", []))
    ledger_keys = [e.get("key") for e in ledger_entries]
    if set(spec_keys) != set(ledger_keys):
        only_spec = sorted(set(spec_keys) - set(ledger_keys))
        only_ledger = sorted(set(ledger_keys) - set(spec_keys))
        block(
            "ledger_out_of_date",
            f"{ledger_path} 的键集与 {spec_path} 不一致："
            f"spec 独有 {only_spec or '（无）'}；ledger 独有 {only_ledger or '（无）'}。重跑 build_ledger.py",
            extra={"only_in_spec": only_spec, "only_in_ledger": only_ledger},
        )
        return findings
    actual_spec_sha = sha256_bytes(spec_bytes)
    if ledger_doc.get("spec_sha256") and ledger_doc["spec_sha256"] != actual_spec_sha:
        block(
            "ledger_out_of_date",
            f"{ledger_path} 是按另一份 {spec_path} 生成的"
            f"（记的 {ledger_doc['spec_sha256'][:12]}… ≠ 现在的 {actual_spec_sha[:12]}…）。重跑 build_ledger.py",
        )
        return findings

    by_key = {e["key"]: e for e in ledger_entries}
    spec_by_key = {e["key"]: e for e in spec_entries}
    order = topo_order(ledger_entries)
    table_cache: dict[tuple[str, str], Table] = {}
    sha_cache: dict[str, str] = {}
    # 已登记材料与来源指纹一律按 **spec** 算：spec 是声明真源，台账只是它的产物。
    # 声明字段（`source.path`、`expression.args`）本身由 `spec_ledger_mismatch` 看着，
    # 它们一致时这两份指纹集合与按台账算的完全相同。
    material_shas = material_digests(spec_entries, evidence_dir)
    spec_source_sha = source_digests(spec_entries, evidence_dir, strict=False)
    # D7 裁决 2：预期核验记录集合与状态**从 spec 重推**，不拿台账自带的记录当输入。
    expected_state = derive_verification(
        spec_entries,
        source_sha=spec_source_sha,
        material_shas=material_shas,
        when="",
    )

    for key in order:
        entry = by_key[key]
        spec_entry = spec_by_key.get(key, {})
        kind = entry.get("kind", "numeric")
        source_sha: str | None = None

        # —— 声明层：spec 是真源，ledger 只是它的产物（D6 裁决 2）——
        for detail in spec_field_mismatches(spec_entry, entry):
            block(
                "spec_ledger_mismatch",
                f"{ledger_path} 与 {spec_path} 的声明对不上 —— {detail}。"
                f"台账是产物，声明在 spec 里；改台账不改声明等于把判词也一起改了。重跑 build_ledger.py",
                key=key, extra={"detail": detail},
            )

        # —— 声明里写不出继承（D8 裁决 1）——
        #
        # 实测的假绿：spec 里把来源记录换成 `who=fable、scope=source、
        # inherited_from=["DOES_NOT_EXIST"]`，不给材料摘要 —— 一个不存在的键换来豁免，
        # 三个键全部 verified、闸退 0。继承由构建器按**实际依赖**推，声明只能声明自己核过什么。
        for i, rec in enumerate(spec_entry.get("verification_records") or []):
            if isinstance(rec, Mapping) and INHERITED_FROM in rec:
                block(
                    "spec_ledger_mismatch",
                    f"{spec_path} 的 verification_records[{i}] 写了 {INHERITED_FROM}"
                    f"（{list(rec.get(INHERITED_FROM) or [])}）：声明里不许写继承。"
                    f"继承来源记录只由 {BUILDER} 按实际依赖与上游有效来源记录生成；"
                    f"想让这条晋级就补一条**自己的**核验记录（带 material_sha256）",
                    key=key,
                    extra={"detail": f"spec 声明了 {INHERITED_FROM}", "record": dict(rec)},
                )

        # —— 依赖表：expression 真正引用的键必须就是 derived_from（D6 裁决 3）——
        declared_deps = sorted(set(entry.get("derived_from") or []))
        actual_deps = sorted(set(expression_key_dependencies(entry)))
        if declared_deps != actual_deps:
            block(
                "dependency_mismatch",
                f"表达式实际引用的上游键 {actual_deps or '（无）'} 与 derived_from "
                f"{declared_deps or '（无）'} 不一致：状态传播与拓扑都按 derived_from 走，"
                f"两者一分家，expression 真读过的 pending 上游就被洗白了",
                key=key, extra={"declared": declared_deps, "from_expression": actual_deps},
            )

        # —— 来源目录（D6 裁决 6）——
        for rel in outside_data_dir(entry):
            block(
                "source_outside_data_dir",
                f"来源路径 {rel} 不在 evidence/data/ 里：只有 evidence/data/* 进 S1 指纹，"
                f"别处的材料改了不会让台账失效（MVP 限定来源目录）",
                key=key, extra={"path": rel},
            )

        # —— 来源层 ——
        src = entry.get("source")
        if src:
            path = evidence_dir / src["path"]
            if not path.is_file():
                block("source_missing", f"来源文件不存在：{src['path']}", key=key)
            else:
                source_sha = sha_cache.get(src["path"]) or sha256_file(path)
                sha_cache[src["path"]] = source_sha
                if src.get("sha256") and src["sha256"] != source_sha:
                    block(
                        "source_sha_mismatch",
                        f"来源文件 {src['path']} 变了："
                        f"台账记的 {src['sha256'][:12]}… ≠ 现在的 {source_sha[:12]}…",
                        key=key,
                        extra={"recorded": src.get("sha256"), "actual": source_sha},
                    )
                if "selector" in src:
                    ck = (src["path"], json.dumps(src.get("read_options") or {}, sort_keys=True))
                    if ck not in table_cache:
                        table_cache[ck] = read_table(path, src.get("read_options"))
                    hits = select_rows(table_cache[ck], src["selector"]["row"])
                    col = src["selector"]["col"]
                    if not hits:
                        block("selector_no_match",
                              f"selector 命中 0 行：{src['selector']['row']}（{src['path']}）", key=key)
                    elif len(hits) > 1:
                        block("selector_ambiguous",
                              f"selector 命中 {len(hits)} 行（必须唯一）：{src['selector']['row']}",
                              key=key)
                    elif col not in hits[0]:
                        block("selector_no_match",
                              f"selector 的列不存在：{col}（{src['path']}）", key=key)
                    elif hits[0][col] != src.get("original_repr"):
                        block(
                            "original_repr_mismatch",
                            f"原文字面值变了：台账记的 {src.get('original_repr')!r} ≠ "
                            f"文件里的 {hits[0][col]!r}（逐字符比较，不做归一化）",
                            key=key,
                        )

        # —— 计算层 ——
        if "expression" in entry:
            fn_name = entry["expression"]["fn"]
            try:
                metrics.check_value_kind(
                    fn_name,
                    entry.get("value_kind"),
                    [
                        by_key.get(u, {}).get("value_kind")
                        for u in expression_key_dependencies(entry)
                    ],
                )
            except MetricError as exc:
                block(exc.rule, str(exc), key=key)
            else:
                _verify_computation(key, entry, evidence_dir, by_key, block)
        elif entry_form(entry) == "source_cell" and src and "original_repr" in src:
            _verify_source_cell_value(key, entry, block)

        # —— 表达层 ——
        _verify_views(key, entry, block)
        if entry.get("baseline_id") and not entry.get("better"):
            block("missing_better",
                  f"有 baseline_id（{entry['baseline_id']}）却没有 better："
                  f"没有方向就说不清「改善」还是「恶化」", key=key)

        # —— 核验记录（D6 裁决 10）：无效记录一律 block，别的闸不许再拿它算覆盖 ——
        #
        # 继承记录还要对得上**从 spec 重推**的那份上游表（D8 裁决 1）：指向不存在的键、
        # 指向没有有效来源记录的上游、或指向一个真实存在但压根不是本条依赖的键，都无效。
        inheritable = expected_state[key].inherited_from if key in expected_state else None
        for rec in entry.get("verification_records", []):
            why = record_invalid_reason(
                rec, kind, source_sha=source_sha, material_shas=material_shas,
                inherited_from=inheritable,
            )
            if why:
                block(
                    "invalid_verification_record",
                    f"{key}：核验记录（who={rec.get('who')}、scope={rec.get('scope')}）无效——{why}。"
                    f"无效记录既不计入晋级，也不许被 check_research_readiness 计进主张覆盖",
                    key=key, extra={"record": dict(rec), "reason": why},
                )

        # —— 声明层之二（D7 裁决 2）：核验记录集合也以 spec 为真源 ——
        #
        # 实测的假绿：spec 里删掉 baseline 的来源记录、重建（证据落到 pending），再只往
        # `ledger.json` 里补一条来源记录并把状态改成 verified —— 闸退 0。
        # 记录是产物，声明在 spec 里；`build_ledger` 自动写的两种记录按同一套规则重推后参与比对。
        wanted = expected_state[key] if key in expected_state else None
        if wanted is not None:
            for detail in verification_record_mismatches(
                wanted.records, list(entry.get("verification_records", []))
            ):
                block(
                    "spec_ledger_mismatch",
                    f"{ledger_path} 的核验记录与 {spec_path} 对不上 —— {detail}。"
                    f"核验记录是产物：人工声明的那几条在 spec 里，"
                    f"who={BUILDER} 的 computation 与带 {INHERITED_FROM} 的 source 由构建器按规则生成。"
                    f"重跑 build_ledger.py",
                    key=key, extra={"detail": detail},
                )

        expected = wanted.status if wanted is not None else entry.get("status")
        if entry.get("status") != expected:
            upstream = entry_dependencies(entry)
            detail = "按 spec 重算"
            if upstream:
                pairs = "、".join(
                    f"{u}={expected_state[u].status}" for u in upstream if u in expected_state
                )
                detail += f"；上游 {pairs}"
            block(
                "status_propagation_error",
                f"状态应为 {expected}（{detail}），台账里写的是 {entry.get('status')}。"
                f"状态一律从 spec 声明的核验记录重算（台账自带的记录不能自证晋级）；"
                f"传播序 quarantined > pending > verified，派生不洗上游",
                key=key,
                extra={"expected": expected, "recorded": entry.get("status")},
            )

    findings.extend(
        _verify_evidence_tex(ledger_doc, evidence_tex, evidence_tex_path)
        if evidence_tex is not None and evidence_tex.is_file()
        else []
    )
    return findings


#: 一次核验最多报几行宏文件差异；再多只给一条汇总（报告要能读完）。
_TEX_DIFF_CAP = 10


def _verify_evidence_tex(
    ledger_doc: Mapping[str, Any], path: Path, rel: str
) -> list[Finding]:
    """已生成的 `paper/evidence.tex` 与预期正文**整文件逐行比对**（D7 裁决 1）。

    D6 的逐宏回读有三处进不去：注释里的一行旧定义会被 `MACRO_RE` 当成定义（后写的赢，
    错值被盖住）；序言里的 `\\EV` / `\\EVd` 公共定义根本没比；末尾追加
    `\\renewcommand{\\EV}…` 之类额外可执行内容也看不见。所以核验口径改成：
    预期正文 = 用**这份台账**跑同一个渲染函数，与磁盘逐行比，只允许 `% 生成时间：`
    一行不同；多余/缺失/不同的行一律 `evidence_tex_mismatch`。

    生成仍由 `build_evidence_tex.py` 负责——这个闸一个字节都不写。
    """
    from . import tex as T

    try:
        expected_text, _buckets = T.render_tex(ledger_doc)
    except Exception:  # noqa: BLE001 —— 渲染不出来 = 台账自己有毛病，别的规则已经在报
        return []
    actual_text = path.read_text(encoding="utf-8")
    diffs = T.tex_diff(expected_text, actual_text)
    if not diffs:
        return []

    statuses = {
        e["key"]: e.get("status") for e in ledger_doc.get("entries", [])
        if isinstance(e, Mapping) and isinstance(e.get("key"), str)
    }
    out: list[Finding] = []
    for d in diffs[:_TEX_DIFF_CAP]:
        label = d.label
        extra: dict[str, Any] = {"expected": d.expected, "actual": d.actual}
        if label:
            extra["key"], extra["view"] = label
        if d.expected is None:
            why = f"{rel} 第 {d.line} 行是台账不认的内容：{d.actual!r}"
            if label and statuses.get(label[0]) == "quarantined":
                why += (
                    f"（键 {label[0]} 是 quarantined —— 隔离条目不得有宏，"
                    f"正文引用即编译错是最后一道防线）"
                )
        elif d.actual is None:
            why = f"{rel} 少了第 {d.line} 行，按台账应为：{d.expected!r}"
        else:
            why = (
                f"{rel} 第 {d.line} 行是 {d.actual!r}，按台账应为 {d.expected!r}"
            )
        out.append(
            Finding(
                file=rel, line=max(d.line, 0), rule="evidence_tex_mismatch", severity="block",
                message=(
                    f"{why}。宏文件是生成物，整份文件按台账逐行确定"
                    f"（只有 `% 生成时间：` 一行可以不同）；手改它等于绕开全部核验。"
                    f"重跑 build_evidence_tex.py"
                ),
                extra=extra,
            )
        )
    if len(diffs) > _TEX_DIFF_CAP:
        out.append(
            Finding(
                file=rel, line=0, rule="evidence_tex_mismatch", severity="block",
                message=(
                    f"{rel} 与台账预期正文另有 {len(diffs) - _TEX_DIFF_CAP} 行不一致"
                    f"（共 {len(diffs)} 行）：整份文件重生成，不要逐行手改。"
                    f"重跑 build_evidence_tex.py"
                ),
                extra={"total_diff_lines": len(diffs), "shown": _TEX_DIFF_CAP},
            )
        )
    return out


def _verify_computation(key, entry, evidence_dir, by_key, block) -> None:
    """用上游 `exact_value` 重算，按 `precision`（或上游最大 precision）量化后比较。"""
    try:
        exact = _evaluate(key, entry, entry["expression"].get("args", {}), evidence_dir, by_key)
    except LedgerError as exc:
        block("computation_mismatch", f"重算失败：{exc}", key=key)
        return
    precision = int(entry.get("precision", 0))
    cmp_precision = max(
        [precision]
        + [int(by_key[u].get("precision", 0)) for u in entry_dependencies(entry) if u in by_key]
    )
    recorded_exact = entry.get("exact_value")
    recorded_raw = entry.get("raw_value")
    ok = True
    if recorded_exact is not None:
        ok = quantize(to_decimal(recorded_exact, what=f"{key}.exact_value"), cmp_precision) == quantize(
            exact, cmp_precision
        )
    if ok and recorded_raw is not None:
        ok = to_decimal(recorded_raw, what=f"{key}.raw_value") == quantize(exact, precision)
    if not ok:
        block(
            "computation_mismatch",
            f"重算对不上：台账 exact_value={recorded_exact} / raw_value={recorded_raw}，"
            f"实算 {format_decimal(exact)}（按 {cmp_precision} 位比较；"
            f"显示精度相同不算一致）",
            key=key,
            extra={
                "recorded_exact": recorded_exact,
                "recorded_raw": recorded_raw,
                "recomputed_exact": format_decimal(exact),
                "compare_precision": cmp_precision,
            },
        )


def _verify_source_cell_value(key, entry, block) -> None:
    """来源层单值条目：`exact_value` 必须就是 `original_repr` 归一化后的结果。"""
    try:
        exact = to_decimal(entry["source"]["original_repr"], what=f"{key}.original_repr")
    except MetricError as exc:
        block("computation_mismatch", str(exc), key=key)
        return
    precision = int(entry.get("precision", 0))
    recorded_exact = entry.get("exact_value")
    if recorded_exact is not None and to_decimal(recorded_exact, what=f"{key}.exact_value") != exact:
        block("computation_mismatch",
              f"exact_value={recorded_exact} 与 original_repr={entry['source']['original_repr']!r} 不一致",
              key=key)
        return
    recorded_raw = entry.get("raw_value")
    if recorded_raw is not None and to_decimal(recorded_raw, what=f"{key}.raw_value") != quantize(exact, precision):
        block("computation_mismatch",
              f"raw_value={recorded_raw} ≠ 按 precision={precision} 量化后的 {quantize(exact, precision)}",
              key=key)


def parse_view(view: str) -> tuple[str, int | None]:
    """`decimal_3` → `("decimal", 3)`；`int` → `("int", None)`。"""
    for family in ("decimal", "percent"):
        prefix = family + "_"
        if view.startswith(prefix):
            digits = view[len(prefix):]
            if digits.isdigit():
                return family, int(digits)
    return view, None


def _verify_views(key, entry, block) -> None:
    if entry.get("kind") != "numeric":
        return
    value_kind = entry.get("value_kind")
    allowed_families = VIEW_RULES.get(value_kind or "", frozenset())
    for view in entry.get("allowed_views", []):
        family, _ = parse_view(view)
        if family == "default":
            block("view_not_allowed",
                  "default 是 allowed_views[0] 的自动别名，不能显式声明", key=key)
        elif family == "delta":
            if not entry.get("baseline_id"):
                block("view_not_allowed",
                      "delta 视图只给有 baseline_id 的条目自动生成，这条没有 baseline_id", key=key)
        elif family not in allowed_families:
            block(
                "view_not_allowed",
                f"视图 {view} 与 value_kind={value_kind} 不相容"
                f"（只允许 {'/'.join(sorted(allowed_families)) or '（无）'}；"
                f"percent_N 只给 ratio|percent，int 只给 count，percentage_point 只能 decimal_N）",
                key=key,
                extra={"view": view, "value_kind": value_kind},
            )


# ——————————————————————— 视图渲染（build_evidence_tex 用）———————————————————————

def default_view(entry: Mapping[str, Any]) -> str:
    """`default` = `allowed_views[0]`（计划 §7-1）。"""
    views = entry.get("allowed_views") or []
    if not views:
        raise LedgerError(f"条目 {entry.get('key')} 没有 allowed_views，生成不了 default 视图")
    return views[0]


def render_view(entry: Mapping[str, Any], view: str) -> str:
    """把一条台账渲染成某个视图的**宏正文**。一律从 `exact_value` 再量化（先算后舍）。

    - `decimal_N` —— 量化到 N 位小数（`ROUND_HALF_EVEN`）
    - `percent_N` —— `ratio` 先 ×100，`percent` 原样；量化后加 `\\%`
    - `int`       —— 量化到 0 位
    - `delta`     —— 带符号 + `~单位`（单位为空则不加后缀）
    - `default`   —— `allowed_views[0]` 的值
    """
    if view == "default":
        return render_view(entry, default_view(entry))
    source = entry.get("exact_value", entry.get("raw_value"))
    if source is None:
        raise LedgerError(f"条目 {entry.get('key')} 没有值，生成不了宏")
    exact = to_decimal(source, what=f"{entry.get('key')}.exact_value")
    value_kind = entry.get("value_kind")
    family, digits = parse_view(view)
    if family == "decimal":
        return format_decimal(quantize(exact, digits or 0))
    if family == "percent":
        base = exact if value_kind == "percent" else metrics.ratio_to_percent(exact)
        return format_decimal(quantize(base, digits or 0)) + r"\%"
    if family == "int":
        return format_decimal(quantize(exact, 0))
    if family == "delta":
        q = quantize(exact, int(entry.get("precision", 0)))
        text = ("+" if q > 0 else "") + format_decimal(q)
        unit = (entry.get("unit") or "").strip()
        return f"{text}~{unit}" if unit else text
    raise LedgerError(f"未知视图 {view}（条目 {entry.get('key')}）")
