#!/usr/bin/env python3
"""框架 Word 格式契约：出件前实测，装配前核验，验收时只读。"""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import sys

from _paths import DATA_ROOT, HARNESS_ROOT


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def delivery_policy(root: Path) -> dict:
    return read_json(Path(root) / 'config/项目配置.json').get('文档统一格式') or {}


def policy_fingerprint(root: Path) -> str | None:
    policy = delivery_policy(root)
    return hashlib.sha256(json.dumps(policy, ensure_ascii=False, sort_keys=True).encode()).hexdigest() if policy else None


def _paragraphs(doc):
    yield from doc.paragraphs
    def cells(table):
        for row in table.rows:
            for cell in row.cells:
                yield from cell.paragraphs
                for nested in cell.tables:
                    yield from cells(nested)
    for table in doc.tables:
        yield from cells(table)


def _paragraph_layout(p, policy):
    """复用既有标题/图表题识别，分别消费正文、标题及图表题的排版配置。"""
    from docx.oxml.ns import qn
    from check_assembly import _is_heading
    from check_layout_adjacency import FIGCAP_RE, TBLCAP_RE
    picture = bool(p._p.xpath('.//w:drawing|.//w:pict'))
    table = any(parent.tag == qn('w:tc') for parent in p._p.iterancestors())
    heading = not table and _is_heading(p)
    caption = not table and not heading and bool(
        FIGCAP_RE.match(p.text.strip()) or TBLCAP_RE.match(p.text.strip()))
    chars = policy.get('首行缩进字符')
    if table or picture:
        chars = 0
    elif heading:
        chars = policy.get('标题首行缩进字符', chars)
    elif caption:
        chars = policy.get('图表标题首行缩进字符', chars)
    align = 'center' if picture else policy.get('图表标题对齐', 'left') if caption else 'left'
    return picture, table, caption, chars, align


def _alignment(value):
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    choices = {'left': WD_ALIGN_PARAGRAPH.LEFT, 'center': WD_ALIGN_PARAGRAPH.CENTER,
               'right': WD_ALIGN_PARAGRAPH.RIGHT, 'justify': WD_ALIGN_PARAGRAPH.JUSTIFY}
    if value not in choices:
        raise ValueError(f'不支持的段落对齐配置：{value}')
    return choices[value]


def normalize_output(root: Path, output: Path) -> None:
    """Apply declared delivery typography at the existing render/assembly stamp boundary.

    This opt-in policy handles textual tender rules that override residual template
    styling. It never rewrites the retained template or changes bid content.
    """
    policy = delivery_policy(root)
    if not policy:
        return
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
    from docx.shared import Pt, RGBColor
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    doc = Document(output)

    def run_format(obj):
        if not hasattr(obj, 'font'):
            return
        font = obj.font
        if policy.get('字体'):
            font.name = policy['字体']
            element = obj._element
            rpr = element.get_or_add_rPr()
            rf = rpr.find(qn('w:rFonts'))
            if rf is None:
                rf = OxmlElement('w:rFonts'); rpr.append(rf)
            for key in list(rf.attrib):
                del rf.attrib[key]
            for key in ('ascii', 'hAnsi', 'eastAsia', 'cs'):
                rf.set(qn('w:' + key), policy['字体'])
        if policy.get('字号半磅'):
            font.size = Pt(policy['字号半磅'] / 2)
        if policy.get('文字颜色'):
            font.color.rgb = RGBColor.from_string(policy['文字颜色'])
            for color in obj._element.xpath('./w:rPr/w:color'):
                for key in list(color.attrib):
                    if key != qn('w:val'):
                        del color.attrib[key]
        if policy.get('禁止修饰'):
            font.bold = False; font.italic = False; font.underline = False
            font.strike = False; font.double_strike = False
            for node in obj._element.xpath('./w:rPr/w:highlight'):
                node.getparent().remove(node)

    for style in doc.styles:
        run_format(style)
    for p in list(_paragraphs(doc)):
        picture, table, _, chars, align = _paragraph_layout(p, policy)
        if not p.text and not picture and not table and not p._p.xpath('.//w:fldChar|./w:pPr/w:sectPr'):
            p._p.getparent().remove(p._p)
            continue
        pf = p.paragraph_format
        pf.alignment = _alignment(align)
        pf.space_before = Pt(0); pf.space_after = Pt(0)
        # Do not let CJK hanging punctuation cross the declared content box.
        overflow = p._p.get_or_add_pPr().find(qn('w:overflowPunct'))
        if overflow is None:
            overflow = OxmlElement('w:overflowPunct'); p._p.get_or_add_pPr().append(overflow)
        overflow.set(qn('w:val'), '0')
        line = policy.get('表格行距' if table else '正文行距')
        if line:
            # Inline drawings need their natural height; exact text line spacing
            # would clip tall diagrams in Word and LibreOffice.
            pf.line_spacing_rule = WD_LINE_SPACING.AT_LEAST if picture else WD_LINE_SPACING.EXACTLY
            pf.line_spacing = Pt(line / 20)
        if chars is not None:
            size = policy.get('字号半磅', 28)
            pf.left_indent = Pt(0); pf.right_indent = Pt(0)
            pf.first_line_indent = Pt(chars / 100 * size / 2)
            ind = p._p.get_or_add_pPr().find(qn('w:ind'))
            ind.set(qn('w:firstLineChars'), str(chars))
            for key in ('hanging', 'hangingChars', 'leftChars', 'rightChars'):
                ind.attrib.pop(qn('w:' + key), None)
        for run in p.runs:
            run_format(run)
    for table in doc.tables:
        table.alignment = 1  # centered table; text remains left aligned
        for row in table.rows:
            for cell in row.cells:
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        for shade in table._tbl.xpath('.//w:shd'):
            shade.getparent().remove(shade)
        for edge in table._tbl.xpath('.//w:tblBorders/*'):
            edge.set(qn('w:color'), '000000')
    if policy.get('移除页眉页脚'):
        for section in doc.sections:
            for node in section._sectPr.xpath('./w:headerReference|./w:footerReference'):
                section._sectPr.remove(node)
    if policy.get('禁止彩色图片'):
        # Native Word picture formatting preserves source assets while making
        # the electronic and printed document explicitly achromatic.
        for blip in doc.element.xpath('.//a:blip'):
            if not blip.xpath('./a:grayscl'):
                blip.append(OxmlElement('a:grayscl'))
    doc.core_properties.author = ''; doc.core_properties.last_modified_by = ''
    doc.save(output)


