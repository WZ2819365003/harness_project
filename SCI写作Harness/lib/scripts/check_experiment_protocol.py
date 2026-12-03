#!/usr/bin/env python3
"""S1 实验协议闸（设计稿 §3.2「实验登记」；切片 2 §3A-A4 / §6A-5）。**只读。**

输入：`config/experiments.json`（过 `experiments.schema.json`）+ `evidence/ledger.json`（必需；缺 → error 2）。

| rule | severity | 判什么 |
|---|---|---|
| `experiments_missing` | block | `config/experiments.json` 不存在 |
| `experiment_schema_invalid` | block | 不过 schema；`experiment_id` 重复；日期读不出来（没法比先后就不许放行） |
| `information_after_origin` | block | `record_kind=forecast`（缺省）的实验信息集里有一条 `available_at > forecast_origin`（用了预测起点之后才有的信息） |
| `pool_origin_mismatch` | block | 同一 `evaluation_pool_id` 的实验 `forecast_origin` 不全相同（W6：起点改不动——不论 `record_kind`） |
| `pool_tainted_by_selection` | block | 某 `evaluation_pool_id` 曾被 `purpose=selection` 的实验用过，其余实验在这个池上还标 `independent_test=true`（**跨实验按池追踪**，换实验 ID 也追得到） |
| `baseline_fk_missing` | block | 实验的 `baseline_id` 非空却不在登记表里 |
| `ledger_experiment_unknown` | block | 台账条目的 `experiment_id` / `baseline_id` 不在登记表里 |

时间比较：`forecast_origin` / `available_at` 取 ISO 日期或日期时间（`YYYY-MM-DD[THH:MM[:SS]]`）。
两边都带时刻 → 按时刻比；任一边只有日期 → 按日期比（同一天算不晚于起点）。

**非预测记录（W6，切片 3 待办 W6）**：`record_kind: non_forecast_outcome`（必须写 `why_not_forecast`）登记
竞赛结果这类「用了起点之后的信息、不是起点上的预测」的读数。本闸对它**不报** `information_after_origin`，
但日期、信息集结构照旧校验，`forecast_origin` 照旧写**真实预测起点**——与同池实验不一致就是
`pool_origin_mismatch`（把起点改成信息截止日来绕 `information_after_origin` 的做法由此堵住）。
它的台账键不得支撑主张（`claim_uses_non_forecast`，`check_research_readiness` / `check_ledger`），
正文只能在无主张锚、断言 `relation: outcome` 的段里引用（`non_forecast_in_claim_paragraph`，
`check_outline` / `check_numbers`）；这几处共用本模块的 `load_non_forecast_experiments()` 与
`non_forecast_keys()`，「哪些键算非预测」只有一个解释。

用法：
  uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/check_experiment_protocol.py --target review
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402

EXPERIMENTS_FILE = "config/experiments.json"
LEDGER_FILE = "evidence/ledger.json"

#: `record_kind` 的两个取值（`experiments.schema.json`；缺省 forecast）。
FORECAST = "forecast"
NON_FORECAST = "non_forecast_outcome"


def record_kind(exp: Mapping[str, Any]) -> str:
    """实验记录的种类；没写 → forecast（schema 的缺省）。"""
    return exp.get("record_kind", FORECAST)


def load_non_forecast_experiments(config_dir: Path) -> dict[str, str]:
    """`config/experiments.json` 里**不是** forecast 的实验：`{experiment_id: why_not_forecast}`。

    文件缺 → `{}`（登记表在不在归 S1 本闸的 `experiments_missing` 管）；不是合法 JSON 或没有
    `experiments` 数组 → `ValueError`（判不出哪些键是非预测的就不放行 → error 2）。
    `record_kind` 写了 forecast 以外的任何值都按非预测算（不认识的值由本闸的 schema 校验拦，
    下游闸只往严里判）。
    """
    f = config_dir / "experiments.json"
    if not f.is_file():
        return {}
    try:
        doc = json.loads(f.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{EXPERIMENTS_FILE} 不是合法 JSON：{exc}（判不出哪些实验是非预测记录）") from exc
    exps = doc.get("experiments") if isinstance(doc, dict) else None
    if not isinstance(exps, list):
        raise ValueError(f"{EXPERIMENTS_FILE} 没有 experiments 数组（判不出哪些实验是非预测记录）")
    out: dict[str, str] = {}
    for e in exps:
        if isinstance(e, dict) and isinstance(e.get("experiment_id"), str) and record_kind(e) != FORECAST:
            out[e["experiment_id"]] = str(e.get("why_not_forecast") or "")
    return out


def non_forecast_keys(
    entries: Iterable[Mapping[str, Any]], non_forecast: Mapping[str, str]
) -> dict[str, dict[str, Any]]:
    """台账里哪些键算**非预测证据**：`{key: {"experiment_id", "field", "via"}}`。

    - 直接：条目的 `experiment_id` 或 `baseline_id` 是非预测记录（`field` 记是哪一个，`via=[]`）；
    - 传递：`derived_from`（递归）里有非预测键（`field="derived_from"`，`via` = 从本键到那条直接键的上游链）。
      否则把非预测键包一层派生键（实验登记成别的）就能绕过去。
    """
    if not non_forecast:
        return {}
    by_key = {
        e["key"]: e for e in entries
        if isinstance(e, Mapping) and isinstance(e.get("key"), str)
    }
    out: dict[str, dict[str, Any]] = {}
    for key, e in by_key.items():
        for field_name in ("experiment_id", "baseline_id"):
            ref = e.get(field_name)
            if isinstance(ref, str) and ref in non_forecast:
                out[key] = {"experiment_id": ref, "field": field_name, "via": []}
                break
    changed = True
    while changed:
        changed = False
        for key, e in by_key.items():
            if key in out:
                continue
            ups = e.get("derived_from") or []
            for up in ups if isinstance(ups, list) else []:
                if isinstance(up, str) and up in out:
                    out[key] = {"experiment_id": out[up]["experiment_id"], "field": "derived_from",
                                "via": [up, *out[up]["via"]]}
                    changed = True
                    break
    return out


def describe_non_forecast(key: str, info: Mapping[str, Any]) -> str:
    """一句话说清键为什么算非预测（给 finding 的 message 用）。"""
    if info["field"] == "derived_from":
        chain = " → ".join([key, *info["via"]])
        return f"键 {key} 经 derived_from（{chain}）派生自非预测记录 {info['experiment_id']} 的键"
    return f"键 {key} 的 {info['field']}={info['experiment_id']} 是非预测记录（record_kind={NON_FORECAST}）"


def _schema_errors(doc: Any) -> list[str]:
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012

    schemas = paths.schemas_dir()
    resources = []
    for f in sorted(schemas.glob("*.schema.json")):
        contents = json.loads(f.read_text(encoding="utf-8"))
        resources.append((contents["$id"], Resource.from_contents(contents, default_specification=DRAFT202012)))
    root = json.loads((schemas / "experiments.schema.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator({"$ref": root["$id"]}, registry=Registry().with_resources(resources))
    return [
        f"{'/'.join(str(p) for p in e.path) or '(顶层)'}: {e.message}"
        for e in sorted(validator.iter_errors(doc), key=lambda e: [str(p) for p in e.path])
    ]


def parse_when(text: str) -> datetime | date:
    """ISO 日期或日期时间；读不出来抛 ValueError。"""
    s = str(text).strip()
    try:
        if len(s) == 10:
            return date.fromisoformat(s)
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{text!r} 不是 ISO 日期/日期时间") from exc


def is_after(available: datetime | date, origin: datetime | date) -> bool:
    """`available > origin`？任一边只有日期 → 按日期比。"""
    if isinstance(available, datetime) and isinstance(origin, datetime):
        if (available.tzinfo is None) != (origin.tzinfo is None):
            return available.replace(tzinfo=None) > origin.replace(tzinfo=None)
        return available > origin
    a = available.date() if isinstance(available, datetime) else available
    o = origin.date() if isinstance(origin, datetime) else origin
    return a > o


def main(args: argparse.Namespace) -> GateResult:
    P = paths.project_paths()
    result = GateResult(target=args.target)

    ledger_f = P["evidence"] / "ledger.json"
    if not ledger_f.exists():
        raise FileNotFoundError(f"{LEDGER_FILE} 不存在：{ledger_f}（先跑 build_ledger.py）")
    ledger_doc = json.loads(ledger_f.read_text(encoding="utf-8"))

    exp_f = P["config"] / "experiments.json"
    if not exp_f.exists():
        result.add(Finding(
            file=EXPERIMENTS_FILE, line=0, rule="experiments_missing", severity="block",
            message=(
                "没有实验登记 config/experiments.json：每项实验/评估须登记预测起点、信息集、"
                "用途（selection/evaluation）与评估池（设计稿 §3.2）。没登记就无法判信息泄漏与选型污染"
            ),
        ))
        return result
    try:
        doc = json.loads(exp_f.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        result.add(Finding(
            file=EXPERIMENTS_FILE, line=0, rule="experiment_schema_invalid", severity="block",
            message=f"config/experiments.json 不是合法 JSON：{exc}",
        ))
        return result

    errors = _schema_errors(doc)
    if errors:
        for err in errors[:20]:
            result.add(Finding(
                file=EXPERIMENTS_FILE, line=0, rule="experiment_schema_invalid", severity="block",
                message=f"不过 experiments.schema.json：{err}",
            ))
        return result

    experiments: list[dict[str, Any]] = doc.get("experiments", [])
    by_id: dict[str, dict[str, Any]] = {}
    for e in experiments:
        eid = e["experiment_id"]
        if eid in by_id:
            result.add(Finding(
                file=EXPERIMENTS_FILE, line=0, rule="experiment_schema_invalid", severity="block",
                message=f"experiment_id {eid} 重复登记：外键与按池追踪都要求 ID 唯一",
                extra={"experiment_id": eid},
            ))
        by_id[eid] = e

    # —— 信息集：available_at ≤ forecast_origin（逐条；非预测记录只校验日期，不判起点后信息）——
    pool_origins: dict[str, dict[str, list[str]]] = {}
    for e in experiments:
        eid = e["experiment_id"]
        try:
            origin = parse_when(e["forecast_origin"])
        except ValueError as exc:
            result.add(Finding(
                file=EXPERIMENTS_FILE, line=0, rule="experiment_schema_invalid", severity="block",
                message=f"实验 {eid} 的 forecast_origin 读不出来（{exc}）：没法比先后就不许放行",
                extra={"experiment_id": eid, "field": "forecast_origin"},
            ))
            continue
        pool_origins.setdefault(e["evaluation_pool_id"], {}).setdefault(origin.isoformat(), []).append(eid)
        is_forecast = record_kind(e) == FORECAST
        for i, info in enumerate(e.get("information_set") or []):
            try:
                avail = parse_when(info["available_at"])
            except ValueError as exc:
                result.add(Finding(
                    file=EXPERIMENTS_FILE, line=0, rule="experiment_schema_invalid", severity="block",
                    message=f"实验 {eid} 信息集第 {i + 1} 条（{info.get('source')}）的 available_at 读不出来（{exc}）",
                    extra={"experiment_id": eid, "field": "available_at", "index": i},
                ))
                continue
            if is_forecast and is_after(avail, origin):
                result.add(Finding(
                    file=EXPERIMENTS_FILE, line=0, rule="information_after_origin", severity="block",
                    message=(
                        f"实验 {eid} 用了预测起点之后才有的信息：{info.get('source')} available_at="
                        f"{info['available_at']} > forecast_origin={e['forecast_origin']}（信息泄漏）"
                    ),
                    extra={"experiment_id": eid, "source": info.get("source"),
                           "available_at": info["available_at"], "forecast_origin": e["forecast_origin"]},
                ))

    # —— 同池同起点（W6）：起点是池的属性，改一条实验的起点来绕 information_after_origin 就对不上 ——
    for pool, origins in pool_origins.items():
        if len(origins) > 1:
            detail = "；".join(f"{o}：{'、'.join(ids)}" for o, ids in origins.items())
            result.add(Finding(
                file=EXPERIMENTS_FILE, line=0, rule="pool_origin_mismatch", severity="block",
                message=(
                    f"评估池 {pool} 里的实验预测起点不一致（{detail}）：同一评估池只有一个真实预测起点。"
                    f"用了起点之后信息的读数不能靠把 forecast_origin 改成信息截止日来放行——"
                    f"起点写真实值，那条记录登记为 record_kind={NON_FORECAST} 并写 why_not_forecast；"
                    f"真是另一个起点上的评估就另开一个 evaluation_pool_id"
                ),
                extra={"evaluation_pool_id": pool, "origins": origins},
            ))

    # —— 选型污染：跨实验按 evaluation_pool_id 追踪 ——
    selection_users: dict[str, list[str]] = {}
    for e in experiments:
        if e["purpose"] == "selection":
            selection_users.setdefault(e["evaluation_pool_id"], []).append(e["experiment_id"])
    for e in experiments:
        pool = e["evaluation_pool_id"]
        users = [u for u in selection_users.get(pool, []) if u != e["experiment_id"]]
        tainted_by_self = e["purpose"] == "selection"
        if e.get("independent_test") and (users or tainted_by_self):
            who = "、".join(users) if users else f"{e['experiment_id']} 自己（purpose=selection）"
            result.add(Finding(
                file=EXPERIMENTS_FILE, line=0, rule="pool_tainted_by_selection", severity="block",
                message=(
                    f"实验 {e['experiment_id']} 在评估池 {pool} 上标了 independent_test=true，"
                    f"但这个池被 {who} 用来做过选型：参与过选型的池不是独立测试（换实验 ID 也追得到）"
                ),
                extra={"experiment_id": e["experiment_id"], "evaluation_pool_id": pool,
                       "selection_experiments": users or [e["experiment_id"]]},
            ))

    # —— 外键：baseline_id ∈ 登记表 ∪ {null} ——
    for e in experiments:
        base = e.get("baseline_id")
        if base is not None and base not in by_id:
            result.add(Finding(
                file=EXPERIMENTS_FILE, line=0, rule="baseline_fk_missing", severity="block",
                message=f"实验 {e['experiment_id']} 的 baseline_id={base} 不在登记表里（只能是已登记实验或 null）",
                extra={"experiment_id": e["experiment_id"], "baseline_id": base},
            ))

    # —— 台账条目的 experiment_id / baseline_id 必须已登记 ——
    for entry in ledger_doc.get("entries", []):
        if not isinstance(entry, dict):
            continue
        for field_name in ("experiment_id", "baseline_id"):
            ref = entry.get(field_name)
            if ref and ref not in by_id:
                result.add(Finding(
                    file=LEDGER_FILE, line=0, rule="ledger_experiment_unknown", severity="block",
                    message=(
                        f"台账条目 {entry.get('key')} 的 {field_name}={ref} 不在 config/experiments.json 里："
                        f"引用了没登记的实验，就查不了它的信息集与评估池"
                    ),
                    extra={"key": entry.get("key"), "field": field_name, "experiment_id": ref},
                ))
    return result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="S1 实验协议闸：信息集不晚于预测起点（非预测记录除外）、同池同起点、选型池不得标独立测试、实验外键齐全（只读）",
        prog="check_experiment_protocol.py",
    )
