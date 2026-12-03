"""§10/§11 tokenize_numbers.py 的 CLI 测试。

夹具全用抽象量名（`a`、`b.c`、`dup.a`/`dup.b`、`note.x`），不含任何行业词——
本工具是机制层脚本，测试也不能给它喂行业语料。

做法：每条用例现造一个最小项目目录（`config/算例结果.json` + `草稿/`），用
`PATENT_PROJECT` 环境变量钉住（不碰真实项目、不进 `projects/`），再用
`subprocess` 跑真实 CLI——这是本仓库 `lib/tests/test_cli_smoke.py` 已验证过的
做法：`import` 后调函数会漏掉 `main()`/参数解析层面的 bug（该文件开头就是一次
真实事故复盘）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "lib" / "scripts" / "tokenize_numbers.py"

RESULT_FIXTURE = {
    "量": {
        "a": {"类型": "常量", "值": 0.97, "显示": "0.97", "单位": "", "格式": ".2f"},
        "b.c": {"类型": "派生", "值": 26.02, "显示": "26.02", "单位": "x", "格式": ".2f"},
        "eff.x": {"类型": "声明", "值": "22.6%", "显示": "22.6%"},
        "dup.a": {"类型": "常量", "值": 5, "显示": "5"},
        "dup.b": {"类型": "派生", "值": 5, "显示": "5"},
        "note.x": {"类型": "文本", "值": "12"},
        "neg.a": {"类型": "常量", "值": -3.2, "显示": "-3.2"},
    }
}


def run(*args: str, project: Path, timeout: int = 30) -> tuple[int, str]:
    env = os.environ.copy()
    env["PATENT_PROJECT"] = str(project)
    r = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True, text=True, cwd=str(ROOT), env=env, timeout=timeout,
    )
    return r.returncode, r.stdout + r.stderr


def _make_project(tmp_path: Path, draft_text: str, result: dict | None = None,
                   filename: str = "06_x.md") -> Path:
    proj = tmp_path / "project"
    (proj / "config").mkdir(parents=True)
    (proj / "草稿").mkdir(parents=True)
    (proj / "config" / "算例结果.json").write_text(
        json.dumps(RESULT_FIXTURE if result is None else result, ensure_ascii=False),
        encoding="utf-8",
    )
    (proj / "草稿" / filename).write_text(draft_text, encoding="utf-8")
    return proj


# ─────────────────────────── --help / 无算例结果 no-op ───────────────────────────

def test_help_exits_zero(tmp_path):
    code, out = run("--help", project=tmp_path)
    assert code == 0
    assert "usage" in out.lower()


def test_no_result_json_is_noop(tmp_path):
    proj = tmp_path / "project"
    (proj / "config").mkdir(parents=True)
    (proj / "草稿").mkdir(parents=True)
    (proj / "草稿" / "01_x.md").write_text("正文", encoding="utf-8")
    code, out = run(project=proj)
    assert code == 0
    assert "未启用算例模型" in out


# ─────────────────────────── 数字词元边界 ───────────────────────────

def test_boundary_does_not_match_inside_longer_number(tmp_path):
    """0.97 不应命中 0.9700 内部——0.9700 要整体不匹配（未登记该显示值）。"""
    proj = _make_project(tmp_path, "样本值 0.97，另一处 0.9700，还有 10.97 也不该命中。\n")
    code, out = run("--report", project=proj)
    assert code == 0
    assert "替换 1 处" in out
    assert "0.9700" in out  # 出现在"未匹配"清单里，说明没被当成 0.97 命中
    assert "10.97" in out


def test_result_text(tmp_path):
    proj = _make_project(tmp_path, "值为0.97。\n")
    code, out = run("--write", project=proj)
    assert code == 0
    written = (proj / "草稿" / "源" / "06_x.md").read_text(encoding="utf-8")
    assert written == "值为{{a}}。\n"


def test_percent_value_matches_whole_token(tmp_path):
    proj = _make_project(tmp_path, "效果提升至22.6%，显著。\n")
    code, out = run("--write", project=proj)
    assert code == 0
    written = (proj / "草稿" / "源" / "06_x.md").read_text(encoding="utf-8")
    assert "{{eff.x}}" in written
    assert "22.6%" not in written


def test_leading_sign_stays_outside_token(tmp_path):
    """算例结果里 -3.2 按带符号的显示值建索引；正文里「-3.2」整体（含符号）换成 {{键}}，
    而「1-3.2」里的 3.2 是二元减法的右操作数，不命中带符号量。"""
    proj = _make_project(tmp_path, "温度为-3.2度，差值 1-3.2 不是负数。\n")
    code, out = run("--write", project=proj)
    assert code == 0
    written = (proj / "草稿" / "源" / "06_x.md").read_text(encoding="utf-8")
    # 带符号量只命中「符号+数字」（符号前不是数字），二元减号后的 3.2 不动
    assert written == "温度为{{neg.a}}度，差值 1-3.2 不是负数。\n"


def test_text_type_value_can_match(tmp_path):
    proj = _make_project(tmp_path, "编号为12。\n")
    code, out = run("--write", "--allow-small-ints", project=proj)
    assert code == 0
    written = (proj / "草稿" / "源" / "06_x.md").read_text(encoding="utf-8")
    assert "{{note.x}}" in written


# ─────────────────────────── 跳过规则 ───────────────────────────

def test_skips_table_block_formula_image_heading_and_math(tmp_path):
    draft = (
        "# 标题里的0.97不该动\n"
        "\n"
        "正文里的0.97应该被替换。\n"
        "\n"
        "[TABLE: 某表]\n"
        "| 项目 | 值 |\n"
        "|---|---|\n"
        "| 置信度 | 0.97 |\n"
        "\n"
        "[FORMULA: x=0.97+1]\n"
        "\n"
        "[IMAGE: 附图。提示词里的0.97也不该动 | 图名]\n"
        "\n"
        "行内数学 $y=0.97$ 不该动。\n"
    )
    proj = _make_project(tmp_path, draft)
    code, out = run("--write", project=proj)
    assert code == 0
    written = (proj / "草稿" / "源" / "06_x.md").read_text(encoding="utf-8")
    assert "{{a}}" in written
    # 只应替换正文那一处；其余五处 0.97（标题/表格/公式/图片提示词/行内数学）原样保留
    assert written.count("0.97") == 5
    assert written.count("{{a}}") == 1
    # 草稿原文件必须保持原样，不能被本工具动过
    original = (proj / "草稿" / "06_x.md").read_text(encoding="utf-8")
    assert original == draft


def test_never_writes_source_dir_in_report_mode(tmp_path):
    proj = _make_project(tmp_path, "值为0.97。\n")
    code, out = run("--report", project=proj)
    assert code == 0
    assert not (proj / "草稿" / "源").exists()


def test_idempotent_skips_existing_placeholder(tmp_path):
    """已经是 {{a}} 的地方不会被当成裸数字二次处理（防御性：保证工具可重复跑）。"""
    proj = _make_project(tmp_path, "值为{{a}}，另一处仍是裸数字0.97。\n")
    code, out = run("--write", project=proj)
    assert code == 0
    written = (proj / "草稿" / "源" / "06_x.md").read_text(encoding="utf-8")
    assert written == "值为{{a}}，另一处仍是裸数字{{a}}。\n"


# ─────────────────────────── 歧义消解 ───────────────────────────

def test_ambiguous_value_reported_and_left_untouched_without_prefer(tmp_path):
    proj = _make_project(tmp_path, "数量为5。\n")
    code, out = run("--report", "--allow-small-ints", project=proj)
    assert code == 0
    assert "歧义" in out
    assert "dup.a" in out and "dup.b" in out


def test_ambiguous_value_resolved_with_prefer(tmp_path):
    proj = _make_project(tmp_path, "数量为5。\n")
    code, out = run("--write", "--allow-small-ints", "--prefer", "dup.a", project=proj)
    assert code == 0
    written = (proj / "草稿" / "源" / "06_x.md").read_text(encoding="utf-8")
    assert "{{dup.a}}" in written


def test_prefer_tries_in_given_order(tmp_path):
    """第一个前缀筛不出唯一候选（这里两个候选都不匹配 dup.z），第二个前缀命中。"""
    proj = _make_project(tmp_path, "数量为5。\n")
    code, out = run("--write", "--allow-small-ints", "--prefer", "dup.z", "--prefer", "dup.b", project=proj)
    assert code == 0
    written = (proj / "草稿" / "源" / "06_x.md").read_text(encoding="utf-8")
    assert "{{dup.b}}" in written


# ─────────────────────────── --keys-only ───────────────────────────

def test_keys_only_restricts_matching(tmp_path):
    proj = _make_project(tmp_path, "值为26.02，另一处0.97。\n")
    code, out = run("--report", "--keys-only", "b.", project=proj)
    assert code == 0
    assert "替换 1 处" in out
    assert "0.97" in out  # 被排除在索引外，落进"未匹配"


# ─────────────────────────── 未匹配 / 未登记的数字 ───────────────────────────

def test_unregistered_number_left_untouched_and_reported(tmp_path):
    proj = _make_project(tmp_path, "无关数字1234不该被替换。\n")
    code, out = run("--report", project=proj)
    assert code == 0
    assert "替换 0 处" in out
    assert "1234" in out


# ─────────────────────────── 找不到文件 ───────────────────────────

def test_missing_explicit_file_is_error(tmp_path):
    proj = _make_project(tmp_path, "值为0.97。\n")
    code, out = run("不存在.md", project=proj)
    assert code == 1
    assert "找不到" in out


def test_no_default_draft_files_is_error(tmp_path):
    proj = tmp_path / "project"
    (proj / "config").mkdir(parents=True)
    (proj / "草稿").mkdir(parents=True)
    (proj / "config" / "算例结果.json").write_text(
        json.dumps(RESULT_FIXTURE, ensure_ascii=False), encoding="utf-8")
    # 草稿/ 下没有任何 NN_*.md
    code, out = run(project=proj)
    assert code == 1
    assert "找不到草稿文件" in out


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
