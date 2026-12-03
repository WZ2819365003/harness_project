"""W11 · 契约、配置校验与登记（计划 §1、§7；先红后绿）。

- 契约新增「图像模型模式」节，§十二 加图像模型图的三条 block 判据，§十四 登记新规则；**不升版**（1.2）：新增条款只约束
  `render: image_model` 的条目（W11 之前不存在），脚本模式怎么画、怎么判一字不变——同 W8-A 的先例；契约文本变了，
  `contract_sha256` 随之变，全部图复核记录照常失效。
- `config/paper.json.figure_mode` 在 S0（`check_scoping`）校验：不是 `script` / `image_model` → block `invalid_figure_mode`。
- 规则名登记：MVP 规则名定稿表、`skills/图表生产/SKILL.md`、`references/风格契约摘要.md`。
"""
from __future__ import annotations

import io
import json
import re

import pytest

from core import paths
from core.protocol import gate_main
from figure_kit.spec import CONTRACT_PATH, contract_version

NEW_DRAW_RULES = ("image_model_code_found", "image_model_png_invalid", "image_selfcheck_failed",
                  "image_model_kind_unsupported")
NEW_GATE_RULES = ("figure_image_model", "figure_raster_low_dpi")


def sections() -> dict[str, str]:
    text = CONTRACT_PATH.read_text("utf-8")
    return {m.group(1): m.group(0) for m in re.finditer(r"^## ([一二三四五六七八九十]+)、.*?(?=^## |\Z)", text, re.M | re.S)}


def test_contract_is_not_bumped_and_says_why():
    import figure_kit.sci_style as sci_style

    assert contract_version() == sci_style.STYLE_VERSION == "1.2"
    head = CONTRACT_PATH.read_text("utf-8").split("## 一、", 1)[0]
    assert "W11" in head and "不升版" in head and "image_model" in head


def test_contract_has_an_image_model_section():
    sec = next((s for s in sections().values() if s.splitlines()[0].endswith("图像模型模式")
                or "图像模型模式" in s.splitlines()[0]), None)
    assert sec is not None
    for needle in ("figure_mode", "image_gen", "禁止写或运行任何绘图代码", "SELFCHECK", "text_verbatim", "edges=",
                   "长边 ≥ 1024 px", "effective_dpi", "reproducible", "不重采样", "figure_image_model:<name>",
                   "expected_data.md", "schematic_spec.md"):
        assert needle in sec, needle


def test_review_criteria_add_the_three_block_rules_for_image_figures():
    s12 = sections()["十二"]
    assert "### 问题分级" in s12                                        # 契约 1.2 的判据骨架不动
    sub = s12.split("图像模型图", 1)[1]
    for rule in ("任何文字与规格不逐字一致", "任何箭头与边清单不符", "任何数值与数据表不符"):
        assert rule in sub, rule
    assert "block" in sub


def test_gate_table_registers_the_new_rules():
    s14 = sections()["十四"]
    for r in NEW_DRAW_RULES + NEW_GATE_RULES:
        assert f"`{r}" in s14, r
    assert re.search(r"`figure_image_model`.*\| gap（review 1 / submission 2） \|", s14)
    assert re.search(r"`figure_raster_low_dpi`.*\| warn \|", s14)


@pytest.mark.parametrize("rel", ["docs/superpowers/plans/2026-09-22-SCI写作Harness-MVP.md", "skills/图表生产/SKILL.md",
                                 "skills/图表生产/references/风格契约摘要.md"])
def test_rules_are_registered(rel):
    text = (paths.HARNESS_ROOT / rel).read_text("utf-8")
    for r in NEW_DRAW_RULES + NEW_GATE_RULES:
        assert r in text, (rel, r)
    assert "figure_mode" in text and "image_model" in text
    if rel.endswith("MVP.md"):
        assert "invalid_figure_mode" in text


def test_skill_has_an_image_model_section():
    text = (paths.HARNESS_ROOT / "skills" / "图表生产" / "SKILL.md").read_text("utf-8")
    assert "## 图像模型模式" in text
    sec = text.split("## 图像模型模式", 1)[1].split("\n## ", 1)[0]
    for needle in ('"figure_mode": "image_model"', "image_gen", "SELFCHECK", "expected_data.md", "figure_image_model"):
        assert needle in sec, needle


def test_plan_has_the_w11_record():
    text = (paths.HARNESS_ROOT / "docs" / "superpowers" / "plans" / "2026-09-28-W11-图像模型出图模式.md").read_text("utf-8")
    assert "## §W11 实施记录" in text


# ——————————————————————————— S0 校验 figure_mode ———————————————————————————

def _scoping(target="review"):
    import scripts.check_scoping as cs

    buf = io.StringIO()
    code = gate_main(cs.main, ["--target", target, "--json"], stream=buf)
    return code, json.loads(buf.getvalue())


def _paper(root, **kw):
    p = root / "config" / "paper.json"
    doc = json.loads(p.read_text("utf-8"))
    doc.update(kw)
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


@pytest.mark.parametrize("mode", ["script", "image_model"])
def test_scoping_accepts_the_two_modes(tmp_project, mode):
    root = tmp_project("synthetic")
    code0, res0 = _scoping()
    _paper(root, figure_mode=mode)
    code, res = _scoping()
    assert (code, [f["rule"] for f in res["findings"]]) == (code0, [f["rule"] for f in res0["findings"]])


@pytest.mark.parametrize("bad", ["dalle", "", None, 3])
def test_scoping_blocks_an_unknown_mode(tmp_project, bad):
    root = tmp_project("synthetic")
    _paper(root, figure_mode=bad)
    code, res = _scoping()
    assert code == 2
    f = next(f for f in res["findings"] if f["rule"] == "invalid_figure_mode")
    assert f["severity"] == "block" and "script" in f["message"] and "image_model" in f["message"]
