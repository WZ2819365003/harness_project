"""W12 · 图问题清单（`build_figure_issue_report.py`，S6 出件构建器；计划 §设计 5；先红后绿）。

写 `输出/审阅稿/图问题清单.md` 并复制到 `输出/可编辑稿/`：按论文图号（`paper/main.tex` 的 `\\input` 顺序里 figure / figure* 环境
出现的顺序）逐张列状态（通过 / 带已知问题 / 占位 / 未复核）、出图方式、采用的尝试与有效 dpi、Codex 自检行原文、复核意见（block 与
minor 原文）、正确参照（数据图：期望数据表，行多时截前 30 行并注明来源 CSV；示意图：节点与编号边清单）、改正路径；头部写出图方式、
哪些图带问题、不得投稿的原因。全部通过也写（写明无已知问题）。
"""
from __future__ import annotations

import json
import os
import subprocess

import pytest

from d2_helpers import rules, run_script
from w11_helpers import THREE, image_project, sim_cmd
from w12_helpers import set_paper, write_review

BUILDER = "build_figure_issue_report"
REPORT = ("输出", "审阅稿", "图问题清单.md")
COPY = ("输出", "可编辑稿", "图问题清单.md")
NOTE = "T1-08 画短了"
WHY = "长条正确，只丢了末位 0"
BLOCK_MSG = "柱 T1-08 标值 −1.857，条长只到约 −1.67。"
MINOR_MSG = "类别标签 Tertiary 与 Urban 靠得太近。"

MAIN = r"""\documentclass[journal]{IEEEtran}
\usepackage{graphicx}
\graphicspath{{../figures/out/}}
\begin{document}
\input{sections/intro}
\input{sections/results}
\end{document}
"""
INTRO = r"""\section{Intro}
Text.
% \begin{figure}\includegraphics{fig_ablation}\end{figure}
\begin{figure*}[t]
\centering
\includegraphics[width=\textwidth]{fig_flow}
\caption{Flow.}
\end{figure*}
\begin{table}\caption{Not a figure.}\end{table}
"""
RESULTS = r"""\section{Results}
\begin{figure}[t]
\includegraphics[width=\columnwidth]{fig_trend.pdf}
\caption{Trend.}
\end{figure}
\begin{figure}[t]
\includegraphics[width=\columnwidth]{fig_ablation}
\caption{Ablation.}
\end{figure}
"""


def write_paper(root, intro=INTRO, results=RESULTS):
    d = root / "paper" / "sections"
    d.mkdir(parents=True, exist_ok=True)
    (root / "paper" / "main.tex").write_text(MAIN, encoding="utf-8")
    (d / "intro.tex").write_text(intro, encoding="utf-8")
    (d / "results.tex").write_text(results, encoding="utf-8")


def report(root) -> str:
    return root.joinpath(*REPORT).read_text("utf-8")


def section(text: str, n: int) -> str:
    """「### 图 n」那一节（到下一个 `### ` 或 `## ` 为止）。"""
    start = text.index(f"### 图 {n}　")
    rest = text[start + 1:]
    ends = [i for i in (rest.find("\n### "), rest.find("\n## ")) if i >= 0]
    return text[start: start + 1 + (min(ends) if ends else len(rest))]


@pytest.fixture
def project(c2_project, c2_codex, tmp_path):
    image_project(c2_project)
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path))
    write_paper(c2_project)
    return c2_project


@pytest.fixture
def shipped(project, c2_codex, tmp_path, monkeypatch):
    """fig_ablation 过；fig_trend 两次都没过（人工指定第 1 次）；fig_flow 没过（自动接受）。"""
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path), IMAGE_FAIL="fig_trend,fig_flow", IMAGE_NOTE=NOTE)
    assert run_script("draw_figures", ["--go"])[0] == 2
    monkeypatch.setenv("W11_PNG_SIZE", "1600x1024")
    run_script("draw_figures", ["--go"])
    set_paper(project, figure_ship_policy="ship_with_issues")
    code, res = run_script("draw_figures", ["--accept-best", "--accept-attempt", "fig_trend=1", "--reason", WHY])
    assert (code, rules(res)) == (0, []), res
    return project


