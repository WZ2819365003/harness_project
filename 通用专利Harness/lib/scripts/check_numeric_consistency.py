#!/usr/bin/env python3
"""★ 数值复算闸：正文里的数字，按正文里的公式算得出来吗。

**为什么有这道闸**：交付的第一份真实交底书里，同一张表 6 行有 3 行的备用裕度与公式对不上
（为了让某时段落进目标档位而倒推数字）；煤机度电成本公式少除 1000、气机热耗高了 40 倍。
写后闸只验"有没有公式、有没有参数范围"，从不验"这个数算不算得出来"——而代理师或技术
负责人拿计算器按一下就会发现，材料的可信度当场归零。这是外部审计（GPT）复算出来的，
不是我自己发现的。

**做法**：声明式数值台账。`config/数值台账.json` 登记关键量的定义式、常量与样本，
脚本重算并与正文/表格里出现的数字比对。**不做通用的"公式↔表格自动对齐"**——那是
AI-complete 的；能可靠做到的是"你声明了什么，我就替你算什么"。

台账格式：
{
  "常量": {"C_avail": 9450, "T_in": 620, "R0": 0.12, "alpha": 12},
  "校验项": [
    {"名称": "备用裕度", "表达式": "(C_avail + T_in - NL) / NL", "容差": 0.005,
     "样本": [{"入": {"NL": 5480}, "值": 0.838, "出处": "6.2 接口层中间量表 03:00"}]},
    {"名称": "煤机度电成本", "表达式": "P_coal * b / 1000", "容差": 5, "单位": "元/兆瓦时",
     "样本": [{"入": {"P_coal": 865, "b": 298}, "值": 257.8, "区间": [210, 400]}]}
  ]
}

单元格锚定（强烈建议，落在表格里的值都应带）：
  样本加 "位置": {"表": "逐档传播系数表", "行": "G7→G8", "列": "传播系数"}；
  常量另起 "常量位置": {"cap_G5": {"表": "基准期边际成本", "行": "G5", "列": "容量上限"}}。
  三个键都是子串匹配（表名 / 该行首格 / 表头），须恰好命中一格；带了位置就读那一格来比，
  不再满足于「这个数在全文某处出现过」。

用法：python3 lib/scripts/check_numeric_consistency.py [--draft 草稿/*.md]
"""
from __future__ import annotations

import argparse
import ast
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import load_config  # noqa: E402

LEDGER_NAME = "数值台账.json"

# 安全求值：只允许算术与白名单函数，不碰属性、下标、调用任意对象
_ALLOWED_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name, ast.Load,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod, ast.FloorDiv,
    ast.USub, ast.UAdd, ast.Call, ast.Compare, ast.Lt, ast.Gt, ast.LtE, ast.GtE,
    # 逻辑与相等比较：算例模型的「自检」断言要写 `a < b and c >= d`、`not x == 0`，
    # 没有它们就只能把一条断言拆成好几条。属性、下标、推导式等其它语法仍然禁止。
    ast.BoolOp, ast.And, ast.Or, ast.Not, ast.Eq, ast.NotEq,
)
def _round_half_up(x: float, nd: int = 0) -> float:
    """就近取整，恰为半档时一律进位。

    不用 Python 内建的 round——它是银行家舍入（round(0.5) == 0），
    而专利里写 round 指的是工程口径的四舍五入。量化、离散档位、分辨率取整
    这类方案的实施例几乎必然踩到半档值，两种口径会给出不同数字。"""
    m = 10 ** nd
    return math.copysign(math.floor(abs(x) * m + 0.5) / m, x)


_FUNCS = {
    "exp": math.exp, "log": math.log, "sqrt": math.sqrt, "abs": abs,
    "min": min, "max": max, "sin": math.sin, "cos": math.cos, "pow": pow,
    # 取整族：离散档位、下发分辨率、量化残差类实施例的必需品
    "round": _round_half_up, "floor": math.floor, "ceil": math.ceil,
    # 误差函数族：凡是把「置信水平 ↔ 误告警率 / 达成概率」写成数的实施例都要用到
    # 标准正态分布函数。没有它就只能在台账里塞一串 Abramowitz-Stegun 多项式近似，
    # 那串东西本身没人复核得动，等于把该复算的数变成不可复算的数。
    "erf": math.erf, "erfc": math.erfc,
    # Φ(x) 与其补，直接按名字给出——比让每份台账各写一遍 0.5*(1+erf(x/sqrt(2))) 可靠
    "Phi": lambda x: 0.5 * (1.0 + math.erf(x / math.sqrt(2.0))),
    "Phic": lambda x: 0.5 * math.erfc(x / math.sqrt(2.0)),
    # 三角反函数与角度换算：几何类实施例（入射角、方位、投影）离不开，
    # 缺了就只能把角度当"声明值"塞进去，复算链在这一步断掉
    "tan": math.tan, "asin": math.asin, "acos": math.acos, "atan": math.atan, "atan2": math.atan2,
    "radians": math.radians, "degrees": math.degrees,
}

