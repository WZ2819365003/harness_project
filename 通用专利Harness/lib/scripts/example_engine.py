#!/usr/bin/env python3
"""算例引擎：把项目数据模型算成「全部量 + 表 + 指纹」，实施例的每个数字都从这里来。

**为什么有它**：实施例数字过去是写作时手算、手抄进正文的。数据一改，正文、表格、
台账要逐处回炉，漏一处就是「数字与公式对不上」——代理师按一下计算器就会发现。
现在改成：项目在 `config/工作底稿/算例引擎.py` 里用本模块的 API 登记每个量，
「数字必须算得出来」在**登记时**就兑现（`derive` 给了值就当场复算，超容差直接报错），
下游的事实表、台账、正文占位符解析全部读 `config/算例结果.json`。

项目引擎脚本的约定（模板见 assets/templates/算例引擎.template.py）：

    from example_engine import Engine      # runner 已把 lib/scripts 放进 sys.path

    def run(E: Engine):
        E.import_params()                   # 载体.参数 + 参数 全部登记为常量
        E.const("a", 2.0, fmt=".1f")
        E.derive("b.c", expr="a*x+1", inputs={"a": "a", "x": 3}, fmt=".2f")
        E.table("表甲", rows=[...], row_key="行")
        # 不调 E.finish() 也行，runner 会补调

API 摘要（详见各方法文档）：
    E.model / E.params(键)                       模型与参数原值
    E.const(键, 值, unit, fmt, src, note, symbol) 常量
    E.derive(键, expr, inputs, value, tol, ...)   派生量（表达式在登记时求值/复算）
    E.declare(键, 值, src, note, ...)             声明值（不复算，进「声明」清单）
    E.text(键, 文本)                              非数值量（档位名、日期）
    E.bin(值, edges, labels, right_open)          通用落档
    E.assert_(条件, 说明)                         引擎内自检
    E.table(表名, rows, row_key)                  表（按模型「表格」声明的列/格式/布局）
    E.get(键) / E[键] / E.has(键)                 取已登记量
    E.finish()                                    组装并写 config/算例结果.json

**显示与链式取值**：每个数值量存 `值`（原值）、`显示`（按 fmt 四舍五入——半档一律进位，
与 check_numeric_consistency 的 round 同口径）与 `舍入值`（显示串对应的数）。
`derive` 的 inputs 引用已登记键时，默认取其**舍入值**（chain="舍入"）——读者拿正文印出来的
数按公式复算，就能得到正文印出来的结果；要用原值串算，构造时传 `Engine(model, chain="原值")`。

用法：
  python3 lib/scripts/example_engine.py --run            # 校验模型 → 执行引擎 → 写 config/算例结果.json
  python3 lib/scripts/example_engine.py --print 键        # 打印一个量的完整记录
  python3 lib/scripts/example_engine.py --list [前缀]     # 列出全部量（可按前缀过滤）

没有 config/算例模型.json 的项目：打印「本项目未启用算例模型」并返回 0。
"""
from __future__ import annotations

import argparse
import difflib
import importlib.util
import json
import math
import sys
import traceback
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(_SCRIPTS))
import load_config  # noqa: E402
import check_example_model as cem  # noqa: E402
from check_numeric_consistency import safe_eval  # noqa: E402  白名单求值的单一真源

KINDS = ("常量", "派生", "声明", "文本")


class EngineError(Exception):
    """引擎登记/复算/自检失败。消息为中文，说明缺什么、去哪补。"""


# ---------- 显示格式 ----------

