#!/usr/bin/env python3
"""表头一行率审计（框架通用）。

按几何判据统计"表头单元格是否在一行内"：
    一行 ⟺ 列宽(tblGrid) ≥ 表头显示宽 × 120 + 单元格左右内边距(216)
其中显示宽：汉字/全角记 2、半角记 1；12pt 宋体全角 = 240 DXA/字 = 120 DXA/显示单位
（经成品标书标定确认，见 generate_docx.js DXA_PER_UNIT）。

**界限**：只审计 generate_docx.js 渲染出的交底书 docx。交底书是单文件输出，
不存在"框架自带商务表"的干扰，所以全表都归本算法管。

用法：
    python3 lib/scripts/check_table_headers.py 输出/*_交底书.docx [--min 0.70]
    python3 lib/scripts/check_table_headers.py --md config/实施例数据事实表.md [--min 0.70]
退出码：达标 0，未达标 1。仅审计、不改文件。

`--md` 模式：出件之前就审 markdown 里带 `[TABLE: 表名]` 标记的表——列宽按
`table_layout.py`（移植自 generate_docx.js 的 allocColWidths）估算，判据与 docx 模式相同。
不给 `--md` 时行为与原来完全一致。
"""
import sys
import argparse
from pathlib import Path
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


def advise(hdr: list[str], grid: list[int]) -> list[str]:
    """折行表头的整改方向。只调列宽不改内容是渲染器的纪律，所以放不下时只能回草稿改表头
    ——但此前审计只报「哪格折了」，不说怎么改，擦线过关（71%）时没人知道该动哪几张表。
    三个方向都是实测有效的：单位提进引出句、压掉各列重复的前缀、列数过多则拆表。"""
    import re
    tips = []
    need = sum(disp(h) * DXA_PER_UNIT + MARGIN for h in hdr)
    have = sum(grid)
    if have <= 0:
        return ["表格网格列宽为 0（tblGrid 无效）——先查渲染器的列宽分配，而不是改表头"]
    if need <= have:
        return ["各列需求合计放得下，是列宽分配没让给表头——检查正文单元格是否有超长内容挤占"]
    tips.append(f"表头总需求超出版心 {(need - have) / have * 100:.0f}%，只调列宽救不回来，须回草稿压表头")
    units = {}
    for h in hdr:
        for u in re.findall(r"[（(]([^（）()]{1,12})[）)]\s*$", h):
            units[u] = units.get(u, 0) + 1
    shared = [u for u, c in units.items() if c >= 2]
    if shared:
        tips.append("单位「" + "」「".join(shared) + "」在多列重复——提到表前引出句里说一次"
                    "（引出句仍须以「如下表所示。」收尾），表头只留量名")
    for k in range(6, 1, -1):
        pre = {}
        for h in hdr:
            if len(h) > k:
                pre[h[:k]] = pre.get(h[:k], 0) + 1
        hit = [x for x, c in pre.items() if c >= 2]
        if hit:
            tips.append(f"{pre[hit[0]]} 列共用前缀「{hit[0]}」——压成简称并在引出句里交代一次")
            break
    if len(hdr) >= 8:
        tips.append(f"{len(hdr)} 列偏多——若压表头后仍放不下，按「本方法结果 / 对照结果」拆成两张表")
    return tips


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
                offenders.append((path, ti, n, bad, hdr, grid))
    ratio = tbl_ok / total if total else 1.0
    print(f"表头一行率审计：{', '.join(paths)}")
    print("=" * 56)
    print(f"表头全一行的表：{tbl_ok}/{total} = {ratio * 100:.0f}%（目标 ≥{floor * 100:.0f}%）")
    if hdr_tot:
        print(f"一行表头单元格：{hdr_ok}/{hdr_tot} = {hdr_ok / hdr_tot * 100:.0f}%")
    if offenders:
        print("--- 仍折行的表头（列宽 < 需求，多为列数过多、物理放不下）---")
        for path, ti, n, bad, hdr, grid in offenders:
            cells = "；".join(f"「{h}」{w}<{nd}" for h, w, nd in bad)
            # ti 是 0 起的下标，文档里的表号是 1 起——此前直接印 ti，报「表10」的其实是表11，
            # 照着去改会改错表。
            print(f"  {path.split('/')[-1]} 表{ti + 1}（{n}列，首列「{hdr[0][:8]}」）：{cells}")
            for tip in advise(hdr, grid):
                print(f"      ↳ {tip}")
    print("=" * 56)
    ok = ratio >= floor
    print("✅ 达标" if ok else "❌ 未达标")
    # 返回结构化结果供测试与其它脚本消费（投标版只返回 bool，这里加宽）
    return tbl_ok, total, ratio, offenders


