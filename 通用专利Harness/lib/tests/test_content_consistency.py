"""内容自洽三判据：效果数字的出处、区间判断的真假、实施例取值是否落在声明范围内。

三条都来自真实漏过：把第 7 章「低估约 52%」改成「87%」、把「1.0175 在 0.95~1.05 之内」写成「之外」、
实施例阈值越出第 5 章声明的范围——14 项机械闸当时全绿。三条在 32 份已出件认可稿上回放均为 0 命中。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_example_data as c  # noqa: E402

DOC = """## 5.技术方案
式中 $\\epsilon$ 为分支判据阈值（无量纲），其取值范围为 0.005~0.02。

## 6.实施例
时段丙的解析标准差为 52.05，真实标准差为 108.46，标准差被低估约 52%。区间宽度由基础值 125MW 扩展至 283MW。
跳两档以上概率仍在阈值 $\\epsilon=@EPS@$ 以内。

## 7.发明效果
三是实现传播方式的自动切换。通过分支判据实现，相比统一传播，标准差被低估约 @PCT@ 的失真被提前拦住，区间由 125MW 扩至 283MW，扩展幅度 126%。
"""


def _doc(eps, pct):
    return DOC.replace("@EPS@", eps).replace("@PCT@", pct)


def _codes(text):
    return [f["code"] for f in c.check(text)]


def test_clean_doc_passes():
    assert _codes(_doc("0.01", "52%")) == []


def test_effect_number_must_come_from_example():
    got = c.check_effect_numbers_sourced(_doc("0.01", "87%"))
    assert len(got) == 1 and "87%" in got[0]["msg"]


def test_derived_delta_next_to_its_operands_is_fine():
    """「125MW 扩至 283MW，扩展幅度 126%」是由紧挨着的两个数推出来的派生值，不算无出处。"""
    assert all("126" not in f["msg"] for f in c.check_effect_numbers_sourced(_doc("0.01", "52%")))


def test_long_line_does_not_launder_any_number():
    """派生只认紧挨在前面的三个数——整行都算的话，长句里什么都凑得出。"""
    line = "## 5.技术方案\n取 1.5。\n## 6.实施例\n得 3.2。\n## 7.发明效果\n一是 171.25 对 415.04，另有 8.244 与 59.1 以及 0.4，中间隔了很多字之后标准差被低估约 87%。\n"
    assert any("87%" in f["msg"] for f in c.check_effect_numbers_sourced(line))


def test_range_claim_truth():
    bad = "## 6.实施例\n比值 $c=116.0/114.0=1.0175$，落在 5.1(3) 给出的 0.95~1.05 常态范围之外，属正常波动。\n"
    got = c.check_range_claims(bad)
    assert len(got) == 1 and "自相矛盾" in got[0]["msg"]
    assert c.check_range_claims(bad.replace("范围之外", "范围之内")) == []
    # 句式不完整（没有「落在/处于」、没有等号给值）一律不判
    assert c.check_range_claims("## 6.实施例\n阈值取 1.5~3.0 区间内的 2.0，时段甲的距离为 4.00。\n") == []


def test_example_value_outside_declared_range():
    got = c.check_example_within_declared_range(_doc("0.1", "52%"))
    assert len(got) == 1 and "0.005~0.02" in got[0]["msg"]
    # 「取 1.5~3.0 区间内的 2.0」里的 1.5 是区间下界，不是取值
    doc = "## 5.技术方案\n式中 $z_{\\text{th}}$ 为判据阈值，其取值范围为 1.5~3.0。\n## 6.实施例\n阈值 $z_{\\text{th}}$ 取 1.5~3.0 区间内的 2.0。\n"
    assert c.check_example_within_declared_range(doc) == []