# 数学常量：装置与结构类专利的台账几乎每条都要算圆周长、圆面积、圆管容积，
# 没有 pi 就只能在表达式里写死 3.1416，复算闸校的就成了「我抄得准不准」而不是
# 「公式对不对」，且精度损失会把本来一致的数顶出容差。
_CONSTS = {"pi": math.pi, "e": math.e}


def safe_eval(expr: str, env: dict) -> float:
    tree = ast.parse(expr, mode="eval")
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise ValueError(f"表达式含不允许的语法: {type(node).__name__}")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCS:
                raise ValueError(f"只允许调用白名单函数 {sorted(_FUNCS)}")
    return float(eval(compile(tree, "<ledger>", "eval"), {"__builtins__": {}},
                      {**_FUNCS, **_CONSTS, **env}))


def ledger_path() -> Path:
    return load_config.CONFIG_DIR / LEDGER_NAME


def check(ledger: dict, draft_text: str = "", warns: list[str] | None = None) -> list[str]:
    """warns 不为 None 时，引擎生成的台账（顶层带 `_生成`）里「登记值没在草稿出现」只记警告：
    引擎会把每个中间量都登记进来，正文不必逐个都写；手工台账仍按原判据硬拦。"""
    errs: list[str] = []
    consts = ledger.get("常量") or {}
    generated = bool(ledger.get("_生成"))

    for item in ledger.get("校验项") or []:
        name = item.get("名称", "?")
        expr = item.get("表达式")
        tol = float(item.get("容差", 0.005))
        unit = item.get("单位", "")
        if not expr:
            errs.append(f"{name}: 台账缺「表达式」")
            continue

        for i, s in enumerate(item.get("样本") or [], 1):
            env = {**consts, **(s.get("入") or {})}
            where = s.get("出处") or f"第{i}个样本"
            try:
                got = safe_eval(expr, env)
            except Exception as e:            # 表达式写错也要报出来，不能静默跳过
                errs.append(f"{name}[{where}]: 表达式无法求值——{e}")
                continue

            claimed = s.get("值")
            if claimed is not None:
                if abs(got - float(claimed)) > tol:
                    errs.append(
                        f"{name}[{where}]: 正文写 {claimed}{unit}，按公式复算为 "
                        f"{got:.4g}{unit}（容差 {tol}）——数字与公式对不上"
                    )
                elif draft_text and not _appears(draft_text, claimed, s.get("显示")):
                    msg = (f"{name}[{where}]: 台账登记的 {s.get('显示') or claimed} 在草稿里找不到"
                           f"——台账与正文已脱节")
                    if generated and warns is not None:
                        warns.append(msg)
                    else:
                        errs.append(msg)

            rng = s.get("区间")
            if rng and not (float(rng[0]) <= got <= float(rng[1])):
                errs.append(
                    f"{name}[{where}]: 复算值 {got:.4g}{unit} 落在正文声称区间 "
                    f"{rng[0]}~{rng[1]}{unit} 之外——量纲或系数有误"
                )
    return errs


