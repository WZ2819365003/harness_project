"""公式健全性闸：查"排得漂亮但数学上错"的那一类。

每条判据都对应一次实测踩过的坑，因此每条都成对写：**该报的报**、
**长得像但没错的不报**。误报比漏报更致命——一道天天喊狼来了的闸，
下一次真错时也会被跳过。
"""
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import check_formula_sanity as cfs  # noqa: E402


def codes(text):
    return [f["code"] for f in cfs.check(text)]


UNITS = ("式中 $\\Delta P$（kW）为可调幅度、$T_{d}$（min）为可持续时长、"
         "$c_{inv}$ 单位为 元/kWh、$S_{rated}$（kW）为额定容量、"
         "$G_{cs}$（W/m²）为晴空辐照度。\n")


# ---------- 量纲：功率 × 时间缺换算 ----------

def test_power_times_minutes_without_60_is_caught():
    text = UNITS + "[FORMULA: C_{r} = \\Delta P \\cdot T_{d} \\cdot c_{inv}]\n"
    assert "dim_conversion_missing" in codes(text)


def test_power_times_minutes_with_60_passes():
    text = UNITS + "[FORMULA: C_{r} = \\frac{\\Delta P \\cdot T_{d}}{60} \\cdot c_{inv}]\n"
    assert "dim_conversion_missing" not in codes(text)


def test_greek_command_glued_to_identifier_is_one_symbol():
    """`\\Delta P` 必须当成一个符号。

    切成 \\Delta 与 P 两个 token 时归一名对不上单位表里的 `DeltaP`，
    功率项找不到，整条量纲判据静默失效——实测就是这样漏掉 5 处的。
    """
    toks = cfs._mul_terms("C = \\Delta P \\cdot T_{d}")[0]
    assert [cfs._flat(t) for t in toks] == ["DeltaP", "Td"]


# ---------- 量纲：不可乘 ----------

def test_power_times_irradiance_is_caught():
    text = UNITS + "[FORMULA: P_{cs} = S_{rated} \\cdot G_{cs}]\n"
    assert "dim_mismatch_mul" in codes(text)


def test_normalized_irradiance_ratio_passes():
    """`G_{cs}/G_{STC}` 是无量纲比值，整式量纲没错，不该报。"""
    text = UNITS + ("[FORMULA: P_{cs} = S_{rated} \\cdot "
                    "\\frac{G_{cs}}{G_{STC}}]\n")
    assert "dim_mismatch_mul" not in codes(text)


# ---------- 符号定义 ----------

def test_symbol_only_in_formula_is_caught():
    text = "[FORMULA: L(t) = L_{base}(t) + L_{net\\_pv}(t)]\n正文只提到基线负荷。\n"
    errs = [e for e in cfs.check_symbol_defined(text) if e["code"] == "symbol_undefined"]
    assert any("net" in e["msg"] for e in errs), errs


def test_symbol_explained_in_prose_passes():
    text = ("[FORMULA: L(t) = L_{base}(t)]\n"
            "式中 $L_{base}$ 为基线负荷分量。\n")
    assert cfs.check_symbol_defined(text) == []


def test_index_subscript_variation_is_not_flagged():
    """正文写 $P_{max}$、公式写 `P_i^{max}` 不算未定义。

    要求逐字符相同时，五个项目判出 100 多条"未定义"，全是 i/t 这类
    索引下标写不写的差别，噪声盖过信号。只比语义核。
    """
    text = ("[FORMULA: m = P_i^{max} - P_{i,t}]\n"
            "式中 $P_{max}$ 为额定功率、$P_{i,t}$ 为当前出力。\n")
    assert cfs.check_symbol_defined(text) == []


def test_operators_are_not_treated_as_symbols():
    """`\\sum_{i}`、`\\max_t`、`e^{-t/RC}` 是算符与常数，不是待定义的量。"""
    text = "[FORMULA: y = \\sum_{i} \\max_{t} x + e^{-t / (RC)}]\n式中 x 为输入。\n"
    assert [e for e in cfs.check_symbol_defined(text)
            if "sum" in e["msg"] or "max" in e["msg"] or "e^" in e["msg"]] == []


# ---------- 记号统一 ----------

def test_two_notations_of_same_quantity_is_caught():
    text = ("[FORMULA: k = P_{pv,meas} / P_{cs}]\n"
            "[FORMULA: r = P_{pv}^{meas} / P_{cs}]\n")
    assert "symbol_two_notations" in [e["code"] for e in cfs.check_two_notations(text)]


def test_backslash_command_does_not_collide_with_itself():
    """`\\theta_t` 里不能再匹配出一个裸 `theta_t`。

    不吃开头的反斜杠时，同一处文字自己跟自己成了"两种记号"，
    五个项目一口气误报十几条。
    """
    text = "[FORMULA: y = \\theta_t + \\theta_t]\n"
    assert cfs.check_two_notations(text) == []


def test_braced_subscript_is_not_truncated_at_space():
    """`\\sum_{t \\in T}` 不能在空格处断成 `sum_{t`。

    截断后与别处的 `sum_{t}` 又凑成一对假冲突。
    """
    assert cfs.SUBBED_RE.findall("\\sum_{t \\in T} x_t")[0] == "\\sum_{t \\in T}"


# ---------- 一符两定义 ----------

def test_same_symbol_two_definitions_is_caught():
    text = ("[FORMULA: L(t) = \\hat{x}(t) + \\phi \\cdot q(t)]\n"
            "[FORMULA: L(t) = \\hat{x}(t) - \\frac{w(t)}{2}]\n")
    errs = cfs.check_two_definitions(text)
    assert [e["code"] for e in errs] == ["symbol_two_definitions"]


