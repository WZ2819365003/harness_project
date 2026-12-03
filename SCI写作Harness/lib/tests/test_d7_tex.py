"""D7 修复轮 2 · 宏文件核验（Codex 实施审查第 2 轮问题 1）。

D6 给 `paper/evidence.tex` 加了逐宏比对，但比对走的是**解析回读**——
`MACRO_RE.search(line)` 不认注释，也不看公共宏定义。于是三条绕法都还是绿的：

1. 把展开值改错，再在文件末尾**注释掉一行原来的正确定义** —— 回读后一个宏名被两次赋值，
   后一次（注释里的那一份）赢，闸看到的是「正确值」。
2. 单独把序言里的 `\\EVd` 定义改成固定错误值 —— 宏名一个没少，展开值全错。
3. 往文件里追加 `\\renewcommand{\\EV}…` 之类**额外可执行内容** —— 回读根本不看它。

裁决（`docs/codex审查/实施_第2轮_裁决.md` 第 1 条）：改为**确定性整文件比对**——
用已核验台账渲染预期 `evidence.tex`，与磁盘逐行比，只允许 `% 生成时间：` 那一行不同；
多余/缺失/不同的行一律 `evidence_tex_mismatch`(block)。不再解析回读。
"""
from __future__ import annotations

import pytest

from d2_helpers import build, rules, run_script, tex_path
from evidence_kit import tex as T

DELTA_KEY = "t1.city_monthly.delta"
DELTA_MACRO = f"EV@{DELTA_KEY}@delta\\endcsname"


def built_with_tex(tmp_project, fixture: str = "real_t1"):
    root = tmp_project(fixture)
    build(root)
    code, _ = run_script("build_evidence_tex")
    assert code == 0
    return root


def _lines(root) -> list[str]:
    return tex_path(root).read_text(encoding="utf-8").split("\n")


def _write(root, lines: list[str]) -> None:
    tex_path(root).write_text("\n".join(lines), encoding="utf-8")


@pytest.mark.parametrize("target", ["review", "submission"])
def test_d7_1_freshly_generated_tex_is_still_clean(tmp_project, target):
    """正向：刚生成的整份文件与台账逐行一致 → 0，整文件比对不许误报。"""
    built_with_tex(tmp_project)
    code, result = run_script("check_ledger", ["--target", target])
    assert (code, rules(result)) == (0, []), result


def test_d7_1_commented_copy_of_the_correct_macro_masks_a_tampered_value(tmp_project):
    """问题 1 上半：改错展开值，再把**原来那行**当注释追加到末尾。

    回读把注释当定义，后写的赢 —— 盘上真正生效的是 `+9.999~分`，闸看到的却是 `+0.392~分`。
    """
    root = built_with_tex(tmp_project)
    lines = _lines(root)
    hit = [i for i, ln in enumerate(lines) if DELTA_MACRO in ln]
    assert len(hit) == 1, f"夹具变了，找不到唯一的 delta 宏行：{lines}"
    original = lines[hit[0]]
    lines[hit[0]] = T.macro_line(DELTA_KEY, "delta", "+9.999~分")
    lines.append("% " + original)
    _write(root, lines)

    code, result = run_script("check_ledger")
    assert code == 2, result
    hits = [f for f in result["findings"] if f["rule"] == "evidence_tex_mismatch"]
    assert hits and hits[0]["file"] == "paper/evidence.tex", result


def test_d7_1_tampered_preamble_definition_is_caught(tmp_project):
    """问题 1 下半：一个宏定义都不改，只把序言里的 `\\EVd` 改成固定错误值。

    `\\EVd{k}` 展开的是 `9.999`，每一处 delta 引用都错了，而逐宏回读一个问题都看不见。
    """
    root = built_with_tex(tmp_project)
    text = tex_path(root).read_text(encoding="utf-8")
    old = r"\newcommand{\EVd}[1]{\EV[delta]{#1}}"
    assert old in text, "夹具变了，序言里没有 \\EVd 定义"
    tex_path(root).write_text(text.replace(old, r"\newcommand{\EVd}[1]{9.999}"), encoding="utf-8")

    code, result = run_script("check_ledger")
    assert code == 2, result
    assert "evidence_tex_mismatch" in rules(result)


def test_d7_1_appended_executable_content_is_caught(tmp_project):
    """额外可执行内容：宏定义一行不少，末尾再 `\\renewcommand` 覆盖掉 `\\EV`。"""
    root = built_with_tex(tmp_project)
    text = tex_path(root).read_text(encoding="utf-8")
    tex_path(root).write_text(
        text + "\\renewcommand{\\EV}[2][default]{9.999}\n", encoding="utf-8"
    )
    code, result = run_script("check_ledger")
    assert code == 2, result
    assert "evidence_tex_mismatch" in rules(result)


def test_d7_1_generated_at_header_may_differ(tmp_project):
    """只有 `% 生成时间：` 那一行允许不同（裁决 1 明列的唯一豁免）。"""
    root = built_with_tex(tmp_project)
    lines = _lines(root)
    hit = [i for i, ln in enumerate(lines) if ln.startswith("% 生成时间：")]
    assert len(hit) == 1, lines
    lines[hit[0]] = "% 生成时间：2000-01-01T00:00:00"
    _write(root, lines)
    code, result = run_script("check_ledger")
    assert (code, rules(result)) == (0, []), result