def delivery_format_errors(root: Path, output: Path) -> list[str]:
    policy = delivery_policy(root)
    if not policy:
        return []
    from docx import Document
    from docx.oxml.ns import qn
    doc = Document(output)
    errors = set()
    if policy.get('移除页眉页脚') and doc.element.xpath('.//w:headerReference|.//w:footerReference'):
        errors.add('仍有页眉或页脚引用')
    for p in _paragraphs(doc):
        if not p.text.strip():
            continue
        _, table, caption, chars, align = _paragraph_layout(p, policy)
        if chars is not None:
            indent = p._p.xpath('./w:pPr/w:ind')
            if not indent or indent[0].get(qn('w:firstLineChars')) != str(chars):
                errors.add('段落首行缩进未按对应文字角色的约束执行')
        if caption and '图表标题对齐' in policy and p.alignment != _alignment(align):
            errors.add('图表标题对齐未按约束执行')
        spacing = p._p.xpath('./w:pPr/w:spacing')
        target = policy.get('表格行距' if table else '正文行距')
        if target and (not spacing or spacing[0].get(qn('w:line')) != str(target) or spacing[0].get(qn('w:lineRule')) != 'exact'):
            errors.add('段落行距未按文字约束执行')
        for r in p.runs:
            if not r.text:
                continue
            if policy.get('字号半磅') and (r.font.size is None or r.font.size.pt * 2 != policy['字号半磅']):
                errors.add('文字字号未按文字约束执行')
            if policy.get('禁止修饰') and (r.bold or r.italic or r.underline or r.font.strike):
                errors.add('仍有加粗倾斜下划线等禁止修饰')
            if policy.get('字体'):
                fonts = r._r.xpath('./w:rPr/w:rFonts')
                if not fonts or any(fonts[0].get(qn('w:'+key)) != policy['字体'] for key in ('ascii','hAnsi','eastAsia','cs')):
                    errors.add('文字字体未按文字约束执行')
            if policy.get('文字颜色') and str(r.font.color.rgb) != policy['文字颜色']:
                errors.add('文字颜色未按文字约束执行')
    if policy.get('禁止彩色图片'):
        from PIL import Image, ImageChops
        from io import BytesIO
        for rid, rel in doc.part.rels.items():
            if 'image' not in rel.reltype or rel.is_external:
                continue
            references = [b for b in doc.element.xpath('.//a:blip')
                          if b.get(qn('r:embed')) == rid]
            if references and all(b.xpath('./a:grayscl') for b in references):
                continue
            im = Image.open(BytesIO(rel.target_part.blob)).convert('RGB')
            r, g, b = im.split()
            if ImageChops.difference(r,g).getbbox() or ImageChops.difference(g,b).getbbox():
                errors.add('嵌入图片仍含彩色像素')
    return sorted(errors)


