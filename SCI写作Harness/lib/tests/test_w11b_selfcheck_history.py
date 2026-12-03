"""W11-b · 图像模型重画的任务书要带上一次的 Codex 自检问题（计划 `2026-09-28-W11-图像模型出图模式.md` §W11-b；先红后绿）。

真实项目首轮（image_model）10 张图 8 张因 Codex 自己的 `SELFCHECK` 行报不符没同步（`fig_framework … edges=18/19 | ref→p0 重复连线`、
`fig_clip_chain … values=bad | 缺少 exp(−c) 标签…`）。这些只记在 `figures/work/draw_record.json`（每次 `--go` 整份重写、工作区按批
重置），下一次 `--go` 用同一份提示词重画，不记得上次为什么失败。现在：

1. 每批之后把逐图的尝试结果**追加**进 `figures/selfcheck_history.json`（`{图名: [{when, call_id, prompt_sha256, synced, fields{viewed,
   text_verbatim, edges, values}, note, problems[]…}, …]}`，项目锁，schema `selfcheck_history.schema.json`）；
2. image_model 任务书里，**最近一条**是 `synced: false` 的目标图带「#### 上一次生成未通过（Codex 自检）——本次必须避免」段（字段与
   说明原文 + 提示词其余部分不变的要求）；交给 image_gen 的提示词末尾追加一段 `PREVIOUS ATTEMPT FAILED ON: …`（未过的字段名 +
   说明原文加引号）——提示词 sha 随之变，记下来；
3. 没同步的图没有当前产物，下一次 `--go` 不用 `--redraw` 就重画；每次尝试计入该图的**图像尝试预算**（缺省 4，
   `config/paper.json.image_attempt_budget`，数历史条目），用尽 → block `image_attempts_exhausted:<图名>`（附历史摘要），不起调用；
   额度失败不算尝试；脚本模式的重画计数不参与；
4. 脚本模式一字不变。
"""
from __future__ import annotations

import hashlib
import json

import pytest

from d2_helpers import rules, run_script
from test_schemas import SCHEMA_FILES, check, refute
from test_w9_3_batching import sim_draw  # noqa: F401  （脚本模式 --go 的模拟 Codex 夹具）
from w11_helpers import THREE, df, draw_prompts, entry, image_project, sim_cmd

GATE = "draw_figures"
HEADING = "#### 上一次生成未通过（Codex 自检）——本次必须避免"
PARA = "PREVIOUS ATTEMPT FAILED ON:"
NOTE = "缺少 exp(−c) 标签，曲线及参考线位置不符。"
FLOW_NOTE = "ref→p0 重复连线，未通过。"


@pytest.fixture
def w11b(c2_project, c2_codex, tmp_path):
    image_project(c2_project)
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path))
    return c2_project


def sha(p) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def history(root) -> dict | None:
    p = root / "figures" / "selfcheck_history.json"
    return json.loads(p.read_text("utf-8")) if p.is_file() else None


def draw_call_ids(root) -> list[str]:
    p = root / "台账" / "codex_calls.jsonl"
    if not p.is_file():
        return []
    return [r["call_id"] for r in map(json.loads, p.read_text("utf-8").splitlines()) if r["kind"] == "draw"]


def draw_record(root) -> dict:
    return json.loads(df().figure_paths(root)["draw_record"].read_text("utf-8"))


def set_paper(root, **kw) -> None:
    p = root / "config" / "paper.json"
    doc = json.loads(p.read_text("utf-8"))
    for k, v in kw.items():
        if v is None:
            doc.pop(k, None)
        else:
            doc[k] = v
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def failing(c2_codex, tmp_path, figs, note=NOTE, mode="pass") -> None:
    c2_codex(mode, DRAW_CMD=sim_cmd(tmp_path), IMAGE_FAIL=",".join(figs), IMAGE_NOTE=note)


def block(text: str, name: str) -> str:
    """任务书里 `### <图名>` 那一段（到下一张图的 `### fig_` / 「自检」节为止；提示词里本身有 `### Series …` 小标题）。"""
    body = text.split(f"### {name}\n", 1)[1]
    for stop in ("\n### fig_", "\n## 自检（", "\n（规格里其余的图"):
        body = body.split(stop, 1)[0]
    return body


def taskbook(root) -> str:
    return df().figure_paths(root)["taskbook"].read_text("utf-8")


# ——————————————————————————— 1. 历史文件 ———————————————————————————

