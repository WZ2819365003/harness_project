"""W12-b · 「图出一次就行」（用户 2026-09-29「图出一次就行，把问题反馈到 md 一起出就行」；计划 W12 §W12-b；先红后绿）。

图像模型模式 + `config/paper.json.figure_ship_policy = ship_with_issues` 下：

1. `draw_figures --go` 只画**完全没有产物**的图（没有同步图、也没有带问题接受的图）；已同步 / 已接受的图不自动重画（不做 W11-b 重试），
   `--redraw NAME` 是唯一的重画办法（仍可用）。
2. 单次出图之后，PNG 合格但 Codex 自检没过（或缺合格的自检行）的图**自动带问题接受**：manifest 字段同 `--accept-best`
   （`accepted_with_issues: true` / `accepted_attempt` / `accepted_score`），`figures/accepted_with_issues.json` 记 `choice: auto`、
   理由「单次出图（ship_with_issues）：自检问题写入图问题清单」；该图的自检 finding 降为缺口（`figure_known_issues:<图名>`）。
   PNG 缺 / 不合格的图照旧不同步（原 finding 照报，图问题清单里是「缺图」）。
3. strict 与脚本模式不变；`--accept-best` / `--accept-attempt` 照旧可用（做过重试的项目用）。
"""
from __future__ import annotations

import json
import re

import pytest

from d2_helpers import rules, run_script
from test_schemas import check
from test_w12_issue_report import report, section, write_paper
from w11_helpers import THREE, df, draw_prompts, image_project, sim_cmd
from w12_helpers import accepted, codex_calls, history, manifest_entry, set_paper, sha, write_review

GATE = "draw_figures"
REASON = "单次出图（ship_with_issues）：自检问题写入图问题清单"
NOTE = "T1-08 画短了"
WHY = "长条正确，只丢了末位 0"


@pytest.fixture
def w12b(c2_project, c2_codex, tmp_path):
    image_project(c2_project)
    set_paper(c2_project, figure_ship_policy="ship_with_issues")
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path))
    return c2_project


def fail(c2_codex, tmp_path, figs, **env) -> None:
    """假 Codex：`figs` 这几张自检报不符（数据图 text_verbatim=no + values=bad；示意图 text_verbatim=no + edges=(N-1)/N）。"""
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path), IMAGE_FAIL=",".join(figs), **env)


def draw_record(root) -> dict:
    return json.loads((root / "figures" / "work" / "draw_record.json").read_text("utf-8"))


def outs(root) -> dict[str, str]:
    d = root / "figures" / "out"
    return {p.name: sha(p) for p in sorted(d.glob("*.png"))} if d.is_dir() else {}


def overview_row(text: str, name: str) -> str:
    """图问题清单「二、一览」里这张图的那一行。"""
    (row,) = [ln for ln in text.split("## 二、一览", 1)[1].split("## 三", 1)[0].splitlines() if f"`{name}`" in ln]
    return row


@pytest.fixture
def shipped(w12b, c2_codex, tmp_path):
    """单次出图：fig_ablation 自检过、正常同步；fig_trend / fig_flow 自检没过 → 自动带问题接受。"""
    fail(c2_codex, tmp_path, ["fig_trend", "fig_flow"], IMAGE_NOTE=NOTE)
    code, res = run_script(GATE, ["--go"])
    assert code == 1, res
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path), IMAGE_FAIL=None, IMAGE_NOTE=None)
    return w12b


# ——————————————————————————— 1. 单次出图、自检没过 → 自动带问题接受 ———————————————————————————

