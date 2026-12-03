#!/usr/bin/env python3
"""表达式注册表：**纯函数** + 类型规则（计划 §3.4，修订见计划 §7-5/§7-6）。

三条铁律：

1. **一律 `decimal.Decimal`**。计算上下文精度固定 `CALC_PREC = 50`，不用 float、不用
   `getcontext()` 的全局状态（改全局精度会把别的调用方一起改掉）。
2. **先算后舍**。派生量从上游的 `exact_value`（未量化原值）算起，只在最后 `quantize()` 一次。
   `pp` 是区分「先算后舍」与「先舍后算」的唯一一条回归用例：`-6.3333` vs `-6.3300`
   （见 `lib/tests/fixtures/synthetic/EXPECTED.md`）。
3. **纯**：这里的函数不读文件、不碰台账。文件参数由 `ledger.py` 读成 `Table`
   （`list[dict[列名, 字面值]]`）再喂进来；`key:<键>` 参数由 `ledger.py` 解析成上游
   `exact_value`。

注册表里每个 `fn` 同时声明**类型规则**（`operand_kinds` / `result_kinds`）：
`value_kind` 与 `fn` 不匹配 → `MetricError(rule="value_kind_mismatch")`，由 `check_ledger`
报成 block（计划 §7 定稿规则名）。

| fn | 参数 | 允许的上游 value_kind | 结果 value_kind |
|---|---|---|---|
| `diff` | `a`, `b` | 任意（两端必须相同） | 与上游相同，且 ∈ value/ratio/count |
| `rel_change` | `a`, `b` | value/ratio/percent/count | ratio |
| `pp_diff` | `a`, `b` | ratio/percent（先归一到 ratio） | percentage_point |
| `mape` | `file`, `actual_col`, `pred_col` | —（文件计算） | ratio |
| `mean` | `file`, `col` | —（文件计算） | value/ratio |
| `nrows` | `file` | —（文件计算） | count |
| `ratio_to_percent` | `a` | ratio | percent（**显示用，不入台账**） |
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
from typing import Any, Callable, Iterable, Mapping, Sequence

__all__ = [
    "CALC_PREC",
    "KEY_PREFIX",
    "MetricError",
    "FnSpec",
    "REGISTRY",
    "fn_spec",
    "call",
    "check_value_kind",
    "parse_operand",
    "to_decimal",
    "to_ratio",
    "quantize",
    "format_decimal",
    "diff",
    "rel_change",
    "pp_diff",
    "ratio_to_percent",
    "mape",
    "mean",
    "nrows",
]

CALC_PREC = 50
KEY_PREFIX = "key:"
HUNDRED = Decimal(100)

#: 一张读进内存的表：每行是 {列名: 单元格原文字面值}。
Table = list[dict[str, str]]

VALUE_KINDS = ("value", "ratio", "percent", "percentage_point", "count")


class MetricError(ValueError):
    """表达式层面的错误。`rule` 必须是计划 §7 定稿表里的规则名。"""

    def __init__(self, message: str, *, rule: str = "value_kind_mismatch") -> None:
        super().__init__(message)
        self.rule = rule


# ——————————————————————— 数值助手 ———————————————————————

def to_decimal(text: Any, *, what: str = "数值") -> Decimal:
    """把字面值解析成 Decimal。空串、`--`、`N/A` 之类一律当错误——**不许猜 0**。"""
    if isinstance(text, Decimal):
        return text
    s = str(text).strip()
    if not s:
        raise MetricError(f"{what} 是空的，无法解析为数值", rule="computation_mismatch")
    try:
        d = Decimal(s)
    except InvalidOperation as exc:  # noqa: PERF203
        raise MetricError(f"{what} 不是合法数值：{s!r}", rule="computation_mismatch") from exc
    if not d.is_finite():
        raise MetricError(f"{what} 不是有限数：{s!r}", rule="computation_mismatch")
    return d


def to_ratio(value: Decimal, value_kind: str | None) -> Decimal:
    """把 `percent`（已经乘过 100）归一回 `ratio`，其余原样返回。

    `pp_diff` 用它：两个 `percent` 相减再乘 100 会多乘一次 100，这正是设计稿 §九
    点名的「8.14% vs 8.26 pp」那类坑。
    """
    if value_kind == "percent":
        with localcontext() as ctx:
            ctx.prec = CALC_PREC
            return value / HUNDRED
    return value


def quantize(value: Decimal, precision: int) -> Decimal:
    """按小数位量化，舍入一律 `ROUND_HALF_EVEN`（计划 §3.4）。"""
    if precision < 0:
        raise MetricError(f"precision 不能为负：{precision}", rule="computation_mismatch")
    with localcontext() as ctx:
        ctx.prec = CALC_PREC
        return value.quantize(Decimal(1).scaleb(-precision), rounding=ROUND_HALF_EVEN)


def format_decimal(value: Decimal) -> str:
    """落盘用的字符串形式：定点，不用科学计数法（`$defs.decimal_string` 认这个形状）。"""
    return format(value, "f")


# ——————————————————————— 纯函数 ———————————————————————

def diff(a: Decimal, b: Decimal) -> Decimal:
    """`a − b`。方向由台账的 `better` 决定，这里只算数，不判「改善/恶化」。"""
    return a - b


def rel_change(a: Decimal, b: Decimal) -> Decimal:
    """`(a − b) / b`，结果是 `ratio`。"""
    if b == 0:
        raise MetricError("rel_change 的分母（基线）为 0", rule="computation_mismatch")
    return (a - b) / b


def pp_diff(a: Decimal, b: Decimal) -> Decimal:
    """两个比例之差的**百分点**表述：`(a − b) × 100`（计划 §7-5）。

    调用方须先把 `percent` 上游用 `to_ratio()` 归一，否则会多乘一次 100。
    """
    return (a - b) * HUNDRED


def ratio_to_percent(a: Decimal) -> Decimal:
    """`ratio → percent`，**显示转换，不入台账**（计划 §3.4）。"""
    return a * HUNDRED


def mape(table: Table, actual_col: str, pred_col: str) -> Decimal:
    """逐行 `|actual − pred| / |actual|` 的算术平均，结果是 `ratio`。"""
    if not table:
        raise MetricError("mape 的输入表是空的", rule="computation_mismatch")
    total = Decimal(0)
    for i, row in enumerate(table, start=1):
        a = to_decimal(_cell(row, actual_col, i), what=f"第 {i} 行 {actual_col}")
        p = to_decimal(_cell(row, pred_col, i), what=f"第 {i} 行 {pred_col}")
        if a == 0:
            raise MetricError(f"mape 第 {i} 行的实际值为 0，相对误差无定义", rule="computation_mismatch")
        total += abs(a - p) / abs(a)
    return total / Decimal(len(table))


def mean(table: Table, col: str) -> Decimal:
    """一列的算术平均。"""
    if not table:
        raise MetricError("mean 的输入表是空的", rule="computation_mismatch")
    total = Decimal(0)
    for i, row in enumerate(table, start=1):
        total += to_decimal(_cell(row, col, i), what=f"第 {i} 行 {col}")
    return total / Decimal(len(table))


def nrows(table: Table) -> Decimal:
    """表的数据行数（不含表头，不含被 `comment_prefix` 跳过的说明行），结果是 `count`。"""
    return Decimal(len(table))


def _cell(row: Mapping[str, str], col: str, lineno: int) -> str:
    if col not in row:
        raise MetricError(
            f"第 {lineno} 行没有列 {col!r}（现有列：{', '.join(sorted(k for k in row if k))}）",
            rule="computation_mismatch",
        )
    return row[col]


# ——————————————————————— 注册表 ———————————————————————

#: 参数角色：operand = 数值（`key:<键>` 或字面值）；file = 文件路径；column = 列名。
OPERAND, FILE, COLUMN = "operand", "file", "column"


@dataclass(frozen=True)
class FnSpec:
    """一个表达式函数的完整契约：参数表 + 类型规则。"""

    name: str
    func: Callable[..., Decimal]
    #: `(台账里的参数名, 角色, 纯函数的形参名)`——`file` 角色的实参是 `ledger.py` 读好的 `Table`，
    #: 所以台账写 `file`、纯函数收 `table`，两边名字不同是**故意**的。
    params: tuple[tuple[str, str, str], ...]
    source: str  # "keys" = 键派生；"file" = 文件计算
    result_kinds: frozenset[str]
    operand_kinds: frozenset[str] | None = None
    result_follows_operand: bool = False
    normalize_operands_to: str | None = None
    ledger_usable: bool = True
    doc: str = ""

    @property
    def operand_names(self) -> tuple[str, ...]:
        return tuple(n for n, role, _ in self.params if role == OPERAND)

    @property
    def param_names(self) -> tuple[str, ...]:
        return tuple(n for n, _, _ in self.params)


def _spec(**kw: Any) -> FnSpec:
    return FnSpec(**kw)


REGISTRY: dict[str, FnSpec] = {
    "diff": _spec(
        name="diff",
        func=diff,
        params=(("a", OPERAND, "a"), ("b", OPERAND, "b")),
        source="keys",
        result_kinds=frozenset({"value", "ratio", "count"}),
        result_follows_operand=True,
        doc="a − b；两端 value_kind 必须相同，结果与之相同。percent / percentage_point 不能由 diff 得到。",
    ),
    "rel_change": _spec(
        name="rel_change",
        func=rel_change,
        params=(("a", OPERAND, "a"), ("b", OPERAND, "b")),
        source="keys",
        result_kinds=frozenset({"ratio"}),
        operand_kinds=frozenset({"value", "ratio", "percent", "count"}),
        doc="(a − b) / b；结果只能是 ratio。",
    ),
    "pp_diff": _spec(
        name="pp_diff",
        func=pp_diff,
        params=(("a", OPERAND, "a"), ("b", OPERAND, "b")),
        source="keys",
        result_kinds=frozenset({"percentage_point"}),
        operand_kinds=frozenset({"ratio", "percent"}),
        normalize_operands_to="ratio",
        doc="(a − b) × 100；两端必须是 ratio|percent，结果只能是 percentage_point。",
    ),
    "ratio_to_percent": _spec(
        name="ratio_to_percent",
        func=ratio_to_percent,
        params=(("a", OPERAND, "a"),),
        source="keys",
        result_kinds=frozenset({"percent"}),
        operand_kinds=frozenset({"ratio"}),
        ledger_usable=False,
        doc="显示转换（ratio → percent）。**不入台账**：同一个规范值不允许存两份。",
    ),
    "mape": _spec(
        name="mape",
        func=mape,
        params=(("file", FILE, "table"), ("actual_col", COLUMN, "actual_col"), ("pred_col", COLUMN, "pred_col")),
        source="file",
        result_kinds=frozenset({"ratio"}),
        doc="逐行 |actual−pred|/|actual| 的均值；结果只能是 ratio。",
    ),
    "mean": _spec(
        name="mean",
        func=mean,
        params=(("file", FILE, "table"), ("col", COLUMN, "col")),
        source="file",
        result_kinds=frozenset({"value", "ratio"}),
        doc="一列的算术平均。",
    ),
    "nrows": _spec(
        name="nrows",
        func=nrows,
        params=(("file", FILE, "table"),),
        source="file",
        result_kinds=frozenset({"count"}),
        doc="数据行数；结果只能是 count（计划 §7-6）。",
    ),
}


def fn_spec(name: str) -> FnSpec:
    try:
        return REGISTRY[name]
    except KeyError:
        raise MetricError(
            f"未知表达式函数 {name!r}（注册表：{', '.join(sorted(REGISTRY))}）"
        ) from None


def parse_operand(raw: Any) -> tuple[str, Any]:
    """`"key:<键>"` → `("key", 键)`；其余 → `("literal", Decimal)`。"""
    if isinstance(raw, str) and raw.startswith(KEY_PREFIX):
        key = raw[len(KEY_PREFIX):].strip()
        if not key:
            raise MetricError(f"参数 {raw!r} 的键名是空的")
        return "key", key
    return "literal", to_decimal(raw, what=f"字面参数 {raw!r}")


def check_value_kind(
    fn_name: str,
    declared_kind: str | None,
    operand_kinds: Sequence[str | None] = (),
) -> FnSpec:
    """类型规则：`value_kind` 与 `fn` 不匹配 → `MetricError(rule="value_kind_mismatch")`。"""
    spec = fn_spec(fn_name)
    if not spec.ledger_usable:
        raise MetricError(
            f"{fn_name} 是显示转换，不能作为台账条目的表达式（计划 §3.4）；"
            f"要百分数请在 allowed_views 里声明 percent_N 视图"
        )
    if declared_kind is None:
        raise MetricError(f"用 {fn_name} 的条目必须声明 value_kind")
    if declared_kind not in spec.result_kinds:
        raise MetricError(
            f"{fn_name} 的结果只能是 {'/'.join(sorted(spec.result_kinds))}，"
            f"该条目声明的是 {declared_kind}"
        )
    known = [k for k in operand_kinds if k is not None]
    if spec.operand_kinds is not None:
        for k in known:
            if k not in spec.operand_kinds:
                raise MetricError(
                    f"{fn_name} 的上游只能是 {'/'.join(sorted(spec.operand_kinds))}，"
                    f"实际有一个是 {k}"
                )
    if spec.result_follows_operand and known:
        if len(set(known)) > 1:
            raise MetricError(
                f"{fn_name} 的两端 value_kind 必须相同，实际是 {'、'.join(known)}"
            )
        if known[0] != declared_kind:
            raise MetricError(
                f"{fn_name} 的结果 value_kind 必须与上游一致（上游 {known[0]}），"
                f"该条目声明的是 {declared_kind}"
            )
    return spec


def call(fn_name: str, call_args: Mapping[str, Any]) -> Decimal:
    """在固定精度 `CALC_PREC` 的上下文里跑注册表函数，返回**未量化**的 Decimal。"""
    spec = fn_spec(fn_name)
    missing = [n for n in spec.param_names if n not in call_args]
    if missing:
        raise MetricError(f"{fn_name} 缺参数：{', '.join(missing)}")
    extra = [n for n in call_args if n not in spec.param_names]
    if extra:
        raise MetricError(f"{fn_name} 多了参数：{', '.join(sorted(extra))}")
    with localcontext() as ctx:
        ctx.prec = CALC_PREC
        return spec.func(**{py: call_args[name] for name, _, py in spec.params})


def registry_summary() -> Iterable[str]:
    """`--help` / SKILL 文档用的一行式摘要。"""
    for name in sorted(REGISTRY):
        s = REGISTRY[name]
        yield f"{name}({', '.join(s.param_names)}) → {'/'.join(sorted(s.result_kinds))}：{s.doc}"
