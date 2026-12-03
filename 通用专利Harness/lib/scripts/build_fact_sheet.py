#!/usr/bin/env python3
"""由 `config/算例结果.json` 生成实施例数据事实表与数值台账（含单元格锚定）。

**为什么有这一步**：实施例的数字若由写作子代理各自抄写、台账再由人手工登记，
三份东西（引擎算出来的、正文写的、台账登记的）迟早各说各话。本脚本让事实表与台账
都从同一份引擎产物派生：
  1. `config/实施例数据事实表.md` —— 写作子代理的唯一数据源：每张表 `[TABLE: 表名]`
     + markdown 表 + 单位说明；末尾是全部量的数据字典（正文数字一律写 `{{键}}`）。
  2. `config/数值台账.json` —— 数值复算闸台账（沿用 check_numeric_consistency 的 schema）：
     派生量 → 校验项（带单元格锚定 位置）；常量 → 常量（带 常量位置）。
     写盘前用 `check_numeric_consistency.check` 与 `check_anchored` 对「台账 × 事实表」自验，
     不通过则两份都不落盘。
  3. 版式：`布局=自动` 时「数据行 ≤ 2 且数据列（不含行键列）≥ 8」转置；`分组` 按组拆表（表名取 `分组表名`）。
     写完对事实表跑 `table_layout.estimate_md_tables()`，表头放不下的打印整改建议。

用法：
    python3 lib/scripts/build_fact_sheet.py [--result 路径] [--model 路径]
                                            [--out-md 路径] [--out-ledger 路径] [--dry-run]
退出码：0 成功（或本项目未启用算例模型）；1 输入缺失/自验失败（不落盘）；
        2 已落盘，但有表头预计折行（按建议改 算例模型 的 布局/分组 或压表头后重跑）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_numeric_consistency as cnc  # noqa: E402
import load_config  # noqa: E402
from table_layout import estimate_md_tables  # noqa: E402

RESULT_NAME = "算例结果.json"
MODEL_NAME = "算例模型.json"
FACT_NAME = "实施例数据事实表.md"
LEDGER_NAME = cnc.LEDGER_NAME

TRANSPOSE_MAX_ROWS = 2
TRANSPOSE_MIN_COLS = 8
TRANSPOSED_FIRST_HEADER = "量"


class BuildError(RuntimeError):
    """输入不合法：报出缺什么、去哪补。"""


# ─── 取值与格式 ──────────────────────────────────────────────────────────────
def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _plain(v) -> str:
    if v is None:
        return "—"
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() and abs(v) < 1e15 else f"{v:.6g}"
    return str(v)


def _fmt(v, spec: str | None) -> str:
    if spec and _is_num(v):
        try:
            return format(v, spec)
        except (ValueError, TypeError):
            pass
    return _plain(v)


def _cell_text(s: str) -> str:
    """单元格文字：竖线转义、换行压成空格。"""
    return str(s).replace("\n", " ").replace("|", "\\|").strip()


def _qty_display(q: dict) -> str:
    if q.get("显示") not in (None, ""):
        return str(q["显示"])
    return _fmt(q.get("值"), q.get("格式"))


# ─── 表格展开：分组 + 布局 ────────────────────────────────────────────────────
def _model_table_decls(model: dict | None) -> dict:
    out = {}
    for t in (model or {}).get("表格") or []:
        if isinstance(t, dict) and t.get("名"):
            out[t["名"]] = t
    return out


def _resolve_layout(intent: str, n_rows: int, n_cols: int) -> str:
    """n_cols = 数据列数（不含行键列），与 example_engine.table() 的口径一致。"""
    intent = (intent or "自动").strip()
    if intent in ("横排", "转置"):
        return intent
    if intent != "自动":
        raise BuildError(f"表格 布局 只能是 自动/横排/转置，收到「{intent}」——改 config/{MODEL_NAME} 的 表格.布局")
    return "转置" if (n_rows <= TRANSPOSE_MAX_ROWS and n_cols >= TRANSPOSE_MIN_COLS) else "横排"


def expand_tables(result: dict, model: dict | None = None) -> list[dict]:
    """把 算例结果.表 展开成待渲染的表：[{名, 行键, 列, 行, 布局, 单元格键}]。

    分组/布局取值优先级：算例模型里对同名表的声明 > 结果里的 布局声明 > 结果里的 布局 > 默认「自动」。
    （引擎已按整表把「自动」落成横排/转置，并在 布局声明 里留下原意；分组拆表后须按子表重新判定。）
    """
    decls = _model_table_decls(model)
    out: list[dict] = []
    for name, t in (result.get("表") or {}).items():
        if not isinstance(t, dict):
            raise BuildError(f"算例结果.表「{name}」不是对象——重跑 example_engine.py --run")
        decl = decls.get(name, {})
        row_key = t.get("行键")
        cols = t.get("列") or []
        rows = t.get("行") or []
        if not row_key:
            raise BuildError(f"表「{name}」缺 行键——在 算例模型.表格 或引擎 E.table(row_key=…) 里给出")
        if not cols:
            raise BuildError(f"表「{name}」没有列——在 算例模型.表格.列 里声明，或检查引擎 E.table() 的 rows")
        for c in cols:
            if not c.get("键"):
                raise BuildError(f"表「{name}」有列缺 键：{c}")
        intent = decl.get("布局") or t.get("布局声明") or t.get("布局") or "自动"
        groups = decl.get("分组") if decl.get("分组") is not None else t.get("分组")
        gnames = decl.get("分组表名") if decl.get("分组表名") is not None else t.get("分组表名")
        cellkeys = t.get("单元格键") or {}

        if groups:
            if not gnames or len(gnames) != len(groups):
                raise BuildError(f"表「{name}」的 分组 有 {len(groups)} 组，分组表名 却有 "
                                 f"{len(gnames or [])} 个——两者须等长（改 config/{MODEL_NAME}）")
            by_key = {c["键"]: c for c in cols}
            parts = []
            for g, gname in zip(groups, gnames):
                miss = [k for k in g if k not in by_key]
                if miss:
                    raise BuildError(f"表「{name}」分组「{gname}」引用了不存在的列键 {miss}"
                                     f"（现有列键：{list(by_key)}）")
                parts.append((gname, [by_key[k] for k in g]))
        else:
            parts = [(name, cols)]

        for pname, pcols in parts:
            layout = _resolve_layout(intent, len(rows), len(pcols))
            out.append({"名": pname, "源表": name, "行键": row_key, "列": pcols, "行": rows,
                        "布局": layout, "单元格键": cellkeys,
                        "行键列": decl.get("行键列", t.get("行键列", True)) is not False})
    names = [t["名"] for t in out]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise BuildError(f"展开后表名重复：{dup}——改 分组表名 或表名，事实表里表名必须唯一")
    return out


# ─── 渲染 ────────────────────────────────────────────────────────────────────
def _col_cell(row: dict, col: dict, qty: dict, cellkeys: dict, row_label: str, rk_name: str):
    """返回 (单元格文字, 对应量键或 None)。"""
    qkey = cellkeys.get(f"{row.get(rk_name)}/{col['键']}") or cellkeys.get(f"{row_label}/{col['键']}")
    v = row.get(col["键"])
    spec = col.get("格式")
    if spec:
        text = _fmt(v, spec)
    elif qkey and qkey in qty:
        text = _qty_display(qty[qkey])
    else:
        text = _plain(v)
    return text, (qkey if qkey in qty else None)


def render_table(t: dict, qty: dict) -> tuple[list[str], list[list[str]], list[dict]]:
    """返回 (表头, 数据行, 单元格锚点[{量键, 行, 列, 行来源, 列来源}])。

    行来源/列来源 = "标签"（行首格、行键值，原样匹配优先）或 "标题"（列标题，去公式与单位优先）。
    """
    cols, rows, rk = t["列"], t["行"], t["行键"]
    labels = [_plain(r.get(rk)) for r in rows]
    anchors: list[dict] = []
    if t["布局"] == "转置":
        header = [TRANSPOSED_FIRST_HEADER] + [_cell_text(x) for x in labels]
        body = []
        for c in cols:
            line = [_cell_text(c.get("标题") or c["键"])]
            for r, lab in zip(rows, labels):
                text, qk = _col_cell(r, c, qty, t["单元格键"], lab, rk)
                line.append(_cell_text(text))
                if qk:
                    anchors.append({"量键": qk, "行": line[0], "列": _cell_text(lab),
                                    "行来源": "标题", "列来源": "标签"})
            body.append(line)
    else:
        # 行键列的三种来源：①声明列里就有行键那一列 → 用它当首列（标题取声明，不再另加一列，
        # 否则表头会出现「指标 | 指标」这种重复列）；②声明 行键列=false → 不加首列（行由各数据列自身区分）；
        # ③其余 → 以行键名为表头另加首列。
        own = next((c for c in cols if c["键"] == rk), None)
        data_cols = [c for c in cols if c is not own]
        if own is not None:
            header = [_cell_text(own.get("标题") or own["键"])]
        elif t.get("行键列", True):
            header = [_cell_text(rk)]
        else:
            header = []
        header += [_cell_text(c.get("标题") or c["键"]) for c in data_cols]
        body = []
        lead = 1 if header and (own is not None or t.get("行键列", True)) else 0
        for r, lab in zip(rows, labels):
            line = [_cell_text(lab)] if lead else []
            for c, h in zip(data_cols, header[lead:]):
                text, qk = _col_cell(r, c, qty, t["单元格键"], lab, rk)
                line.append(_cell_text(text))
                if qk:
                    anchors.append({"量键": qk, "行": line[0], "列": h,
                                    "行来源": "标签" if lead else "标题", "列来源": "标题"})
            body.append(line)
    return header, body, anchors


def unit_note(cols: list[dict]) -> str:
    """把列的单位集中说一次；表头只留量名。"""
    with_unit = [(c.get("标题") or c["键"], str(c.get("单位")).strip()) for c in cols
                 if str(c.get("单位") or "").strip()]
    if not with_unit:
        return ""
    by_unit: dict[str, list[str]] = {}
    for title, u in with_unit:
        by_unit.setdefault(u, []).append(title)
    if len(by_unit) == 1 and len(with_unit) == len(cols):
        return f"单位说明：表中各量单位均为 {next(iter(by_unit))}。"
    parts = "；".join(f"{'、'.join(ts)} 的单位为 {u}" for u, ts in by_unit.items())
    tail = "；其余列无单位" if len(with_unit) < len(cols) else ""
    return f"单位说明：{parts}{tail}。"


def _md_table(header: list[str], body: list[list[str]]) -> list[str]:
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(r) + " |" for r in body]
    return out


def _dict_note(q: dict) -> str:
    typ = q.get("类型") or ""
    parts = []
    if typ == "派生" and q.get("表达式"):
        parts.append(f"`{q['表达式']}`")
    for k in ("说明", "备注", "出处"):
        if q.get(k):
            parts.append(str(q[k]))
    return "；".join(parts)


def render_fact_sheet(result: dict, tables: list[dict]) -> tuple[str, list[dict]]:
    qty = result.get("量") or {}
    L = [
        "# 实施例数据事实表",
        "",
        f"> 本文件由 `lib/scripts/build_fact_sheet.py` 从 `config/{RESULT_NAME}` 自动生成，**勿手改**；"
        "数据要改就改 算例模型 / 算例引擎 → `example_engine.py --run` → 重跑本脚本。",
        "> 1. 这是第 6 章写作的**唯一数据源**：不得自造数字，也不得按本表数字自行推算新数字。",
        "> 2. 表格照抄：源稿里只写 `[TABLE: 表名]` 一行加占位表，解析时整块替换为本表同名表；"
        "表名、行首格、表头一字不改。",
        "> 3. **正文里的每个数字一律写 `{{键}}`**（算式里也一样；格式可写 `{{键|.2f}}`），键见文末数据字典；"
        "档位、日期等文本量同样用 `{{键}}` 引用。",
        f"> 模型指纹 `{str(result.get('模型指纹') or '—')[:16]}`，引擎指纹 `{str(result.get('引擎指纹') or '—')[:16]}`，"
        f"生成时间 {result.get('生成时间') or '—'}。",
        "",
    ]
    anchors_all: list[dict] = []
    if tables:
        L += ["## 表格", ""]
    for t in tables:
        header, body, anchors = render_table(t, qty)
        for a in anchors:
            a["表"] = t["名"]
        anchors_all += anchors
        L += [f"[TABLE: {t['名']}]", ""] + _md_table(header, body) + [""]
        note = unit_note(t["列"])
        if note:
            L += [note, ""]
    L += ["## 数据字典", "",
          "| 键 | 显示值 | 单位 | 类型 | 说明/表达式 |", "|---|---|---|---|---|"]
    for k, q in qty.items():
        L.append("| " + " | ".join(_cell_text(x) for x in (
            f"`{k}`", _qty_display(q), q.get("单位") or "", q.get("类型") or "", _dict_note(q))) + " |")
    L.append("")
    return "\n".join(L), anchors_all


# ─── 台账 ────────────────────────────────────────────────────────────────────
def _num_value(q: dict):
    """台账用的数：优先「舍入值」（显示串对应的数，即读者在正文/表格里看到的数），没有则用「值」。"""
    v = q.get("舍入值")
    return v if _is_num(v) else q.get("值")


def _num_inputs(key: str, q: dict, qty: dict) -> dict:
    out = {}
    for name, v in (q.get("入") or {}).items():
        if _is_num(v):
            out[name] = v
        elif isinstance(v, str) and v in qty and _is_num(_num_value(qty[v])):
            out[name] = _num_value(qty[v])
        else:
            raise BuildError(f"派生量「{key}」的输入「{name}」={v!r} 不是数、也不是已登记的数值量键"
                             "——检查引擎 E.derive(inputs=…)")
    return out


def _decimals(cell: str) -> int | None:
    m = cnc._NUM_RE.search(cell.replace(",", ""))
    if not m:
        return None
    s = m.group(0)
    if "e" in s.lower():
        return None
    return len(s.split(".")[1]) if "." in s else 0


def _cands(text: str, source: str) -> list[str]:
    """定位串候选：标题优先用去公式/单位的短文字（与 cell_value 的子串匹配口径一致），标签优先原样。"""
    stripped = cnc._strip_col_key(text)
    order = [stripped, text] if source == "标题" else [text, stripped]
    out = []
    for s in order:
        if s and s not in out:
            out.append(s)
    return out


def locate(md_tables: list[dict], a: dict, want: float, tol: float, cell_raw: str | None = None):
    """为一个单元格锚点找一组能被 cell_value 唯一回读、且数值吻合的 {表,行,列}。

    返回 (位置|None, 状态, 说明)；状态 ∈ ok / ambiguous / mismatch_round / percent / mismatch。
    """
    last = "无可用的定位串"
    for rs in _cands(a["行"], a["行来源"]):
        for cs in _cands(a["列"], a["列来源"]):
            loc = {"表": a["表"], "行": rs, "列": cs}
            got, where = cnc.cell_value(md_tables, loc)
            if got is None:
                last = where
                continue
            if abs(got - want) <= max(tol, 1e-9):
                return loc, "ok", where
            # 唯一定位到了，但数不对：是列格式舍入所致，还是真对不上
            d = _decimals(cell_raw or "")
            half = 0.5 * 10 ** (-d) if d is not None else 0.0
            if d is not None and abs(got - want) <= half + 1e-12:
                return None, "mismatch_round", f"{where} 显示 {got:g}，量值 {want:g}（列格式舍入所致）"
            if "%" in (cell_raw or ""):
                return None, "percent", f"{where} 为百分数显示"
            return None, "mismatch", f"{where} 显示 {got:g}，而量值为 {want:g}"
    return None, "ambiguous", last


def build_ledger(result: dict, md_text: str, anchors: list[dict]) -> tuple[dict, list[str], list[str]]:
    """返回 (台账, 错误, 警告)。"""
    qty = result.get("量") or {}
    errs: list[str] = []
    warns: list[str] = []
    md_tables = cnc.parse_tables(md_text)
    raw_cells = {}
    for t in md_tables:
        for r in t["行"]:
            if r:
                for ci, cell in enumerate(r):
                    if ci < len(t["表头"]):
                        raw_cells[(t["名"], r[0], t["表头"][ci])] = cell

    consts: dict = {}
    const_locs: dict = {}
    items: list[dict] = []
    item_by_key: dict = {}
    for k, q in qty.items():
        typ = q.get("类型")
        v = _num_value(q)
        if typ == "常量" and _is_num(v):
            consts[k] = v
        elif typ == "派生" and _is_num(v):
            if not q.get("表达式"):
                warns.append(f"派生量「{k}」没有表达式，不进复算台账")
                continue
            try:
                inputs = _num_inputs(k, q, qty)
            except BuildError as e:
                errs.append(str(e))
                continue
            item = {"名称": k, "表达式": q["表达式"], "容差": float(q.get("容差", 0.005))}
            if q.get("单位"):
                item["单位"] = q["单位"]
            item["_入"] = inputs
            item["_出处"] = q.get("出处") or k
            item["样本"] = []
            items.append(item)
            item_by_key[k] = item

    skipped: dict[tuple[str, str], list[str]] = {}
    for a in anchors:
        k = a["量键"]
        q = qty.get(k) or {}
        if not _is_num(_num_value(q)):
            continue
        want = float(_num_value(q))
        is_const = k in consts
        if not is_const and k not in item_by_key:
            continue
        if is_const and k in const_locs:
            continue                       # 常量位置只能记一格
        tol = 1e-9 if is_const else item_by_key[k]["容差"]
        raw = raw_cells.get((a["表"], a["行"], a["列"]))
        loc, status, why = locate(md_tables, a, want, tol, raw)
        if status == "ok":
            if is_const:
                const_locs[k] = loc
            else:
                it = item_by_key[k]
                it["样本"].append({"入": it["_入"], "值": want, "显示": _qty_display(q),
                                   "出处": f"{it['_出处']} · {a['表']}", "位置": loc})
        elif status == "mismatch":
            errs.append(f"量「{k}」在表「{a['表']}」的单元格与登记值不一致：{why}"
                        "——检查引擎 E.table() 的行数据与 单元格键 映射")
        else:
            skipped.setdefault((a["表"], status), []).append(f"{k}（{why}）")

    for (tname, status), lst in skipped.items():
        if status == "ambiguous":
            warns.append(f"表「{tname}」有 {len(lst)} 格无法唯一定位、未锚定（行首格/表头/表名互为子串，"
                         f"如 1 与 10——给行标签加前后缀，如「第1组」）：{'；'.join(lst[:3])}")
        elif status == "percent":
            warns.append(f"表「{tname}」有 {len(lst)} 格是百分数显示、未锚定（单元格读出的是百分数，"
                         f"台账存的是比值，无法按数值回读）：{'；'.join(lst[:3])}")
        else:
            warns.append(f"表「{tname}」有 {len(lst)} 格显示值被列格式舍入、未锚定"
                         f"（要锚定就让列 格式 与量的 格式 一致）：{'；'.join(lst[:3])}")

    for it in items:
        if not it["样本"]:
            qq = qty[it["名称"]]
            it["样本"].append({"入": it["_入"], "值": _num_value(qq), "显示": _qty_display(qq),
                               "出处": it["_出处"]})
        del it["_入"], it["_出处"]

    ledger = {
        "_生成": "build_fact_sheet",
        "_说明": f"由 build_fact_sheet.py 从 {RESULT_NAME} 自动生成，勿手改；改 算例模型/引擎 后重跑 "
                 "example_engine.py --run 与 build_fact_sheet.py。位置字段锚定到实施例数据事实表的单元格。",
        "_来源": {"模型指纹": result.get("模型指纹"), "引擎指纹": result.get("引擎指纹"),
                 "生成时间": result.get("生成时间")},
        "_声明": {k: _qty_display(q) for k, q in qty.items() if q.get("类型") == "声明"},
        "常量": consts,
        "常量位置": const_locs,
        "校验项": items,
    }
    return ledger, errs, warns


def self_verify(ledger: dict, md_text: str) -> tuple[list[str], int, int]:
    errs = cnc.check(ledger, "")
    a_errs, anchored, loose = cnc.check_anchored(ledger, md_text)
    return errs + a_errs, anchored, loose


# ─── 总装 ────────────────────────────────────────────────────────────────────
def build(result: dict, model: dict | None = None) -> dict:
    """纯函数：返回 {md, ledger, errors, warnings, anchored, loose, tables}。不落盘。"""
    if not isinstance(result, dict) or not isinstance(result.get("量"), dict):
        raise BuildError(f"{RESULT_NAME} 缺「量」对象——先跑 example_engine.py --run 生成")
    tables = expand_tables(result, model)
    md, anchors = render_fact_sheet(result, tables)
    ledger, errs, warns = build_ledger(result, md, anchors)
    anchored = loose = 0
    if not errs:
        v_errs, anchored, loose = self_verify(ledger, md)
        errs += [f"自验：{e}" for e in v_errs]
    return {"md": md, "ledger": ledger, "errors": errs, "warnings": warns,
            "anchored": anchored, "loose": loose, "tables": tables}


def _load_json(p: Path, what: str) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise BuildError(f"{what} 不是合法 JSON（{p}）：{e}")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        description="由 config/算例结果.json 生成 实施例数据事实表.md 与 数值台账.json（自动单元格锚定并自验）。"
                    "退出码：0 成功/未启用；1 失败未落盘；2 已落盘但表头预计折行。")
    ap.add_argument("--result", default=None, help=f"算例结果路径（缺省 config/{RESULT_NAME}）")
    ap.add_argument("--model", default=None, help=f"算例模型路径（缺省 config/{MODEL_NAME}，用于读表格的 布局/分组 声明）")
    ap.add_argument("--out-md", default=None, help=f"事实表输出路径（缺省 config/{FACT_NAME}）")
    ap.add_argument("--out-ledger", default=None, help=f"台账输出路径（缺省 config/{LEDGER_NAME}）")
    ap.add_argument("--dry-run", action="store_true", help="只生成并自验，不写文件")
    a = ap.parse_args(argv)

    cfg = load_config.CONFIG_DIR
    rp = Path(a.result) if a.result else cfg / RESULT_NAME
    mp = Path(a.model) if a.model else cfg / MODEL_NAME
    out_md = Path(a.out_md) if a.out_md else cfg / FACT_NAME
    out_ledger = Path(a.out_ledger) if a.out_ledger else cfg / LEDGER_NAME

    if not rp.exists():
        if not mp.exists() and not a.result:
            print(f"ℹ️  本项目未启用算例模型（没有 config/{MODEL_NAME}）——跳过事实表与台账生成。")
            return 0
        print(f"❌ 找不到算例结果：{rp}\n   先跑 `python3 lib/scripts/example_engine.py --run` 生成 {RESULT_NAME}。")
        return 1

    try:
        result = _load_json(rp, RESULT_NAME)
        model = _load_json(mp, MODEL_NAME) if mp.exists() else None
        out = build(result, model)
    except BuildError as e:
        print(f"❌ {e}")
        return 1

    for w in out["warnings"]:
        print(f"⚠️  {w}")
    if out["errors"]:
        print(f"❌ 事实表/台账自验未通过（{len(out['errors'])} 项），两份文件都未落盘：")
        for e in out["errors"]:
            print(f"  - {e}")
        print("   数字须由引擎算出且表格与登记值一致——改 算例模型/引擎，重跑 example_engine.py --run 后再生成。")
        return 1

    led = out["ledger"]
    n_samples = sum(len(i["样本"]) for i in led["校验项"])
    if a.dry_run:
        print(f"（dry-run）自验通过：{len(out['tables'])} 张表，{len(led['常量'])} 个常量，"
              f"{len(led['校验项'])} 个派生量 / {n_samples} 个样本，已锚定 {out['anchored']} 格。未写文件。")
    else:
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_ledger.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(out["md"], encoding="utf-8")
        out_ledger.write_text(json.dumps(led, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"✅ 已生成 {out_md.name}（{len(out['tables'])} 张表、{len(result.get('量') or {})} 个量入数据字典）"
              f"与 {out_ledger.name}（{len(led['常量'])} 个常量，{len(led['校验项'])} 个派生量 / {n_samples} 个样本，"
              f"已锚定 {out['anchored']} 格，未锚定 {out['loose']} 个）；台账 × 事实表自验通过。")

    bad = [r for r in estimate_md_tables(out["md"]) if not r["表头是否全一行"]]
    if bad:
        print(f"⚠️  版式：{len(bad)} 张表的表头预计折行（渲染后表头一行率会掉）：")
        for r in bad:
            cells = "、".join(f"「{b['表头']}」" for b in r["折行列"])
            print(f"  「{r['表名']}」{r['列数']}列×{r['行数']}行，超出版心 {r['超出比例'] * 100:.0f}%，折行：{cells}")
            for tip in r["建议"]:
                print(f"      ↳ {tip}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
