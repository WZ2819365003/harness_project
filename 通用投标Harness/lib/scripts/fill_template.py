#!/usr/bin/env python3
"""把草稿正文填充进既有标书模板 docx（保留模板封面/目录/偏差表/人员表）。

用途：国网-上海技术文件这类"在既有 Word 模板的指定节下填正文"的场景。
区别于 generate_docx.js（从零生成独立 docx）：本脚本只往模板的目标节插入内容，
并复用模板自带的标题自动编号（Heading 1/2/3/4 已配置多级编号）。

用法:
  python3 lib/scripts/fill_template.py 21              # 把 草稿/21_*.md 填进 2.3 对项目的理解 节下
  python3 lib/scripts/fill_template.py 20 21 22        # 多节，依次填进同一份输出
  python3 lib/scripts/fill_template.py --all           # 所有有草稿的撰写节
字体/字号取自 config/运行时配置.json 的「格式」（HT 方案=宋体/一级四号/二级及以下小四）。
"""
from __future__ import annotations
import argparse
import re
import sys
from pathlib import Path

import sys as _s; _s.path.insert(0, str(Path(__file__).resolve().parent)); from _paths import DATA_ROOT as ROOT, HARNESS_ROOT  # 活动项目根；框架资源用 HARNESS_ROOT
sys.path.insert(0, str(Path(__file__).parent))
from load_config import load_merged
from check_template_format import ensure_template_format, discover_template, merged_config, stamp_output

try:
    from docx import Document
    from docx.shared import Pt, RGBColor
    from docx.enum.text import WD_LINE_SPACING, WD_ALIGN_PARAGRAPH
    from docx.enum.table import WD_ALIGN_VERTICAL
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
except ImportError:
    print("需要 python-docx：pip install python-docx"); sys.exit(1)

CFG = {}; FMT = {}; FONT_BODY = {}; FONT_HEAD = {}; SZ_BODY = SZ_TABLE = SZ_CAP = 24
SZ_H = {}; LINE_BODY = 360; LINE_TABLE = 240; INDENT_FIRST = 482
INDENT_CHARS = 200; LINE_RULE = "auto"; BODY_ALIGN = WD_ALIGN_PARAGRAPH.JUSTIFY; HEADER_FILL = "D8D8D8"
DRAFT_DIR = OUT_DIR = TEMPLATE = OUT_FILE = None


def configure(root: Path = ROOT, explicit_template: Path | None = None):
    """Refresh project configuration after measured template format is ensured."""
    global CFG, FMT, FONT_BODY, FONT_HEAD, SZ_BODY, SZ_TABLE, SZ_CAP, SZ_H
    global LINE_BODY, LINE_TABLE, INDENT_FIRST, INDENT_CHARS, LINE_RULE, BODY_ALIGN, HEADER_FILL
    global DRAFT_DIR, OUT_DIR, TEMPLATE, OUT_FILE
    configured_template = discover_template(root, explicit_template)
    if configured_template is None or not configured_template.is_file():
        raise ValueError("须指定一份框架 Word 才能填充")
    ensure_template_format(root, explicit_template=configured_template)
    CFG = merged_config(root)
    FMT = CFG.get("格式", {})
    FONT_BODY = FMT.get("正文字体", {"ascii": "Times New Roman", "hAnsi": "Times New Roman", "eastAsia": "宋体", "cs": "Times New Roman"})
    FONT_HEAD = FMT.get("标题字体", {"ascii": "宋体", "hAnsi": "宋体", "eastAsia": "宋体", "cs": "宋体"})
    SZ_BODY = FMT.get("正文字号", 24); SZ_TABLE = FMT.get("表格字号", 21); SZ_CAP = FMT.get("图注表注字号", 21)
    # extractor calls section levels 节/子节; retain legacy 二级/三级 aliases.
    SZ_H = {2: FMT.get("节标题字号", FMT.get("二级标题字号", 24)),
            3: FMT.get("子节标题字号", FMT.get("三级标题字号", 24)),
            4: FMT.get("四级标题字号", 24)}
    LINE_BODY = FMT.get("正文行距", 360); LINE_TABLE = FMT.get("表格行距", 240)
    INDENT_CHARS = FMT.get("正文首行缩进字符", 200)
    try:
        INDENT_CHARS = int(INDENT_CHARS) if 100 <= int(INDENT_CHARS) <= 400 else 200   # 越界=误测，回退2字
    except (TypeError, ValueError):
        INDENT_CHARS = 200
    INDENT_FIRST = FMT.get("正文首行缩进", round(INDENT_CHARS * 240 / 100))
    LINE_RULE = FMT.get("正文行距规则", "auto")
    BODY_ALIGN = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER,
                  "right": WD_ALIGN_PARAGRAPH.RIGHT, "both": WD_ALIGN_PARAGRAPH.JUSTIFY,
                  "justify": WD_ALIGN_PARAGRAPH.JUSTIFY}.get(FMT.get("正文对齐"), WD_ALIGN_PARAGRAPH.JUSTIFY)
    HEADER_FILL = FMT.get("表头底色", "D8D8D8")
    DRAFT_DIR = root / CFG.get("草稿目录", "草稿"); OUT_DIR = root / CFG.get("输出目录", "输出")
    TEMPLATE = configured_template
    OUT_FILE = OUT_DIR / "技术框架_已填充.docx"


