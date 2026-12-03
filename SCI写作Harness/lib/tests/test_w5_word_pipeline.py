"""W5 · Word 导出流水线：`export_docx = flatten → paper.md → render_docx(md + 样式参数) → check_docx`，S6 后置构建器接线。

真跑 tectonic（夹具编译）+ pandoc；版式比对的渲染在测试里固定用 LibreOffice（`SCI_LAYOUT_RENDERER=libreoffice`）。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import docx
import pytest

from core import paths
from docx_kit import word_style as WS
from docx_kit.docx_read import read_docx
from docx_kit.ieee_layout import read_layout
from test_w2_helpers import check, docx_path, export, read_record, rules
from test_w5_helpers import copy_project, set_paper, style_copy
from d2_helpers import run_script

REAL = paths.HARNESS_ROOT / "projects" / "20260922_城市负荷预测"


def _md(root):
    return root / "build" / "docx" / "paper.md"


def _md_pub(root):
    return root / "输出" / "可编辑稿" / "paper.md"


def _blocks(p):
    v = read_docx(p)
    return [(b.kind, b.style, b.text) for b in v.blocks], v.bookmarks


# ——————————————————————————— export 产物 ———————————————————————————

def test_export_writes_the_markdown_intermediate(w2_project):
    md = _md(w2_project).read_text(encoding="utf-8")
    pub = _md_pub(w2_project).read_text(encoding="utf-8")
    assert md.startswith("---\n") and "title:" in md.split("---")[1]            # YAML 头
    assert "::: abstract" in md and "::: index-terms" in md
    assert "[]{#P_abs_p1}" in md and "[]{#P_exp_p1}" in md                       # 段落书签锚点
    assert re.search(r"\$\$ \{#eq:1\}", md)                                      # 式号标记紧跟公式
    assert "accuracy measures\u00a0[1], [2]." in md and "\\[" not in md          # 引用原样 [n]（~ 是不断行空格）
    assert re.search(r"^# References \{#harness-references", md, re.M)
    assert re.search(r"^1\.\s+T\.\sHong and S\.\sFan", md, re.M)                # 参考文献编号列表（\s 含不断行空格）
    assert "\\label" not in md and "harness-abstract" not in md
    # 图片路径相对 md 自己：两处都能找到图
    for text, where in ((md, _md(w2_project).parent), (pub, _md_pub(w2_project).parent)):
        (src,) = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", text, re.S)
        assert (where / src).resolve().is_file(), src
    rec = read_record(w2_project)
    assert rec["style"]["path"] == "assets/word_styles/ieee_transactions.json"
    assert rec["style"]["sha256"] == WS.sha256_file(WS.IEEE_STYLE)
    assert rec["markdown"]["file"] == "build/docx/paper.md" and rec["markdown"]["published"] == "输出/可编辑稿/paper.md"
    assert set(rec["commands"]) == {"tex_to_markdown", "render"}
    assert "markdown-smart" in rec["commands"]["render"]
    inputs = {i["path"] for i in rec["inputs"]}
    assert {"assets/word_styles/ieee_transactions.json", "lib/docx_kit/to_markdown.lua", "lib/docx_kit/markdown.py",
            "lib/docx_kit/word_style.py"} <= inputs


def test_published_md_alone_rerenders_the_same_docx(w2_project, tmp_path):
    """发布的 paper.md + 样式参数文件 + render_docx.py（+ 导出时的实测几何）= 同一份 Word（逐块文字、样式、书签相同）。"""
    out = tmp_path / "again.docx"
    code, res = run_script("render_docx", ["--md", str(_md_pub(w2_project)), "--out", str(out),
                                           "--geometry", str(w2_project / "build" / "docx" / "layout_geometry.json")])
    assert code == 0, res
    assert _blocks(out) == _blocks(docx_path(w2_project))


def test_md_edited_in_place_is_preserved_on_reexport(w2_project):
    pub = _md_pub(w2_project)
    pub.write_text(pub.read_text(encoding="utf-8") + "\nMy own note.\n", encoding="utf-8")
    code, res = export(w2_project)
    assert code == 1 and rules(res) == ["md_edited_preserved"]
    kept = w2_project / res["findings"][0]["extra"]["saved_as"]
    assert kept.is_file() and "My own note." in kept.read_text(encoding="utf-8")
    assert "My own note." not in pub.read_text(encoding="utf-8")
    code, res = export(w2_project)
    assert code == 0, res                                          # 没再改过：直接覆盖，不再另存


def test_check_docx_runs_inside_export(w2_project):
    """导出之后在进程内跑 check_docx：它的阻断（这里：manifest 登记的图比 docx 多一张）让 export 退 2。"""
    mf = w2_project / "figures" / "figure_manifest.json"
    doc = json.loads(mf.read_text(encoding="utf-8"))
    doc["figures"].append(dict(doc["figures"][0], name="fig_extra"))
    mf.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    code, res = export(w2_project)
    assert code == 2 and "docx_figure_count" in rules(res)


# ——————————————————————————— 样式参数文件接进导出 ———————————————————————————

@pytest.fixture
def custom_style(w2_project, tmp_path, monkeypatch):
    """项目画像的 `word_style` 指向一份 tmp 样式副本（geometry.source = fixed、栏距 0.25 in）。"""
    from test_2d_helpers import journals_with

    style = style_copy(WS.IEEE_STYLE, tmp_path / "styles" / "my_journal.json",
                       lambda d: (d["geometry"].__setitem__("source", "fixed"), d["columns"].__setitem__("gap_in", 0.25)))
    jd = journals_with(tmp_path, word_style=str(style))
    monkeypatch.setattr(paths, "journals_dir", lambda: jd)
    return style


def test_export_follows_the_profile_style(w2_project, custom_style):
    code, res = export(w2_project)
    assert code == 0, res
    rec = read_record(w2_project)
    assert rec["style"]["path"] == str(custom_style) and rec["geometry"]["measured"] is False
    lv = read_layout(docx_path(w2_project))
    assert lv.sections[-1].space == 360                         # 0.25 in：样式说了算（fixed，不看实测）
    geom = json.loads((w2_project / "build" / "docx" / "layout_geometry.json").read_text(encoding="utf-8"))
    assert geom["column_gap_in"] == 0.25
    assert check(w2_project)[0] == 0


def test_style_edit_after_export_is_stale(w2_project, custom_style):
    assert export(w2_project)[0] == 0
    doc = json.loads(custom_style.read_text(encoding="utf-8"))
    doc["caption"]["figure"]["size"] = 18
    custom_style.write_text(json.dumps(doc), encoding="utf-8")
    code, res = check(w2_project)
    assert code == 2
    (f,) = [f for f in res["findings"] if f["rule"] == "docx_stale"]
    assert any(str(custom_style) in k for k in f["extra"]["changed"])


def test_fixed_geometry_is_checked_against_the_style(w2_project, custom_style):
    """`geometry.source = fixed`：check_docx 的期望几何取样式文件（改坏 layout_geometry.json 也骗不过它）。"""
    assert export(w2_project)[0] == 0
    g = w2_project / "build" / "docx" / "layout_geometry.json"
    doc = json.loads(g.read_text(encoding="utf-8"))
    doc["column_gap_in"] = 0.5
    g.write_text(json.dumps(doc), encoding="utf-8")
    assert check(w2_project)[0] == 0
    doc = json.loads(custom_style.read_text(encoding="utf-8"))   # 反过来：样式改了栏距、docx 没重导 → 几何对不上
    doc["columns"]["gap_in"] = 0.4
    custom_style.write_text(json.dumps(doc), encoding="utf-8")
    code, res = check(w2_project)
    assert code == 2 and {"docx_stale", "docx_geometry_mismatch"} <= set(rules(res))


# ——————————————————————————— S6 后置构建器（真 runner）———————————————————————————

def _s6(root):
    from core import state as st

    return st.run("S6", "review", root=root, force=True, reason="W5 测试：只验 S6 后置构建器")


def test_s6_reexports_word_after_every_compile(td_project):
    from test_2d_helpers import build_and_compile

    out = _s6(td_project)
    assert out.status == "PASS" and out.builders["export_docx.py"] in (0, 1), out.builders
    first = read_record(td_project)
    sec = td_project / "paper" / "sections" / "introduction.tex"
    sec.write_text(sec.read_text(encoding="utf-8").replace("Short-term load forecasting",
                                                          "Short-term electric load forecasting", 1), encoding="utf-8")
    assert build_and_compile(td_project)[0] in (0, 1)
    out = _s6(td_project)
    assert out.status == "PASS" and out.builders["export_docx.py"] in (0, 1), out.builders
    second = read_record(td_project)
    assert second["docx_sha"] != first["docx_sha"]
    assert "Short-term electric load forecasting" in read_docx(docx_path(td_project)).text
    assert "Short-term electric load forecasting" in _md_pub(td_project).read_text(encoding="utf-8")
    assert check(td_project)[0] == 0


def test_s6_fails_when_the_word_export_fails(td_project):
    (td_project / "build" / "main.bbl").unlink()            # 导出要 main.bbl 定参考文献编号 → export_docx 退 2
    out = _s6(td_project)
    assert out.builders["export_docx.py"] == 2
    assert out.status == "FAIL"
    fails = [f for f in out.result.findings if f.rule == "builder_failed"]
    assert fails and fails[0].file == "lib/scripts/export_docx.py"


def test_compare_layout_builder_follows_the_switch(td_project, monkeypatch):
    """`word_compare` 关 → 什么都不做；开 → 真渲染真比（这里固定 LibreOffice）。td 夹具的 LaTeX PDF 只有一页单栏文字，
    量不出双栏版心 → 只记 warn `layout_render_failed`（退 1 = builder_warned），不阻断 S6。"""
    monkeypatch.setenv("SCI_LAYOUT_RENDERER", "libreoffice")
    out = _s6(td_project)                                    # 夹具没开 word_compare：什么都不做
    assert out.builders["compare_layout.py"] == 0
    assert not (td_project / "build" / "docx" / "layout_compare.json").exists()
    set_paper(td_project, word_compare=True)
    out = _s6(td_project)
    assert out.builders["compare_layout.py"] == 1 and out.status == "PASS", out.builders
    warned = [f for f in out.result.findings if f.rule == "builder_warned"]
    assert [f.file for f in warned if "compare_layout" in f.file] == ["lib/scripts/compare_layout.py"]


def test_compare_layout_builder_compares_when_on(w2_project, monkeypatch):
    """w2 夹具（双栏可量）：开关打开时，构建器同一条命令（`--json --target review`）真比、写 layout_compare.json。"""
    monkeypatch.setenv("SCI_LAYOUT_RENDERER", "libreoffice")
    set_paper(w2_project, word_compare=True)
    code, res = run_script("compare_layout", ["--target", "review"])
    assert code in (0, 1), res
    assert not [f for f in res["findings"] if f["severity"] == "block"]
    cmp_ = json.loads((w2_project / "build" / "docx" / "layout_compare.json").read_text(encoding="utf-8"))
    assert cmp_["renderer"] == "libreoffice" and cmp_["docx"] == "输出/可编辑稿/paper_editable.docx"


# ——————————————————————————— 真实项目链路回归 ———————————————————————————

@pytest.mark.skipif(not (REAL / "build" / "docx" / "flat.tex").is_file(), reason="没有真实项目的编译产物")
def test_real_project_md_route_matches_the_direct_route(tmp_path, monkeypatch):
    """真实项目（tmp 副本）：md 路线导出的 docx 与「flat.tex 直转 + 同一份样式 + 同一份实测几何」逐块相同；
    版式报告同 W3 验收（7 个原生编号式、2 图、2 表、21 条参考文献、题目通栏 + 双栏）；check_docx 0。"""
    from docx_kit.geometry import measure_pdf
    from docx_kit.ieee_layout import apply_ieee_layout
    from docx_kit.make_reference_docx import build_reference_docx

    root = copy_project(REAL, tmp_path / "real")
    monkeypatch.setenv("SCI_PROJECT", str(root))
    code, res = export(root)
    assert code in (0, 1), res
    assert not [f for f in res["findings"] if f["severity"] == "block"]
    assert check(root)[0] == 0
    md = _md(root).read_text(encoding="utf-8")
    assert re.search(r"^\| Item\s+\| Setting\s+\|$", md, re.M)            # 表写成 pipe 表
    # 数目随论文改稿变化：从导出记录读，断言 md 标记、docx 编号与源一致且连续（不写死篇幅）。
    rep = read_record(root)["ieee_layout"]
    n_eq = len(rep["equation_numbers"])
    assert n_eq >= 1
    assert md.count("{#eq:") + md.count("\\tag{") == n_eq                     # 每个带号式一个式号标记
    assert rep["equation_numbers"] == [f"({i})" for i in range(1, n_eq + 1)]
    n_fig = len(re.findall(r"\\includegraphics", "".join(q.read_text(encoding="utf-8") for q in (root / "paper" / "sections").glob("*.tex"))))
    assert rep["figures_resized"] == n_fig >= 1 and rep["tables"] >= 1 and rep["references"] >= 1 and rep["sections"] >= 2   # 双栏 figure* 会多出分节
    geom = measure_pdf(root / "build" / "paper.pdf")
    assert geom["pages"] >= 1
    assert geom["margin_left_in"] == pytest.approx(0.680, abs=0.005)
    assert geom["column_gap_in"] == pytest.approx(0.166, abs=0.005)
    # 直转路线
    ref = tmp_path / "ref.docx"
    style = WS.load_style(WS.IEEE_STYLE)
    build_reference_docx(ref, style=style, geometry=geom)
    direct = tmp_path / "direct.docx"
    bd = root / "build" / "docx"
    subprocess.run([shutil.which("pandoc"), "flat.tex", "-f", "latex+raw_tex", "-t", "docx", "--reference-doc", str(ref),
                    "--resource-path", os.pathsep.join([str(root / "figures" / "out"), str(bd / "figures")]),
                    "--lua-filter", str(paths.HARNESS_ROOT / "lib" / "docx_kit" / "harness.lua"),
                    "-M", "harness-layout=ieee", "-o", str(direct)], cwd=str(bd), check=True, capture_output=True,
                   timeout=300)
    apply_ieee_layout(direct, direct, geom, style)
    assert _blocks(docx_path(root)) == _blocks(direct)
    la, lb = read_layout(docx_path(root)), read_layout(direct)
    assert [(s.cols, s.space, s.margin_left) for s in la.sections] == [(s.cols, s.space, s.margin_left) for s in lb.sections]
    assert la.equation_numbers == lb.equation_numbers
