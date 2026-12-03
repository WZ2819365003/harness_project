"""数据一致性闸：查"没人登记因而没人发现"的那类数据矛盾。

数值复算闸只查登记在 config/数值台账.json 里的量；本闸不需要登记，
直接从稿子里刨数据关系。三类判据都是实测靠手算才发现的类别。
"""
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import check_example_data as ced  # noqa: E402


def codes(text):
    return [f["code"] for f in ced.check(text)]


# ---------- 合计 vs 分项 ----------

def test_sum_row_mismatch_is_caught():
    text = ("| 资源 | 可调幅度（kW） |\n|---|---|\n"
            "| 空调 | 350 |\n| 储能 | 400 |\n| 合计 | 800 |\n")
    errs = ced.check_sum_rows(text)
    assert [e["code"] for e in errs] == ["sum_mismatch"]
    assert "750" in errs[0]["msg"], errs[0]["msg"]


def test_sum_row_correct_passes():
    text = ("| 资源 | 可调幅度（kW） |\n|---|---|\n"
            "| 空调 | 350 |\n| 储能 | 400 |\n| 合计 | 750 |\n")
    assert ced.check_sum_rows(text) == []


# ---------- 跨表同名量 ----------

def test_cross_table_drift_is_caught():
    text = ("| 资源 | 分配量 |\n|---|---|\n| 北区充电站 | 460 |\n\n正文一段。\n\n"
            "| 资源 | 分配量 |\n|---|---|\n| 北区充电站 | 450 |\n")
    errs = ced.check_cross_tables(text)
    assert [e["code"] for e in errs] == ["table_cross_mismatch"]
    assert "北区充电站" in errs[0]["msg"]


def test_same_entity_same_value_passes():
    text = ("| 资源 | 分配量 |\n|---|---|\n| 北区充电站 | 460 |\n\n正文一段。\n\n"
            "| 资源 | 分配量 |\n|---|---|\n| 北区充电站 | 460 |\n")
    assert ced.check_cross_tables(text) == []


def test_indexed_entities_are_not_conflated():
    """「储能 1」与「储能 2」是两台设备，压成「储能」会误报（实测 4 条）。"""
    text = ("| 资源 | 可调幅度 |\n|---|---|\n| 储能 1 | 400 |\n| 储能 2 | 250 |\n\n段落。\n\n"
            "| 资源 | 可调幅度 |\n|---|---|\n| 储能 1 | 400 |\n| 储能 2 | 250 |\n")
    assert ced.check_cross_tables(text) == []


def test_ranges_and_composite_cells_are_skipped():
    """区间「40~90」与复合文本「东区 203、南区 222」不是同一个量的取值。"""
    text = ("| 参数 | 取值范围 |\n|---|---|\n| 响应时延 | 40~90 |\n\n段落。\n\n"
            "| 参数 | 取值范围 |\n|---|---|\n| 响应时延 | 1~3 |\n")
    assert ced.check_cross_tables(text) == []


def test_duplicate_first_column_uses_composite_key():
    """残差表首列是站点、次列才是资源，只取首列会把两行当成同一个量。"""
    text = ("| 站点 | 资源 | 分配量 |\n|---|---|---|\n"
            "| A 栋 | 空调 | 300 |\n| A 栋 | 储能 1 | 240 |\n")
    assert ced.check_cross_tables(text) == []


# ---------- 图中数值必须有正文来源 ----------

def test_figure_only_value_is_caught():
    """实测出现过模型自编的「参与资源128个」，正文里根本没有这个数。"""
    text = ("园区接入可调资源 8 项，可调幅度合计 2450kW。\n"
            "[IMAGE: 界面。指标卡显示接入资源 128 项、可调幅度 2450kW | 总览界面]\n")
    errs = ced.check_figure_values(text)
    assert [e["code"] for e in errs] == ["figure_only_value"]
    assert "128" in errs[0]["msg"]


def test_figure_values_backed_by_prose_pass():
    text = ("园区接入可调资源 8 项，可调幅度合计 2450kW。\n"
            "[IMAGE: 界面。指标卡显示接入资源 8 项、可调幅度 2450kW | 总览界面]\n")
    assert ced.check_figure_values(text) == []


def test_hex_colors_and_px_are_not_data():
    """`#0B1220` 里的 1220、`1px 描边` 里的 1 是样式参数，不是要锁正文的数据。"""
    text = ("园区接入可调资源 8 项。\n"
            "[IMAGE: 界面。深蓝黑底（近 #0B1220），卡片带 1px 冷色描边，"
            "指标卡显示接入资源 8 项 | 总览界面]\n")
    assert ced.check_figure_values(text) == []


