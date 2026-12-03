#!/usr/bin/env python3
"""整本装配：把已生成的技术分章 docx 灰填进"整份框架 docx"，输出一份完整《投标文件》。

适用 项目配置.json "装配模式"=="整本填充"（框架是一份带一~十章占位的整文档，如安徽省招标集团框架）。
"分章" 模式的框架（每章一个文件）无需本脚本，直接用 generate_docx.js 分别出件即可。

做法（幂等的"清空再填充"）：
  1. 打开 框架模板 docx（输入/…框架.docx）。
  2. 对每个技术章（章号 >= 技术标起始章号），按章【标题】在框架里找到对应的一级标题段（Heading 1）。
  3. 删除该标题段与"下一个一级标题段"之间的全部内容（无论框架原来是空占位还是已被手工填过）。
  4. 打开该章已生成的分章 docx（输出/XX_技术_*.docx），把其正文块（跳过开头的"章标题"段与结尾 sectPr）
     原样复制插入到框架标题段之后——保留分章 docx 的实测格式（小四等），不重排不掉图。
  5. 商务/资格等非技术章（一~六）原封不动。
  6. 另存为 输出/<整本输出名>。

前置：各技术分章 docx 已由 generate_docx.js 生成（格式正确）。若分章内嵌真实图片，
装配时会同步搬运图片关系(rels)与 media，避免整本打开后图片丢失。

用法：
  python3 lib/scripts/assemble_into_framework.py
  python3 lib/scripts/assemble_into_framework.py --template path/to/框架.docx --out 完整.docx
"""
from __future__ import annotations
import re
import sys
import argparse
from io import BytesIO
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa
from load_config import load_merged

try:
    import docx
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
except ImportError:
    print("❌ 需要 python-docx：pip install python-docx", file=sys.stderr)
    sys.exit(1)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R_EMBED = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"

# 分章 docx 的标题 pStyle（HeadingN）→ 框架模板自带的同名标题样式 styleId（动态解析，不写死）。
# 不另起炉灶：节/子节/子模块标题改用框架的 Heading N 样式，编号交给框架多级列表自动生成。
# 关键：各框架的 styleId 排布不同（如成都 heading2=2/heading3=32，且另有 ilvl0 的"标题3"=3 会串味），
# 必须按"样式名 heading N / 标题 N"解析，并优先取落在【章用的同一条多级列表(numId)】上、ilvl=N-1 的那个。
SEC_NUM_RE = re.compile(r"^\s*[\d一二三四五六七八九十]+(?:[.、][\d]+)*[\s　.、]+")  # 段首"9.1 "/"9.1.1 "手写编号
MODULE_PREFIX_RE = re.compile(r"^\s*[（(][\d一二三四五六七八九十]+[)）]\s*")            # 段首"（1）/（一）"模块前缀


def _norm_style_name(nm: str) -> str:
    return (nm or "").strip().lower().replace(" ", "").replace("　", "")


def build_heading_style_map(tmpl_path) -> dict:
    """从框架 styles.xml 动态建 {HeadingN: 框架styleId}（N=2..6）。
    优先取名为 heading N / 标题 N、且落在章(heading 1)同一条多级列表、ilvl=N-1 的样式。"""
    import zipfile
    st = zipfile.ZipFile(str(tmpl_path)).read("word/styles.xml").decode("utf-8")
    styles = []  # (styleId, normname, ilvl, numId)
    for m in re.finditer(r'<w:style [^>]*w:styleId="([^"]+)"[^>]*>(.*?)</w:style>', st, re.S):
        sid, body = m.group(1), m.group(2)
        nm = re.search(r'<w:name w:val="([^"]+)"', body)
        npr = re.search(r'<w:numPr>(.*?)</w:numPr>', body, re.S)
        ilvl = numid = None
        if npr:
            a = re.search(r'<w:ilvl w:val="(\d+)"', npr.group(1))
            c = re.search(r'<w:numId w:val="(\d+)"', npr.group(1))
            ilvl = a.group(1) if a else None
            numid = c.group(1) if c else None
        styles.append((sid, _norm_style_name(nm.group(1) if nm else ""), ilvl, numid))

    def matches(normname, n):
        return normname in (f"heading{n}", f"标题{n}")

    h1 = next((s for s in styles if matches(s[1], 1)), None)
    chap_numid = h1[3] if h1 else None
    out = {}
    for n in (2, 3, 4, 5, 6):
        cands = [s for s in styles if matches(s[1], n)]
        pick = next((s for s in cands if s[3] == chap_numid and s[2] == str(n - 1)), None)  # 同列表+对位ilvl
        if pick is None:
            pick = next((s for s in cands if s[3] is not None), None)                       # 退而求其次：带编号
        if pick is None and cands:
            pick = cands[0]
        if pick:
            out[f"Heading{n}"] = pick[0]
    return out


