#!/usr/bin/env python3
"""节级装配：把一份"已渲染的技术分节 docx"（含真实嵌图）灌进框架 docx 的某一节区间。

适用：框架把技术标做成"第N章下的若干小节占位"（如皖能框架第五章 5.5-5.9 各带「（格式自拟）」），
而非每章一个一级标题——此时 assemble_into_framework.py（章级）不匹配，用本脚本。

做法（幂等"清空再填充"）：
  1. 在框架里按【起始锚点文本】定位区间起始段、按【结束锚点文本】定位区间结束段。
  2. 删除 [起始段, 结束段) 之间的全部块（原有小节标题+「（格式自拟）」占位一并清掉）。
  3. 读已渲染分节 docx，跳过其首个"章标题"段与 sectPr，正文块原样复制插到结束段之前；
     标题段 retag 到框架同名 HeadingN 样式（编号交框架多级列表自动生成）。
  4. **真实嵌图搬运**：复制元素里 <a:blip r:embed> 引用的图片 part 一并搬进框架包并重连关系
     （assemble_into_framework.py 显式不处理这步，本脚本补上）。
  5. 另存为输出。

用法：
  python3 lib/scripts/assemble_tech_sections.py \
      --template 输入/框架.docx --source 输出/技术标_5.5-5.9.docx \
      --start "对本项目的理解和总体架构设计" --end "商务、技术偏离表" \
      --out "投标文件（技术标已填）.docx"
"""
from __future__ import annotations
import sys
import argparse
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa
from assemble_into_framework import build_heading_style_map, retag_heading, W

try:
    import docx
    from docx.oxml.ns import qn
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
except ImportError:
    print("❌ 需要 python-docx：pip install python-docx", file=sys.stderr)
    sys.exit(1)


def _resolve(p: str) -> Path:
    p = Path(p)
    return p if p.is_absolute() else (DATA_ROOT / p)


def transfer_images(el, src_doc, dst_doc, cache: dict) -> int:
    """把复制进来的元素里所有图片引用搬进目标文档：复制 image part + 重连 rId。"""
    n = 0
    for blip in el.findall(".//" + qn("a:blip")):
        for attr in (qn("r:embed"), qn("r:link")):
            rId = blip.get(attr)
            if not rId:
                continue
            if rId not in cache:
                part = src_doc.part.related_parts[rId]
                cache[rId] = dst_doc.part.relate_to(part, RT.IMAGE)
                n += 1
            blip.set(attr, cache[rId])
    return n


def find_para(doc, text: str):
    for p in doc.paragraphs:
        if text in (p.text or ""):
            return p
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", required=True, help="框架 docx")
    ap.add_argument("--source", help="已渲染分节 docx（含图）")
    ap.add_argument("--append-source", help="追加到框架末尾的已渲染分节 docx（保留其章标题）")
    ap.add_argument("--start", help="区间起始锚点文本（该段及其后被替换）")
    ap.add_argument("--end", help="区间结束锚点文本（该段保留，插入到它之前）；缺省=删到文末（末章场景，如其他资料）")
    ap.add_argument("--out", required=True, help="输出文件名（落 输出目录）")
    ap.add_argument("--out-dir", default="输出")
    args = ap.parse_args()

    if bool(args.source) == bool(args.append_source):
        print("❌ 须且只能指定 --source 或 --append-source 其中之一", file=sys.stderr); sys.exit(1)
    if args.source and not args.start:
        print("❌ 替换模式须指定 --start", file=sys.stderr); sys.exit(1)

    append_mode = bool(args.append_source)
    tmpl_path = _resolve(args.template)
    src_path = _resolve(args.append_source or args.source)
    for p, n in ((tmpl_path, "框架"), (src_path, "分节docx")):
        if not p.exists():
            print(f"❌ {n}不存在: {p}", file=sys.stderr); sys.exit(1)

    from check_template_format import ensure_template_format, require_source_binding, stamp_output
    try:
        ensure_template_format(DATA_ROOT, tmpl_path)
        require_source_binding(DATA_ROOT, src_path, tmpl_path)
        if (DATA_ROOT / args.out_dir / args.out).resolve() == tmpl_path.resolve():
            raise ValueError("输出路径不能覆盖原框架 Word")
    except (ValueError, OSError) as exc:
        print(f"❌ 框架格式：{exc}", file=sys.stderr)
        sys.exit(2)

    fw = docx.Document(str(tmpl_path))
    src = docx.Document(str(src_path))
    hmap = build_heading_style_map(tmpl_path)

    if append_mode:
        end_el = fw.element.body.find(qn("w:sectPr"))
        removed = 0
    else:
        start_p = find_para(fw, args.start)
        if start_p is None:
            print("❌ 起始锚点未命中", file=sys.stderr)
            sys.exit(1)
        start_el = start_p._element
        if args.end:
            end_p = find_para(fw, args.end)
            if end_p is None:
                print("❌ 结束锚点未命中", file=sys.stderr)
                sys.exit(1)
            end_el = end_p._element
        else:
            end_el = start_el.getparent().find(qn("w:sectPr"))

        # 保留模板自身的一级章标题，只删除其后的旧内容；分章首个章标题跳过，
        # 这样既服从框架的章号与样式，也不会出现“正文无所属章”的悬空装配。
        el = start_el.getnext()
        removed = 0
        while el is not None and el is not end_el:
            nxt = el.getnext()
            if not el.tag.endswith("sectPr"):
                el.getparent().remove(el)
            removed += 1
            el = nxt

    # 替换模式跳过分节自带章标题，追加模式保留章标题；均搬运真实嵌图。
    cache, imgs, inserted = {}, 0, 0
    skipped_title = append_mode
    for c in list(src.element.body.iterchildren()):
        if c.tag.endswith("sectPr"):
            continue
        if not skipped_title and c.tag == f"{W}p":
            skipped_title = True
            continue
        new = deepcopy(c)
        retag_heading(new, hmap)
        imgs += transfer_images(new, src, fw, cache)
        end_el.addprevious(new)
        inserted += 1

    out_dir = DATA_ROOT / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / args.out
    fw.save(str(out_path))
    stamp_output(DATA_ROOT, out_path, "assembly", tmpl_path)
    print(f"✅ 已装配: {args.out_dir}/{args.out}")
    print(f"   删除旧块 {removed}，插入新块 {inserted}，搬运图片 {imgs} 张")


if __name__ == "__main__":
    main()
