"""W12 · 带问题出件机制（计划 `2026-09-29-W12-带问题出件与图问题清单.md` §设计 1–4；先红后绿）。

1. 图像模型模式每批之后，控制器把每张目标图的 `work/out/<图名>.png`（同步与否）存档到 `figures/attempts/<图名>/attempt_<k>.png`，
   自检史条目记 `attempt_png` / `attempt_sha256`；`--import-attempts <tsv>` 把 W12 之前的原图补进存档。
2. `config/paper.json.figure_ship_policy ∈ {strict, ship_with_issues}`（缺省 strict；S0 校验）。
3. `draw_figures --accept-best [--only …] [--accept-attempt 图=k --reason …]`：只在 ship_with_issues 下可用（strict → block
   `ship_policy_strict`）；对没通过的图按分数（text_verbatim=yes +1、values ∈ {ok, n/a} +1、edges k/N 加 k/N，n/a 记 1；同分取较晚）
   或人工指定挑一张存档尝试，装进 `figures/out`，manifest 记 `accepted_with_issues` / `accepted_attempt` / `accepted_score`，
   决定记进 `figures/accepted_with_issues.json`。不调 Codex，不计尝试预算。
4. 闸：ship_with_issues 下接受图 → `check_figure_style` gap `figure_known_issues:<图名>`；`review_figures --check` 把接受图的有效
   needs_fix 记录改记 gap `figure_known_issues:<图名>`；strict 下不变。
"""
from __future__ import annotations

import importlib
import json

import pytest

from d2_helpers import rules, run_script
from test_schemas import check
from w11_helpers import THREE, df, image_project, sim_cmd
from w12_helpers import (
    accepted,
    codex_calls,
    fields,
    history,
    manifest_entry,
    png,
    seed,
    set_paper,
    sha,
    write_review,
)

GATE = "draw_figures"
WHY = "长条正确，只丢了末位 0"


@pytest.fixture
def w12(c2_project, c2_codex, tmp_path):
    image_project(c2_project)
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path))
    return c2_project


def ship(root) -> None:
    set_paper(root, figure_ship_policy="ship_with_issues")


def _im():
    return importlib.import_module("figure_kit.image_model")


# ——————————————————————————— 1. 尝试存档 ———————————————————————————

def test_every_attempt_is_archived_per_batch(w12, c2_codex, tmp_path, monkeypatch):
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path), IMAGE_FAIL="fig_trend,fig_flow")
    code, res = run_script(GATE, ["--go", "--batch", "2"])
    assert code == 2 and rules(res) == ["image_selfcheck_failed"] * 2, res
    h = history(w12)
    check("selfcheck_history.schema.json", h)
    for n in THREE:                                                   # 同步与否都存
        (e,) = h[n]
        arch = w12 / "figures" / "attempts" / n / "attempt_1.png"
        assert e["attempt_png"] == f"figures/attempts/{n}/attempt_1.png" and arch.is_file(), n
        assert e["attempt_sha256"] == sha(arch)
        prompt = arch.with_name("attempt_1.prompt.md")                  # 这次交给 image_gen 的提示词原文
        assert sha(prompt) == e["prompt_sha256"], n
    assert sha(w12 / "figures" / "out" / "fig_ablation.png") == h["fig_ablation"][0]["attempt_sha256"]
    assert not (w12 / "figures" / "out" / "fig_trend.png").exists()

    monkeypatch.setenv("W11_PNG_SIZE", "1600x1024")                  # 第二次的图字节不同
    code, res = run_script(GATE, ["--go"])                              # 只重画没同步的两张
    h2 = history(w12)
    check("selfcheck_history.schema.json", h2)
    assert len(h2["fig_ablation"]) == 1 and len(h2["fig_trend"]) == 2 and len(h2["fig_flow"]) == 2
    a2 = w12 / "figures" / "attempts" / "fig_trend" / "attempt_2.png"
    assert h2["fig_trend"][1]["attempt_png"] == "figures/attempts/fig_trend/attempt_2.png"
    assert sha(a2) == h2["fig_trend"][1]["attempt_sha256"] != h2["fig_trend"][0]["attempt_sha256"]
    assert (w12 / "figures" / "attempts" / "fig_trend" / "attempt_1.png").is_file()   # 旧的不动
    assert not (w12 / "figures" / "attempts" / "fig_ablation" / "attempt_2.png").exists()