def _strip_leading_number(el) -> None:
    """删去标题段首手写编号（在首个 w:t 上去前缀）：含"9.1 "数字编号与"（1）/（一）"模块前缀。"""
    t = el.find(".//" + qn("w:t"))
    if t is not None and t.text:
        new = SEC_NUM_RE.sub("", t.text, count=1)
        new = MODULE_PREFIX_RE.sub("", new, count=1)
        if new != t.text:
            t.text = new


def retag_heading(el, hmap: dict, preserve_number: bool = False) -> None:
    """把复制进来的标题段改用框架同名标题样式（节/子节/子模块/子功能均交给模板多级列表自动编号）。
    框架若定义了 ilvl0-4 的 5 级编号，则章=七、节=7.1、子节=7.2.2、子模块=7.2.2.1、子功能=7.2.2.1.1。"""
    if el.tag != qn("w:p"):
        return
    pPr = el.find(qn("w:pPr"))
    if pPr is None:
        return
    pStyle = pPr.find(qn("w:pStyle"))
    if pStyle is None:
        return
    val = pStyle.get(qn("w:val"))
    if val not in hmap:
        return
    pStyle.set(qn("w:val"), hmap[val])
    for n in pPr.findall(qn("w:numPr")):   # 去掉分章 docx 自带的直接 numPr，统一交框架样式列表自动编号
        pPr.remove(n)
    if not preserve_number:
        _strip_leading_number(el)          # 模板有多级列表时交给模板出号


def remap_image_relationships(el, src_part, dst_part) -> None:
    """把复制元素中的图片 rId 从源分章映射到目标框架文档。"""
    for node in el.iter():
        old_rid = node.get(R_EMBED)
        if not old_rid:
            continue
        target = src_part.related_parts.get(old_rid)
        if target is None or not getattr(target, "content_type", "").startswith("image/"):
            continue
        new_rid, _ = dst_part.get_or_add_image(BytesIO(target.blob))
        node.set(R_EMBED, new_rid)


