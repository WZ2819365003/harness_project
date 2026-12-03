#!/usr/bin/env python3
"""【SYNTHETIC 夹具】模拟 Codex 按任务书写出的 `figures/src/make_figures.py`（2C 测试用）。

工作区布局（`draw_figures` 准备；控制器复现时同构）：

    <工作区>/figure_spec.json   规格只读副本
    <工作区>/profile.json       期刊画像只读副本
    <工作区>/evidence/data/     证据只读副本
    <工作区>/src/make_figures.py  本脚本
    <工作区>/out/               产物

运行：`PYTHONPATH=<harness>/lib python src/make_figures.py`（cwd 任意）。
风格只走 `sci_style.apply(profile, 规格行 style_overrides)`，图元只走 `charts.*`，落盘只走 `save.save`。
"""
from __future__ import annotations

import json
from pathlib import Path

from figure_kit import charts, plot_data, save, sci_style

ROOT = Path(__file__).resolve().parents[1]
SPEC = json.loads((ROOT / "figure_spec.json").read_text(encoding="utf-8"))
PROFILE = json.loads((ROOT / "profile.json").read_text(encoding="utf-8"))
EVID = ROOT / "evidence"
OUT = ROOT / "out"
ROWS = {row["name"]: row for row in SPEC["figures"]}


def data_files(row):
    return [EVID / d["file"] for d in row.get("data", [])]


def fig_ablation(row):
    sci_style.apply(PROFILE, row["style_overrides"])
    df = plot_data.load_transformed(row, EVID)
    series, names = plot_data.spec_series(row)
    fig, ax = charts.panels(1, 1, width=row["width"])
    charts.grouped_bar(ax, df, "model", series, names=names, dodge=False, annotate=True,
                       xlabel="Model", ylabel="MAPE (%)")
    save.save(fig, OUT, row["name"], row, data_files(row), None)


def fig_trend(row):
    sci_style.apply(PROFILE, row["style_overrides"])
    df = plot_data.load_transformed(row, EVID)
    series, names = plot_data.spec_series(row)
    fig, ax = charts.panels(1, 1, width=row["width"])
    charts.line(ax, df, "day", series, names=names, xlabel="Day", ylabel="Absolute percentage error (%)")
    save.save(fig, OUT, row["name"], row, data_files(row), None)


DRAW = {"fig_ablation": fig_ablation, "fig_trend": fig_trend}

if __name__ == "__main__":
    for name, row in ROWS.items():
        if name in DRAW:
            DRAW[name](row)
