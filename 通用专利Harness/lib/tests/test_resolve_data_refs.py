"""数据引用解析（resolve_data_refs.py）+ 写后闸 / 终审门禁的 `{{` 判据。

夹具全用抽象量名（a、b.c、t、表甲），不含任何行业词。
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[2]
SCRIPTS = HARNESS / "lib" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import resolve_data_refs as rdr  # noqa: E402

QTY = {
    "a": {"类型": "常量", "值": 1.23456, "显示": "1.23", "单位": "", "格式": ".2f"},
    "b.c": {"类型": "派生", "值": 26.0, "显示": "26.00", "单位": "kg", "格式": ".2f",
            "表达式": "a*x", "出处": "效果统计"},
    "t": {"类型": "文本", "值": "档一", "显示": "档一"},
    "d": {"类型": "声明", "值": "12.5%", "显示": "12.5%", "出处": "示意统计值"},
}

FACT_SHEET = """# 事实表

[TABLE: 表甲]

| 行 | x | y |
|---|---|---|
| r1 | 1.00 | 2.00 |

单位说明：x、y 无量纲。

[TABLE: 表乙]
| k | v |
|---|---|
| p | 9 |
"""


def make_project(root: Path, *, sources: dict | None = None, results: bool = True,
                 fact_sheet: bool = True) -> Path:
    cfg = root / "config"
    cfg.mkdir(parents=True, exist_ok=True)
    (root / "草稿").mkdir(exist_ok=True)
    model = cfg / "算例模型.json"
    model.write_text(json.dumps({"版本": 1, "参数": {}}, ensure_ascii=False), encoding="utf-8")
    if results:
        res = {"模型指纹": hashlib.sha256(model.read_bytes()).hexdigest(),
               "量": QTY, "表": {"表甲": {}, "表丙": {}}}
        (cfg / "算例结果.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    if fact_sheet:
        (cfg / "实施例数据事实表.md").write_text(FACT_SHEET, encoding="utf-8")
    if sources is not None:
        src = root / "草稿" / "源"
        src.mkdir(parents=True, exist_ok=True)
        for name, text in sources.items():
            (src / name).write_text(text, encoding="utf-8")
    return root


# ---------------------------------------------------------------- 纯函数

def test_token_default_display_and_format_spec():
    out, rep = rdr.resolve_text("甲为{{a}}，精确值{{a|.3f}}，乙为{{ b.c }}，显式{{a|显示}}。", QTY, {})
    assert out == "甲为1.23，精确值1.235，乙为26.00，显式1.23。"
    assert rep["替换数"] == 4 and rep["键"] == ["a", "b.c"] and not rep["错误"]


def test_text_quantity_resolves_to_string_and_rejects_numeric_spec():
    out, rep = rdr.resolve_text("落在{{t}}；{{t|.2f}}", QTY, {})
    assert out.startswith("落在档一；")
    assert "{{t|.2f}}" in out
    assert [e["类别"] for e in rep["错误"]] == ["格式非法"]


def test_bad_format_spec_on_number_is_reported():
    _, rep = rdr.resolve_text("{{a|.3q}}", QTY, {})
    assert rep["错误"][0]["类别"] == "格式非法"


def test_undefined_key_is_reported_with_line_and_kept_verbatim():
    out, rep = rdr.resolve_text("第一行\n值为{{zz.q}}。\n", QTY, {})
    assert "{{zz.q}}" in out
    e = rep["错误"][0]
    assert e["类别"] == "未定义键" and e["行"] == 2 and "zz.q" in e["内容"]


def test_tokens_inside_formula_are_resolved():
    out, _ = rdr.resolve_text("[FORMULA: y = {{a}} \\times {{b.c}}]", QTY, {})
    assert out == "[FORMULA: y = 1.23 \\times 26.00]"


def test_parse_fact_tables_blank_line_optional():
    t = rdr.parse_fact_tables(FACT_SHEET)
    assert set(t) == {"表甲", "表乙"}
    assert t["表甲"][0].startswith("| 行 |") and len(t["表甲"]) == 3
    assert "单位说明" not in "\n".join(t["表甲"])


def test_table_block_replaced_whole_and_unknown_table_kept():
    tables = rdr.parse_fact_tables(FACT_SHEET)
    src = ("如下表所示。\n[TABLE: 表甲]\n\n| 占位 |\n|---|\n后文{{a}}。\n"
           "[TABLE: 自建表]\n| m | n |\n|---|---|\n| {{a}} | 1 |\n")
    out, rep = rdr.resolve_text(src, QTY, tables, {"表甲"})
    lines = out.splitlines()
    i = lines.index("[TABLE: 表甲]")
    assert lines[i + 1] == ""                       # 标记与表格行之间保留空行
    assert lines[i + 2:i + 5] == tables["表甲"]
    assert "| 占位 |" not in out
    assert "后文1.23。" in out
    assert "[TABLE: 自建表]" in out and "| 1.23 | 1 |" in out
    assert rep["表"] == ["表甲"] and rep["自建表"] == ["自建表"] and not rep["错误"]


def test_table_in_results_but_missing_from_fact_sheet_is_error():
    _, rep = rdr.resolve_text("[TABLE: 表丙]\n| x |\n|---|\n", QTY,
                              rdr.parse_fact_tables(FACT_SHEET), {"表甲", "表丙"})
    assert [e["类别"] for e in rep["错误"]] == ["事实表缺表"]


# ---------------------------------------------------------------- 项目级

def test_noop_without_source_dir(tmp_path, capsys):
    root = make_project(tmp_path)
    (root / "草稿" / "05_x.md").write_text("原稿\n", encoding="utf-8")
    assert rdr.run(root, "write") == 0
    assert "no-op" in capsys.readouterr().out
    assert (root / "草稿" / "05_x.md").read_text(encoding="utf-8") == "原稿\n"
    assert not (root / "config" / "数据引用日志.json").exists()


def test_noop_without_results_when_sources_have_no_tokens(tmp_path):
    root = make_project(tmp_path, results=False, sources={"05_x.md": "纯文字\n"})
    assert rdr.run(root, "check") == 0
    assert rdr.run(root, "write") == 0
    assert not (root / "草稿" / "05_x.md").exists()


def test_tokens_without_results_is_error(tmp_path):
    root = make_project(tmp_path, results=False, sources={"05_x.md": "值{{a}}\n"})
    assert rdr.run(root, "check") == 1


def test_write_resolves_and_logs_without_markers(tmp_path):
    src = "## 6.实施例\n\n如下表所示。\n\n[TABLE: 表甲]\n| x |\n|---|\n\n结果为{{b.c}}。\n"
    root = make_project(tmp_path, sources={"06_y.md": src})
    assert rdr.run(root, "check") == 0          # 成稿还没生成：只提示，不阻断
    assert rdr.run(root, "write") == 0
    out = (root / "草稿" / "06_y.md").read_text(encoding="utf-8")
    assert "{{" not in out and "结果为26.00。" in out and "| r1 | 1.00 | 2.00 |" in out
    assert "resolve" not in out and "数据引用" not in out     # 成稿不留解析标记
    log = json.loads((root / "config" / "数据引用日志.json").read_text(encoding="utf-8"))
    rec = log["文件"]["06_y.md"]
    assert rec["键"] == ["b.c"] and rec["表"] == ["表甲"] and rec["替换数"] == 2
    # 幂等：再跑一次不拒绝覆盖
    assert rdr.run(root, "write") == 0
    assert rdr.run(root, "check") == 0


def test_write_reports_unresolved_and_leaves_token(tmp_path, capsys):
    root = make_project(tmp_path, sources={"05_x.md": "a\n值{{nope}}\n"})
    assert rdr.run(root, "write") == 1
    out = capsys.readouterr().out
    assert "草稿/源/05_x.md:2" in out and "未定义键" in out
    assert "{{nope}}" in (root / "草稿" / "05_x.md").read_text(encoding="utf-8")


def test_stale_results_block_check(tmp_path, capsys):
    root = make_project(tmp_path, sources={"05_x.md": "值{{a}}\n"})
    (root / "config" / "算例模型.json").write_text('{"版本": 1, "参数": {"k": {"值": 2}}}',
                                                 encoding="utf-8")
    assert rdr.run(root, "check") == 1
    assert "STALE" in capsys.readouterr().out


def test_write_refuses_to_clobber_hand_edited_draft(tmp_path):
    root = make_project(tmp_path, sources={"05_x.md": "值{{a}}\n"})
    assert rdr.run(root, "write") == 0
    target = root / "草稿" / "05_x.md"
    target.write_text("值1.23\n[IMAGE: 附图。手工补的图 | 图甲]\n", encoding="utf-8")
    assert rdr.run(root, "write") == 1
    assert "[IMAGE:" in target.read_text(encoding="utf-8")
    assert rdr.run(root, "write", force=True) == 0
    assert target.read_text(encoding="utf-8") == "值1.23\n"


def _cli(*args, project: Path):
    env = dict(os.environ, PATENT_PROJECT=str(project))
    r = subprocess.run([sys.executable, str(SCRIPTS / "resolve_data_refs.py"), *args],
                       capture_output=True, text=True, env=env, cwd=str(HARNESS))
    return r.returncode, r.stdout + r.stderr


def test_cli_help_and_noop(tmp_path):
    rc, out = _cli("--help", project=tmp_path)
    assert rc == 0 and "--write" in out
    make_project(tmp_path)
    rc, out = _cli(project=tmp_path)
    assert rc == 0 and "no-op" in out


def test_cli_write_then_check(tmp_path):
    make_project(tmp_path, sources={"05_x.md": "值{{a|.3f}}\n"})
    assert _cli("--write", project=tmp_path)[0] == 0
    assert (tmp_path / "草稿" / "05_x.md").read_text(encoding="utf-8") == "值1.235\n"
    rc, out = _cli("--check", project=tmp_path)
    assert rc == 0, out


# ---------------------------------------------------------------- 下游闸门

def test_check_draft_scope_flags_unresolved_ref_at_every_stage():
    import check_draft_scope as cds

    text = "## 6.实施例\n\n结果为{{b.c}}。\n"
    for stage in ("text", "visual", "final"):
        codes = [f["code"] for f in cds.check(text, stage=stage)]
        assert "unresolved_data_ref" in codes, stage
    hit = cds._check_unresolved_data_ref(text)
    assert len(hit) == 1 and hit[0]["line"] == 3 and hit[0]["level"] == "ERROR"
    assert not cds._check_unresolved_data_ref("## 6.实施例\n\n结果为 26.00。\n")


def test_verify_patent_placeholder_pattern_catches_double_brace():
    import verify_patent as vp

    assert r"\{\{" in vp.PLACEHOLDER_PATTERNS
    errs = vp._placeholders("正文\n结果为{{b.c}}。\n")
    assert errs and "L2" in errs[0]
