"""W9-3 · Codex 交图前自检 + 复现时 lint 不过不同步（计划 §十一 W9-3；先红后绿）。

- 任务书固定有「自检」节：脚本跑通后逐图打开 `out/<name>.png` 按刊载宽度看（单栏 3.5 in / 双栏 7.16 in）、读 `LINT` 行
  修到 `findings=0`（只有规格作者在 `layout_allow` 写好的放行除外——Codex 不能加放行）、最终消息逐图写一行
  `SELFCHECK <name> | viewed=yes | findings=<n>`。
- 控制器从 Codex 的 `-o` 最终消息里逐行解析：本批任一目标图缺这一行（或 `viewed` 不是 yes、findings 不是整数）→
  `draw_selfcheck_missing`（block），按调用失败处理，整批不同步。
- 复现后 manifest 条目有未放行的版式 lint 发现 → 该图**不同步**（`layout_lint_failed`，message 列出 LINT 行），
  同批其他图照常同步。
"""
from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest

from conftest import C2_SCRIPT
from d2_helpers import rules, run_script

GATE = "draw_figures"
MAIN = 'if __name__ == "__main__":'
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


def _df():
    return importlib.import_module("scripts.draw_figures")


def crossed_script() -> str:
    return C2_SCRIPT.read_text("utf-8").replace(MAIN, CROSSED.strip("\n") + "\n\n\n" + MAIN)


def simulate_codex(root, script: str | None = None):
    code, res = run_script(GATE, ["--taskbook"])
    assert code == 0, res
    fp = _df().figure_paths(root)
    (fp["work_src"] / "make_figures.py").write_text(script or C2_SCRIPT.read_text("utf-8"), encoding="utf-8")
    proc = _df().run_script(fp["work"])
    assert proc.returncode == 0, proc.stderr[-2000:]
    return fp, proc


def reply_call(out: Path, text: str, seen: dict | None = None):
    """替身 Codex：把最终消息 `text` 写进 `out`（相当于 `-o`），返回 ok。"""
    from review_core import CallResult

    def call(kind, prompt, *, cwd, schema, images=(), sandbox, **kw):
        if seen is not None:
            seen["prompt"] = prompt
        out.write_text(text, encoding="utf-8")
        return CallResult(outcome="ok", rc=0, session_id="fake", result_path=out, elapsed=0.0, tokens=None,
                          failure=None, stderr_path=None, attempts=1)

    return call


def synced(root):
    fp = _df().figure_paths(root)
    man = sorted(e["name"] for e in json.loads(fp["manifest"].read_text("utf-8"))["figures"]) if fp["manifest"].is_file() else []
    out = sorted({p.stem for p in fp["out"].glob("*.p*")}) if fp["out"].is_dir() else []
    return {"src": (fp["src"] / "make_figures.py").is_file(), "manifest": man, "out": out}


# ——————————————————————————— 任务书「自检」节 ———————————————————————————

def test_taskbook_has_the_selfcheck_section(c2_project, c2_spec):
    c2_spec(c2_project, lambda d: d["figures"][1].update(width="double"))   # fig_trend 改双栏
    code, res = run_script(GATE, ["--dry-run"])
    assert (code, rules(res)) == (0, []), res
    df = _df()
    text = df.figure_paths(c2_project)["taskbook"].read_text("utf-8")
    assert df.SELFCHECK_HEADING in text
    sec = text[text.index(df.SELFCHECK_HEADING):]
    sec = sec[: sec.index("\n## ", 1)]
    # (a) 逐图打开 PNG、按刊载宽度看
    assert "out/fig_ablation.png" in sec and "out/fig_trend.png" in sec
    assert "3.5 in" in sec and "7.16 in" in sec
    # (b) 读 LINT 行修到零；放行只有规格作者能加
    for s in ("LINT", "LINT-SUMMARY", "findings=0", "layout_allow", "规格作者"):
        assert s in sec, s
    # (c) 逐图的固定格式自检行（模板，每张目标图一行）
    assert "SELFCHECK fig_ablation | viewed=yes | findings=<n>" in sec
    assert "SELFCHECK fig_trend | viewed=yes | findings=<n>" in sec
    assert "draw_selfcheck_missing" in sec and "layout_lint_failed" in sec
    # 固定规则第 9 条指向自检
    rule9 = next(line for line in text.splitlines() if line.startswith("9. "))
    assert "SELFCHECK" in rule9