def audit_md(paths, floor: float):
    """markdown 模式：对带 [TABLE:] 标记的表做同样的一行率统计。返回值形状与 audit() 相同。"""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from table_layout import estimate_md_tables
    tbl_ok = total = hdr_ok = hdr_tot = 0
    offenders = []
    for path in paths:
        for r in estimate_md_tables(Path(path).read_text(encoding="utf-8")):
            total += 1
            hdr_tot += r["列数"]
            hdr_ok += r["列数"] - len(r["折行列"])
            if r["表头是否全一行"]:
                tbl_ok += 1
            else:
                offenders.append((path, r))
    ratio = tbl_ok / total if total else 1.0
    print(f"表头一行率估算（markdown）：{', '.join(paths)}")
    print("=" * 56)
    if not total:
        print("（未发现带 [TABLE: 表名] 标记的表格）")
    print(f"表头全一行的表：{tbl_ok}/{total} = {ratio * 100:.0f}%（目标 ≥{floor * 100:.0f}%）")
    if hdr_tot:
        print(f"一行表头单元格：{hdr_ok}/{hdr_tot} = {hdr_ok / hdr_tot * 100:.0f}%")
    if offenders:
        print("--- 预计折行的表头（列宽 < 需求）---")
        for path, r in offenders:
            cells = "；".join(f"「{b['表头']}」{b['列宽']}<{b['需求']}" for b in r["折行列"])
            print(f"  {Path(path).name}:{r['行号']}「{r['表名']}」（{r['列数']}列×{r['行数']}行）：{cells}")
            for tip in r["建议"]:
                print(f"      ↳ {tip}")
    print("=" * 56)
    print("✅ 达标" if ratio >= floor else "❌ 未达标")
    return tbl_ok, total, ratio, offenders


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="表头一行率审计：docx（默认）或 markdown（--md）。达标退出 0，未达标退出 1。")
    ap.add_argument("docx", nargs="*", help="交底书 docx（可多个）；缺省 = 活动项目 输出/*_交底书.docx")
    ap.add_argument("--min", type=float, default=0.70, help="表头一行率下限（默认 0.70）")
    ap.add_argument("--md", nargs="+", default=None, metavar="MD",
                    help="改审 markdown 文件（可多个）里带 [TABLE: 表名] 的表，如 config/实施例数据事实表.md")
    a = ap.parse_args()
    if a.md:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from _paths import DATA_ROOT
        md_paths = []
        for p in a.md:
            q = Path(p) if Path(p).exists() else DATA_ROOT / p
            if not q.exists():
                sys.exit(f"❌ 找不到 markdown：{p}（当前目录与活动项目 {DATA_ROOT.name} 下都没有）"
                         "——事实表先跑 build_fact_sheet.py 生成")
            md_paths.append(str(q))
        _ok, _total, _ratio, _off = audit_md(md_paths, a.min)
        sys.exit(0 if _ratio >= a.min else 1)
    # 用户在 Word 里开着稿子时，同目录会有个 `~$xxx.docx` 锁文件，通配符会把它带进来，
    # 而它不是有效的 docx 包——一路抛到 PackageNotFoundError，看着像稿子坏了。
    # 全链只有本脚本曾经不认活动项目：文档教的 `输出/*_交底书.docx` 从 harness 根跑，
    # zsh 直接 no matches found，命令根本没执行。缺省取活动项目的输出；相对路径找不到时按项目根再找。
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _paths import DATA_ROOT
    given = a.docx or [str(x) for x in sorted((DATA_ROOT / "输出").glob("*_交底书.docx"))]
    paths = []
    for p in given:
        if Path(p).name.startswith("~$"):
            continue
        q = Path(p) if Path(p).exists() else DATA_ROOT / p
        if not q.exists():
            sys.exit(f"❌ 找不到 docx：{p}（当前目录与活动项目 {DATA_ROOT.name} 下都没有）——先跑 generate_docx.js")
        paths.append(str(q))
    if not paths:
        sys.exit(f"❌ 活动项目 {DATA_ROOT.name} 的 输出/ 下没有 *_交底书.docx——先跑 generate_docx.js")
    _ok, _total, _ratio, _off = audit(paths, a.min)
    sys.exit(0 if _ratio >= a.min else 1)