def test_history_records_every_attempt_outside_the_workspace(w11b, c2_codex, tmp_path):
    failing(c2_codex, tmp_path, ["fig_trend", "fig_flow"])
    code, res = run_script(GATE, ["--go", "--batch", "2"])              # 批 1：fig_ablation, fig_trend；批 2：fig_flow
    assert code == 2 and rules(res) == ["image_selfcheck_failed"] * 2, res
    h = history(w11b)
    assert h is not None and sorted(h) == THREE
    check("selfcheck_history.schema.json", h)
    ids = draw_call_ids(w11b)
    rec = draw_record(w11b)
    assert len(ids) == 2 and [b["targets"] for b in rec["batches"]] == [["fig_ablation", "fig_trend"], ["fig_flow"]]

    (tr,) = h["fig_trend"]
    assert tr["synced"] is False
    assert tr["fields"] == {"viewed": "yes", "text_verbatim": "no", "edges": "n/a", "values": "bad"}
    assert tr["note"] == NOTE
    assert tr["call_id"] == ids[0]
    assert tr["prompt_sha256"] == rec["batches"][0]["prompt_sha256"]["fig_trend"]
    assert tr["problems"] and any("values=bad" in p for p in tr["problems"])
    assert tr["when"]

    (fl,) = h["fig_flow"]
    assert fl["synced"] is False and fl["call_id"] == ids[1]
    assert fl["fields"] == {"viewed": "yes", "text_verbatim": "no", "edges": "1/2", "values": "n/a"}
    assert any("edges=1/2" in p for p in fl["problems"])

    (ab,) = h["fig_ablation"]
    assert ab["synced"] is True and ab["problems"] == [] and ab["call_id"] == ids[0]
    assert ab["fields"]["values"] == "ok" and ab["note"] == "看了 out/fig_ablation.png（fake）"


def test_history_is_append_only_across_runs(w11b, c2_codex, tmp_path):
    failing(c2_codex, tmp_path, ["fig_trend"])
    run_script(GATE, ["--go"])
    h1 = history(w11b)
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path), IMAGE_FAIL=None, IMAGE_NOTE=None)
    code, res = run_script(GATE, ["--go"])
    assert (code, rules(res)) == (0, []), res
    h2 = history(w11b)
    check("selfcheck_history.schema.json", h2)
    assert h2["fig_ablation"] == h1["fig_ablation"] and h2["fig_flow"] == h1["fig_flow"]   # 没画的图不动
    assert h2["fig_trend"][:1] == h1["fig_trend"] and len(h2["fig_trend"]) == 2            # 只追加
    assert h2["fig_trend"][1]["synced"] is True
    assert h2["fig_trend"][1]["call_id"] == draw_call_ids(w11b)[-1] != h1["fig_trend"][0]["call_id"]


def test_schema_rejects_bad_histories(w11b, c2_codex, tmp_path):
    assert "selfcheck_history.schema.json" in SCHEMA_FILES
    failing(c2_codex, tmp_path, ["fig_trend"])
    run_script(GATE, ["--go"])
    good = history(w11b)
    check("selfcheck_history.schema.json", good)
    for mutate in (
        lambda d: d["fig_trend"][0].pop("fields"),
        lambda d: d["fig_trend"][0].update(synced="no"),
        lambda d: d["fig_trend"][0].update(prompt_sha256="abc"),
        lambda d: d["fig_trend"][0]["fields"].update(colour="red"),
        lambda d: d["fig_trend"][0].update(problems="values=bad"),
        lambda d: d.update({"Figure 1": []}),
    ):
        bad = json.loads(json.dumps(good))
        mutate(bad)
        refute("selfcheck_history.schema.json", bad)


# ——————————————————————————— 2. 任务书段与提示词段 ———————————————————————————

def test_taskbook_section_and_prompt_paragraph_only_for_latest_unsynced(w11b, c2_codex, tmp_path):
    failing(c2_codex, tmp_path, ["fig_trend", "fig_flow"])
    run_script(GATE, ["--go"])
    fp = df().figure_paths(w11b)
    df().rmtree_force(fp["work"])                                       # 工作区整个没了：历史在 figures/ 下，照样在
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path), IMAGE_FAIL=None, IMAGE_NOTE=None)
    code, res = run_script(GATE, ["--taskbook", "--redraw", "fig_ablation"])
    assert (code, rules(res)) == (0, []), res
    text = taskbook(w11b)
    assert df().RETRY_HEADING == HEADING
    for n, field, note in (("fig_trend", "values=bad", NOTE), ("fig_flow", "edges=1/2", NOTE)):
        b = block(text, n)
        assert HEADING in b and PARA in b, n
        sec = b.split(HEADING, 1)[1]
        assert "text_verbatim=no" in sec and field in sec and f"「{note}」" in sec, n
        assert df().RETRY_KEEP in sec, n                                   # 提示词其余部分不变
        prompt = (fp["work_prompts"] / f"{n}.md").read_text("utf-8")
        para = prompt.split(PARA, 1)[1]
        assert f'"{note}"' in para and "text_verbatim" in para, n
        assert ("values" if n == "fig_trend" else "edges") in para, n
    ab = block(text, "fig_ablation")
    assert HEADING not in ab and PARA not in ab                           # 最近一条已同步：不带
    assert PARA not in (fp["work_prompts"] / "fig_ablation.md").read_text("utf-8")
    rules_part = text.split("## 要画的图", 1)[0]
    assert "上一次生成未通过" in rules_part and "fig_flow" in rules_part and "fig_trend" in rules_part   # 固定规则点名


