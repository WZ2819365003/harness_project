#!/usr/bin/env python3
"""表头一行率审计（框架通用）。

按几何判据统计"表头单元格是否在一行内"：
    一行 ⟺ 列宽(tblGrid) ≥ 表头显示宽 × 120 + 单元格左右内边距(216)
其中显示宽：汉字/全角记 2、半角记 1；12pt 宋体全角 = 240 DXA/字 = 120 DXA/显示单位
（经成品标书标定确认，见 generate_docx.js DXA_PER_UNIT）。

**界限**：本算法只负责我们填充的技术标。审计**只针对 generate_docx.js 渲染出的技术章 docx**
（输出/<章>_技术_*.docx），不含框架自带的商务/报价表——那些不经本算法渲染、不归本算法管。
可一次传多个章 docx 汇总统计。

用法：
    python3 lib/scripts/check_table_headers.py 输出/7_技术_技术部分.docx 输出/8_技术_技术方案.docx [--min 0.70]
退出码：达标 0，未达标 1。仅审计、不改文件。
"""
import sys
import argparse
from docx import Document
from docx.oxml.ns import qn

DXA_PER_UNIT = 120
MARGIN = 216           # CELL_MARGIN.left + .right
_FULL = "，。；：、！？（）《》—…·"


def disp(s: str) -> int:
    n = 0
    for ch in str(s):
        n += 2 if ("一" <= ch <= "鿿" or "＀" <= ch <= "￯" or ch in _FULL) else 1
    return n


def audit(paths, floor: float):
    tbl_ok = 0
    total = 0
    hdr_ok = 0
    hdr_tot = 0
    offenders = []
    for path in paths:
        doc = Document(path)
        for ti, t in enumerate(doc.tables):
            grid = [int(g.get(qn("w:w"))) for g in t._tbl.tblGrid.findall(qn("w:gridCol"))]
            n = len(grid)
            if n == 0:
                continue
            total += 1
            hdr = [c.text.strip() for c in t.rows[0].cells][:n]
            bad = []
            for i, h in enumerate(hdr):
                need = disp(h) * DXA_PER_UNIT + MARGIN
                hdr_tot += 1
                if grid[i] >= need - 1:      # -1 容边界取整
                    hdr_ok += 1
                else:
                    bad.append((h, grid[i], need))
            if not bad:
                tbl_ok += 1
            else:
                offenders.append((path, ti, n, bad))
    ratio = tbl_ok / total if total else 1.0
    print(f"表头一行率审计（仅技术章）：{', '.join(paths)}")
    print("=" * 56)
    print(f"表头全一行的表：{tbl_ok}/{total} = {ratio * 100:.0f}%（目标 ≥{floor * 100:.0f}%）")
    if hdr_tot:
        print(f"一行表头单元格：{hdr_ok}/{hdr_tot} = {hdr_ok / hdr_tot * 100:.0f}%")
    if offenders:
        print("--- 仍折行的表头（列宽 < 需求，多为列数过多、物理放不下）---")
        for path, ti, n, bad in offenders:
            cells = "；".join(f"「{h}」{w}<{nd}" for h, w, nd in bad)
            print(f"  {path.split('/')[-1]} 表{ti}（{n}列）：{cells}")
    print("=" * 56)
    ok = ratio >= floor
    print("✅ 达标" if ok else "❌ 未达标")
    return ok


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("docx", nargs="+", help="技术章 docx（可多个，汇总统计）")
    ap.add_argument("--min", type=float, default=0.70, help="表头一行率下限（默认 0.70）")
    a = ap.parse_args()
    sys.exit(0 if audit(a.docx, a.min) else 1)