def rendered_page_errors(root: Path, output: Path) -> list[str]:
    """Use an actual render count tied to this exact DOCX, not cached Word metadata."""
    maximum = delivery_policy(root).get('页数上限')
    if not maximum:
        return []
    record = read_json(Path(root) / 'config/排版验收.json')
    if record.get('docx_sha256') != sha256(output):
        return ['实际渲染页数记录缺失或已失效，须按当前交付件重新渲染']
    count = record.get('page_count')
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        return ['实际渲染页数记录无效']
    return [f'实际渲染{count}页，超过{maximum}页上限'] if count > maximum else []


def discover_template(root: Path, explicit_template=None) -> Path | None:
    """只识别已声明或模板目录内的 Word，避免把招标正文当作框架。"""
    root = Path(root).resolve()
    project = read_json(root / "config/项目配置.json")
    fmt = read_json(root / "config/格式配置.json")
    manifest = read_json(root / "inputs/归档清单.json")
    declared = (explicit_template or project.get("框架模板") or project.get("填充目标模板")
                or fmt.get("模板文件") or manifest.get("主文件", {}).get("标书模板"))
    if not declared and fmt.get("模板格式绑定"):
        sources = fmt["模板格式绑定"].get("templates", [])
        if len(sources) == 1:
            declared = sources[0]["path"]
        else:
            raise ValueError("已绑定多份框架 Word，须明确本次目标框架，不能按无框架处理")
    if declared:
        path = Path(declared)
        path = (root / path).resolve() if not path.is_absolute() else path.resolve()
        if not path.exists():
            raise ValueError(f"框架 Word 不存在：{path}")
        if path.is_file() and path.suffix.lower() != ".docx":
            raise ValueError(f"框架必须为 .docx：{path}")
        if path.is_dir():
            docs = sorted(p for p in path.glob("*.docx") if not p.name.startswith("~$"))
            if len(docs) != 1:
                raise ValueError("框架目录须明确一份目标 Word，请在项目配置中指定 框架模板 文件")
            return docs[0]
        return path
    for folder in (root / "inputs/标书模板", root / "输入/标书模板"):
        docs = sorted(p for p in folder.glob("*.docx") if not p.name.startswith("~$"))
        if docs:
            if len(docs) > 1:
                raise ValueError("发现多份框架 Word，请在项目配置中指定本次目标 框架模板 文件")
            return docs[0]
    docs = sorted({p for folder in (root / "输入", root / "inputs")
                   for p in folder.rglob("*.docx")
                   if not p.name.startswith("~$") and any(k in p.stem for k in ("框架", "模板"))})
    if len(docs) > 1:
        raise ValueError("发现多份框架 Word，请在项目配置中指定 框架模板")
    return docs[0] if docs else None


def binding_errors(root: Path, template: Path, fmt: dict) -> list[str]:
    from extract_template_format import format_fingerprint, template_fingerprints
    binding = fmt.get("模板格式绑定", {})
    if binding.get("version") != 1:
        return ["未完成绑定框架 Word 的格式实测"]
    errors = []
    if binding.get('delivery_policy_sha256') != policy_fingerprint(root):
        errors.append('文档统一格式约束已变更，须重新实测并生成章节')
    if binding.get("templates") != template_fingerprints(template):
        errors.append("框架 Word 已变更，须重新实测并生成章节")
    if binding.get("extractor_sha256") != sha256(Path(__file__).with_name("extract_template_format.py")):
        errors.append("格式提取器已变更，须重新实测")
    if binding.get("format_sha256") != format_fingerprint({"格式": fmt.get("格式", {}), "页眉页脚": fmt.get("页眉页脚", {})}):
        errors.append("实测格式已被改写，须重新实测")
    return errors


def ensure_template_format(root: Path, explicit_template=None) -> dict | None:
    """生成入口调用；模板/提取器/采用参数不变时不重复解析、不重写。"""
    root = Path(root).resolve()
    template = discover_template(root, explicit_template)
    if template is None:
        return None
    path = root / "config/格式配置.json"
    fmt = read_json(path)
    if binding_errors(root, template, fmt):
        from extract_template_format import extract_to_config
        grid = read_json(root / "config/项目配置.json").get("电网")
        fmt = extract_to_config(root, template, grid=grid)["config"]
        if policy_fingerprint(root):
            fmt['模板格式绑定']['delivery_policy_sha256'] = policy_fingerprint(root)
            (root / 'config/格式配置.json').write_text(json.dumps(fmt, ensure_ascii=False, indent=2), encoding='utf-8')
    errors = binding_errors(root, template, fmt)
    if errors:
        raise ValueError("；".join(errors))
    return fmt["模板格式绑定"]


def merged_config(root: Path) -> dict:
    from load_config import _deep_merge
    project = read_json(root / "config/项目配置.json")
    fmt = read_json(root / "config/格式配置.json")
    grid = project.get("电网") or fmt.get("电网") or "南网"
    preset = read_json(HARNESS_ROOT / f"assets/presets/{grid}.json")
    merged = _deep_merge(_deep_merge(preset, fmt), project)
    # 实测采用值（含明确回退项）高于通用项目覆盖，保证生成器真正使用模板参数。
    if fmt.get("模板格式绑定"):
        for key in ("格式", "页眉页脚", "模板格式绑定"):
            if key in fmt:
                merged[key] = deepcopy(fmt[key])
    return merged


