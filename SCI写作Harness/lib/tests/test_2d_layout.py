"""2D · 版面：`check_layout`（浮动体页位 + 声明子集下的有效字号）与 `pdf_kit.layout` 的解析单元。

对应计划 §3D、§6D-20、§7D-10；验收 §4 的 7-1（图题页 < 引用页 → 1）、7-2（> 引用页 + 1 → 1）。
页位用例真编译（`\\clearpage` 把引用或图推到第 3 页）。
"""
from __future__ import annotations

import pytest

from pdf_kit import layout
from pdf_kit.layout import GraphicsUse, parse_width
from pdf_kit.pages import Line
from test_2d_helpers import compile_, edit, findings, rules, run, snapshot

FIG_ENV = (
    "\\begin{figure}[!t]\n\\centering\n\\includegraphics[width=0.9\\columnwidth]{fig_demo}\n"
    "\\caption{Synthetic demonstration series drawn for the compilation fixture.}\n"
    "\\label{fig:demo}\n\\end{figure}\n"
)
PUSH_TWO_PAGES = "\\clearpage\\mbox{}\\clearpage\n"


def _set_width(root, new):
    edit(root, "paper/sections/experiments.tex",
         lambda t: t.replace("\\includegraphics[width=0.9\\columnwidth]{fig_demo}", new))


# ——————————————————————————— 正例 ———————————————————————————

def test_clean_layout_passes(td_project):
    code, res = run("check_layout")
    assert (code, rules(res)) == (0, [])


# ——————————————————————————— 页位（真编译）———————————————————————————

def test_float_premature_is_warn(td_project):
    """验收 7-1：图在第 1 页、正文首次引用在第 3 页 → float_premature → 1。"""
    edit(td_project, "paper/sections/experiments.tex", lambda t: PUSH_TWO_PAGES + t.replace(FIG_ENV, ""))
    edit(td_project, "paper/sections/introduction.tex", lambda t: t + "\n" + FIG_ENV)
    assert compile_(td_project)[0] == 0
    code, res = run("check_layout")
    assert (code, rules(res)) == (1, ["float_premature"])
    f = findings(res, "float_premature")[0]
    assert (f["extra"]["caption_page"], f["extra"]["first_ref_page"]) == (1, 3)
    assert f["file"] == "paper/sections/introduction.tex"


def test_float_too_far_is_warn(td_project):
    """验收 7-2：正文在第 1 页引用、图被推到第 3 页 → float_too_far → 1。"""
    edit(td_project, "paper/sections/experiments.tex", lambda t: t.replace(FIG_ENV, PUSH_TWO_PAGES + FIG_ENV))
    assert compile_(td_project)[0] == 0
    code, res = run("check_layout")
    assert (code, rules(res)) == (1, ["float_too_far"])
    f = findings(res, "float_too_far")[0]
    assert (f["extra"]["caption_page"], f["extra"]["first_ref_page"]) == (3, 1)


def test_unreferenced_figure_is_warn(td_project):
    edit(td_project, "paper/sections/experiments.tex",
         lambda t: t.replace("Fig.~\\ref{fig:demo} shows", "The plot shows"))
    assert compile_(td_project)[0] == 0
    code, res = run("check_layout")
    assert (code, rules(res)) == (1, ["float_unreferenced"])


# ——————————————————————————— 声明子集与有效字号 ———————————————————————————

def test_columnwidth_fraction_is_parsed(td_project):
    """`width=0.9\\columnwidth` → 3.15 in；源 3.5 in、8 pt → 有效 7.2 pt，不报。"""
    scan = layout.scan_tex(td_project)
    (g,) = scan.graphics
    spec = parse_width(g, column_in=3.5, double_in=7.16)
    assert spec.supported and spec.width_in == pytest.approx(3.15)
    assert g.resolved == "figures/out/fig_demo.pdf" and g.figure_number == 1 and g.env == "figure"


def test_scale_is_layout_unsupported_review_gap_submission_block(td_project):
    _set_width(td_project, "\\includegraphics[scale=0.5]{fig_demo}")
    code, res = run("check_layout", ["--target", "review"])
    assert code == 1 and rules(res) == ["layout_unsupported"]
    assert res["findings"][0]["severity"] == "warn"
    assert [g["gap_id"] for g in res["gaps"]] == ["layout_unverified:fig_demo"]
    assert res["publication_eligible"] is False  # §7D-10：review warn 但不可发表
    code, res = run("check_layout", ["--target", "submission"])
    assert code == 2 and findings(res, "layout_unsupported")[0]["severity"] == "block"


def test_resizebox_is_layout_unsupported(td_project):
    _set_width(td_project, "\\resizebox{\\columnwidth}{!}{\\includegraphics{fig_demo}}")
    code, res = run("check_layout")
    assert code == 1 and "layout_unsupported" in rules(res)
    assert "resizebox" in findings(res, "layout_unsupported")[0]["extra"]["wrappers"]