def test_selfcheck_width_follows_the_profile(c2_project):
    df = _df()
    from figure_kit.spec import load_profile, read_json, spec_rows

    prof, _ = load_profile(c2_project)
    prof = dict(prof, column_width_in=3.33)
    rows = spec_rows(read_json(c2_project / "figures" / "figure_spec.json", what="规格 "))
    text = df.build_taskbook(c2_project, df.figure_paths(c2_project), rows, ["fig_trend"], profile=prof)
    assert "3.33 in" in text[text.index(df.SELFCHECK_HEADING):]


# ——————————————————————————— 解析 ———————————————————————————

def test_parse_selfcheck_is_lenient_about_markdown_but_strict_about_fields():
    df = _df()
    reply = "\n".join([
        "画完了。自检：",
        "- `SELFCHECK fig_a | viewed=yes | findings=0 | allowed=1 | 单栏 3.5 in 看过，参考线标签移到右侧`",
        "SELFCHECK fig_b | viewed=YES | findings=2",
        "  * SELFCHECK fig_c | viewed=no | findings=0",
        "SELFCHECK fig_d | viewed=yes | findings=<n>",
        "SELFCHECK fig_e | findings=0",
        "我没有 SELFCHECK fig_f 这一行（不在行首，不算）",
    ])
    parsed = df.parse_selfcheck(reply)
    assert parsed["fig_a"]["viewed"] == "yes" and parsed["fig_a"]["findings"] == "0" and parsed["fig_a"]["allowed"] == "1"
    assert "参考线标签" in parsed["fig_a"]["note"]
    assert set(parsed) == {"fig_a", "fig_b", "fig_c", "fig_d", "fig_e"}
    probs = df.selfcheck_problems(parsed, ["fig_a", "fig_b", "fig_c", "fig_d", "fig_e", "fig_f"])
    joined = "\n".join(probs)
    assert "fig_a" not in joined and "fig_b" not in joined                   # viewed 大小写不计；findings 非零照收（lint 由复现判）
    for n in ("fig_c", "fig_d", "fig_e", "fig_f"):
        assert n in joined, n
    assert df.selfcheck_problems(df.parse_selfcheck(""), ["fig_a"]) != []


# ——————————————————————————— 自检行必需 ———————————————————————————

def test_fake_codex_writes_selfcheck_lines_and_go_syncs(c2_project, c2_codex):
    simulate_codex(c2_project)
    code, res = run_script(GATE, ["--go"])
    assert (code, rules(res)) == (0, []), res
    rec = json.loads(_df().figure_paths(c2_project)["draw_record"].read_text("utf-8"))
    sc = rec["batches"][0]["selfcheck"]
    assert sc["problems"] == [] and sorted(sc["lines"]) == ["fig_ablation", "fig_trend"]


def test_reply_missing_one_selfcheck_line_is_a_failed_call(c2_project, c2_codex):
    simulate_codex(c2_project)
    c2_codex("pass", SELFCHECK_OMIT="fig_trend")
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["draw_selfcheck_missing"], res
    assert "fig_trend" in res["findings"][0]["message"]
    assert synced(c2_project) == {"src": False, "manifest": [], "out": []}


def test_viewed_no_is_a_failed_call(c2_project, c2_codex):
    simulate_codex(c2_project)
    c2_codex("pass", SELFCHECK_VIEWED="no")
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["draw_selfcheck_missing"], res
    assert synced(c2_project)["manifest"] == []


