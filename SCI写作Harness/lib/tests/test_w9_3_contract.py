"""W9-3 · 两份契约 delta 并入 `图表风格契约.md`，契约 1.1 → 1.2（先红后绿）。

- 契约头 `version: 1.2` = `sci_style.STYLE_VERSION` = 复核 `criteria_version`；1.1 的旧图 `style_version_mismatch`、
  旧复核记录失效（`figure_review_missing`）。
- §九 `layout_allow`（放行只有规格作者能写）、§十一 分批与自检、§十二 分级判据（含与 lint 的分工这一句裁定）、
  §十四 新行、§十六 版式 lint。
- 复核判据只来自契约（`review_figures.GRADING_TEXT` 与过渡分支删掉）；图复核记录的指纹改绑
  `figure_review_result.schema.json`。两份 delta 文件删掉（内容已在契约里）。
"""
from __future__ import annotations

import importlib
import json
import re
from pathlib import Path

import pytest

from d2_helpers import rules, run_script

HARNESS = Path(__file__).resolve().parents[2]
CONTRACT = HARNESS / "assets" / "contracts" / "图表风格契约.md"
PLANS = HARNESS / "docs" / "superpowers" / "plans"
RULING = ("版式 lint 是 Codex 交图前的自检闸：`text_over_line` 等发现必须修掉或由规格作者在 `layout_allow` 写理由放行；"
          "复核者看到的是放行后的图，参考线轻微穿过但仍可读的标签判 minor，遮住数据或不可读判 block")


def sections() -> dict[str, str]:
    text = CONTRACT.read_text("utf-8")
    return {m.group(1): m.group(0) for m in re.finditer(r"^## ([一二三四五六七八九十]+)、.*?(?=^## |\Z)", text, re.M | re.S)}


def _rf():
    return importlib.import_module("scripts.review_figures")


def _fr():
    return importlib.import_module("figure_kit.review")


# ——————————————————————————— 版本 ———————————————————————————

def test_contract_is_1_2_and_style_version_follows():
    from figure_kit import sci_style
    from figure_kit.spec import contract_version

    assert CONTRACT.read_text("utf-8").splitlines()[:3] == ["---", "version: 1.2", "---"]
    assert sci_style.STYLE_VERSION == contract_version() == _rf().contract_version() == "1.2"
    head = CONTRACT.read_text("utf-8").split("## 一、", 1)[0]
    assert "**1.2" in head and "1.1 的图一律 `style_version_mismatch`" in head


def test_delta_files_are_merged_and_deleted():
    assert not (PLANS / "w9_contract_delta_lint.md").exists()
    assert not (PLANS / "w9_contract_delta_review.md").exists()


# ——————————————————————————— 条文 ———————————————————————————

def test_section_9_layout_allow():
    sec = sections()["九"]
    assert "`layout_allow[]`" in sec and "text_contains" in sec and "§十六" in sec
    assert "规格作者" in sec and "layout_allow_without_reason" in sec and "figure_spec_invalid" in sec


def test_section_11_batching_and_selfcheck():
    sec = sections()["十一"]
    for s in ("--only", "--batch", "SELFCHECK", "draw_selfcheck_missing", "layout_lint_failed", "3.5 in", "7.16 in"):
        assert s in sec, s


def test_section_12_graded_criteria_and_the_lint_ruling():
    sec = sections()["十二"]
    for head in ("### 问题分级", "### 什么不算问题", "### 按刊载尺寸判断", "### 结论规则"):
        assert head in sec, head
    assert RULING in sec
    assert "`block`" in sec and "`minor`" in sec and "`polish`" in sec
    assert "有问题 → `needs_fix` + `recommended_action=redraw`" not in sec       # 旧的二元末段已替换


def test_section_14_rows():
    sec = sections()["十四"]
    for rule, sev in (("`layout_lint_failed`", "block"), ("`layout_allow_without_reason`", "block"),
                      ("`figure_polish_pending:<name>`", "warn"), ("`figure_count_below_min`", "gap"),
                      ("`figure_count_below_target`", "warn"), ("`review_result_invalid`", "error"),
                      ("`draw_selfcheck_missing`", "block"), ("`only_unknown_figure`", "block")):
        row = next((line for line in sec.splitlines() if rule in line), None)
        assert row is not None, rule
        assert sev in row.rsplit("|", 2)[-2], (rule, row)
    s3 = next(line for line in sec.splitlines() if "`figure_spec_invalid`" in line and "check_figure_spec.py" in line)
    assert "layout_allow" in s3
    s4 = next(line for line in sec.splitlines() if line.startswith("| `check_figure_style.py`（S4）"))
    assert "`layout_lint_failed`" in s4 and "`layout_allow_without_reason`" in s4


