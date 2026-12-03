"""数值复算闸测试。

回归基线用的是**真实翻车数据**：交付的第一份交底书里备用裕度算错、煤机成本少除 1000、
气机热耗高 40 倍。这些是外部审计复算出来的，写后闸完全看不见。
"""
import json
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import check_numeric_consistency as cnc  # noqa: E402

CONSTS = {"C_avail": 9450, "T_in": 620, "R0": 0.12, "alpha": 12}


def _ledger(samples, expr="(C_avail + T_in - NL) / NL", tol=0.005, **extra):
    return {"常量": CONSTS,
            "校验项": [{"名称": "备用裕度", "表达式": expr, "容差": tol,
                        "样本": samples, **extra}]}


def test_correct_value_passes():
    assert cnc.check(_ledger([{"入": {"NL": 5480}, "值": 0.838}])) == []


def test_the_actual_shipped_error_is_caught():
    """真实翻车：18:30 净负荷 8260 时我写了 0.099，实算 0.219。"""
    errs = cnc.check(_ledger([{"入": {"NL": 8260}, "值": 0.099, "出处": "18:30"}]))
    assert errs and "18:30" in errs[0]
    assert "0.099" in errs[0] and "0.219" in errs[0]


def test_all_three_bad_rows_are_caught():
    """当时六行错了三行——闸门要把三行都点出来。"""
    errs = cnc.check(_ledger([
        {"入": {"NL": 5480}, "值": 0.836, "出处": "03:00"},   # 对
        {"入": {"NL": 6120}, "值": 0.644, "出处": "10:15"},   # 对
        {"入": {"NL": 8260}, "值": 0.099, "出处": "18:30"},   # 错
        {"入": {"NL": 8610}, "值": 0.055, "出处": "19:45"},   # 错
        {"入": {"NL": 7040}, "值": 0.290, "出处": "22:00"},   # 错
    ]))
    assert len(errs) == 3
    for t in ("18:30", "19:45", "22:00"):
        assert any(t in e for e in errs)


def test_sigmoid_mapping_is_checked():
    """紧张度也要能复算——当时六行里五行与公式对不上。"""
    led = {"常量": CONSTS, "校验项": [{
        "名称": "供需紧张度", "表达式": "1/(1+exp(alpha*(R - R0)))", "容差": 0.03,
        "样本": [{"入": {"R": 0.219}, "值": 0.57, "出处": "18:30"}]}]}
    errs = cnc.check(led)
    assert errs and "0.57" in errs[0]


def test_unit_error_caught_by_range():
    """煤机公式少除 1000：复算 0.2578 元/兆瓦时，落在声称区间 210~400 之外。"""
    led = {"常量": {"P_coal": 865, "b": 298}, "校验项": [{
        "名称": "煤机度电成本", "表达式": "P_coal * b / 1000000", "容差": 5,
        "单位": "元/兆瓦时",
        "样本": [{"入": {}, "区间": [210, 400], "出处": "5.2（2）"}]}]}
    errs = cnc.check(led)
    assert errs and "区间" in errs[0]


def test_correct_unit_passes_range():
    led = {"常量": {"P_coal": 865, "b": 298}, "校验项": [{
        "名称": "煤机度电成本", "表达式": "P_coal * b / 1000", "容差": 5,
        "单位": "元/兆瓦时",
        "样本": [{"入": {}, "区间": [210, 400]}]}]}
    assert cnc.check(led) == []


def test_gas_heat_rate_absurdity_caught_by_range():
    """气机热耗 7.4 m³/kWh 高了约 40 倍，算出 23088 元/兆瓦时。"""
    led = {"常量": {"P_gas": 3.12}, "校验项": [{
        "名称": "气机度电成本", "表达式": "P_gas * HR * 1000", "容差": 5,
        "单位": "元/兆瓦时",
        "样本": [{"入": {"HR": 7.4}, "区间": [300, 600]}]}]}
    errs = cnc.check(led)
    assert errs and "23090" in errs[0].replace("2.309e+04", "23090") or "e+04" in errs[0]


def test_ledger_drift_from_draft_is_caught():
    """台账登记的数字必须真的出现在草稿里，否则台账与正文各说各话。"""
    led = _ledger([{"入": {"NL": 5480}, "值": 0.838, "出处": "03:00"}])
    errs = cnc.check(led, draft_text="正文里根本没有这个数。")
    assert errs and "脱节" in errs[0]


def test_ledger_matching_draft_passes():
    led = _ledger([{"入": {"NL": 5480}, "值": 0.838}])
    assert cnc.check(led, draft_text="备用裕度为 0.838，落入 1 档。") == []


