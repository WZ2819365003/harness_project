"""D6 修复轮 · 授权源副本与结构 fail-loud（Codex 实施审查第 1 轮问题 5 / 9）。

问题 5：`check_outline` 只比对 `assertions.json` 的**字节摘要**，不看 lock 里内嵌的副本。
把 lock 内副本的 `claim_id` 改成一个不存在的主张、摘要与工作副本都不动，S3 照样 PASS，
落点索引里真的出现了 `C_NOT_EXISTS`。授权源是 lock，语义校验却只跑在工作副本上。

问题 9：`binding._paragraphs_from_doc` 把缺失的 `paragraphs` 默认成空列表。
`assertions.json` 写成 `{}` → 零个段落 → 零条 finding → 退 0。
「结构损坏 fail-loud」的裁决前提当场不成立。
"""
from __future__ import annotations

import pytest

from d3_helpers import (
    assertions_path,
    lock_path,
    outline_gate,
    patch_lock_assertion,
    prepared,
    read_json,
    rules,
    write_json,
)


# ——————————————————— 问题 5：lock 内副本与工作副本必须一致 ———————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_d6_5_lock_copy_divergence_is_blocked(tmp_project, target):
    """问题 5 的原样复现：只改 lock 内副本的 `claim_id`，摘要与工作副本都保持原样。"""
    root = prepared(tmp_project)
    patch_lock_assertion(root, "a1", claim_id="C_NOT_EXISTS")
    code, result = outline_gate(target)
    assert code == 2, result
    assert "lock_copy_mismatch" in rules(result)


def test_d6_5_semantics_run_on_the_authorized_copy(tmp_project):
    """语义校验必须对**实际授权的那一份**执行：lock 里的坏 claim_id 要被点名。"""
    root = prepared(tmp_project)
    patch_lock_assertion(root, "a1", claim_id="C_NOT_EXISTS")
    _, result = outline_gate()
    hits = [f for f in result["findings"] if f["rule"] == "unknown_claim"]
    assert hits, result
    assert any(f["extra"].get("claim_id") == "C_NOT_EXISTS" for f in hits)


def test_d6_5_lock_copy_with_an_extra_assertion_is_blocked(tmp_project):
    """lock 里多一条工作副本没有的断言 —— 未审定的断言就是这样溜进授权范围的。"""
    root = prepared(tmp_project)
    doc = read_json(lock_path(root))
    para = doc["assertions"]["paragraphs"][0]
    extra = dict(para["assertions"][0])
    extra["assertion_id"] = "a_smuggled"
    para["assertions"].append(extra)
    write_json(lock_path(root), doc)
    code, result = outline_gate()
    assert code == 2, result
    assert "lock_copy_mismatch" in rules(result)


@pytest.mark.parametrize("target", ["review", "submission"])
def test_d6_5_matching_lock_and_working_copy_stay_clean(tmp_project, target):
    """正向：夹具里两份本来就一致 → 0，一条 finding 都不许有。"""
    prepared(tmp_project)
    code, result = outline_gate(target)
    assert (code, result["findings"], result["gaps"]) == (0, [], []), result


def test_d6_5_working_copy_problems_are_still_reported(tmp_project):
    """工作副本自己的毛病照旧要报——审定前看不到改坏了什么，等于让人盲改。"""
    root = prepared(tmp_project)
    doc = read_json(assertions_path(root))
    doc["paragraphs"][0]["assertions"][0]["claim_id"] = "C_typo"
    write_json(assertions_path(root), doc)
    code, result = outline_gate()
    assert code == 2, result
    assert {"assertions_changed_after_freeze", "lock_copy_mismatch", "unknown_claim"} <= set(rules(result))


# ——————————————————— 问题 9：结构损坏必须 fail-loud ———————————————————

def test_d6_9_assertions_without_paragraphs_is_an_execution_error(tmp_project):
    """问题 9 的原样复现：移除 lock、`assertions.json` 写成 `{}` → 现状是 0、无 rule、eligible=true。

    缺 `paragraphs` 被默认成空列表 → 零个段落 → 零条 finding → 「没问题」。
    这是闸入口的假绿：完整的 S3 在 lock 缺失时另有 `product_missing` 兜底，
    单跑这个闸就什么也兜不住。
    """
    root = prepared(tmp_project)
    lock_path(root).unlink()
    write_json(assertions_path(root), {})
    code, result = outline_gate()
    assert (code, result["execution_status"]) == (2, "error"), result
    assert result["publication_eligible"] is False


@pytest.mark.parametrize("payload, why", [
    ({"paragraphs": "不是列表"}, "paragraphs 类型错"),
    ({"paragraphs": [{}]}, "段落缺 paragraph_id"),
    ({"paragraphs": [{"paragraph_id": "p1", "section": "s", "claims": [], "assertions": {}}]},
     "assertions 类型错"),
])
def test_d6_9_other_structural_damage_stays_loud(tmp_project, payload, why):
    """同一条裁决的其余形状（部分在修复前已经靠 KeyError 归一为 2，这里钉住它不许退化）。"""
    root = prepared(tmp_project)
    lock_path(root).unlink()
    write_json(assertions_path(root), payload)
    code, result = outline_gate()
    assert (code, result["execution_status"]) == (2, "error"), why


def test_d6_9_broken_assertion_item_is_an_execution_error(tmp_project):
    """断言少了 `assertion_id`：`% @A` 靠它定位，缺了就没法判归属。"""
    root = prepared(tmp_project)
    lock_path(root).unlink()
    doc = read_json(assertions_path(root))
    doc["paragraphs"][0]["assertions"][0].pop("assertion_id")
    write_json(assertions_path(root), doc)
    code, result = outline_gate()
    assert (code, result["execution_status"]) == (2, "error"), result
