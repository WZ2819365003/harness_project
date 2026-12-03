"""W10-B · `check_outline.py` 的 `gap_statement_missing`（S3，review gap / submission block）。

大纲里有引言或相关工作节（节 id 含 `intro` 或 `related`）时，必须有一段被标成**空白陈述**
（最接近的工作是什么、差在哪、本稿补哪一块）。标法二选一：

- 段 id 的最后一截是 `gap`：`<!-- P: rw.gap -->`、`<!-- P: intro.gap -->`；
- 或段内单独一行 `<!-- @GAP -->`（LaTeX 侧对应 `% @GAP`）。

只有实验节的局部大纲（合成夹具）不适用：它还没写到引言与相关工作。
"""
from __future__ import annotations

from d2_helpers import rules, run_script
from d3_helpers import outline_path, prepared

RW = """
# Related Work           <!-- section: related_work -->

<!-- P: rw.p1 -->
综述：负荷预测综述与竞赛（背景）。
"""


def with_related_work(root, extra: str = "") -> None:
    p = outline_path(root)
    p.write_text(p.read_text(encoding="utf-8").rstrip("\n") + "\n" + RW + extra, encoding="utf-8")


def test_partial_outline_without_intro_or_related_work_is_exempt(tmp_project):
    root = prepared(tmp_project)
    code, res = run_script("check_outline", ["--target", "submission"])
    assert "gap_statement_missing" not in rules(res)


def test_related_work_without_gap_statement_is_a_gap(tmp_project):
    root = prepared(tmp_project)
    with_related_work(root)
    code, res = run_script("check_outline", ["--target", "review"])
    assert "gap_statement_missing" in rules(res)
    f = next(f for f in res["findings"] if f["rule"] == "gap_statement_missing")
    assert f["severity"] == "gap" and f["file"] == "outline/outline.md"
    assert "gap_statement_missing" in [g["gap_id"] for g in res["gaps"]]
    assert code == 1
    code, res = run_script("check_outline", ["--target", "submission"])
    assert code == 2


def test_paragraph_id_ending_in_gap_marks_the_gap_statement(tmp_project):
    root = prepared(tmp_project)
    with_related_work(root, "\n<!-- P: rw.gap -->\n空白陈述：最接近工作 X 做了 A，未做 B；本稿补 B。\n")
    assert "gap_statement_missing" not in rules(run_script("check_outline", ["--target", "review"])[1])


def test_gap_tag_line_marks_the_gap_statement(tmp_project):
    root = prepared(tmp_project)
    with_related_work(root, "\n<!-- P: rw.p2 -->\n<!-- @GAP -->\n空白陈述：……\n")
    assert "gap_statement_missing" not in rules(run_script("check_outline", ["--target", "review"])[1])


def test_gap_tag_outside_any_paragraph_does_not_count(tmp_project):
    root = prepared(tmp_project)
    p = outline_path(root)
    p.write_text("<!-- @GAP -->\n" + p.read_text(encoding="utf-8"), encoding="utf-8")
    with_related_work(root)
    assert "gap_statement_missing" in rules(run_script("check_outline", ["--target", "review"])[1])


def test_intro_section_alone_also_requires_a_gap_statement(tmp_project):
    root = prepared(tmp_project)
    p = outline_path(root)
    p.write_text(p.read_text(encoding="utf-8") + "\n# Introduction <!-- section: introduction -->\n\n"
                 "<!-- P: intro.p1 -->\n问题。\n", encoding="utf-8")
    assert "gap_statement_missing" in rules(run_script("check_outline", ["--target", "review"])[1])