def format_value(x, fmt: str | None = "g") -> str:
    """按 Python format spec 格式化数值，舍入一律四舍五入（半档进位，非银行家舍入）。

    fmt 为空或 "g"：六位有效数字、去尾零、不用科学计数（26.0 → "26"，0.4485 → "0.4485"）。
    其余如 ".2f" ",.0f" ".1%" "d" ".3e" 照 format spec 语义。
    """
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise EngineError(f"只能格式化数值，拿到的是 {x!r}")
    if not math.isfinite(float(x)):
        raise EngineError(f"数值 {x!r} 不是有限数")
    fmt = (fmt or "g").strip()
    d = Decimal(repr(float(x))) if isinstance(x, float) else Decimal(int(x))
    with localcontext() as ctx:
        ctx.rounding = ROUND_HALF_UP
        ctx.prec = 60
        if fmt == "g":
            if d == 0:
                return "0"
            exp6 = d.adjusted() - 5                       # 六位有效数字的末位
            q = d.quantize(Decimal(1).scaleb(exp6)) if exp6 < 0 else \
                (d / Decimal(10) ** exp6).quantize(Decimal(1)) * Decimal(10) ** exp6
            s = format(q.normalize(), "f")
            return "0" if s in ("-0", "0") else s
        if fmt.endswith("d"):
            try:
                return format(int(d.quantize(Decimal(1))), fmt)
            except (ValueError, TypeError) as e:
                raise EngineError(f"格式「{fmt}」不是合法的 Python format spec（如 .2f、.1%、d、g）：{e}") from e
        try:
            s = d.__format__(fmt)
            if fmt[-1:] in ("e", "E", "g", "G"):
                # 十进制半档进位定下有效数字后，再交给 float 的格式化器，保持 1.2e+03 这种常见写法
                s = format(float(Decimal(s.strip().replace(",", "").replace("_", ""))), fmt)
            if s.lstrip().startswith("-") and parse_display(s) == 0:   # 不印「-0.00」
                s = s.replace("-", "+" if "+" in fmt else "", 1)
            return s
        except (ValueError, TypeError, InvalidOperation) as e:
            raise EngineError(f"格式「{fmt}」不是合法的 Python format spec（如 .2f、.1%、d、g）：{e}") from e


def parse_display(s: str) -> float | None:
    """显示串 → 数值（支持千分位与 %）。解析不了返回 None。"""
    t = str(s).strip().replace(",", "")
    scale = 1.0
    if t.endswith("%"):
        t, scale = t[:-1], 0.01
    try:
        return float(Decimal(t) * Decimal(repr(scale)))
    except (InvalidOperation, ValueError):
        return None


def display_quantum(s: str) -> float:
    """显示串末位的一个单位（"26.02" → 0.01，"22.6%" → 0.001，"1.23e+4" → 100）。"""
    t = str(s).strip().replace(",", "")
    scale = Decimal(1)
    if t.endswith("%"):
        t, scale = t[:-1], Decimal("0.01")
    try:
        exp = Decimal(t).as_tuple().exponent
    except InvalidOperation:
        return 0.0
    if not isinstance(exp, int):
        return 0.0
    return float(Decimal(1).scaleb(exp) * scale)


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _num(v):
    """JSON 里整数保持整数、其余转 float。"""
    if isinstance(v, int) and not isinstance(v, bool):
        return v
    return float(v)


# ---------- Engine ----------