def test_a_figure_that_was_not_handed_in_has_no_archive(w12, c2_codex, tmp_path, monkeypatch):
    monkeypatch.setenv("W11_PNG_SKIP", "fig_trend")
    run_script(GATE, ["--go"])
    (e,) = history(w12)["fig_trend"]
    assert "attempt_png" not in e and not (w12 / "figures" / "attempts" / "fig_trend").exists()
    check("selfcheck_history.schema.json", history(w12))


# ——————————————————————————— 1b. 导入 W12 之前的原图 ———————————————————————————

def _tsv(root, rows, name="import.tsv"):
    p = root / name
    p.write_text("\n".join("\t".join(str(c) for c in r) for r in rows) + "\n", encoding="utf-8")
    return p


def test_import_attempts_archives_and_annotates_the_history(w12, tmp_path):
    seed(w12, "fig_trend", [{"fields": fields(values="bad")}, {"fields": fields(values="bad")}], archive=False)
    seed(w12, "fig_flow", [{"fields": fields(edges="1/2", values="n/a")}], archive=False)
    gen = tmp_path / "generated_images"
    t1, t2 = png(gen / "a.png", 1600, 1024), png(gen / "b.png", 1700, 1024)
    f1 = png(gen / "c.png", 1800, 1024)
    (gen / "bad.png").write_bytes(b"not a png")
    tsv = _tsv(tmp_path, [
        ["图名", "png 路径", "尝试序号"],                              # 表头：跳过
        ["# 注释行"],
        ["fig_trend", t1, 1],
        ["fig_trend", "generated_images/b.png", 2],                   # 相对路径：相对 TSV 所在目录
        ["fig_flow", f1, 1],
        ["fig_nope", f1, 1],                                          # 规格里没有
        ["fig_flow", f1, 2],                                          # 历史里没有第 2 次
        ["fig_trend", gen / "missing.png", 1],                        # 文件不在
        ["fig_trend", gen / "bad.png", 2],                            # 不是 PNG
        ["fig_trend", t1],                                            # 列不够
    ])
    code, res = run_script(GATE, ["--import-attempts", str(tsv)])
    assert code == 2 and rules(res) == ["attempt_import_invalid"] * 5, res
    lines = sorted(f["extra"]["line"] for f in res["findings"])
    assert lines == [6, 7, 8, 9, 10]
    h = history(w12)
    check("selfcheck_history.schema.json", h)
    assert h["fig_trend"][0]["attempt_png"] == "figures/attempts/fig_trend/attempt_1.png"
    assert h["fig_trend"][0]["attempt_sha256"] == sha(t1) == sha(w12 / "figures/attempts/fig_trend/attempt_1.png")
    assert h["fig_trend"][1]["attempt_sha256"] == sha(t2)
    assert h["fig_flow"][0]["attempt_sha256"] == sha(f1)
    assert h["fig_trend"][0]["fields"]["values"] == "bad"            # 其余字段不动

    ok = _tsv(tmp_path, [["fig_trend", t1, 1]], "again.tsv")          # 同一张再导：不报、不重复
    assert run_script(GATE, ["--import-attempts", str(ok)])[0] == 0
    clash = _tsv(tmp_path, [["fig_trend", t2, 1]], "clash.tsv")       # 第 1 次已有不同的存档：不覆盖
    code, res = run_script(GATE, ["--import-attempts", str(clash)])
    assert code == 2 and rules(res) == ["attempt_import_invalid"] and "不覆盖" in res["findings"][0]["message"]
    assert history(w12)["fig_trend"][0]["attempt_sha256"] == sha(t1)


# ——————————————————————————— 2. 出件策略 ———————————————————————————

