import json
import subprocess
import sys
import pathlib

import pytest
from docx import Document

ROOT = pathlib.Path(__file__).resolve().parents[2]
GEN = ROOT / "lib" / "scripts" / "generate_docx.js"

DRAFT = """## 5.技术方案
本发明围绕资源建模、目标分解、闭环控制三个环节构建技术体系，整体技术路线如下图所示。
[FIGURE: 技术路线图]

### 5.1 资源可调能力建模方法 [P1]
本方法分三个阶段实现，其流程如下图所示。
[FIGURE: 建模方法流程图]

#### （1）统一参数映射 [P1-1]
各类型资源的核心映射参数如下表所示。
[TABLE: 多类型资源统一参数映射表]

| 资源类型 | 电气参数 | 热力参数 | 可控参数 |
|---|---|---|---|
| 水冷机组 | 额定功率、实时有功功率、功率因数 | 出回水温度、冷量 | 出水温度设定值、机组启停 |
| 风冷机组 | 额定功率、实时有功功率 | 送风温度 | 温度设定值 |

#### （2）功率边界反推 [P1-2]
求解所依据的约束条件如下表所示。
[TABLE: 可调容量求解约束条件表]

| 约束类别 | 表达式 | 取值范围 |
|---|---|---|
| 温度偏移 | dT <= Tmax | 0.5~2.0 |

## 6.实施例
本次响应的资源接入情况如下表所示。
[TABLE: 资源接入情况统计表]

| 类型 | 数量 | 容量 |
|---|---|---|
| 水冷 | 58 | 18.6 |
"""


@pytest.fixture
def project(tmp_path):
    for sub in ("config", "草稿", "输出", "素材库", "inputs"):
        (tmp_path / sub).mkdir()
    (tmp_path / "config" / "项目配置.json").write_text(
        json.dumps({"发明名称": "一种测试方法"}, ensure_ascii=False), encoding="utf-8"
    )
    (tmp_path / "草稿" / "05_技术方案.md").write_text(DRAFT, encoding="utf-8")
    return tmp_path


def _render(project, extra=None):
    out = project / "输出" / "out.docx"
    cur = ROOT / ".current_project"
    backup = cur.read_text(encoding="utf-8") if cur.exists() else None
    try:
        cmd = ["node", str(GEN), str(project / "草稿" / "05_技术方案.md"),
               "--out", str(out)]
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=str(ROOT))
        assert r.returncode == 0, r.stderr
        return out, r.stdout + r.stderr
    finally:
        if backup is not None:
            cur.write_text(backup, encoding="utf-8")


def _all_text(docx_path):
    d = Document(str(docx_path))
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            parts.extend(c.text for c in row.cells)
    return "\n".join(parts)


def test_figures_numbered_continuously_across_whole_doc(project):
    out, _ = _render(project)
    text = _all_text(out)
    assert "图1 技术路线图" in text
    assert "图2 建模方法流程图" in text


def test_tables_numbered_continuously_across_chapters(project):
    out, _ = _render(project)
    text = _all_text(out)
    assert "表1 多类型资源统一参数映射表" in text
    assert "表2 可调容量求解约束条件表" in text
    # 跨章继续累加，不重新从 1 开始
    assert "表3 资源接入情况统计表" in text


def test_does_not_use_chapter_scoped_numbering(project):
    out, _ = _render(project)
    text = _all_text(out)
    assert "图5-1" not in text and "表5-1" not in text
    assert "图5.1" not in text


def test_no_raw_markers_leak_into_word(project):
    out, _ = _render(project)
    text = _all_text(out)
    for leak in ("[TABLE", "[FIGURE", "[IMAGE", "[/TABLE"):
        assert leak not in text, f"标记 {leak} 漏进 Word 正文"


def test_anchors_are_stripped_from_headings(project):
    out, _ = _render(project)
    text = _all_text(out)
    assert "[P1]" not in text and "[P1-1]" not in text
    assert "5.1 资源可调能力建模方法" in text
    assert "（1）统一参数映射" in text


def test_table_content_is_rendered(project):
    out, _ = _render(project)
    d = Document(str(out))
    assert len(d.tables) == 3
    assert d.tables[0].rows[0].cells[0].text == "资源类型"
    assert "水冷机组" in d.tables[0].rows[1].cells[0].text


def test_bare_table_marker_does_not_leak(project):
    """裸 [TABLE] 是历史踩坑：早期版本会在 Word 里冒出 '[TABLE]' 字样。"""
    (project / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n正文一段话。\n[TABLE]\n\n| A | B |\n|---|---|\n| 1 | 2 |\n",
        encoding="utf-8",
    )
    out, _ = _render(project)
    text = _all_text(out)
    assert "[TABLE]" not in text
    assert "表1" in text