def test_report_is_written_in_paper_order_with_the_known_issues(shipped):
    write_review(shipped, "fig_ablation", verdict="pass", minor=[MINOR_MSG])
    write_review(shipped, "fig_trend", block=[BLOCK_MSG], minor=[MINOR_MSG])
    code, res = run_script(BUILDER, [])
    assert code == 0, res
    text = report(shipped)
    assert shipped.joinpath(*COPY).read_text("utf-8") == text          # 可编辑稿目录里一份相同的
    # 图号 = main.tex 的 \input 顺序里 figure / figure* 出现的顺序（注释掉的不算，表格不算）
    assert text.index("### 图 1　fig_flow") < text.index("### 图 2　fig_trend") < text.index("### 图 3　fig_ablation")
    head = text.split("\n## ", 2)[1]
    assert "image_gen" in head and "图 1" in head and "图 2" in head and "不得投稿" in head
    assert "ship_with_issues" in head

    trend = section(text, 2)
    assert "带已知问题" in trend and "第 1 次" in trend and "共 2 次" in trend
    assert "人工指定" in trend and WHY in trend                         # 用了哪一次、为什么
    assert "SELFCHECK fig_trend | viewed=yes | text_verbatim=no" in trend and NOTE in trend   # 自检行原文
    assert BLOCK_MSG in trend and MINOR_MSG in trend                    # 复核意见原文
    assert trend.index("block") < trend.index(BLOCK_MSG) and "minor" in trend
    assert "dpi" in trend and "438" in trend                            # 1536 px / 3.5 in
    assert "evidence/data/synthetic_ape_daily.csv" in trend and "| 1 | 10.0 | 4.0 |" in trend   # 期望数据表
    assert "draw_figures.py --go" in trend                              # 改正路径

    flow = section(text, 1)
    assert "自动" in flow and "带已知问题" in flow
    assert "[input] -> [model]" in flow and "[model] -> [out]" in flow   # 编号边清单
    assert "GBDT, clip [0.8, 1.2]" in flow                              # 占位已替换
    assert "exactly 2" in flow

    abl = section(text, 3)
    assert "通过" in abl and "带已知问题" not in abl and MINOR_MSG in abl
    assert "review_figures.py --run" not in abl


def test_long_expected_tables_are_cut_to_30_rows_with_the_source(shipped):
    csv = shipped / "evidence" / "data" / "synthetic_ape_daily.csv"
    rows = ["day,ape_baseline,ape_current"] + [f"{d},{10 + d}.5,{d}.25" for d in range(1, 41)]
    csv.write_text("\n".join(rows) + "\n", encoding="utf-8")
    assert run_script(BUILDER, [])[0] == 0
    trend = section(report(shipped), 2)
    assert "| 30 | 40.5 | 30.25 |" in trend and "| 31 |" not in trend
    assert "共 40 行" in trend and "前 30 行" in trend and "evidence/data/synthetic_ape_daily.csv" in trend


def test_unreviewed_placeholder_and_missing_figures(project, c2_codex, tmp_path):
    run_script("draw_figures", ["--placeholder", "--only", "fig_flow"])
    c2_codex("pass", DRAW_CMD=sim_cmd(tmp_path))
    run_script("draw_figures", ["--go", "--only", "fig_trend"])
    write_paper(project, results=RESULTS + "\\begin{figure}\\includegraphics{fig_trend}\\end{figure}\n")
    assert run_script(BUILDER, [])[0] == 0
    text = report(project)
    assert "占位" in section(text, 1)
    trend = section(text, 2)
    assert "未复核" in trend and "review_figures.py --run --figure fig_trend" in trend
    assert "缺图" in section(text, 3)                                   # fig_ablation 没画
    assert text.count("### 图 ") == 3                                   # 同一张图出现两次只编一个号


def test_all_pass_says_no_known_issues(project):
    assert run_script("draw_figures", ["--go"])[0] == 0
    for n in THREE:
        write_review(project, n, verdict="pass")
    assert run_script(BUILDER, [])[0] == 0
    text = report(project)
    assert "无已知问题" in text and "带已知问题" not in text.split("## 二", 1)[0]
    assert all(f"### 图 {i}　" in text for i in (1, 2, 3))
    assert "投稿前需矢量" in text                                        # 位图的共同限制照写


def test_needs_fix_without_acceptance_is_a_known_issue(project):
    assert run_script("draw_figures", ["--go"])[0] == 0                 # strict：没有接受这回事
    write_review(project, "fig_ablation", block=[BLOCK_MSG])
    assert run_script(BUILDER, [])[0] == 0
    text = report(project)
    abl = section(text, 3)
    assert "带已知问题" in abl and "复核判 needs_fix" in abl and BLOCK_MSG in abl
    assert "--redraw fig_ablation" in abl and "`figure_ship_policy = strict`" in text
    assert "未复核" in section(text, 1) and "未复核" in section(text, 2)


def test_figures_not_in_the_paper_are_listed_without_a_number(project):
    assert run_script("draw_figures", ["--go"])[0] == 0
    write_paper(project, results="\\section{Results}\n")
    assert run_script(BUILDER, [])[0] == 0
    text = report(project)
    assert "### 图 1　fig_flow" in text and "### 图 2" not in text
    assert "正文未引用" in text and "fig_trend" in text and "fig_ablation" in text


def test_no_figures_at_all(tmp_project):
    root = tmp_project("synthetic")
    code, res = run_script(BUILDER, [])
    assert code == 0, res
    assert "没有图" in root.joinpath(*REPORT).read_text("utf-8")


# ——————————————————————————— S6 接线 ———————————————————————————

def test_s6_runs_the_report_after_the_word_export():
    from core import state as st

    s6 = st.load_stage_table().stage("S6")
    assert s6.post_pass_builders == ("build_review_pdf.py", "export_docx.py", "build_figure_issue_report.py",
                                     "compare_layout.py")


def test_the_builder_runs_as_the_runner_calls_it(shipped):
    from core import state as st

    rc = st._run_builder("build_figure_issue_report.py", shipped, target="review")
    assert rc == 0
    assert "### 图 2　fig_trend" in report(shipped)
