"""W8-C · 示意图占位值里的负数用减号 U+2212（先红后绿）。

真实项目 fig_festival_alignment 的复核指出「δ from -14 to 21」用的是连字符。占位 `{MF:}` / `{EV:}` 的值在
**唯一一处**格式化：`figure_kit.schematic_spec.format_value`，由 `resolve_tokens` 调用——工作区规格（任务书 /
Codex 画的字）、控制器核定的 manifest `schematic.resolved`、`check_figure_style` 的重算都走 `resolve_tokens`，
所以三者一致，`schematic_text_mismatch` 不会误报。只换作负号用的 `-`（后面紧跟数字、前面不是字母 / 数字 /
右括号等），日期、编号、减法式、指数等一律不动。
"""
from __future__ import annotations

import copy
import inspect
import json
import shutil
from pathlib import Path

import pytest

from conftest import FIXTURES
from d2_helpers import rules, run_script
from figure_kit import schematic_spec as SS
from test_w7_gate import _draw, script
from test_w7_spec import FACTS, FLOW, add_flow

MINUS = "−"

NEG_FACTS = copy.deepcopy(FACTS)
{f["fact_id"]: f for f in NEG_FACTS["facts"]}["t.clip"]["value"] = "[-0.8, 1.2]"
{f["fact_id"]: f for f in NEG_FACTS["facts"]}["t.scale"]["value"] = "-0.96"


@pytest.mark.parametrize("raw, want", [
    ("-14", "−14"),
    ("-2", "−2"),
    ("-0.5", "−0.5"),
    ("-.5", "−.5"),
    ("[-1.20, 1.20]", "[−1.20, 1.20]"),
    ("z clipped to [-0.80, 0.80]", "z clipped to [−0.80, 0.80]"),
    ("from -14 to 21", "from −14 to 21"),
    ("(-3, 5)", "(−3, 5)"),
    ("c = -0.01739", "c = −0.01739"),
    ("-14..+7 d", "−14..+7 d"),
    # 不是负数的连字符：原样
    ("2023-01-22", "2023-01-22"),
    ("2026-02-15..23", "2026-02-15..23"),
    ("T1-02", "T1-02"),
    ("t-1", "t-1"),
    ("COVID-19", "COVID-19"),
    ("1e-5", "1e-5"),
    ("x - 1", "x - 1"),
    ("z_hat - z", "z_hat - z"),
    ("+-0.80", "+-0.80"),
    ("-", "-"),
    ("well-known", "well-known"),
    ("0.96", "0.96"),
    # 已是减号：幂等
    ("−14", "−14"),
])
def test_format_value(raw, want):
    assert SS.format_value(raw) == want
    assert SS.format_value(SS.format_value(raw)) == want


def test_resolve_tokens_formats_mf_values(c2_project):
    add_flow(c2_project, facts=NEG_FACTS)
    mapping, errors = SS.resolve_tokens(["{MF:t.clip}", "{MF:t.scale}"], *SS.load_sources(c2_project))
    assert errors == []
    assert mapping == {"{MF:t.clip}": f"[{MINUS}0.8, 1.2]", "{MF:t.scale}": f"{MINUS}0.96"}


def test_resolve_tokens_formats_ev_values(c2_project, monkeypatch):
    add_flow(c2_project)
    monkeypatch.setattr(SS, "_resolve_ev", lambda key, view, ledger: ("-3.1%", None, ""))
    mapping, errors = SS.resolve_tokens(["{EV:syn.mape.current@percent_1}"], *SS.load_sources(c2_project))
    assert errors == [] and mapping == {"{EV:syn.mape.current@percent_1}": f"{MINUS}3.1%"}


def test_one_formatter_for_every_consumer():
    """格式化只有一处：各消费方都经 `resolve_tokens`，自己不做负号替换。"""
    import importlib

    assert "format_value(" in inspect.getsource(SS.resolve_tokens)
    cfs = importlib.import_module("scripts.check_figure_style")
    df = importlib.import_module("scripts.draw_figures")
    src = inspect.getsource(cfs._check_schematic)
    assert "SS.resolve_tokens(" in src and MINUS not in src and "\\u2212" not in src
    for fn in (df._controller_entry, df.resolved_spec_doc):
        s = inspect.getsource(fn)
        assert MINUS not in s and "\\u2212" not in s
    assert "SS.resolve_tokens(" in inspect.getsource(df._controller_entry)
    assert "SS.workspace_spec_doc(" in inspect.getsource(df.resolved_spec_doc)
    assert "resolve_tokens(" in inspect.getsource(SS.workspace_spec_doc)