def test_broken_expression_is_reported_not_skipped():
    errs = cnc.check(_ledger([{"入": {"NL": 5480}, "值": 0.8}], expr="(C_avail + ) / NL"))
    assert errs and "无法求值" in errs[0]


def test_safe_eval_rejects_dangerous_expressions():
    for bad in ("__import__('os').system('ls')", "open('/etc/passwd')", "().__class__"):
        try:
            cnc.safe_eval(bad, {})
        except Exception:
            continue
        raise AssertionError(f"危险表达式被求值了: {bad}")


def test_safe_eval_allows_math():
    assert abs(cnc.safe_eval("1/(1+exp(12*(0.219-0.12)))", {}) - 0.2336) < 1e-3


def test_safe_eval_supports_rounding_family():
    """量化/离散档位类实施例离不开取整；缺了会把合法台账判成「表达式无法求值」。"""
    assert cnc.safe_eval("round(x / d)", {"x": 460, "d": 3.5}) == 131
    assert cnc.safe_eval("ceil(t / s) * s", {"t": 27.656, "s": 0.5}) == 28.0
    assert cnc.safe_eval("floor(a)", {"a": 3.9}) == 3


def test_round_is_half_up_not_bankers():
    """专利正文写 round 指工程四舍五入；Python 内建的银行家舍入会给出不同数字。"""
    assert cnc.safe_eval("round(x)", {"x": 0.5}) == 1
    assert cnc.safe_eval("round(x)", {"x": 2.5}) == 3
    assert cnc.safe_eval("round(x)", {"x": -2.5}) == -3


# ---- 误差函数族 ----
# 凡是把「置信水平 ↔ 误告警率 / 达成概率」写成具体的数的实施例都要用到标准正态分布
# 函数。白名单里原先没有它，台账只能塞一串 Abramowitz-Stegun 多项式近似——那串东西
# 本身没人复核得动，等于把该复算的数变成不可复算的数。

def _f(expr, exp, tol=0.05, consts=None):
    return {"常量": consts or {},
            "校验项": [{"名称": "误告警率", "表达式": expr, "容差": tol,
                        "样本": [{"入": {}, "期望": exp}]}]}


def test_erf_is_callable():
    assert cnc.check(_f("100*erf(1/2**0.5)", 68.27, 0.01)) == []


def test_phi_shorthand_matches_erf_form():
    """Phi(x) 与手写的 0.5*(1+erf(x/sqrt(2))) 必须给出同一个数。"""
    assert cnc.check(_f("100*Phi(1.96)", 97.50, 0.01)) == []
    assert cnc.check(_f("100*0.5*(1+erf(1.96/sqrt(2)))", 97.50, 0.01)) == []


def test_two_sided_false_alarm_rate():
    """真实用例：带宽 10%、残差标准差 6.10% 时的双侧误告警率为 10.1%。"""
    assert cnc.check(_f("100*2*Phic(0.10/s)", 10.1, 0.05, {"s": 0.0610})) == []


def test_erf_does_not_open_the_whitelist():
    """加了 erf 不等于放开任意调用——白名单以外的函数仍须报错而不是静默跳过。"""
    errs = cnc.check(_f("__import__('os').getpid()", 1))
    assert errs and "白名单" in errs[0]


# ---------- 单元格锚定：只改表不改正文 ----------
_DRAFT = """### 6.2 判据 [P2]
G7→G8 一档的传播系数 0.2721 明显高于其余各档，逐档结果如下表所示。

[TABLE: 逐档传播系数表]

| 相邻档 | 价格跳变（元/MWh） | 容量宽度（MW） | 传播系数 |
|---|---|---|---|
| G6→G7 | 58.82 | 450 | 0.1307 |
| G7→G8 | 95.24 | 350 | %s |
"""
_LEDGER = {"常量": {"cap_G7": 350}, "常量位置": {"cap_G7": {"表": "传播系数表", "行": "G7→G8", "列": "容量宽度"}},
           "校验项": [{"名称": "kappa_G7", "表达式": "95.24/cap_G7", "容差": 0.0005,
                       "样本": [{"入": {}, "值": 0.2721, "位置": {"表": "传播系数表", "行": "G7→G8", "列": "传播系数"}}]}]}


def test_anchored_cell_catches_table_only_tamper():
    import check_numeric_consistency as c
    ok, n_a, n_l = c.check_anchored(_LEDGER, _DRAFT % "0.2721")
    assert ok == [] and n_a == 2 and n_l == 0
    assert c.check(_LEDGER, _DRAFT % "0.1721") == []          # 旧口径：正文里那句还在，子串照样命中
    errs, _, _ = c.check_anchored(_LEDGER, _DRAFT % "0.1721")
    assert len(errs) == 1 and "0.1721" in errs[0] and "0.2721" in errs[0]