# ---------- 单元格锚定 ----------
# 「台账值在全文某处出现过」挡不住只改表不改正文：正文里那句「传播系数 0.2721」还在，
# 表格里改成 0.1721 照样子串命中——而当年外部审计抓到的恰恰是「同一张表 6 行有 3 行对不上」。
# 样本与常量可带 `位置: {表, 行, 列}`（均为子串匹配：表名、该行首格、表头），
# 带了就读**那一格**来比；没带的仍走子串，但闸会如实报出有多少个值没锚定。
_TABLE_MARK_RE = re.compile(r"^\[TABLE\s*[:：]\s*([^\]]+)\]\s*$")
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def parse_tables(text: str) -> list[dict]:
    out, lines, i = [], text.splitlines(), 0
    while i < len(lines):
        m = _TABLE_MARK_RE.match(lines[i].strip())
        if not m:
            i += 1
            continue
        j = i + 1
        while j < len(lines) and not lines[j].strip():
            j += 1
        rows = []
        while j < len(lines) and lines[j].strip().startswith("|"):
            cells = [c.strip() for c in lines[j].strip().strip("|").split("|")]
            if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                rows.append(cells)
            j += 1
        if rows:
            out.append({"名": m.group(1).strip(), "表头": rows[0], "行": rows[1:], "行号": i + 1})
        i = j
    return out


def _cell_number(cell: str):
    """从单元格文字里取第一个数字。取不到返回 None。"""
    m = _NUM_RE.search(cell.replace(",", ""))
    return float(m.group(0)) if m else None


def cell_value(tables: list[dict], loc: dict):
    """按位置取单元格。返回 (数值|None, 说明)。"""
    hit = [t for t in tables if loc.get("表", "") in t["名"]]
    if len(hit) != 1:
        return None, f"表名含「{loc.get('表')}」的表有 {len(hit)} 张（须恰好 1 张）"
    t = hit[0]
    cols = [k for k, h in enumerate(t["表头"]) if loc.get("列", "") in h]
    rows = [r for r in t["行"] if r and loc.get("行", "") in r[0]]
    if len(cols) != 1 or len(rows) != 1:
        return None, f"「{t['名']}」里列「{loc.get('列')}」匹配 {len(cols)} 个、行「{loc.get('行')}」匹配 {len(rows)} 个"
    cell = rows[0][cols[0]] if cols[0] < len(rows[0]) else ""
    num = _cell_number(cell)
    if num is None:
        return None, f"「{t['名']}」{loc.get('行')}·{loc.get('列')} 这一格（{cell!r}）读不出数字"
    return num, f"「{t['名']}」{loc.get('行')}·{loc.get('列')}"


# ---------- 锚定建议器 ----------
# 历史台账（32 个项目）一个位置都没带，手填又太繁琐——脚本替人在正文表格里找。
# 只找**未锚定**的样本/常量：与全部表格的全部数据格（表头行不算）按容差比数值，
# 恰好一格命中才敢建议；多格命中不猜，列进「歧义」交人挑；一格都没有，说明这个
# 值只活在正文叙述里，不算问题。
_FORMULA_MARK_RE = re.compile(r"\$[^$]*\$")
_UNIT_PAREN_RE = re.compile(r"[（(][^）()（）]*[）)]")


def _strip_col_key(header: str) -> str:
    """列头 -> 去掉行内公式 $…$ 与括号单位后的纯文字，用作更短的列匹配串。"""
    s = _FORMULA_MARK_RE.sub("", header)
    s = _UNIT_PAREN_RE.sub("", s)
    return s.strip()


def _find_cell_candidates(tables: list[dict], value: float, tol: float) -> list[dict]:
    """在全部表格的数据格里找数值上与 value 相等（容差内）的格子。"""
    hits = []
    for t in tables:
        headers = t["表头"]
        for row in t["行"]:
            if not row:
                continue
            row0 = row[0]
            for ci, cell in enumerate(row):
                if ci >= len(headers):
                    continue
                num = _cell_number(cell)
                if num is None:
                    continue
                if abs(num - value) <= tol:
                    hits.append({"表": t["名"], "行": row0, "列": headers[ci]})
    return hits


def _dedupe_locs(locs: list[dict]) -> list[dict]:
    seen, out = set(), []
    for loc in locs:
        key = (loc["表"], loc["行"], loc["列"])
        if key not in seen:
            seen.add(key)
            out.append(loc)
    return out


def _build_location(tables: list[dict], hit: dict, value: float, tol: float):
    """把命中的整格信息收窄成可回读验证的位置：列优先用去掉公式/单位后的短文字，
    验证不过就退回表头全文；两者都不过就放弃（不建议）。"""
    col_candidates = [_strip_col_key(hit["列"]) or hit["列"], hit["列"]]
    for col_key in col_candidates:
        loc = {"表": hit["表"], "行": hit["行"], "列": col_key}
        got, _ = cell_value(tables, loc)
        if got is not None and abs(got - value) <= max(tol, 1e-9):
            return loc
    return None


