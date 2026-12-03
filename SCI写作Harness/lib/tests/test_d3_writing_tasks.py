"""`build_writing_tasks.py` 与 `build_claim_index.py`（计划 §3.6 / §8）。

任务卡是**冷启动、自包含**的：子代理只读这张卡。所以测试盯两件事——
① 模板槽位一个不剩（留着 `{{…}}` 等于发了半张卡）；② 卡上有子代理写这一节需要的全部料。
"""
from __future__ import annotations

import json

import pytest

from d3_helpers import (
    card_path,
    load_json,
    lock_path,
    make_pending,
    prepared,
    quarantine,
    rules,
    run_script,
    tex_path,
)


# ——————————————————— 任务卡 ———————————————————

def test_card_is_written_per_section(tmp_project):
    root = prepared(tmp_project)
    code, result = run_script("build_writing_tasks")
    assert code == 1 and rules(result) == ["claims_not_frozen"]   # 合成夹具还没冻主张表
    assert card_path(root).is_file()


def test_card_has_no_unfilled_placeholders(tmp_project):
    root = prepared(tmp_project)
    run_script("build_writing_tasks")
    text = card_path(root).read_text(encoding="utf-8")
    assert "{{" not in text and "}}" not in text


def test_card_carries_everything_the_subagent_needs(tmp_project):
    root = prepared(tmp_project)
    run_script("build_writing_tasks")
    text = card_path(root).read_text(encoding="utf-8")
    for needed in (
        "exp.p1",                       # 段落清单
        "a1",                           # 断言 id
        "syn.mape.delta",               # 授权键
        "-0.0633",                      # 台账值（raw_value，先算后舍）
        "lower",                        # better
        "改善",                          # 方向词口径
        "C_syn",                        # 主张切片
        "% @P",                         # 输出格式硬规矩
        "ignored_inline_authorization", # 行内授权无效
        "IEEEtran",                     # 期刊画像
    ):
        assert needed in text, needed
    assert "本切片未实施" in text        # 未实施的槽位写明，不留空


def test_card_marks_pending_keys(tmp_project):
    root = prepared(tmp_project)
    make_pending(root, "syn.mape.baseline")
    run_script("build_writing_tasks")
    text = card_path(root).read_text(encoding="utf-8")
    assert "pending 键" in text and "syn.mape.baseline" in text


def test_card_uses_the_frozen_claims_when_present(tmp_project):
    root = prepared(tmp_project)
    run_script("build_claim_lock")
    code, result = run_script("build_writing_tasks")
    assert (code, rules(result)) == (0, [])
    text = card_path(root).read_text(encoding="utf-8")
    assert load_json(root / "config" / "claims.lock.json")["sha256"][:16] in text


def test_unknown_section_is_an_execution_error(tmp_project):
    prepared(tmp_project)
    code, result = run_script("build_writing_tasks", ["--section", "nope"])
    assert (code, result["execution_status"]) == (2, "error")


def test_missing_lock_is_an_execution_error(tmp_project):
    """任务卡的料只能来自**授权源**：没有 lock 就没有卡，不许退回工作副本凑合。"""
    root = prepared(tmp_project)
    lock_path(root).unlink()
    code, result = run_script("build_writing_tasks")
    assert (code, result["execution_status"]) == (2, "error")


def test_quarantined_key_is_visible_on_the_card(tmp_project):
    """被隔离的键仍然列在卡上（否则子代理不知道为什么不能用），但台账状态要看得见。"""
    root = prepared(tmp_project)
    quarantine(root, "syn.mape.pp", reason="测试隔离")
    run_script("build_writing_tasks")
    assert "syn.mape.pp" in card_path(root).read_text(encoding="utf-8")


# ——————————————————— 主张落点索引 ———————————————————

def index_path(root):
    return root / "build" / "claim_locations.json"


def test_claim_index_shape(tmp_project):
    root = prepared(tmp_project)
    code, _ = run_script("build_claim_index")
    assert code == 0
    index = load_json(index_path(root))
    assert index == {
        "C_syn": [
            {
                "section": "experiments",
                "paragraph_id": "exp.p1",
                "file": "paper/sections/experiments.tex",
                "line": 3,
            }
        ]
    }


def test_claim_index_is_stable_across_rebuilds(tmp_project):
    """它是 `rebuildable_indexes` 里的可重建索引：重建两次必须逐字节一致，
    否则「重生成不触发 STALE」这条（用例 9-4）就靠不住。"""
    root = prepared(tmp_project)
    run_script("build_claim_index")
    first = index_path(root).read_bytes()
    run_script("build_claim_index")
    assert index_path(root).read_bytes() == first


def test_claim_index_skips_paragraphs_outside_the_lock(tmp_project):
    """不在授权源里的段跳过——那是 `check_numbers` 的 `unknown_paragraph` 该报的事。"""
    root = prepared(tmp_project)
    text = tex_path(root).read_text(encoding="utf-8").replace("% @P exp.p1", "% @P exp.p9")
    tex_path(root).write_text(text, encoding="utf-8")
    code, _ = run_script("build_claim_index")
    assert code == 0
    assert load_json(index_path(root)) == {}


def test_claim_index_collects_every_file(tmp_project):
    """多个 `.tex`、同一条主张 → 多个落点，按 (file, line) 排序。"""
    root = prepared(tmp_project)
    (root / "paper" / "sections" / "aaa.tex").write_text(
        "% @P exp.p1\n% @A a1\nAnother paragraph with \\EV{syn.mape.delta}.\n", encoding="utf-8"
    )
    run_script("build_claim_index")
    locs = load_json(index_path(root))["C_syn"]
    assert [loc["file"] for loc in locs] == [
        "paper/sections/aaa.tex", "paper/sections/experiments.tex",
    ]


def test_claim_index_needs_the_lock(tmp_project):
    root = prepared(tmp_project)
    lock_path(root).unlink()
    code, result = run_script("build_claim_index")
    assert (code, result["execution_status"]) == (2, "error")