class Engine:
    """项目引擎拿到的登记器。见模块文档。"""

    def __init__(self, model: dict, *, model_path: Path | None = None,
                 engine_path: Path | None = None, result_path: Path | None = None,
                 chain: str = "舍入"):
        if chain not in ("舍入", "原值"):
            raise EngineError(f"chain 只能是「舍入」或「原值」，当前 {chain!r}")
        self.model = model or {}
        self.model_path = Path(model_path) if model_path else None
        self.engine_path = Path(engine_path) if engine_path else None
        self.result_path = Path(result_path) if result_path else None
        self.config_dir = self.model_path.parent if self.model_path else None
        self.chain = chain
        self.quantities: dict[str, dict] = {}
        self.tables: dict[str, dict] = {}
        self.selftests: list[dict] = []
        self.finished: dict | None = None
        self._decl_tables = {t.get("名"): t for t in (self.model.get("表格") or []) if isinstance(t, dict)}
        self._import_declared()

    def _import_declared(self) -> None:
        """模型「声明值」逐项登记为声明量（值原样，出处取「出处」），项目引擎无需再 declare。"""
        for k, spec in (self.model.get("声明值") or {}).items():
            if k.startswith("_"):
                continue
            if not isinstance(spec, dict) or "值" not in spec:
                raise EngineError(f"声明值「{k}」缺「值」——在 config/{cem.MODEL_NAME} 的「声明值.{k}」补上")
            self.declare(k, spec["值"], src=spec.get("出处") or "模型声明值", note=spec.get("说明", ""),
                         unit=spec.get("单位", ""), fmt=spec.get("格式"),
                         **({"用于": spec["用于"]} if spec.get("用于") else {}))

    # ----- 取值 -----
    def _param_spec(self, key: str):
        for where in ("参数", "载体.参数"):
            block = self.model.get("参数") if where == "参数" else (self.model.get("载体") or {}).get("参数")
            if isinstance(block, dict) and key in block:
                return where, block[key]
        return None, None

    def params(self, key: str):
        """模型里 参数 / 载体.参数 的原值。"""
        where, spec = self._param_spec(key)
        if spec is None:
            raise EngineError(f"模型里没有参数「{key}」——在 config/{cem.MODEL_NAME} 的「参数」或「载体.参数」里补上")
        if not isinstance(spec, dict) or "值" not in spec:
            raise EngineError(f"参数「{key}」缺「值」——在 config/{cem.MODEL_NAME} 的「{where}.{key}」补 \"值\"")
        return spec["值"]

    def has(self, key: str) -> bool:
        return key in self.quantities

    def entry(self, key: str) -> dict:
        if key not in self.quantities:
            near = difflib.get_close_matches(key, list(self.quantities), n=3)
            hint = f"（相近的键：{'、'.join(near)}）" if near else ""
            raise EngineError(f"键「{key}」尚未登记——先用 const/derive/declare/text 登记它{hint}")
        return self.quantities[key]

    def get(self, key: str, raw: bool = False):
        """已登记量的值。数值量默认返回链式取值（chain=舍入 时为舍入值）；raw=True 返回原值。"""
        q = self.entry(key)
        if raw or q["类型"] == "文本" or not _is_num(q["值"]):
            return q["值"]
        return q["舍入值"] if self.chain == "舍入" else q["值"]

    def __getitem__(self, key: str):
        return self.get(key)

    # ----- 登记 -----
    def _check_new_key(self, key: str) -> None:
        if not isinstance(key, str) or not cem.KEY_RE.match(key):
            raise EngineError(f"键名「{key}」不合法——只允许字母数字、汉字与 _ : . ~ ° % -，不含空格")
        if key in self.quantities:
            raise EngineError(f"键「{key}」重复登记（已登记为{self.quantities[key]['类型']}）——一个量只能登记一次")

    def _numeric_record(self, kind: str, value, fmt: str | None, unit: str, extra: dict) -> dict:
        if not _is_num(value) or not math.isfinite(float(value)):
            raise EngineError(f"{kind}的值 {value!r} 不是有限数值")
        fmt = fmt or "g"
        shown = format_value(value, fmt)
        rounded = parse_display(shown)
        rec = {"类型": kind, "值": _num(value), "显示": shown,
               "舍入值": rounded if rounded is not None else _num(value),
               "单位": unit or "", "格式": fmt}
        rec.update({k: v for k, v in extra.items() if v not in (None, "", {}, [])})
        return rec

    def const(self, key: str, value, unit: str = "", fmt: str | None = "g", src: str = "",
              note: str = "", symbol: str | None = None, **meta):
        """登记常量。返回链式取值。"""
        self._check_new_key(key)
        if isinstance(value, str):
            v = parse_display(value)
            if v is None:
                raise EngineError(f"常量「{key}」的值 {value!r} 不是数——文本请用 E.text")
            value = v
        rec = self._numeric_record("常量", value, fmt, unit,
                                   {"出处": src, "说明": note, "符号": symbol, **meta})
        self.quantities[key] = rec
        return self.get(key)

    def derive(self, key: str, expr: str, inputs: dict | None = None, value=None, tol: float | None = None,
               unit: str = "", fmt: str | None = "g", src: str = "", note: str = "",
               symbol: str | None = None, **meta):
        """登记派生量：expr 只能用 inputs 的名字与白名单函数，登记时即求值。

        inputs 的值可以是数，或已登记键的名字（字符串，自动取其链式取值，并在「入」里落成数，
        「入键」里记下来源键）。
        value=None：值由 expr 算出，显示按 fmt 四舍五入。
        给了 value：用 expr 复算，|复算 − value| > tol 立即报错；值记为 value。
        tol 缺省为显示末位的一个单位（.2f → 0.01，.1% → 0.001）。
        返回链式取值。
        """
        self._check_new_key(key)
        if not isinstance(expr, str) or not expr.strip():
            raise EngineError(f"派生量「{key}」缺表达式 expr")
        env: dict = {}
        env_keys: dict = {}
        for name, v in (inputs or {}).items():
            if isinstance(v, str):
                if not self.has(v):
                    raise EngineError(f"派生量「{key}」的 inputs[{name}] 引用了未登记的键「{v}」"
                                      f"——先 const/derive 登记它，或直接给数值")
                got = self.get(v)
                if not _is_num(got):
                    raise EngineError(f"派生量「{key}」的 inputs[{name}] 引用的键「{v}」是文本（{got!r}），不能参与运算")
                env[name], env_keys[name] = _num(got), v
            elif _is_num(v):
                env[name] = _num(v)
            else:
                raise EngineError(f"派生量「{key}」的 inputs[{name}] = {v!r}：只能是数或已登记键名")
        if "{{" in expr:
            raise EngineError(f"派生量「{key}」的 expr 里写了 {{{{键}}}}：derive 的 expr 只用 inputs 的名字，"
                              f"引用已登记量请写成 inputs={{\"名\": \"键\"}}")
        try:
            computed = safe_eval(expr, env)
        except Exception as e:
            raise EngineError(f"派生量「{key}」的表达式 {expr} 求值失败：{e}"
                              f"（expr 只能用 inputs 的名字 {sorted(env)} 与白名单函数）") from e
        if not math.isfinite(computed):
            raise EngineError(f"派生量「{key}」的表达式 {expr} 算出 {computed}（非有限数）——检查输入与除零")

        extra = {"表达式": expr, "入": env, "入键": env_keys, "出处": src, "说明": note, "符号": symbol, **meta}
        if value is None:
            rec = self._numeric_record("派生", computed, fmt, unit, extra)
            rec["容差"] = float(tol) if tol is not None else (display_quantum(rec["显示"]) or 1e-9)
        else:
            if isinstance(value, str):
                pv = parse_display(value)
                if pv is None:
                    raise EngineError(f"派生量「{key}」给的 value={value!r} 不是数")
                value = pv
            rec = self._numeric_record("派生", value, fmt, unit, extra)
            t = float(tol) if tol is not None else (display_quantum(rec["显示"]) or 1e-9)
            if abs(computed - float(value)) > t + 1e-12:
                raise EngineError(
                    f"派生量「{key}」数字与公式对不上：表达式 {expr}，入 {env}，"
                    f"复算得 {computed:.6g}，给定 value={value:g}，差 {abs(computed - float(value)):.3g} 超过容差 {t:g}"
                    f"——改给定值、改输入，或改公式（不许倒推数字凑结论）")
            rec["容差"] = t
            rec["复算"] = computed
        self.quantities[key] = rec
        return self.get(key)

    def declare(self, key: str, value, src: str = "", note: str = "", unit: str = "",
                fmt: str | None = None, **meta):
        """登记声明值（统计值、外部来源等）：不复算，进「声明」清单。文本或数均可。"""
        self._check_new_key(key)
        if not src:
            raise EngineError(f"声明值「{key}」缺出处 src——声明值不复算，必须写明来源（如 示意统计值）")
        extra = {"出处": src, "说明": note, **meta}
        if _is_num(value):
            rec = self._numeric_record("声明", value, fmt, unit, extra)
        else:
            rec = {"类型": "声明", "值": str(value), "显示": str(value), "单位": unit or "", "格式": fmt or ""}
            rec.update({k: v for k, v in extra.items() if v not in (None, "", {}, [])})
        self.quantities[key] = rec
        return self.get(key)

    def text(self, key: str, value, src: str = "", note: str = "", **meta):
        """登记非数值量（档位名、日期等），正文可用 {{键}} 引用。"""
        self._check_new_key(key)
        rec = {"类型": "文本", "值": str(value), "显示": str(value), "单位": "", "格式": ""}
        rec.update({k: v for k, v in {"出处": src, "说明": note, **meta}.items() if v not in (None, "", {}, [])})
        self.quantities[key] = rec
        return rec["值"]

    def import_params(self) -> list[str]:
        """把模型 载体.参数 与 参数 全部登记为常量（文本值登记为文本量）。已登记的键跳过。

        每个参数可带 单位/格式/符号/说明/范围/支柱，原样带进量记录。返回新登记的键。
        """
        added = []
        blocks = [("载体.参数", (self.model.get("载体") or {}).get("参数") or {}),
                  ("参数", self.model.get("参数") or {})]
        for where, block in blocks:
            for k, spec in block.items():
                if k.startswith("_") or self.has(k):
                    continue
                if not isinstance(spec, dict) or "值" not in spec:
                    raise EngineError(f"参数「{k}」缺「值」——在 config/{cem.MODEL_NAME} 的「{where}.{k}」补 \"值\"")
                v = spec["值"]
                meta = {m: spec[m] for m in ("范围", "支柱") if spec.get(m) is not None}
                if _is_num(v):
                    self.const(k, v, unit=spec.get("单位", ""), fmt=spec.get("格式") or "g",
                               src=f"{where}.{k}", note=spec.get("说明", ""), symbol=spec.get("符号"), **meta)
                else:
                    self.text(k, v, src=f"{where}.{k}", note=spec.get("说明", ""),
                              **({"符号": spec["符号"]} if spec.get("符号") else {}), **meta)
                added.append(k)
        return added

    # ----- 工具 -----
    @staticmethod
    def bin(value, edges, labels, right_open: bool = True):
        """通用落档。edges 严格递增。

        len(labels) == len(edges) - 1：有界档 [e0,e1) … [e_{n-2}, e_{n-1}]（末档含右端），越界报错；
        len(labels) == len(edges)    ：末档开口 [e0,e1) … [e_{n-1}, +∞)，低于 e0 报错；
        len(labels) == len(edges) + 1：两端开口 (−∞,e0) [e0,e1) … [e_{n-1}, +∞)。
        right_open=False 时改为左开右闭 (a, b]（有界档首档含左端）。
        """
        if not _is_num(value):
            raise EngineError(f"bin 的值 {value!r} 不是数")
        edges = [float(e) for e in edges]
        if any(b <= a for a, b in zip(edges, edges[1:])):
            raise EngineError(f"bin 的 edges 必须严格递增：{edges}")
        n = len(edges)
        if len(labels) not in (n - 1, n, n + 1) or n == 0:
            raise EngineError(f"bin 的 labels 个数须为 len(edges)-1 / len(edges) / len(edges)+1，"
                              f"当前 edges {n} 个、labels {len(labels)} 个")
        x = float(value)
        lead_open = len(labels) == n + 1
        tail_open = len(labels) >= n
        bounds = ([-math.inf] if lead_open else []) + edges + ([math.inf] if tail_open else [])
        for i in range(len(bounds) - 1):
            a, b = bounds[i], bounds[i + 1]
            first, last = i == 0, i == len(bounds) - 2
            if right_open:
                inside = (a <= x < b) or (last and not tail_open and x == b)
            else:
                inside = (a < x <= b) or (first and not lead_open and x == a)
            if inside:
                return labels[i]
        raise EngineError(f"bin：值 {x:g} 落在档位范围 {edges[0]:g}~{edges[-1]:g} 之外（首末档未开口）")

    @staticmethod
    def assert_(cond, msg: str) -> None:
        if not cond:
            raise EngineError(f"引擎自检失败：{msg}")

    # ----- 表 -----
    def _cell_key(self, row_val, col_key: str, prefix: str | None, value) -> str | None:
        cands = [f"{prefix}.{row_val}.{col_key}"] if prefix else []
        cands.append(f"{row_val}.{col_key}")
        for c in cands:
            if c in self.quantities:
                return c
        if not _is_num(value):
            return None
        v = float(value)
        hits = [k for k, q in self.quantities.items()
                if _is_num(q["值"]) and (math.isclose(float(q["值"]), v, rel_tol=0, abs_tol=1e-12)
                                        or math.isclose(float(q.get("舍入值", q["值"])), v, rel_tol=0, abs_tol=1e-12))]
        return hits[0] if len(hits) == 1 else None

    def table(self, name: str, rows: list[dict] | None = None, row_key: str | None = None) -> dict:
        """登记一张表。

        模型「表格」里声明了该表：按声明的 行键/列/格式/布局/行序/分组；rows 为 None 时按
        「来源.行值.列键」从已登记量自动取数（要求声明 来源 与 行序）。
        未声明：列取 rows 首行的键顺序（去掉行键），单位/格式取该列首个能对上登记量的格。
        布局「自动」在此落定：行数 ≤ 2 且列数 ≥ 8 → 转置，否则横排。
        单元格键：只对数值格建立；按「来源.行值.列键」或「行值.列键」拼出已登记键，
        否则取值与之相等的唯一一个量。
        """
        if not name:
            raise EngineError("table 缺表名")
        if name in self.tables:
            raise EngineError(f"表「{name}」重复登记")
        decl = self._decl_tables.get(name)
        prefix = (decl or {}).get("来源")
        rk = row_key or (decl or {}).get("行键")

        if rows is None:
            if not decl or not prefix or not decl.get("行序") or not rk:
                raise EngineError(f"表「{name}」没给 rows：要自动取数，须在 config/{cem.MODEL_NAME} 的「表格」里"
                                  f"声明该表的 来源、行键、行序、列")
            rows = []
            for rv in decl["行序"]:
                row = {rk: rv}
                for c in decl.get("列") or []:
                    row[c["键"]] = self.get(f"{prefix}.{rv}.{c['键']}", raw=True)
                rows.append(row)
        if not rows:
            raise EngineError(f"表「{name}」没有行")
        if not rk:
            rk = next(iter(rows[0]))
        for i, r in enumerate(rows, 1):
            if rk not in r:
                raise EngineError(f"表「{name}」第 {i} 行缺行键列「{rk}」")

        if decl:
            cols = []
            for c in decl.get("列") or []:
                cols.append({"标题": c.get("标题") or c["键"], "键": c["键"],
                             "单位": c.get("单位"), "格式": c.get("格式")})
            order = decl.get("行序")
            if order:
                by = {str(r[rk]): r for r in rows}
                miss = [str(o) for o in order if str(o) not in by]
                extra = [str(r[rk]) for r in rows if str(r[rk]) not in set(map(str, order))]
                if miss or extra:
                    raise EngineError(f"表「{name}」的行与模型声明的行序不一致：缺 {miss}，多 {extra}"
                                      f"——改 rows 或改 config/{cem.MODEL_NAME} 里该表的「行序」")
                rows = [by[str(o)] for o in order]
        else:
            cols = [{"标题": k, "键": k, "单位": None, "格式": None} for k in rows[0] if k != rk]

        out_rows, cell_keys = [], {}
        for i, r in enumerate(rows, 1):
            orow = {rk: r[rk]}
            for c in cols:
                if c["键"] not in r:
                    raise EngineError(f"表「{name}」第 {i} 行（{r[rk]}）缺列「{c['键']}」")
                v = r[c["键"]]
                orow[c["键"]] = _num(v) if _is_num(v) else v
                ck = self._cell_key(r[rk], c["键"], prefix, v) if _is_num(v) else None
                if ck:
                    cell_keys[f"{r[rk]}/{c['键']}"] = ck
                    q = self.quantities[ck]
                    if c["单位"] is None:
                        c["单位"] = q.get("单位", "")
                    if c["格式"] is None:
                        c["格式"] = q.get("格式") or "g"
            out_rows.append(orow)
        for c in cols:
            c["单位"] = c["单位"] or ""
            c["格式"] = c["格式"] or "g"

        declared_layout = (decl or {}).get("布局", "自动")
        layout = declared_layout
        if layout == "自动":
            layout = "转置" if len(out_rows) <= 2 and len(cols) >= 8 else "横排"
        t = {"行键": rk, "列": cols, "行": out_rows, "布局": layout, "单元格键": cell_keys,
             "呈现": _render_grid(rk, cols, out_rows, layout)}
        if declared_layout != layout:
            t["布局声明"] = declared_layout
        for f in ("来源", "分组", "分组表名"):
            if decl and decl.get(f) is not None:
                t[f] = decl[f]
        self.tables[name] = t
        return t

    # ----- 收尾 -----
    def finish(self, write: bool = True) -> dict:
        """跑模型「自检」→ 组装结果（有 result_path 则写盘）。"""
        values = {k: float(q["值"]) for k, q in self.quantities.items() if _is_num(q["值"])}
        self.selftests = []
        fails = []
        for i, a in enumerate(self.model.get("自检") or [], 1):
            expr = str(a.get("断言") or "").strip()
            name = a.get("名") or f"第{i}条"
            try:
                ok = bool(cem.eval_with_refs(expr, values))
            except Exception as e:
                raise EngineError(f"模型自检[{name}] 无法求值：{e}（断言：{expr}）——"
                                  f"改 config/{cem.MODEL_NAME} 的「自检」或在引擎里登记所引用的键") from e
            self.selftests.append({"名": name, "断言": expr, "结果": ok})
            if not ok:
                fails.append(f"{name}：{expr}" + (f"（{a['说明']}）" if a.get("说明") else ""))
        if fails:
            raise EngineError("模型自检不成立：\n  - " + "\n  - ".join(fails))

        result = {
            "版本": 1,
            "模型指纹": cem.sha256_file(self.model_path) if self.model_path and self.model_path.exists() else "",
            "引擎指纹": cem.sha256_file(self.engine_path) if self.engine_path and self.engine_path.exists() else "",
            "生成时间": datetime.now().isoformat(timespec="seconds"),
            "链式取值": self.chain,
            "量": self.quantities,
            "表": self.tables,
            "自检": self.selftests,
        }
        if write and self.result_path:
            self.result_path.parent.mkdir(parents=True, exist_ok=True)
            self.result_path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        self.finished = result
        return result


