#!/usr/bin/env python3
"""证据缺口清单：`台账/gaps.<T>.json` → `输出/证据缺口清单.<T>.md`（切片 2 §3A-A2 / §6A-6）。

runner 在 S2.5 及之后每次 `run` 后调 `write_report()`；手跑走 `lib/scripts/build_gap_report.py`。
**本清单不是放行真源**：放行只看闸的 gate_result 与 `台账/stages.json` 的闭包资格。

生成规则：

1. **按 `gap_id` 去重分组**；「出现阶段」按阶段表顺序列；`closing_condition` / `owner` /
   首次说明取**最早**出现的那个阶段（S2.5 是研究缺口的权威来源）；`blocked_claims` 取并集。
2. **`upstream_gap:<S>` 不单列**：展开成 S 的**源缺口**（S 自己的 `upstream_gap:*` 继续递归展开），
   把出现它的下游阶段合并进源缺口的「出现阶段」列，记作 `S5（经 S3）`。S 在缺口台账里一条
   源缺口都没有（例如它只报了 gap 级 finding、没有 `Gap` 对象）时，保留一行
   `upstream_gap:<S>` 并附 S 的 `summary.gap_ids`，不让缺口在展开时消失。
3. **未重验**：本槽状态为 STALE / PENDING 的阶段在报告头列出，并在「出现阶段」里标（未重验）——
   它们的缺口可能已过时，也可能根本还没判出来。
4. `not_implemented:*` 单独成段放在末尾（「这一项没查」与「查了有缺口」是两回事）。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from core import paths
from core import state as st
from core import store

__all__ = ["report_path", "collect", "render", "write_report", "UNVERIFIED_STATUSES"]

#: 本槽处于这些状态的阶段算「未重验」。
UNVERIFIED_STATUSES = ("STALE", "PENDING")


def report_path(root: Path, target: str) -> Path:
    return paths.project_paths(root)["output"] / f"证据缺口清单.{target}.md"


def _load_gaps(root: Path, target: str) -> tuple[list[dict[str, Any]], str | None, Path]:
    p = st.gaps_path(root, target)
    if not p.exists():
        return [], None, p
    data = p.read_bytes()
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{p} 不是合法 JSON（{exc}）") from exc
    gaps = [g for g in (doc.get("gaps") or []) if isinstance(g, dict) and g.get("gap_id")]
    return gaps, hashlib.sha256(data).hexdigest(), p


def collect(root: Path, target: str, *, table: st.StageTable | None = None) -> dict[str, Any]:
    """把缺口台账整理成报告的数据（纯读，便于测试）。"""
    tbl = table or st.load_stage_table()
    cur = st.status(root=root, table=tbl)
    gaps, gaps_sha, gaps_file = _load_gaps(root, target)
    order = {sid: i for i, sid in enumerate(tbl.ids)}

    def stage_of(g: dict[str, Any]) -> str:
        return str((g.get("extra") or {}).get("stage") or "?")

    by_stage: dict[str, list[dict[str, Any]]] = {}
    for g in gaps:
        by_stage.setdefault(stage_of(g), []).append(g)

    def sources(stage_id: str, seen: frozenset[str] = frozenset()) -> list[tuple[dict[str, Any], str]]:
        """S 的源缺口 `(gap, 源阶段)`：S 自己的非 upstream_gap 缺口 + 递归展开它的 upstream_gap。"""
        if stage_id in seen:
            return []
        out: list[tuple[dict[str, Any], str]] = []
        for g in by_stage.get(stage_id, []):
            gid = g["gap_id"]
            if gid.startswith("upstream_gap:"):
                out.extend(sources(gid.split(":", 1)[1], seen | {stage_id}))
            else:
                out.append((g, stage_id))
        return out

    groups: dict[str, dict[str, Any]] = {}

    def touch(gap: dict[str, Any], origin_stage: str, appear_stage: str, via: str | None) -> None:
        gid = gap["gap_id"]
        grp = groups.get(gid)
        rank = order.get(origin_stage, len(order))
        if grp is None or rank < grp["rank"]:
            base = {
                "gap_id": gid,
                "rank": rank,
                "first_stage": origin_stage,
                "closing_condition": gap.get("closing_condition", ""),
                "owner": gap.get("owner", ""),
                "status": gap.get("status", "open"),
            }
            if grp is None:
                grp = {**base, "blocked_claims": [], "appearances": {}}
                groups[gid] = grp
            else:
                grp.update(base)
        for c in gap.get("blocked_claims") or []:
            if c not in grp["blocked_claims"]:
                grp["blocked_claims"].append(c)
        prev = grp["appearances"].get(appear_stage)
        # 同一阶段既直接出现又经上游继承 → 记直接出现。
        if prev is None or (prev is not None and via is None):
            grp["appearances"][appear_stage] = via

    unexpanded: list[dict[str, Any]] = []
    for g in gaps:
        gid = g["gap_id"]
        here = stage_of(g)
        if gid.startswith("upstream_gap:"):
            src_stage = gid.split(":", 1)[1]
            srcs = sources(src_stage, frozenset({here}))
            if not srcs:
                summary = ((cur.get(src_stage) or {}).get(target) or {}).get("summary") or {}
                unexpanded.append({
                    "gap_id": gid, "stage": here, "source_stage": src_stage,
                    "summary_gap_ids": list(summary.get("gap_ids") or []),
                    "closing_condition": g.get("closing_condition", ""),
                    "owner": g.get("owner", ""),
                })
                continue
            for src, origin in srcs:
                touch(src, origin, here, via=src_stage)
        else:
            touch(g, here, here, via=None)

    def slot_status(sid: str) -> str:
        return ((cur.get(sid) or {}).get(target) or {}).get("status", "PENDING")

    rows = []
    for grp in groups.values():
        apps = sorted(grp["appearances"].items(), key=lambda kv: order.get(kv[0], len(order)))
        rows.append({
            **grp,
            "appearances": [
                {"stage": s, "via": via, "unverified": slot_status(s) in UNVERIFIED_STATUSES}
                for s, via in apps
            ],
        })
    rows.sort(key=lambda r: (r["rank"], r["gap_id"]))

    stages = [
        {
            "id": sid,
            "name": tbl.stage(sid).name,
            "enabled": tbl.stage(sid).enabled,
            "status": slot_status(sid),
            "stale_reason": ((cur.get(sid) or {}).get(target) or {}).get("stale_reason"),
            "forced": bool(((cur.get(sid) or {}).get(target) or {}).get("forced")),
        }
        for sid in tbl.ids
    ]
    return {
        "target": target,
        "project": root.name,
        "gaps_file": gaps_file,
        "gaps_sha256": gaps_sha,
        "stages": stages,
        "unverified": [s["id"] for s in stages if s["enabled"] and s["status"] in UNVERIFIED_STATUSES],
        "research": [r for r in rows if not r["gap_id"].startswith("not_implemented:")],
        "not_implemented": [r for r in rows if r["gap_id"].startswith("not_implemented:")],
        "unexpanded": unexpanded,
        "eligible": st.eligibility(root=root, table=tbl, current=cur)[target],
    }


def _cell(text: Any) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ") if text not in (None, "") else "—"


def _appear(apps: list[dict[str, Any]]) -> str:
    parts = []
    for a in apps:
        s = a["stage"]
        if a["via"]:
            s += f"（经 {a['via']}）"
        if a["unverified"]:
            s += "（未重验）"
        parts.append(s)
    return " · ".join(parts) or "—"


def render(data: dict[str, Any], *, now: str | None = None) -> str:
    target = data["target"]
    stamp = now or datetime.now().isoformat(timespec="seconds")
    src = "（缺口台账尚不存在）"
    if data["gaps_sha256"]:
        src = f"`台账/gaps.{target}.json`（sha256 {data['gaps_sha256'][:12]}…）"
    lines = [
        f"# 证据缺口清单 · {target}",
        "",
        f"> 项目：`{data['project']}` ｜ 目标：`{target}` ｜ 生成：{stamp} ｜ 来源：{src}",
        "> **本清单不是放行真源**：放行只看闸的 gate_result 与 `台账/stages.json` 的闭包资格"
        "（`harness_run.py status`）。改这份文件不会让任何闸变绿。",
        "",
    ]
    if data["unverified"]:
        lines.append(
            f"**未重验（{target} 槽 STALE/PENDING）：{'、'.join(data['unverified'])}** —— "
            f"这些阶段的缺口可能已过时，也可能还没判出来；以重跑后的清单为准。"
        )
    else:
        lines.append(f"未重验阶段：无（已实施阶段在 {target} 槽都跑过且未失效）。")
    eligible = [sid for sid, ok in data["eligible"].items() if ok]
    lines.append(
        f"可发表资格（publication_eligible，按必要闭包）：{'、'.join(eligible) if eligible else '无'}。"
    )
    research = data["research"]
    lines += [
        "",
        f"## 研究缺口（按 gap_id 去重，共 {len(research)} 条）",
        "",
        "「出现阶段」按阶段表顺序；`（经 S）` = 该阶段经 `upstream_gap:S` 继承；"
        "闭合条件与责任取最早出现的阶段。",
        "",
    ]
    if research:
        lines += ["| gap_id | 阻塞主张 | 出现阶段 | 闭合条件 | 责任 |", "|---|---|---|---|---|"]
        for r in research:
            lines.append(
                f"| `{r['gap_id']}` | {_cell('、'.join(r['blocked_claims']))} | {_appear(r['appearances'])} "
                f"| {_cell(r['closing_condition'])} | {_cell(r['owner'])} |"
            )
    else:
        lines.append("（无）")

    if data["unexpanded"]:
        lines += [
            "",
            "### 未能展开的上游缺口",
            "",
            "上游阶段在缺口台账里没有 `Gap` 对象（只报了 gap 级 finding），这里按它的 `summary.gap_ids` 列出：",
            "",
            "| gap_id | 出现阶段 | 上游 summary.gap_ids | 闭合条件 |",
            "|---|---|---|---|",
        ]
        for u in data["unexpanded"]:
            lines.append(
                f"| `{u['gap_id']}` | {u['stage']} | {_cell('、'.join(u['summary_gap_ids']))} "
                f"| {_cell(u['closing_condition'])} |"
            )

    ni = data["not_implemented"]
    lines += ["", f"## 未实施的必要检查（not_implemented:*，共 {len(ni)} 条）", ""]
    if ni:
        lines += ["| gap_id | 出现阶段 | 闭合条件 | 责任 |", "|---|---|---|---|"]
        for r in ni:
            lines.append(
                f"| `{r['gap_id']}` | {_appear(r['appearances'])} | {_cell(r['closing_condition'])} | {_cell(r['owner'])} |"
            )
    else:
        lines.append("（无）")

    lines += ["", f"## 阶段状态（{target} 槽）", "", "| 阶段 | 名称 | 状态 | 备注 |", "|---|---|---|---|"]
    for s in data["stages"]:
        notes = []
        if not s["enabled"]:
            notes.append("未实施")
        if s["status"] in UNVERIFIED_STATUSES and s["enabled"]:
            notes.append("未重验")
        if s["stale_reason"]:
            notes.append(s["stale_reason"])
        if s["forced"]:
            notes.append("--force 跑出，不可发表")
        lines.append(f"| {s['id']} | {s['name']} | {s['status']} | {_cell('；'.join(notes))} |")
    lines.append("")
    return "\n".join(lines)


def write_report(root: Path, target: str, *, table: st.StageTable | None = None) -> Path:
    """生成并原子写 `输出/证据缺口清单.<T>.md`，返回路径。"""
    if target not in st.SLOTS:
        raise ValueError(f"未知 target {target!r}")
    text = render(collect(root, target, table=table))
    return store.atomic_write_text(report_path(root, target), text)
