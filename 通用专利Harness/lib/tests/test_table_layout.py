"""表格版式估算（table_layout.py）与 check_table_headers.py --md。

夹具全用抽象表名/量名（表甲、量A、x），不含任何行业词。
与 generate_docx.js 的一致性：直接从 JS 源码抠出 dispLen / allocColWidths 用 node 跑，逐项比对。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HARNESS = Path(__file__).resolve().parents[2]
SCRIPTS = HARNESS / "lib" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import table_layout as tl  # noqa: E402


def _md_table(name: str, header: list[str], rows: list[list[str]]) -> str:
    L = [f"[TABLE: {name}]", "", "| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    L += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(L) + "\n"


LONG8 = _md_table("表甲", [f"第{i}个相当冗长的量的名称" for i in range(8)],
                  [[str(i + j) for i in range(8)] for j in range(3)])
SHORT3 = _md_table("表乙", ["组", "量A $x$", "$y_{1}$"], [["g1", "1.00", "2.00"], ["g2", "3.00", "4.00"]])


# ─── 基础函数 ────────────────────────────────────────────────────────────────

def test_disp_len():
    assert tl.disp_len("中a（") == 5
    assert tl.disp_len("ab1") == 3
    assert tl.disp_len("，。") == 4


def test_rendered_text_formula_approx():
    assert tl.rendered_text("$G_{T,t}$") == "GT,t"
    assert tl.rendered_text("$\\lambda$") == "x"                  # 希腊字母按一个字位
    assert tl.rendered_text("$\\mathrm{max}$") == "max"           # 字体命令不占位
    assert tl.rendered_text("**量A**（m）") == "量A（m）"


def test_content_width_matches_preset():
    preset = json.loads((HARNESS / "assets" / "presets" / "交底书.json").read_text(encoding="utf-8"))
    assert tl.CONTENT_WIDTH == int(preset["页面"]["版心宽cm"] * 567 + 0.5)


@pytest.mark.parametrize("h,b", [
    ([2, 4, 6], [3, 10, 2]),
    ([20] * 8, [2] * 8),
    ([30, 2, 2, 50, 4], [40, 1, 1, 1, 60]),
    ([1], [1]),
])
def test_alloc_sums_to_width(h, b):
    w = tl.alloc_col_widths(h, b)
    assert sum(w) == tl.CONTENT_WIDTH and len(w) == len(h)


# ─── 与 generate_docx.js 逐项一致 ────────────────────────────────────────────

def _js_snippet() -> str:
    src = (SCRIPTS / "generate_docx.js").read_text(encoding="utf-8")
    disp = re.search(r"const dispLen = \(s\) => \{.*?\n\};", src, re.S).group(0)
    unit = re.search(r"const DXA_PER_UNIT = .*?;", src).group(0)
    need = re.search(r"const headerNeedDxa = .*?;", src).group(0)
    alloc = re.search(r"function allocColWidths\(.*?\n\}", src, re.S).group(0)
    return "\n".join([disp, unit, need, alloc])


@pytest.mark.skipif(shutil.which("node") is None, reason="node 不可用")
def test_parity_with_generate_docx_js():
    cases_alloc = [
        [[2, 4, 6], [3, 10, 2]],
        [[20] * 8, [2] * 8],
        [[30, 2, 2, 50, 4], [40, 1, 1, 1, 60]],
        [[8, 8, 8, 8, 8, 8, 8, 8, 8, 8], [3, 30, 3, 3, 3, 3, 3, 3, 3, 3]],
        [[1], [1]],
    ]
    strings = ["中a（", "abc", "量A $x$", "，。；：、！？（）《》—…·", "Ｑ全角"]
    js = _js_snippet() + f"""
