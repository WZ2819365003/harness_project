"""W9-3 · 分批画图与 `--only`（计划 `2026-09-26-图表样式升级与扩图.md` §十一 W9-3；先红后绿）。

- `--only a,b,c`：只画这几张（与「缺产物 + `--redraw`」取交集）；`--taskbook` / `--dry-run` 同样只出这几张的任务书。
- `--batch N`（缺省 3）：`--go` 把目标按顺序切成连续的批，每批一次 Codex 调用，各有自己的任务书子集、工作区准备、
  复现与同步——**失败只丢这一批**（下一批从已同步的脚本重新起步），闸结果汇总全部批次；
  重画计数照旧按图、按调用记（每张 `--redraw` 图随它所在那一批的调用计 1 次），`台账/codex_calls.jsonl` 每次调用一行。

假 Codex 的画图模拟（`FAKE_CODEX_DRAW_CMD`）：在 `-C` 工作区里把本批目标并进 `src/drawn.json`、写出图脚本并跑一遍，
像真 Codex 那样按 `LINT-SUMMARY` 写 `SELFCHECK` 行——所以「这一批画了什么」只取决于任务书给它的目标。
"""
from __future__ import annotations

import importlib
import json
import re
import sys
from pathlib import Path

import pytest

from conftest import C2_SCRIPT
from d2_helpers import rules, run_script

GATE = "draw_figures"
LIB = Path(__file__).resolve().parents[1]
MAIN = 'if __name__ == "__main__":'
TEMPLATE_MAIN = '''if __name__ == "__main__":
    for name in json.loads((ROOT / "src" / "drawn.json").read_text(encoding="utf-8")):
        row = ROWS[name]
        (fig_ablation if row["kind"] == "bar" else fig_trend)(row)
'''
SIM = r'''"""W9-3 测试：模拟 Codex 画一批图（本批目标来自假 Codex 的 FAKE_CODEX_TARGETS）。"""
import importlib, json, os, sys
from pathlib import Path

lib, template = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(lib))
df = importlib.import_module("scripts.draw_figures")
ws = Path.cwd()
(ws / "src").mkdir(exist_ok=True)
p = ws / "src" / "drawn.json"
drawn = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else []
for t in os.environ.get("FAKE_CODEX_TARGETS", "").split(","):
    if t and t not in drawn:
        drawn.append(t)
p.write_text(json.dumps(drawn), encoding="utf-8")
(ws / "src" / "make_figures.py").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")
proc = df.run_script(ws)
sys.stdout.write(proc.stdout)
sys.stderr.write(proc.stderr)
sys.exit(proc.returncode)
'''
FIVE = ["fig_ablation", "fig_trend", "fig_ablation_b", "fig_trend_b", "fig_ablation_c"]


def _df():
    return importlib.import_module("scripts.draw_figures")


def five_figures(root: Path) -> None:
    """规格扩成 5 张：fig_ablation、fig_trend、fig_ablation_b、fig_trend_b、fig_ablation_c（行内容同原两张，只换名）。"""
    p = root / "figures" / "figure_spec.json"
    doc = json.loads(p.read_text("utf-8"))
    base = {r["name"]: r for r in doc["figures"]}
    for new, src in (("fig_ablation_b", "fig_ablation"), ("fig_trend_b", "fig_trend"), ("fig_ablation_c", "fig_ablation")):
        doc["figures"].append(dict(base[src], name=new))
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@pytest.fixture
def sim_draw(tmp_path):
    """返回 `FAKE_CODEX_DRAW_CMD`：模拟 Codex 把本批目标加进脚本并在工作区跑出产物。"""
    template = tmp_path / "template_make_figures.py"
    template.write_text(C2_SCRIPT.read_text("utf-8").split(MAIN)[0] + TEMPLATE_MAIN, encoding="utf-8")
    sim = tmp_path / "sim_codex_draw.py"
    sim.write_text(SIM, encoding="utf-8")
    return f'"{sys.executable}" "{sim}" "{LIB}" "{template}"'


def call_prompts(root: Path) -> list[str]:
    """`台账/codex_calls.jsonl` 里每次画图调用的 prompt（`台账/codex/<call_id>/prompt.txt`）。"""
    out = []
    for line in (root / "台账" / "codex_calls.jsonl").read_text("utf-8").splitlines():
        row = json.loads(line)
        if row["kind"] == "draw":
            out.append((root / "台账" / "codex" / row["call_id"] / "prompt.txt").read_text("utf-8"))
    return out


def selfcheck_targets(prompt: str) -> list[str]:
    return re.findall(r"^\s*SELFCHECK ([A-Za-z0-9_.-]+) \| viewed=yes \| findings=<n>", prompt, flags=re.M)


def manifest_names(root: Path) -> list[str]:
    p = root / "figures" / "figure_manifest.json"
    return sorted(e["name"] for e in json.loads(p.read_text("utf-8"))["figures"]) if p.is_file() else []


def out_names(root: Path) -> list[str]:
    d = root / "figures" / "out"
    return sorted({p.stem for p in d.glob("*.p*")}) if d.is_dir() else []


