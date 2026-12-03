"""W9-1 · 版式 lint（`figure_kit.lint`；计划 `2026-09-26-图表样式升级与扩图.md` §十一 W9-1）。

五条规则各一正一反（小图现画）：参考线穿标签、两个标注重叠（含 1 pt 边距口径）、图例压数据线 / 柱、脚注出画幅、
刻度标签重叠（含 45° 斜排不误报）、示意图边线穿节点文字、节点文字在自己框里不报；排除项（同一图例、重复文字、
字形标记）；允许清单放行；lint 不改 rcParams、不换画布；`save()` 写 manifest `layout` 并打 `LINT …` 行、不抛；
`check_figure_style` 有未放行的 finding / 缺 lint 记录 / 放行依据不在规格 → `layout_lint_failed`，放行的 → 过；
允许清单理由空白 → `layout_allow_without_reason`（S4）与 `figure_spec_invalid`（S3）。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from conftest import C2_SCRIPT, FIXTURES
from d2_helpers import rules, run_script

HARNESS = Path(__file__).resolve().parents[2]
PROFILE = json.loads((HARNESS / "assets" / "journals" / "TII" / "regular_paper" / "initial.json")
                     .read_text(encoding="utf-8"))
MAIN = 'if __name__ == "__main__":'
ALLOW_REASON = "标签刻意写在参考线上，示意对齐位置"


@pytest.fixture(autouse=True)
def _style():
    from figure_kit import sci_style

    sci_style.apply(PROFILE, [])
    yield
    import matplotlib.pyplot as plt

    plt.close("all")


def lint(fig, **kw):
    from figure_kit import lint as L

    return L.lint(fig, **kw)


def rule_list(findings, *, allowed=False):
    return sorted({f.rule for f in findings if f.allowed == allowed})


def panel():
    from figure_kit import charts

    fig, ax = charts.panels(1, 1, width="single")
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 1)
    return fig, ax


# ——————————————————————————— text_over_line ———————————————————————————

def crossed_label(x_text=5.0):
    from figure_kit import charts

    fig, ax = panel()
    ax.plot([0, 10], [0.05, 0.15], gid="series:A")
    ax.text(x_text, 0.8, "Spring Festival", ha="center", va="center")
    charts.reference_line(ax, x=5.0, name="spring")
    return fig


def test_label_crossed_by_reference_line():
    fs = lint(crossed_label())
    assert rule_list(fs) == ["text_over_line"], [f.line() for f in fs]
    f = fs[0]
    assert f.artists == ('text "Spring Festival"', "ref:spring") and f.texts == ("Spring Festival",)
    assert not f.allowed and "ref:spring" in f.message


def test_label_beside_reference_line_is_clean():
    fs = lint(crossed_label(x_text=2.0))
    assert fs == [], [f.line() for f in fs]


def test_marker_only_line_is_not_a_line():
    fig, ax = panel()
    ax.plot([5.0], [0.5], linestyle="None", marker="o", gid="series:A")
    ax.text(5.0, 0.5, "point", ha="center", va="center")
    assert lint(fig) == []


def test_glyph_marker_is_excluded_but_math_label_is_not():
    fig, ax = panel()
    ax.plot([0, 10], [0.5, 0.5], gid="series:A")
    ax.text(5.0, 0.5, r"$\star$", ha="center", va="center")
    assert lint(fig) == []
    ax.text(2.0, 0.5, r"$\tau^*$", ha="center", va="center")
    fs = lint(fig)
    assert rule_list(fs) == ["text_over_line"] and fs[0].texts == (r"$\tau^*$",)


# ——————————————————————————— text_overlap ———————————————————————————

def test_two_overlapping_annotations():
    fig, ax = panel()
    ax.annotate("Peak A", xy=(5.0, 0.5), ha="center", va="center")
    ax.annotate("Peak B", xy=(5.3, 0.5), ha="center", va="center")
    fs = lint(fig)
    assert rule_list(fs) == ["text_overlap"], [f.line() for f in fs]
    assert set(fs[0].texts) == {"Peak A", "Peak B"}


def test_separate_annotations_are_clean():
    fig, ax = panel()
    ax.annotate("Peak A", xy=(2.0, 0.8), ha="center", va="center")
    ax.annotate("Peak B", xy=(8.0, 0.2), ha="center", va="center")
    assert lint(fig) == []


@pytest.mark.parametrize("gap_pt, hit", [(1.5, True), (3.0, False)])
def test_overlap_uses_one_point_padding_per_text(gap_pt, hit):
    """各加 1 pt：两个文字包围盒相距 < 2 pt 即算重叠。"""
    fig, ax = panel()
    ax.annotate("Upper", xy=(0.5, 0.5), xycoords="axes fraction", xytext=(0, gap_pt / 2),
                textcoords="offset points", ha="center", va="bottom")
    ax.annotate("Lower", xy=(0.5, 0.5), xycoords="axes fraction", xytext=(0, -gap_pt / 2),
                textcoords="offset points", ha="center", va="top")
    assert (rule_list(lint(fig)) == ["text_overlap"]) is hit


def test_duplicate_texts_and_one_legend_are_excluded():
    fig, ax = panel()
    for _ in range(2):
        ax.text(5.0, 0.5, "same place", ha="center", va="center")
    for i, name in enumerate(("One", "Two", "Three")):
        ax.plot([0, 1], [0.1 * i, 0.1 * i], gid=f"series:{name}", label=name)
    ax.legend(loc="upper right", labelspacing=0.02)   # 图例条目紧挨着：同一图例内部不算
    fs = lint(fig)
    assert fs == [], [f.line() for f in fs]


# ——————————————————————————— legend_over_data ———————————————————————————

@pytest.mark.parametrize("y, hit", [(0.95, True), (0.1, False)])
def test_legend_over_data_line(y, hit):
    fig, ax = panel()
    ax.plot([0, 10], [y, y], gid="series:Current", label="Current")
    ax.legend(loc="upper right")
    fs = lint(fig)
    if hit:
        assert rule_list(fs) == ["legend_over_data"], [f.line() for f in fs]
        assert fs[0].artists == ("legend", "series:Current") and "Current" in fs[0].texts
    else:
        assert fs == [], [f.line() for f in fs]


def test_legend_over_bars():
    import pandas as pd

    from figure_kit import charts

    fig, ax = charts.panels(1, 1, width="single")
    df = pd.DataFrame({"model": ["a", "b", "c"], "v": [1.0, 1.0, 1.0]})
    charts.grouped_bar(ax, df, "model", {"proposed": "v"}, names={"proposed": "Tall"}, legend=False)
    ax.set_ylim(0, 1.05)
    ax.legend(loc="upper left")
    fs = lint(fig)
    assert rule_list(fs) == ["legend_over_data"] and fs[0].artists == ("legend", "series:Tall")


# ——————————————————————————— text_outside_canvas ———————————————————————————

def footnote(y, va):
    fig, ax = panel()
    fig.text(0.98, y, "Note: synthetic sample", ha="right", va=va, fontsize=7)
    return fig


def test_footnote_below_canvas():
    fs = lint(footnote(-0.01, "top"))
    assert rule_list(fs) == ["text_outside_canvas"], [f.line() for f in fs]
    assert "下边超出" in fs[0].message and fs[0].texts == ("Note: synthetic sample",)


def test_footnote_inside_canvas_is_clean():
    fs = lint(footnote(0.995, "top"))
    assert fs == [], [f.line() for f in fs]


# ——————————————————————————— ticklabel_overlap ———————————————————————————

def ticks(rotation=0.0, ha="center"):
    fig, ax = panel()
    ax.set_xlim(-0.5, 7.5)
    ax.set_xticks(range(8), [f"Category {i}" for i in range(8)], rotation=rotation, ha=ha)
    return fig, ax


def test_overlapping_tick_labels():
    fig, _ax = ticks()
    fs = lint(fig)
    assert rule_list(fs) == ["ticklabel_overlap"], [f.line() for f in fs]
    assert all(f.artists[0].startswith("xtick ") for f in fs) and len(fs) == 7


@pytest.mark.parametrize("rotation, ha", [(90.0, "center"), (45.0, "right")])
def test_rotated_tick_labels_are_clean(rotation, ha):
    fig, ax = ticks(rotation, ha)
    fs = lint(fig)
    assert fs == [], [f.line() for f in fs]
    if rotation == 45.0:
        # 斜排时相邻标签的轴对齐外包框本身是相交的——lint 用转正矩形才不误报
        fig.canvas.draw()
        r = fig.canvas.get_renderer()
        boxes = [t.get_window_extent(r) for t in ax.get_xticklabels()]
        assert any(a.x1 > b.x0 + 1 for a, b in zip(boxes, boxes[1:]))


# ——————————————————————————— 示意图 ———————————————————————————

def schematic(through: bool):
    from figure_kit import schematic as S

    fig, ax = S.canvas(PROFILE, width="single", height_in=1.2)
    S.box(ax, (0.1, 0.4), (0.8, 0.4), "Input", "neutral", id="a")
    S.box(ax, (1.35, 0.4), (0.8, 0.4), "Model", "proposed", id="b")
    S.box(ax, (2.6, 0.4), (0.8, 0.4), "Output", "neutral", id="c")
    if through:
        S.arrow(ax, (0.9, 0.6), (2.6, 0.6), id="a->c")
    else:
        S.arrow(ax, (0.9, 0.6), (1.35, 0.6), id="a->b")
        S.arrow(ax, (2.15, 0.6), (2.6, 0.6), id="b->c")
    return fig


def test_schematic_edge_crossing_node_text():
    fs = lint(schematic(through=True))
    assert rule_list(fs) == ["text_over_line"], [f.line() for f in fs]
    assert [f.artists for f in fs] == [('node:b "Model"', "edge:a->c")]


def test_node_text_inside_its_own_box_is_clean():
    fs = lint(schematic(through=False))
    assert fs == [], [f.line() for f in fs]


# ——————————————————————————— 允许清单 ———————————————————————————

@pytest.mark.parametrize("entry, allowed", [
    ({"rule": "text_over_line", "text_contains": "Spring", "reason": ALLOW_REASON}, True),
    ({"rule": "text_over_line", "text_contains": "  Spring   Festival ", "reason": ALLOW_REASON}, True),
    ({"rule": "text_over_line", "text_contains": "Spring", "reason": "      "}, False),
    ({"rule": "text_overlap", "text_contains": "Spring", "reason": ALLOW_REASON}, False),
    ({"rule": "text_over_line", "text_contains": "Autumn", "reason": ALLOW_REASON}, False),
])
def test_allow_list_marks_allowed(entry, allowed):
    fs = lint(crossed_label(), allow=[entry])
    assert [f.rule for f in fs] == ["text_over_line"]
    assert fs[0].allowed is allowed
    assert fs[0].reason == (ALLOW_REASON if allowed else None)


def test_line_format_is_fixed_and_greppable():
    from figure_kit import lint as L

    fs = lint(crossed_label())
    line = fs[0].line("fig_x")
    assert line.startswith("LINT text_over_line | ") and line.count(" | ") == 2
    assert line == 'LINT text_over_line | text "Spring Festival", ref:spring | fig_x: ' + fs[0].message
    ok = lint(crossed_label(), allow=[{"rule": "text_over_line", "text_contains": "Spring", "reason": ALLOW_REASON}])
    assert ok[0].line("fig_x").startswith("LINT-ALLOWED text_over_line | ")
    assert L.report_lines("fig_x", ok)[-1] == "LINT-SUMMARY fig_x | findings=0 | allowed=1"
    assert L.report_lines("fig_x", fs)[-1] == "LINT-SUMMARY fig_x | findings=1 | allowed=0"


def test_lint_leaves_rcparams_and_canvas_alone():
    from matplotlib.backends.backend_pdf import FigureCanvasPdf

    from figure_kit import sci_style

    fig = crossed_label()
    canvas = fig.canvas
    lint(fig)
    sci_style.assert_rc_untouched()
    assert fig.canvas is canvas
    pdf_canvas = FigureCanvasPdf(fig)          # 非 Agg 画布：lint 借 Agg 画一次，结束换回
    assert rule_list(lint(fig)) == ["text_over_line"]
    assert fig.canvas is pdf_canvas
    sci_style.assert_rc_untouched()


# ——————————————————————————— save() → manifest ———————————————————————————

def _trend(root: Path, *, crossed: bool, allow=None):
    from figure_kit import charts, plot_data, save

    spec = json.loads((root / "figures" / "figure_spec.json").read_text(encoding="utf-8"))
    row = next(r for r in spec["figures"] if r["name"] == "fig_trend")
    if allow is not None:
        row["layout_allow"] = allow
    evid = root / "evidence"
    df = plot_data.load_transformed(row, evid)
    series, names = plot_data.spec_series(row)
    fig, ax = charts.panels(1, 1, width=row["width"])
    charts.line(ax, df, "day", series, names=names, xlabel="Day", ylabel="APE (%)")
    if crossed:
        charts.reference_line(ax, x=2.5, name="mid")
        ax.annotate("Mid-sample marker", xy=(2.5, 0.5), xycoords=("data", "axes fraction"),
                    ha="center", va="center")
    files = [evid / d["file"] for d in row["data"]]
    return save.save(fig, root / "figures" / "out", "fig_trend", row, files, None)


@pytest.fixture
def fx(tmp_path):
    root = tmp_path / "proj"
    shutil.copytree(FIXTURES / "figures", root)
    return root


def test_save_records_findings_prints_them_and_does_not_raise(fx, capsys):
    from figure_kit.spec import schema_errors

    entry = _trend(fx, crossed=True)
    out = capsys.readouterr().out
    assert entry.layout["findings"] and entry.layout["allowed"] == []
    assert entry.layout["rules"] == ["text_outside_canvas", "text_overlap", "legend_over_data",
                                     "text_over_line", "ticklabel_overlap"]
    assert {f["rule"] for f in entry.layout["findings"]} == {"text_over_line"}
    assert 'LINT text_over_line | text "Mid-sample marker", ref:mid | fig_trend: ' in out
    assert f"LINT-SUMMARY fig_trend | findings={len(entry.layout['findings'])} | allowed=0" in out
    doc = json.loads((fx / "figures" / "figure_manifest.json").read_text(encoding="utf-8"))
    assert schema_errors(doc, "figure_manifest.schema.json") == []
    rec = doc["figures"][0]["layout"]
    assert rec == entry.layout and rec["findings"][0]["texts"] == ["Mid-sample marker"]


def test_save_records_allowed_findings(fx, capsys):
    entry = _trend(fx, crossed=True, allow=[{"rule": "text_over_line", "text_contains": "Mid-sample",
                                              "reason": ALLOW_REASON}])
    out = capsys.readouterr().out
    assert entry.layout["findings"] == [] and entry.layout["allowed"]
    assert all(a["reason"] == ALLOW_REASON for a in entry.layout["allowed"])
    assert "LINT-ALLOWED text_over_line | " in out and "\nLINT " not in "\n" + out
    assert "LINT-SUMMARY fig_trend | findings=0 | allowed=" in out


def test_clean_figure_records_empty_layout(fx, capsys):
    entry = _trend(fx, crossed=False)
    assert entry.layout["findings"] == [] and entry.layout["allowed"] == []
    assert "LINT-SUMMARY fig_trend | findings=0 | allowed=0" in capsys.readouterr().out


def test_manifest_round_trips_the_layout_block(fx, capsys):
    from figure_kit.manifest import ManifestEntry

    entry = _trend(fx, crossed=True)
    assert ManifestEntry.from_json(entry.to_json()) == entry
    legacy = entry.to_json()
    del legacy["layout"]
    assert ManifestEntry.from_json(legacy).layout is None and "layout" not in ManifestEntry.from_json(legacy).to_json()


# ——————————————————————————— check_figure_style（控制器复现出 manifest） ———————————————————————————

CROSSED = '''
def fig_trend_crossed(row):
    sci_style.apply(PROFILE, row["style_overrides"])
    df = plot_data.load_transformed(row, EVID)
    series, names = plot_data.spec_series(row)
    fig, ax = charts.panels(1, 1, width=row["width"])
    charts.line(ax, df, "day", series, names=names, xlabel="Day", ylabel="APE (%)")
    charts.reference_line(ax, x=2.5, name="mid")
    ax.annotate("Mid-sample marker", xy=(2.5, 0.5), xycoords=("data", "axes fraction"), ha="center", va="center")
    save.save(fig, OUT, row["name"], row, data_files(row), None)


DRAW["fig_trend"] = fig_trend_crossed
'''


def _draw(root: Path, script: str, *, pre_w93: bool = False):
    """控制器复现并同步。`pre_w93=True`：模拟 W9-3 之前的控制器（复现时不按 lint 拒绝同步）——W9-3 起控制器不会把
    有未放行 finding 的图同步进 figures/（见 test_w9_3_selfcheck），但 S4 闸对这种 manifest 仍必须 block（纵深防御：
    旧控制器同步的、或手改的 manifest），这组用例测的就是闸。"""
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
    (fp["work_src"] / "make_figures.py").write_text(script, encoding="utf-8")
    proc = df.run_script(fp["work"])
    assert proc.returncode == 0, proc.stderr[-3000:]
    res = GateResult(target="review")
    if pre_w93:
        with mock.patch.object(df, "lint_refusals", lambda *a, **k: {}):
            synced = df.finalize(root, fp, rows, list(rows), prof, res)
    else:
        synced = df.finalize(root, fp, rows, list(rows), prof, res)
    assert synced and not res.findings, [f.to_json() for f in res.findings]
    return proc


def _with_allow(root: Path, reason: str) -> None:
    p = root / "figures" / "figure_spec.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    row = next(r for r in doc["figures"] if r["name"] == "fig_trend")
    row["layout_allow"] = [{"rule": "text_over_line", "text_contains": "Mid-sample", "reason": reason}]
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _script() -> str:
    return C2_SCRIPT.read_text(encoding="utf-8").replace(MAIN, CROSSED.strip("\n") + "\n\n\n" + MAIN)


@pytest.fixture(scope="module")
def drawn_bases(tmp_path_factory):
    """三份已画好的项目：`crossed`（有未放行的 finding）、`allowed`（规格放行）、`blank`（放行理由空白）。"""
    out = {}
    for kind in ("crossed", "allowed", "blank"):
        root = tmp_path_factory.mktemp(f"w9_{kind}") / "proj"
        shutil.copytree(FIXTURES / "figures", root)
        if kind == "allowed":
            _with_allow(root, ALLOW_REASON)
        elif kind == "blank":
            _with_allow(root, "      ")
        proc = _draw(root, _script(), pre_w93=kind != "allowed")
        out[kind] = (root, proc.stdout)
    return out


@pytest.fixture
def project(drawn_bases, tmp_path, monkeypatch):
    def _make(kind: str) -> Path:
        root = tmp_path / kind
        shutil.copytree(drawn_bases[kind][0], root)
        monkeypatch.setenv("SCI_PROJECT", str(root))
        return root

    return _make


def check(target="review"):
    return run_script("check_figure_style", ["--target", target])


def manifest_edit(root: Path, fn) -> None:
    p = root / "figures" / "figure_manifest.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    fn({e["name"]: e for e in doc["figures"]})
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def test_codex_sees_the_lint_lines_on_stdout(drawn_bases):
    stdout = drawn_bases["crossed"][1]
    assert 'LINT text_over_line | text "Mid-sample marker", ref:mid | fig_trend: ' in stdout
    assert "LINT-SUMMARY fig_ablation | findings=0 | allowed=0" in stdout


@pytest.mark.parametrize("target", ["review", "submission"])
def test_check_blocks_on_unallowed_findings(project, target):
    project("crossed")
    code, res = check(target)
    assert code == 2 and set(rules(res)) == {"layout_lint_failed"}, res
    lint_f = [f for f in res["findings"] if f["rule"] == "layout_lint_failed"]
    assert all(f["severity"] == "block" and f["extra"]["figure"] == "fig_trend" for f in lint_f)
    assert any("ref:mid" in f["message"] and "text_over_line" in f["message"] for f in lint_f)


def test_check_passes_with_allowed_findings(project):
    root = project("allowed")
    doc = json.loads((root / "figures" / "figure_manifest.json").read_text(encoding="utf-8"))
    entry = {e["name"]: e for e in doc["figures"]}["fig_trend"]
    assert entry["layout"]["findings"] == [] and entry["layout"]["allowed"]
    code, res = check()
    assert (code, rules(res)) == (0, []), res


def test_check_blocks_blank_allow_reason(project):
    project("blank")
    code, res = check()
    assert code == 2 and set(rules(res)) == {"layout_lint_failed", "layout_allow_without_reason"}, res


def test_check_blocks_missing_layout_record(project):
    root = project("allowed")
    manifest_edit(root, lambda e: e["fig_ablation"].pop("layout"))
    code, res = check()
    assert code == 2 and rules(res) == ["layout_lint_failed"], res
    assert "fig_ablation" in res["findings"][0]["message"]


def test_check_blocks_layout_record_from_an_older_lint(project):
    root = project("allowed")
    manifest_edit(root, lambda e: e["fig_ablation"]["layout"]["rules"].remove("ticklabel_overlap"))
    code, res = check()
    assert code == 2 and rules(res) == ["layout_lint_failed"], res
    assert "ticklabel_overlap" in res["findings"][0]["message"]


def test_check_blocks_allowed_record_without_a_spec_entry(project):
    root = project("crossed")

    def forge(entries):
        lay = entries["fig_trend"]["layout"]
        lay["allowed"] = [dict(f, reason=ALLOW_REASON) for f in lay["findings"]]
        lay["findings"] = []

    manifest_edit(root, forge)
    code, res = check()
    assert code == 2 and set(rules(res)) == {"layout_lint_failed"}, res
    assert all("layout_allow" in f["message"] for f in res["findings"])


def test_check_figure_spec_refuses_blank_allow_reason(project, w8_figure_floor_off):
    project("blank")
    code, res = run_script("check_figure_spec", ["--target", "review"])
    bad = [f for f in res["findings"] if f["rule"] == "figure_spec_invalid"]
    assert code == 2 and bad and "layout_allow" in bad[0]["message"], res


def test_spec_schema_takes_layout_allow():
    from figure_kit.spec import schema_errors

    spec = json.loads((FIXTURES / "figures" / "figures" / "figure_spec.json").read_text(encoding="utf-8"))
    row = spec["figures"][1]
    row["layout_allow"] = [{"rule": "text_over_line", "text_contains": "Mid", "reason": ALLOW_REASON}]
    assert schema_errors(spec, "figure_spec.schema.json") == []
    for bad in ({"rule": "text_over_line", "text_contains": "Mid", "reason": "abc"},
                {"rule": "no_such_rule", "text_contains": "Mid", "reason": ALLOW_REASON},
                {"rule": "text_over_line", "text_contains": "", "reason": ALLOW_REASON},
                {"rule": "text_over_line", "reason": ALLOW_REASON}):
        row["layout_allow"] = [bad]
        assert schema_errors(spec, "figure_spec.schema.json"), bad
