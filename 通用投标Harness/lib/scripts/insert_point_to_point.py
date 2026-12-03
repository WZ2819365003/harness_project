#!/usr/bin/env python3
"""【已弃用·兜底保留】把"点对点应答"插入框架 docx 的末章"其他材料/其他资料"。

⚠️ 弃用说明：本脚本自成一套字体/编号，与正文渲染器不统一，且不认 `**加粗**`/粗体条目段。
   **推荐改用统一渲染管线**（与技术标同一条，格式一致、标题并入框架编号）：
     ① 点对点应答 md 用 `**招标要求：**`/`**应答：**`，条目转 `**N. 标题**` 粗体段；
     ② 在 项目配置.json 章节 里登记（章号=其他资料所在章），`node generate_docx.js <章号>` 渲染；
     ③ `assemble_tech_sections.py --start "投标人对照评标办法要求"`（不给 --end=删到文末）装配进其他资料。
   详见 skills/点对点应答/SKILL.md。仅在无法重渲染的场景兜底用本脚本。

方法（经庐江项目验证）：
- 点对点应答放在标书最后的"其他材料/其他资料"章；纯叙述、无表格。
- 结构：总述 → 分组(### → Heading 3，如"招标范围（采购需求一）") → 条目(#### → Heading 4)
  → 每条「招标要求：原文摘录」+「应答：理解并满足…」，两个标签加粗（重点）。
- 锚点定位取**最后一个**匹配标题（教训：框架里"技术条款响应/偏离表"常出现两次，
  商务/技术偏差表里一个、末章其他资料里一个，错取前一个会把内容插到错误位置）。
- 删除锚点标题到下一个同级或更高级标题之间的旧内容（旧的响应/偏离表），换成叙述正文。
- 不覆盖输入，另存 --out。

用法：
  python3 lib/scripts/insert_point_to_point.py \
    --docx 输出/投标文件（框架）.docx \
    --md   草稿/XX_点对点应答.md \
    --anchor "技术条款响应/偏离表" \
    --out  输出/投标文件（框架）_点对点版.docx

MD 标准格式：
  ## 点对点应答
  <总述段>
  ### 招标范围（采购需求一）
  #### 平台功能
  招标要求：<原文摘录>
  应答：理解并满足。<响应内容>
  #### 培训与运营
  ...
"""
from __future__ import annotations
import argparse, re, sys
import docx
from docx.shared import Pt
from docx.oxml.ns import qn

LABEL_RE = re.compile(r'^(招标要求：|应答：)(.*)$', re.S)
# 『其他材料』章识别：点对点应答一般放在标书末章其他材料（不同框架叫法不一）。
OTHER_RE = re.compile(r"其他(文件|材料|资料)|认为需要提供")


def setf(run, bold=False, size=12, ea="宋体"):
    run.font.size = Pt(size); run.font.bold = bold; run.font.name = "Times New Roman"
    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), ea)


def parse_md(md_text):
    """→ (总述, [块...]) ；块 = ('h3'|'h4'|'req'|'ans'|'para', 文本)。"""
    zongshu = None
    blocks = []
    for ln in md_text.splitlines():
        s = ln.strip()
        if not s:
            continue
        if s.startswith("## "):          # 顶层标题=锚点承担，跳过
            continue
        if s.startswith("### "):
            blocks.append(("h3", s[4:].strip())); continue
        if s.startswith("#### "):
            blocks.append(("h4", s[5:].strip())); continue
        m = LABEL_RE.match(s)
        if m:
            blocks.append(("req" if m.group(1) == "招标要求：" else "ans", s)); continue
        if zongshu is None and not blocks:
            zongshu = s; continue
        blocks.append(("para", s))
    return zongshu, blocks