# ─── 字体/格式辅助 ────────────────────────────────────────────────────────────

def set_run_font(run, font, size_half_pt, bold=False):
    run.font.size = Pt(size_half_pt / 2)
    run.bold = bold
    run.font.name = font["ascii"]
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.append(rFonts)
    rFonts.set(qn("w:ascii"), font["ascii"])
    rFonts.set(qn("w:hAnsi"), font["hAnsi"])
    rFonts.set(qn("w:eastAsia"), font["eastAsia"])
    rFonts.set(qn("w:cs"), font.get("cs", font["ascii"]))


def add_runs_with_bold(paragraph, text, font, size):
    """解析 **粗体** 行内标记。"""
    parts = re.split(r"(\*\*.+?\*\*)", text)
    for part in parts:
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            r = paragraph.add_run(part[2:-2]); set_run_font(r, font, size, bold=True)
        else:
            r = paragraph.add_run(part); set_run_font(r, font, size, bold=False)


def shade_cell(cell, fill):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear"); shd.set(qn("w:color"), "auto"); shd.set(qn("w:fill"), fill)
    tcPr.append(shd)


def set_cell_vcenter(cell):
    cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER


def set_table_borders(table):
    tblPr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{edge}")
        e.set(qn("w:val"), "single"); e.set(qn("w:sz"), "4")
        e.set(qn("w:space"), "0"); e.set(qn("w:color"), "auto")
        borders.append(e)
    tblPr.append(borders)


def set_body_spacing(paragraph, indent=True):
    pf = paragraph.paragraph_format
    # python-docx exposes the common 1.5/single enums; measured exact or
    # atLeast values need an explicit point spacing.
    rule = str(LINE_RULE or "auto").lower()
    if rule in ("exact", "exactly"):
        pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        pf.line_spacing = Pt(LINE_BODY / 20)
    elif rule in ("atleast", "at_least"):
        pf.line_spacing_rule = WD_LINE_SPACING.AT_LEAST
        pf.line_spacing = Pt(LINE_BODY / 20)
    elif rule in ("single",):
        pf.line_spacing_rule = WD_LINE_SPACING.SINGLE
    elif rule in ("double",):
        pf.line_spacing_rule = WD_LINE_SPACING.DOUBLE
    else:
        pf.line_spacing = LINE_BODY / 240
    pf.alignment = BODY_ALIGN
    if indent:
        pf.first_line_indent = Pt(INDENT_FIRST / 20)
        paragraph._p.get_or_add_pPr().get_or_add_ind().set(qn("w:firstLineChars"), str(INDENT_CHARS))
    else:
        pf.first_line_indent = Pt(0)


# ─── 草稿解析 → 文档块 ────────────────────────────────────────────────────────

