"""表达式注册表（`lib/evidence_kit/metrics.py`）：纯函数 + 类型规则。

期望值全部来自 `fixtures/synthetic/EXPECTED.md`（那份文件是**口径的单一真源**，
这里逐字对齐；改了实现就会在这里当场红，而不是等到宏渲染出来才发现）。
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from evidence_kit import metrics as M

# —— EXPECTED.md 的四个未量化原值（逐字）——
EXACT_BASELINE = "0.0875"
EXACT_CURRENT = "0.024166666666666666666666666666666666666666666666667"
EXACT_DELTA = "-0.063333333333333333333333333333333333333333333333333"
EXACT_PP = "-6.3333333333333333333333333333333333333333333333333"

TABLE = [
    {"day": "1", "actual": "100", "pred_baseline": "110", "pred_current": "104"},
    {"day": "2", "actual": "200", "pred_baseline": "190", "pred_current": "196"},
    {"day": "3", "actual": "150", "pred_baseline": "165", "pred_current": "153"},
    {"day": "4", "actual": "120", "pred_baseline": "108", "pred_current": "118"},
]


def d(x: str) -> Decimal:
    return Decimal(x)


# ——————————————————— 纯函数 ———————————————————

def test_mape_matches_expected_md():
    assert M.format_decimal(M.call("mape", {"file": TABLE, "actual_col": "actual", "pred_col": "pred_baseline"})) == EXACT_BASELINE
    assert M.format_decimal(M.call("mape", {"file": TABLE, "actual_col": "actual", "pred_col": "pred_current"})) == EXACT_CURRENT


def test_diff_and_pp_diff_match_expected_md():
    b = M.call("mape", {"file": TABLE, "actual_col": "actual", "pred_col": "pred_baseline"})
    c = M.call("mape", {"file": TABLE, "actual_col": "actual", "pred_col": "pred_current"})
    assert M.format_decimal(M.call("diff", {"a": c, "b": b})) == EXACT_DELTA
    assert M.format_decimal(M.call("pp_diff", {"a": c, "b": b})) == EXACT_PP


def test_compute_then_round_is_not_round_then_compute():
    """`pp` 是区分「先算后舍」与「先舍后算」的唯一一条回归用例（EXPECTED.md 末节）。"""
    b = M.call("mape", {"file": TABLE, "actual_col": "actual", "pred_col": "pred_baseline"})
    c = M.call("mape", {"file": TABLE, "actual_col": "actual", "pred_col": "pred_current"})
    after = M.quantize(M.call("pp_diff", {"a": c, "b": b}), 4)
    before = M.quantize(M.call("pp_diff", {"a": M.quantize(c, 4), "b": M.quantize(b, 4)}), 4)
    assert M.format_decimal(after) == "-6.3333"
    assert M.format_decimal(before) == "-6.3300"
    assert after != before


def test_nrows_and_mean():
    assert M.call("nrows", {"file": TABLE}) == Decimal(4)
    assert M.call("mean", {"file": TABLE, "col": "actual"}) == Decimal("142.5")


def test_rel_change():
    assert M.call("rel_change", {"a": d("1.1"), "b": d("1")}) == d("0.1")


def test_rel_change_zero_denominator_is_an_error_not_a_zero():
    with pytest.raises(M.MetricError):
        M.call("rel_change", {"a": d("1"), "b": d("0")})


def test_mape_zero_actual_is_an_error():
    with pytest.raises(M.MetricError):
        M.call("mape", {"file": [{"a": "0", "p": "1"}], "actual_col": "a", "pred_col": "p"})


def test_mape_missing_column_is_an_error():
    with pytest.raises(M.MetricError):
        M.call("mape", {"file": TABLE, "actual_col": "actual", "pred_col": "nope"})


def test_everything_is_decimal_never_float():
    """float 比较是家族踩过的坑：`0.1 + 0.2 != 0.3`。注册表里不许出现 float。"""
    out = M.call("mape", {"file": TABLE, "actual_col": "actual", "pred_col": "pred_current"})
    assert isinstance(out, Decimal) and not isinstance(out, float)
    with pytest.raises(M.MetricError):
        M.to_decimal("")
    with pytest.raises(M.MetricError):
        M.to_decimal("N/A")


# ——————————————————— 量化 ———————————————————

@pytest.mark.parametrize(
    "value,precision,expected",
    [
        ("0.0625", 3, "0.062"),   # ROUND_HALF_EVEN：向偶数舍
        ("0.0635", 3, "0.064"),
        ("2.5", 0, "2"),
        ("3.5", 0, "4"),
        ("-6.33333", 2, "-6.33"),
        ("4", 0, "4"),
    ],
)
def test_quantize_is_round_half_even(value, precision, expected):
    assert M.format_decimal(M.quantize(d(value), precision)) == expected


def test_display_rounding_cannot_tell_these_two_apart():
    """`0.10004` 与 `0.10049` 的 3 位显示都是 `0.100`——所以计算层不能用显示精度比较。"""
    assert M.quantize(d("0.10004"), 3) == M.quantize(d("0.10049"), 3)
    assert M.quantize(d("0.10004"), 4) != M.quantize(d("0.10049"), 4)


def test_format_decimal_never_uses_scientific_notation():
    assert M.format_decimal(Decimal("1E+2")) == "100"
    assert M.format_decimal(Decimal("1E-7")) == "0.0000001"


# ——————————————————— 参数解析 ———————————————————

def test_parse_operand_key_vs_literal():
    assert M.parse_operand("key:syn.mape.current") == ("key", "syn.mape.current")
    assert M.parse_operand("0.5") == ("literal", d("0.5"))
    assert M.parse_operand(3) == ("literal", d("3"))


def test_parse_operand_empty_key_is_rejected():
    with pytest.raises(M.MetricError):
        M.parse_operand("key:")


def test_call_rejects_missing_and_extra_args():
    with pytest.raises(M.MetricError):
        M.call("diff", {"a": d("1")})
    with pytest.raises(M.MetricError):
        M.call("diff", {"a": d("1"), "b": d("1"), "c": d("1")})


def test_unknown_fn():
    with pytest.raises(M.MetricError):
        M.fn_spec("magic")


def test_registry_covers_the_plan_s_function_list():
    assert set(M.REGISTRY) == {
        "diff", "rel_change", "pp_diff", "ratio_to_percent", "mape", "mean", "nrows"
    }


# ——————————————————— 类型规则（value_kind × fn）———————————————————

def test_pp_diff_accepts_ratio_operands_and_percentage_point_result():
    M.check_value_kind("pp_diff", "percentage_point", ["ratio", "ratio"])


def test_pp_diff_on_diff_is_value_kind_mismatch():
    """用例 4-1：`syn.mape.pp` 的 fn 改成 `diff`，value_kind 仍 percentage_point。"""
    with pytest.raises(M.MetricError) as exc:
        M.check_value_kind("diff", "percentage_point", ["ratio", "ratio"])
    assert exc.value.rule == "value_kind_mismatch"


def test_percent_cannot_come_from_diff():
    """用例 4-2：两个 ratio 相减不会变成 percent。"""
    with pytest.raises(M.MetricError) as exc:
        M.check_value_kind("diff", "percent", ["ratio", "ratio"])
    assert exc.value.rule == "value_kind_mismatch"


def test_diff_result_must_follow_operands():
    M.check_value_kind("diff", "value", ["value", "value"])
    with pytest.raises(M.MetricError):
        M.check_value_kind("diff", "ratio", ["value", "value"])
    with pytest.raises(M.MetricError):
        M.check_value_kind("diff", "value", ["value", "ratio"])


def test_pp_diff_rejects_non_ratio_operands():
    with pytest.raises(M.MetricError):
        M.check_value_kind("pp_diff", "percentage_point", ["value", "value"])


def test_ratio_to_percent_is_display_only_and_cannot_enter_the_ledger():
    """同一个规范值不允许在台账里存两份——`percent` 是视图，不是条目。"""
    with pytest.raises(M.MetricError) as exc:
        M.check_value_kind("ratio_to_percent", "percent", ["ratio"])
    assert exc.value.rule == "value_kind_mismatch"


def test_entry_without_value_kind_is_rejected():
    with pytest.raises(M.MetricError):
        M.check_value_kind("mape", None, [])


def test_file_functions_pin_their_result_kind():
    M.check_value_kind("mape", "ratio", [])
    M.check_value_kind("nrows", "count", [])
    with pytest.raises(M.MetricError):
        M.check_value_kind("nrows", "value", [])
    with pytest.raises(M.MetricError):
        M.check_value_kind("mape", "percent", [])


# ——————————————————— percent 上游的归一 ———————————————————

def test_pp_diff_normalizes_percent_operands():
    """两个 `percent`（已乘过 100）不能再乘一次 100——设计稿 §九点名的 pp 坑。"""
    ratio_pp = M.call("pp_diff", {"a": d("0.0242"), "b": d("0.0875")})
    percent_pp = M.call(
        "pp_diff",
        {"a": M.to_ratio(d("2.42"), "percent"), "b": M.to_ratio(d("8.75"), "percent")},
    )
    assert ratio_pp == percent_pp == d("-6.33")


def test_to_ratio_leaves_non_percent_alone():
    assert M.to_ratio(d("0.5"), "ratio") == d("0.5")
    assert M.to_ratio(d("0.5"), None) == d("0.5")
