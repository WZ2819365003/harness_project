"""`build_evidence_tex.py` → `paper/evidence.tex`（计划 §3.5 + §7-1 的宏语法）。

宏文本逐字对齐 `fixtures/synthetic/EXPECTED.md` 的「视图」表。
"""
from __future__ import annotations

import re
from pathlib import Path

from d2_helpers import build, patch_spec, run_script, tex_path

MACRO_RE = re.compile(r"\\expandafter\\def\\csname EV@(?P<key>[^@]+)@(?P<view>[^\\]+)\\endcsname\{(?P<body>.*)\}")


def macros(root: Path) -> dict[tuple[str, str], str]:
    text = tex_path(root).read_text(encoding="utf-8")
    return {(m["key"], m["view"]): m["body"] for m in MACRO_RE.finditer(text)}


def header_comment(root: Path) -> str:
    text = tex_path(root).read_text(encoding="utf-8")
    return text.split(r"\makeatletter")[0]


def build_tex(root: Path) -> dict[tuple[str, str], str]:
    build(root)
    code, _ = run_script("build_evidence_tex")
    assert code == 0
    return macros(root)


# ——————————————————— 合成夹具：宏文本逐字 ———————————————————

def test_macro_bodies_match_expected_md(tmp_project):
    root = tmp_project("synthetic")
    m = build_tex(root)
    assert m[("syn.mape.baseline", "default")] == "0.0875"
    assert m[("syn.mape.baseline", "decimal_4")] == "0.0875"
    assert m[("syn.mape.baseline", "percent_1")] == r"8.8\%"
    assert m[("syn.mape.current", "default")] == "0.0242"
    assert m[("syn.mape.current", "percent_1")] == r"2.4\%"
    assert m[("syn.mape.delta", "delta")] == "-0.0633"
    assert m[("syn.mape.pp", "decimal_2")] == "-6.33"
    assert m[("syn.rows", "int")] == "4"


def test_default_is_allowed_views_zero(tmp_project):
    """计划 §7-1：无参 = `default` = `allowed_views[0]`。"""
    root = tmp_project("synthetic")
    m = build_tex(root)
    assert m[("syn.mape.pp", "default")] == m[("syn.mape.pp", "decimal_2")] == "-6.33"
    assert m[("syn.rows", "default")] == m[("syn.rows", "int")] == "4"


def test_delta_view_has_no_unit_suffix_when_unit_is_empty(tmp_project):
    """`syn.mape.delta` 的 unit 是空串，所以不带 `~单位`（EXPECTED.md）。"""
    root = tmp_project("synthetic")
    assert build_tex(root)[("syn.mape.delta", "delta")] == "-0.0633"


def test_delta_view_is_only_generated_for_entries_with_a_baseline(tmp_project):
    root = tmp_project("synthetic")
    m = build_tex(root)
    assert ("syn.mape.current", "delta") not in m
    assert ("syn.rows", "delta") not in m
    assert ("syn.mape.delta", "delta") in m


def test_preamble_defines_ev_and_evd(tmp_project):
    root = tmp_project("synthetic")
    build_tex(root)
    text = tex_path(root).read_text(encoding="utf-8")
    assert r"\newcommand{\EV}[2][default]" in text
    assert r"\newcommand{\EVd}[1]{\EV[delta]{#1}}" in text
    assert text.rstrip().endswith(r"\makeatother")


def test_macros_are_regenerated_from_exact_value_not_from_raw_value(tmp_project):
    """`percent_1` 从未量化原值再量化：`0.024166…` → `2.4\\%`（不是 `0.0242 × 100` 再舍）。"""
    root = tmp_project("synthetic")
    assert build_tex(root)[("syn.mape.current", "percent_1")] == r"2.4\%"


# ——————————————————— 真实切片：pending / quarantined ———————————————————

def test_real_t1_delta_macro_carries_sign_and_unit(tmp_project):
    root = tmp_project("real_t1")
    m = build_tex(root)
    assert m[("t1.city_monthly.delta", "delta")] == "+0.392~分"
    assert m[("t1.city_monthly.delta", "decimal_3")] == "0.392"


def test_quarantined_keys_get_no_macro_at_all(tmp_project):
    """引用即编译错——这是最后一道防线（计划 §3.5）。"""
    root = tmp_project("real_t1")
    m = build_tex(root)
    for key in ("t1.abl.T1-02.platform_delta", "t1.abl.T1-20.offline_delta"):
        assert not [k for k in m if k[0] == key], key
    text = tex_path(root).read_text(encoding="utf-8")
    # 切片 2 §3A-A4：real_t1 加了 pending 键 t1.abl.T1-01.platform_delta（它照常有宏），
    # 所以这里只盯两条隔离键的前缀，不再用 `EV@t1.abl` 一刀切。
    for key in ("t1.abl.T1-02.platform_delta", "t1.abl.T1-20.offline_delta"):
        assert rf"\csname EV@{key}" not in text, key


def test_quarantined_keys_are_listed_with_their_reason(tmp_project):
    root = tmp_project("real_t1")
    build_tex(root)
    head = header_comment(root)
    assert "t1.abl.T1-02.platform_delta" in head and "不可复现" in head


def test_pending_keys_get_macros_but_are_listed_at_the_top(tmp_project):
    """用例 4-11：pending 能写进审阅稿，但必须在文件顶部亮明。"""
    root = tmp_project("real_t1")
    m = build_tex(root)
    assert ("t1.city_monthly.baseline", "decimal_3") in m
    head = header_comment(root)
    for key in ("t1.city_monthly.baseline", "t1.city_monthly.final", "t1.city_monthly.delta"):
        assert key in head, key


def test_synthetic_has_no_pending_or_quarantined_section_content(tmp_project):
    root = tmp_project("synthetic")
    build_tex(root)
    head = header_comment(root)
    assert head.count("（无）") == 2


def test_quarantine_propagates_into_macro_suppression(tmp_project):
    """用例 22-3：上游被隔离 → 派生也隔离 → 派生的宏也没了。"""
    root = tmp_project("synthetic")
    patch_spec(root, "syn.mape.baseline", status="quarantined", quarantine_reason="测试用隔离")
    m = build_tex(root)
    for key in ("syn.mape.baseline", "syn.mape.delta", "syn.mape.pp"):
        assert not [k for k in m if k[0] == key], key
    assert ("syn.mape.current", "default") in m


def test_build_evidence_tex_without_a_ledger_exits_2(tmp_project):
    tmp_project("synthetic")
    code, result = run_script("build_evidence_tex")
    assert code == 2 and result["execution_status"] == "error"


def test_tex_is_written_under_paper(tmp_project):
    root = tmp_project("real_t1")
    assert not (root / "paper").exists()
    build_tex(root)
    assert tex_path(root) == root / "paper" / "evidence.tex"
    assert tex_path(root).is_file()