def test_single_attempt_auto_accepts_a_failed_selfcheck(w12b, c2_codex, tmp_path):
    fail(c2_codex, tmp_path, ["fig_trend", "fig_flow"], IMAGE_NOTE=NOTE)
    code, res = run_script(GATE, ["--go"])
    assert code == 1, res                                               # 只剩缺口：review 1
    got = sorted((f["rule"], f["severity"], f["extra"]["figure"]) for f in res["findings"])
    assert got == [("image_selfcheck_failed", "gap", "fig_flow"), ("image_selfcheck_failed", "gap", "fig_trend")], res
    assert all("ship_with_issues" in f["message"] and "图问题清单" in f["message"] for f in res["findings"])
    assert {g["gap_id"] for g in res["gaps"]} == {"figure_known_issues:fig_flow", "figure_known_issues:fig_trend"}
    assert codex_calls(w12b) == 1                                       # 一次调用、没有重试

    h = history(w12b)
    check("selfcheck_history.schema.json", h)
    doc = accepted(w12b)
    assert doc["policy"] == "ship_with_issues" and set(doc["figures"]) == {"fig_flow", "fig_trend"}
    for n in ("fig_trend", "fig_flow"):
        (e,) = h[n]
        assert e["synced"] is False and e["rules"] == ["image_selfcheck_failed"] and e["failed"], e
        assert e["problems"] and NOTE in e["line"]
        m = manifest_entry(w12b, n)
        assert m["render"] == "image_model" and m["accepted_with_issues"] is True
        assert m["accepted_attempt"] == 1
        assert m["accepted_score"] == pytest.approx(df().attempt_score(e["fields"])[0])
        assert m["image_model"]["codex_call_id"] == e["call_id"] and m["image_model"]["selfcheck"]["line"] == e["line"]
        assert sha(w12b / "figures" / "out" / f"{n}.png") == e["attempt_sha256"]
        assert sha(w12b / "figures" / "src" / "image_prompts" / f"{n}.md") == e["prompt_sha256"]   # 交出的提示词原文
        assert (w12b / "figures" / "out" / f"{n}.pdf").is_file()
        r = doc["figures"][n]
        assert (r["choice"], r["attempt"], r["auto_attempt"], r["reason"]) == ("auto", 1, 1, REASON), r
        assert r["was"] == "no_product" and r["attempts_total"] == 1 and r["candidates"] == [
            {"attempt": 1, "score": r["score"]}]
        assert (r["png_sha256"], r["call_id"], r["selfcheck_line"]) == (e["attempt_sha256"], e["call_id"], e["line"])
    assert manifest_entry(w12b, "fig_trend")["accepted_score"] == 1       # text no、values bad、edges n/a
    abl = manifest_entry(w12b, "fig_ablation")
    assert "accepted_with_issues" not in abl and h["fig_ablation"][0]["synced"] is True
    check("figure_manifest.schema.json", json.loads((w12b / "figures/figure_manifest.json").read_text("utf-8")))
    rec = draw_record(w12b)
    assert rec["synced"] == ["fig_ablation"] and rec["accepted"] == ["fig_flow", "fig_trend"]

    code, res = run_script("check_figure_style", ["--target", "review"])   # S4 机械闸：缺口、不 block
    assert code == 1, res
    known = sorted(f["extra"]["figure"] for f in res["findings"] if f["rule"] == "figure_known_issues")
    assert known == ["fig_flow", "fig_trend"] and "manifest_mismatch" not in rules(res)


def test_a_missing_selfcheck_line_is_auto_accepted_too(w12b, c2_codex, tmp_path):
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path), SELFCHECK_OMIT="fig_trend")
    code, res = run_script(GATE, ["--go"])
    assert code == 1, res
    assert [(f["rule"], f["severity"]) for f in res["findings"]] == [("draw_selfcheck_missing", "gap")], res
    assert res["findings"][0]["extra"]["figures"] == ["fig_trend"]
    assert {g["gap_id"] for g in res["gaps"]} == {"figure_known_issues:fig_trend"}
    m = manifest_entry(w12b, "fig_trend")
    assert (m["accepted_with_issues"], m["accepted_attempt"], m["accepted_score"]) == (True, 1, 0)
    (e,) = history(w12b)["fig_trend"]
    assert e["synced"] is False and e["failed"] == ["selfcheck_line"] and e["rules"] == ["draw_selfcheck_missing"]
    assert accepted(w12b)["figures"]["fig_trend"]["reason"] == REASON
    assert {n for n in THREE if "accepted_with_issues" not in manifest_entry(w12b, n)} == {"fig_ablation", "fig_flow"}


# ——————————————————————————— 2. 不自动重画 ———————————————————————————

