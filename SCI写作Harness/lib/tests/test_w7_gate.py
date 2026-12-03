"""W7-A · S4 机械闸的示意图规则（计划 §二 A4、§六-1/2）：`schematic_text_mismatch` / `schematic_text_hidden`。

示意图由 `figure_kit.schematic` 原语真画（控制器复现 → 同步 → manifest），规格节点文字含 `{MF:}` / `{EV:}` 占位。
每条规则一正一反：合法图 0；改节点文字、白字、节点出画幅、多画节点、占位值过期、自由文字、面板标题 / 边标签 /
图元文字不符 → block；旧 1.0 manifest → `style_version_mismatch`。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from conftest import C2_SCRIPT, FIXTURES
from d2_helpers import rules, run_script
from test_w7_spec import FACTS, FLOW, add_flow

GATE = "check_figure_style"
MAIN = 'if __name__ == "__main__":'

FLOW_FN = '''
from figure_kit import schematic as S

W_IN = 3.5


def fig_flow(row, *, mutate=None):
    sci_style.apply(PROFILE, row["style_overrides"])
    fig, ax = S.canvas(PROFILE, width=row["width"], height_in=2.0)
    S.panel_from_spec(ax, row, "a", (0.05, 0.85, 3.4, 1.1))
    S.panel_from_spec(ax, row, "b", (0.05, 0.05, 3.4, 0.72))
    nodes = {}
    for nid, xy, wh in (("input", (0.15, 1.05), (0.75, 0.42)), ("model", (1.05, 1.05), (1.15, 0.42)),
                        ("out", (2.6, 1.05), (0.8, 0.42))):
        if mutate and nid in mutate.get("skip", ()):
            continue
        nodes[nid] = S.node_from_spec(ax, row, nid, xy, wh)
    S.arrow(ax, (0.9, 1.26), (1.05, 1.26), id="input->model")
    # 边标签要放得下（负号版 "x−0.96" 也一样），否则白底压两端节点框（W9-1 text_over_line）
    S.arrow(ax, (2.2, 1.26), (2.6, 1.26), id="model->out", label=S.spec_edge(row, "model", "out")["label"])
    g = S.spec_glyph(row, "series")
    S.sparkline(ax, (0.35, 0.22), (1.2, 0.3), [0.2, 0.6, 0.4, 0.8, 0.5], "proposed", id="series",
                ticks=g["ticks"], caption=g["caption"])
    S.sum_node(ax, (2.2, 0.38), id="sum")
    if mutate:
        exec(mutate["code"], {"ax": ax, "S": S, "nodes": nodes, "row": row, "W_IN": W_IN})
    save.save(fig, OUT, row["name"], row, [], None)


DRAW["fig_flow"] = fig_flow
'''


def script(mutation: str | None = None, skip=()) -> str:
    extra = FLOW_FN
    if mutation is not None:
        extra += f"\nMUT = {{'code': {mutation!r}, 'skip': {tuple(skip)!r}}}\n"
        extra += "DRAW['fig_flow'] = lambda row: fig_flow(row, mutate=MUT)\n"
    base = C2_SCRIPT.read_text(encoding="utf-8")
    return base.replace(MAIN, extra + "\n\n" + MAIN)


def _draw(root: Path, text: str, targets, *, pre_w93: bool = False, expect_clean: bool = True):
    """控制器复现并同步。`pre_w93=True`：模拟 W9-3 之前的控制器（复现时不按版式 lint 拒绝同步），用来测 S4 闸对
    这种 manifest 的纵深防御；`expect_clean=False`：返回 `(synced, res)` 不断言。"""
    import importlib
    from unittest import mock

    from core.protocol import GateResult
    from figure_kit.spec import load_profile, read_json, spec_rows

    df = importlib.import_module("scripts.draw_figures")
    fp = df.figure_paths(root)
    rows = spec_rows(read_json(fp["spec"], what="图规格 "))
    _p, prof = load_profile(root)
    df._prepare_evidence_parent(fp)
    df.prepare_workspace(root, fp, prof)
    (fp["work_src"] / "make_figures.py").write_text(text, encoding="utf-8")
    proc = df.run_script(fp["work"])
    assert proc.returncode == 0, proc.stderr[-3000:]
    res = GateResult(target="review")
    if pre_w93:
        with mock.patch.object(df, "lint_refusals", lambda *a, **k: {}):
            synced = df.finalize(root, fp, rows, list(targets), prof, res)
    else:
        synced = df.finalize(root, fp, rows, list(targets), prof, res)
    if not expect_clean:
        return synced, res
    assert synced and not res.findings, [f.to_json() for f in res.findings]
    return synced


@pytest.fixture(scope="module")
def flow_base(tmp_path_factory):
    root = tmp_path_factory.mktemp("w7_flow") / "proj"
    shutil.copytree(FIXTURES / "figures", root)
    add_flow(root)
    _draw(root, script(), ["fig_ablation", "fig_trend", "fig_flow"])
    return root


@pytest.fixture
def drawn(flow_base, tmp_path, monkeypatch):
    root = tmp_path / "proj"
    shutil.copytree(flow_base, root)
    monkeypatch.setenv("SCI_PROJECT", str(root))
    return root


def check():
    return run_script(GATE, ["--target", "review"])


def manifest(root):
    return json.loads((root / "figures" / "figure_manifest.json").read_text("utf-8"))


def entry(root, name="fig_flow"):
    return {f["name"]: f for f in manifest(root)["figures"]}[name]


def redraw(root, mutation, skip=(), **kw):
    return _draw(root, script(mutation, skip), ["fig_flow"], **kw)


# ——————————————————————————— 合法图 ———————————————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_legal_schematic_passes(drawn, target):
    code, res = run_script(GATE, ["--target", target])
    assert (code, rules(res)) == (0, []), res


def test_manifest_records_schematic_texts_and_resolved_values(drawn):
    from figure_kit.spec import schema_errors, spec_row_sha

    doc = manifest(drawn)
    assert schema_errors(doc, "figure_manifest.schema.json") == []
    e = entry(drawn)
    assert e["style_version"] == "1.2" and e["kind"] == "schematic"
    assert e["spec_sha256"] == spec_row_sha(FLOW)                     # 原规格行（含占位）的 sha
    assert e["schematic"]["resolved"] == {"{MF:t.clip}": "[0.8, 1.2]",
                                          "{EV:syn.mape.current@percent_1}": "2.4%", "{MF:t.scale}": "0.96"}
    texts = {(t["gid"], " ".join(t["text"].split())) for t in e["schematic"]["texts"]}
    assert ("node:model", "GBDT, clip [0.8, 1.2]") in texts and ("node:out", "MAPE 2.4%") in texts
    assert ("panel:a", "(a)") in texts and ("panel:b:title", "Checks") in texts
    assert ("edge:model->out", "x0.96") in texts and ("glyph:series", "illustrative") in texts
    assert e["layers"]["raster_objects"] == 0
    # 非示意图条目不带 schematic 块（旧条目摘要不变）
    assert "schematic" not in entry(drawn, "fig_trend")


def test_check_is_read_only(drawn):
    before = {p: p.read_bytes() for p in drawn.rglob("*") if p.is_file()}
    check()
    assert before == {p: p.read_bytes() for p in drawn.rglob("*") if p.is_file()}


# ——————————————————————————— schematic_text_mismatch ———————————————————————————

def _only(res, rule):
    return [f for f in res["findings"] if f["rule"] == rule]


def test_changed_node_text_blocks(drawn):
    redraw(drawn, "S.box(ax, (1.05, 1.05), (1.15, 0.42), 'GBDT, clip [0.7, 1.2]', 'proposed', id='model')",
           skip=("model",))
    code, res = check()
    assert code == 2 and rules(res) == ["schematic_text_mismatch"], res
    assert "model" in res["findings"][0]["message"]


def test_white_text_is_hidden(drawn):
    redraw(drawn, "nodes['model'][1].set_color('white')")
    code, res = check()
    assert code == 2 and rules(res) == ["schematic_text_hidden"], res


def test_transparent_text_is_hidden(drawn):
    redraw(drawn, "nodes['out'][1].set_alpha(0.0)")
    code, res = check()
    assert code == 2 and "schematic_text_hidden" in rules(res), res


def test_node_outside_canvas_blocks(drawn):
    mutation = "ax.text(W_IN + 0.4, 1.2, S.spec_node(row, 'model')['text'], gid='node:model', fontsize=8)"
    # W9-3：控制器复现时版式 lint（text_outside_canvas）就不让 fig_flow 同步（同批其余图照常）
    synced, res = redraw(drawn, mutation, skip=("model",), expect_clean=False)
    assert "fig_flow" not in synced and [f.rule for f in res.findings] == ["layout_lint_failed"]
    assert "text_outside_canvas" in res.findings[0].message
    # S4 闸的纵深防御：W9-3 之前的控制器同步进来的这种图，schematic_text_mismatch 照样拦
    redraw(drawn, mutation, skip=("model",), pre_w93=True)
    code, res = check()
    assert code == 2 and "schematic_text_mismatch" in rules(res), res
    assert any("画幅" in f["message"] for f in _only(res, "schematic_text_mismatch"))


def test_extra_node_blocks(drawn):
    redraw(drawn, "S.box(ax, (2.6, 0.2), (0.7, 0.3), 'Rogue', 'neutral', id='rogue')")
    code, res = check()
    assert code == 2 and rules(res) == ["schematic_text_mismatch"], res
    assert "rogue" in res["findings"][0]["message"]


def test_duplicate_node_blocks(drawn):
    redraw(drawn, "S.box(ax, (2.6, 0.2), (0.7, 0.3), 'Daily load', 'baseline', id='input2')\n"
                  "ax.texts[-1].set_gid('node:input')")
    code, res = check()
    assert code == 2 and "schematic_text_mismatch" in rules(res), res


def test_free_text_without_gid_blocks(drawn):
    redraw(drawn, "ax.text(2.7, 0.3, 'lr 0.05', fontsize=8)")
    code, res = check()
    assert code == 2 and rules(res) == ["schematic_text_mismatch"], res


def test_panel_title_edge_label_and_glyph_text_are_bound(drawn):
    redraw(drawn, "[t.set_text('Other') for t in ax.texts if t.get_gid() == 'panel:a:title']")
    assert rules(check()[1]) == ["schematic_text_mismatch"]
    redraw(drawn, "[t.set_text('x0.99') for t in ax.texts if t.get_gid() == 'edge:model->out']")
    assert rules(check()[1]) == ["schematic_text_mismatch"]
    redraw(drawn, "[t.set_text('real data') for t in ax.texts if t.get_text() == 'illustrative']")
    assert rules(check()[1]) == ["schematic_text_mismatch"]


def test_missing_node_blocks(drawn):
    redraw(drawn, "pass", skip=("out",))
    code, res = check()
    assert code == 2 and rules(res) == ["schematic_text_mismatch"], res


def test_stale_placeholder_value_blocks(drawn):
    facts = json.loads(json.dumps(FACTS))
    facts["facts"][0]["value"] = "[0.7, 1.3]"
    (drawn / "config" / "method_facts.json").write_text(json.dumps(facts), encoding="utf-8")
    code, res = check()
    assert code == 2 and set(rules(res)) == {"schematic_text_mismatch"}, res
    assert any("[0.7, 1.3]" in f["message"] for f in res["findings"])


def test_spec_node_text_changed_after_drawing_blocks(drawn):
    p = drawn / "figures" / "figure_spec.json"
    doc = json.loads(p.read_text("utf-8"))
    {r["name"]: r for r in doc["figures"]}["fig_flow"]["schematic"]["nodes"][0]["text"] = "Hourly load"
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    code, res = check()
    assert code == 2 and {"manifest_mismatch", "schematic_text_mismatch"} <= set(rules(res)), res


def test_schematic_gids_in_a_data_figure_are_not_structural(drawn):
    """数据图里带示意图 gid 的图元不算结构件：照样判未登记系列（不放宽既有规则）。"""
    base = C2_SCRIPT.read_text(encoding="utf-8")
    rogue = '''
def fig_trend_rogue(row):
    sci_style.apply(PROFILE, row["style_overrides"])
    df = plot_data.load_transformed(row, EVID)
    series, names = plot_data.spec_series(row)
    fig, ax = charts.panels(1, 1, width=row["width"])
    charts.line(ax, df, "day", series, names=names, xlabel="Day", ylabel="APE (%)")
    ln, = ax.plot([1, 4], [3, 3])
    ln.set_gid("glyph:sneaky")
    save.save(fig, OUT, row["name"], row, data_files(row), None)
DRAW["fig_trend"] = fig_trend_rogue
'''
    _draw(drawn, base.replace(MAIN, rogue + "\n\n" + FLOW_FN + "\n\n" + MAIN), ["fig_trend"])
    code, res = check()
    assert code == 2 and set(rules(res)) & {"series_without_label", "plot_data_mismatch"}, res


# ——————————————————————————— 契约升版 ———————————————————————————

def test_old_manifest_style_version_1_0_mismatches(drawn):
    p = drawn / "figures" / "figure_manifest.json"
    doc = json.loads(p.read_text("utf-8"))
    doc["style_version"] = "1.0"
    for f in doc["figures"]:
        f["style_version"] = "1.0"
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    code, res = check()
    assert code == 2 and set(rules(res)) == {"style_version_mismatch"}, res