const cases = {json.dumps(cases_alloc)};
const strs = {json.dumps(strings, ensure_ascii=False)};
console.log(JSON.stringify({{
  alloc: cases.map(([h, b]) => allocColWidths(h, b, {tl.CONTENT_WIDTH}, 216)),
  disp: strs.map(dispLen),
}}));
"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert got["alloc"] == [tl.alloc_col_widths(h, b) for h, b in cases_alloc]
    assert got["disp"] == [tl.disp_len(s) for s in strings]


# ─── estimate_md_tables ─────────────────────────────────────────────────────

def test_long_8_column_headers_wrap():
    (r,) = tl.estimate_md_tables(LONG8)
    assert r["表名"] == "表甲" and r["列数"] == 8 and r["行数"] == 3
    assert r["表头是否全一行"] is False
    assert r["超出比例"] > 0 and r["折行列"]
    assert any("分组" in t for t in r["建议"])


def test_short_headers_fit():
    (r,) = tl.estimate_md_tables(SHORT3)
    assert r["表头是否全一行"] is True and r["建议"] == [] and r["折行列"] == []
    assert sum(r["列宽"]) == tl.CONTENT_WIDTH


def test_wide_single_row_suggests_transpose():
    md = _md_table("表丙", ["组"] + [f"量{i}名称较长一些" for i in range(9)], [["s1"] + ["1.0"] * 9])
    (r,) = tl.estimate_md_tables(md)
    assert r["表头是否全一行"] is False
    assert any(t.startswith("转置") for t in r["建议"])


def test_untagged_tables_and_list_prefixed_marker():
    md = "| a | b |\n|---|---|\n| 1 | 2 |\n\n- [TABLE: 表丁]\n\n| 量A | 量B |\n|---|---|\n| 1 | 2 |\n"
    res = tl.estimate_md_tables(md)
    assert [r["表名"] for r in res] == ["表丁"]


def test_escaped_pipe_is_one_cell():
    assert tl.split_row("| a\\|b | c |") == ["a|b", "c"]


# ─── check_table_headers.py --md ────────────────────────────────────────────

def _cth(*args: str, project: Path | None = None):
    env = os.environ.copy()
    if project is not None:
        env["PATENT_PROJECT"] = str(project)
    r = subprocess.run([sys.executable, str(SCRIPTS / "check_table_headers.py"), *args],
                       capture_output=True, text=True, cwd=str(HARNESS), env=env, timeout=60)
    return r.returncode, r.stdout + r.stderr


def test_cth_md_pass_and_fail(tmp_path):
    good = tmp_path / "good.md"
    good.write_text(SHORT3, encoding="utf-8")
    rc, out = _cth("--md", str(good), "--min", "0.70")
    assert rc == 0, out
    assert "1/1" in out and "达标" in out

    mixed = tmp_path / "mixed.md"
    mixed.write_text(SHORT3 + "\n" + LONG8, encoding="utf-8")
    rc, out = _cth("--md", str(mixed), "--min", "0.70")
    assert rc == 1 and "1/2" in out and "表甲" in out and "↳" in out
    rc, _ = _cth("--md", str(mixed), "--min", "0.50")
    assert rc == 0


def test_cth_md_relative_to_project(tmp_path):
    proj = tmp_path / "proj"
    (proj / "config").mkdir(parents=True)
    (proj / "config" / "事实表.md").write_text(SHORT3, encoding="utf-8")
    rc, out = _cth("--md", "config/事实表.md", project=proj)
    assert rc == 0, out


def test_cth_md_missing_file(tmp_path):
    rc, out = _cth("--md", str(tmp_path / "nope.md"), project=tmp_path)
    assert rc != 0 and "找不到" in out


def test_cth_help_mentions_md():
    rc, out = _cth("--help")
    assert rc == 0 and "--md" in out


def test_table_layout_cli(tmp_path):
    p = tmp_path / "x.md"
    p.write_text(LONG8, encoding="utf-8")
    r = subprocess.run([sys.executable, str(SCRIPTS / "table_layout.py"), str(p)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "表甲" in r.stdout and "折行" in r.stdout