def test_latest_entry_decides(w11b):
    """最近一条是 synced 的图不带段，哪怕更早有过失败；最近一条没同步的才带。"""
    def e(synced, note, call):
        return {"when": "2026-09-28T20:01:23", "call_id": call, "prompt_sha256": "0" * 64, "synced": synced,
                "fields": {"viewed": "yes", "text_verbatim": "yes" if synced else "no", "edges": "n/a",
                           "values": "ok" if synced else "bad"},
                "note": note, "problems": [] if synced else ["values=bad（Codex 自报图里的数值与数据表不符）"]}

    hist = {"fig_trend": [e(False, "old failure", "c1"), e(True, "", "c2")],
            "fig_ablation": [e(True, "", "c1"), e(False, "条形长度与标值不符", "c3")]}
    check("selfcheck_history.schema.json", hist)
    (w11b / "figures" / "selfcheck_history.json").write_text(json.dumps(hist, ensure_ascii=False), encoding="utf-8")
    code, res = run_script(GATE, ["--dry-run"])
    assert (code, rules(res)) == (0, []), res
    text = taskbook(w11b)
    assert HEADING not in block(text, "fig_trend") and "old failure" not in text
    assert HEADING not in block(text, "fig_flow")
    ab = block(text, "fig_ablation")
    assert HEADING in ab and "「条形长度与标值不符」" in ab and "`c3`" in ab
    assert '"条形长度与标值不符"' in ab.split(PARA, 1)[1]


def test_retry_prompt_changes_the_sha_and_is_recorded(w11b, c2_codex, tmp_path):
    failing(c2_codex, tmp_path, ["fig_trend"])
    run_script(GATE, ["--go"])
    first = history(w11b)["fig_trend"][0]["prompt_sha256"]
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path), IMAGE_FAIL=None, IMAGE_NOTE=None)
    code, res = run_script(GATE, ["--go"])
    assert (code, rules(res)) == (0, []), res
    e = history(w11b)["fig_trend"][1]
    assert e["synced"] is True and e["prompt_sha256"] != first
    assert e["base_prompt_sha256"] == first                              # 提示词正文与上次相同，只多一段
    stored = w11b / "figures" / "src" / "image_prompts" / "fig_trend.md"
    text = stored.read_text("utf-8")
    assert PARA in text and f'"{NOTE}"' in text
    assert hashlib.sha256((text.split("\n\n" + PARA, 1)[0] + "\n").encode("utf-8")).hexdigest() == first
    assert sha(stored) == e["prompt_sha256"] == entry(w11b, "fig_trend")["image_model"]["prompt_sha256"]
    rec = draw_record(w11b)
    assert rec["batches"][0]["prompt_sha256"]["fig_trend"] == e["prompt_sha256"]
    assert rec["batches"][0]["retry_of"] == {"fig_trend": history(w11b)["fig_trend"][0]["call_id"]}
    sent = draw_prompts(w11b)[-1]
    assert HEADING in sent and PARA in sent


# ——————————————————————————— 3. 自动重画与图像尝试预算 ———————————————————————————