def test_figure_duplicating_table_is_flagged():
    """图声明的表格逐行与稿里某张表一一对应 → 图只是把表换了层皮。"""
    md = (
        "## 6.实施例\n"
        "明细如下表所示。\n\n"
        "[TABLE: 明细表]\n\n"
        "| 序号 | 甲 | 乙 | 丙 |\n"
        "|---|---|---|---|\n"
        "| 1 | 412 | 386 | 254 |\n"
        "| 2 | 508 | 331 | 476 |\n"
        "| 3 | 295 | 147 | 638 |\n\n"
        "界面如下图所示。\n\n"
        "[IMAGE: 界面。某系统明细页真实产品页面观感截图风格，顶部为页签栏，主区为多列数据表格，"
        "表格共三行，逐行数值锁定为：1 / 412 / 386 / 254；2 / 508 / 331 / 476；"
        "3 / 295 / 147 / 638 | 明细界面图]\n"
    )
    codes = {f["code"] for f in ced.check(md)}
    assert "figure_duplicates_table" in codes


def test_figure_with_own_information_passes():
    """图画的是表画不出来的东西（时序），只引用少量关键量 → 不报。"""
    md = (
        "## 6.实施例\n"
        "明细如下表所示。\n\n"
        "[TABLE: 明细表]\n\n"
        "| 序号 | 甲 | 乙 | 丙 |\n"
        "|---|---|---|---|\n"
        "| 1 | 412 | 386 | 254 |\n"
        "| 2 | 508 | 331 | 476 |\n"
        "| 3 | 295 | 147 | 638 |\n\n"
        "时序关系如下图所示。\n\n"
        "[IMAGE: 附图。某系统白底黑线时序关系示意图，横轴为时间，六条时间条依次错开排列，"
        "首条起点标注 412，末条终点标注 638 | 时序关系示意图]\n"
    )
    codes = {f["code"] for f in ced.check(md)}
    assert "figure_duplicates_table" not in codes


def test_figure_with_two_matching_rows_passes():
    """只有两行对应属于正常引用，不判。"""
    md = (
        "## 6.实施例\n"
        "明细如下表所示。\n\n"
        "[TABLE: 明细表]\n\n"
        "| 序号 | 甲 | 乙 | 丙 |\n"
        "|---|---|---|---|\n"
        "| 1 | 412 | 386 | 254 |\n"
        "| 2 | 508 | 331 | 476 |\n"
        "| 3 | 295 | 147 | 638 |\n\n"
        "界面如下图所示。\n\n"
        "[IMAGE: 界面。某系统明细页真实产品页面观感截图风格，主区为多列数据表格，"
        "表格共三行，逐行数值锁定为：1 / 412 / 386 / 254；2 / 508 / 331 / 476；"
        "3 / 999 / 888 / 777 | 明细界面图]\n"
    )
    codes = {f["code"] for f in ced.check(md)}
    assert "figure_duplicates_table" not in codes


# ---------- 表内自洽（不靠台账） ----------
_T = """该节点参与出清的机组共 3 台，各自的容量如下表所示。

[TABLE: 机组容量表]

| 机组 | 容量上限（MW） |
|---|---|
| G1 | 300 |
| G2 | 400 |
| G3 | %s |

逐机组结果如下表所示。

[TABLE: 重构表]

| 机组 | 次日报价 | 累计容量上界 |
|---|---|---|
| G1 | 53.93 | 300 |
| G2 | 130.65 | 700 |
| G3 | 197.81 | 1200 |
"""


def test_cumulative_column_must_match_its_parts():
    import check_example_data as c
    assert [f["code"] for f in c.check_cumulative_columns(_T % "500")] == []
    got = c.check_cumulative_columns(_T % "500000")
    assert got and got[0]["code"] == "cumulative_mismatch" and "G3" in got[0]["msg"]


def test_declared_count_must_match_rows():
    import check_example_data as c
    assert c.check_declared_row_count(_T % "500") == []
    assert c.check_declared_row_count((_T % "500").replace("| G2 | 400 |\n", ""))[0]["code"] == "row_count_mismatch"
    # 一句里报了几个数、或个数大到不可能逐行列，都不判——回放历史认可稿时误伤过 5 处
    multi = "论点 3 个、缺陷 4 条，认领关系共 5 项，如下表所示。\n\n[TABLE: x]\n\n| a | b |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |\n"
    assert c.check_declared_row_count(multi) == []