def test_ship_policy_default_and_validation(w12):
    im = _im()
    assert im.ship_policy(w12) == "strict" and im.SHIP_POLICIES == ("strict", "ship_with_issues")
    ship(w12)
    assert im.ship_policy(w12) == "ship_with_issues"
    set_paper(w12, figure_ship_policy="lenient")
    with pytest.raises(ValueError):
        im.ship_policy(w12)
    assert im.ship_policy_problem({"figure_ship_policy": "lenient"})
    assert im.ship_policy_problem({}) is None and im.ship_policy_problem({"figure_ship_policy": "strict"}) is None
    code, res = run_script(GATE, ["--accept-best"])
    assert (code, res["execution_status"]) == (2, "error")


@pytest.mark.parametrize("value,bad", [("lenient", True), (True, True), ("strict", False), ("ship_with_issues", False),
                                       (None, False)])
def test_s0_validates_the_ship_policy(tmp_project, value, bad):
    root = tmp_project("synthetic")
    set_paper(root, figure_ship_policy=value)
    code, res = run_script("check_scoping", ["--target", "review"])
    got = [f for f in res["findings"] if f["rule"] == "invalid_figure_ship_policy"]
    assert bool(got) == bad, res
    if bad:
        assert got[0]["severity"] == "block" and code == 2


# ——————————————————————————— 3. --accept-best ———————————————————————————

def test_accept_best_is_blocked_under_strict(w12):
    seed(w12, "fig_trend", [{"fields": fields(values="bad")}])
    for argv in (["--accept-best"], ["--accept-best", "--accept-attempt", "fig_trend=1", "--reason", WHY]):
        code, res = run_script(GATE, argv)
        assert code == 2 and rules(res) == ["ship_policy_strict"], res
    assert manifest_entry(w12, "fig_trend") is None and accepted(w12) == {}


def test_accept_best_needs_the_image_model_mode(w12):
    ship(w12)
    set_paper(w12, figure_mode="script")
    code, res = run_script(GATE, ["--accept-best"])
    assert code == 2 and rules(res) == ["accept_best_needs_image_model"], res


def test_attempt_score():
    score = df().attempt_score
    assert score(fields(text="yes", edges="n/a", values="ok"))[0] == 3
    assert score(fields(text="no", edges="n/a", values="bad"))[0] == 1
    assert score(fields(text="yes", edges="15/19", values="n/a"))[0] == pytest.approx(2 + 15 / 19)
    assert score(fields(text="no", edges="0/2", values="n/a"))[0] == 1
    assert score({"viewed": None, "text_verbatim": None, "edges": None, "values": None})[0] == 0
    total, detail = score(fields(text="yes", edges="1/2", values="n/a"))
    assert total == 2.5 and detail == {"text_verbatim": 1, "values": 1, "edges": 0.5}


def test_accept_best_picks_the_highest_score_and_the_later_one_on_a_tie(w12):
    ship(w12)
    seed(w12, "fig_flow", [{"fields": fields(text="no", edges="1/2", values="n/a")},        # 1.5
                           {"fields": fields(text="yes", edges="1/2", values="n/a")},       # 2.5
                           {"fields": fields(text="no", edges="2/2", values="n/a")}])       # 2.0
    seed(w12, "fig_trend", [{"fields": fields(values="bad")}, {"fields": fields(values="bad")}])   # 2 = 2 → 较晚
    before = codex_calls(w12)
    h0 = history(w12)
    code, res = run_script(GATE, ["--accept-best", "--only", "fig_flow,fig_trend"])
    assert (code, rules(res)) == (0, []), res
    assert codex_calls(w12) == before and history(w12) == h0          # 不调 Codex、不计尝试
    fl, tr = manifest_entry(w12, "fig_flow"), manifest_entry(w12, "fig_trend")
    assert (fl["accepted_attempt"], fl["accepted_score"]) == (2, 2.5)
    assert (tr["accepted_attempt"], tr["accepted_score"]) == (2, 2)
    assert sha(w12 / "figures/out/fig_flow.png") == h0["fig_flow"][1]["attempt_sha256"]
    assert sha(w12 / "figures/out/fig_trend.png") == h0["fig_trend"][1]["attempt_sha256"]
    assert manifest_entry(w12, "fig_ablation") is None                # 不在 --only 里