def test_a_second_go_draws_nothing(shipped, c2_codex, tmp_path):
    before, h0, calls = outs(shipped), history(shipped), codex_calls(shipped)
    write_review(shipped, "fig_ablation", block=["T1-08 标值 −1.857，条长只到约 −1.67。"])   # 同步图 needs_fix：也不自动重画
    fail(c2_codex, tmp_path, ["fig_trend"])
    code, res = run_script(GATE, ["--go"])
    assert (code, rules(res)) == (0, []), res
    assert codex_calls(shipped) == calls and history(shipped) == h0 and outs(shipped) == before
    code, res = run_script(GATE, ["--go", "--only", "fig_trend"])      # --only 只收窄、不扩大
    assert (code, rules(res)) == (0, []) and codex_calls(shipped) == calls, res
    fp = df().figure_paths(shipped)
    if fp["taskbook"].exists():
        fp["taskbook"].unlink()
    code, res = run_script(GATE, ["--dry-run"])
    assert (code, rules(res)) == (0, []) and not fp["taskbook"].exists(), res


def test_select_targets_counts_accepted_figures_only_when_asked(shipped):
    from figure_kit.spec import read_json, spec_rows

    fp = df().figure_paths(shipped)
    rows = spec_rows(read_json(fp["spec"], what="规格 "))
    assert df().select_targets(fp, rows, [], mode="image_model", accepted_counts=True) == []
    assert sorted(df().select_targets(fp, rows, [], mode="image_model")) == ["fig_flow", "fig_trend"]   # 缺省 = strict 口径（W12）


def test_explicit_redraw_still_redraws(shipped, c2_codex, tmp_path, monkeypatch):
    monkeypatch.setenv("W11_PNG_SIZE", "1600x1024")                     # 第二次的图字节不同
    code, res = run_script(GATE, ["--go", "--redraw", "fig_trend"])
    assert (code, rules(res)) == (0, []), res
    h = history(shipped)
    assert len(h["fig_trend"]) == 2 and h["fig_trend"][1]["synced"] is True
    assert len(h["fig_flow"]) == 1 and len(h["fig_ablation"]) == 1      # 别的图不动
    prompt = draw_prompts(shipped)[-1]
    assert "### fig_trend" in prompt and "### fig_flow" not in prompt
    assert "PREVIOUS ATTEMPT FAILED ON" in prompt                        # 上一次（带问题接受的那次）的自检问题照写
    m = manifest_entry(shipped, "fig_trend")
    assert "accepted_with_issues" not in m and m["image_model"]["codex_call_id"] == h["fig_trend"][1]["call_id"]
    assert sha(shipped / "figures/out/fig_trend.png") == h["fig_trend"][1]["attempt_sha256"]


def test_an_explicit_redraw_that_fails_again_ships_the_new_attempt(shipped, c2_codex, tmp_path, monkeypatch):
    monkeypatch.setenv("W11_PNG_SIZE", "1600x1024")
    fail(c2_codex, tmp_path, ["fig_flow"])
    code, res = run_script(GATE, ["--go", "--redraw", "fig_flow"])
    assert code == 1 and [(f["rule"], f["severity"]) for f in res["findings"]] == [("image_selfcheck_failed", "gap")], res
    h = history(shipped)["fig_flow"]
    m = manifest_entry(shipped, "fig_flow")
    assert (m["accepted_with_issues"], m["accepted_attempt"]) == (True, 2)
    assert sha(shipped / "figures/out/fig_flow.png") == h[1]["attempt_sha256"] != h[0]["attempt_sha256"]
    r = accepted(shipped)["figures"]["fig_flow"]
    assert (r["attempt"], r["was"], r["attempts_total"], r["reason"]) == (2, "redraw", 2, REASON)
    assert "fig_trend" in accepted(shipped)["figures"]                  # 别的图的决定保留


# ——————————————————————————— 3. PNG 缺 / 不合格：不接受 ———————————————————————————

@pytest.mark.parametrize("env,rule", [("W11_PNG_SMALL", "image_model_png_invalid"),
                                      ("W11_PNG_JPEG", "image_model_png_invalid"),
                                      ("W11_PNG_MPL", "image_model_code_found"),
                                      ("W11_PNG_SKIP", "targets_not_drawn")])