def test_unsynced_figures_are_retried_without_redraw_until_the_budget(w11b, c2_codex, tmp_path):
    set_paper(w11b, image_attempt_budget=2)
    failing(c2_codex, tmp_path, ["fig_trend"])
    run_script(GATE, ["--go"])                                           # 第 1 次（三张都画，fig_trend 没过）
    code, res = run_script(GATE, ["--go"])                               # 第 2 次：不用 --redraw
    assert code == 2 and rules(res) == ["image_selfcheck_failed"], res
    prompts = draw_prompts(w11b)
    assert len(prompts) == 2 and "### fig_trend" in prompts[1] and "### fig_ablation" not in prompts[1]
    assert HEADING in prompts[1]
    code, res = run_script(GATE, ["--go"])                               # 第 3 次：预算 2 用完
    assert code == 2 and rules(res) == ["image_attempts_exhausted:fig_trend"], res
    f = res["findings"][0]
    assert f["severity"] == "block" and f["extra"]["figure"] == "fig_trend"
    assert "2/2" in f["message"] and NOTE in f["message"]
    for cid in draw_call_ids(w11b):
        assert cid in f["message"]
    assert len(f["extra"]["history"]) == 2
    assert len(draw_prompts(w11b)) == 2                                   # 没起调用
    assert len(history(w11b)["fig_trend"]) == 2
    assert not (w11b / "figures" / "redraw_count.json").exists()         # 不用脚本模式的重画计数


def test_every_attempt_counts_including_synced_ones(w11b):
    set_paper(w11b, image_attempt_budget=1)
    code, res = run_script(GATE, ["--go"])
    assert (code, rules(res)) == (0, []), res
    code, res = run_script(GATE, ["--go", "--redraw", "fig_trend"])
    assert code == 2 and rules(res) == ["image_attempts_exhausted:fig_trend"], res
    assert len(draw_prompts(w11b)) == 1
    assert not (w11b / "figures" / "redraw_count.json").exists()          # 被拦下：不计重画


def test_exhausted_figures_do_not_stop_the_others(w11b, c2_codex, tmp_path):
    set_paper(w11b, image_attempt_budget=2)
    failing(c2_codex, tmp_path, ["fig_trend"])
    run_script(GATE, ["--go"])                                           # 第 1 次：fig_trend 没过
    run_script(GATE, ["--go"])                                           # 第 2 次：又没过（2/2）
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path), IMAGE_FAIL=None, IMAGE_NOTE=None)
    code, res = run_script(GATE, ["--go", "--redraw", "fig_ablation"])
    assert code == 2 and rules(res) == ["image_attempts_exhausted:fig_trend"], res
    prompts = draw_prompts(w11b)
    assert len(prompts) == 3 and "### fig_ablation" in prompts[2] and "### fig_trend" not in prompts[2]
    assert [e["synced"] for e in history(w11b)["fig_ablation"]] == [True, True]
    assert len(history(w11b)["fig_trend"]) == 2


def test_attempt_budget_default_and_validation(w11b):
    from figure_kit import image_model as IM

    assert IM.DEFAULT_IMAGE_ATTEMPT_BUDGET == 4 and IM.image_attempt_budget(w11b) == 4
    set_paper(w11b, image_attempt_budget=7)
    assert IM.image_attempt_budget(w11b) == 7
    for bad in (0, -1, "4", True, 2.5):
        set_paper(w11b, image_attempt_budget=bad)
        with pytest.raises(ValueError, match="image_attempt_budget"):
            IM.image_attempt_budget(w11b)
        code, res = run_script(GATE, ["--dry-run"])
        assert code == 2 and res["execution_status"] == "error", (bad, res)
        assert "image_attempt_budget" in res["findings"][0]["message"]


def test_quota_failures_are_not_attempts(w11b, c2_codex, tmp_path):
    set_paper(w11b, image_attempt_budget=1)
    c2_codex("quota", DRAW_CMD=sim_cmd(tmp_path))
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["draw_call_failed"], res
    assert not any((history(w11b) or {}).values())
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path))
    code, res = run_script(GATE, ["--go"])
    assert (code, rules(res)) == (0, []), res
    assert {n: [e["synced"] for e in v] for n, v in history(w11b).items()} == {n: [True] for n in THREE}


def test_a_failed_call_is_an_attempt_for_every_figure_of_the_batch(w11b, c2_codex, tmp_path):
    c2_codex("rc2", DRAW_CMD=sim_cmd(tmp_path))
    code, res = run_script(GATE, ["--go"])
    assert code == 2 and rules(res) == ["draw_call_failed"], res
    h = history(w11b)
    check("selfcheck_history.schema.json", h)
    for n in THREE:
        (e,) = h[n]
        assert e["synced"] is False and set(e["fields"].values()) == {None}
        assert any("draw_call_failed" in p for p in e["problems"]), e
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path))
    run_script(GATE, ["--dry-run"])
    for n in THREE:
        b = block(taskbook(w11b), n)
        assert HEADING in b and "draw_call_failed" in b.split(HEADING, 1)[1], n


# ——————————————————————————— 4. 旧记录导入（W11-b 之前的首轮） ———————————————————————————

