#!/usr/bin/env python3
"""表格版式估算：在 markdown 阶段预判「表头能不能一行放下」。

**为什么有这个模块**：表头一行率原本只能在渲染出 docx 之后由 `check_table_headers.py`
审计，发现折行时正文早已写完，回头压表头要连带改正文的引用。算例事实表是写作子代理
照抄的唯一表格来源——在它生成的那一刻就估算，放不下就当场给出「转置 / 分组 / 压表头」
建议，比出件后返工便宜得多。

**做法**：把 `generate_docx.js` 的 `dispLen`、`allocColWidths`（表头优先列宽分配，
k=120 标定）以及版心宽、单元格内边距常量**原样移植**，对 markdown 表格跑同一套列宽分配，
判据与 `check_table_headers.py` 的 docx 审计一致：

    一行 ⟺ 列宽 ≥ 表头显示宽 × 120 + 左右内边距(216) − 1

`renderedText` 的近似：`$…$` 行内公式去掉字体/间距类反斜杠命令，其余反斜杠命令
（希腊字母、运算符）按一个字位计，再去掉 `{}` `_` `^`；`**粗体**` 去掉星号。

用法（库）：
    from table_layout import estimate_md_tables
    for t in estimate_md_tables(md_text): ...
用法（命令行，只打印估算，不判定）：
    python3 lib/scripts/table_layout.py 某文件.md
判定请用：python3 lib/scripts/check_table_headers.py --md 某文件.md --min 0.70
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

HARNESS_ROOT = Path(__file__).resolve().parents[2]

# ─── 常量（与 generate_docx.js 同源）────────────────────────────────────────
CM_TO_DXA = 567
DXA_PER_UNIT = 12 * 20 // 2          # = 120：12pt 宋体全角 240 DXA/字 = 120 DXA/显示单位
CELL_MARGIN_LR = 108 + 108            # CELL_MARGIN.left + .right
_DEFAULT_CONTENT_CM = 14.65


def _js_round(x: float) -> int:
    """JS 的 Math.round：恰为半档时向 +∞ 取整（不是银行家舍入）。"""
    return int(math.floor(x + 0.5))


def _content_width() -> int:
    """版心宽（DXA），与 generate_docx.js 一样取自 assets/presets/交底书.json。"""
    try:
        preset = json.loads((HARNESS_ROOT / "assets" / "presets" / "交底书.json").read_text(encoding="utf-8"))
        cm = float(preset["页面"]["版心宽cm"])
    except Exception:
        cm = _DEFAULT_CONTENT_CM
    return _js_round(cm * CM_TO_DXA)


CONTENT_WIDTH = _content_width()     # ≈8306

# ─── dispLen / renderedText ─────────────────────────────────────────────────
# 与 JS 的 /[一-龥＀-￯，。；：、！？（）《》—…·]/ 同一字符集
_WIDE_RE = re.compile(r"[一-龥＀-￯，。；：、！？（）《》—…·]")


def disp_len(s) -> int:
    """显示宽：汉字/全角记 2，其余记 1。"""
    return sum(2 if _WIDE_RE.match(ch) else 1 for ch in str(s))


# 不产生字位的命令：字体、间距、定界符修饰
_ZERO_WIDTH_CMDS = {
    "mathrm", "mathbf", "mathit", "mathsf", "mathtt", "mathcal", "mathbb", "boldsymbol",
    "text", "textrm", "textbf", "operatorname", "rm", "bf", "it",
    "left", "right", "big", "Big", "bigg", "Bigg", "displaystyle",
    "quad", "qquad", "limits", "nolimits",
}
_CMD_RE = re.compile(r"\\([A-Za-z]+|.)")


def _approx_formula_text(src: str) -> str:
    def repl(m):
        name = m.group(1)
        if name in _ZERO_WIDTH_CMDS or name in {",", ";", ":", "!", " "}:
            return ""
        if len(name) == 1:            # \{ \} \% 之类转义字符 → 本字符
            return name
        return "x"                    # 希腊字母 / 运算符：渲染成一个字位
    s = _CMD_RE.sub(repl, src)
    return re.sub(r"[{}_^]", "", s)


def rendered_text(s) -> str:
    """markdown 单元格文字 → 渲染后文字的近似（量宽度用，不求字形精确）。"""
    s = re.sub(r"\$([^$]+)\$", lambda m: _approx_formula_text(m.group(1)), str(s))
    return re.sub(r"\*\*(.+?)\*\*", r"\1", s)


def header_need_dxa(h_disp: int, marg: int = CELL_MARGIN_LR) -> int:
    return h_disp * DXA_PER_UNIT + marg


# ─── allocColWidths（逐行对照 generate_docx.js）──────────────────────────────
def alloc_col_widths(h_disp: list[int], b_disp: list[int],
                     W: int = CONTENT_WIDTH, marg: int = CELL_MARGIN_LR) -> list[int]:
    n = len(h_disp)
    if n == 0:
        return []
    eff_min = min(760, W // n)
    need = [max(header_need_dxa(h, marg), eff_min) for h in h_disp]
    want = [max(b * DXA_PER_UNIT + marg, eff_min) for b in b_disp]
    if sum(need) <= W:
        surplus = W - sum(need)
        extra = [max(0, want[i] - nd) for i, nd in enumerate(need)]
        tot = sum(extra)
        w = [nd + ((surplus * extra[i]) / tot if tot > 0 else surplus / n) for i, nd in enumerate(need)]
    else:
        cap = 0.4 * W
        cap_need = [min(nd, cap) for nd in need]
        w = [float(eff_min)] * n
        rem = W - eff_min * n
        order = sorted(range(n), key=lambda i: cap_need[i] - eff_min)   # 稳定排序，同 V8
        for i in order:
            c = max(0, cap_need[i] - eff_min)
            if rem >= c:
                w[i] += c
                rem -= c
        extra = [max(0, want[i] - wi) for i, wi in enumerate(w)]
        tot = sum(extra)
        for i in range(n):
            w[i] += (max(0, rem) * extra[i]) / tot if tot > 0 else max(0, rem) / n
    w = [_js_round(x) for x in w]
    drift = W - sum(w)
    w[w.index(max(w))] += drift
    return w


# ─── markdown 表格解析（与 generate_docx.js 的 splitRow / isSepRow 一致）──────
_TABLE_MARK_RE = re.compile(r"^\[TABLE\s*[:：]?\s*(.*)\]\s*$")
_LIST_PREFIX_RE = re.compile(r"^[-*]\s+(?=\[TABLE\b)")
_IS_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_IS_SEP_RE = re.compile(r"^\s*\|[\s:|-]+\|\s*$")


def split_row(line: str) -> list[str]:
    s = re.sub(r"\|\s*$", "", re.sub(r"^\|", "", line.strip()))
    cells, cur, i = [], "", 0
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            cur += "|"
            i += 2
            continue
        if s[i] == "|":
            cells.append(cur)
            cur = ""
        else:
            cur += s[i]
        i += 1
    cells.append(cur)
    return [c.strip() for c in cells]


def parse_md_tables(md_text: str) -> list[dict]:
    """只取带 `[TABLE: 表名]` 标记的表（事实表末尾的数据字典等裸表不进 docx，不审）。"""
    out, lines, i = [], md_text.splitlines(), 0
    while i < len(lines):
        s = _LIST_PREFIX_RE.sub("", lines[i].strip())
        m = _TABLE_MARK_RE.match(s)
        if not m:
            i += 1
            continue
        j = i + 1
        while j < len(lines) and not lines[j].strip():
            j += 1
        rows = []
        while j < len(lines) and _IS_ROW_RE.match(lines[j]):
            if not _IS_SEP_RE.match(lines[j]):
                rows.append(split_row(lines[j]))
            j += 1
        if rows:
            out.append({"名": (m.group(1) or "").strip() or "（未命名表）", "行": rows, "行号": i + 1})
            i = j
        else:
            i += 1
    return out


# ─── 估算 ────────────────────────────────────────────────────────────────────
def _layout(rows: list[list[str]]) -> dict:
    n = max(len(r) for r in rows)
    norm = [r + [""] * (n - len(r)) for r in rows]
    h_disp = [disp_len(rendered_text(c)) for c in norm[0]]
    b_disp = [0] * n
    for r in norm[1:]:
        for ci in range(n):
            b_disp[ci] = max(b_disp[ci], disp_len(rendered_text(r[ci])))
    widths = alloc_col_widths(h_disp, b_disp)
    needs = [header_need_dxa(h) for h in h_disp]
    bad = [(norm[0][i], widths[i], needs[i]) for i in range(n) if widths[i] < needs[i] - 1]
    return {"norm": norm, "widths": widths, "needs": needs, "bad": bad}


def _transpose(rows: list[list[str]]) -> list[list[str]]:
    n = max(len(r) for r in rows)
    norm = [r + [""] * (n - len(r)) for r in rows]
    return [[norm[ri][ci] for ri in range(len(norm))] for ci in range(n)]


def advise(hdr: list[str], widths: list[int], needs: list[int], n_rows: int,
           transposed_fits: bool | None) -> list[str]:
    """表头放不下时的整改方向：转置 / 分组 / 压表头。只调列宽不改内容是渲染器的纪律，
    所以放不下只能回数据模型或草稿改表的形状与表头。"""
    tips: list[str] = []
    W = sum(widths) or CONTENT_WIDTH
    total_need = sum(needs)
    n = len(hdr)
    if total_need <= W:
        return ["各列表头需求合计放得下，是正文长单元格抢走了宽度——把长文字移到表后说明，单元格只留短值"]
    tips.append(f"表头总需求超出版心 {(total_need - W) / W * 100:.0f}%，只调列宽救不回来")
    if transposed_fits:
        tips.append(f"转置：数据只有 {n_rows} 行却有 {n} 列，转置（量作行、原行键作列）后预计表头全一行"
                    "——算例模型里把该表 布局 设为「转置」或「自动」")
    elif n_rows <= 2 and n >= 3:
        tips.append(f"数据只有 {n_rows} 行，可考虑转置；但转置后仍放不下，还须配合分组或压表头")
    if n >= 6:
        tips.append(f"分组：{n} 列偏多——按量的类别拆成 2~3 张表（算例模型 表格.分组 + 分组表名）")
    units: dict[str, int] = {}
    for h in hdr:
        for u in re.findall(r"[（(]([^（）()]{1,12})[）)]\s*$", h):
            units[u] = units.get(u, 0) + 1
    shared = [u for u, c in units.items() if c >= 2]
    if shared:
        tips.append("压表头：单位「" + "」「".join(shared) + "」在多列重复——提到表后单位说明里说一次，表头只留量名")
    for k in range(6, 1, -1):
        pre: dict[str, int] = {}
        for h in hdr:
            if len(h) > k:
                pre[h[:k]] = pre.get(h[:k], 0) + 1
        hit = [x for x, c in pre.items() if c >= 2]
        if hit:
            tips.append(f"压表头：{pre[hit[0]]} 列共用前缀「{hit[0]}」——压成简称，在引出句里交代一次")
            break
    if len(tips) == 1:
        tips.append("压表头：表头只留符号或 2~4 字的量名，说明性文字移到表前引出句")
    return tips


def estimate_md_tables(md_text: str) -> list[dict]:
    """对 markdown 里每张 `[TABLE: 名]` 表估算表头是否一行放得下。

    返回每张表一个 dict：
      表名、行号（标记所在行，1 起）、列数、行数（数据行）、
      表头是否全一行（bool）、超出比例（表头总需求超出版心的比例，≤0 记 0）、
      折行列（[{表头, 列宽, 需求}]）、列宽（DXA 列表）、建议（list[str]，全一行时为空）。
    """
    results = []
    for t in parse_md_tables(md_text):
        rows = t["行"]
        lay = _layout(rows)
        hdr = lay["norm"][0]
        n_rows = len(rows) - 1
        ok = not lay["bad"]
        over = max(0.0, (sum(lay["needs"]) - CONTENT_WIDTH) / CONTENT_WIDTH)
        tips: list[str] = []
        if not ok:
            tfits = None
            if n_rows >= 1 and len(hdr) > len(rows):
                tfits = not _layout(_transpose(rows))["bad"]
            tips = advise(hdr, lay["widths"], lay["needs"], n_rows, tfits)
        results.append({
            "表名": t["名"], "行号": t["行号"], "列数": len(hdr), "行数": n_rows,
            "表头是否全一行": ok, "超出比例": round(over, 4),
            "折行列": [{"表头": h, "列宽": w, "需求": nd} for h, w, nd in lay["bad"]],
            "列宽": lay["widths"], "建议": tips,
        })
    return results


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        description="估算 markdown 表格的表头能否一行放下（移植 generate_docx.js 的列宽分配）。"
                    "只打印估算；判定与退出码请用 check_table_headers.py --md。")
    ap.add_argument("md", nargs="+", help="markdown 文件（只审带 [TABLE: 表名] 标记的表）")
    a = ap.parse_args(argv)
    rc = 0
    for p in a.md:
        path = Path(p)
        if not path.exists():
            print(f"❌ 找不到文件：{p}")
            rc = 1
            continue
        for r in estimate_md_tables(path.read_text(encoding="utf-8")):
            flag = "✅" if r["表头是否全一行"] else "⚠️ "
            over = "" if r["表头是否全一行"] else "，超出版心 %.0f%%" % (r["超出比例"] * 100)
            print(f"{flag} {path.name}:{r['行号']} 「{r['表名']}」{r['列数']}列×{r['行数']}行{over}")
            for b in r["折行列"]:
                print(f"      折行：「{b['表头']}」{b['列宽']}<{b['需求']}")
            for tip in r["建议"]:
                print(f"      ↳ {tip}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