def test_reply_without_any_selfcheck_is_a_failed_call(c2_project, monkeypatch, tmp_path):
    import review_core

    simulate_codex(c2_project)
    monkeypatch.setattr(review_core, "call", reply_call(tmp_path / "reply.txt", "画完了：fig_ablation、fig_trend。"))
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["draw_selfcheck_missing"], res
    assert synced(c2_project)["manifest"] == []


def test_selfcheck_reply_is_parsed_from_the_o_output(c2_project, monkeypatch, tmp_path):
    import review_core

    simulate_codex(c2_project)
    seen = {}
    monkeypatch.setattr(review_core, "call", reply_call(tmp_path / "reply.txt", 
        "SELFCHECK fig_ablation | viewed=yes | findings=0 | 单栏看过\nSELFCHECK fig_trend | viewed=yes | findings=0\n", seen))
    code, res = run_script(GATE, ["--go"])
    assert (code, rules(res)) == (0, []), res
    assert _df().SELFCHECK_HEADING in seen["prompt"]
    assert synced(c2_project)["manifest"] == ["fig_ablation", "fig_trend"]


# ——————————————————————————— 复现时 lint 不过 → 该图不同步 ———————————————————————————

def test_lint_finding_refuses_only_that_figure(c2_project, c2_codex):
    fp, proc = simulate_codex(c2_project, crossed_script())
    assert "LINT text_over_line" in proc.stdout
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["layout_lint_failed"], res
    f = res["findings"][0]
    assert f["extra"]["figure"] == "fig_trend" and f["extra"]["target"] is True
    assert 'LINT text_over_line | text "Mid-sample marker", ref:mid | fig_trend: ' in f["message"]
    assert "findings=0" in f["message"]                                       # Codex 自报 0，复现有 1 条：写进消息
    assert f["extra"]["lint"] and all(line.startswith("LINT ") for line in f["extra"]["lint"])
    assert synced(c2_project) == {"src": True, "manifest": ["fig_ablation"], "out": ["fig_ablation"]}
    rec = json.loads(fp["draw_record"].read_text("utf-8"))
    assert rec["batches"][0]["synced"] == ["fig_ablation"] and list(rec["batches"][0]["lint_refused"]) == ["fig_trend"]


def test_lint_refusal_in_finalize(c2_project, c2_draw):
    synced_names, res = c2_draw(c2_project, crossed_script())
    assert synced_names == ["fig_ablation"] and [f.rule for f in res.findings] == ["layout_lint_failed"]


def test_allowance_written_by_the_spec_author_syncs(c2_project, c2_draw, c2_spec):
    c2_spec(c2_project, lambda d: d["figures"][1].update(layout_allow=[
        {"rule": "text_over_line", "text_contains": "Mid-sample", "reason": "标签刻意压在中点参考线上，示意样本中点位置"}]))
    synced_names, res = c2_draw(c2_project, crossed_script())
    assert synced_names == ["fig_ablation", "fig_trend"] and not res.findings
    assert run_script("check_figure_style", [])[0] in (0, 1)


def test_lint_refusals_helper_reads_the_manifest_layout():
    from figure_kit.manifest import ManifestEntry

    df = _df()
    base = {"rules": ["text_outside_canvas", "text_overlap", "legend_over_data", "text_over_line", "ticklabel_overlap"],
            "findings": [], "allowed": []}

    class E:
        def __init__(self, name, layout, placeholder=False):
            self.name, self.layout, self.placeholder = name, layout, placeholder

    dirty = dict(base, findings=[{"rule": "text_overlap", "artists": ["text \"A\"", "text \"B\""], "texts": ["A", "B"],
                                  "message": "两段文字相距 0.4 pt"}])
    out = df.lint_refusals([E("clean", base), E("dirty", dirty), E("nolayout", None), E("old", dict(base, rules=["text_overlap"])),
                            E("ph", None, placeholder=True)])
    assert set(out) == {"dirty", "nolayout", "old"}
    assert out["dirty"] == ['LINT text_overlap | text "A", text "B" | dirty: 两段文字相距 0.4 pt']
    assert ManifestEntry  # 形状同 manifest 条目（name / layout / placeholder）