def test_accepted_figures_are_installed_and_recorded(w12):
    ship(w12)
    seed(w12, "fig_trend", [{"fields": fields(values="bad"), "note": "T1-08 画短了"}])
    code, res = run_script(GATE, ["--accept-best", "--only", "fig_trend"])
    assert (code, rules(res)) == (0, []), res
    e = manifest_entry(w12, "fig_trend")
    assert e["render"] == "image_model" and e["accepted_with_issues"] is True
    assert (e["accepted_attempt"], e["accepted_score"]) == (1, 2)
    assert e["image_model"]["codex_call_id"] == "draw_fig_trend_1"
    assert e["image_model"]["selfcheck"]["values"] == "bad"
    check("figure_manifest.schema.json", json.loads((w12 / "figures/figure_manifest.json").read_text("utf-8")))
    from figure_kit.spec import load_profile
    from pdf_kit import figure_probe

    w, _h = figure_probe.page_box_in(w12 / "figures/out/fig_trend.pdf")
    assert abs(w - load_profile(w12)[0]["column_width_in"]) < 0.01
    rec = accepted(w12)
    assert rec["policy"] == "ship_with_issues" and rec["when"]
    f = rec["figures"]["fig_trend"]
    assert (f["attempt"], f["choice"], f["score"]) == (1, "auto", 2)
    assert f["png_sha256"] == sha(w12 / "figures/out/fig_trend.png") and f["reason"]
    assert f["was"] == "no_product" and f["candidates"] == [{"attempt": 1, "score": 2}]
    code, res = run_script("check_figure_style", ["--target", "review"])   # 条目本身过闸（只剩缺口）
    assert "manifest_mismatch" not in rules(res), res


def test_passed_figures_are_left_alone_and_needs_fix_figures_are_targets(w12, c2_codex, tmp_path):
    code, res = run_script(GATE, ["--go"])                             # 三张都自检过、同步
    assert (code, rules(res)) == (0, []), res
    ship(w12)
    before = {n: sha(w12 / "figures/out" / f"{n}.png") for n in THREE}
    code, res = run_script(GATE, ["--accept-best"])
    assert (code, rules(res)) == (0, []) and accepted(w12) == {}, res   # 都通过了：什么都不做
    write_review(w12, "fig_ablation", block=["T1-08 标值 −1.857，条长只到约 −1.67。"])
    fp_before = json.loads((w12 / "台账/reviews/figure_fig_ablation.json").read_text("utf-8"))["packet_fingerprint"]
    code, res = run_script(GATE, ["--accept-best"])
    assert (code, rules(res)) == (0, []), res
    e = manifest_entry(w12, "fig_ablation")
    assert e["accepted_with_issues"] is True and e["accepted_attempt"] == 1
    assert sha(w12 / "figures/out/fig_ablation.png") == before["fig_ablation"]
    assert accepted(w12)["figures"]["fig_ablation"]["was"] == "needs_fix"
    assert "accepted_with_issues" not in manifest_entry(w12, "fig_trend")
    from figure_kit import review as FR

    assert FR.figure_fingerprint(w12, "fig_ablation") == fp_before    # 同一张图：复核记录不因接受而失效


def test_no_archived_attempt_is_reported(w12):
    ship(w12)
    seed(w12, "fig_trend", [{"fields": fields(values="bad")}], archive=False)
    code, res = run_script(GATE, ["--accept-best", "--only", "fig_trend"])
    assert code == 2 and rules(res) == ["accept_best_no_attempt"], res
    assert res["findings"][0]["extra"]["figure"] == "fig_trend" and manifest_entry(w12, "fig_trend") is None


def test_tampered_or_invalid_archives_are_not_candidates(w12):
    ship(w12)
    p1, p2 = seed(w12, "fig_trend", [{"fields": fields()}, {"fields": fields(values="bad")}])
    png(p1, 1900, 1024, "swapped")                                    # 存档被换过：sha 对不上 → 不用
    code, res = run_script(GATE, ["--accept-best", "--only", "fig_trend"])
    assert (code, rules(res)) == (0, []), res
    assert manifest_entry(w12, "fig_trend")["accepted_attempt"] == 2


# ——————————————————————————— 3b. 人工指定（协调者补充） ———————————————————————————

