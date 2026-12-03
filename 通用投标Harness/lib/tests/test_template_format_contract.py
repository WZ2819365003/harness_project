"""End-to-end contract tests for measured framework formatting.

These tests intentionally use temporary projects.  They exercise the public
format binding API, the node renderer, and the whole-document assembler without
touching the repository's active project.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

from check_template_format import (
    check,
    discover_template,
    ensure_template_format,
    merged_config,
    require_source_binding,
    stamp_output,
    prepare_derived_output,
    stamp_derived_output,
)
from extract_template_format import extract_to_config

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
NODE = SCRIPTS / "generate_docx.js"
NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


def test_delivery_format_policy_normalizes_heading_table_and_footer(tmp_path):
    from check_template_format import normalize_output, delivery_format_errors
    template = tmp_path / 'template.docx'
    _framework(template)
    policy = {'字体': '宋体', '字号半磅': 28, '正文行距': 600,
              '表格行距': 480, '首行缩进字符': 200, '文字颜色': '000000',
              '禁止修饰': True, '移除页眉页脚': True}
    _project(tmp_path, template, 文档统一格式=policy)
    ensure_template_format(tmp_path)
    output = tmp_path / 'output.docx'
    d = Document(template)
    p = d.add_paragraph('直接加粗的测试标题', style='Heading 2')
    p.runs[0].bold = True
    d.add_table(rows=1, cols=2).cell(0, 0).text = '表格正文'
    d.save(output)
    assert delivery_format_errors(tmp_path, output)
    normalize_output(tmp_path, output)
    assert delivery_format_errors(tmp_path, output) == []
    doc = Document(output)
    assert doc.paragraphs[-1].runs[0].bold is False
    assert doc.paragraphs[-1].runs[0].font.size.pt == 14
    assert doc.paragraphs[-1]._p.xpath('./w:pPr/w:overflowPunct')[0].get(qn('w:val')) == '0'
    assert doc.tables[0].cell(0, 0).paragraphs[0].paragraph_format.first_line_indent.pt == 0
    xml = _xml(output)
    assert 'headerReference' not in xml and 'footerReference' not in xml


def test_delivery_policy_change_invalidates_previously_rendered_output(tmp_path):
    template = tmp_path / 'template.docx'
    _framework(template)
    _project(tmp_path, template, 文档统一格式={'字体': '宋体', '字号半磅': 28})
    ensure_template_format(tmp_path)
    output = tmp_path / 'output.docx'
    output.write_bytes(template.read_bytes())
    stamp_output(tmp_path, output, 'render')
    cfg_path = tmp_path / 'config/项目配置.json'
    cfg = json.loads(cfg_path.read_text())
    cfg['文档统一格式']['字号半磅'] = 24
    cfg_path.write_text(json.dumps(cfg))
    with pytest.raises(ValueError, match='约束'):
        require_source_binding(tmp_path, output, template)


def test_heading_indent_and_caption_alignment_do_not_inherit_body_indent(tmp_path):
    from check_template_format import normalize_output, delivery_format_errors
    template = tmp_path / 'template.docx'
    _framework(template)
    policy = {'首行缩进字符': 200, '标题首行缩进字符': 0,
              '图表标题首行缩进字符': 0, '图表标题对齐': 'center'}
    _project(tmp_path, template, 文档统一格式=policy)
    d = Document()
    for level in range(1, 7):
        d.add_heading(f'第{level}级标题', level)
    d.add_paragraph('这是正文，仍应首行缩进两个字符。')
    d.add_paragraph('表3-1简化后的表题')
    d.add_paragraph('图3-1 技术关系图')
    d.add_paragraph('正文引用图3-1，不应作为图题居中。')
    d.add_table(rows=1, cols=1).cell(0, 0).text = '表3-1是表内内容'
    output = tmp_path / 'output.docx'
    d.save(output)
    normalize_output(tmp_path, output)
    got = Document(output)
    for p in got.paragraphs[:6]:
        assert p._p.xpath('./w:pPr/w:ind')[0].get(qn('w:firstLineChars')) == '0'
        assert p.paragraph_format.first_line_indent.pt == 0
    for p in got.paragraphs[7:9]:
        assert p.alignment == WD_ALIGN_PARAGRAPH.CENTER
        assert p.paragraph_format.first_line_indent.pt == 0
    for p in (got.paragraphs[6], got.paragraphs[9]):
        assert p._p.xpath('./w:pPr/w:ind')[0].get(qn('w:firstLineChars')) == '200'
        assert p.alignment == WD_ALIGN_PARAGRAPH.LEFT
    assert got.tables[0].cell(0, 0).paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.LEFT
    assert delivery_format_errors(tmp_path, output) == []


def test_delivery_check_detects_heading_indent_and_caption_alignment_regression(tmp_path):
    from check_template_format import normalize_output, delivery_format_errors
    template = tmp_path / 'template.docx'
    _framework(template)
    _project(tmp_path, template, 文档统一格式={
        '首行缩进字符': 200, '标题首行缩进字符': 0,
        '图表标题首行缩进字符': 0, '图表标题对齐': 'center'})
    d = Document()
    d.add_heading('节标题', 2)
    d.add_paragraph('表1-1 表题')
    output = tmp_path / 'output.docx'
    d.save(output)
    normalize_output(tmp_path, output)
    d = Document(output)
    d.paragraphs[0]._p.xpath('./w:pPr/w:ind')[0].set(qn('w:firstLineChars'), '200')
    d.paragraphs[1].alignment = WD_ALIGN_PARAGRAPH.LEFT
    d.save(output)
    errors = delivery_format_errors(tmp_path, output)
    assert any('缩进' in message for message in errors)
    assert any('图表标题' in message and '对齐' in message for message in errors)


def test_picture_grayscale_format_is_required_on_every_image_reference(tmp_path):
    from check_template_format import normalize_output, delivery_format_errors
    from PIL import Image
    template = tmp_path / 'template.docx'
    _framework(template)
    _project(tmp_path, template, 文档统一格式={'禁止彩色图片': True, '正文行距': 600})
    picture = tmp_path / 'color.png'
    Image.new('RGB', (20, 20), 'red').save(picture)
    d = Document(template)
    d.add_picture(str(picture))
    d.add_picture(str(picture))
    output = tmp_path / 'output.docx'
    d.save(output)
    assert delivery_format_errors(tmp_path, output)
    normalize_output(tmp_path, output)
    assert delivery_format_errors(tmp_path, output) == []
    d = Document(output)
    blips = d.element.xpath('.//a:blip')
    assert len(blips) == 2
    assert d.paragraphs[-1].paragraph_format.line_spacing_rule == WD_LINE_SPACING.AT_LEAST
    blips[-1].remove(blips[-1].xpath('./a:grayscl')[0])
    d.save(output)
    assert delivery_format_errors(tmp_path, output)


def test_assembler_can_preserve_generated_numbers_for_unnumbered_framework():
    from assemble_into_framework import retag_heading
    d = Document()
    p = d.add_paragraph('2.1 接口架构', style='Heading 2')
    retag_heading(p._p, {'Heading2': 'Heading2'}, preserve_number=True)
    assert p.text == '2.1 接口架构'


def test_actual_page_limit_requires_render_record_bound_to_output(tmp_path):
    from check_template_format import rendered_page_errors
    template = tmp_path / 'template.docx'
    _framework(template)
    _project(tmp_path, template, 文档统一格式={'页数上限': 200})
    output = tmp_path / 'output.docx'
    output.write_bytes(template.read_bytes())
    assert rendered_page_errors(tmp_path, output)
    record = tmp_path / 'config/排版验收.json'
    record.write_text(json.dumps({'docx_sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
                                 'page_count': 201}))
    assert any('201' in x for x in rendered_page_errors(tmp_path, output))
    record.write_text(json.dumps({'docx_sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
                                 'page_count': 199}))
    assert rendered_page_errors(tmp_path, output) == []
    output.write_bytes(b'changed document')
    assert any('失效' in x for x in rendered_page_errors(tmp_path, output))


def _set_first_line_chars(p, chars=300):
    ind = p._p.get_or_add_pPr().find(qn("w:ind"))
    if ind is None:
        ind = OxmlElement("w:ind")
        p._p.get_or_add_pPr().append(ind)
    ind.set(qn("w:firstLineChars"), str(chars))


def _framework(path: Path, *, paragraphs=24, header="ORIGINAL HEADER"):
    doc = Document()
    section = doc.sections[0]
    section.header.paragraphs[0].text = header
    h = doc.add_paragraph("技术章", style="Heading 1")
    h.alignment = WD_ALIGN_PARAGRAPH.LEFT
    for i in range(paragraphs):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        p.paragraph_format.line_spacing = Pt(21)  # 420 twips
        p.paragraph_format.first_line_indent = Pt(15)
        _set_first_line_chars(p)
        r = p.add_run(f"这是模板正文样本 {i}，用于测量并约束生效格式。")
        r.font.name = "宋体"
        r.font.size = Pt(13)  # 26 half-points
        rpr = r._element.get_or_add_rPr()
        rf = rpr.find(qn("w:rFonts"))
        if rf is None:
            rf = OxmlElement("w:rFonts")
        if rf.getparent() is None:
            rpr.append(rf)
        rf.set(qn("w:eastAsia"), "宋体")
    doc.save(path)


def _project(root: Path, template: Path, **extra):
    (root / "config").mkdir(parents=True, exist_ok=True)
    cfg = {"框架模板": str(template.relative_to(root)), "输出目录": "输出", "草稿目录": "草稿", "电网": "南网"}
    cfg.update(extra)
    (root / "config/项目配置.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")


def _xml(path: Path, member="word/document.xml") -> str:
    with zipfile.ZipFile(path) as z:
        return z.read(member).decode("utf-8")


def _body_format(path: Path, marker: str | None = None):
    xml = ET.fromstring(_xml(path).encode())
    ps = xml.findall(".//w:body/w:p", NS)
    # Framework heading comes first; use the first body paragraph with text after it.
    if marker is None:
        marker = "模板正文样本"
    p = next(p for p in ps if marker in "".join(p.itertext()))
    rpr = p.find(".//w:rPr", NS)
    ppr = p.find("w:pPr", NS)
    rfonts = rpr.find("w:rFonts", NS)
    sz = rpr.find("w:sz", NS)
    spacing = ppr.find("w:spacing", NS)
    ind = ppr.find("w:ind", NS)
    return {
        "eastAsia": rfonts.get("{%s}eastAsia" % NS["w"]),
        "sz": int(sz.get("{%s}val" % NS["w"])) if sz is not None else None,
        "line": int(spacing.get("{%s}line" % NS["w"])) if spacing is not None else None,
        "lineRule": spacing.get("{%s}lineRule" % NS["w"]) if spacing is not None else None,
        "firstLineChars": int(ind.get("{%s}firstLineChars" % NS["w"])) if ind is not None and ind.get("{%s}firstLineChars" % NS["w"]) else None,
        "jc": ppr.find("w:jc", NS).get("{%s}val" % NS["w"]),
    }


def test_measured_contract_ignores_project_format_override_and_caches(tmp_path):
    template = tmp_path / "框架.docx"
    _framework(template)
    _project(tmp_path, template, 格式={"正文字号": 48})

    result = extract_to_config(tmp_path, template)
    fmt = json.loads((tmp_path / "config/格式配置.json").read_text(encoding="utf-8"))
    assert fmt["格式"]["正文字号"] == 26
    assert fmt["格式"]["正文行距"] == 420
    assert fmt["格式"]["正文行距规则"] == "exact"
    assert fmt["格式"]["正文首行缩进字符"] == 300
    assert fmt["格式"]["正文对齐"] == "left"
    assert fmt["格式"]["正文字体"]["eastAsia"] in {"宋体", "仿宋"}
    assert merged_config(tmp_path)["格式"]["正文字号"] == 26

    before = (tmp_path / "config/格式配置.json").read_bytes()
    ensure_template_format(tmp_path)
    assert (tmp_path / "config/格式配置.json").read_bytes() == before

    template.write_bytes(template.read_bytes() + b"changed")
    ensure_template_format(tmp_path)
    after_template_change = (tmp_path / "config/格式配置.json").read_bytes()
    assert after_template_change != before
    fmt = json.loads(after_template_change)
    fmt["格式"]["正文字号"] = 27
    (tmp_path / "config/格式配置.json").write_text(json.dumps(fmt, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="实测格式已被改写"):
        require_source_binding(tmp_path, tmp_path / "missing.docx", template)


def test_template_discovery_and_failures_are_explicit(tmp_path):
    assert discover_template(tmp_path) is None
    assert ensure_template_format(tmp_path) is None
    assert not (tmp_path / "config").exists()
    (tmp_path / "config").mkdir()
    missing = tmp_path / "missing.docx"
    _project(tmp_path, missing)
    with pytest.raises(ValueError, match="不存在"):
        discover_template(tmp_path)
    bad = tmp_path / "坏.docx"
    bad.write_bytes(b"not a zip")
    _project(tmp_path, bad)
    with pytest.raises((ValueError, zipfile.BadZipFile, ET.ParseError)):
        extract_to_config(tmp_path, bad)
    explicit = tmp_path / "显式框架.docx"
    _framework(explicit)
    fmt = extract_to_config(tmp_path, explicit)["config"]
    assert discover_template(tmp_path, explicit) == explicit.resolve()
    assert fmt["模板格式绑定"]["templates"]


def test_node_path_mode_emits_measured_xml_and_sidecar(tmp_path):
    template = tmp_path / "框架.docx"
    _framework(template)
    _project(tmp_path, template)
    extract_to_config(tmp_path, template)
    draft = tmp_path / "草稿.md"
    draft.write_text("## 项目理解\n\n这是生成器输出的实测正文。\n\n[TABLE: 接入核验]\n| 对象 | 记录 |\n|---|---|\n| 资源 | 点表 |\n", encoding="utf-8")
    output = tmp_path / "输出.docx"
    # No explicit project argument: the draft's own config must win over the
    # repository's active project, including when that project has a framework.
    subprocess.run(["node", str(NODE), str(draft), "--out", str(output)], check=True, capture_output=True, text=True)
    got = _body_format(output, "这是生成器输出的实测正文")
    assert got["eastAsia"] in {"宋体", "仿宋"}
    assert got["sz"] == 26  # project config stores the measured half-point value
    assert got["line"] == 420 and got["lineRule"] == "exact"
    assert got["firstLineChars"] == 300
    captions = [p for p in Document(output).paragraphs if '接入核验' in p.text]
    assert len(captions) == 1 and captions[0].paragraph_format.keep_with_next
    sidecar = json.loads(Path(str(output) + ".format.json").read_text(encoding="utf-8"))
    assert sidecar["kind"] == "render" and sidecar["output_sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()


def test_fill_body_honors_xml_contract(tmp_path):
    from fill_template import build_body, configure

    template = tmp_path / "框架.docx"
    _framework(template)
    _project(tmp_path, template)
    extract_to_config(tmp_path, template)
    configure(tmp_path)
    doc = Document()
    els = build_body(doc, "实测填充正文")
    assert els
    p = doc.paragraphs[-1]
    assert p.alignment == WD_ALIGN_PARAGRAPH.LEFT
    assert p.paragraph_format.line_spacing_rule == WD_LINE_SPACING.EXACTLY
    assert p._p.pPr.find(qn("w:ind")).get(qn("w:firstLineChars")) == "300"
    assert p.runs[0].font.size.pt == 13  # config uses half-points


def test_assembly_preserves_framework_and_blocks_stale_sources(tmp_path, monkeypatch):
    template = tmp_path / "框架.docx"
    _framework(template, paragraphs=20)
    _project(tmp_path, template, **{"装配模式": "整本填充", "整本输出名": "整本.docx", "技术标起始章号": 7,
                                  "章节": {"7": {"章号": 7, "中文编号": "七", "标题": "技术章", "draft": "7_技术.md", "out": "7_技术.docx"}}})
    extract_to_config(tmp_path, template)
    draft = tmp_path / "7_技术.md"
    draft.write_text("## 项目理解\n\n装配后的测量正文。\n", encoding="utf-8")
    source = tmp_path / "输出/7_技术.docx"
    source.parent.mkdir()
    subprocess.run(["node", str(NODE), str(draft), "--out", str(source), "--project-root", str(tmp_path)], check=True, capture_output=True, text=True)
    original_hash = hashlib.sha256(template.read_bytes()).hexdigest()
    assert any("交付物" in issue or "缺少" in issue for issue in check(tmp_path, final=True))

    import assemble_into_framework as assembler
    monkeypatch.setattr(assembler, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(assembler, "load_merged", lambda: merged_config(tmp_path))
    monkeypatch.setattr(sys, "argv", ["assemble_into_framework.py"])
    assembler.main()
    whole = tmp_path / "输出/整本.docx"
    assert hashlib.sha256(template.read_bytes()).hexdigest() == original_hash
    assert "ORIGINAL HEADER" in _xml(whole, "word/header1.xml")
    assert "装配后的测量正文" in _xml(whole)
    assert check(tmp_path, final=True) == []

    source.write_bytes(source.read_bytes() + b"stale")
    with pytest.raises(SystemExit):
        assembler.main()


def test_explicit_source_and_deleted_bound_framework_cannot_bypass(tmp_path):
    external = tmp_path / "external.docx"
    _framework(external)
    project = tmp_path / "project"
    project.mkdir()
    extract_to_config(project, external)
    assert discover_template(project) == external
    external.unlink()
    with pytest.raises(ValueError, match="不存在"):
        ensure_template_format(project)
    assert check(project, final=True)


def test_multiple_frameworks_require_target_before_rendering(tmp_path):
    folder = tmp_path / "inputs/标书模板"
    folder.mkdir(parents=True)
    _framework(folder / "甲.docx")
    _framework(folder / "乙.docx")
    with pytest.raises(ValueError, match="多份框架"):
        ensure_template_format(tmp_path)
    _project(tmp_path, folder / "甲.docx")
    assert ensure_template_format(tmp_path)


def test_raw_render_is_not_framework_delivery_and_derived_edits_preserve_binding(tmp_path):
    template = tmp_path / "框架.docx"
    _framework(template)
    _project(tmp_path, template, 装配模式="整本填充", 整本输出名="整本.docx")
    ensure_template_format(tmp_path)
    output = tmp_path / "输出/整本.docx"
    output.parent.mkdir()
    Document().save(output)
    stamp_output(tmp_path, output, "render")
    assert any("尚未装配" in issue for issue in check(tmp_path, final=True))
    stamp_output(tmp_path, output, "assembly")
    ctx = prepare_derived_output(output)
    doc = Document(output)
    doc.add_paragraph("文字精修或插图")
    doc.save(output)
    assert check(tmp_path, final=True)
    stamp_derived_output(ctx, output)
    assert check(tmp_path, final=True) == []
    output.write_bytes(output.read_bytes() + b"external-change")
    with pytest.raises(ValueError, match="记录不一致"):
        prepare_derived_output(output)


def test_requested_fill_failure_never_saves_or_stamps(tmp_path, monkeypatch):
    import fill_template as fill
    template = tmp_path / "框架.docx"
    _framework(template)
    _project(tmp_path, template, 章节={"7": {"标题": "技术章", "draft": "missing.md"}})
    monkeypatch.setattr(fill, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["fill_template.py", "7"])
    with pytest.raises(SystemExit) as exc:
        fill.main()
    assert exc.value.code == 2
    assert not list((tmp_path / "输出").glob("*.docx"))


def test_skip_format_cannot_bypass_and_failure_propagates(tmp_path, monkeypatch):
    import harness_start as start
    template = tmp_path / "框架.docx"
    _framework(template)
    _project(tmp_path, template)
    calls = []

    def run(argv):
        calls.append(argv)
        return 2 if "check_template_format.py" in argv[1] else 0

    monkeypatch.setattr(start, "data_root", lambda: tmp_path)
    monkeypatch.setattr(start, "run", run)
    monkeypatch.setattr(start, "check_manifest", lambda: True)
    monkeypatch.setattr(sys, "argv", ["harness_start.py", "--skip-preprocess", "--skip-format"])
    with pytest.raises(SystemExit) as exc:
        start.main()
    assert exc.value.code == 2
    assert any("check_template_format.py" in argv[1] for argv in calls)
    assert not any("build_point_to_point.py" in argv[1] for argv in calls)


def test_external_framework_fill_and_run_edit_keep_delivery_record(tmp_path, monkeypatch):
    import fill_template as fill
    template = tmp_path / "external.docx"
    _framework(template)
    project = tmp_path / "project"
    (project / "config").mkdir(parents=True)
    (project / "草稿").mkdir()
    (project / "草稿/7.md").write_text("这是要写入外部框架的正文。", encoding="utf-8")
    (project / "config/项目配置.json").write_text(json.dumps({
        "填充目标模板": str(template), "装配模式": "整本填充", "整本输出名": "技术框架_已填充.docx",
        "章节": {"7": {"标题": "技术章", "draft": "7.md"}}}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(fill, "ROOT", project)
    monkeypatch.setattr(sys, "argv", ["fill_template.py", "7"])
    before = template.read_bytes()
    fill.main()
    output = project / "输出/技术框架_已填充.docx"
    assert template.read_bytes() == before
    assert check(project, final=True) == []
    subprocess.run([sys.executable, str(SCRIPTS / "docx_replace.py"), str(output),
                    "--pair", "外部框架=>指定框架", "--apply"], check=True, capture_output=True, text=True)
    assert "指定框架" in _xml(output)
    assert check(project, final=True) == []