# ——————————————————————————— --only ———————————————————————————

def test_dry_run_only_writes_the_subset_taskbook(c2_project):
    code, res = run_script(GATE, ["--dry-run", "--only", "fig_trend"])
    assert (code, rules(res)) == (0, []), res
    text = _df().figure_paths(c2_project)["taskbook"].read_text("utf-8")
    assert "### fig_trend" in text and "### fig_ablation" not in text
    assert selfcheck_targets(text) == ["fig_trend"]


def test_taskbook_only_accepts_a_comma_list_and_prepares_the_workspace(c2_project):
    five_figures(c2_project)
    code, res = run_script(GATE, ["--taskbook", "--only", "fig_trend_b, fig_ablation"])
    assert (code, rules(res)) == (0, []), res
    fp = _df().figure_paths(c2_project)
    text = fp["taskbook"].read_text("utf-8")
    assert selfcheck_targets(text) == ["fig_ablation", "fig_trend_b"]          # 规格顺序
    for n in ("fig_trend", "fig_ablation_b", "fig_ablation_c"):
        assert f"### {n}\n" not in text
    assert fp["work_evidence"].is_dir() and fp["work_spec"].is_file()


def test_only_unknown_figure_is_refused(c2_project):
    code, res = run_script(GATE, ["--dry-run", "--only", "fig_trend,fig_nope"])
    assert code == 2 and rules(res) == ["only_unknown_figure"], res
    assert "fig_nope" in res["findings"][0]["message"]


def test_only_intersects_with_the_targets(c2_project, c2_draw):
    """已有产物的图不因 `--only` 就重画：`--only` 只收窄，重画仍要 `--redraw`。"""
    c2_draw(c2_project)
    code, res = run_script(GATE, ["--dry-run", "--only", "fig_trend"])
    assert (code, rules(res)) == (0, [])
    assert not _df().figure_paths(c2_project)["taskbook"].exists()
    code, res = run_script(GATE, ["--dry-run", "--only", "fig_trend", "--redraw", "fig_trend", "--redraw", "fig_ablation"])
    assert (code, rules(res)) == (0, [])
    assert selfcheck_targets(_df().figure_paths(c2_project)["taskbook"].read_text("utf-8")) == ["fig_trend"]


def test_go_only_hands_codex_the_subset_and_charges_only_it(c2_project, c2_codex, c2_draw):
    c2_draw(c2_project)
    code, res = run_script(GATE, ["--go", "--only", "fig_trend", "--redraw", "fig_trend", "--redraw", "fig_ablation"])
    assert (code, rules(res)) == (0, []), res
    (prompt,) = call_prompts(c2_project)
    assert selfcheck_targets(prompt) == ["fig_trend"] and "### fig_ablation\n" not in prompt
    counts = json.loads((c2_project / "figures" / "redraw_count.json").read_text("utf-8"))["figures"]
    assert counts == {"fig_trend": counts["fig_trend"]} and counts["fig_trend"]["count"] == 1   # fig_ablation 不在 --only 里：不画、不计
    rec = json.loads(_df().figure_paths(c2_project)["draw_record"].read_text("utf-8"))
    assert rec["targets"] == ["fig_trend"] and [b["targets"] for b in rec["batches"]] == [["fig_trend"]]


# ——————————————————————————— --batch ———————————————————————————

def test_plan_batches():
    df = _df()
    assert df.DEFAULT_BATCH == 3
    assert df.plan_batches(FIVE, 2) == [FIVE[0:2], FIVE[2:4], FIVE[4:5]]
    assert df.plan_batches(FIVE, 3) == [FIVE[0:3], FIVE[3:5]]
    assert df.plan_batches(FIVE, 10) == [FIVE]
    assert df.plan_batches([], 3) == []
    with pytest.raises(ValueError):
        df.plan_batches(FIVE, 0)


def test_batch_must_be_positive(c2_project):
    with pytest.raises(SystemExit):
        run_script(GATE, ["--go", "--batch", "0"])


def test_go_batches_one_codex_call_per_batch(c2_project, c2_codex, sim_draw, tmp_path):
    five_figures(c2_project)
    counter = tmp_path / "counter"
    c2_codex("pass", DRAW_CMD=sim_draw, COUNTER=str(counter))
    code, res = run_script(GATE, ["--go", "--batch", "2"] + sum((["--redraw", n] for n in FIVE), []))
    assert (code, rules(res)) == (0, []), res
    assert int(counter.read_text()) == 3                                            # ceil(5 / 2)
    prompts = call_prompts(c2_project)
    subsets = [selfcheck_targets(p) for p in prompts]
    assert subsets == [FIVE[0:2], FIVE[2:4], FIVE[4:5]]                             # 按规格顺序、互不相交、合起来是全部
    for p, sub in zip(prompts, subsets):
        others = [n for n in FIVE if n not in sub]
        assert all(f"### {n}\n" in p for n in sub) and not any(f"### {n}\n" in p for n in others)
    assert manifest_names(c2_project) == sorted(FIVE) and out_names(c2_project) == sorted(FIVE)
    counts = json.loads((c2_project / "figures" / "redraw_count.json").read_text("utf-8"))["figures"]
    assert {n: v["count"] for n, v in counts.items()} == {n: 1 for n in FIVE}      # 每张图随它那一批计 1 次
    rec = json.loads(_df().figure_paths(c2_project)["draw_record"].read_text("utf-8"))
    assert [b["targets"] for b in rec["batches"]] == subsets
    assert [b["batch"] for b in rec["batches"]] == [1, 2, 3] and all(b["of"] == 3 for b in rec["batches"])
    assert all(b["call"]["outcome"] == "ok" for b in rec["batches"])
    assert rec["synced"] == sorted(FIVE) and rec["batch_size"] == 2