def stamp_output(root: Path, output: Path, kind: str, explicit_template=None) -> None:
    template = discover_template(root, explicit_template)
    if template is None:
        return
    fmt = read_json(root / "config/格式配置.json")
    errors = binding_errors(root, template, fmt)
    if errors:
        raise ValueError("；".join(errors))
    output = Path(output)
    normalize_output(root, output)
    problems = delivery_format_errors(root, output)
    if problems:
        raise ValueError('交付文字格式约束未满足：' + '；'.join(problems))
    record = {"kind": kind, "project_root": str(Path(root).resolve()),
              "binding": fmt["模板格式绑定"], "output_sha256": sha256(output)}
    Path(str(output) + ".format.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")


def require_source_binding(root: Path, output: Path, template: Path, kinds=None) -> None:
    fmt = read_json(root / "config/格式配置.json")
    errors = binding_errors(root, template, fmt)
    record = read_json(Path(str(output) + ".format.json"))
    if record.get("binding") != fmt.get("模板格式绑定") or not record.get("binding"):
        errors.append(f"{output.name} 未按当前框架格式生成，请重新渲染")
    if output.exists() and record.get("output_sha256") != sha256(output):
        errors.append(f"{output.name} 与格式记录不一致，请重新渲染或装配")
    if not output.exists():
        errors.append(f"缺少交付物：{output}")
    if kinds and record.get("kind") not in kinds:
        errors.append(f"{output.name} 尚未装配进框架 Word")
    if errors:
        raise ValueError("；".join(errors))


def prepare_derived_output(source: Path):
    """插图/精修前核验来源；返回用于写盘后延续记录的上下文。"""
    source = Path(source).resolve()
    record = read_json(Path(str(source) + ".format.json"))
    root = next((p for p in source.parents if (p / "config").is_dir()), source.parent)
    if record.get("project_root"):
        root = Path(record["project_root"])
    template = discover_template(root)
    if template is None:
        if record:
            raise ValueError("已有框架格式记录，但其框架 Word 无法定位")
        return None
    if source == template.resolve():
        raise ValueError("不可原地修改原框架 Word，请先生成或装配交付副本")
    require_source_binding(root, source, template)
    return root, record["kind"], template


def stamp_derived_output(context, output: Path) -> None:
    if context is not None:
        root, kind, template = context
        stamp_output(root, output, kind, template)


def check(root: Path, final=False) -> list[str]:
    """验收只读；整本填充须证明交付物确由原框架装配。"""
    try:
        template = discover_template(root)
        if template is None:
            return []
        fmt = read_json(root / "config/格式配置.json")
        errors = binding_errors(root, template, fmt)
        cfg = merged_config(root)
        out_dir = root / cfg.get("输出目录", "输出")
        if final and cfg.get("装配模式") == "整本填充":
            require_source_binding(root, out_dir / cfg.get("整本输出名", "投标文件（技术标已填）.docx"), template, {"assembly", "fill"})
            errors.extend(delivery_format_errors(root, out_dir / cfg.get('整本输出名', '投标文件（技术标已填）.docx')))
            errors.extend(rendered_page_errors(root, out_dir / cfg.get('整本输出名', '投标文件（技术标已填）.docx')))
        elif final:
            for chap in cfg.get("章节", {}).values():
                if chap.get("out"):
                    require_source_binding(root, out_dir / chap["out"], template, {"assembly", "fill"})
        return errors
    except (ValueError, OSError, KeyError) as exc:
        return [str(exc)]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project-root", type=Path, default=DATA_ROOT)
    ap.add_argument("--template")
    ap.add_argument("--ensure", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--final", action="store_true")
    ap.add_argument("--stamp", type=Path)
    ap.add_argument("--kind", choices=["render", "assembly", "fill"], default="render")
    args = ap.parse_args()
    try:
        with redirect_stdout(io.StringIO()) if args.json else redirect_stdout(sys.stdout):
            if args.ensure:
                ensure_template_format(args.project_root, args.template)
            if args.stamp:
                stamp_output(args.project_root, args.stamp, args.kind, args.template)
        if args.json:
            print(json.dumps(merged_config(args.project_root), ensure_ascii=False))
        elif not args.ensure and not args.stamp:
            errors = check(args.project_root, args.final)
            if errors:
                raise ValueError("；".join(errors))
            print("✅ 框架 Word 格式绑定通过（无框架时不适用）")
    except Exception as exc:
        print(f"❌ 框架格式：{exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