def _name_supports(hit: dict, hint_text: str) -> bool:
    """候选格与样本/常量的名称、出处在语义上沾不沾边（最粗的一层：共同的字词）。"""
    row = (hit.get("行") or "").strip()
    if row and row in hint_text:
        return True
    # 行首格是「G7→G8」「甲（13:00）」这类复合键时，按其中的字母数字段比（名称 kappa_G7 对得上 G7）
    if any(tok in hint_text for tok in re.findall(r"[A-Za-z]+\d+|[A-Za-z]{2,}|\d{2,}", row)):
        return True
    words = re.sub(r"\$[^$]*\$|[（(][^）)]*[）)]", "", f"{hit.get('列') or ''}{hit.get('表') or ''}")
    grams = {words[i:i + 2] for i in range(len(words) - 1) if re.fullmatch(r"[\u4e00-\u9fff]{2}", words[i:i + 2])}
    return any(g in hint_text for g in grams - {"的表", "表的"})


def suggest_anchors(ledger: dict, draft_text: str) -> dict:
    """对未锚定的样本值与常量，在草稿表格里找数值相等的单元格，生成可写回的位置建议。

    返回 {"建议": [...], "歧义": [...], "不在表中": [...]}；每条建议/歧义/不在表中都带
    "类型"（"样本" 或 "常量"）与定位信息（样本另带 "校验项索引"/"样本索引"，供精确写回，
    不依赖「名称」是否唯一）。
    """
    tables = parse_tables(draft_text)
    result = {"建议": [], "歧义": [], "待确认": [], "不在表中": []}

    def resolve(entry: dict, value: float, tol: float, hint_text: str):
        hits = _dedupe_locs(_find_cell_candidates(tables, value, tol))
        if not hits:
            result["不在表中"].append({**entry, "值": value})
            return
        basis = "唯一命中"
        chosen = hits
        if len(hits) > 1:
            filtered = _dedupe_locs([h for h in hits if h["行"] and h["行"] in hint_text])
            if len(filtered) == 1:
                chosen, basis = filtered, "按名称消歧"
            else:
                result["歧义"].append({**entry, "值": value, "候选": hits})
                return
        # 纯数值的唯一命中不等于选对了格：实测回归截距 0.16 唯一撞上了另一台机组「次日策略加成」
        # 列的 0.16。锚错比不锚更糟——真值照旧没人守，无关的那一格日后一改还会误报。
        # 所以唯一命中还要**名称对得上**（行首格出现在名称/出处里，或表头/表名与名称有共同的词），
        # 对不上的不自动写回，列给人确认。
        if basis == "唯一命中" and not _name_supports(chosen[0], hint_text):
            result["待确认"].append({**entry, "值": value, "候选": chosen})
            return
        loc = _build_location(tables, chosen[0], value, tol)
        if loc is None:
            result["歧义"].append({**entry, "值": value, "候选": chosen, "备注": "位置字符串无法唯一定位（回读校验未过）"})
            return
        result["建议"].append({**entry, "值": value, "位置": loc, "依据": basis})

    consts = ledger.get("常量") or {}
    anchored_consts = ledger.get("常量位置") or {}
    for cname, cval in consts.items():
        if cname in anchored_consts:
            continue
        # 与 check_anchored 里常量的复核容差保持一致（绝对 1e-9）——搜索用的容差
        # 若比写回后真正把关的容差更松，建议出来的格子写回也未必能通过复核。
        resolve({"类型": "常量", "名称": cname}, float(cval), 1e-9, str(cname))

    for vi, item in enumerate(ledger.get("校验项") or []):
        name = item.get("名称", "?")
        tol = float(item.get("容差", 0.005))
        for si, s in enumerate(item.get("样本") or []):
            if s.get("位置") or s.get("值") is None:
                continue
            hint = f"{name} {s.get('出处') or ''}"
            resolve({"类型": "样本", "名称": name, "校验项索引": vi, "样本索引": si},
                     float(s["值"]), tol, hint)

    for bucket in ("建议", "歧义", "待确认", "不在表中"):
        result[bucket].sort(key=lambda e: (e.get("名称") or "", e.get("样本索引") or 0))
    return result