def test_effective_font_six_pt_blocks(td_project):
    """源 8 pt、源宽 3.5 in，插入 2.625 in → 有效 6.0 pt < 7 → block。"""
    _set_width(td_project, "\\includegraphics[width=2.625in]{fig_demo}")
    code, res = run("check_layout")
    assert code == 2
    f = findings(res, "effective_font_too_small")[0]
    assert f["extra"]["effective_pt"] == pytest.approx(6.0)
    assert f["file"] == "paper/sections/experiments.tex"


def test_effective_font_from_columnwidth_fraction_blocks(td_project):
    _set_width(td_project, "\\includegraphics[width=0.5\\columnwidth]{fig_demo}")
    code, res = run("check_layout")
    assert code == 2 and findings(res, "effective_font_too_small")[0]["extra"]["effective_pt"] == pytest.approx(4.0)


def test_min_font_comes_from_profile(td_project, tmp_path, monkeypatch):
    from core import paths
    from test_2d_helpers import journals_with

    monkeypatch.setattr(paths, "journals_dir", lambda: journals_with(tmp_path, min_font_pt=7.5))
    code, res = run("check_layout")  # 原夹具 7.2 pt < 7.5
    assert code == 2 and "effective_font_too_small" in rules(res)


def test_figure_outside_manifest_is_warned_not_guessed(td_project):
    (td_project / "figures" / "out" / "fig_extra.pdf").write_bytes(
        (td_project / "figures" / "out" / "fig_demo.pdf").read_bytes())
    _set_width(td_project, "\\includegraphics[width=0.9\\columnwidth]{fig_extra}")
    code, res = run("check_layout")
    assert code == 1 and rules(res) == ["layout_manifest_missing"]


# ——————————————————————————— 单元：声明子集表 ———————————————————————————

def _g(opts, env="figure", wrappers=()):
    return GraphicsUse(file="x.tex", line=1, target="f", options=opts, env=env, wrappers=list(wrappers))


@pytest.mark.parametrize("opts,env,expected", [
    ("width=3in", "figure", 3.0),
    ("width=7.62cm", "figure", 3.0),
    ("width=76.2mm", "figure", 3.0),
    ("width=216.81pt", "figure", 3.0),
    ("width=\\columnwidth", "figure", 3.5),
    ("width=.5\\columnwidth", "figure", 1.75),
    ("width=0.8\\linewidth", "figure", 2.8),
    ("width=0.5\\linewidth", "figure*", 3.58),
    ("width=\\textwidth", "figure*", 7.16),
    (" width = 0.9\\columnwidth , keepaspectratio ", "figure", 3.15),
])
def test_width_subset_parses(opts, env, expected):
    spec = parse_width(_g(opts, env), column_in=3.5, double_in=7.16)
    assert spec.supported and spec.width_in == pytest.approx(expected, abs=1e-3)


@pytest.mark.parametrize("opts,wrappers", [
    ("scale=0.5", ()),
    ("height=2in", ()),
    ("width=3in,height=2in", ()),
    ("width=3in,angle=90", ()),
    ("trim=1 1 1 1,clip,width=3in", ()),
    ("width=\\dimexpr\\columnwidth-1em\\relax", ()),
    ("width={0.5\\columnwidth}", ()),
    ("width=0.5\\hsize", ()),
    ("width=0.9\\columnwidth", ("minipage",)),
    ("width=0.9\\columnwidth", ("subfloat",)),
])
def test_everything_else_is_unsupported(opts, wrappers):
    assert not parse_width(_g(opts, wrappers=wrappers), column_in=3.5, double_in=7.16).supported


def test_no_options_means_natural_size():
    spec = parse_width(_g(None), column_in=3.5, double_in=7.16)
    assert spec.supported and spec.width_in is None


# ——————————————————————————— 单元：题注 / 正文作用域 ———————————————————————————

def _ln(page, text, size):
    return Line(page=page, column=0, top=0.0, x0=0.0, text=text, size=size)


def test_caption_scope_needs_small_font():
    """正文换行后恰好以 `Fig. 1.` 起头的句子（正文字号）是**引用**，不是题注。"""
    pages = [
        [_ln(1, "Fig. 1. The proposed model outperforms", 10.0)],
        [_ln(2, "Fig. 1. Synthetic series.", 8.0), _ln(2, "as shown in Fig. 2 and Figs. 3", 10.0)],
    ]
    fp = layout.float_placements(pages, 10.0)
    assert fp[1].caption_page == 2 and fp[1].ref_pages == [1]
    assert fp[2].ref_pages == [2] and fp[2].caption_page is None
    assert fp[3].ref_pages == [2]


def test_check_layout_is_read_only(td_project):
    before = snapshot(td_project)
    run("check_layout")
    assert snapshot(td_project) == before
