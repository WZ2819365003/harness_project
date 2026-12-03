"""D6 修复轮 · 宏文件内容核验（Codex 实施审查第 1 轮问题 4）。

问题 4：`paper/evidence.tex` 一旦生成，展开值就没有任何一道闸核过内容。
把 `+0.392~分` 手改成 `+9.999~分` 之后重跑 S1→S5，全绿。
指纹只发现「变了」，发现不了「变得对不对」。

裁决：`check_ledger` 若 `paper/evidence.tex` 存在，用**已核验台账**渲染预期宏逐条比对
→ `evidence_tex_mismatch`(block)；生成仍由 `build_evidence_tex` 负责（闸只读）。
"""
from __future__ import annotations

import pytest

from d2_helpers import build, rules, run_script, tex_path


def built_with_tex(tmp_project, fixture: str = "real_t1"):
    root = tmp_project(fixture)
    build(root)
    code, _ = run_script("build_evidence_tex")
    assert code == 0
    return root


@pytest.mark.parametrize("target", ["review", "submission"])
def test_d6_4_freshly_generated_tex_is_clean(tmp_project, target):
    """正向：刚生成的宏文件与台账一致 → 0，不许误报。"""
    built_with_tex(tmp_project)
    code, result = run_script("check_ledger", ["--target", target])
    assert (code, rules(result)) == (0, []), result


def test_d6_4_hand_edited_macro_body_is_caught(tmp_project):
    """问题 4 的原样复现：把 delta 展开值 `0.392` 改成 `9.999`。"""
    root = built_with_tex(tmp_project)
    p = tex_path(root)
    text = p.read_text(encoding="utf-8")
    assert "{+0.392~分}" in text, "夹具变了，变异没生效"
    p.write_text(text.replace("{+0.392~分}", "{+9.999~分}"), encoding="utf-8")
    code, result = run_script("check_ledger")
    assert code == 2, result
    hits = [f for f in result["findings"] if f["rule"] == "evidence_tex_mismatch"]
    assert hits and hits[0]["file"] == "paper/evidence.tex"
    assert hits[0]["extra"]["key"] == "t1.city_monthly.delta"


def test_d6_4_deleted_macro_is_caught(tmp_project):
    """少一个宏也是不一致：正文引用它会在编译期才炸，闸要更早看见。"""
    root = built_with_tex(tmp_project)
    p = tex_path(root)
    lines = [
        ln for ln in p.read_text(encoding="utf-8").split("\n")
        if "EV@t1.city_monthly.final@decimal_3" not in ln
    ]
    p.write_text("\n".join(lines), encoding="utf-8")
    code, result = run_script("check_ledger")
    assert code == 2, result
    assert "evidence_tex_mismatch" in rules(result)


def test_d6_4_macro_for_a_quarantined_key_is_caught(tmp_project):
    """隔离条目**不得**有宏——手加回来就是绕过最后一道防线。"""
    root = built_with_tex(tmp_project)
    p = tex_path(root)
    text = p.read_text(encoding="utf-8").replace(
        r"\makeatother",
        "\\expandafter\\def\\csname EV@t1.abl.T1-02.platform_delta@decimal_3\\endcsname{0.223}\n"
        r"\makeatother",
    )
    p.write_text(text, encoding="utf-8")
    code, result = run_script("check_ledger")
    assert code == 2, result
    assert "evidence_tex_mismatch" in rules(result)


def test_d6_4_missing_tex_is_not_reported(tmp_project):
    """还没生成宏文件（S1 进行中）不该报——那是 `product_missing` 的事，不是台账的事。"""
    root = tmp_project("real_t1")
    build(root)
    assert not tex_path(root).exists()
    code, result = run_script("check_ledger")
    assert (code, rules(result)) == (0, []), result