def check_anchored(ledger: dict, draft_text: str) -> tuple[list[str], int, int]:
    """返回 (错误, 已锚定个数, 未锚定个数)。"""
    errs: list[str] = []
    tables = parse_tables(draft_text)
    anchored = loose = 0
    jobs = []
    for name, loc in (ledger.get("常量位置") or {}).items():
        if name in (ledger.get("常量") or {}):
            jobs.append((f"常量 {name}", loc, float(ledger["常量"][name]), 1e-9))
    loose += sum(1 for k in (ledger.get("常量") or {}) if k not in (ledger.get("常量位置") or {}))
    for item in ledger.get("校验项") or []:
        tol = float(item.get("容差", 0.005))
        for s in item.get("样本") or []:
            if s.get("值") is None:
                continue
            if s.get("位置"):
                jobs.append((item.get("名称", "?"), s["位置"], float(s["值"]), tol))
            else:
                loose += 1
    # 引擎生成的台账锚定的是事实表里的每一张表；正文没用到的表（例如只作数据字典的参数表）
    # 不是「表里的数被改了」，而是「这张表没进正文」——按表归并成一条提示，不逐格报错。
    generated = bool(ledger.get("_生成"))
    names_in_draft = {t["名"] for t in tables}
    unused: dict[str, int] = {}
    for name, loc, want, tol in jobs:
        tname = str(loc.get("表", ""))
        if generated and tname and not any(tname in n for n in names_in_draft):
            unused[tname] = unused.get(tname, 0) + 1
            loose += 1
            continue
        anchored += 1
        got, where = cell_value(tables, loc)
        if got is None:
            errs.append(f"{name}: 位置解析失败——{where}")
        elif abs(got - want) > max(tol, 1e-9):
            errs.append(f"{name}: {where} 写的是 {got:g}，台账登记（且按公式复算）为 {want:g}——表格里的数被改过或抄错了")
    if unused:
        UNUSED_TABLES.clear(); UNUSED_TABLES.update(unused)
    return errs, anchored, loose


UNUSED_TABLES: dict[str, int] = {}


def _appears(text: str, value, shown: str | None = None) -> bool:
    """台账登记的数值是否真的出现在草稿里（防台账与正文各说各话）。
    shown 为引擎登记的显示串（如 10.8%、0.7500、+2.17）——有就先按显示串精确子串匹配。"""
    if shown and str(shown) in text:
        return True
    v = float(value)
    for cand in {f"{v:g}", f"{v:.1f}", f"{v:.2f}", f"{v:.3f}"}:
        if re.search(rf"(?<![\d.]){re.escape(cand)}(?![\d])", text):
            return True
    return False


def _fmt_loc(loc: dict) -> str:
    return f"{loc.get('表')}·{loc.get('行')}·{loc.get('列')}"


def _print_suggestions(sugg: dict, anchored: int) -> None:
    建议, 歧义, 不在表中 = sugg["建议"], sugg["歧义"], sugg["不在表中"]
    if 建议:
        print("建议（可用 --write 写回台账）：")
        for e in 建议:
            依据 = f"（{e['依据']}）" if e.get("依据") == "按名称消歧" else ""
            print(f"  {e['名称']} → {_fmt_loc(e['位置'])} = {e['值']:g}{依据}")
    if 歧义:
        print("歧义（不猜，需人工挑选后手填 位置/常量位置）：")
        for e in 歧义:
            print(f"  {e['名称']} = {e['值']:g} 有 {len(e['候选'])} 个候选：")
            for c in e["候选"]:
                print(f"    - {_fmt_loc(c)}")
    if sugg.get("待确认"):
        print("待确认（数值只撞上一格，但名称与那一格对不上号——多半是巧合，不自动写回；确属该格再手填）：")
        for e in sugg["待确认"]:
            print(f"  {e['名称']} = {e['值']:g} ？→ {_fmt_loc(e['候选'][0])}")
    if 不在表中:
        print("不在表中（多半只在正文叙述里，不算问题）：")
        for e in 不在表中:
            print(f"  {e['名称']} = {e['值']:g}")
    print(f"\n汇总：已锚定 {anchored} 个，新建议 {len(建议)} 个，"
          f"歧义 {len(歧义)} 个，待确认 {len(sugg.get('待确认') or [])} 个，不在表中 {len(不在表中)} 个。")