def test_anchored_constant_is_checked_too():
    import check_numeric_consistency as c
    errs, _, _ = c.check_anchored(_LEDGER, (_DRAFT % "0.2721").replace("| 350 |", "| 350000 |"))
    assert any("cap_G7" in e for e in errs)


def test_unresolvable_location_is_an_error_not_a_skip():
    import check_numeric_consistency as c
    bad = {"校验项": [{"名称": "x", "表达式": "1", "样本": [{"值": 1, "位置": {"表": "不存在", "行": "a", "列": "b"}}]}]}
    errs, _, _ = c.check_anchored(bad, _DRAFT % "0.2721")
    assert errs and "位置解析失败" in errs[0]


# ---------- 锚定建议器：suggest_anchors / --suggest-anchors --write ----------
# 32 个历史项目一个位置都没带，手填太繁琐——这里验证脚本能替人找、找不准时不瞎猜。
_SUGGEST_DRAFT = """### 测试用表

[TABLE: 传播系数表]

| 相邻档 | 价格跳变（元/MWh） | 容量宽度（MW） | 传播系数 $\\kappa$（无量纲） |
|---|---|---|---|
| G6→G7 | 58.82 | 450 | 0.1307 |
| G7→G8 | 95.24 | 350 | 0.2721 |

[TABLE: 备用表]

| 机组 | 数值A | 数值B |
|---|---|---|
| G1 | 300 | 300 |
| G5 | 700 | 999 |

[TABLE: 别的表]

| 项目 | 值 |
|---|---|
| 甲 | 700 |
"""


def _suggest_ledger():
    return {
        "常量": {"cX": 12345.0},
        "校验项": [
            {"名称": "kappa_G7", "表达式": "95.24/350", "容差": 0.0005,
             "样本": [{"入": {}, "值": 0.2721, "出处": "无"}]},
            {"名称": "多格值", "表达式": "300", "容差": 0.5,
             "样本": [{"入": {}, "值": 300}]},
            {"名称": "机组G5扩展量", "表达式": "700", "容差": 0.5,
             "样本": [{"入": {}, "值": 700, "出处": "G5相关"}]},
            {"名称": "不在表中值", "表达式": "88888", "容差": 0.5,
             "样本": [{"入": {}, "值": 88888}]},
        ],
    }


def test_suggest_anchors_unique_hit_is_readable_back_by_cell_value():
    """唯一命中生成位置，且这个位置能被 cell_value 原样回读到同一个数。"""
    import check_numeric_consistency as c
    sugg = c.suggest_anchors(_suggest_ledger(), _SUGGEST_DRAFT)
    hit = next(e for e in sugg["建议"] if e["名称"] == "kappa_G7")
    assert hit["依据"] == "唯一命中"
    tables = c.parse_tables(_SUGGEST_DRAFT)
    got, _ = c.cell_value(tables, hit["位置"])
    assert got == 0.2721


def test_suggest_anchors_strips_formula_and_unit_from_column_header():
    """表头「传播系数 $\\kappa$（无量纲）」应收窄成能唯一定位的「传播系数」，
    而不是带着公式记号和括号单位原样进位置字段。"""
    import check_numeric_consistency as c
    sugg = c.suggest_anchors(_suggest_ledger(), _SUGGEST_DRAFT)
    hit = next(e for e in sugg["建议"] if e["名称"] == "kappa_G7")
    assert hit["位置"]["列"] == "传播系数"
    assert "$" not in hit["位置"]["列"] and "（" not in hit["位置"]["列"]


def test_suggest_anchors_does_not_guess_on_multiple_hits():
    """一行两列都是 300，行文字本身消歧不掉——不猜，进歧义清单带全部候选。"""
    import check_numeric_consistency as c
    sugg = c.suggest_anchors(_suggest_ledger(), _SUGGEST_DRAFT)
    assert not any(e["名称"] == "多格值" for e in sugg["建议"])
    amb = next(e for e in sugg["歧义"] if e["名称"] == "多格值")
    assert len(amb["候选"]) == 2
    assert {c_["列"] for c_ in amb["候选"]} == {"数值A", "数值B"}


def test_suggest_anchors_name_based_disambiguation_works():
    """700 在「备用表·G5」与「别的表·甲」都有；名称「机组G5扩展量」含「G5」，
    筛完只剩一个，按名称消歧采用。"""
    import check_numeric_consistency as c
    sugg = c.suggest_anchors(_suggest_ledger(), _SUGGEST_DRAFT)
    hit = next(e for e in sugg["建议"] if e["名称"] == "机组G5扩展量")
    assert hit["依据"] == "按名称消歧"
    assert hit["位置"]["表"] == "备用表" and hit["位置"]["行"] == "G5"