def test_section_16_layout_lint():
    sec = sections()["十六"]
    assert "版式 lint" in sec
    for r in ("text_outside_canvas", "text_overlap", "legend_over_data", "text_over_line", "ticklabel_overlap"):
        assert f"`{r}`" in sec, r
    assert "LINT-SUMMARY <图名> | findings=<n> | allowed=<m>" in sec and "不同步" in sec


# ——————————————————————————— 判据只来自契约；指纹改绑 ———————————————————————————

def test_criteria_text_comes_only_from_the_contract():
    rf = _rf()
    assert not hasattr(rf, "GRADING_TEXT")
    assert rf.criteria_text() == sections()["十二"].strip()
    assert RULING in rf.criteria_text()


def test_figure_record_binding_uses_the_figure_result_schema(c2_project, c2_draw):
    from figure_kit.spec import sha256_file

    fr = _fr()
    c2_draw(c2_project)
    assert fr.RESULT_SCHEMA == fr.FIGURE_RESULT_SCHEMA and fr.RESULT_SCHEMA.name == "figure_review_result.schema.json"
    b = fr.current_binding(c2_project, "fig_trend")
    assert b["schema_sha256"] == sha256_file(fr.FIGURE_RESULT_SCHEMA)
    assert b["criteria_version"] == "1.2"


# ——————————————————————————— 旧图与旧记录 ———————————————————————————

def test_old_1_1_manifest_is_style_version_mismatch(c2_project, c2_draw):
    c2_draw(c2_project)
    assert run_script("check_figure_style", [])[0] in (0, 1)
    p = c2_project / "figures" / "figure_manifest.json"
    doc = json.loads(p.read_text("utf-8"))
    doc["style_version"] = "1.1"
    for e in doc["figures"]:
        e["style_version"] = "1.1"
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    code, res = run_script("check_figure_style", [])
    assert code == 2 and set(rules(res)) == {"style_version_mismatch"}, res
    assert any("1.1" in f["message"] and "1.2" in f["message"] for f in res["findings"])


def test_old_1_1_review_record_is_invalid(c2_project, c2_draw):
    """1.1 时写的记录（判据 1.1、指纹绑 review_result.schema.json）升版后失效 → 缺口。"""
    from figure_kit.spec import SCHEMAS_DIR, sha256_file, sha256_json

    c2_draw(c2_project)
    fr = _fr()
    for name in ("fig_ablation", "fig_trend"):
        b = fr.current_binding(c2_project, name)
        b["criteria_version"] = "1.1"
        b["schema_sha256"] = sha256_file(SCHEMAS_DIR / "review_result.schema.json")
        fp = sha256_json(b)
        rec = {"record_id": f"figure_{name}_{fp[:12]}", "phase": "figure", "packet_fingerprint": fp,
               "criteria_version": "1.1", "session_id": None, "model": None, "tokens": None, "elapsed_s": None,
               "when": "2026-09-27T09:00:00", "target_ids": [f"fig:{name}"], "status": "valid", "outcome": "ok",
               "failure": None, "reviewer": {"kind": "agent", "label": None},
               "result": {"verdict": "pass", "reason": None, "recommended_action": "keep",
                          "items": [{"item_id": f"fig:{name}", "verdict": "pass", "issues": []}], "issues": [],
                          "evidence_seen": [f"figures/out/{name}.png", f"figures/figure_spec.json#{name}"]}}
        p = c2_project / "台账" / "reviews" / f"figure_{name}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    code, res = run_script("review_figures", ["--check"])
    assert code == 1 and sorted(rules(res)) == ["figure_review_missing:fig_ablation", "figure_review_missing:fig_trend"], res


@pytest.mark.parametrize("rel", ["skills/图表生产/SKILL.md", "skills/图表生产/references/风格契约摘要.md",
                                 "docs/superpowers/plans/2026-09-22-SCI写作Harness-MVP.md"])
def test_rules_are_registered_and_no_doc_points_at_the_deleted_deltas(rel):
    text = (HARNESS / rel).read_text("utf-8")
    assert "draw_selfcheck_missing" in text and "--batch" in text or rel.endswith("MVP.md")
    assert "draw_selfcheck_missing" in text
    assert "w9_contract_delta" not in text


def test_plan_records_w9_3():
    plan = (PLANS / "2026-09-26-图表样式升级与扩图.md").read_text("utf-8")
    assert "## 十一-3、W9-3" in plan and "w9_contract_delta_lint.md" in plan.split("## 十一-3、W9-3", 1)[1]
