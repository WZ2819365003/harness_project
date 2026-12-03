#!/usr/bin/env python3
"""check_figure_spec.py —— S3 图规格闸（**只读**；计划 §6A-4 / §8-5；契约 §八、§十四）。

| rule | severity | 什么意思 |
|---|---|---|
| `figure_spec_missing` | block | `figures/figure_spec.json` 不存在 |
| `figure_spec_invalid` | block | 不是合法 JSON / 不过 `figure_spec.schema.json` / 图名重复 / 转换 DSL 或系列列算不出预期绘图数据 / override 或 `layout_allow`（W9-1）理由为空白 / 示意图结构不对（W7：`kind: schematic` 没有 `schematic` 对象、节点 < 2、id 重复、边端点不是规格里的节点或图元） |
| `figure_data_missing` | block | `data[].file` 在 `evidence/data/` 里不存在（或越出该目录） |
| `figure_key_unknown` | block | `data[].evidence_keys` 的键不在 `evidence/ledger.json` 里；示意图占位 `{MF:<fact_id>}` 不在 `config/method_facts.json`（或没有事实表 / 事实没有 value）、`{EV:<键>[@视图]}` 不在台账 / 不是数值条目 / 视图不在台账允许视图里 |
| `figure_key_quarantined` | block | 引了被隔离的证据键（`evidence_keys` 或 `{EV:}` 占位） |
| `figure_count_below_min` | gap | 规格行数（全部 `kind`）< 画像 `figure_count_min`（缺省 8）：SCI 论文至少规划这么多张图（W8-A，用户 2026-09-27「8–10 个图的下限」）；同时出 `Gap` 条目进缺口台账（review 1 / submission 2） |
| `figure_count_below_target` | warn | 下限 ≤ 行数 < 画像 `figure_count_target`（缺省 10） |

只要规格里有 `evidence_keys` 或 `{EV:}` 占位，就必须有 `evidence/ledger.json`（缺 → 执行错误 2：先跑 build_ledger.py）。
图数下限读 `config/paper.json` 指向的期刊画像（`figure_kit.spec.figure_count_policy`；两键缺省 8 / 10，期刊画像可以调低或调高）；
画像定不了或值写错 → 执行错误 2。规格过不了 schema 时不数图（先修规格）。
示意图占位的解析口径与 `draw_figures` / `check_figure_style` 共用 `figure_kit.schematic_spec`（契约 1.1 C-11）。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/check_figure_spec.py \\
        --target review|submission [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.paths import project_paths  # noqa: E402
from core import paths  # noqa: E402
from core.protocol import Finding, Gap, GateResult, run_gate_main  # noqa: E402
from figure_kit import plot_data  # noqa: E402
from figure_kit import schematic_spec as SS  # noqa: E402
from figure_kit.spec import figure_count_policy, load_profile, schema_errors  # noqa: E402

SPEC_FILE = "figures/figure_spec.json"
#: 图数缺口的责任方：规格由 fable / 主代理写（契约 §一）。
OWNER_FIGURE_PLAN = "fable / 主代理（图表规划：补 figures/figure_spec.json 规格行）"


def _line_finder(text: str):
    lines = text.split("\n")

    def find(*needles: str) -> int:
        for needle in needles:
            quoted = f'"{needle}"'
            for i, ln in enumerate(lines, start=1):
                if quoted in ln:
                    return i
        return 0

    return find


def _inside(base: Path, rel: str) -> Path | None:
    if not isinstance(rel, str) or not rel.startswith("data/"):
        return None
    p = (base / rel).resolve()
    try:
        p.relative_to((base / "data").resolve())
    except ValueError:
        return None
    return p


def _check_figure_count(result: GateResult, root: Path, spec: dict, line_of) -> None:
    """W8-A：数规格行（全部 kind），对画像下限 / 目标。画像定不了或写错 → 抛异常（执行错误 2）。"""
    profile, prof_path = load_profile(root)
    try:
        lo, hi = figure_count_policy(profile)
    except ValueError as exc:
        raise ValueError(f"{exc}（期刊画像 {prof_path}；键 figure_count_min / figure_count_target）") from exc
    try:
        prof_rel = prof_path.resolve().relative_to(paths.HARNESS_ROOT.resolve()).as_posix()
    except ValueError:
        prof_rel = str(prof_path)
    n = len(spec.get("figures") or [])
    extra = {"count": n, "min": lo, "target": hi, "profile": prof_rel}
    line = line_of("figures")
    if n < lo:
        result.add(Finding(
            file=SPEC_FILE, line=line, rule="figure_count_below_min", severity="gap",
            message=(f"图规格只有 {n} 张图，低于画像下限 {lo} 张（目标 {hi} 张；{prof_rel}）："
                     f"SCI 论文至少规划 {lo} 张图——补规格行（示意图 / 数据图都算）后重跑 S3"),
            extra=extra,
        ))
        result.add_gap(Gap(
            gap_id="figure_count_below_min",
            blocked_claims=[],
            closing_condition=(f"在 {SPEC_FILE} 补到至少 {lo} 张图（目标 {hi} 张；现有 {n} 张），"
                               f"每张写清 question / allowed_conclusion 与数据来源，重跑 S3（check_figure_spec）"),
            owner=OWNER_FIGURE_PLAN,
            status="open",
        ))
    elif n < hi:
        result.add(Finding(
            file=SPEC_FILE, line=line, rule="figure_count_below_target", severity="warn",
            message=(f"图规格有 {n} 张图，已过画像下限 {lo} 张、未到目标 {hi} 张（{prof_rel}）："
                     f"能补就补到 {hi} 张"),
            extra=extra,
        ))


def main(args: argparse.Namespace) -> GateResult:
    P = project_paths()
    root = P["root"]
    result = GateResult(target=args.target)
    spec_path = root / SPEC_FILE
    if not spec_path.is_file():
        return result.add(Finding(
            file=SPEC_FILE, line=0, rule="figure_spec_missing", severity="block",
            message="没有图规格 figures/figure_spec.json（S3 产物）：先按设计稿 §七 写规格，再画图",
        ))
    text = spec_path.read_text(encoding="utf-8")
    line_of = _line_finder(text)
    try:
        spec = json.loads(text)
    except json.JSONDecodeError as exc:
        return result.add(Finding(
            file=SPEC_FILE, line=exc.lineno, rule="figure_spec_invalid", severity="block",
            message=f"figure_spec.json 不是合法 JSON：{exc.msg}",
        ))

    errs = schema_errors(spec, "figure_spec.schema.json")
    for path, msg in errs[:20]:
        first = path.split("/")
        needle = None
        if len(first) >= 2 and first[0] == "figures" and first[1].isdigit():
            try:
                needle = spec["figures"][int(first[1])].get("name")
            except (KeyError, IndexError, TypeError, AttributeError):
                needle = None
        result.add(Finding(
            file=SPEC_FILE, line=line_of(needle) if needle else 0, rule="figure_spec_invalid",
            severity="block", message=f"不过 figure_spec.schema.json：{path}: {msg}",
            extra={"path": path},
        ))
    if errs:
        return result

    _check_figure_count(result, root, spec, line_of)

    evidence = P["evidence"]
    names: dict[str, int] = {}
    wanted_keys: list[tuple[str, str]] = []
    placeholder_rows: list[tuple[str, list[str]]] = []
    for idx, row in enumerate(spec.get("figures", [])):
        name = row["name"]
        ln = line_of(name)
        if name in names:
            result.add(Finding(
                file=SPEC_FILE, line=ln, rule="figure_spec_invalid", severity="block",
                message=f"图名 {name} 重复（第 {names[name] + 1} 与第 {idx + 1} 项）：产物文件名靠它",
                extra={"figure": name},
            ))
            continue
        names[name] = idx
        for j, ov in enumerate(row.get("style_overrides") or []):
            if len(str(ov.get("reason", "")).strip()) < 5:
                result.add(Finding(
                    file=SPEC_FILE, line=ln, rule="figure_spec_invalid", severity="block",
                    message=f"{name}.style_overrides[{j}]（{ov.get('key')}）理由去空白后不足 5 个字符（契约 §九）",
                    extra={"figure": name, "key": ov.get("key")},
                ))
        for j, al in enumerate(row.get("layout_allow") or []):
            if len(str(al.get("reason", "")).strip()) < 5:
                result.add(Finding(
                    file=SPEC_FILE, line=ln, rule="figure_spec_invalid", severity="block",
                    message=f"{name}.layout_allow[{j}]（{al.get('rule')}）理由去空白后不足 5 个字符（契约 §九 / §十六）",
                    extra={"figure": name, "rule": al.get("rule")},
                ))
        if row.get("kind") == "schematic":
            for msg in SS.structure_errors(row.get("schematic")):
                result.add(Finding(
                    file=SPEC_FILE, line=ln, rule="figure_spec_invalid", severity="block",
                    message=f"{name}：{msg}（契约 1.1 §二 / C-11）", extra={"figure": name},
                ))
        tokens = SS.placeholders(row.get("schematic"))
        if tokens:
            placeholder_rows.append((name, tokens))
            if any(SS.parse_token(t)[0] == "EV" for t in tokens):
                wanted_keys.append((name, "\0ev-placeholder"))
        data_ok = True
        for d in row.get("data") or []:
            p = _inside(evidence, d.get("file", ""))
            if p is None or not p.is_file():
                data_ok = False
                result.add(Finding(
                    file=SPEC_FILE, line=line_of(d.get("file", ""), name), rule="figure_data_missing",
                    severity="block",
                    message=f"{name} 的数据文件 {d.get('file')!r} 不在 evidence/data/ 里"
                            f"（图只许画已登记的证据数据）",
                    extra={"figure": name, "file": d.get("file")},
                ))
            for key in d.get("evidence_keys") or []:
                wanted_keys.append((name, key))
        if data_ok:
            try:
                plot_data.expected_series(row, evidence)
            except plot_data.PlotDataError as exc:
                result.add(Finding(
                    file=SPEC_FILE, line=ln, rule="figure_spec_invalid", severity="block",
                    message=f"{name}：按规格算不出预期绘图数据——{exc}（契约 §八）",
                    extra={"figure": name},
                ))

    if wanted_keys:
        ledger_path = evidence / "ledger.json"
        if not ledger_path.is_file():
            raise FileNotFoundError(
                "规格引用了证据键但没有 evidence/ledger.json：先跑 lib/scripts/build_ledger.py"
            )
        doc = json.loads(ledger_path.read_text(encoding="utf-8"))
        ledger = {e.get("key"): e for e in doc.get("entries", [])}
        for name, key in wanted_keys:
            if key == "\0ev-placeholder":
                continue
            entry = ledger.get(key)
            if entry is None:
                result.add(Finding(
                    file=SPEC_FILE, line=line_of(key, name), rule="figure_key_unknown", severity="block",
                    message=f"{name} 引的证据键 {key} 不在 evidence/ledger.json 里",
                    extra={"figure": name, "key": key},
                ))
            elif entry.get("status") == "quarantined":
                result.add(Finding(
                    file=SPEC_FILE, line=line_of(key, name), rule="figure_key_quarantined", severity="block",
                    message=f"{name} 引了被隔离的证据键 {key}（{entry.get('quarantine_reason', '未写理由')}）："
                            f"隔离的证据不得进图",
                    extra={"figure": name, "key": key},
                ))
    if placeholder_rows:
        sources = SS.load_sources(root)
        for name, tokens in placeholder_rows:
            _mapping, errors = SS.resolve_tokens(tokens, sources.facts, sources.ledger)
            for e in errors:
                result.add(Finding(
                    file=SPEC_FILE, line=line_of(e.token, name), rule=e.rule, severity="block",
                    message=f"{name} 的示意图占位 {e.token}：{e.message}",
                    extra={"figure": name, "key": e.key, "placeholder": e.token},
                ))
    return result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="S3 图规格闸（只读）：schema、数据文件在 evidence/data 内、证据键存在且未隔离、转换 DSL 可算、"
                    "图数不低于画像下限（缺省 8 张，目标 10 张）",
        prog="check_figure_spec.py",
    )