def test_suggest_anchors_value_not_in_any_table_is_not_an_error():
    """值只活在正文叙述里（或干脆没写进草稿）——不算问题，只是列进「不在表中」。"""
    import check_numeric_consistency as c
    sugg = c.suggest_anchors(_suggest_ledger(), _SUGGEST_DRAFT)
    assert not any(e["名称"] == "不在表中值" for e in sugg["建议"])
    assert not any(e["名称"] == "不在表中值" for e in sugg["歧义"])
    assert any(e["名称"] == "不在表中值" and e["值"] == 88888.0 for e in sugg["不在表中"])
    assert any(e["名称"] == "cX" for e in sugg["不在表中"])


def _write_ledger_and_draft(tmp_path):
    """只用无歧义部分（kappa_G7、机组G5扩展量）搭一份可以干净写回的台账。"""
    ledger = {
        "常量": {},
        "校验项": [
            {"名称": "kappa_G7", "表达式": "95.24/350", "容差": 0.0005,
             "样本": [{"入": {}, "值": 0.2721, "出处": "无"}]},
            {"名称": "机组G5扩展量", "表达式": "700", "容差": 0.5,
             "样本": [{"入": {}, "值": 700, "出处": "G5相关"}]},
        ],
    }
    ledger_path = tmp_path / "数值台账.json"
    ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=1), encoding="utf-8")
    draft_path = tmp_path / "06_实施例.md"
    draft_path.write_text(_SUGGEST_DRAFT, encoding="utf-8")
    return ledger_path, draft_path


def test_write_back_passes_check_anchored_and_makes_a_backup(tmp_path):
    import check_numeric_consistency as c
    ledger_path, draft_path = _write_ledger_and_draft(tmp_path)
    original = ledger_path.read_text(encoding="utf-8")

    rc = c.main(["--ledger", str(ledger_path), "--draft", str(draft_path),
                 "--suggest-anchors", "--write"])
    assert rc == 0

    backups = list(tmp_path.glob("数值台账.json.bak_*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == original      # 备份留的是写回前的原文

    written = json.loads(ledger_path.read_text(encoding="utf-8"))
    assert written["校验项"][0]["样本"][0]["位置"] == {
        "表": "传播系数表", "行": "G7→G8", "列": "传播系数"}
    assert written["校验项"][1]["样本"][0]["位置"]["行"] == "G5"

    text = draft_path.read_text(encoding="utf-8")
    errs, anchored, loose = c.check_anchored(written, text)
    assert errs == [] and anchored == 2 and loose == 0


def test_write_back_then_table_tamper_is_caught_end_to_end(tmp_path):
    """端到端：建议器产出的位置写回后，谁把表里的数改了，check_anchored 要拦住。"""
    import check_numeric_consistency as c
    ledger_path, draft_path = _write_ledger_and_draft(tmp_path)

    rc = c.main(["--ledger", str(ledger_path), "--draft", str(draft_path),
                 "--suggest-anchors", "--write"])
    assert rc == 0
    written = json.loads(ledger_path.read_text(encoding="utf-8"))

    tampered = _SUGGEST_DRAFT.replace("| G7→G8 | 95.24 | 350 | 0.2721 |",
                                       "| G7→G8 | 95.24 | 350 | 0.1721 |")
    errs, _, _ = c.check_anchored(written, tampered)
    assert len(errs) == 1 and "0.1721" in errs[0] and "0.2721" in errs[0]


def test_coincidental_unique_hit_is_not_auto_anchored():
    """数值只撞上一格、但名称与那一格对不上号：多半是巧合（实测回归截距 0.16 撞上某机组的加成 0.16）。
    锚错比不锚更糟，这类只列「待确认」，不进可写回的建议。"""
    import check_numeric_consistency as c
    draft = ("结果如下表所示。\n\n[TABLE: 机组次日隐含报价重构表]\n\n| 机组 | 次日策略加成 | 次日隐含报价 |\n|---|---|---|\n"
             "| G7 | 0.16 | 495.75 |\n| G8 | 0.21 | 590.99 |\n")
    ledger = {"常量": {"intercept": 0.16, "bid_G8": 590.99}, "校验项": []}
    got = c.suggest_anchors(ledger, draft)
    assert [e["名称"] for e in got["待确认"]] == ["intercept"]
    assert [e["名称"] for e in got["建议"]] == ["bid_G8"]        # 名称里的 G8 对得上行首格