def parse_md_blocks(lines):
    """产出块列表：('h',level,text) / ('p',text) / ('sub',text) /
       ('table',rows) / ('table_cap',name) / ('image',desc,name) / ('list',text)"""
    blocks = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i].rstrip()
        s = line.strip()
        if not s or re.match(r"^---+$", s) or s.startswith(">"):
            i += 1; continue
        hm = re.match(r"^(#{2,4})\s+(.*)$", s)
        if hm:
            lvl = len(hm[1])
            if lvl == 4:
                blocks.append(("sub", hm[2].strip()))
            else:
                blocks.append(("h", lvl, hm[2].strip()))
            i += 1; continue
        cap = re.match(r"^\[TABLE:\s*([^\]]+)\]$", s, re.I)
        if cap:
            blocks.append(("table_cap", cap[1].strip())); i += 1; continue
        img = re.match(r"^\[IMAGE:\s*([^\]|]+?)(?:\s*\|\s*([^\]]+))?\]$", s, re.I)
        if img:
            blocks.append(("image", img[1].strip(), (img[2] or "").strip())); i += 1; continue
        if s.startswith("|"):
            tbl = []
            while i < n and lines[i].strip().startswith("|"):
                row = lines[i].strip()
                i += 1
                if re.match(r"^\|[-:\s|]+\|?$", row):
                    continue
                cells = [c.strip() for c in row.strip().strip("|").split("|")]
                tbl.append(cells)
            if tbl:
                blocks.append(("table", tbl))
            continue
        if re.match(r"^[-•]\s+", s) or re.match(r"^\d+[.、]\s+", s):
            blocks.append(("list", re.sub(r"^[-•]\s+", "", s)))
            i += 1; continue
        blocks.append(("p", s)); i += 1
    return blocks


# ─── 构建段落/表格元素（先 append 到文档末尾，稍后移动到锚点后）───────────────

def build_heading(doc, level, text):
    style = f"Heading {level + 1}"  # md ## → Heading 3，### → Heading 4（模板自动编号）
    p = doc.add_paragraph(style=style)
    r = p.add_run(text)
    set_run_font(r, FONT_HEAD, SZ_H.get(level, SZ_BODY), bold=True)
    return [p._p]


def build_submodule(doc, text):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    pf.first_line_indent = Pt(0)
    r = p.add_run(text)
    set_run_font(r, FONT_HEAD, SZ_BODY, bold=True)
    return [p._p]


def build_body(doc, text, indent=True):
    p = doc.add_paragraph()
    set_body_spacing(p, indent=indent)
    add_runs_with_bold(p, text, FONT_BODY, SZ_BODY)
    return [p._p]


