"""D7 修复轮 2 · 断言表的结构完整检查（Codex 实施审查第 2 轮问题 5）。

D6 只补了 `paragraphs` 这一层：顶层缺 `paragraphs` 会 error 2，可段里缺什么照旧给默认值。
实测的假绿：删掉 lock、把 `assertions.json` 写成 `{"paragraphs":[{"paragraph_id":"p1"}]}`，
`check_outline` 退 **0、eligible=true** —— 一个 `section` / `claims` / `assertions` 都没有的
「断言表」被当成了「一段、零条断言、没问题」。

裁决（第 2 轮第 5 条）：`binding.py` 做**完整必填结构与类型检查**（每段
`paragraph_id/section/claims/assertions`，每条断言的必填字段与类型）→ 缺失即 error 2；
只有 `wildcard_binding` 这类**口径**约束留给语义 rule。
"""
from __future__ import annotations

import pytest

from d3_helpers import (
    assertions_path,
    findings_for,
    lock_path,
    outline_gate,
    patch_assertions,
    prepared,
    read_json,
    rules,
    write_json,
)
from tex_kit import binding


def _strip_lock(root):
    """删掉 lock，让闸只看工作副本 —— 这正是 Codex 的复现步骤。"""
    lock_path(root).unlink()
    return root


def _set_paragraphs(root, paragraphs):
    write_json(assertions_path(root), {"version": 1, "paragraphs": paragraphs})


# ——————————————————— 段的必填结构 ———————————————————

def test_d7_5_paragraph_with_only_an_id_is_an_error(tmp_project):
    """问题 5 的原样复现：`{"paragraphs":[{"paragraph_id":"p1"}]}`。"""
    root = _strip_lock(prepared(tmp_project))
    _set_paragraphs(root, [{"paragraph_id": "p1"}])
    code, result = outline_gate()
    assert code == 2, result
    assert result["execution_status"] == "error", result


@pytest.mark.parametrize("field", ["section", "claims", "assertions"])
def test_d7_5_each_required_paragraph_field_is_checked(tmp_project, field):
    """逐个删：`section` / `claims` / `assertions` 缺一个就不是一份断言表。"""
    root = _strip_lock(prepared(tmp_project))
    doc = read_json(assertions_path(root))
    doc["paragraphs"][0].pop(field)
    write_json(assertions_path(root), doc)
    code, result = outline_gate()
    assert code == 2, result
    assert result["execution_status"] == "error", result


def test_d7_5_wrong_type_for_section_is_an_error(tmp_project):
    """类型也算结构：`section` 写成数字不是「没写」，是这份文件不对。"""
    root = _strip_lock(prepared(tmp_project))
    doc = read_json(assertions_path(root))
    doc["paragraphs"][0]["section"] = 7
    write_json(assertions_path(root), doc)
    code, result = outline_gate()
    assert code == 2, result
    assert result["execution_status"] == "error", result


# ——————————————————— 断言的必填结构 ———————————————————

@pytest.mark.parametrize("field", ["claim_id", "evidence_keys", "relation"])
def test_d7_5_each_required_assertion_field_is_checked(tmp_project, field):
    """断言少了必填字段 —— `assertion_id` 已有检查，这里补上其余三个。"""
    root = _strip_lock(prepared(tmp_project))
    patch_assertions(root, "a1", **{field: None})
    code, result = outline_gate()
    assert code == 2, result
    assert result["execution_status"] == "error", result


def test_d7_5_wrong_type_for_relation_is_an_error(tmp_project):
    root = _strip_lock(prepared(tmp_project))
    patch_assertions(root, "a1", relation=["comparison"])
    code, result = outline_gate()
    assert code == 2, result
    assert result["execution_status"] == "error", result


# ——————————————————— 口径约束仍归语义 rule ———————————————————

@pytest.mark.parametrize("field", ["metric_id", "experiment_id"])
@pytest.mark.parametrize("value", ["*", None])
def test_d7_5_wildcard_and_missing_caliber_stay_a_block_rule(tmp_project, field, value):
    """`wildcard_binding` 是**口径**约束：通配与缺失都归它，不许被结构检查吃掉（裁决 5 明写）。"""
    root = _strip_lock(prepared(tmp_project))
    patch_assertions(root, "a1", **{field: value})
    code, result = outline_gate()
    assert code == 2, result
    assert result["execution_status"] == "ok", result
    assert findings_for(result, "wildcard_binding")[0]["extra"]["fields"] == [field], result


def test_d7_5_a_well_formed_assertions_file_still_passes(tmp_project):
    """正向：夹具原样的断言表照旧过，不许把正常项目判成结构损坏。"""
    prepared(tmp_project)
    code, result = outline_gate()
    assert (code, rules(result)) == (0, []), result


def test_d7_5_source_from_doc_rejects_a_bare_paragraph():
    """单元层面：`binding.source_from_doc` 自己就该拒绝，不等到闸里才发现。"""
    with pytest.raises(binding.BindingError):
        binding.source_from_doc({"paragraphs": [{"paragraph_id": "p1"}]})
