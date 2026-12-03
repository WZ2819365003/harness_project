"""W7-A · 示意图规格（计划 §二 A4、§六-2）：`schematic` 对象定型、`{MF:}` / `{EV:}` 占位、`check_figure_spec`
（≥ 2 节点、角色、边端点、占位键存在，复用 `figure_key_unknown` / `figure_key_quarantined`）、
`draw_figures --taskbook` 把占位替换进**工作区**规格（原规格不改）、任务书「版式参考图」段。
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from d2_helpers import rules, run_script
from figure_kit import schematic_spec as SS
from figure_kit.spec import schema_errors, spec_row_sha

#: W8-A：本文件在两张图夹具上加一张示意图测示意图规则——夹具画像的图数下限 / 目标改成 0
#: （图数规则见 test_w8_figure_count.py）。
pytestmark = pytest.mark.usefixtures("w8_figure_floor_off")

FACTS = {"version": 1, "facts": [
    {"fact_id": "t.clip", "category": "hyperparameter", "name": "clip range", "value": "[0.8, 1.2]"},
    {"fact_id": "t.scale", "category": "hyperparameter", "name": "scale", "value": "0.96"},
    {"fact_id": "t.step", "category": "step", "name": "a step without a value"},
]}

FLOW = {
    "name": "fig_flow",
    "kind": "schematic",
    "question": "合成流程里数据按什么顺序流过各步？",
    "allowed_conclusion": "示意图只说明处理顺序，不支撑任何数值结论。",
    "width": "single",
    "series": [],
    "emphasis": "处理顺序",
    "style_overrides": [],
    "schematic": {
        "panels": [{"label": "a", "title": "Pipeline"}, {"label": "b", "title": "Checks"}],
        "nodes": [
            {"id": "input", "text": "Daily load", "role": "baseline"},
            {"id": "model", "text": "GBDT, clip {MF:t.clip}", "role": "proposed"},
            {"id": "out", "text": "MAPE {EV:syn.mape.current@percent_1}", "role": "variant2"},
        ],
        "edges": [{"from": "input", "to": "model"}, {"from": "model", "to": "out", "label": "x{MF:t.scale}"}],
        "glyphs": [{"id": "series", "kind": "sparkline", "ticks": ["1", "28"], "caption": "illustrative"},
                   {"id": "sum", "kind": "sum"}],
    },
    "caption_draft": "Synthetic pipeline schematic.",
}


def add_flow(root: Path, row=None, facts=FACTS):
    p = root / "figures" / "figure_spec.json"
    doc = json.loads(p.read_text("utf-8"))
    doc["figures"].append(copy.deepcopy(row or FLOW))
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if facts is not None:
        (root / "config" / "method_facts.json").write_text(json.dumps(facts, ensure_ascii=False, indent=2),
                                                           encoding="utf-8")
    return doc


def flow(mutate):
    r = copy.deepcopy(FLOW)
    mutate(r)
    return r


# ——————————————————————————— schema ———————————————————————————

def test_schema_types_the_schematic_object():
    doc = {"version": 1, "figures": [FLOW]}
    assert schema_errors(doc, "figure_spec.schema.json") == []
    for mutate in (
        lambda r: r["schematic"].update(branches=[]),                       # 旧的无类型键不再接受
        lambda r: r["schematic"]["nodes"][0].update(role="input"),          # 角色 = 角色色板
        lambda r: r["schematic"]["nodes"][0].pop("text"),
        lambda r: r["schematic"]["glyphs"][0].pop("kind"),
        lambda r: r["schematic"]["glyphs"][0].update(kind="icon"),
        lambda r: r["schematic"]["panels"][0].update(label="(a)"),
        lambda r: r["schematic"]["edges"][0].pop("to"),
    ):
        bad = {"version": 1, "figures": [flow(mutate)]}
        assert schema_errors(bad, "figure_spec.schema.json"), mutate


# ——————————————————————————— 占位解析 ———————————————————————————

def _sources(c2_project):
    return SS.load_sources(c2_project)


def test_placeholder_tokens_and_resolution(c2_project):
    add_flow(c2_project)
    sch = FLOW["schematic"]
    assert SS.placeholders(sch) == ["{MF:t.clip}", "{EV:syn.mape.current@percent_1}", "{MF:t.scale}"]
    mapping, errors = SS.resolve_tokens(SS.placeholders(sch), *_sources(c2_project))
    assert errors == []
    assert mapping == {"{MF:t.clip}": "[0.8, 1.2]", "{EV:syn.mape.current@percent_1}": "2.4%",
                       "{MF:t.scale}": "0.96"}
    resolved = SS.resolve_schematic(sch, mapping)
    assert resolved["nodes"][1]["text"] == "GBDT, clip [0.8, 1.2]"
    assert resolved["nodes"][2]["text"] == "MAPE 2.4%" and resolved["edges"][1]["label"] == "x0.96"
    assert sch["nodes"][1]["text"] == "GBDT, clip {MF:t.clip}"                     # 原对象不改
    # 缺省视图 = allowed_views[0]
    m2, _ = SS.resolve_tokens(["{EV:syn.mape.current}"], *_sources(c2_project))
    assert m2 == {"{EV:syn.mape.current}": "0.0242"}


def test_workspace_row_round_trips_to_the_original_sha(c2_project):
    add_flow(c2_project)
    mapping, _ = SS.resolve_tokens(SS.placeholders(FLOW["schematic"]), *_sources(c2_project))
    ws = SS.workspace_row(FLOW, mapping)
    assert ws["schematic"]["nodes"][1]["text"] == "GBDT, clip [0.8, 1.2]"
    assert ws["schematic"]["resolved"] == mapping
    assert SS.original_row(ws) == FLOW and spec_row_sha(SS.original_row(ws)) == spec_row_sha(FLOW)
    plain = {k: v for k, v in FLOW.items()}
    plain["schematic"] = {"nodes": FLOW["schematic"]["nodes"][:1]}
    assert SS.workspace_row(plain, {}) == plain and SS.original_row(plain) == plain


@pytest.mark.parametrize("token, rule", [
    ("{MF:t.nope}", "figure_key_unknown"),
    ("{MF:t.step}", "figure_key_unknown"),                    # 事实没有 value
    ("{EV:syn.nope}", "figure_key_unknown"),
    ("{EV:syn.mape.current@percent_3}", "figure_key_unknown"),  # 视图不在 allowed_views
    ("{EV:syn.mape.quarantined_demo}", "figure_key_quarantined"),
])
def test_unresolvable_placeholders(c2_project, token, rule):
    add_flow(c2_project)
    mapping, errors = SS.resolve_tokens([token], *_sources(c2_project))
    assert mapping == {} and [e.rule for e in errors] == [rule]


# ——————————————————————————— check_figure_spec ———————————————————————————

def test_valid_schematic_spec_passes(c2_project):
    add_flow(c2_project)
    code, res = run_script("check_figure_spec", ["--target", "review"])
    assert (code, rules(res)) == (0, []), res


@pytest.mark.parametrize("mutate, rule", [
    (lambda r: r["schematic"].update(nodes=r["schematic"]["nodes"][:1], edges=[]), "figure_spec_invalid"),
    (lambda r: r["schematic"]["edges"].append({"from": "model", "to": "ghost"}), "figure_spec_invalid"),
    (lambda r: r["schematic"]["nodes"].append({"id": "input", "text": "dup", "role": "neutral"}),
     "figure_spec_invalid"),
    (lambda r: r.update(schematic=None), "figure_spec_invalid"),
    (lambda r: r["schematic"]["nodes"][0].update(text="Load {MF:t.nope}"), "figure_key_unknown"),
    (lambda r: r["schematic"]["nodes"][0].update(text="Load {EV:syn.nope}"), "figure_key_unknown"),
    (lambda r: r["schematic"]["glyphs"][0].update(caption="{EV:syn.mape.quarantined_demo}"),
     "figure_key_quarantined"),
])
def test_schematic_spec_errors(c2_project, mutate, rule):
    add_flow(c2_project, flow(mutate))
    code, res = run_script("check_figure_spec", ["--target", "review"])
    assert code == 2 and rules(res) == [rule], res


def test_method_fact_placeholder_without_fact_table(c2_project):
    add_flow(c2_project, facts=None)
    code, res = run_script("check_figure_spec", ["--target", "review"])
    assert code == 2 and set(rules(res)) == {"figure_key_unknown"}, res


# ——————————————————————————— draw_figures --taskbook ———————————————————————————

def test_taskbook_resolves_into_workspace_copy_only(c2_project):
    add_flow(c2_project)
    spec_path = c2_project / "figures" / "figure_spec.json"
    before = spec_path.read_bytes()
    code, res = run_script("draw_figures", ["--taskbook"])
    assert code == 0, res
    assert spec_path.read_bytes() == before                                   # 原规格一个字节不动
    ws = json.loads((c2_project / "figures" / "work" / "figure_spec.json").read_text("utf-8"))
    wrow = {r["name"]: r for r in ws["figures"]}["fig_flow"]
    assert wrow["schematic"]["nodes"][1]["text"] == "GBDT, clip [0.8, 1.2]"
    assert SS.original_row(wrow) == FLOW
    orig = {r["name"]: r for r in json.loads(before)["figures"]}
    assert {r["name"]: r for r in ws["figures"]}["fig_trend"] == orig["fig_trend"]
    book = (c2_project / "figures" / "work" / "任务书.md").read_text("utf-8")
    assert "GBDT, clip [0.8, 1.2]" in book and "schematic" in book
    assert "版式参考图" not in book


def test_taskbook_lists_style_reference_pngs(c2_project):
    from PIL import Image

    ref = c2_project / "figures" / "style_reference"
    ref.mkdir(parents=True)
    Image.new("RGB", (8, 8), "white").save(ref / "ref_fig1.png")
    code, res = run_script("draw_figures", ["--dry-run"])
    assert code == 0, res
    book = (c2_project / "figures" / "work" / "任务书.md").read_text("utf-8")
    assert "## 版式参考图" in book and "ref_fig1.png" in book
    assert "禁止" in book.split("## 版式参考图", 1)[1].split("\n## ", 1)[0]
