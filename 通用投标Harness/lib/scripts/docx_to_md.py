#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""docx→harness-md 回流：把（已装配进壳或独立的）技术标 docx 还原成 harness 方言 md。

用途：拿到评审/合作方在 Word 里手改过大纲结构的稿，反解成可编辑 md（保其标题层级），
再在 md 上改、走 generate_docx+assemble 出件。是"docx 回流闭环"的反解端。

映射：
  · 标题：段落样式 Heading N → N 个 '#'（忠实保留原稿层级）。
  · 图片：<w:drawing> 的 docPr name（形如 "图1-5 数据接入与治理架构"）→ 取"图名"部分，
          在素材库按"图名"匹配 NN_图名.png → [IMAGE_ASSET: 素材库/AI生图/NN_图名.png | 图名]。
  · 表格：渲染成 markdown 表；表名靠"表头行"与参考 md 里的 [TABLE: 名] 内容匹配恢复，匹配不到则留占位。
  · 其它段落：原样输出为正文。

用法：
  python3 lib/scripts/docx_to_md.py <张远方.docx> --ref <参考md> --assets <素材库/AI生图> [--out <out.md>]
    --ref    ：内容相近、含 [TABLE: 名] 的 md（用于恢复表名）；缺省则表名留占位。
    --assets ：素材库图片目录（用于图名→文件映射）；缺省则图片按图名占位。
"""
from __future__ import annotations
import sys, re, argparse
from pathlib import Path
from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

WP_DOCPR = qn("wp:docPr")


def norm_sig(cells) -> str:
    """表头签名：单元格文本去空白拼接，用于跨稿匹配同一张表。"""
    return re.sub(r"[\s|:：\-—　]+", "", "".join(cells))


def build_table_names(ref_md: Path) -> dict:
    if not ref_md or not ref_md.exists():
        return {}
    text = ref_md.read_text(encoding="utf-8")
    out = {}
    for m in re.finditer(r"\[TABLE:\s*([^\]]+?)\]\s*\n+((?:\s*\|.*\n)+)", text):
        name = m.group(1).strip()
        rows = [r for r in m.group(2).splitlines() if r.strip().startswith("|")]
        if not rows:
            continue
        hdr = [c.strip() for c in rows[0].strip().strip("|").split("|")]
        out[norm_sig(hdr)] = name
    return out


def build_image_map(assets: Path) -> dict:
    out = {}
    if assets and assets.exists():
        for p in assets.glob("*.png"):
            fig = re.sub(r"^\d+[_-]", "", p.stem)      # 去 NN_ 前缀 → 图名
            out[fig] = f"素材库/AI生图/{p.name}"
    return out


def docpr_names(p_el) -> list:
    return [d.get("name", "").strip() for d in p_el.iter(WP_DOCPR) if d.get("name")]


def fig_of(docpr: str) -> str:
    """'图1-5 数据接入与治理架构' → '数据接入与治理架构'（去掉前面的图号）。"""
    return re.sub(r"^图?\s*[\d一二三四五六七八九十]+[-—.\s]*\d*\s*", "", docpr).strip()


def render_table(tbl: Table) -> list:
    rows = []
    for r in tbl.rows:
        cells = [(" ".join(c.text.split())).strip() for c in r.cells]
        rows.append(cells)
    if not rows:
        return []
    ncol = max(len(r) for r in rows)
    rows = [r + [""] * (ncol - len(r)) for r in rows]
    md = ["| " + " | ".join(rows[0]) + " |", "|" + "|".join(["---"] * ncol) + "|"]
    for r in rows[1:]:
        md.append("| " + " | ".join(r) + " |")
    return rows, md


def convert(docx: Path, ref_md: Path, assets: Path) -> str:
    tnames = build_table_names(ref_md)
    imap = build_image_map(assets)
    doc = Document(str(docx))
    out, miss_t, miss_i = [], 0, 0
    for child in doc.element.body.iterchildren():
        if child.tag == qn("w:p"):
            para = Paragraph(child, doc)
            style = (para.style.name if para.style else "") or ""
            text = para.text.strip()
            names = docpr_names(child)
            if names:                                   # 图片段
                for dp in names:
                    fig = fig_of(dp)
                    rel = imap.get(fig)
                    if rel:
                        out.append(f"[IMAGE_ASSET: {rel} | {fig}]")
                    else:
                        out.append(f"[IMAGE: {fig}]"); miss_i += 1
                continue
            if style.startswith("Heading"):
                lvl = int(style.split()[-1])
                if text:
                    out.append("#" * lvl + " " + text)
            elif text:
                out.append(text)
        elif child.tag == qn("w:tbl"):
            res = render_table(Table(child, doc))
            if not res:
                continue
            rows, md = res
            hdr = norm_sig([c.strip() for c in rows[0]])
            name = tnames.get(hdr)
            if not name:
                name = "未命名表"; miss_t += 1
            out.append(f"[TABLE: {name}]")
            out.append("")
            out.extend(md)
    sys.stderr.write(f"[docx_to_md] 表名未匹配 {miss_t} 张、图未映射 {miss_i} 张\n")
    return "\n\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("docx")
    ap.add_argument("--ref"); ap.add_argument("--assets"); ap.add_argument("--out")
    a = ap.parse_args()
    md = convert(Path(a.docx), Path(a.ref) if a.ref else None, Path(a.assets) if a.assets else None)
    if a.out:
        Path(a.out).write_text(md, encoding="utf-8")
        print(f"✅ 已还原 → {a.out}（{sum(1 for c in md if chr(0x4e00)<=c<=chr(0x9fff))} 中文字）")
    else:
        sys.stdout.write(md)


if __name__ == "__main__":
    main()