# ——————————————————————————— 端到端：规格 → 工作区 → save → check ———————————————————————————

@pytest.fixture(scope="module")
def neg_base(tmp_path_factory):
    root = tmp_path_factory.mktemp("w8c_minus") / "proj"
    shutil.copytree(FIXTURES / "figures", root)
    add_flow(root, facts=NEG_FACTS)
    _draw(root, script(), ["fig_ablation", "fig_trend", "fig_flow"])
    return root


@pytest.fixture
def neg(neg_base, tmp_path, monkeypatch):
    root = tmp_path / "proj"
    shutil.copytree(neg_base, root)
    monkeypatch.setenv("SCI_PROJECT", str(root))
    return root


def _entry(root: Path, name="fig_flow"):
    doc = json.loads((root / "figures" / "figure_manifest.json").read_text("utf-8"))
    return {f["name"]: f for f in doc["figures"]}[name]


def test_minus_round_trips_spec_save_check(neg):
    # 原规格不改（仍是占位）
    spec = json.loads((neg / "figures" / "figure_spec.json").read_text("utf-8"))
    row = {r["name"]: r for r in spec["figures"]}["fig_flow"]
    assert row["schematic"]["nodes"][1]["text"] == "GBDT, clip {MF:t.clip}"
    # 工作区规格（Codex 读的那份）已是减号
    ws = json.loads((neg / "figures" / "work" / "figure_spec.json").read_text("utf-8"))
    ws_row = {r["name"]: r for r in ws["figures"]}["fig_flow"]
    assert ws_row["schematic"]["nodes"][1]["text"] == f"GBDT, clip [{MINUS}0.8, 1.2]"
    assert ws_row["schematic"]["edges"][1]["label"] == f"x{MINUS}0.96"
    # manifest：控制器核定的 resolved 与 save() 记的图内文字都是减号
    e = _entry(neg)
    assert e["schematic"]["resolved"]["{MF:t.clip}"] == f"[{MINUS}0.8, 1.2]"
    assert e["schematic"]["resolved"]["{MF:t.scale}"] == f"{MINUS}0.96"
    texts = {(t["gid"], " ".join(t["text"].split())) for t in e["schematic"]["texts"]}
    assert ("node:model", f"GBDT, clip [{MINUS}0.8, 1.2]") in texts
    assert ("edge:model->out", f"x{MINUS}0.96") in texts
    # PDF 里提得出减号
    from pdf_kit import figure_probe

    chars = "".join(c.text for c in figure_probe.page_chars(neg / "figures" / "out" / "fig_flow.pdf"))
    assert MINUS in chars and "-0.8" not in chars
    # 闸：重算走同一个格式化 → 不误报
    for target in ("review", "submission"):
        code, res = run_script("check_figure_style", ["--target", target])
        assert (code, rules(res)) == (0, []), res


def test_ascii_hyphen_in_the_figure_is_a_mismatch(neg):
    """脚本若自作主张把减号写回连字符（或跳过替换值另写），照样按 gid 判不符。"""
    _draw(neg, script("[t.set_text(t.get_text().replace('\\u2212', '-')) for t in ax.texts "
                      "if t.get_gid() == 'node:model']"), ["fig_flow"])
    code, res = run_script("check_figure_style", ["--target", "review"])
    assert code == 2 and rules(res) == ["schematic_text_mismatch"], res


def test_manifest_recorded_with_hyphen_is_stale(neg):
    """出图时记的是连字符（W8-C 之前画的图）：占位值与现在不同 → schematic_text_mismatch（该图须重画）。"""
    p = neg / "figures" / "figure_manifest.json"
    doc = json.loads(p.read_text("utf-8"))
    ent = {f["name"]: f for f in doc["figures"]}["fig_flow"]
    ent["schematic"]["resolved"]["{MF:t.scale}"] = "-0.96"
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    code, res = run_script("check_figure_style", ["--target", "review"])
    assert code == 2 and "schematic_text_mismatch" in rules(res), res
    assert any("{MF:t.scale}" in f["message"] for f in res["findings"])