def _write_suggestions(p: Path, ledger: dict, sugg: dict, text: str) -> int:
    建议 = sugg["建议"]
    if not 建议:
        print("没有无歧义的建议可写回。")
        return 0

    import copy
    import datetime

    original_raw = p.read_text(encoding="utf-8")
    backup = p.with_name(f"{p.name}.bak_{datetime.datetime.now():%Y%m%d%H%M%S}")
    backup.write_text(original_raw, encoding="utf-8")

    new_ledger = copy.deepcopy(ledger)
    for e in 建议:
        if e["类型"] == "常量":
            new_ledger.setdefault("常量位置", {})[e["名称"]] = e["位置"]
        else:
            new_ledger["校验项"][e["校验项索引"]]["样本"][e["样本索引"]]["位置"] = e["位置"]

    p.write_text(json.dumps(new_ledger, ensure_ascii=False, indent=1), encoding="utf-8")

    errs, new_anchored, _ = check_anchored(new_ledger, text)
    if errs:
        p.write_text(original_raw, encoding="utf-8")     # 回滚
        print(f"❌ 写回后复核未通过（{len(errs)} 项），已回滚，原台账未改动（备份留在 {backup.name}）：")
        for e in errs:
            print(f"  - {e}")
        return 1

    print(f"✅ 已写回 {len(建议)} 条建议并通过复核（已锚定 {new_anchored} 个）。备份：{backup.name}")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="数值复算闸")
    ap.add_argument("--ledger", default=None)
    ap.add_argument("--draft", nargs="*", default=None)
    ap.add_argument("--suggest-anchors", action="store_true", help="替未锚定的样本/常量找单元格位置")
    ap.add_argument("--write", action="store_true", help="配合 --suggest-anchors：把无歧义的建议写回台账")
    a = ap.parse_args(argv)

    p = Path(a.ledger) if a.ledger else ledger_path()
    if not p.exists():
        print(f"⚠️  没有数值台账（{p}）——跳过复算。")
        print("   算法类交底书建议登记：正文里每一个由公式算出来的关键数字。")
        return 0

    drafts = ([Path(x) for x in a.draft] if a.draft else
              sorted((load_config.DATA_ROOT / "草稿").glob("0[1-7]_*.md")))
    text = "\n".join(d.read_text(encoding="utf-8") for d in drafts if d.exists())

    ledger = json.loads(p.read_text(encoding="utf-8"))

    if a.suggest_anchors:
        sugg = suggest_anchors(ledger, text)
        _, anchored, _ = check_anchored(ledger, text)
        _print_suggestions(sugg, anchored)
        if a.write:
            return _write_suggestions(p, ledger, sugg, text)
        return 0

    warns_gen: list[str] = []
    errs = check(ledger, text, warns_gen)
    a_errs, anchored, loose = check_anchored(ledger, text)
    errs += a_errs
    if errs:
        print(f"❌ 数值复算闸未通过（{len(errs)} 项）：")
        for e in errs:
            print(f"  - {e}")
        print("\n数字与公式对不上，代理师按一下计算器就会发现——改数字或改公式，别放着。")
        return 1

    n = sum(len(i.get("样本") or []) for i in json.loads(p.read_text(encoding="utf-8")).get("校验项") or [])
    print(f"✅ 数值复算闸通过：{n} 个样本按正文公式复算一致")
    if warns_gen:
        print(f"   ℹ️  引擎台账有 {len(warns_gen)} 个登记量未在正文出现（中间量不必逐个写出，仅提示）")
    if UNUSED_TABLES:
        print(f"   ℹ️  事实表中有 {len(UNUSED_TABLES)} 张表未进入正文（其锚点未核）："
              + "、".join(f"「{k}」" for k in UNUSED_TABLES) + "——确认是否应在第 6 章引用")
    if loose:
        # 不拦（历史台账都没有位置字段），但不许把「全文出现过」说成「表里的数是对的」
        print(f"   ℹ️  已锚定到单元格 {anchored} 个，未锚定 {loose} 个——未锚定的值只验了「全文某处出现过」，"
              "只改表不改正文看不出来。落在表格里的值请补 `位置: {表, 行, 列}`（常量用 `常量位置`）。"
              "可跑 `--suggest-anchors` 让脚本替你找位置。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
