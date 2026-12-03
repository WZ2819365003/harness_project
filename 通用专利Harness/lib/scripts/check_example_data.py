#!/usr/bin/env python3
"""数据一致性闸：查实施例里"自己跟自己对不上"的数据。

**与数值复算闸的分工**：
  `check_numeric_consistency` 查的是**登记在册**的量——读 `config/数值台账.json`，
  按声明的公式复算。它只覆盖有人想起来去登记的那些，登记之外一律不看。
  本闸不需要任何登记，直接从稿子里把数据关系刨出来对，专治"没人登记因而没人发现"。

三类判据（都是实测靠手算才发现的类别）：

  sum_mismatch      表格里的合计/总计行 ≠ 分项之和
  table_cross_mismatch 跨表的同名行×同名列给出了不同的值（数据链断点）
  figure_only_value 生图提示词里出现了正文与表格中都没有的数值
  figure_duplicates_table 图锁定的数值被同章某张表完全覆盖（图只是把表换了层皮）
                    （图生数值会污染权利要求的特征范围；实测出现过模型自己
                     编出"参与资源128个""调控指令6次"这类正文没有的指标）

用法：
  python3 lib/scripts/check_example_data.py                 # 查当前项目全部草稿
  python3 lib/scripts/check_example_data.py 草稿/06_实施例.md
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa: E402

NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
SUM_ROW_RE = re.compile(r"^(合计|总计|小计|全场合计|总和)$")
TABLE_MARK_RE = re.compile(r"^\[TABLE\s*[:：]?\s*(.*)\]\s*$")
IMAGE_RE = re.compile(r"^\[IMAGE\s*[:：]\s*(.*)\]\s*$")
# 图里这些数字不必在正文出现：坐标刻度、颜色值、行列数这类版面参数
FIG_IGNORE_CTX = ("行", "列", "个页签", "个菜单", "个节点", "至", "轴", "分辨率")

TOL = 0.011      # 分项求和的容差：正文多为两位小数，累加误差不超过 1 分


def _rows(lines: list[str], i: int) -> tuple[list[list[str]], int]:
    """从第 i 行起读一张 markdown 表，返回 (单元格矩阵, 下一行号)。"""
    out = []
    while i < len(lines) and lines[i].strip().startswith("|"):
        s = lines[i].strip()
        if not re.fullmatch(r"\|[\s:\-|]+\|", s):
            out.append([c.strip() for c in s.strip("|").split("|")])
        i += 1
    return out, i


def _num(cell: str) -> float | None:
    c = cell.replace(",", "").replace("，", "")
    m = NUM_RE.search(c)
    if not m:
        return None
    # 带正负号的残差列（+28.10 / -0.50）要保留符号
    sign = -1 if re.search(r"[-−]\s*" + re.escape(m.group(0).lstrip("-")), c) else 1
    v = float(m.group(0))
    return v if v < 0 else sign * v


def check_sum_rows(text: str) -> list[dict]:
    """合计行 ≠ 分项之和。"""
    out = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        if not lines[i].strip().startswith("|"):
            i += 1
            continue
        rows, nxt = _rows(lines, i)
        start = i
        i = nxt
        if len(rows) < 3:
            continue
        head, body = rows[0], rows[1:]
        tot_idx = [k for k, r in enumerate(body) if r and SUM_ROW_RE.fullmatch(r[0].strip())]
        if not tot_idx:
            continue
        ti = tot_idx[0]
        parts = [r for k, r in enumerate(body) if k != ti]
        for col in range(1, len(head)):
            tv = _num(body[ti][col]) if col < len(body[ti]) else None
            if tv is None:
                continue
            vals = [_num(r[col]) for r in parts if col < len(r)]
            vals = [v for v in vals if v is not None]
            if len(vals) < 2:
                continue
            s = sum(vals)
            if abs(s - tv) > max(TOL, abs(tv) * 1e-4):
                out.append({
                    "code": "sum_mismatch", "line": start + 1,
                    "msg": f"表「{head[col]}」列的合计写 {tv:g}，分项之和为 {s:g}"
                           f"（差 {tv - s:+g}）",
                })
    return out


def _all_tables(text: str) -> list[tuple[int, list[list[str]]]]:
    lines = text.splitlines()
    out, i = [], 0
    while i < len(lines):
        if lines[i].strip().startswith("|"):
            rows, nxt = _rows(lines, i)
            if len(rows) >= 2:
                out.append((i + 1, rows))
            i = nxt
        else:
            i += 1
    return out


_UNIT_PAREN_RE = re.compile(r"[（(][^）)]*[）)]")
_INLINE_MATH_RE = re.compile(r"\$[^$]*\$")


def _norm(s: str) -> str:
    """列名/行名归一：去掉单位括号与行内公式，压掉空白。

    **序号必须保留**：「储能 1」与「储能 2」若都压成「储能」，
    两台设备的不同参数会被当成同一个量的矛盾取值（实测误报 4 条）。
    """
    s = _INLINE_MATH_RE.sub("", s)
    s = _UNIT_PAREN_RE.sub("", s)
    return re.sub(r"\s+", "", s).strip()


# 只有"整格就是一个数"才参与跨表比对。区间（40~90）、复合文本
# （东区 203、南区 222）、带说明的格子都不是同一个量的取值，
# 拿它们比对必然误报（实测：三张参数表的「响应时延/取值范围」互相打架）。
_PURE_NUM_RE = re.compile(r"^[+\-−]?\d+(?:\.\d+)?$")


def _pure_num(cell: str) -> float | None:
    c = re.sub(r"[（(][^）)]*[）)]|\s|,|，", "", cell).replace("−", "-")
    return float(c) if _PURE_NUM_RE.fullmatch(c) else None


def check_cross_tables(text: str) -> list[dict]:
    """跨表同名行 × 同名列必须同值。

    这是手算时真正管用的那条：6.2 的「分配结果」与 6.3 的「分配量」若对不上，
    整条数据链就断了。用结构化的行名×列名配对，不碰中文散文——
    早先试过按「中文标签 + 数值」在正文里配对，误报率极高：
    「恢复代价」既指园区合计也指单台储能，「段要求时长不低于」分属两个尖峰段，
    连「调整为」这种动词都会被当成标签。
    """
    seen: dict[tuple[str, str], list[tuple[int, int, float, str]]] = {}
    for ti, (ln, rows) in enumerate(_all_tables(text)):
        head = [_norm(c) for c in rows[0]]
        body = [r for r in rows[1:] if r and r[0].strip()]
        # 首列有重名时用前两列做组合键：残差表的首列是站点、次列才是资源，
        # 只取首列会把同一站点的两行当成同一个量（实测误报 5 条）。
        col0 = [_norm(r[0]) for r in body]
        composite = len(set(col0)) < len(col0)
        for r in body:
            key_row = _norm(r[0])
            if composite and len(r) > 1:
                key_row = f"{key_row}·{_norm(r[1])}"
            if not key_row or SUM_ROW_RE.fullmatch(key_row):
                continue
            start = 2 if composite else 1
            for ci in range(start, min(len(head), len(r))):
                v = _pure_num(r[ci])
                if v is None or not head[ci]:
                    continue
                seen.setdefault((key_row, head[ci]), []).append((ti, ln, v, r[ci].strip()))
    out = []
    for (rk, ck), hits in seen.items():
        # 只跨表比：同一张表内的重名行由组合键区分，仍撞名的多是排版重复，不是矛盾
        if len({h[0] for h in hits}) < 2:
            continue
        vals = {round(h[2], 4) for h in hits}
        if len(vals) > 1:
            where = "、".join(f"L{ln} 写 {raw}" for _, ln, _, raw in hits)
            out.append({
                "code": "table_cross_mismatch", "line": hits[0][1],
                "msg": f"「{rk}」的「{ck}」在不同表里给出了不同的值（{where}）",
            })
    return out


def check_figure_values(text: str) -> list[dict]:
    """生图提示词里的数值必须在正文或表格里出现过。"""
    out = []
    lines = text.splitlines()
    prose = "".join(ln for ln in lines if not IMAGE_RE.match(ln.strip()))
    prose_nums = set(NUM_RE.findall(prose))
    for i, raw in enumerate(lines, 1):
        m = IMAGE_RE.match(raw.strip())
        if not m:
            continue
        payload = m.group(1)
        name = payload.rsplit("|", 1)[-1].strip() if "|" in payload else ""
        # 色值不是数据：`#0B1220` 里的 1220、`1px 描边` 里的 1 都不该要求正文出现
        body = re.sub(r"#[0-9A-Fa-f]{3,8}|\b\d+\s*px\b", " ", payload.split("|")[0])
        for nm in NUM_RE.finditer(body):
            v = nm.group(0)
            if v in prose_nums or len(v) <= 2:
                continue      # 一两位的数多是版面参数（四个卡片、5 个节点）
            ctx = body[nm.end():nm.end() + 3]
            if any(k in ctx for k in FIG_IGNORE_CTX):
                continue
            out.append({
                "code": "figure_only_value", "line": i,
                "msg": f"图「{name}」的提示词里出现了正文与表格中都没有的数值 {v}"
                       f"——图生数值会污染权利要求的特征范围",
            })
    return out


def _fig_locked_rows(body: str) -> list[set[str]]:
    """从提示词里抽出「逐行数值锁定为 …」声明的各行，返回每行的数值集合。

    格式形如：`逐行数值锁定为：1 / 绿电 / 412 / 03时15分 / 412；2 / 公网 / 254 / …`
    行以中文分号分隔、单元格以斜杠分隔。
    """
    m = re.search(r"(?:逐行数值锁定为|逐行数值锁定|卡片文字与数值必须严格为)[：:]\s*(.+)", body)
    if not m:
        return []
    rows = []
    for seg in m.group(1).split("；"):
        if "/" not in seg:
            continue
        nums = {v for v in NUM_RE.findall(seg) if len(v) > 1}
        if nums:
            rows.append(nums)
    return rows


def check_figure_duplicates_table(text: str) -> list[dict]:
    """图声明的表格逐行与稿里某张表逐行对应 = 图只是把表换了层皮。

    **为什么必须单列**：`figure_only_value` 要求图里的数字都能在正文找到出处，
    这条要求本身没错，但它有一个**最省事的满足方式——照着表画**。实测踩过：
    连续 7 份稿的第 6 章界面图，其声明的表格每一行都与同章某张表一一对应，
    图因而不承载任何表格之外的信息。闸把人推向了同质化，这是判据的副作用，
    只能再加一条判据把它收回来。

    判据取**逐行对应**而非数值集合覆盖：图引用表里的关键量是正常的（指标卡就该引用），
    整张表被搬进图里才是问题。命中条件为图声明的行数不少于 3、且其中至少 3 行
    能在同一张表里找到数值集合相同的行。
    """
    out = []
    lines = text.splitlines()
    tables = [(ln, [{v for cell in row for v in NUM_RE.findall(cell) if len(v) > 1}
                    for row in rows])
              for ln, rows in _all_tables(text)]
    for i, raw in enumerate(lines, 1):
        m = IMAGE_RE.match(raw.strip())
        if not m:
            continue
        payload = m.group(1)
        name = payload.rsplit("|", 1)[-1].strip() if "|" in payload else ""
        body = payload.split("|")[0]
        fig_rows = _fig_locked_rows(body)
        if len(fig_rows) < 3:
            continue
        for tln, trows in tables:
            hit = sum(1 for fr in fig_rows
                      if fr and any(fr == tr for tr in trows))
            if hit >= 3:
                out.append({
                    "code": "figure_duplicates_table", "line": i,
                    "msg": f"图「{name}」声明的 {len(fig_rows)} 行里有 {hit} 行与第 {tln} 行"
                           f"那张表逐行对应——图只是把表换了层皮，不承载表格之外的信息。"
                           f"图该画表画不出来的东西：时序、分布、拓扑、因果、现场形态；"
                           f"这一节若没有表画不出来的东西，就不配图",
                })
                break
    return out


# ---------- 表内自洽：声明的个数、累计列 ----------
# 两条都不靠台账，只靠表自己：
#   ① 表前说「共 8 台……如下表所示」，表里就该有 8 行——删掉一行，正文与表当场矛盾；
#   ② 表头带「累计」的列，逐行差分应等于某张同键表里的分项列——把 700 写成 700000，
#      或者累计列抄错一行，代理师心算就能发现，而「合计行」判据管不到这种没有合计行的表。
_COUNT_DECL_RE = re.compile(r"共\s*(\d{1,4})\s*(台|个|条|座|组|项|类|家|套|处|只|名|段)")


def check_declared_row_count(text: str) -> list[dict]:
    out = []
    lines = text.splitlines()
    for start, rows in _all_tables(text):
        lead = ""
        for back in range(start - 2, max(-1, start - 8), -1):
            t = lines[back].strip()
            if t and not t.startswith(("|", "[", "#", ">")):
                lead = t
                break
        # 只看**引出表的那一句**，且这一句里只许有一个带量词的个数。回放历史认可稿时踩过：
        # 「共 288 个时段……如下表」的表并不逐个列时段；「论点 3 个、缺陷 4 条，认领关系共 5 项」
        # 一句三个数，说不清哪个对应行数。拿不准就不判，宁漏勿误。
        sent = next((x for x in re.split(r"(?<=[。；])", lead) if "如下表" in x or "见下表" in x), "")
        ms = _COUNT_DECL_RE.findall(sent)
        any_counts = re.findall(r"\d+\s*(?:台|个|条|座|组|项|类|家|套|处|只|名|段)", sent)
        if len(ms) != 1 or len(any_counts) != 1:
            continue
        if int(ms[0][0]) > 30:           # 几十上百个对象不会逐行列出
            continue
        n = int(ms[0][0])
        body = [r for r in rows[1:] if not re.match(r"^(合计|总计|小计|平均)", r[0].strip())]
        if n >= 2 and body and len(body) != n:
            out.append({"code": "row_count_mismatch", "line": start,
                        "msg": f"表前写「共 {n} {ms[0][1]}」，表里却是 {len(body)} 行——少列了还是多列了，与正文对齐"})
    return out


def check_cumulative_columns(text: str) -> list[dict]:
    out = []
    tables = _all_tables(text)
    parts: list[tuple[list[str], dict]] = []          # (表头, {行键: [数值…]})
    for _, rows in tables:
        parts.append((rows[0], {r[0].strip(): [_pure_num(c) for c in r] for r in rows[1:] if r}))
    for start, rows in tables:
        for ci, h in enumerate(rows[0]):
            if "累计" not in h:
                continue
            keys = [r[0].strip() for r in rows[1:]]
            cum = [_pure_num(r[ci]) if ci < len(r) else None for r in rows[1:]]
            if len(cum) < 3 or any(v is None for v in cum):
                continue
            diffs = [cum[0]] + [cum[k] - cum[k - 1] for k in range(1, len(cum))]
            best = None
            for hdr, by_key in parts:
                if not all(k in by_key for k in keys):
                    continue
                for cj in range(1, len(hdr)):
                    if "累计" in hdr[cj]:
                        continue
                    col = [by_key[k][cj] if cj < len(by_key[k]) else None for k in keys]
                    if any(v is None for v in col):
                        continue
                    same = [abs(a - b) <= 1e-6 * max(1.0, abs(b)) for a, b in zip(diffs, col)]
                    if sum(same) * 2 >= len(same) and (best is None or sum(same) > sum(best[0])):
                        best = (same, hdr[cj], col)
            if best and not all(best[0]):
                bad = [f"{keys[k]}（差分 {diffs[k]:g} ≠ {best[1]} {best[2][k]:g}）"
                       for k, ok in enumerate(best[0]) if not ok]
                # 累计列错一格会连带下一行的差分也对不上，只报头一处
                out.append({"code": "cumulative_mismatch", "line": start,
                            "msg": f"「{h}」列与分项列「{best[1]}」对不上：{bad[0]}——累计值或分项值有一个写错了"})
    return out


# ---------- 内容自洽：效果数字的出处、区间判断的真假 ----------
_NUMX = r"-?\d+(?:\.\d+)?"
_VIS_MARK_RE = re.compile(r"\[(?:IMAGE|IMAGE_ASSET|FIGURE|TABLE)[^\]]*\]")


def _chapter_bodies(text: str) -> dict[int, list[tuple[int, str]]]:
    out: dict[int, list[tuple[int, str]]] = {}
    cur = None
    for i, raw in enumerate(text.splitlines(), 1):
        m = re.match(r"^##\s*(\d)\s*[.．]", raw.strip())
        if m:
            cur = int(m.group(1))
            continue
        if cur is not None:
            out.setdefault(cur, []).append((i, raw))
    return out


def _derivable(v: float, nums: list[float]) -> bool:
    """v 能否由同一行里的两个数推出来（差、比、相对变化；百分数同理）。"""
    for a in nums:
        for b in nums:
            if a == b:
                continue
            for d in (a - b, (a - b) / a if a else None, (a - b) / b if b else None, a / b if b else None):
                if d is None:
                    continue
                for c in (abs(d), abs(d) * 100):
                    if abs(c - abs(v)) <= 0.006 * max(1.0, abs(v)):
                        return True
    return False


def check_effect_numbers_sourced(text: str) -> list[dict]:
    """第 7 章的小数与百分数，须在第 5/6 章找得到，或能由同一行的两个数推出来。

    效果是实施例的结论，不是新数据。对抗测试里把「标准差被低估约 52%」改成「约 87%」，
    14 项机械闸全绿——没有任何一道闸问过「这个数是哪来的」。只看小数与百分数：
    「三部分方法」「8 台机组」这类整数到处都是，查了只会满屏噪声。"""
    ch = _chapter_bodies(text)
    if 7 not in ch or not (5 in ch or 6 in ch):
        return []
    body = _VIS_MARK_RE.sub("", "\n".join(r for c in (5, 6) for _, r in ch.get(c, [])))
    have = [float(x) for x in set(re.findall(_NUMX, body))]
    out = []
    for i, raw in ch[7]:
        line = re.sub(r"\$[^$]*\$", " ", _VIS_MARK_RE.sub("", raw))
        for m in re.finditer(r"(?<![\w.])(" + _NUMX + r")\s*(%|％)?", line):
            v, pct = m.group(1), m.group(2)
            if "." not in v and not pct:
                continue
            f = float(v)
            if any(abs(h - c) <= 0.006 * max(1.0, abs(c)) for h in have for c in (f, f / 100, f * 100)):
                continue
            # 派生值（降 83.7%、扩展幅度 126%）只认**紧挨在它前面的三个数**推出来的。
            # 整行都算的话，长句里十几个数两两组合几乎什么都凑得出，等于没查。
            near = [float(x) for x in re.findall(_NUMX, line[:m.start()])][-3:]
            if _derivable(f, near):
                continue
            out.append({"code": "effect_number_unsourced", "line": i,
                        "msg": f"第 7 章的「{v}{pct or ''}」在第 5/6 章找不到，也推不出来——"
                               "效果数字须来自实施例；是抄错了，还是实施例里漏写了这个结果？"})
    return out


_RANGE_RE = re.compile(r"(" + _NUMX + r")\s*[~∼～至]\s*(" + _NUMX + r")")
_IN_RE = re.compile(r"[^，,。]{0,10}(?:之内|以内|范围内|区间内)")
_OUT_RE = re.compile(r"[^，,。]{0,10}(?:之外|以外|范围外|区间外)")


def check_range_claims(text: str) -> list[dict]:
    """同一句里「……= v，落在 a~b 范围之内/之外」的真假。

    实测踩过：比值 1.0175 明明在 0.95~1.05 内，正文写成「常态范围之外」，过了全部闸门交付。
    只判句式完整的情形（等号给出的值 + 落在/处于 + 区间 + 内外词），拿不准就不判。"""
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        if raw.strip().startswith(("|", "[", "#")):
            continue
        for sent in re.split(r"[。；]", raw):
            m = _RANGE_RE.search(sent)
            if not m:
                continue
            a, b = float(m.group(1)), float(m.group(2))
            before, after = sent[:m.start()], sent[m.end():m.end() + 16]
            vals = re.findall(r"=\s*(" + _NUMX + r")(?!\s*[/×*\d])", before)
            if a >= b or not vals or not re.search(r"(?:落在|处于|位于|属于)[^，,]{0,14}$", before):
                continue
            is_in, is_out = bool(_IN_RE.match(after)), bool(_OUT_RE.match(after))
            if is_in == is_out:
                continue
            v = float(vals[-1])
            if (a <= v <= b) != is_in:
                out.append({"code": "range_claim_false", "line": i,
                            "msg": f"{v:g} {'在' if a <= v <= b else '不在'} {a:g}~{b:g} 之内，"
                                   f"正文却写成「{'之内' if is_in else '之外'}」——这句话自相矛盾"})
    return out


# ---------- 实施例取值 vs 第 5 章声明的取值范围 ----------
def _norm_sym(sym: str) -> str:
    return re.sub(r"\s|\\text|\\mathrm|\\,|\{|\}", "", sym)


def check_example_within_declared_range(text: str) -> list[dict]:
    """第 5 章写了「$ε$ …取值范围为 0.005~0.02」，第 6 章就不该出现 $ε=0.1$。

    只对得上**同一个符号**的才判（回放 32 份认可稿：声明区间 209 个、第 6 章按符号对上 21 处、
    越界 0 处）。没带符号的参数（「历史窗口取最近 60 个交易日」）对不上号，本判据管不到，
    留给判断项独立复核。"""
    ch = _chapter_bodies(text)
    if 5 not in ch or 6 not in ch:
        return []
    declared: dict[str, tuple[float, float]] = {}
    for _, raw in ch[5]:
        for sent in re.split(r"[。；]", raw):
            m = re.search(r"取值(?:范围|区间)(?:通常|一般)?(?:为|是|取|在)?\s*\$?\s*(" + _NUMX + r")\s*(%?)\s*"
                          r"(?:[~∼～至]|\\sim)+\s*(" + _NUMX + r")\s*(%?)", sent)
            syms = re.findall(r"\$([^$=]{1,40})\$", sent[:m.start()]) if m else []
            if not syms:
                continue
            a, b = float(m.group(1)), float(m.group(3))
            if m.group(4) == "%":
                a, b = a / 100, b / 100
            if a < b:
                declared.setdefault(_norm_sym(syms[-1]), (a, b))
    out = []
    pats = [re.compile(r"\$([^$=]{1,40})\s*=\s*(" + _NUMX + r")\s*(\\?%)?\s*\$"),
            re.compile(r"\$([^$=]{1,40})\$\s*(?:取为|取值为|取|=|为)\s*(" + _NUMX + r")(%)?(?![.\d]|\s*(?:[~∼～至]|\\sim))")]
    for i, raw in ch[6]:
        if raw.strip().startswith("|"):
            continue
        for rx in pats:
            for m in rx.finditer(raw):
                key = _norm_sym(m.group(1))
                if key not in declared:
                    continue
                v = float(m.group(2)) / (100 if m.group(3) else 1)
                a, b = declared[key]
                if not (a - 1e-9 <= v <= b + 1e-9):
                    out.append({"code": "example_out_of_declared_range", "line": i,
                                "msg": f"实施例里 ${m.group(1).strip()}$ 取 {v:g}，越出第 5 章声明的取值范围 "
                                       f"{a:g}~{b:g}——改实施例的取值，或把第 5 章的范围放宽到覆盖它"})
    return out


ASSET_RE = re.compile(r"^\[IMAGE_ASSET\s*[:：]\s*([^|\]]+?)\s*(?:\|[^\]]*)?\]\s*$")


def check_adopted_figure_values(text: str, root: Path | None = None) -> list[dict]:
    """已回填的图：用 提示词存档.json 里存下的提示词再核一遍数值出处。

    回填后草稿里只剩 `[IMAGE_ASSET: …png]`，提示词没了，check_figure_values 就看不到图里画了什么数。
    这时若正文数值被重算（算例模型改了、引擎换了舍入），表格与正文会随解析自动更新，
    图却还是旧值——读者一对就是图文不一。存档的提示词正是图上的数，拿它比。"""
    import json as _json
    root = root or DATA_ROOT
    arch_f = root / "素材库" / "AI生图" / "提示词存档.json"
    if not arch_f.exists():
        return []
    arch = _json.loads(arch_f.read_text(encoding="utf-8"))
    lines = text.splitlines()
    prose = "".join(ln for ln in lines if not IMAGE_RE.match(ln.strip()))
    prose_nums = set(NUM_RE.findall(prose))
    out = []
    for i, raw in enumerate(lines, 1):
        m = ASSET_RE.match(raw.strip())
        if not m:
            continue
        fname = Path(m.group(1).strip()).name
        ent = arch.get(fname)
        if not ent:
            continue
        body = re.sub(r"#[0-9A-Fa-f]{3,8}|\b\d+\s*px\b", " ", ent.get("提示词", ""))
        stale = []
        for nm in NUM_RE.finditer(body):
            v = nm.group(0)
            if v in prose_nums or len(v) <= 2:
                continue
            if any(k in body[nm.end():nm.end() + 3] for k in FIG_IGNORE_CTX):
                continue
            stale.append(v)
        if stale:
            out.append({"code": "adopted_figure_stale_value", "line": i,
                        "msg": f"已回填的图 {fname} 画着正文里已找不到的数值 {'、'.join(sorted(set(stale)))}"
                               "——多半是数据重算后图没重画：用 gen_image.py --show-prompt 取回提示词、改数、单张重画覆盖同名 png"})
    return out


# 三条内容自洽判据只告警：压缩篇幅时最常误报（效果数字的出处被删、取值范围句被合并），
# 而每次误报都会推着子代理往正文里补出处句。数值复算闸仍阻断，兜住数字本身。
ADVISORY_CODES = {"effect_number_unsourced", "range_claim_false", "example_out_of_declared_range"}


def check(text: str) -> list[dict]:
    return (check_sum_rows(text) + check_cross_tables(text)
            + check_figure_values(text) + check_figure_duplicates_table(text)
            + check_declared_row_count(text) + check_cumulative_columns(text)
            + check_effect_numbers_sourced(text) + check_range_claims(text)
            + check_example_within_declared_range(text)
            + check_adopted_figure_values(text))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="实施例数据一致性闸")
    ap.add_argument("drafts", nargs="*", help="草稿 md（缺省为当前项目全部章节）")
    a = ap.parse_args(argv)

    paths = [Path(p) for p in a.drafts] or sorted(
        p for p in (DATA_ROOT / "草稿").glob("[0-9][0-9]_*.md")
        if not p.name.startswith("00_"))
    if not paths:
        print("❌ 找不到草稿")
        return 1
    text = "\n".join(p.read_text(encoding="utf-8") for p in paths)
    found = check(text)
    errs = [e for e in found if e["code"] not in ADVISORY_CODES]
    warns = [e for e in found if e["code"] in ADVISORY_CODES]
    for e in warns:
        loc = f"L{e['line']}: " if e["line"] else ""
        print(f"  ⚠️ [{e['code']}] {loc}{e['msg']}（告警，不阻断）")
    if errs:
        print(f"❌ 数据一致性闸未通过（{len(errs)} 项）：")
        for e in errs:
            loc = f"L{e['line']}: " if e["line"] else ""
            print(f"  [{e['code']}] {loc}{e['msg']}")
        return 1
    print("✅ 数据一致性闸通过：合计与分项相符、跨表同名量同值、图中数值均有正文来源"
          + (f"（内容自洽告警 {len(warns)} 项，交付前请发明人核对）" if warns else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