def _cell_text(v, fmt: str) -> str:
    if _is_num(v):
        return format_value(v, fmt)
    return "" if v is None else str(v)


def _render_grid(rk: str, cols: list[dict], rows: list[dict], layout: str) -> dict:
    """表的呈现网格（已按列格式成文）。

    横排：表头 = [行键, 各列标题]，每个 rows 行一行。
    转置：表头 = ["量", 各行的行键值]，每个声明列变成一行（行首为列标题）。
    """
    if layout == "转置":
        header = ["量"] + [str(r[rk]) for r in rows]
        grid = [[c["标题"]] + [_cell_text(r[c["键"]], c["格式"]) for r in rows] for c in cols]
    else:
        header = [rk] + [c["标题"] for c in cols]
        grid = [[str(r[rk])] + [_cell_text(r[c["键"]], c["格式"]) for c in cols] for r in rows]
    return {"表头": header, "行": grid}


# ---------- runner ----------

def run_engine(model_file: Path, result_file: Path | None = None, chain: str = "舍入") -> dict:
    """读模型 → 执行项目引擎脚本的 run(E) → finish → 返回结果（result_file 给了就写盘）。"""
    model_file = Path(model_file)
    config_dir = model_file.parent
    model = cem.load_json(model_file, cem.MODEL_NAME)
    ep = cem.engine_path(model, config_dir)
    if ep is None or not ep.exists():
        raise EngineError(f"引擎脚本不存在：{ep or model.get('引擎')}——在 config/{cem.MODEL_NAME} 的「引擎」字段写路径"
                          f"（相对 config/），模板见 assets/templates/算例引擎.template.py")
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    spec = importlib.util.spec_from_file_location(f"_project_example_engine_{abs(hash(str(ep)))}", ep)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    fn = getattr(mod, "run", None)
    if not callable(fn):
        raise EngineError(f"引擎脚本 {ep} 没有定义 run(E)——按模板在脚本里写 def run(E): …")
    E = Engine(model, model_path=model_file, engine_path=ep, result_path=result_file, chain=chain)
    fn(E)
    return E.finished if E.finished is not None else E.finish()