def is_heading1(p) -> bool:
    name = (p.style.name or "") if p.style else ""
    return name in ("Heading 1", "标题 1", "Heading1") or name.startswith("Heading 1")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", help="框架 docx 路径（默认取 项目配置.框架模板）")
    ap.add_argument("--out", help="输出文件名（默认取 项目配置.整本输出名）")
    args = ap.parse_args()

    from check_template_format import ensure_template_format, discover_template, require_source_binding, stamp_output
    try:
        ensure_template_format(DATA_ROOT, args.template)
        tmpl_path = discover_template(DATA_ROOT, args.template)
    except (ValueError, OSError) as exc:
        print(f"❌ 框架格式：{exc}", file=sys.stderr)
        sys.exit(2)
    CFG = load_merged()

    if CFG.get("装配模式") not in (None, "整本填充") and not args.template:
        print(f"⚠ 当前 装配模式={CFG.get('装配模式')!r}，非'整本填充'；分节框架请使用 assemble_tech_sections.py 或 fill_template.py 写入框架副本。")

    if tmpl_path is None or not tmpl_path.is_file():
        print("❌ 未配置 框架模板（项目配置.json 加 \"框架模板\": \"输入/…框架.docx\"）", file=sys.stderr)
        sys.exit(1)
    if not tmpl_path.exists():
        print(f"❌ 框架模板不存在: {tmpl_path}", file=sys.stderr)
        sys.exit(1)

    out_dir = DATA_ROOT / CFG.get("输出目录", "输出")
    out_name = args.out or CFG.get("整本输出名", "投标文件（技术标已填）.docx")
    out_path = out_dir / out_name

    start_ch = CFG.get("技术标起始章号", 7)
    chapters = CFG.get("章节", {})
    tech = sorted((c for c in chapters.values() if c.get("章号", 0) >= start_ch),
                  key=lambda c: c["章号"])
    if not tech:
        print("❌ 项目配置无技术章（章号 >= 技术标起始章号）", file=sys.stderr)
        sys.exit(1)

    # 在动框架正文之前核验全部输入，避免混用旧模板参数渲染的章节。
    try:
        for chap in tech:
            require_source_binding(DATA_ROOT, out_dir / chap["out"], tmpl_path)
        if out_path.resolve() == tmpl_path.resolve():
            raise ValueError("输出路径不能覆盖原框架 Word")
    except (ValueError, OSError) as exc:
        print(f"❌ 框架格式：{exc}", file=sys.stderr)
        sys.exit(2)

    fw = docx.Document(str(tmpl_path))
    hmap = build_heading_style_map(tmpl_path)   # 动态解析本框架的 HeadingN → styleId
    if not hmap:
        print("⚠ 未在框架中解析到 heading 2..6 标题样式，节/子节可能不自动编号", file=sys.stderr)
    h1s = [p for p in fw.paragraphs if is_heading1(p)]

    def find_anchor(title: str):
        # 框架一级标题文本通常不含"七、"前缀（Word 自动编号），按标题正文相互包含匹配
        for p in h1s:
            t = p.text.strip()
            if t and (title in t or t in title):
                return p
        return None

    filled, missing = [], []
    for chap in tech:
        title = chap["标题"]
        anchor = find_anchor(title)
        if anchor is None:
            missing.append(title)
            continue
        a_el = anchor._element
        # 下一个一级标题元素（删除边界）
        nxt_el = None
        seen = False
        for p in h1s:
            if seen:
                nxt_el = p._element
                break
            if p._element is a_el:
                seen = True
        # 删除 a_el 与 nxt_el 之间的全部块（保留 sectPr）
        el = a_el.getnext()
        while el is not None and el is not nxt_el:
            nextel = el.getnext()
            if not el.tag.endswith("sectPr"):
                el.getparent().remove(el)
            el = nextel
        # 读分章 docx，复制其正文块（跳过首个"章标题"段与 sectPr）插入到 anchor 之后
        chap_doc_path = out_dir / chap["out"]
        if not chap_doc_path.exists():
            missing.append(f"{title}(缺分章docx:{chap['out']})")
            continue
        cdoc = docx.Document(str(chap_doc_path))
        insert_after = a_el
        skipped_title = False
        for c in list(cdoc.element.body.iterchildren()):
            if c.tag.endswith("sectPr"):
                continue
            if not skipped_title and c.tag == f"{W}p":
                skipped_title = True   # 跳过分章自带的"章标题"段（用框架的一级标题）
                continue
            new = deepcopy(c)
            remap_image_relationships(new, cdoc.part, fw.part)
            retag_heading(new, hmap, preserve_number=CFG.get('框架标题自动编号') is False)
            insert_after.addnext(new)
            insert_after = new
        filled.append(f"{chap.get('中文编号', chap['章号'])}、{title}")

    if missing:
        print(f"❌ 未匹配/缺件：{', '.join(missing)}", file=sys.stderr)
        sys.exit(2)
    out_dir.mkdir(parents=True, exist_ok=True)
    fw.save(str(out_path))
    stamp_output(DATA_ROOT, out_path, "assembly", tmpl_path)
    print(f"✅ 已装配整本投标文件: {CFG.get('输出目录','输出')}/{out_name}")
    print(f"   已填充技术章: {', '.join(filled) if filled else '无'}")
    if missing:
        print(f"   ⚠ 未匹配/缺件: {', '.join(missing)}")


if __name__ == "__main__":
    main()