def heading_level(p):
    n = (p.style.name if p.style else "") or ""
    m = re.match(r"Heading (\d)", n)
    return int(m.group(1)) if m else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--docx", required=True)
    ap.add_argument("--md", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--anchor", default=None,
                    help="重命名模式：把含此文本的标题（取最后一个匹配）改成 --title 并替换其下内容。"
                         "不给则用默认的『其他材料』模式（强制插入末章其他材料，推荐）。")
    ap.add_argument("--title", default="点对点应答")
    ap.add_argument("--keep-old", action="store_true",
                    help="保留锚点下原有内容（默认删除旧响应/偏离表/占位）")
    args = ap.parse_args()

    d = docx.Document(args.docx)
    zongshu, blocks = parse_md(open(args.md, encoding="utf-8").read())
    body = d.element.body
    sectPr = body.find(qn("w:sectPr"))
    from docx.text.paragraph import Paragraph

    def clear_after(anchor_el, stop_level):
        """删除 anchor 之后、下一个 ≤stop_level 标题（或 sectPr）之前的内容。"""
        if args.keep_old:
            return
        seen, to_del = False, []
        for ch in list(body.iterchildren()):
            if ch is anchor_el:
                seen = True; continue
            if ch is sectPr:
                break
            if not seen:
                continue
            if ch.tag.split("}")[-1] == "p":
                lvl = heading_level(Paragraph(ch, d))
                if lvl is not None and lvl <= stop_level:
                    break
            to_del.append(ch)
        for ch in to_del:
            body.remove(ch)

    insert_title = False  # 是否需要先插一个 --title 标题
    if args.anchor:
        # 重命名模式：找含 anchor 的标题（最后一个，防重名误伤），改成 title，替换其下内容
        anchor = None
        for p in d.paragraphs:
            if heading_level(p) is not None and args.anchor in p.text:
                anchor = p
        if anchor is None:
            sys.exit(f"❌ 未找到锚点标题：{args.anchor}")
        a_lvl = heading_level(anchor)
        for r in list(anchor.runs):
            r._element.getparent().remove(r._element)
        setf(anchor.add_run(args.title))
        clear_after(anchor._element, a_lvl)
        ref = anchor._element
    else:
        # 『其他材料』模式（默认、强制）：点对点应答一般放在标书末章『其他材料』。
        # 定位最后一个标题命中『其他(文件|材料|资料)』的章，**不改其标题**，
        # 清掉其下占位（如『（自拟格式）』），在其下插入一个 --title 子标题 + 内容。
        other = None
        for p in d.paragraphs:
            if heading_level(p) is not None and OTHER_RE.search(p.text):
                other = p
        if other is None:
            sys.exit("❌ 未找到『其他材料』章（其他文件/材料/资料）。可用 --anchor 指定标题，或先在框架补该章。")
        o_lvl = heading_level(other)
        clear_after(other._element, o_lvl)
        ref = other._element
        insert_title = True  # 在其他材料章下先插『点对点应答』子标题

    # 在 ref 后按序插入：[点对点应答子标题] + 总述 + 分组/条目/招标要求/应答
    def ins(style, text, bold_label=False):
        nonlocal ref
        p = d.add_paragraph()
        if style:
            p.style = d.styles[style]
        if bold_label:
            m = LABEL_RE.match(text)
            setf(p.add_run(m.group(1)), True); setf(p.add_run(m.group(2)), False)
        elif style and style.startswith("Heading"):
            p.add_run(text)
        else:
            setf(p.add_run(text))
        ref.addnext(p._element); ref = p._element

    if insert_title:                       # 『其他材料』模式：先插『点对点应答』子标题（Heading 2）
        ins("Heading 2", args.title)
    if zongshu:
        ins("Normal", zongshu)
    style_map = {"h3": "Heading 3", "h4": "Heading 4"}
    for kind, text in blocks:
        if kind in style_map:
            ins(style_map[kind], text)
        elif kind in ("req", "ans"):
            ins("Normal", text, bold_label=True)
        else:
            ins("Normal", text)

    d.save(args.out)
    reqs = sum(1 for k, _ in blocks if k == "req")
    where = "末章『其他材料』下" if insert_title else f"标题'{args.anchor}'→'{args.title}'"
    print(f"✅ 已生成：{args.out}")
    print(f"   插入位置：{where}｜分组 {sum(1 for k,_ in blocks if k=='h3')}"
          f"｜条目 {sum(1 for k,_ in blocks if k=='h4')}｜应答 {reqs} 组｜总述 {'有' if zongshu else '无'}")


if __name__ == "__main__":
    raise SystemExit(main())