def test_stray_closing_tag_is_swallowed(project):
    (project / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n正文一段话。\n[TABLE: 测试表]\n\n| A | B |\n|---|---|\n| 1 | 2 |\n[/TABLE]\n",
        encoding="utf-8",
    )
    out, _ = _render(project)
    assert "[/TABLE]" not in _all_text(out)


def test_missing_image_asset_degrades_to_placeholder(project):
    (project / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n界面如下图所示。\n[IMAGE_ASSET: 素材库/不存在.png | 驾驶舱首页]\n",
        encoding="utf-8",
    )
    out, log = _render(project)
    text = _all_text(out)
    assert "图1 驾驶舱首页" in text, "素材缺失也要保住图注与编号"
    assert "待生图" in text or "素材缺失" in text


def test_svg_image_asset_is_rejected(project):
    svg = project / "素材库" / "流程图.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>', encoding="utf-8")
    draft = project / "草稿" / "05_技术方案.md"
    draft.write_text(
        "## 5.技术方案\n流程如下图所示。\n"
        "[IMAGE_ASSET: 素材库/流程图.svg | 建模流程图]\n",
        encoding="utf-8",
    )
    out = project / "输出" / "svg.docx"
    r = subprocess.run(
        ["node", str(GEN), str(draft), "--out", str(out)],
        capture_output=True, text=True, cwd=str(ROOT),
    )
    assert r.returncode != 0
    assert "禁止 SVG" in r.stderr


def test_table_header_widths_are_allocated(project):
    """表头优先列宽分配：列宽必须被显式写进表格，且总和≈版心宽。"""
    out, _ = _render(project)
    d = Document(str(out))
    t = d.tables[0]
    widths = [c.width for c in t.columns]
    assert all(w is not None for w in widths), "列宽未被显式分配"
    total = sum(w for w in widths)
    from docx.shared import Emu
    total_cm = Emu(total).cm
    assert 14.0 <= total_cm <= 15.2, f"列宽总和 {total_cm:.2f}cm 偏离版心宽 14.65cm"


def test_marker_as_list_item_does_not_leak(project):
    """`- [TABLE: 名]` 这种挂在列表项上的标记必须照常识别，不能原样漏进 Word。

    大纲体例里标记就是挂在列表项上的，草稿里也可能这么写。
    """
    (project / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n参数如下表所示。\n- [TABLE: 参数表]\n\n| A | B |\n|---|---|\n| 1 | 2 |\n"
        "\n流程如下图所示。\n- [FIGURE: 流程图]\n",
        encoding="utf-8",
    )
    out, _ = _render(project)
    text = _all_text(out)
    assert "[TABLE" not in text and "[FIGURE" not in text
    assert "表1 参数表" in text
    assert "图1 流程图" in text


def test_outline_file_is_excluded_from_render(project):
    """00_大纲.md 是计划不是章节——混进成品会把图表标记重复计入。"""
    (project / "草稿" / "00_大纲.md").write_text(
        "# 大纲\n## 5.技术方案\n- [TABLE: 大纲里的表]\n- [FIGURE: 大纲里的图]\n",
        encoding="utf-8",
    )
    out = project / "输出" / "whole.docx"
    cur = ROOT / ".current_project"
    backup = cur.read_text(encoding="utf-8") if cur.exists() else None
    cur.write_text(f"projects/_render_tmp\n", encoding="utf-8")
    try:
        import shutil
        tmp = ROOT / "projects" / "_render_tmp"
        if tmp.exists():
            shutil.rmtree(tmp)
        shutil.copytree(project, tmp)
        r = subprocess.run(["node", str(GEN), "--out", str(out)],
                           capture_output=True, text=True, cwd=str(ROOT))
        assert r.returncode == 0, r.stderr
        assert "大纲里的表" not in _all_text(out)
        shutil.rmtree(tmp, ignore_errors=True)
    finally:
        if backup is None:
            cur.unlink(missing_ok=True)
        else:
            cur.write_text(backup, encoding="utf-8")


def test_anchor_strip_leaves_no_stray_space(project):
    """中文正文里剥掉锚标记不能留下多余空格——Word 里很显眼。"""
    (project / "草稿" / "05_技术方案.md").write_text(
        "## 3.背景技术\n（1）工况难以辨识。 [D1] 现有系统依赖铭牌参数。\n"
        "\n### 5.1 建模方法 [P1]\n本方法分三步实现。\n",
        encoding="utf-8",
    )
    out, _ = _render(project)
    text = _all_text(out)
    assert "辨识。现有系统" in text, f"锚剥除后留了多余空格: {text!r}"
    assert "5.1 建模方法" in text