def _load_result(config_dir: Path):
    rp = cem.result_path(config_dir)
    if not rp.exists():
        print(f"❌ 没有 {rp}——先跑 python3 lib/scripts/example_engine.py --run")
        return None
    result = cem.load_json(rp, cem.RESULT_NAME)
    mp = cem.model_path(config_dir)
    model = cem.load_json(mp, cem.MODEL_NAME)
    ep = cem.engine_path(model, config_dir)
    stale = cem.validate_result({}, result, mp, ep)
    if stale:
        print(f"⚠️  {stale[0]}", file=sys.stderr)
    return result


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        description="算例引擎：执行 config/工作底稿 下的项目引擎，把 config/算例模型.json 算成 config/算例结果.json")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--run", action="store_true", help="校验模型 → 执行引擎 → 写 config/算例结果.json")
    g.add_argument("--print", dest="print_key", metavar="键", help="打印一个量的完整记录")
    g.add_argument("--list", dest="list_prefix", nargs="?", const="", metavar="前缀", help="列出全部量（可按前缀过滤）")
    a = ap.parse_args(argv)

    config_dir = load_config.CONFIG_DIR
    mp = cem.model_path(config_dir)
    if not mp.exists():
        print("本项目未启用算例模型（无 config/算例模型.json）——跳过。")
        return 0

    if a.run:
        try:
            model = cem.load_json(mp, cem.MODEL_NAME)
        except ValueError as e:
            print(f"❌ {e}")
            return 1
        errs = cem.validate_model(model, config_dir)
        if errs:
            print(f"❌ 算例模型校验未通过（{len(errs)} 项），未执行引擎：")
            for e in errs:
                print(f"  - {e}")
            return 1
        rp = cem.result_path(config_dir)
        try:
            result = run_engine(mp, rp)
        except EngineError as e:
            print(f"❌ 算例引擎失败：{e}")
            print("   结果未写盘（旧的 算例结果.json 若存在，指纹将判为 STALE）。")
            return 1
        except Exception:
            print("❌ 算例引擎脚本运行出错（不是登记校验报的错，是脚本本身的异常）：")
            traceback.print_exc(limit=6, file=sys.stdout)
            return 1
        counts = {k: 0 for k in KINDS}
        for q in result["量"].values():
            counts[q["类型"]] = counts.get(q["类型"], 0) + 1
        print(f"✅ 算例引擎完成：{len(result['量'])} 个量（"
              + "、".join(f"{k} {v}" for k, v in counts.items()) + f"），{len(result['表'])} 张表，"
              f"自检 {len(result['自检'])} 条全部成立")
        print(f"   → {rp}")
        return 0

    try:
        result = _load_result(config_dir)
    except ValueError as e:
        print(f"❌ {e}")
        return 1
    if result is None:
        return 1
    qs = result.get("量") or {}

    if a.print_key is not None:
        k = a.print_key
        if k not in qs:
            near = difflib.get_close_matches(k, list(qs), n=5)
            print(f"❌ 没有键「{k}」" + (f"——相近的键：{'、'.join(near)}" if near else ""))
            return 1
        print(json.dumps({k: qs[k]}, ensure_ascii=False, indent=1))
        return 0

    keys = [k for k in qs if k.startswith(a.list_prefix or "")]
    if not keys:
        print(f"（没有以「{a.list_prefix}」开头的键）")
        return 0
    w = min(max(len(k) for k in keys), 48)
    for k in keys:
        q = qs[k]
        print(f"{k:<{w}}  {q.get('显示', '')!s:>12} {q.get('单位', '')!s:<8} {q['类型']}")
    print(f"\n共 {len(keys)} 个量；表 {len(result.get('表') or {})} 张")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