def test_an_invalid_png_is_not_accepted(w12b, c2_codex, tmp_path, monkeypatch, env, rule):
    fail(c2_codex, tmp_path, ["fig_trend"])
    monkeypatch.setenv(env, "fig_trend")
    code, res = run_script(GATE, ["--go"])
    assert code == 2, res
    got = sorted((f["rule"], f["severity"]) for f in res["findings"])
    assert got == sorted([(rule, "block"), ("image_selfcheck_failed", "block")]), res
    assert all(f["extra"]["figure"] == "fig_trend" for f in res["findings"])
    assert not res["gaps"]
    assert manifest_entry(w12b, "fig_trend") is None and "fig_trend.png" not in outs(w12b)
    assert "fig_trend" not in (accepted(w12b).get("figures") or {})
    (e,) = history(w12b)["fig_trend"]
    assert e["synced"] is False and set(e["rules"]) == {rule, "image_selfcheck_failed"}
    write_paper(w12b)
    assert run_script("build_figure_issue_report", [])[0] == 0
    text = report(w12b)
    assert "缺图" in overview_row(text, "fig_trend") and "缺图" in section(text, 2)


def test_a_symlinked_png_cannot_be_accepted(tmp_path):
    from w12_helpers import png

    out = tmp_path / "work" / "out"
    real = png(tmp_path / "elsewhere.png")
    out.mkdir(parents=True)
    (out / "fig_a.png").symlink_to(real)
    png(out / "fig_b.png")
    fp = {"work_out": out}
    assert df().image_png_refusal(fp, "fig_a") is None                   # 同步照旧（复制跟随链接）
    f = df().image_png_refusal(fp, "fig_a", archivable=True)             # 带问题接受要能存档：不收
    assert f is not None and f.rule == "image_model_png_invalid" and "符号链接" in f.message
    assert df().image_png_refusal(fp, "fig_b", archivable=True) is None
    assert df().image_png_refusal(fp, "fig_c", archivable=True).rule == "targets_not_drawn"


def test_a_figure_without_any_product_is_drawn_by_the_next_go(w12b, c2_codex, tmp_path, monkeypatch):
    fail(c2_codex, tmp_path, ["fig_trend"])
    monkeypatch.setenv("W11_PNG_SKIP", "fig_trend")
    assert run_script(GATE, ["--go"])[0] == 2
    monkeypatch.delenv("W11_PNG_SKIP")
    calls = codex_calls(w12b)
    code, res = run_script(GATE, ["--go"])                               # 还没有产物：照画（只它一张）
    assert code == 1 and rules(res) == ["image_selfcheck_failed"], res
    assert codex_calls(w12b) == calls + 1 and "### fig_ablation" not in draw_prompts(w12b)[-1]
    m = manifest_entry(w12b, "fig_trend")
    assert (m["accepted_with_issues"], m["accepted_attempt"]) == (True, 2)


def test_the_taskbook_tells_codex_there_is_one_attempt(w12b):
    fp = df().figure_paths(w12b)
    run_script(GATE, ["--dry-run"])
    text = fp["taskbook"].read_text("utf-8")
    assert "只出这一次" in text and "图问题清单" in text and "照实报" in text
    set_paper(w12b, figure_ship_policy="strict")
    run_script(GATE, ["--dry-run"])
    text = fp["taskbook"].read_text("utf-8")
    assert "只出这一次" not in text and "该图**不同步" in text


# ——————————————————————————— 4. 图问题清单 ———————————————————————————

def test_the_issue_report_lists_the_auto_accepted_figures(shipped):
    write_paper(shipped)
    assert run_script("build_figure_issue_report", [])[0] == 0
    text = report(shipped)
    trend = section(text, 2)
    assert "带已知问题" in trend and "第 1 次" in trend and REASON in trend
    assert "SELFCHECK fig_trend | viewed=yes | text_verbatim=no" in trend and NOTE in trend
    assert "Codex 自检没过" in trend
    assert "带已知问题" in overview_row(text, "fig_flow") and "带已知问题" not in overview_row(text, "fig_ablation")


# ——————————————————————————— 5. strict / 脚本模式不变；--accept-best 照旧 ———————————————————————————