def test_manual_choice_overrides_the_score(w12):
    ship(w12)
    seed(w12, "fig_ablation", [{"fields": fields(values="bad"), "note": "T1-07 丢末位 0"},
                               {"fields": fields(values="bad"), "note": "T1-08 画到 −1.67"}])
    code, res = run_script(GATE, ["--accept-best", "--only", "fig_ablation", "--accept-attempt", "fig_ablation=1",
                                  "--reason", WHY])
    assert (code, rules(res)) == (0, []), res
    e = manifest_entry(w12, "fig_ablation")
    assert (e["accepted_attempt"], e["accepted_score"]) == (1, 2)
    f = accepted(w12)["figures"]["fig_ablation"]
    assert (f["attempt"], f["choice"], f["reason"]) == (1, "manual", WHY)
    assert f["auto_attempt"] == 2                                     # 自动本会选第 2 次
    assert sha(w12 / "figures/out/fig_ablation.png") == history(w12)["fig_ablation"][0]["attempt_sha256"]


@pytest.mark.parametrize("argv,needle", [
    (["--accept-attempt", "fig_ablation=1", "--reason", "短"], "至少 5 个字"),
    (["--accept-attempt", "fig_ablation=1"], "--reason"),
    (["--accept-attempt", "fig_ablation=3", "--reason", WHY], "第 3 次"),
    (["--accept-attempt", "fig_ablation", "--reason", WHY], "图名=尝试序号"),
    (["--accept-attempt", "fig_nope=1", "--reason", WHY], "规格里没有"),
    (["--accept-attempt", "fig_trend=1", "--reason", WHY, "--only", "fig_ablation"], "不在这次"),
])
def test_bad_manual_choices_block_and_change_nothing(w12, argv, needle):
    ship(w12)
    seed(w12, "fig_ablation", [{"fields": fields(values="bad")}, {"fields": fields(values="bad")}])
    seed(w12, "fig_trend", [{"fields": fields(values="bad")}])
    code, res = run_script(GATE, ["--accept-best"] + argv)
    assert code == 2 and rules(res) == ["accept_attempt_invalid"], res
    assert needle in res["findings"][0]["message"], res["findings"][0]["message"]
    assert manifest_entry(w12, "fig_ablation") is None and accepted(w12) == {}


def test_manual_choice_needs_accept_best(w12):
    ship(w12)
    seed(w12, "fig_ablation", [{"fields": fields(values="bad")}])
    code, res = run_script(GATE, ["--dry-run", "--accept-attempt", "fig_ablation=1", "--reason", WHY])
    assert code == 2 and rules(res) == ["accept_attempt_invalid"] and "--accept-best" in res["findings"][0]["message"]


def test_an_accepted_figure_is_retried_by_go_without_redraw_only_under_strict(w12):
    """W12（strict 口径）：接受图不算已有产物，`--go` 接着重试；W12-b：ship_with_issues 下「图出一次就行」，接受图算已有产物、
    不自动重画（`accepted_counts=True`；只有 `--redraw`，见 test_w12b_single_attempt）。"""
    ship(w12)
    seed(w12, "fig_trend", [{"fields": fields(values="bad")}])
    run_script(GATE, ["--accept-best", "--only", "fig_trend"])
    fp = df().figure_paths(w12)
    from figure_kit.spec import read_json, spec_rows

    rows = spec_rows(read_json(fp["spec"], what="规格 "))
    assert "fig_trend" in df().select_targets(fp, rows, [], mode="image_model")
    assert "fig_trend" not in df().select_targets(fp, rows, [], mode="image_model", accepted_counts=True)   # W12-b
    assert "fig_trend" not in df().select_targets(fp, rows, [], placeholder_counts=True)   # 占位图不覆盖它
    run_script(GATE, ["--dry-run"])                                   # ship_with_issues：--go 的目标里没有它
    assert "### fig_trend" not in fp["taskbook"].read_text("utf-8")


# ——————————————————————————— 4. 闸 ———————————————————————————

@pytest.fixture
def shipped(w12, c2_codex, tmp_path):
    """fig_ablation 自检过、同步；fig_trend / fig_flow 自检没过 → 按 ship_with_issues 接受。"""
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path), IMAGE_FAIL="fig_trend,fig_flow")
    run_script(GATE, ["--go"])
    ship(w12)
    code, res = run_script(GATE, ["--accept-best"])
    assert (code, rules(res)) == (0, []), res
    return w12