def test_default_batch_is_three(c2_project, c2_codex, sim_draw, tmp_path):
    five_figures(c2_project)
    counter = tmp_path / "counter"
    c2_codex("pass", DRAW_CMD=sim_draw, COUNTER=str(counter))
    code, res = run_script(GATE, ["--go"])
    assert (code, rules(res)) == (0, []), res
    assert int(counter.read_text()) == 2
    assert [selfcheck_targets(p) for p in call_prompts(c2_project)] == [FIVE[0:3], FIVE[3:5]]


def test_a_failed_batch_loses_only_itself(c2_project, c2_codex, sim_draw):
    """第 2 批的 Codex 调用失败：第 1、3 批照常同步，第 2 批的图一张都不同步；闸结果汇总（block → 2）。"""
    five_figures(c2_project)
    c2_codex("pass", DRAW_CMD=sim_draw, DRAW_FAIL_TARGET="fig_trend_b")
    code, res = run_script(GATE, ["--go", "--batch", "2"])
    assert code == 2 and rules(res) == ["draw_call_failed"], res
    f = res["findings"][0]
    assert f["extra"]["batch"] == 2 and f["extra"]["figures"] == ["fig_ablation_b", "fig_trend_b"]
    assert "第 2/3 批" in f["message"]
    assert manifest_names(c2_project) == sorted(["fig_ablation", "fig_trend", "fig_ablation_c"])
    assert out_names(c2_project) == sorted(["fig_ablation", "fig_trend", "fig_ablation_c"])
    rec = json.loads(_df().figure_paths(c2_project)["draw_record"].read_text("utf-8"))
    assert [b["synced"] for b in rec["batches"]] == [["fig_ablation", "fig_trend"], [],
                                                     ["fig_ablation", "fig_ablation_c", "fig_trend"]]


def test_a_batch_without_selfcheck_is_dropped_and_the_next_starts_from_the_synced_script(c2_project, c2_codex, sim_draw):
    """第 2 批 Codex 画了但没写 fig_trend_b 的自检行：整批不同步；第 3 批从已同步的脚本起步（第 2 批的改动丢掉），
    所以第 2 批的图不会被第 3 批「顺带」同步进来（没有自检就进不了 figures/）。"""
    five_figures(c2_project)
    c2_codex("pass", DRAW_CMD=sim_draw, SELFCHECK_OMIT="fig_trend_b")
    code, res = run_script(GATE, ["--go", "--batch", "2"])
    assert code == 2 and rules(res) == ["draw_selfcheck_missing"], res
    assert "fig_trend_b" in res["findings"][0]["message"] and res["findings"][0]["extra"]["batch"] == 2
    assert manifest_names(c2_project) == sorted(["fig_ablation", "fig_trend", "fig_ablation_c"])
    fp = _df().figure_paths(c2_project)
    assert json.loads((fp["src"] / "drawn.json").read_text("utf-8")) == ["fig_ablation", "fig_trend", "fig_ablation_c"]
    rec = json.loads(fp["draw_record"].read_text("utf-8"))
    assert [b["workspace_reset"] for b in rec["batches"]] == [False, False, True]


def test_budget_exhausted_mid_run_stops_and_keeps_the_synced_batches(c2_project, c2_codex, sim_draw, tmp_path):
    """第 2 批起预算用完：第 1 批已同步，其余记 gap（不起进程、不计重画）。"""
    five_figures(c2_project)
    (c2_project / "config" / "paper.json").write_text(json.dumps(
        {**json.loads((c2_project / "config" / "paper.json").read_text("utf-8")),
         "codex_budget": {"max_calls": 1, "max_tokens": None}}, ensure_ascii=False), encoding="utf-8")
    c2_codex("pass", DRAW_CMD=sim_draw)
    code, res = run_script(GATE, ["--go", "--batch", "2"] + sum((["--redraw", n] for n in FIVE), []))
    assert code == 1 and rules(res) == ["review_budget_exhausted"], res
    assert res["findings"][0]["extra"]["figures"] == FIVE[2:]
    assert manifest_names(c2_project) == sorted(FIVE[0:2])
    counts = json.loads((c2_project / "figures" / "redraw_count.json").read_text("utf-8"))["figures"]
    assert sorted(counts) == sorted(FIVE[0:2])