def test_strict_is_unchanged(w12b, c2_codex, tmp_path):
    set_paper(w12b, figure_ship_policy="strict")
    fail(c2_codex, tmp_path, ["fig_trend", "fig_flow"])
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["image_selfcheck_failed"] * 2, res
    assert all(f["severity"] == "block" for f in res["findings"]) and not res["gaps"]
    assert manifest_entry(w12b, "fig_trend") is None and manifest_entry(w12b, "fig_flow") is None
    assert accepted(w12b) == {}
    code, res = run_script(GATE, ["--go"])                               # W11-b：没同步的接着重试
    assert code == 2 and len(history(w12b)["fig_trend"]) == 2 and len(history(w12b)["fig_ablation"]) == 1


def test_strict_retries_an_accepted_figure_as_before(shipped):
    set_paper(shipped, figure_ship_policy="strict")
    fp = df().figure_paths(shipped)
    run_script(GATE, ["--dry-run"])
    text = fp["taskbook"].read_text("utf-8")
    assert "### fig_trend" in text and "### fig_flow" in text and "### fig_ablation" not in text


def test_script_mode_is_unchanged(c2_project, c2_codex):
    from test_w9_3_selfcheck import simulate_codex

    set_paper(c2_project, figure_ship_policy="ship_with_issues")
    simulate_codex(c2_project)
    c2_codex("pass", SELFCHECK_OMIT="fig_trend")
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["draw_selfcheck_missing"], res   # 脚本模式：缺自检行仍是整批不同步
    assert all(f["severity"] == "block" for f in res["findings"])
    assert not (c2_project / "figures" / "figure_manifest.json").exists() and accepted(c2_project) == {}


def test_script_mode_does_not_read_the_ship_policy(c2_project):
    set_paper(c2_project, figure_ship_policy="lenient")                  # 写错：脚本模式照旧（由 S0 报）
    code, res = run_script(GATE, ["--dry-run"])
    assert (code, rules(res)) == (0, []), res


def test_accept_best_still_works_for_projects_that_retried(w12b, c2_codex, tmp_path, monkeypatch):
    set_paper(w12b, figure_ship_policy="strict")
    fail(c2_codex, tmp_path, ["fig_trend"], IMAGE_NOTE=NOTE)
    run_script(GATE, ["--go"])
    monkeypatch.setenv("W11_PNG_SIZE", "1600x1024")
    run_script(GATE, ["--go"])                                           # strict 下重试了一次（共两次，都没过）
    assert len(history(w12b)["fig_trend"]) == 2
    set_paper(w12b, figure_ship_policy="ship_with_issues")
    code, res = run_script(GATE, ["--accept-best"])
    assert (code, rules(res)) == (0, []), res
    assert manifest_entry(w12b, "fig_trend")["accepted_attempt"] == 2    # 同分取较晚
    code, res = run_script(GATE, ["--accept-best", "--accept-attempt", "fig_trend=1", "--reason", WHY])
    assert (code, rules(res)) == (0, []), res
    r = accepted(w12b)["figures"]["fig_trend"]
    assert (r["attempt"], r["choice"], r["reason"]) == (1, "manual", WHY)


# ——————————————————————————— 6. 文档 ———————————————————————————

def test_docs_register_w12b():
    from core import paths

    skill = (paths.HARNESS_ROOT / "skills" / "图表生产" / "SKILL.md").read_text("utf-8")
    sec = skill.split("## 图像模型模式", 1)[1].split("\n## ", 1)[0]
    assert "出一次" in sec and "图问题清单" in sec and "出件" in sec
    assert re.search(r"出一次\s*→\s*自检与复核问题写进图问题清单\s*→\s*出件", sec)
    assert "--redraw" in sec and "可选" in sec and "--accept-best" in sec
    plan = (paths.HARNESS_ROOT / "docs/superpowers/plans/2026-09-29-W12-带问题出件与图问题清单.md").read_text("utf-8")
    assert "## §W12-b" in plan
    head = (paths.HARNESS_ROOT / "lib/scripts/draw_figures.py").read_text("utf-8").split('"""', 2)[1]
    assert "W12-b" in head and REASON in head