@pytest.mark.parametrize("target,code_want", [("review", 1), ("submission", 2)])
def test_style_gate_records_known_issues_as_gaps(shipped, target, code_want):
    code, res = run_script("check_figure_style", ["--target", target])
    assert code == code_want, res
    known = [f for f in res["findings"] if f["rule"] == "figure_known_issues"]
    assert sorted(f["extra"]["figure"] for f in known) == ["fig_flow", "fig_trend"]
    assert all(f["severity"] == "gap" for f in known)
    gaps = {g["gap_id"] for g in res["gaps"]}
    assert {"figure_known_issues:fig_flow", "figure_known_issues:fig_trend"} <= gaps
    assert "figure_known_issues:fig_ablation" not in gaps
    assert sorted(r for r in rules(res) if r != "figure_known_issues") == ["figure_image_model"] * 3


def test_style_gate_blocks_accepted_figures_under_strict(shipped):
    set_paper(shipped, figure_ship_policy="strict")
    code, res = run_script("check_figure_style", ["--target", "review"])
    assert code == 2
    known = [f for f in res["findings"] if f["rule"] == "figure_known_issues"]
    assert len(known) == 2 and all(f["severity"] == "block" for f in known)


def test_review_check_turns_needs_fix_of_accepted_figures_into_gaps(shipped):
    for n in THREE:
        write_review(shipped, n, block=[f"{n} 的数值不对"])
    code, res = run_script("review_figures", ["--check", "--target", "review"])
    assert code == 2, res                                             # fig_ablation 不是接受图：照旧 block
    by = {f["extra"]["figure"]: f for f in res["findings"]}
    assert by["fig_ablation"]["rule"] == "figure_review_needs_fix" and by["fig_ablation"]["severity"] == "block"
    for n in ("fig_trend", "fig_flow"):
        assert by[n]["rule"] == f"figure_known_issues:{n}" and by[n]["severity"] == "gap", by[n]
    assert {f"figure_known_issues:{n}" for n in ("fig_trend", "fig_flow")} <= {g["gap_id"] for g in res["gaps"]}

    set_paper(shipped, figure_ship_policy="strict")                   # strict：不变
    code, res = run_script("review_figures", ["--check", "--target", "review"])
    assert rules(res) == ["figure_review_needs_fix"] * 3


def test_review_is_still_required_for_accepted_figures(shipped):
    code, res = run_script("review_figures", ["--check", "--target", "review"])
    assert sorted(rules(res)) == sorted(f"figure_review_missing:{n}" for n in THREE)


def test_docs_register_w12():
    from core import paths

    skill = (paths.HARNESS_ROOT / "skills" / "图表生产" / "SKILL.md").read_text("utf-8")
    for needle in ("figure_ship_policy", "--accept-best", "--accept-attempt", "--import-attempts", "figures/attempts",
                   "accepted_with_issues.json", "figure_known_issues", "ship_policy_strict"):
        assert needle in skill, needle
    asm = (paths.HARNESS_ROOT / "skills" / "拼装编译" / "SKILL.md").read_text("utf-8")
    assert "build_figure_issue_report" in asm and "图问题清单.md" in asm
    mvp = (paths.HARNESS_ROOT / "docs/superpowers/plans/2026-09-22-SCI写作Harness-MVP.md").read_text("utf-8")
    for rule in ("figure_known_issues", "ship_policy_strict", "accept_attempt_invalid", "attempt_import_invalid",
                 "accept_best_no_attempt", "invalid_figure_ship_policy"):
        assert rule in mvp, rule
    plan = (paths.HARNESS_ROOT / "docs/superpowers/plans/2026-09-29-W12-带问题出件与图问题清单.md").read_text("utf-8")
    assert "## §W12 实施记录" in plan
    head = (paths.HARNESS_ROOT / "lib/scripts/draw_figures.py").read_text("utf-8").split('"""', 2)[1]
    assert "W12" in head and "ship_policy_strict" in head and "--accept-best" in head
