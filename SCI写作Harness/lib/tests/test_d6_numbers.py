"""D6 修复轮 · 正文数值闸（Codex 实施审查第 1 轮问题 8 / 13）。

问题 8：`check_numbers` 只数 `.tex` 文件个数。把 `experiments.tex` 清空（文件还在）→
`no_sections` 不命中、零个段落、零条 finding → 0、eligible=true，S5 submission 也 1、PASS。
「没有正文所以没问题」是最便宜的假绿。

问题 13：生成器给带 `baseline_id` 的键生成 `delta` 视图，`\\EVd{k}` 按宏定义就是
`\\EV[delta]{k}`；检查器却只认 `allowed_views`，于是等价写法被判 `view_not_allowed`。
这是**误阻断**：两个组件对「有效视图集合」有两套解释。
"""
from __future__ import annotations

import pytest

from d3_helpers import (
    findings_for,
    mutate_tex,
    numbers,
    prepared,
    rules,
    tex_path,
    write_tex,
)

TEX = "paper/sections/experiments.tex"


# ——————————————————— 问题 8：空正文 ———————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_d6_8_empty_tex_file_blocks(tmp_project, target):
    """问题 8 的原样复现：文件保留、内容清空。"""
    root = prepared(tmp_project)
    write_tex(root, "")
    code, result = numbers(target)
    assert code == 2, result
    assert "empty_section" in rules(result)
    assert result["publication_eligible"] is False


def test_d6_8_comment_only_tex_blocks(tmp_project):
    """只剩注释（包括 `% @P`）也没有正文——去注释后一个字都不剩。"""
    root = prepared(tmp_project)
    write_tex(root, "% @P exp.p1\n% @A a1\n% 待写\n")
    code, result = numbers()
    assert code == 2, result
    assert "empty_section" in rules(result)


def test_d6_8_tex_without_a_paragraph_marker_blocks(tmp_project):
    """有正文、没有 `% @P`：段落绑定无从谈起，写出来的段落没有授权范围。"""
    root = prepared(tmp_project)
    write_tex(root, "The current model performs well on the synthetic set.\n")
    code, result = numbers()
    assert code == 2, result
    assert "empty_section" in rules(result)
    assert findings_for(result, "empty_section")[0]["file"] == TEX


def test_d6_8_legal_snippet_is_not_flagged_as_empty(tmp_project):
    """正向：合法片段有 `% @P` 也有正文 → 一条 `empty_section` 都不许有。"""
    prepared(tmp_project)
    code, result = numbers()
    assert (code, result["findings"]) == (0, []), result


# ——————————————————— 问题 13：等价视图写法 ———————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_d6_13_ev_delta_is_equivalent_to_evd(tmp_project, target):
    """问题 13 的原样复现：`\\EVd{k}` 换成等价的 `\\EV[delta]{k}` → 现状是 `view_not_allowed`。"""
    root = prepared(tmp_project)
    mutate_tex(root, r"\EVd{syn.mape.delta}", r"\EV[delta]{syn.mape.delta}")
    code, result = numbers(target)
    assert (code, result["findings"]) == (0, []), result


def test_d6_13_explicit_default_view_is_allowed(tmp_project):
    """`\\EV[default]{k}` 与 `\\EV{k}` 也是同一个宏——有效视图集合由台账单一函数给出。"""
    root = prepared(tmp_project)
    mutate_tex(root, r"\EV{syn.mape.current}", r"\EV[default]{syn.mape.current}")
    code, result = numbers()
    assert (code, result["findings"]) == (0, []), result


def test_d6_13_delta_view_still_needs_a_baseline(tmp_project):
    """不能矫枉过正：没有 `baseline_id` 的键，`\\EV[delta]{k}` 照旧阻断（宏根本不存在）。"""
    from d3_helpers import patch_lock_assertion, append_tex

    root = prepared(tmp_project)
    patch_lock_assertion(root, "a1", evidence_keys=[
        "syn.mape.delta", "syn.mape.current", "syn.mape.baseline", "syn.mape.pp", "syn.rows",
    ])
    append_tex(root, r"The set has \EV[delta]{syn.rows} days.")
    code, result = numbers()
    assert code == 2, result
    assert findings_for(result, "view_not_allowed")[0]["extra"]["view"] == "delta"


def test_d6_13_generator_and_checker_share_the_view_set(tmp_project):
    """生成器与检查器必须读同一份有效视图集合——两套解释就会出现等价写法判决不同。"""
    from evidence_kit import ledger as L
    from evidence_kit import tex as T
    from d2_helpers import build, entry_of

    root = prepared(tmp_project)
    doc = build(root)
    for entry in doc["entries"]:
        assert T.entry_views(entry) == L.allowed_view_names(entry), entry["key"]
    delta = entry_of(doc, "syn.mape.delta")
    assert "delta" in L.allowed_view_names(delta)
    assert "delta" not in L.allowed_view_names(entry_of(doc, "syn.rows"))
