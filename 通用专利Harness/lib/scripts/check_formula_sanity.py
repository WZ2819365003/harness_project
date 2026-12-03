#!/usr/bin/env python3
"""公式与变量健全性闸：查"排得漂亮但数学上错"的那一类。

**为什么必须单列一道闸**：渲染类问题（空占位框、漏成字面单词、字符割裂）
已由 formula.js 与写后闸覆盖；但**内容类错误一条都挡不住**——LaTeX 引擎
会把它们排得漂漂亮亮地错，而这恰恰是让专利站不住的那类。

判据来自实测错误的**失效模式抽象**，不是针对某条公式打补丁：

  dim_conversion_missing  功率量纲 × 时间量纲相乘，式中却无 60/3600 换算系数
                          （实测 5 处：多资源 4 条 + 可行域 1 条。根因是
                           "表里标 min、公式按 h 推导"的习惯性割裂）
  dim_mismatch_mul        相乘两项的量纲不可乘（实测：晴空模型 kW × W/m²）
  dim_mismatch_addsub     加减两侧量纲不同（实测：MW 分位数 + 无量纲覆盖率差）
  symbol_undefined        符号在公式或正文行内公式中出现，全文却无定义句
                          （实测：L_net_pv 只出现一次、无定义）
  symbol_two_notations    同一个量两种记号（实测：P_pv^meas 与 P_{pv,meas}）
  symbol_two_definitions  同一符号被两条公式各自定义为不同表达式
                          （实测：区间上下界 L(t)/U(t) 有两套互不相同的生成式）

**刻意不做的**：领域知识错误（DFT 核用连续频率）判不了；加权和分项是否
同尺度、范数内分量量纲是否一致，需人判，留在验收报告的判断项清单里。

用法：
  python3 lib/scripts/check_formula_sanity.py
  python3 lib/scripts/check_formula_sanity.py 草稿/05_技术方案.md --verbose
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa: E402

FORMULA_RE = re.compile(r"^\[FORMULA\s*[:：]\s*(.+)\]\s*$")
INLINE_RE = re.compile(r"\$([^$]+)\$")

# ── 量纲分类 ───────────────────────────────────────────────────────────────
# 只登记本领域真正用到的单位。分类是为了判"能不能相乘/相加"，不做完整量纲代数。
UNIT_KIND = {
    "kW": "功率", "MW": "功率", "W": "功率",
    "kWh": "电量", "MWh": "电量", "Wh": "电量",
    "min": "时间", "s": "时间", "h": "时间", "秒": "时间", "分钟": "时间", "小时": "时间",
    "℃": "温度", "K": "温度",
    "元": "金额", "元/kWh": "电价", "元/MWh": "电价", "元/t": "燃料价", "元/m³": "燃料价",
    "W/m²": "辐照", "Wh/m²": "辐照量",
    "%": "无量纲", "无量纲": "无量纲", "档": "无量纲", "个": "无量纲", "台": "无量纲",
    "m/s": "速度", "kV": "电压", "g/kWh": "耗率", "m³/kWh": "耗率",
}
UNIT_ALT = "|".join(sorted((re.escape(u) for u in UNIT_KIND), key=len, reverse=True))

# 功率 × 时间 = 电量，但**仅当单位不配套时**才需要换算系数。
# kW×h 就是 kWh、MW×h 就是 MWh，写个 /1 反而是错的；kW×min 才必须带 60。
# 原先这里只按「功率·时间」这对量纲判，不看具体单位，于是把完全正确的
# MW×h 一并报了出来（实测在一份储能稿里连报 3 处，全是误报）。
# 判据因此下沉到单位串本身：时间单位为小时时配套，为分/秒时才要系数。
NEEDS_60 = {("功率", "时间")}
_HOUR_UNITS = {"h", "小时"}
CONV_RE = re.compile(r"\b(60|3600|1000|24)\b")
# 运算符命令不是符号，混进乘法项会把 \Delta P 之类拆错
_OPS = {"cdot", "times", "frac", "left", "right", "sum", "prod", "min", "max",
        "exp", "log", "ln", "sqrt", "quad", "mathrm", "mathbf", "mathbb", "text",
        "big", "Big", "bigcup", "bigcap", "cup", "cap", "int", "lim", "arg",
        "hat", "bar", "tilde", "operatorname", "mathcal", "in", "forall", "exists"}

# 相乘不可组合的量纲对（结果无物理意义）
BAD_MUL = {("功率", "辐照"), ("电量", "辐照"), ("功率", "温度"), ("电量", "温度")}


_GREEK_NAME = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "ϵ": "epsilon", "ζ": "zeta",
    "η": "eta", "θ": "theta", "ϑ": "vartheta", "ι": "iota", "κ": "kappa", "λ": "lambda", "μ": "mu",
    "ν": "nu", "ξ": "xi", "π": "pi", "ρ": "rho", "σ": "sigma", "τ": "tau", "υ": "upsilon",
    "φ": "phi", "ϕ": "phi", "χ": "chi", "ψ": "psi", "ω": "omega",
    "Γ": "Gamma", "Δ": "Delta", "Θ": "Theta", "Λ": "Lambda", "Ξ": "Xi", "Π": "Pi", "Σ": "Sigma",
    "Φ": "Phi", "Ψ": "Psi", "Ω": "Omega",
}


def _flat(sym: str) -> str:
    """符号归一：`P_{pv,meas}`、`P_pv^{meas}`、`P_{pv}^{meas}` → `Ppvmeas`。

    用于判"同一个量是不是写了两种记号"——归一后相同、原样不同即是。
    """
    s = re.sub(r"\\[A-Za-z]+", lambda m: m.group(0)[1:], sym)
    # 正文里的希腊字母常直接写成 Unicode（「ρref 为参比密度」），公式里写的是 `\rho_{ref}`。
    # 公式侧归一成 `rhoref`，正文侧若原样留着 `ρ`，合法的定义句就对不上、被判「未定义」。
    # 两侧一律落到拉丁拼写。（冒烟测试搭干净项目时发现：连 e2e 用的认可稿样例都中了这条。）
    s = "".join(_GREEK_NAME.get(ch, ch) for ch in s)
    return re.sub(r"[\s{}\\^_,()'′·]", "", s)


def collect_units(text: str) -> dict[str, str]:
    """从正文抽「符号 → 单位」。三种声明形态都认。"""
    units: dict[str, str] = {}
    pats = [
        rf"\$([^$]{{1,30}})\$\s*[（(]\s*({UNIT_ALT})\s*[)）]",           # $P_0$（kW）
        rf"\$([^$]{{1,30}})\$[^。；\n]{{0,30}}?单位为\s*({UNIT_ALT})",   # $C_r$ … 单位为 元
        rf"\|\s*[^|\n]*\|\s*\$([^$]{{1,30}})\$\s*\|\s*({UNIT_ALT})\s*\|",  # 表格 符号|单位
        rf"\|\s*\$([^$]{{1,30}})\$\s*\|\s*({UNIT_ALT})\s*\|",
    ]
    for p in pats:
        for sym, unit in re.findall(p, text):
            units.setdefault(_flat(sym), unit)
    return units


def _mul_terms(src: str) -> list[list[str]]:
    """粗切乘法项组：按 + − = 拆成加法项，再按 · × 与相邻并列拆乘法因子。

    不做真正的表达式解析——目标是发现"功率符号和时间符号出现在同一个乘积里"，
    过度精确反而会因括号嵌套而漏判。
    """
    # 先把运算符命令抹成空格再切词。两处都栽过跟头：
    #   不抹 → `\Delta P` 被拆成 \Delta 和 P 两个 token，对不上单位表里的
    #          `DeltaP`，功率项找不到，dim_conversion_missing 整条失效；
    #   抹得晚 → 「命令+相邻标识符」的贪心规则会把 `\cdot T_{d}` 也粘成一个
    #          token，时间项又丢了。抹在切词之前，两个问题一起解决。
    src = re.sub(r"\\(?:" + "|".join(sorted(_OPS, key=len, reverse=True)) + r")\b",
                 " ", src)
    groups = []
    for part in re.split(r"[+=]|(?<![\^_{])-(?![\d])", src):
        toks = re.findall(
            r"\\?[A-Za-zα-ωΑ-Ω][A-Za-z0-9]*\s*(?:[A-Za-z][A-Za-z0-9]*)?"
            r"(?:_\{?[^}\s]*\}?)?(?:\^\{?[^}\s]*\}?)?", part)
        if len(toks) >= 2:
            groups.append(toks)
    return groups


def _units_matched(kinds: dict[str, list[str]], units: dict[str, str]) -> bool:
    """功率×时间这一对，其具体单位是否已经配套（不需要换算系数）。

    配套 = 时间单位是小时。kW×h→kWh、MW×h→MWh 都是恒等的，
    此时再要求写 /60 或 /3600 反而把式子写错。
    """
    for tok in kinds.get("时间", []):
        if units.get(_flat(tok)) not in _HOUR_UNITS:
            return False
    return bool(kinds.get("时间"))


def check_dimensions(text: str, units: dict[str, str], verbose=False) -> list[dict]:
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        m = FORMULA_RE.match(raw.strip())
        if not m:
            continue
        src = m.group(1)
        # 集合构造式 {i : 条件} 与集合运算 ∩/∪ 里并列的是判定条件，不是乘积：
        # `\{i: g_i\le g_F\}\cap\{i: L_i\le L_F\}` 曾被判成「功率×时间缺换算」。
        if re.search(r"\\(?:cap|cup|mid)\b", src) or re.search(r"\\\{\s*[A-Za-z_]+\s*:", src):
            continue
        has_conv = bool(CONV_RE.search(src))
        for grp in _mul_terms(src):
            # 主符重复 = 归一化比值。`S_{rated}·G_{cs}/G_{STC}` 里两个 G 相除得
            # 无量纲比，整式量纲是对的；只按单位表看会判成"功率×辐照"而误报。
            # 靠单位表识别不了，因为 G_{STC} 这类基准值往往根本没标单位。
            stems = [re.match(r"\\?([A-Za-z\u03b1-\u03c9\u0391-\u03a9]+)", x) for x in grp]
            dup = {m.group(1) for m in stems
                   if m and sum(1 for n in stems if n and n.group(1) == m.group(1)) > 1}
            kinds = {}
            for tok, sm in zip(grp, stems):
                if sm and sm.group(1) in dup:
                    continue
                k = units.get(_flat(tok))
                if k:
                    kinds.setdefault(UNIT_KIND.get(k, k), []).append(tok)
            # 同一量纲在同一乘积里出现两次，多半是归一化比值（`G_{cs}/G_{STC}`
            # 是无量纲的辐照比），拿它去判"不可相乘"必然误报。剔掉再判。
            ks = {k for k, v in kinds.items() if len(v) == 1}
            for a, b in NEEDS_60:
                if {a, b} <= ks and not has_conv and not _units_matched(kinds, units):
                    out.append({
                        "code": "dim_conversion_missing", "line": i,
                        "msg": f"{'·'.join(kinds[a])}（{a}）与 {'·'.join(kinds[b])}（{b}）"
                               f"相乘却无换算系数——kW×min 是 kW·min 不是 kWh，"
                               f"须显式写出 /60（或 3600）。式：{src[:60]}",
                    })
            for pair in BAD_MUL:
                if set(pair) <= ks:
                    out.append({
                        "code": "dim_mismatch_mul", "line": i,
                        "msg": f"{'·'.join(kinds[pair[0]])}（{pair[0]}）与 "
                               f"{'·'.join(kinds[pair[1]])}（{pair[1]}）相乘，量纲不可组合。"
                               f"式：{src[:60]}",
                    })
    return out


DEF_CUE = r"(?:为|是|表示|指|记为|定义为|取值|取|即|遍历|构成)"


def _split_top(src: str) -> list[str]:
    """按顶层 + − 切加法项，括号与花括号内的不算。"""
    out, buf, depth = [], [], 0
    for ch in src:
        if ch in "({[":
            depth += 1
        elif ch in ")}]":
            depth -= 1
        if depth == 0 and ch in "+-" and buf and not buf[-1].strip().endswith(("^", "_", "\\")):
            out.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    out.append("".join(buf))
    return [s for s in (x.strip() for x in out) if s]


def check_addsub(text: str, units: dict[str, str]) -> list[dict]:
    """加减两侧量纲必须相同（实测：MW 量 + 无量纲覆盖率差）。

    只在「加法项本身就是一个已知单位的单符号」时判——一旦加法项是乘积或
    带函数，量纲要靠推导，推错了就是误报，宁可漏判。
    """
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        m = FORMULA_RE.match(raw.strip())
        if not m:
            continue
        src = m.group(1)
        rhs = src.split("=", 1)[1] if "=" in src else src
        kinds = {}
        for term in _split_top(rhs):
            k = units.get(_flat(term))
            if k:
                kinds.setdefault(UNIT_KIND.get(k, k), []).append(term)
        if len(kinds) > 1:
            desc = "、".join(f"{'·'.join(v)}（{k}）" for k, v in kinds.items())
            out.append({
                "code": "dim_mismatch_addsub", "line": i,
                "msg": f"加减两侧量纲不同：{desc}——不同量纲的量不能相加减。"
                       f"式：{src[:60]}",
            })
    return out


def check_unit_conflict(text: str) -> list[dict]:
    """正文变量闸：同一符号在不同处标了不同单位。

    公式内的记号统一由 symbol_two_notations 管；这条管的是**公式之外**——
    正文括注、参数表、符号说明表里同一个量的单位对不上。实测这类最难靠肉眼
    发现：表里写 min、正文括注写 h，公式照 h 推导，三处各说各话都"看着对"。
    """
    seen: dict[str, dict[str, int]] = defaultdict(dict)
    pats = [
        rf"\$([^$]{{1,30}})\$\s*[（(]\s*({UNIT_ALT})\s*[)）]",
        rf"\$([^$]{{1,30}})\$[^。；\n]{{0,30}}?单位为\s*({UNIT_ALT})",
        rf"\|\s*[^|\n]*\|\s*\$([^$]{{1,30}})\$\s*\|\s*({UNIT_ALT})\s*\|",
        rf"\|\s*\$([^$]{{1,30}})\$\s*\|\s*({UNIT_ALT})\s*\|",
    ]
    for i, raw in enumerate(text.splitlines(), 1):
        for p in pats:
            for sym, unit in re.findall(p, raw):
                seen[_flat(sym)].setdefault(unit, i)
    out = []
    for f, us in sorted(seen.items()):
        # 同量纲的不同量级（kW/MW）也算冲突：数值会差 1000 倍
        if len(us) > 1:
            where = "、".join(f"L{ln} 标 {u}" for u, ln in sorted(us.items(), key=lambda x: x[1]))
            out.append({
                "code": "symbol_two_units", "line": min(us.values()),
                "msg": f"符号「{f}」被标了 {len(us)} 种单位（{where}）——"
                       f"同一个量全文只能有一个单位，kW 与 MW 差 1000 倍",
            })
    return out


# 带上下标的符号。三处曾各写各的正则，各自漏一半，统一到这一个：
#   - 开头的 `\` 必须吃进来。不吃 → `\theta_t` 里又匹配出一个 `theta_t`，
#     同一处文字自己跟自己"两种记号"，误报成灾。
#   - 花括号必须配平地吃到 `}`。用 `[A-Za-z0-9,]+\}?` → `\sum_{t \in T}`
#     在空格处断成 `sum_{t`，与别处的 `sum_{t}` 又是一对假冲突。
#   - 下标里允许 `\`：`L_{net\_pv}` 的转义下划线不放进来会把符号截断。
SYM_RE = re.compile(
    r"\\?[A-Za-zα-ωΑ-Ω][A-Za-z0-9]*"
    r"(?:[_^](?:\{[^{}]*\}|[A-Za-z0-9]))*")
SUBBED_RE = re.compile(
    r"\\?[A-Za-zα-ωΑ-Ω][A-Za-z0-9]*"
    r"(?:[_^](?:\{[^{}]*\}|[A-Za-z0-9]))+")


def _core(sym: str) -> str:
    """符号的**语义核**：主符 + 语义下标，剥掉纯索引下标与幂次。

    为什么不能拿整个符号去正文里找：正文写「$P_{max}$ 为额定功率」，公式写
    `P_i^{max}`；正文写「SOC 为荷电状态」，公式写 `SOC_{i,t}`、`SOC_i^{min}`。
    要求逐字符相同，五个项目里判出 100 多条"未定义"，全是索引下标写不写的差别，
    噪声盖过信号。真正必须交代的是语义部分——`max`、`rated`、`net_pv` 这种词，
    `i`、`t`、`k` 这种纯索引换个写法不影响代理师读懂。
    """
    m = re.match(r"\\?([A-Za-zα-ωΑ-Ω][A-Za-z0-9]*)", sym)
    if not m:
        return _flat(sym)
    core = m.group(1)
    for grp in re.findall(r"[_^](?:\{([^{}]*)\}|([A-Za-z0-9]))", sym):
        for piece in re.split(r"[,\s]+", grp[0] or grp[1]):
            piece = re.sub(r"\\[A-Za-z]+|[{}()\\]", "", piece)
            # 语义下标是词（max/rated/net_pv），索引是单字母或数字
            if re.fullmatch(r"[A-Za-z][A-Za-z_]+", piece):
                core += piece.replace("_", "")
    return core


def _is_op(tok: str) -> bool:
    """`\\sum_{i}`、`\\max_t` 是算符不是量，不该要求它有定义、有单位。"""
    head = re.match(r"\\?([A-Za-z]+)", tok)
    if head and head.group(1) in _OPS:
        return True
    # `e^{-t/(RC)}` 里的 e 是自然常数，不是待定义的物理量
    return bool(re.fullmatch(r"e\^.*", tok))


def check_symbol_defined(text: str) -> list[dict]:
    """公式与正文行内公式中的符号，全文须有定义句或出现在符号表里。"""
    prose = "\n".join(ln for ln in text.splitlines()
                      if not FORMULA_RE.match(ln.strip()))
    flat_prose = _flat(prose)
    # 🔥 两侧必须用同一套归一化。公式侧按语义核比对（剥索引下标），正文侧若只做
    # `_flat`（保留索引），`$P_i^{op}$` 归一成 `Piop` 而公式侧的核是 `Pop`，
    # 子串匹配不上——正文明明写了定义句，闸照样报"符号未定义"。实测一次误报 5 条。
    prose_cores = {_core(tok) for tok in SUBBED_RE.findall(prose)}
    out, seen = [], set()
    for i, raw in enumerate(text.splitlines(), 1):
        m = FORMULA_RE.match(raw.strip())
        if not m:
            continue
        for tok in SUBBED_RE.findall(m.group(1)):
            f = _core(tok)
            if len(f) < 3 or f in seen or _is_op(tok):
                continue
            seen.add(f)
            # 正文里出现过即算已交代：核集合命中，或裸词直接出现在正文里（如 SOC）
            if f in prose_cores or f in flat_prose:
                continue
            out.append({
                "code": "symbol_undefined", "line": i,
                "msg": f"符号「{tok}」只出现在公式里，正文与表格中找不到它——"
                       f"代理师无从知道它是什么量",
            })
    return out


def _render_key(tok: str) -> str:
    t = "".join("\\" + _GREEK_NAME[ch] + " " if ch in _GREEK_NAME else ch for ch in tok)
    t = re.sub(r"([_^])\{([A-Za-z0-9])\}", r"\1\2", t)
    return re.sub(r"\s+", "", t)


def check_two_notations(text: str) -> list[dict]:
    """同一个量写了两种记号（上标 vs 下标 vs 逗号分隔）。"""
    forms = defaultdict(set)
    for raw in text.splitlines():
        fm = FORMULA_RE.match(raw.strip())
        # 行内公式同样要按符号切，不能整块当一个符号——`$\hat{\mu_x}$`
        # 整块进来会留下 `mu_x}` 这种带尾括号的假记号
        body = fm.group(1) if fm else " ".join(INLINE_RE.findall(raw))
        for tok in SUBBED_RE.findall(body):
            f = _flat(tok)
            if len(f) >= 3 and not _is_op(tok):
                forms[f].add(tok.strip())
    out = []
    for f, raws in sorted(forms.items()):
        # `\alpha_T` 与 `α_{T}` 渲染出来一模一样，不是两种记号——只是一个敲了 LaTeX 命令、一个敲了
        # Unicode 字符，单字符下标一个带花括号一个没带。按**渲染等价**归并后仍多于一种才算。
        if len({_render_key(x) for x in raws}) > 1:
            out.append({
                "code": "symbol_two_notations", "line": 0,
                "msg": f"同一个量出现两种记号：{'、'.join(sorted(raws))}——"
                       f"记号必须全文统一，否则代理师会当成两个不同的量",
            })
    return out


def check_two_definitions(text: str) -> list[dict]:
    """同一符号被两条行间公式各自定义为不同的右端表达式。"""
    lhs = defaultdict(list)
    for i, raw in enumerate(text.splitlines(), 1):
        m = FORMULA_RE.match(raw.strip())
        if not m:
            continue
        src = m.group(1)
        # 只看第一个等号，且左端须是单个符号（含上下标）
        parts = src.split("=", 1)
        if len(parts) != 2:
            continue
        left = parts[0].strip()
        if not re.fullmatch(r"\\?[A-Za-zα-ωΑ-Ω][A-Za-z0-9]*"
                            r"(?:[_^]\{?[^}\s]*\}?){0,2}(?:\([^)]*\))?", left):
            continue
        lhs[_flat(left)].append((i, left, parts[1].strip()))
    out = []
    for f, defs in lhs.items():
        rights = {re.sub(r"\s", "", d[2]) for d in defs}
        if len(defs) > 1 and len(rights) > 1:
            out.append({
                "code": "symbol_two_definitions", "line": defs[0][0],
                "lines": [i for i, _, _ in defs],
                "msg": f"符号「{defs[0][1]}」被 {len(defs)} 条公式各自定义（@LINES@），"
                       f"右端表达式互不相同——同一个量只能有一个定义式",
            })
    return out


def check_inline_orphans(text: str) -> list[dict]:
    """反方向：**只在正文行内出现过一次**、任何公式里都没有的带下标符号。

    `check_symbol_defined` 管「公式里有、正文没交代」；正文里把 $\\theta_i$ 写着写着换成
    $\\vartheta_i$ 是另一个方向——新记号从没进过公式，也只露面这一次，读者会当它是另一个量。
    限定「全文仅一次」是为了不误伤：正文里独立定义并反复使用的量不在此列。"""
    formula_cores: set[str] = set()
    for raw in text.splitlines():
        m = FORMULA_RE.match(raw.strip())
        if m:
            formula_cores |= {_core(t) for t in SUBBED_RE.findall(m.group(1))}
    count: dict[str, int] = {}
    first: dict[str, tuple[int, str]] = {}
    for i, raw in enumerate(text.splitlines(), 1):
        if FORMULA_RE.match(raw.strip()):
            continue
        for seg in re.findall(r"\$([^$]+)\$", raw):
            for tok in SUBBED_RE.findall(seg):
                c = _core(tok)
                if len(c) < 3 or _is_op(tok):
                    continue
                count[c] = count.get(c, 0) + 1
                first.setdefault(c, (i, tok))
    out = []
    for c, n in count.items():
        if n == 1 and c not in formula_cores:
            i, tok = first[c]
            out.append({"code": "symbol_inline_orphan", "line": i,
                        "msg": f"符号「{tok}」全文只在这一处行内出现、从未进过任何公式——"
                               "是不是把某个已定义的量中途换了记号？同一个量全文只用一种写法"})
    return out


def check(text: str, verbose=False) -> list[dict]:
    units = collect_units(text)
    return (check_dimensions(text, units, verbose)
            + check_addsub(text, units)
            + check_unit_conflict(text)
            + check_symbol_defined(text)
            + check_two_notations(text)
            + check_two_definitions(text))


def _print_orphans(orphans: list[dict], where) -> None:
    if not orphans:
        return
    print(f"   ℹ️  {len(orphans)} 个符号全文只在行内出现一次、从未进过公式（不阻断，核一下是不是中途换了记号）：")
    for o in orphans[:8]:
        print(f"      {where(o['line'])}{o['msg'][:34]}")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="公式与变量健全性闸")
    ap.add_argument("drafts", nargs="*")
    ap.add_argument("--verbose", action="store_true", help="打印抽到的符号单位表")
    a = ap.parse_args(argv)

    paths = [Path(p) for p in a.drafts] or sorted(
        p for p in (DATA_ROOT / "草稿").glob("[0-9][0-9]_*.md")
        if not p.name.startswith("00_"))
    if not paths:
        print("❌ 找不到草稿")
        return 1
    # 判据要跨章节看（符号在 05 定义、06 使用），所以必须拼起来查；但报出来的
    # 行号若是拼接后的全局行号，人拿着定位不到任何一个文件。留一张行号地图。
    chunks, lineno_map, cur = [], {}, 0
    for p in paths:
        body = p.read_text(encoding="utf-8")
        n = len(body.splitlines())
        for k in range(1, n + 1):
            lineno_map[cur + k] = (p.name, k)
        cur += n + 1
        chunks.append(body)
    text = "\n".join(chunks)

    def where(ln: int) -> str:
        if not ln:
            return ""
        f, k = lineno_map.get(ln, ("?", ln))
        return f"{f}:{k}: "

    if a.verbose:
        u = collect_units(text)
        print(f"抽到符号单位 {len(u)} 项：")
        for k, v in sorted(u.items()):
            print(f"    {k:<16} {v}")
        print()

    # 提示项，不阻断：回放 32 份认可稿命中 11 处，多数是只用一次的阈值这类合法写法，
    # 当硬闸会把认可稿判红；但「中途换记号」只有这条线索能露头，所以打出来请人看一眼。
    orphans = [o for o in check_inline_orphans(text) if "\\sim" not in o["msg"]]
    errs = check(text, a.verbose)
    if errs:
        print(f"❌ 公式健全性闸未通过（{len(errs)} 项）：")
        for e in errs:
            msg = e["msg"]
            if "@LINES@" in msg:
                msg = msg.replace("@LINES@", "、".join(
                    where(x).rstrip(": ") for x in e.get("lines", [])))
            print(f"  [{e['code']}] {where(e['line'])}{msg}")
        _print_orphans(orphans, where)
        return 1
    print("✅ 公式健全性闸通过：量纲可乘可加、符号均有定义、记号统一、无一符两定义")
    _print_orphans(orphans, where)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
