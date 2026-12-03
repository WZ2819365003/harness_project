#!/usr/bin/env python3
"""build_figure_spec_md.py —— `figures/figure_spec.json` → `figures/spec.md`（只供人读；计划 §3C；设计稿 §七）。

真源是 json；md 每次整份重写，头部记 json 的 sha256，**不要手改 md**。规格不过 schema → 执行错误 2（不出 md）。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/build_figure_spec_md.py [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import store  # noqa: E402
from core.paths import project_paths  # noqa: E402
from core.protocol import GateResult, run_gate_main  # noqa: E402
from figure_kit.spec import read_json, schema_errors, sha256_file  # noqa: E402

KIND_ZH = {
    "line": "折线", "bar": "柱图", "heatmap": "热力图", "scatter": "散点", "multi-panel": "多子图",
    "schematic": "示意图", "photo": "照片", "spectrogram": "时频图",
}


def _cell(v: Any) -> str:
    if v is None or v == "" or v == []:
        return "—"
    if isinstance(v, (list, dict)):
        v = json.dumps(v, ensure_ascii=False)
    return str(v).replace("|", "\\|").replace("\n", " ")


def render(spec: dict, sha: str) -> str:
    out = [
        "# 图规格（由 `figures/figure_spec.json` 生成，勿手改）",
        "",
        f"> 源文件 sha256：`{sha}`｜规格版本 {spec.get('version')}｜共 {len(spec.get('figures', []))} 张图",
        "> 风格与闸见 `assets/contracts/图表风格契约.md`；改规格请改 json 后重跑 `build_figure_spec_md.py`。",
        "",
        "| 图 | 图型 | 栏宽 | 要回答的问题 |",
        "|---|---|---|---|",
    ]
    for f in spec.get("figures", []):
        out.append(f"| `{f['name']}` | {KIND_ZH.get(f['kind'], f['kind'])} | {f['width']} | {_cell(f['question'])} |")
    for f in spec.get("figures", []):
        out += ["", f"## `{f['name']}`（{KIND_ZH.get(f['kind'], f['kind'])}，{f['width']} 栏）", ""]
        out += [
            f"- **问题**：{f['question']}",
            f"- **允许结论**：{f['allowed_conclusion']}",
            f"- **强调**：{_cell(f.get('emphasis'))}",
            f"- **图题草稿**：{_cell(f.get('caption_draft'))}",
        ]
        if f.get("scale_range"):
            out.append(f"- **允许缩放**：{f['scale_range'][0]}–{f['scale_range'][1]}")
        cmp_ = f.get("comparison") or {}
        if cmp_:
            out.append(f"- **对照**：基线 {_cell(cmp_.get('baseline_id'))}｜划分 {_cell(cmp_.get('split_id'))}"
                       f"｜信息集 {_cell(cmp_.get('information_set'))}")
        if f.get("data"):
            out += ["", "| 数据文件 | 列（第一列 = x） | 单位 | 证据键 |", "|---|---|---|---|"]
            for d in f["data"]:
                out.append(f"| `evidence/{d['file']}` | {_cell(d.get('columns'))} | {_cell(d.get('unit'))} "
                           f"| {_cell(d.get('evidence_keys'))} |")
        t = f.get("transform") or {}
        if f.get("data"):
            out.append("")
            out.append(f"- **转换**：filter {_cell(t.get('filter'))}｜aggregate {_cell(t.get('aggregate'))}"
                       f"｜sort {_cell(t.get('sort'))}｜normalize {_cell(t.get('normalize'))}")
            eb = f.get("error_bars")
            out.append(f"- **误差**：{_cell(eb.get('kind')) if eb else '无'}"
                       + (f"（重复单位 {eb.get('unit_of_replication')}）" if eb and eb.get("unit_of_replication") else ""))
        if f.get("series"):
            out += ["", "| 系列 | 角色 | 列 | 符号 |", "|---|---|---|---|"]
            for s in f["series"]:
                out.append(f"| {_cell(s['name'])} | {s['role']} | `{s['column']}` | {_cell(s.get('symbol'))} |")
        if f.get("panels"):
            out += ["", "- **子图**：" + "；".join(f["panels"])]
        if f.get("schematic"):
            out += ["", "- **示意图结构**：" + _cell(f["schematic"])]
        ovs = f.get("style_overrides") or []
        out += ["", "- **风格覆盖**：" + ("无" if not ovs else "；".join(
            f"`{o['key']}` = {_cell(o['value'])}（理由：{o['reason']}）" for o in ovs))]
    return "\n".join(out) + "\n"


def main(args: argparse.Namespace) -> GateResult:
    fig = project_paths()["figures"]
    src = fig / "figure_spec.json"
    spec = read_json(src, what="图规格 figures/figure_spec.json ")
    errs = schema_errors(spec, "figure_spec.schema.json")
    if errs:
        raise ValueError("figure_spec.json 不过 schema：" + "；".join(f"{p}: {m}" for p, m in errs[:5]))
    store.atomic_write_text(fig / "spec.md", render(spec, sha256_file(src)))
    return GateResult(target=args.target)


if __name__ == "__main__":
    run_gate_main(main, description="figure_spec.json → figures/spec.md（只供人读）", prog="build_figure_spec_md.py")