def test_a_pre_w11b_draw_record_is_imported(w11b, c2_codex, tmp_path):
    failing(c2_codex, tmp_path, ["fig_trend", "fig_flow"], note=FLOW_NOTE)
    run_script(GATE, ["--go", "--batch", "2"])
    (w11b / "figures" / "selfcheck_history.json").unlink()               # 模拟 W11-b 之前：只有 draw_record.json
    rec = draw_record(w11b)
    ids = [b["call"]["result_path"].split("/")[-3] for b in rec["batches"]]
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path), IMAGE_FAIL=None, IMAGE_NOTE=None)
    code, res = run_script(GATE, ["--dry-run"])
    assert (code, rules(res)) == (0, []), res
    assert history(w11b) is None                                          # --dry-run 不写历史
    text = taskbook(w11b)
    for n in ("fig_trend", "fig_flow"):
        assert HEADING in block(text, n) and f"「{FLOW_NOTE}」" in block(text, n), n
    code, res = run_script(GATE, ["--go"])
    assert (code, rules(res)) == (0, []), res
    h = history(w11b)
    check("selfcheck_history.schema.json", h)
    assert [e["call_id"] for e in h["fig_ablation"]] == [ids[0]]
    assert [(e["call_id"], e["synced"]) for e in h["fig_trend"]][0] == (ids[0], False)
    assert [(e["call_id"], e["synced"]) for e in h["fig_flow"]][0] == (ids[1], False)
    assert h["fig_flow"][0]["fields"]["edges"] == "1/2" and h["fig_flow"][0]["note"] == FLOW_NOTE
    assert h["fig_flow"][0]["source"] == "draw_record" and h["fig_flow"][1]["source"] == "draw"
    assert [e["synced"] for e in h["fig_trend"]] == [False, True]
    run_script(GATE, ["--go", "--redraw", "fig_ablation"])                 # 再导入一次也不重复
    h2 = history(w11b)
    assert len(h2["fig_trend"]) == 2 and len(h2["fig_flow"]) == 2 and len(h2["fig_ablation"]) == 2


# ——————————————————————————— 5. 脚本模式不变 ———————————————————————————

def test_script_mode_ignores_the_history(c2_project, c2_codex, sim_draw):  # noqa: F811
    code, res = run_script(GATE, ["--dry-run"])
    assert (code, rules(res)) == (0, []), res
    before = taskbook(c2_project)
    hist = {"fig_trend": [{"when": "2026-09-28T20:01:23", "call_id": "c1", "prompt_sha256": "0" * 64, "synced": False,
                           "fields": {"viewed": "yes", "text_verbatim": "no", "edges": "n/a", "values": "bad"},
                           "note": NOTE, "problems": ["values=bad"]}]}
    p = c2_project / "figures" / "selfcheck_history.json"
    p.write_text(json.dumps(hist, ensure_ascii=False), encoding="utf-8")
    raw = p.read_bytes()
    run_script(GATE, ["--dry-run"])
    assert taskbook(c2_project) == before
    assert HEADING not in before and PARA not in before
    c2_codex("pass", DRAW_CMD=sim_draw)
    code, res = run_script(GATE, ["--go"])
    assert (code, rules(res)) == (0, []), res
    assert p.read_bytes() == raw                                          # 脚本模式不读不写


def test_script_mode_go_writes_no_history(c2_project, c2_codex, sim_draw):  # noqa: F811
    c2_codex("pass", DRAW_CMD=sim_draw)
    code, res = run_script(GATE, ["--go"])
    assert (code, rules(res)) == (0, []), res
    assert history(c2_project) is None


# ——————————————————————————— 6. 文档 ———————————————————————————

def test_docs_register_w11b():
    from core import paths

    skill = (paths.HARNESS_ROOT / "skills" / "图表生产" / "SKILL.md").read_text("utf-8")
    sec = skill.split("## 图像模型模式", 1)[1].split("\n## ", 1)[0]
    for needle in ("selfcheck_history.json", "image_attempt_budget", "image_attempts_exhausted", "PREVIOUS ATTEMPT FAILED ON",
                   "上一次生成未通过"):
        assert needle in sec, needle
    plan = (paths.HARNESS_ROOT / "docs" / "superpowers" / "plans" / "2026-09-28-W11-图像模型出图模式.md").read_text("utf-8")
    assert "## §W11-b" in plan
    for rel in ("docs/superpowers/plans/2026-09-22-SCI写作Harness-MVP.md", "skills/图表生产/references/风格契约摘要.md"):
        assert "image_attempts_exhausted" in (paths.HARNESS_ROOT / rel).read_text("utf-8"), rel