def test_table_and_figure_names_may_contain_brackets(project):
    """图表名/提示词含方括号不能被截断（公式已修过同类 bug，图表当时漏了）。"""
    (project / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n参数如下表所示。\n[TABLE: 参数表[含区间]说明]\n\n"
        "| A | B |\n|---|---|\n| 1 | 2 |\n"
        "\n流程如下图所示。\n[FIGURE: 流程图[总体]示意]\n",
        encoding="utf-8",
    )
    out, _ = _render(project)
    text = _all_text(out)
    assert "表1 参数表[含区间]说明" in text
    assert "图1 流程图[总体]示意" in text
    assert "[TABLE" not in text and "[FIGURE" not in text


def test_escaped_pipe_in_table_cell(project):
    r"""技术字段里 `A\|B`（正则、枚举、位运算）不能把单元格劈开。"""
    (project / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n取值如下表所示。\n[TABLE: 取值表]\n\n"
        r"| 字段 | 取值 |" "\n|---|---|\n" r"| 模式 | 高\|中\|低 |" "\n",
        encoding="utf-8",
    )
    out, _ = _render(project)
    d = Document(str(out))
    t = d.tables[0]
    assert len(t.columns) == 2, f"转义竖线把表劈成了 {len(t.columns)} 列"
    assert t.rows[1].cells[1].text == "高|中|低"


def test_headings_carry_word_outline_levels(project):
    """标题必须带 Word 大纲级别——否则导航窗格是空的、也插不了自动目录。

    用 outlineLevel 而非 heading：后者会套 Word 内置 Heading 样式，
    把按范例标定的字体字号覆盖掉。
    """
    import zipfile
    from docx.oxml.ns import qn

    (project / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n总述段。\n\n### 5.1 建模方法 [P1]\n引入段。\n\n"
        "#### （1）参数映射 [P1-1]\n正文。\n",
        encoding="utf-8",
    )
    out, _ = _render(project)
    d = Document(str(out))

    got = {}
    for p in d.paragraphs:
        t = p.text.strip()
        if not t:
            continue
        pPr = p._p.find(qn("w:pPr"))
        lvl = None
        if pPr is not None:
            o = pPr.find(qn("w:outlineLvl"))
            if o is not None:
                lvl = int(o.get(qn("w:val")))
        got[t[:12]] = lvl

    assert got.get("5.技术方案") == 1, f"章标题大纲级别错: {got}"
    assert got.get("5.1 建模方法") == 2, f"节标题大纲级别错: {got}"
    assert got.get("（1）参数映射") == 3, f"小点标题大纲级别错: {got}"
    assert got.get("正文。") is None, "正文段落不该有大纲级别"


def test_outline_level_does_not_override_preset_font(project):
    """加了大纲级别后，字体字号必须仍来自 presets/交底书.json。"""
    out, _ = _render(project)
    d = Document(str(out))
    for p in d.paragraphs:
        if p.text.strip().startswith("5.技术方案"):
            r = p.runs[0]
            assert r.font.size.pt == 14, f"章标题字号被覆盖为 {r.font.size.pt}"
            assert r.bold is True
            return
    raise AssertionError("没找到章标题")


def test_bold_marker_renders_as_bold_not_literal_asterisks(tmp_path):
    """契约要求第 5 章小点写「**解决的问题**：」这类要素前缀。

    此前整段只生成一个 TextRun，`**` 原样漏进 Word 正文（实测被用户抓到）。
    """
    import json as _json, re as _re, subprocess as _sp, zipfile as _zip
    for sub in ("config", "草稿", "输出", "素材库", "inputs"):
        (tmp_path / sub).mkdir()
    (tmp_path / "config" / "项目配置.json").write_text(
        _json.dumps({"发明名称": "一种测试方法"}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "草稿" / "05_技术方案.md").write_text(
        "## 5.技术方案\n### 5.1 某方法 [P1]\n#### （1）某小点 [P1-1]\n"
        "**解决的问题**：完成分层之后，层内仍需在多个合格资源之间确定各自承担多少。\n",
        encoding="utf-8")
    out = tmp_path / "输出" / "out.docx"
    r = _sp.run(["node", str(ROOT / "lib" / "scripts" / "generate_docx.js"),
                 str(tmp_path / "草稿" / "05_技术方案.md"), "--out", str(out)],
                capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0, r.stderr
    with _zip.ZipFile(out) as z:
        xml = z.read("word/document.xml").decode("utf-8")

    texts = _re.findall(r"<w:t[^>]*>(.*?)</w:t>", xml, _re.S)
    assert not any("**" in t for t in texts), "`**` 原样漏进了 Word 正文"

    # 「解决的问题」必须落在一个带 <w:b/> 的 run 里
    runs = _re.findall(r"<w:r>(.*?)</w:r>", xml, _re.S)
    hit = [rn for rn in runs if "解决的问题" in rn]
    assert hit, "没找到「解决的问题」这个 run"
    assert any("<w:b/>" in rn or '<w:b ' in rn for rn in hit), "「解决的问题」没有加粗"

