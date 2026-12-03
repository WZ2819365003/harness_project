#!/usr/bin/env python3
"""授权源的读取与**绑定规则**（计划 §3.6 / §3.7 / §7-4）。

`check_outline.py`、`check_numbers.py`、`build_writing_tasks.py`、`build_claim_index.py`
四个脚本共用这一份：授权源怎么读、键与断言怎么算「相符」，只能有一个解释。

**授权源 = `outline/assertions.lock.json`**，不是工作副本 `assertions.json`。
改工作副本不改 lock，`check_numbers` 一个字都不认（用例 21-4）；lock 与工作副本摘要不一致
由 `check_outline` 报 `assertions_changed_after_freeze`（用例 25-2）。

**集合成员规则**（计划 §7-4 裁决）——对断言 A 与它授权的键 K：

1. `K.metric_id == A.metric_id`；
2. K 有 `baseline_id`（差值/派生键）→ `K.experiment_id == A.experiment_id` 且
   `K.baseline_id == A.baseline_id`；
3. K 没有 `baseline_id` → `K.experiment_id ∈ {A.experiment_id, A.baseline_id}`。

第 3 条是必须的：「当前模型相对基线把 MAPE 降到 X」这句里，基线那一端的键
`experiment_id` 就是 `A.baseline_id`，逐字相等判法会把它判成错配，比较句永远写不出来。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from core.paths import schemas_dir

__all__ = [
    "BindingError",
    "Assertion",
    "AuthorizedParagraph",
    "AuthorizationSource",
    "validate",
    "read_json",
    "sha256_file",
    "load_authorization_source",
    "load_assertions_doc",
    "load_lock_doc",
    "source_from_doc",
    "load_ledger",
    "load_claims",
    "mismatch_reason",
    "key_matches_assertion",
]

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


class BindingError(RuntimeError):
    """授权源/台账/主张表读不了 → `execution_status=error` → 两目标都 2。"""


# ——————————————————————————— 小工具 ———————————————————————————

def read_json(path: Path, *, what: str) -> Any:
    if not path.is_file():
        raise BindingError(f"没有{what}：{path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BindingError(f"{path} 不是合法 JSON：{exc}") from exc


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _registry():
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012

    resources = []
    for name in _SCHEMA_FILES:
        contents = json.loads((schemas_dir() / name).read_text(encoding="utf-8"))
        resources.append(
            (contents["$id"], Resource.from_contents(contents, default_specification=DRAFT202012))
        )
    return Registry().with_resources(resources)


def validate(instance: Any, schema_name: str, *, pointer: str | None = None, what: str) -> None:
    """过 schema（可带 `#/$defs/…` 指针），不过就 `BindingError` → error → 2。"""
    from jsonschema import Draft202012Validator

    contents = json.loads((schemas_dir() / schema_name).read_text(encoding="utf-8"))
    validator = Draft202012Validator(
        {"$ref": contents["$id"] + (pointer or "")}, registry=_registry()
    )
    errors = sorted(validator.iter_errors(instance), key=lambda e: list(e.path))
    if errors:
        detail = "\n".join(f"  {list(e.path)}: {e.message}" for e in errors[:10])
        raise BindingError(f"{what} 不过 {schema_name}{pointer or ''}：\n{detail}")


# ——————————————————————————— 授权源 ———————————————————————————

@dataclass
class Assertion:
    """授权源里的一条断言（带它所属的段与节，报 finding 时要点名）。"""

    assertion_id: str
    claim_id: str
    evidence_keys: list[str]
    relation: str
    paragraph_id: str
    section: str
    metric_id: str | None = None
    experiment_id: str | None = None
    baseline_id: str | None = None
    note: str = ""
    raw: dict = field(default_factory=dict)


@dataclass
class AuthorizedParagraph:
    paragraph_id: str
    section: str
    claims: list[str]
    assertions: list[Assertion]
    outline_text: str = ""

    @property
    def authorized_keys(self) -> dict[str, list[Assertion]]:
        """键 → 授权它的断言们（段内 `\\EV` 的键必须 ⊆ 这个集合，计划 §3.7）。"""
        out: dict[str, list[Assertion]] = {}
        for a in self.assertions:
            for key in a.evidence_keys:
                out.setdefault(key, []).append(a)
        return out


@dataclass
class AuthorizationSource:
    """`outline/assertions.lock.json`（或未冻结时的 `assertions.json`）里的段落表。"""

    paragraphs: list[AuthorizedParagraph]
    doc: dict
    sha256: str = ""
    frozen_at: str = ""
    path: str = ""

    def paragraph(self, paragraph_id: str) -> AuthorizedParagraph | None:
        for p in self.paragraphs:
            if p.paragraph_id == paragraph_id:
                return p
        return None

    @property
    def paragraph_ids(self) -> list[str]:
        return [p.paragraph_id for p in self.paragraphs]

    def sections(self) -> dict[str, list[AuthorizedParagraph]]:
        out: dict[str, list[AuthorizedParagraph]] = {}
        for p in self.paragraphs:
            out.setdefault(p.section, []).append(p)
        return out

    def assertion(self, assertion_id: str) -> Assertion | None:
        for p in self.paragraphs:
            for a in p.assertions:
                if a.assertion_id == assertion_id:
                    return a
        return None


#: 每段必填的字段（`assertions.schema.json#/$defs/paragraph` 的 `required`）。
PARAGRAPH_REQUIRED: tuple[tuple[str, type, str], ...] = (
    ("paragraph_id", str, "`% @P` 靠它定位，缺了就判不出归属"),
    ("section", str, "段属于哪一节——任务卡与落点索引都按它分组"),
    ("claims", list, "本段的主张锚；空数组是「这段不承载主张」，缺字段是「没写」"),
    ("assertions", list, "本段的断言；空数组是「这段没有结果数字」，缺字段是「没写」"),
)

#: 每条断言必填的字段（同 schema 的 `$defs/assertion` 的 `required`）。
#: **`metric_id` / `experiment_id` 不在此列**：它们的「为空或通配」是**口径**约束，
#: 归 `check_outline` 的 `wildcard_binding`(block)，不是结构错（D7 裁决 5 明写）。
ASSERTION_REQUIRED: tuple[tuple[str, type, str], ...] = (
    ("assertion_id", str, "`% @A` 靠它定位"),
    ("claim_id", str, "这条断言服务哪个主张"),
    ("evidence_keys", list, "本断言授权的证据键；空数组是「不带数字」，缺字段是「没写」"),
    ("relation", str, "value / difference / comparison / trend"),
)

#: 写了就必须是字符串的可选字段（值是不是通配另说，那归 `wildcard_binding`）。
ASSERTION_OPTIONAL_STR: tuple[str, ...] = ("metric_id", "experiment_id", "baseline_id", "note")

_TYPE_NAMES = {str: "字符串", list: "数组"}


def _require(holder: Mapping[str, Any], field_name: str, typ: type, why: str, where: str) -> Any:
    if field_name not in holder:
        raise BindingError(
            f"{where} 缺 {field_name}（{why}）：缺字段不是「空值」，是这份文件没写全。\n"
            f"  先跑 build_assertions.py 重新生成（结构由生成侧在落盘前把关）"
        )
    value = holder[field_name]
    if not isinstance(value, typ):
        raise BindingError(
            f"{where}.{field_name} 必须是{_TYPE_NAMES.get(typ, typ.__name__)}，"
            f"实际是 {type(value).__name__}"
        )
    if typ is str and not value:
        raise BindingError(f"{where}.{field_name} 是空串（{why}）")
    return value


def _paragraphs_from_doc(doc: Mapping[str, Any], *, what: str = "断言表") -> list[AuthorizedParagraph]:
    """把断言表文档解析成段落表。**结构损坏一律抛 `BindingError`**（D6 裁决 9 + D7 裁决 5）。

    D6 只补了 `paragraphs` 这一层：顶层缺它会 error 2，可段里缺什么照旧给默认值。
    Codex 第 2 轮实测的假绿就踩在这道缝上——`{"paragraphs":[{"paragraph_id":"p1"}]}`
    被读成「一段、零条断言、没问题」，`check_outline` 退 0、`eligible=true`，
    而这份文件连 `section` / `claims` / `assertions` 都没有。

    裁决 5 的分工：**必填结构与类型**（每段四个字段、每条断言四个字段）缺了就是 error 2；
    只有 `wildcard_binding` 这类**口径**约束留给语义 rule——`metric_id` 写成 `*` 或干脆
    不写，都得让 `check_outline` 报出那条 block，不能变成执行错误。
    """
    if not isinstance(doc, Mapping):
        raise BindingError(f"{what}的顶层必须是对象，实际是 {type(doc).__name__}")
    if "paragraphs" not in doc:
        raise BindingError(
            f"{what}里没有 paragraphs：零个段落不是「没问题」，是这份文件根本不是断言表。\n"
            f"  先跑 build_assertions.py 重新生成（结构由生成侧在落盘前把关）"
        )
    raw_paragraphs = doc["paragraphs"]
    if not isinstance(raw_paragraphs, list):
        raise BindingError(
            f"{what}的 paragraphs 必须是数组，实际是 {type(raw_paragraphs).__name__}"
        )

    paragraphs: list[AuthorizedParagraph] = []
    for i, p in enumerate(raw_paragraphs):
        where = f"{what} paragraphs[{i}]"
        if not isinstance(p, Mapping):
            raise BindingError(f"{where} 必须是对象，实际是 {type(p).__name__}")
        values: dict[str, Any] = {}
        for field_name, typ, why in PARAGRAPH_REQUIRED:
            values[field_name] = _require(p, field_name, typ, why, where)
        pid = values["paragraph_id"]
        raw_claims = values["claims"]
        for k, anchor in enumerate(raw_claims):
            if not isinstance(anchor, str) or not anchor:
                raise BindingError(f"{where}.claims[{k}] 必须是非空字符串，实际是 {anchor!r}")
        raw_assertions = values["assertions"]
        if "outline_text" in p and not isinstance(p["outline_text"], str):
            raise BindingError(
                f"{where}.outline_text 必须是字符串，实际是 {type(p['outline_text']).__name__}"
            )

        assertions: list[Assertion] = []
        for j, a in enumerate(raw_assertions):
            awhere = f"{where}.assertions[{j}]"
            if not isinstance(a, Mapping):
                raise BindingError(f"{awhere} 必须是对象，实际是 {type(a).__name__}")
            avalues: dict[str, Any] = {}
            for field_name, typ, why in ASSERTION_REQUIRED:
                avalues[field_name] = _require(a, field_name, typ, why, awhere)
            aid = avalues["assertion_id"]
            keys = avalues["evidence_keys"]
            for k, key in enumerate(keys):
                if not isinstance(key, str) or not key:
                    raise BindingError(
                        f"{awhere}.evidence_keys[{k}] 必须是非空字符串，实际是 {key!r}"
                    )
            for field_name in ASSERTION_OPTIONAL_STR:
                if field_name in a and not isinstance(a[field_name], str):
                    raise BindingError(
                        f"{awhere}.{field_name} 必须是字符串，"
                        f"实际是 {type(a[field_name]).__name__}"
                    )
            assertions.append(
                Assertion(
                    assertion_id=aid,
                    claim_id=avalues["claim_id"],
                    evidence_keys=list(keys),
                    relation=avalues["relation"],
                    paragraph_id=pid,
                    section=values["section"],
                    metric_id=a.get("metric_id"),
                    experiment_id=a.get("experiment_id"),
                    baseline_id=a.get("baseline_id"),
                    note=a.get("note", ""),
                    raw=dict(a),
                )
            )
        paragraphs.append(
            AuthorizedParagraph(
                paragraph_id=pid,
                section=values["section"],
                claims=list(raw_claims),
                assertions=assertions,
                outline_text=p.get("outline_text", ""),
            )
        )
    return paragraphs


def source_from_doc(
    doc: Mapping[str, Any], *, sha256: str = "", frozen_at: str = "", path: str = "", what: str = "断言表"
) -> AuthorizationSource:
    """把一份断言表文档包成 `AuthorizationSource`（结构坏 → `BindingError`）。"""
    return AuthorizationSource(
        paragraphs=_paragraphs_from_doc(doc, what=what),
        doc=dict(doc),
        sha256=sha256,
        frozen_at=frozen_at,
        path=path,
    )


def load_lock_doc(outline_dir: Path, *, validate_schema: bool = True) -> dict:
    """读 `outline/assertions.lock.json` 的**原始 JSON**。缺 → `BindingError`。

    `check_outline` 要拿它内嵌的副本与工作副本逐字段比（D6 裁决 5），而且**不能**先过
    schema——`metric_id` 在 schema 里写死了 `not: {const: "*"}`，先过 schema 的话
    通配口径会变成执行错误，`wildcard_binding` 这条 block 就永远报不出来（§9-1 裁决）。
    """
    lock_path = outline_dir / "assertions.lock.json"
    lock = read_json(lock_path, what="授权源")
    if validate_schema:
        validate(lock, "assertions.schema.json", pointer="#/$defs/assertions_lock",
                 what=str(lock_path))
    if not isinstance(lock, Mapping) or "assertions" not in lock:
        raise BindingError(f"{lock_path} 里没有 assertions 副本：这不是一份授权源")
    return dict(lock)


def load_authorization_source(outline_dir: Path) -> AuthorizationSource:
    """读**授权源** `outline/assertions.lock.json`。缺 → error（计划 §3.7）。"""
    lock_path = outline_dir / "assertions.lock.json"
    if not lock_path.is_file():
        raise BindingError(
            f"没有授权源：{lock_path}\n"
            f"  数值检查的允许键集只认冻结后的断言表——没有它就没有可核的授权范围，\n"
            f"  这不是「没问题」，是没查。先跑 build_assertions.py --freeze"
        )
    lock = read_json(lock_path, what="授权源")
    validate(lock, "assertions.schema.json", pointer="#/$defs/assertions_lock",
             what=str(lock_path))
    doc = lock["assertions"]
    return AuthorizationSource(
        paragraphs=_paragraphs_from_doc(doc, what="授权源 outline/assertions.lock.json"),
        doc=doc,
        sha256=lock.get("sha256", ""),
        frozen_at=lock.get("frozen_at", ""),
        path="outline/assertions.lock.json",
    )


def load_assertions_doc(outline_dir: Path, *, validate_schema: bool = True) -> AuthorizationSource:
    """读**工作副本** `outline/assertions.json`（`check_outline` 查的是它）。

    `validate_schema=False` 给 `check_outline` 用：schema 里 `metric_id` 已经写死了
    `not: {const: "*"}` 与 `minLength: 1`，先过 schema 的话通配/空口径会变成
    `execution_status=error`，计划 §7 定稿的 `wildcard_binding`(block) 就永远报不出来。
    生成侧（`build_assertions.py`）照旧过 schema——结构错在落盘前拦住。
    """
    path = outline_dir / "assertions.json"
    doc = read_json(path, what="断言表")
    if validate_schema:
        validate(doc, "assertions.schema.json", what=str(path))
    return AuthorizationSource(
        paragraphs=_paragraphs_from_doc(doc, what="工作副本 outline/assertions.json"),
        doc=doc,
        sha256=sha256_file(path),
        path="outline/assertions.json",
    )


def load_ledger(evidence_dir: Path) -> dict[str, dict]:
    """读 `evidence/ledger.json` → `{key: entry}`。缺 → error（先跑 build_ledger.py）。"""
    path = evidence_dir / "ledger.json"
    if not path.is_file():
        raise BindingError(
            f"没有证据台账：{path}\n  先跑 lib/scripts/build_ledger.py（没有台账就没法判键存不存在）"
        )
    doc = read_json(path, what="证据台账")
    return {e["key"]: e for e in doc.get("entries", [])}


def load_claims(config_dir: Path) -> dict[str, dict]:
    """读 `config/claims.json` → `{claim_id: claim}`。"""
    path = config_dir / "claims.json"
    doc = read_json(path, what="主张表")
    validate(doc, "claims.schema.json", what=str(path))
    return {c["claim_id"]: c for c in doc.get("claims", [])}


# ——————————————————————————— 绑定规则（计划 §7-4）———————————————————————————

def mismatch_reason(entry: Mapping[str, Any], assertion: Assertion) -> str | None:
    """键与断言不相符的**原因**；相符则 None。"""
    key = entry.get("key", "?")
    k_metric = entry.get("metric_id")
    if k_metric != assertion.metric_id:
        return (
            f"键 {key} 的 metric_id={k_metric!r} 与断言 {assertion.assertion_id} 的 "
            f"metric_id={assertion.metric_id!r} 不符"
        )
    k_exp = entry.get("experiment_id")
    k_base = entry.get("baseline_id")
    if k_base:
        if k_exp != assertion.experiment_id or k_base != assertion.baseline_id:
            return (
                f"键 {key} 是差值键（experiment_id={k_exp!r}, baseline_id={k_base!r}），"
                f"与断言 {assertion.assertion_id} 的对照口径"
                f"（experiment_id={assertion.experiment_id!r}, baseline_id={assertion.baseline_id!r}）不符"
            )
        return None
    allowed = {assertion.experiment_id, assertion.baseline_id} - {None}
    if k_exp not in allowed:
        return (
            f"键 {key} 的 experiment_id={k_exp!r} 不在断言 {assertion.assertion_id} 的实验集合 "
            f"{sorted(x for x in allowed)} 里"
        )
    return None


def key_matches_assertion(entry: Mapping[str, Any], assertion: Assertion) -> bool:
    return mismatch_reason(entry, assertion) is None
