"""W8-A · 图数下限（用户 2026-09-27：「这个 harness 写 SCI 的时候要添加 8–10 个图的下限」）。

S3 规格闸 `check_figure_spec` 按期刊画像 `figure_count_min` / `figure_count_target`（缺省 8 / 10）数规格行（全部
`kind`）：

- 行数 < 下限 → `figure_count_below_min`（gap：review 1 / submission 2；同时出 `Gap` 条目，进缺口台账与缺口清单）；
- 下限 ≤ 行数 < 目标 → `figure_count_below_target`（warn）；
- 行数 ≥ 目标 → 不报。

自定义画像走 `paths.journals_dir` 的 monkeypatch（与 `test_2d_limits` 同一做法）：真实加载路径照走，只换目录。
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from core import paths
from d2_helpers import rules, run_script

GATE = "check_figure_spec"
MIN_RULE = "figure_count_below_min"
TARGET_RULE = "figure_count_below_target"
REAL_PROFILE = paths.HARNESS_ROOT / "assets" / "journals" / "TII" / "regular_paper" / "initial.json"
#: 夹具原件（只读）：两张基图从这里取，不从 tmp 副本取——副本可能已被本文件铺过。
BASE_SPEC = Path(__file__).resolve().parent / "fixtures" / "figures" / "figures" / "figure_spec.json"

#: 一张不带占位的最小示意图（证明「全部 kind 都计数」；不需要方法事实表）。
SCHEMATIC = {
    "name": "fig_w8_flow",
    "kind": "schematic",
    "question": "合成流程里数据按什么顺序流过各步？",
    "allowed_conclusion": "示意图只说明处理顺序，不支撑任何数值结论。",
    "width": "single",
    "series": [],
    "emphasis": "处理顺序",
    "style_overrides": [],
    "schematic": {
        "panels": [],
        "nodes": [
            {"id": "input", "text": "Daily load", "role": "baseline"},
            {"id": "model", "text": "Forecast model", "role": "proposed"},
        ],
        "edges": [{"from": "input", "to": "model"}],
        "glyphs": [],
    },
    "caption_draft": "Synthetic pipeline schematic.",
}


def spec_file(root: Path) -> Path:
    return root / "figures" / "figure_spec.json"


def set_rows(root: Path, n: int, *, schematic: bool = False) -> list[str]:
    """把夹具规格（`fig_ablation` 柱 + `fig_trend` 线）铺成 `n` 行：轮流复制两张基图、改名；返回图名。"""
    p = spec_file(root)
    doc = json.loads(p.read_text(encoding="utf-8"))
    base = json.loads(BASE_SPEC.read_text(encoding="utf-8"))["figures"]
    rows = []
    if schematic and n:
        rows.append(copy.deepcopy(SCHEMATIC))
    i = 0
    while len(rows) < n:
        row = copy.deepcopy(base[i % len(base)])
        if i >= len(base):
            row["name"] = f"{row['name']}_{i}"
        rows.append(row)
        i += 1
    doc["figures"] = rows
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return [r["name"] for r in rows]


def use_profile(monkeypatch, tmp_path: Path, *, drop: tuple[str, ...] = (), **fields) -> Path:
    """在 tmp 里放一份画像（真画像去掉 `drop` 的键、覆盖 `fields`），把 `paths.journals_dir` 指过去。"""
    prof = json.loads(REAL_PROFILE.read_text(encoding="utf-8"))
    for k in drop:
        prof.pop(k, None)
    prof.update(fields)
    d = tmp_path / "journals_w8"
    f = d / "TII" / "regular_paper" / "initial.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(prof, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    monkeypatch.setattr(paths, "journals_dir", lambda: d)
    return f


def count_findings(res: dict) -> list[dict]:
    return [f for f in res["findings"] if f["rule"] in (MIN_RULE, TARGET_RULE)]


# ——————————————————————————— 画像 ———————————————————————————

def test_tii_profile_declares_the_floor():
    prof = json.loads(REAL_PROFILE.read_text(encoding="utf-8"))
    assert prof["figure_count_min"] == 8
    assert prof["figure_count_target"] == 10
    note = prof["figure_count_note"]
    assert "8" in note and "10" in note and "画像" in note


def test_policy_defaults_and_validation():
    from figure_kit.spec import figure_count_policy

    assert figure_count_policy({}) == (8, 10)
    assert figure_count_policy({"figure_count_min": 6, "figure_count_target": 6}) == (6, 6)
    assert figure_count_policy({"figure_count_min": 6}) == (6, 10)
    assert figure_count_policy({"figure_count_min": 12}) == (12, 12)     # 缺省目标不低于下限
    assert figure_count_policy({"figure_count_target": 6}) == (6, 6)     # 缺省下限不高于目标
    assert figure_count_policy({"figure_count_min": 0, "figure_count_target": 0}) == (0, 0)
    for bad in ({"figure_count_min": -1}, {"figure_count_min": "8"}, {"figure_count_min": True},
                {"figure_count_min": 8.0}, {"figure_count_min": 9, "figure_count_target": 8},
                {"figure_count_target": None}):
        with pytest.raises(ValueError):
            figure_count_policy(bad)


# ——————————————————————————— 闸 ———————————————————————————

def test_four_rows_is_a_research_gap(c2_project):
    set_rows(c2_project, 4)
    code, res = run_script(GATE, ["--target", "review"])
    assert code == 1, res
    assert rules(res) == [MIN_RULE]
    f = res["findings"][0]
    assert f["severity"] == "gap" and f["file"] == "figures/figure_spec.json"
    assert f["extra"]["count"] == 4 and f["extra"]["min"] == 8 and f["extra"]["target"] == 10
    for token in ("4", "8", "10"):
        assert token in f["message"]
    assert [g["gap_id"] for g in res["gaps"]] == [MIN_RULE]
    gap = res["gaps"][0]
    assert gap["status"] == "open" and "8" in gap["closing_condition"] and gap["owner"]
    assert res["execution_status"] == "ok" and res["publication_eligible"] is False

    code, res = run_script(GATE, ["--target", "submission"])
    assert code == 2 and rules(res) == [MIN_RULE], res
    assert res["execution_status"] == "ok"


def test_seven_rows_is_still_below_min(c2_project):
    set_rows(c2_project, 7)
    code, res = run_script(GATE, ["--target", "review"])
    assert code == 1 and rules(res) == [MIN_RULE], res


@pytest.mark.parametrize("n", [8, 9])
def test_between_min_and_target_is_warn_only(c2_project, n):
    set_rows(c2_project, n)
    for target in ("review", "submission"):
        code, res = run_script(GATE, ["--target", target])
        assert code == 1 and rules(res) == [TARGET_RULE], res
        f = res["findings"][0]
        assert f["severity"] == "warn" and res["gaps"] == []
        assert f["extra"] == {**f["extra"], "count": n, "min": 8, "target": 10}
        assert str(n) in f["message"] and "10" in f["message"]
        assert res["publication_eligible"] is True


@pytest.mark.parametrize("n", [10, 12])
def test_reaching_target_is_clean(c2_project, n):
    set_rows(c2_project, n)
    for target in ("review", "submission"):
        code, res = run_script(GATE, ["--target", target])
        assert (code, rules(res)) == (0, []), res


def test_all_kinds_count(c2_project):
    """示意图也算一张：9 张数据图 + 1 张示意图 = 10 → 干净；去掉一张数据图 → 9 → warn。"""
    names = set_rows(c2_project, 10, schematic=True)
    assert names[0] == "fig_w8_flow"
    code, res = run_script(GATE, ["--target", "review"])
    assert (code, rules(res)) == (0, []), res
    set_rows(c2_project, 9, schematic=True)
    code, res = run_script(GATE, ["--target", "review"])
    assert code == 1 and rules(res) == [TARGET_RULE], res


def test_count_rule_rides_along_with_other_findings(c2_project, c2_spec):
    """图数缺口不遮别的规则，也不被别的规则遮：数据文件缺失照旧 block。"""
    set_rows(c2_project, 3)
    c2_spec(c2_project, lambda d: d["figures"][1]["data"][0].update(file="data/missing.csv"))
    code, res = run_script(GATE, ["--target", "review"])
    assert code == 2 and sorted(rules(res)) == sorted([MIN_RULE, "figure_data_missing"]), res


def test_profile_override_lowers_the_floor(c2_project, monkeypatch, tmp_path):
    use_profile(monkeypatch, tmp_path, figure_count_min=6, figure_count_target=6)
    set_rows(c2_project, 6)
    for target in ("review", "submission"):
        code, res = run_script(GATE, ["--target", target])
        assert (code, rules(res)) == (0, []), res
    set_rows(c2_project, 5)
    code, res = run_script(GATE, ["--target", "review"])
    assert code == 1 and rules(res) == [MIN_RULE], res
    assert res["findings"][0]["extra"]["min"] == 6 and res["findings"][0]["extra"]["target"] == 6


def test_profile_override_raises_the_floor(c2_project, monkeypatch, tmp_path):
    use_profile(monkeypatch, tmp_path, figure_count_min=12, figure_count_target=14)
    set_rows(c2_project, 10)
    code, res = run_script(GATE, ["--target", "submission"])
    assert code == 2 and rules(res) == [MIN_RULE], res
    assert "12" in res["findings"][0]["message"] and "14" in res["findings"][0]["message"]


def test_missing_profile_keys_default_to_8_and_10(c2_project, monkeypatch, tmp_path):
    use_profile(monkeypatch, tmp_path, drop=("figure_count_min", "figure_count_target", "figure_count_note"))
    set_rows(c2_project, 4)
    code, res = run_script(GATE, ["--target", "review"])
    assert code == 1 and rules(res) == [MIN_RULE], res
    assert (res["findings"][0]["extra"]["min"], res["findings"][0]["extra"]["target"]) == (8, 10)
    set_rows(c2_project, 8)
    code, res = run_script(GATE, ["--target", "review"])
    assert code == 1 and rules(res) == [TARGET_RULE], res
    set_rows(c2_project, 10)
    code, res = run_script(GATE, ["--target", "review"])
    assert (code, rules(res)) == (0, []), res


@pytest.mark.parametrize("fields", [
    {"figure_count_min": 9, "figure_count_target": 8},
    {"figure_count_min": -1},
    {"figure_count_min": "8"},
])
def test_bad_profile_values_are_execution_errors(c2_project, monkeypatch, tmp_path, fields):
    use_profile(monkeypatch, tmp_path, **fields)
    code, res = run_script(GATE, ["--target", "review"])
    assert code == 2 and res["execution_status"] == "error", res
    assert "figure_count" in res["findings"][0]["message"]


def test_unresolvable_profile_is_execution_error(c2_project):
    """定不了画像就定不了下限：执行错误 2，不静默回落（S0 `missing_journal_profile` 是同一件事的闸）。"""
    (c2_project / "config" / "paper.json").write_text("{}", encoding="utf-8")
    code, res = run_script(GATE, ["--target", "review"])
    assert code == 2 and res["execution_status"] == "error", res


def test_zero_floor_profile_turns_the_rule_off(c2_project, monkeypatch, tmp_path):
    """夹具口径：画像写 `figure_count_min: 0`、`figure_count_target: 0` → 两张图的夹具照旧干净。"""
    use_profile(monkeypatch, tmp_path, figure_count_min=0, figure_count_target=0)
    code, res = run_script(GATE, ["--target", "submission"])
    assert (code, rules(res)) == (0, []), res


def test_gate_stays_read_only(c2_project):
    set_rows(c2_project, 4)
    before = {p: p.read_bytes() for p in c2_project.rglob("*") if p.is_file()}
    run_script(GATE, ["--target", "submission"])
    after = {p: p.read_bytes() for p in c2_project.rglob("*") if p.is_file()}
    assert before == after


# ——————————————————————————— 阶段表 / 缺口台账 / 缺口清单 ———————————————————————————

def test_s3_rule_inputs_include_the_profile():
    """S3 的闸现在读画像：画像的下限一改，S3 两槽必须 STALE。"""
    from core import state as st

    assert st.PROFILE_TOKEN in st.load_stage_table().stage("S3").rule_inputs


def test_gap_reaches_the_gap_ledger_and_report(c2_project):
    """runner 落缺口台账只收 `Gap` 条目：图数缺口得有 `Gap`，清单才看得见（按 S3 列出现阶段）。"""
    from core import gap_report
    from core import state as st
    from core.protocol import Finding, Gap, GateResult

    set_rows(c2_project, 4)
    code, res = run_script(GATE, ["--target", "review"])
    assert code == 1
    result = GateResult(
        target="review",
        findings=[Finding(**f) for f in res["findings"]],
        gaps=[Gap(**g) for g in res["gaps"]],
    )
    outcome = st.RunOutcome(stage_id="S3", target="review", status="PASS", exit_code=code, result=result)
    ledger = st.write_gaps(outcome, root=c2_project)
    doc = json.loads(ledger.read_text(encoding="utf-8"))
    assert [(g["gap_id"], g["extra"]["stage"]) for g in doc["gaps"]] == [(MIN_RULE, "S3")]

    data = gap_report.collect(c2_project, "review")
    row = next(r for r in data["research"] if r["gap_id"] == MIN_RULE)
    assert row["first_stage"] == "S3" and "8" in row["closing_condition"]
    md = gap_report.render(data)
    assert MIN_RULE in md


# ——————————————————————————— 登记 ———————————————————————————

def test_rules_are_registered():
    """两条规则名登记在契约 §十四、规则名定稿表、图表生产速查与逐节撰写的规划说明里；W8-A 不升版（W9-3 另因版式 lint 升 1.2）。"""
    import re

    from figure_kit.spec import contract_version

    h = paths.HARNESS_ROOT
    contract = (h / "assets" / "contracts" / "图表风格契约.md").read_text("utf-8")
    sec = {m.group(1): m.group(0) for m in re.finditer(r"^## ([一二三四五六七八九十]+)、.*?(?=^## |\Z)", contract, re.M | re.S)}
    assert re.search(r"`figure_count_below_min`.*\| gap（review 1 / submission 2） \|", sec["十四"])
    assert re.search(r"`figure_count_below_target`.*\| warn \|", sec["十四"])
    assert contract_version() == "1.2"          # W8-A 本身不升版；1.2 是 W9-3（版式 lint + 复核分级）升的
    for rel in ("docs/superpowers/plans/2026-09-22-SCI写作Harness-MVP.md",
                "skills/图表生产/SKILL.md",
                "skills/图表生产/references/风格契约摘要.md",
                "skills/逐节撰写/SKILL.md"):
        text = (h / rel).read_text("utf-8")
        assert MIN_RULE in text and TARGET_RULE in text, rel
