"""`build_assertions.py` 与 `check_outline.py`（计划 §3.6 / §8；用例 25）。

两件事各自独立：

- `build_assertions.py`（缺省）解析 `outline/outline.md` → `outline/assertions.json`。
  **解析结果必须与合成夹具的 `assertions.json` 逐字段相等**（除 `generated_at`）——
  这条测试同时盯住解析器和夹具：哪一边先漂移，它先红。
- `build_assertions.py --freeze` 冻结**磁盘上现有的** `assertions.json`（审定后的那一份）。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from d3_helpers import (
    SYNTHETIC_ASSERTIONS_SHA,
    assertions_path,
    bytes_of,
    findings_for,
    gap_ids,
    lock_path,
    outline_gate,
    outline_path,
    patch_assertions,
    prepared,
    quarantine,
    read_json,
    rules,
    run_script,
    write_json,
)
from test_schemas import check

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ASSERTIONS = "outline/assertions.json"


# ——————————————————— build_assertions：解析 ———————————————————

def test_parsed_outline_equals_the_fixture_field_by_field():
    """夹具的 `outline.md` 与 `assertions.json` 必须是同一份东西的两种写法。

    只放过 `generated_at`（时间戳不是内容）。不相等就说明夹具或解析器有一方漂了——
    这时 `assertions.json` 是被 fable 审定过的那一份，改的应该是 `outline.md` 或解析器。
    """
    from scripts import build_assertions as B

    outline = B.parse_outline((FIXTURES / "synthetic" / "outline" / "outline.md").read_text(encoding="utf-8"))
    doc = B.build_document(outline, generated_at="—")
    fixture = json.loads((FIXTURES / "synthetic" / "outline" / "assertions.json").read_text(encoding="utf-8"))
    doc.pop("generated_at"), fixture.pop("generated_at")
    assert doc == fixture


def test_build_assertions_writes_a_schema_valid_file(tmp_project):
    root = tmp_project("synthetic")
    assertions_path(root).unlink()
    code, _ = run_script("build_assertions")
    assert code == 0
    doc = read_json(assertions_path(root))
    check("assertions.schema.json", doc)
    assert [p["paragraph_id"] for p in doc["paragraphs"]] == ["exp.p1"]


def test_section_titles_come_from_the_outline():
    from scripts import build_assertions as B

    outline = B.parse_outline("# Experiments  <!-- section: experiments -->\n<!-- P: e.p1 -->\nx\n")
    assert outline.section_titles == {"experiments": "Experiments"}


@pytest.mark.parametrize("bad, why", [
    ("<!-- P: p1 -->\ntext\n", "段落不在任何 section 里"),
    ("# T <!-- section: s -->\n<!-- A: a1 | claim=C | relation=value -->\n", "断言不在任何段里"),
    ("# T <!-- section: s -->\n<!-- P: p1 -->\n<!-- A: a1 | claim=C -->\n", "缺 relation"),
    ("# T <!-- section: s -->\n<!-- P: p1 -->\n<!-- A: a1 | 主张=C | relation=value -->\n", "未知字段"),
    ("# T <!-- section: s -->\n", "一个段落都没有"),
])
def test_malformed_outline_is_an_execution_error(tmp_project, bad, why):
    """大纲写错 → error → 2。**不许**悄悄产出半份断言表：那等于把错误顺到下游。"""
    root = tmp_project("synthetic")
    outline_path(root).write_text(bad, encoding="utf-8")
    code, result = run_script("build_assertions")
    assert (code, result["execution_status"]) == (2, "error"), why


# ——————————————————— build_assertions --freeze（用例 25-3）———————————————————

def test_freeze_writes_lock_with_the_file_byte_digest(tmp_project):
    """用例 25-3：lock 过 `$defs/assertions_lock`，`sha256` = `assertions.json` **文件字节**的摘要。"""
    root = tmp_project("synthetic")
    lock_path(root).unlink()
    code, _ = run_script("build_assertions", ["--freeze"])
    assert code == 0
    lock = read_json(lock_path(root))
    check("assertions.schema.json", lock, "#/$defs/assertions_lock")
    digest = hashlib.sha256(assertions_path(root).read_bytes()).hexdigest()
    assert lock["sha256"] == digest == SYNTHETIC_ASSERTIONS_SHA
    assert lock["assertions"] == read_json(assertions_path(root))


def test_refreezing_identical_assertions_does_not_rewrite(tmp_project):
    """重写会换掉 `frozen_at` → 文件字节变 → S3 当场 STALE，冻结把自己冻没了。"""
    root = tmp_project("synthetic")
    before = lock_path(root).read_bytes()
    code, result = run_script("build_assertions", ["--freeze"])
    assert code == 1
    assert rules(result) == ["assertions_already_frozen"]
    assert lock_path(root).read_bytes() == before


def test_freeze_after_an_edit_rewrites_the_lock(tmp_project):
    root = tmp_project("synthetic")
    patch_assertions(root, "a1", note="审定后补的说明")
    code, _ = run_script("build_assertions", ["--freeze"])
    assert code == 0
    lock = read_json(lock_path(root))
    assert lock["sha256"] != SYNTHETIC_ASSERTIONS_SHA
    assert lock["assertions"]["paragraphs"][0]["assertions"][0]["note"] == "审定后补的说明"


def test_freeze_does_not_regenerate_from_the_outline(tmp_project):
    """`--freeze` 冻的是**审定后的磁盘副本**：顺手重新解析大纲会把审定结果冲掉。"""
    root = tmp_project("synthetic")
    patch_assertions(root, "a1", note="审定时加的，大纲里没有")
    run_script("build_assertions", ["--freeze"])
    assert "审定时加的" in read_json(assertions_path(root))["paragraphs"][0]["assertions"][0]["note"]


def test_freeze_without_assertions_is_an_execution_error(tmp_project):
    root = tmp_project("synthetic")
    assertions_path(root).unlink()
    code, result = run_script("build_assertions", ["--freeze"])
    assert (code, result["execution_status"]) == (2, "error")


# ——————————————————— check_outline ———————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_outline_gate_passes_on_the_synthetic_fixture(tmp_project, target):
    prepared(tmp_project)
    code, result = outline_gate(target)
    assert (code, result["findings"], result["gaps"]) == (0, [], [])


def test_outline_gate_writes_nothing(tmp_project):
    root = prepared(tmp_project)
    before = bytes_of(root)
    outline_gate()
    assert bytes_of(root) == before


@pytest.mark.parametrize("target", ["review", "submission"])
def test_assertions_changed_after_freeze_blocks(tmp_project, target):
    """用例 25-2：冻结后改 `assertions.json` 一个字 → 2/2。

    授权源是 lock，所以 `check_numbers` 照旧按 lock 判（它看不见这次改动）；
    「工作副本与授权源不一致」这件事由 **check_outline** 报（计划 §8 裁决）。
    """
    root = prepared(tmp_project)
    doc = read_json(assertions_path(root))
    doc["paragraphs"][0]["outline_text"] += "。"
    write_json(assertions_path(root), doc)
    code, result = outline_gate(target)
    assert code == 2
    assert "assertions_changed_after_freeze" in rules(result)


def test_no_lock_yet_is_not_a_freeze_violation(tmp_project):
    """还没冻结（S3 进行中）不该报冻结不一致——那会逼着人先冻一个错的。"""
    root = prepared(tmp_project)
    lock_path(root).unlink()
    code, result = outline_gate()
    assert (code, rules(result)) == (0, [])


def test_duplicate_assertion_id_blocks(tmp_project):
    root = prepared(tmp_project)
    doc = read_json(assertions_path(root))
    para = doc["paragraphs"][0]
    para["assertions"].append(dict(para["assertions"][0]))
    write_json(assertions_path(root), doc)
    code, result = outline_gate()
    assert code == 2 and "duplicate_assertion_id" in rules(result)


def test_unknown_claim_blocks(tmp_project):
    root = prepared(tmp_project)
    patch_assertions(root, "a1", claim_id="C_nope")
    code, result = outline_gate()
    assert code == 2 and "unknown_claim" in rules(result)


def test_unknown_claim_anchor_in_a_paragraph_blocks(tmp_project):
    root = prepared(tmp_project)
    doc = read_json(assertions_path(root))
    doc["paragraphs"][0]["claims"] = ["C_syn", "C_ghost"]
    write_json(assertions_path(root), doc)
    code, result = outline_gate()
    assert code == 2
    assert findings_for(result, "unknown_claim")[0]["extra"]["claim_id"] == "C_ghost"


def test_unknown_key_blocks(tmp_project):
    root = prepared(tmp_project)
    patch_assertions(root, "a1", evidence_keys=["syn.mape.delta", "syn.nope"])
    code, result = outline_gate()
    assert code == 2
    assert findings_for(result, "unknown_key")[0]["extra"]["key"] == "syn.nope"


def test_quarantined_key_blocks(tmp_project):
    root = prepared(tmp_project)
    quarantine(root, "syn.mape.delta")
    code, result = outline_gate()
    assert code == 2 and "quarantined_key" in rules(result)


@pytest.mark.parametrize("field", ["metric_id", "experiment_id"])
def test_wildcard_binding_blocks(tmp_project, field):
    """有结果数字的断言，指标/对照口径不得为空或通配（设计稿 §3.2）。"""
    root = prepared(tmp_project)
    patch_assertions(root, "a1", **{field: "*"})
    code, result = outline_gate()
    assert code == 2
    assert findings_for(result, "wildcard_binding")[0]["extra"]["fields"] == [field]


def test_assertion_mismatch_blocks(tmp_project):
    root = prepared(tmp_project)
    patch_assertions(root, "a1", metric_id="rmse")
    code, result = outline_gate()
    assert code == 2 and "assertion_mismatch" in rules(result)


def test_pending_key_is_a_gap(tmp_project):
    """`pending` 键 → `gap pending:<键>`：review 1 / submission 2。"""
    root = prepared(tmp_project)
    from d3_helpers import make_pending

    make_pending(root, "syn.mape.baseline")
    code_r, result_r = outline_gate("review")
    code_s, _ = outline_gate("submission")
    assert (code_r, code_s) == (1, 2)
    assert "pending:syn.mape.baseline" in gap_ids(result_r)