def build_caption(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    r = p.add_run(text)
    set_run_font(r, FONT_BODY, SZ_CAP, bold=True)
    return [p._p]


def build_image(doc, desc, caption):
    p = doc.add_paragraph()
    p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pPr = p._p.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    for edge in ("top", "left", "bottom", "right"):
        e = OxmlElement(f"w:{edge}")
        e.set(qn("w:val"), "single"); e.set(qn("w:sz"), "4")
        e.set(qn("w:space"), "4"); e.set(qn("w:color"), "CCCCCC")
        pbdr.append(e)
    pPr.append(pbdr)
    r = p.add_run(f"[配图待替换：{desc}]")
    set_run_font(r, FONT_BODY, SZ_CAP, bold=False)
    r.font.color.rgb = RGBColor(0x88, 0x88, 0x88)
    els = [p._p]
    if caption:
        els += build_caption(doc, caption)
    return els


def build_table(doc, rows):
    ncol = max(len(r) for r in rows)
    table = doc.add_table(rows=len(rows), cols=ncol)
    set_table_borders(table)
    for ri, row in enumerate(rows):
        for ci in range(ncol):
            cell = table.cell(ri, ci)
            set_cell_vcenter(cell)
            txt = row[ci] if ci < len(row) else ""
            para = cell.paragraphs[0]
            para.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE
            para.alignment = WD_ALIGN_PARAGRAPH.CENTER if ri == 0 else WD_ALIGN_PARAGRAPH.LEFT
            r = para.add_run(txt)
            set_run_font(r, FONT_BODY, SZ_TABLE, bold=(ri == 0))
            if ri == 0:
                shade_cell(cell, HEADER_FILL)
    # 表头跨页重复
    trPr = table.rows[0]._tr.get_or_add_trPr()
    th = OxmlElement("w:tblHeader"); th.set(qn("w:val"), "true"); trPr.append(th)
    return [table._tbl]


# ─── 定位锚点并插入 ───────────────────────────────────────────────────────────

def strip_placeholder(text):
    return re.sub(r"[（(]如有[，,]?格式自拟[）)]", "", text).strip()


def find_anchor(doc, title):
    for p in doc.paragraphs:
        if p.style.name.startswith("Heading") and (title in p.text):
            return p
    return None


def fill_section(doc, chap):
    title = chap["标题"]
    sec_no = chap.get("节编号", str(chap.get("章号", "")))
    draft = DRAFT_DIR / chap["draft"]
    if not draft.exists():
        print(f"  ⚠ 跳过 {sec_no} {title}：草稿不存在 {chap['draft']}"); return False
    anchor = find_anchor(doc, title)
    if anchor is None:
        print(f"  ❌ 未在模板中找到「{title}」对应标题，无法填充"); return False

    # 清理标题里的"(如有，格式自拟)"
    clean = strip_placeholder(anchor.text)
    if clean != anchor.text:
        for r in list(anchor.runs):
            r.text = ""
        if anchor.runs:
            anchor.runs[0].text = clean
        else:
            anchor.add_run(clean)

    lines = draft.read_text(encoding="utf-8").splitlines()
    blocks = parse_md_blocks(lines)
    if not blocks:
        print(f"  ❌ 草稿为空，无法填充：{draft}")
        return False

    fig_no = tbl_no = 0
    pending_cap = None
    new_elements = []
    for blk in blocks:
        kind = blk[0]
        if kind == "h":
            new_elements += build_heading(doc, blk[1], blk[2])
        elif kind == "sub":
            new_elements += build_submodule(doc, blk[1])
        elif kind == "p":
            new_elements += build_body(doc, blk[1])
        elif kind == "list":
            new_elements += build_body(doc, blk[1], indent=False)
        elif kind == "table_cap":
            tbl_no += 1
            pending_cap = f"表{sec_no}-{tbl_no} {blk[1]}"
        elif kind == "table":
            if pending_cap:
                new_elements += build_caption(doc, pending_cap); pending_cap = None
            new_elements += build_table(doc, blk[1])
        elif kind == "image":
            fig_no += 1
            cap = f"图{sec_no}-{fig_no} {blk[2]}" if blk[2] else ""
            new_elements += build_image(doc, blk[1], cap)

    # 依文档顺序移动到锚点之后
    ref = anchor._p
    for el in new_elements:
        ref.addnext(el)
        ref = el
    print(f"  ✅ {sec_no} {title}：插入 {len(new_elements)} 个块（图{fig_no} 表{tbl_no}）")
    return True


def main():
    # Configuration is deliberately initialized here, after imports, so an
    # import of this module never writes measured format state.
    ap = argparse.ArgumentParser(description="把草稿填充进既有标书模板 docx")
    ap.add_argument("prefixes", nargs="*", help="章节编号，如 21")
    ap.add_argument("--all", action="store_true", help="所有有草稿的撰写节")
    args = ap.parse_args()
    try:
        configure(ROOT)
        if OUT_FILE.resolve() == TEMPLATE.resolve():
            raise ValueError("输出路径不能覆盖原框架 Word")
    except (ValueError, OSError) as exc:
        print(f"❌ 框架格式：{exc}", file=sys.stderr)
        sys.exit(2)

    if not TEMPLATE.exists():
        print(f"❌ 模板不存在: {TEMPLATE}"); sys.exit(1)

    chapters = CFG.get("章节", {})
    if args.all:
        prefixes = [p for p, c in chapters.items() if (DRAFT_DIR / c.get("draft", "__missing__")).is_file()]
    else:
        prefixes = args.prefixes
    if not prefixes:
        print("用法: python3 lib/scripts/fill_template.py <编号...>  或  --all")
        print(f"可用编号: {', '.join(chapters.keys())}"); sys.exit(1)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    doc = Document(str(TEMPLATE))
    print(f"📄 模板: {TEMPLATE.relative_to(ROOT) if TEMPLATE.is_relative_to(ROOT) else TEMPLATE}")
    ok, failed = 0, []
    for pfx in prefixes:
        chap = chapters.get(pfx)
        if not chap:
            print(f"  ❌ 配置无此编号: {pfx}"); failed.append(pfx); continue
        if fill_section(doc, chap):
            ok += 1
        else:
            failed.append(pfx)
    if failed or not ok:
        print(f"❌ 填充未完成，不保存交付物：{', '.join(failed)}", file=sys.stderr)
        sys.exit(2)
    doc.save(str(OUT_FILE))
    stamp_output(ROOT, OUT_FILE, "fill", TEMPLATE)
    print(f"💾 已保存: {OUT_FILE.relative_to(ROOT)}（成功填充 {ok} 节）")


if __name__ == "__main__":
    main()