def test_same_symbol_same_definition_passes():
    text = ("[FORMULA: L(t) = \\hat{x}(t) + \\phi q(t)]\n"
            "[FORMULA: L(t) = \\hat{x}(t) + \\phi q(t)]\n")
    assert cfs.check_two_definitions(text) == []


# ---------- 正文变量：单位冲突 ----------

def test_same_symbol_two_units_is_caught():
    text = ("正文里 $P_0$（kW）为基线功率。\n"
            "| 参数 | 单位 |\n|---|---|\n| $P_0$ | MW |\n")
    errs = cfs.check_unit_conflict(text)
    assert [e["code"] for e in errs] == ["symbol_two_units"]


def test_consistent_unit_passes():
    text = ("正文里 $P_0$（kW）为基线功率。\n"
            "| 参数 | 单位 |\n|---|---|\n| $P_0$ | kW |\n")
    assert cfs.check_unit_conflict(text) == []


def test_prose_and_formula_use_same_normalization():
    """正文侧与公式侧必须用同一套归一化，否则带索引下标的符号必然误报。

    公式侧按语义核比对（剥索引下标 i），正文侧若只做 `_flat`（保留 i），
    `$P_i^{op}$` 归一成 `Piop` 而公式侧的核是 `Pop`，子串匹配不上——
    正文明明写了定义句，闸照样报"符号未定义"。实测一次误报 5 条。
    """
    text = ("[FORMULA: P_i^{op} = P_i^{in}]\n"
            "式中 $P_i^{in}$ 为填报的运行功率，$P_i^{op}$ 为归位后的运行功率。\n")
    assert cfs.check_symbol_defined(text) == []


def test_power_times_hour_needs_no_conversion():
    """MW×h 就是 MWh，不该再要求 /60 或 /3600（原先是误报）。"""
    md = (
        "式中 $\\pi_{dr}$ 为补贴单价，单位为 元/MWh；$P_{dr}$ 为响应功率，单位为 MW；"
        "$T_{dr}$ 为响应时长，单位为 h；$R_{dr}$ 为毛收益，单位为 元。\n\n"
        "[FORMULA: R_{dr} = \\pi_{dr} P_{dr} T_{dr}]\n"
    )
    assert "dim_conversion_missing" not in codes(md)


def test_power_times_minute_still_needs_conversion():
    """kW×min 仍必须带换算系数——单位不配套那一半判据不能一起放掉。"""
    md = (
        "式中 $P_{a}$ 为功率，单位为 kW；$T_{a}$ 为时长，单位为 min；"
        "$E_{a}$ 为电量，单位为 kWh。\n\n"
        "[FORMULA: E_{a} = P_{a} T_{a}]\n"
    )
    assert "dim_conversion_missing" in codes(md)


def test_inline_orphan_flags_silent_renotation():
    """θ_i 写着写着变成 ϑ_i：新记号从没进过公式、只露面一次。提示项，不进 check() 的阻断清单。"""
    import check_formula_sanity as c
    text = ("[FORMULA: \\theta_i = \\frac{n_i}{T}]\n\n式中 $\\theta_i$ 为直接观测占比。"
            "$\\theta_i$ 越大越可信。$\\vartheta_i$ 低于 0.1 的机组须标出。\n")
    got = c.check_inline_orphans(text)
    assert len(got) == 1 and "vartheta" in got[0]["msg"]
    assert all(f["code"] != "symbol_inline_orphan" for f in c.check(text))


def test_cli_passes_on_clean_draft_and_prints_verdict(tmp_path, capsys):
    """走 main() 的端到端：干净稿必须 rc=0 且打出结论。曾有一次补丁把 `return 1` 的缩进弄丢，
    闸对任何稿子都静默返回 1，而只测函数的用例全绿。"""
    import check_formula_sanity as c
    f = tmp_path / "05_技术方案.md"
    f.write_text("## 5.技术方案\n占比为：\n\n[FORMULA: \\theta_i = \\frac{n_i}{T}]\n\n"
                 "式中 $\\theta_i$ 为直接观测占比（无量纲），$n_i$ 为观测次数，$T$ 为时段总数。\n", encoding="utf-8")
    assert c.main([str(f)]) == 0
    assert "公式健全性闸通过" in capsys.readouterr().out


def test_unicode_greek_in_prose_defines_latex_symbol_without_side_effect():
    """正文「ρref 为参比密度」应能交代公式里的 `\\rho_{ref}`；同时 `\\alpha_T` 与 `α_{T}` 渲染等价，
    不算两种记号（桥接希腊字母时曾连带误伤认可稿 5 处）。真的两种记号仍须拦住。"""
    import check_formula_sanity as c
    text = "[FORMULA: Q_{cor} = Q_{mea} \\sqrt{\\rho_{ref}}]\n\n式中 Qcor 为修正流量、Qmea 为实测流量、ρref 为参比密度。\n"
    assert not [f for f in c.check_symbol_defined(text) if "rho" in f["msg"]]
    same = "[FORMULA: y = \\alpha_T x_{in}]\n\n式中 $α_{T}$ 为温度系数，$x_{in}$ 为输入。\n"
    assert c.check_two_notations(same) == []
    assert c.check_two_notations("[FORMULA: P_{pv}^{meas} = 1]\n\n式中 $P_{pv,meas}$ 为实测值。\n")
