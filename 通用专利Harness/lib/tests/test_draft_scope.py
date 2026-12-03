import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import check_draft_scope as cds  # noqa: E402
from conftest import make_cfg  # noqa: E402

CFG = make_cfg(n_pillars=3)


def codes(text, stage="text", cfg=CFG):
    return {f["code"] for f in cds.check(text, stage=stage, cfg=cfg)}


GOOD_CH5 = """## 5.技术方案
### 5.1 空调负荷热-电耦合可调能力建模方法 [P1]
#### （1）多类型空调资源统一参数映射 [P1-1]
针对水冷、风冷、多联机及冰蓄冷四类资源在通信协议上的差异，本步骤建立统一参数映射框架。
输入为各资源的实时有功功率P(t)、冷冻水出回水温度、额定功率Prated，采集周期40秒。
处理过程分三步：①按资源类型读取原始参数并归一化量纲；②将异构参数映射至统一建模变量空间；
③对缺测点按最近有效值补齐。其中归一化系数取值范围为0.6~1.0。
输出为统一变量空间下的资源参数向量，供下一步热响应建模消费。
区别于现有技术按单一机型分别建模的做法，本方法以统一变量空间承载四类异构资源。
"""


def test_good_ch5_block_passes():
    assert codes(GOOD_CH5) == set()


def test_feature_listing_is_flagged():
    bad = GOOD_CH5 + "本模块支持数据采集、支持指令下发、支持状态回传、支持异常告警。\n"
    assert "feature_listing" in codes(bad)


def test_banned_word_is_flagged():
    bad = GOOD_CH5 + "本方法是目前最佳的解决方案。\n"
    assert "banned_words" in codes(bad)


def test_bid_tone_is_flagged():
    bad = GOOD_CH5 + "本方案满足招标要求，响应全部技术指标。\n"
    assert "banned_words" in codes(bad)


def test_ch5_without_processing_detail_is_flagged():
    bad = """## 5.技术方案
### 5.1 建模方法 [P1]
#### （1）参数映射 [P1-1]
本步骤通过先进的智能算法对各类资源进行统一处理，实现精准的参数映射，提升系统整体性能。
区别于现有技术，本方法更加高效。
"""
    assert "ch5_not_reproducible" in codes(bad)


def test_ch5_without_difference_statement_is_flagged():
    bad = GOOD_CH5.replace(
        "区别于现有技术按单一机型分别建模的做法，本方法以统一变量空间承载四类异构资源。\n", ""
    )
    assert "ch5_no_difference" in codes(bad)


def test_ch5_formula_satisfies_processing_requirement():
    ok = """## 5.技术方案
### 5.1 建模方法 [P1]
#### （1）功率边界反推 [P1-1]
本步骤解决静态参数无法反映动态可调容量的问题。输入为室温T(t)、设定温度Tset与热惯性τ，采集周期40秒。
功率调节边界由热动态方程反推得到：Pmax(t) = Prated × (Tmax - T(t)) / (τ × COP)，其中τ取值范围0.008~0.018。
输出为该时刻的功率上下边界，供可调容量求解消费。
区别于现有技术以额定功率为上限的做法，本方法的边界随室温与热惯性动态变化。
"""
    assert "ch5_not_reproducible" not in codes(ok)


def test_template_prefix_repetition_is_flagged():
    bad = "## 5.技术方案\n" + "".join(
        f"在系统设计上，本模块完成第{i}项工作，并输出相应结果供下游使用。\n\n" for i in range(3)
    )
    assert "template_prefix" in codes(bad)


def test_ch6_without_table_is_flagged():
    bad = """## 6.实施例
### 6.1 建模实施 [P1]
本次参与响应的资源共247个，涵盖四类空调类型，系统完成标准化接入。
"""
    assert "ch6_no_table" in codes(bad)


def test_ch6_with_table_passes():
    ok = """## 6.实施例
### 6.1 建模实施 [P1]
本次参与响应的资源共247个，涵盖四类空调类型，接入情况如下表所示。
[TABLE: 参与调控响应的资源接入情况统计表]

| 类型 | 数量 |
|---|---|
| 水冷 | 58 |
"""
    assert "ch6_no_table" not in codes(ok)


def test_ch7_item_count_must_match_pillar_count():
    bad = """## 7.发明效果
本发明取得了良好的技术效果。
一是实现了可调能力的动态量化，相比静态评估方式精度明显提升。
二是实现了目标的精细化分解，相比按功率比例均摊显著降低了扰动。
"""
    assert "ch7_pillar_mismatch" in codes(bad)


def test_image_marker_in_text_stage_is_flagged():
    """两阶段不可倒：第一阶段禁止用图撑篇幅。"""
    bad = GOOD_CH5 + "[IMAGE: 流程图。白底黑线方法流程示意图，纵向三阶段串联 | 建模流程图]\n"
    assert "image_in_text_stage" in codes(bad)


# ---------- visual 阶段 ----------

VISUAL_OK = """## 5.技术方案
### 5.1 建模方法 [P1]
本方法整体分三个阶段实现，其计算流程如下图所示。
[IMAGE: 流程图。白底黑线方法流程示意图，纵向三阶段串联：统一参数映射到功率边界反推再到可调容量求解 | 建模方法流程图]

各类型资源的核心映射参数如下表所示。
[TABLE: 多类型资源统一参数映射表]

| 类型 | 参数 |
|---|---|
| 水冷 | P(t) |
"""


def test_visual_stage_accepts_well_paced_draft():
    assert codes(VISUAL_OK, stage="visual") == set()


def test_adjacent_visuals_without_prose_is_flagged():
    bad = """## 5.技术方案
### 5.1 建模方法 [P1]
本方法整体分三个阶段实现，其计算流程如下图所示。
[IMAGE: 流程图。白底黑线方法流程示意图，纵向三阶段串联 | 建模方法流程图]
[TABLE: 多类型资源统一参数映射表]

| 类型 | 参数 |
|---|---|
| 水冷 | P(t) |
"""
    assert "adjacent_visuals_no_prose" in codes(bad, stage="visual")


def test_figure_without_lead_in_sentence_is_flagged():
    bad = """## 5.技术方案
### 5.1 建模方法 [P1]
本方法建立统一参数映射框架，覆盖四类异构资源的接入需求。
[IMAGE: 流程图。白底黑线方法流程示意图，纵向三阶段串联 | 建模方法流程图]
"""
    assert "visual_no_lead_in" in codes(bad, stage="visual")


def test_interface_paradigm_in_chapter5_is_flagged():
    bad = """## 5.技术方案
### 5.1 建模方法 [P1]
本方法的实现界面如下图所示。
[IMAGE: 实况图。深色科技风数据大屏，顶部KPI指标卡，中央为驾驶舱看板 | 建模界面]
"""
    assert "wrong_paradigm_by_chapter" in codes(bad, stage="visual")


def test_interface_paradigm_in_chapter6_is_allowed():
    ok = """## 6.实施例
### 6.1 建模实施 [P1]
本次响应的资源接入情况如下表所示。
[TABLE: 资源接入统计表]

| 类型 | 数量 |
|---|---|
| 水冷 | 58 |

系统驾驶舱首页如下图所示。
[IMAGE: 界面示意图。调控系统驾驶舱版面示意图，顶部四个指标卡显示接入总量47625个 | 驾驶舱首页]
"""
    assert "wrong_paradigm_by_chapter" not in codes(ok, stage="visual")


def test_short_prompt_is_flagged():
    bad = """## 5.技术方案
### 5.1 建模方法 [P1]
本方法的流程如下图所示。
[IMAGE: 流程图。建模流程 | 建模方法流程图]
"""
    assert "prompt_too_short" in codes(bad, stage="visual")


def test_svg_asset_is_forbidden():
    bad = """## 5.技术方案
### 5.1 建模方法 [P1]
本方法的流程如下图所示。
[IMAGE_ASSET: 素材库/流程图.svg | 建模流程图]
"""
    assert "svg_asset_forbidden" in codes(bad, stage="visual")


def test_inline_svg_is_forbidden():
    bad = """## 5.技术方案
<svg width="100" height="100"><path d="M0 0L10 10"/></svg>
"""
    assert "svg_asset_forbidden" in codes(bad, stage="final")


def test_programmatic_patent_figure_prompt_is_forbidden():
    bad = """## 5.技术方案
### 5.1 建模方法 [P1]
本方法的流程如下图所示。
[IMAGE: 附图。使用Graphviz程序绘图生成白底黑线三阶段流程，并标出各阶段输入输出 | 建模流程图]
"""
    assert "programmatic_patent_figure_forbidden" in codes(bad, stage="visual")


def test_bare_suoshi_no_longer_counts_as_lead_in():
    """原先兜底的裸「所示」太宽——"如上所示"这类也能蒙混过关。"""
    bad = """## 5.技术方案
### 5.1 建模方法 [P1]
本方法的三个阶段已如上所示，不再赘述。
[IMAGE: 流程图。白底黑线方法流程图，纵向三阶段依次串联并标注各阶段输出物 | 建模流程图]
"""
    assert "visual_no_lead_in" in codes(bad, stage="visual")


def test_proper_lead_in_still_passes():
    ok = """## 5.技术方案
### 5.1 建模方法 [P1]
本方法整体分三个阶段实现，其计算流程如下图所示。
[IMAGE: 流程图。白底黑线方法流程图，纵向三阶段依次串联并标注各阶段输出物 | 建模流程图]
"""
    assert "visual_no_lead_in" not in codes(ok, stage="visual")


def test_ch6_pillar_without_table_is_flagged():
    """6.1 放一张表、6.2 空写也能过——codex 复现的过松判据。"""
    bad = """## 6.实施例
### 6.1 甲方法实施 [P1]
本次接入情况如下表所示。
[TABLE: 接入统计表]

| 类型 | 数量 |
|---|---|
| 甲 | 58 |

### 6.2 乙方法实施 [P2]
本节只写了一段话，没有任何数据表，说明不了规模。
"""
    assert "ch6_pillar_no_table" in codes(bad)


def test_ch6_every_pillar_with_table_passes():
    ok = """## 6.实施例
### 6.1 甲方法实施 [P1]
接入情况如下表所示。
[TABLE: 甲表]

| 类型 | 数量 |
|---|---|
| 甲 | 58 |

### 6.2 乙方法实施 [P2]
分解结果如下表所示。
[TABLE: 乙表]

| 类型 | 数量 |
|---|---|
| 乙 | 41 |
"""
    assert "ch6_pillar_no_table" not in codes(ok)


def test_ch7_item_without_mechanism_or_comparison_is_flagged():
    bad = """## 7.发明效果
本发明取得了良好的技术效果。
一是显著提升了系统的整体智能化水平与运行效率，效果十分明显，达到了预期的建设目标要求。
二是显著提升了系统的响应能力与稳定程度，效果同样明显，满足了实际运行的各项需要。
三是显著提升了系统的可靠程度与经济效益，效果也很明显，为后续推广奠定了良好基础。
"""
    assert "ch7_item_thin" in codes(bad)


def test_ch7_item_with_mechanism_and_comparison_passes():
    ok = """## 7.发明效果
本发明取得了良好的技术效果。
一是实现了工况的动态辨识。通过以运行数据在线拟合特性曲线，系统把静态数值转为动态数值。相比依据铭牌参数的传统做法，估算偏差明显收窄。
二是实现了接口的机理化提升。通过把净负荷转化为无量纲紧张度，模型学习任务被压缩。相比直接拼接特征的传统接口，样本需求下降。
三是实现了误差的事前抑制。通过按档位辨识传递灵敏度，系统在输出前扣除传递项。相比事后修正残差的传统方式，精度衰减放缓。
"""
    assert "ch7_item_thin" not in codes(ok)


# ---------- 界面版面雷同（实测踩坑：范式只给一个模板，填两遍必雷同）----------

_UI_A = ("[IMAGE: 界面示意图。某系统总览界面版面示意图，顶部为标题栏与五个导航页签，"
         "其下一行四个指标卡分别显示接入总量2000台、可调容量48600千瓦，"
         "中央主区为区域分布地图，左侧为类型构成饼图，右侧为事件列表，"
         "底部为明细表格区列出编号与容量字段 | 总览界面]")
_UI_SAME = ("[IMAGE: 界面示意图。某系统效果对比界面版面示意图，顶部为标题栏与三个指标卡，"
            "中央主区为两组柱状图对比，左侧为误差分布图，右侧为统计列表，"
            "底部为对比表格区列出前后数值字段 | 对比界面]")
_UI_DIFF = ("[IMAGE: 界面示意图。某系统效果对比诊断界面版面示意图，主体为左右两栏对照布局，"
            "左栏为未启用时的柱状图，右栏为启用后的同类图表，两栏之间以竖线分隔"
            "并在中部标注差值，底部为差异明细表格区 | 对比诊断界面]")


def _ui_draft(second):
    return ("## 6.实施例\n### 6.1 甲实施 [P1]\n系统总览如下图所示。\n" + _UI_A +
            "\n\n本次接入情况如下表所示。\n[TABLE: 接入表]\n\n| A | B |\n|---|---|\n| 1 | 2 |\n"
            "\n### 6.2 乙实施 [P2]\n效果对比如下图所示。\n" + second +
            "\n\n对比结果如下表所示。\n[TABLE: 对比表]\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")


def test_duplicate_interface_layout_is_flagged():
    """两张界面图共用同一版面骨架——你写的两张就是这个毛病。"""
    assert "interface_layout_duplicated" in codes(_ui_draft(_UI_SAME), stage="visual")


def test_different_interface_archetype_passes():
    """换用另一种版面原型（左右两栏对照）就不该报。"""
    assert "interface_layout_duplicated" not in codes(_ui_draft(_UI_DIFF), stage="visual")


def test_single_interface_image_never_flagged():
    one = ("## 6.实施例\n### 6.1 甲实施 [P1]\n系统总览如下图所示。\n" + _UI_A +
           "\n\n接入情况如下表所示。\n[TABLE: 接入表]\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
    assert "interface_layout_duplicated" not in codes(one, stage="visual")


# ---------- 数字写法规范（范例一律阿拉伯数字，"二乘二"是自造写法）----------

def test_chinese_number_for_dimension_is_flagged():
    bad = GOOD_CH5 + "每个台区提供二乘二共四个格点数据。\n"
    assert "cn_number_misuse" in codes(bad)


def test_chinese_percentage_is_flagged():
    bad = GOOD_CH5 + "相对误差不超过百分之五。\n"
    assert "cn_number_misuse" in codes(bad)


def test_arabic_form_passes():
    ok = GOOD_CH5 + "每个台区提供 2×2 共 4 个格点，相对误差不超过 5%，温度取 35℃。\n"
    assert "cn_number_misuse" not in codes(ok)


def test_semantic_counting_in_chinese_still_allowed():
    """"三个阶段""两条通道"是语义性计数，范例本身就这么写，不该报。"""
    ok = GOOD_CH5 + "本方法分三个阶段实现，接口层由两条通道并行构成。\n"
    assert "cn_number_misuse" not in codes(ok)


def test_final_stage_skips_two_phase_image_check():
    """成稿已回填图，用 final 档不该报"第一阶段禁图"——那判据只对一阶段草稿有意义。"""
    done = GOOD_CH5 + "\n流程如下图所示。\n[IMAGE_ASSET: 素材库/a.png | 建模流程图]\n"
    assert "image_in_text_stage" not in codes(done, stage="final")
    assert "image_in_text_stage" in codes(done, stage="text")


def test_final_stage_still_runs_text_judgements():
    bad = GOOD_CH5 + "本方法是目前最佳的方案。\n"
    assert "banned_words" in codes(bad, stage="final")


def test_heading_level_wrong_is_caught():
    """标题层级错位：`# 5.技术方案` + `## 5.1 …` 会让 `## 5.1` 被当成第 5 章，
    章标题被最后一个 5.x 覆盖，Word 大纲级别一并错乱。两道大纲闸验不出这类错。"""
    text = ("# 5.技术方案\n正文一段。\n"
            "## 5.1 某某方法 [P1]\n正文一段。\n"
            "### （1）某小点 [P1-1]\n正文一段。\n")
    codes = {f["code"] for f in cds._check_heading_levels(text)}
    assert codes == {"heading_level_wrong"}
    assert len(cds._check_heading_levels(text)) == 3, "三级标题各报一条"


def test_correct_heading_levels_pass():
    text = ("## 5.技术方案\n正文。\n"
            "### 5.1 某某方法 [P1]\n正文。\n"
            "#### （1）某小点 [P1-1]\n正文。\n")
    assert cds._check_heading_levels(text) == []


def test_formula_operator_index_must_be_explained():
    r"""`\sum_{i \in S_k}` 之后若不交代 i 与 S_k，代理师读不出求和范围。"""
    text = ("公式如下：\n"
            "[FORMULA: e_{k} = D_{k} - \\sum_{i \\in S_{k}} \\Delta P_{i}]\n"
            "且层间借调开关开启时，缺额向时长要求更宽的相邻层借调。\n")
    codes = {f["code"] for f in cds._check_formula_legend(text)}
    assert codes == {"formula_index_undefined"}


def test_formula_with_legend_passes():
    text = ("公式如下：\n"
            "[FORMULA: x_{i} = \\min ( \\Delta P_{i} , D_{k} - \\sum_{m \\prec i} x_{m} )]\n"
            "其中 m ≺ i 表示排序在 i 之前的资源。\n")
    assert cds._check_formula_legend(text) == []


def test_formula_without_operator_subscript_is_not_checked():
    """整条公式的全部符号不做检查——噪声太大，只查算子下标里的指标。"""
    text = ("由下式计算：\n[FORMULA: Q(t) = \\eta_{cop} \\cdot P(t)]\n无关的下一段。\n")
    assert cds._check_formula_legend(text) == []


def _iface(name, prompt):
    return f"[IMAGE: 界面。{prompt} | {name}]\n"


def test_interface_chrome_duplication_is_caught():
    """换了版面原型但外框还是同一套（左导航+指标卡+表格），出图仍然雷同。"""
    text = (_iface("总览界面",
                   "真实产品页面观感的平台总览页截图风格，左侧为深色竖向导航栏，"
                   "主区顶部为四个数据卡片，页面下半为多列数据表格，至少 8 行")
            + "中间一段正文。\n"
            + _iface("诊断界面",
                     "真实产品页面观感的平台诊断页截图风格，左侧为深色竖向导航栏，"
                     "顶部为三个指标卡，页面下半为多列数据表格，至少 8 行"))
    codes = {f["code"] for f in cds._check_interface_chrome(cds.shots_chrome(text))}
    assert codes == {"interface_chrome_duplicated"}


def test_interface_chrome_must_be_declared():
    """不声明外框，模型会补成默认驾驶舱——实测第二张图没写导航，
    出图自作主张加了与第一张相同的左侧深色导航，两张外框撞了 3 项。"""
    text = (_iface("总览界面",
                   "真实产品页面观感的平台总览页截图风格，左侧为深色竖向导航栏，"
                   "主区顶部为四个数据卡片，页面下半为多列数据表格")
            + "中间一段正文。\n"
            + _iface("诊断界面",
                     "真实产品页面观感的平台诊断页截图风格，顶部为面包屑与三个指标卡，"
                     "主区为左右两栏对照卡片"))
    res = cds._check_interface_chrome(cds.shots_chrome(text))
    assert {f["code"] for f in res} == {"interface_chrome_undeclared"}
    assert "诊断界面" in res[0]["msg"] and "导航形态" in res[0]["msg"]


def test_interface_chrome_differentiated_passes():
    """A（左导航+指标卡+表格）与 F（无导航+无指标卡+时间线）三项全不同。"""
    text = (_iface("总览界面",
                   "真实产品页面观感的平台总览页截图风格，左侧为深色竖向导航栏，"
                   "主区顶部为四个数据卡片，页面下半为多列数据表格，至少 8 行")
            + "中间一段正文。\n"
            + _iface("执行流水界面",
                     "真实产品页面观感的平台执行流水页截图风格，无导航，"
                     "主区为纵向时间线，每个事件处以圆点标记"))
    assert cds.shots_chrome(text)[0][2] == ("左侧竖导航", "有指标卡", "表格为主")
    assert cds._check_interface_chrome(cds.shots_chrome(text)) == []


def test_chrome_negation_is_understood():
    """「无左侧导航栏，顶部为一行横向页签栏」= 顶部导航，不是"有左导航"也不是"无导航"。

    只做子串匹配会命中"左侧导航栏"判成有左导航；见否定就一律判无，
    又会把"换了导航形态"误判成"没有导航"。两种错都会让外框闸失真。
    """
    p = ("真实产品页面观感的诊断页截图风格，页面无左侧导航栏，"
         "顶部为一行横向页签栏与时间范围选择器；页签栏下方为三个数据卡片；"
         "主区为左右两栏对照卡片")
    assert cds._chrome_of(p) == ("顶部横导航", "有指标卡", "左右两栏对照")


def test_chrome_all_negated():
    p = ("真实产品页面观感的执行流水页截图风格，页面无左侧导航栏、无任何指标卡，"
         "主区为一条纵向时间线")
    assert cds._chrome_of(p) == ("无导航", "无指标卡", "时间线为主")


def test_chrome_positive_left_nav_still_detected():
    p = "真实产品页面观感的总览页截图风格，左侧为深色竖向导航栏，主区顶部为四个数据卡片，下半为明细表格"
    assert cds._chrome_of(p) == ("左侧竖导航", "有指标卡", "表格为主")


def test_formula_legend_matches_inline_math_form():
    r"""正文里的符号可以写成行内公式 `$S_k$`，闸要能认出它就是 Sk。

    实测：给正文变量套上 `$…$` 之后，这条闸立刻把 4 处已解释的符号误报成未解释。
    """
    text = ("公式如下：\n"
            "[FORMULA: e_{k} = D_{k} - \\sum_{i \\in S_{k}} \\Delta P_{i}]\n"
            "其中 $k$ 为分层序号，$S_k$ 为该层的合格资源集合，$i$ 遍历该集合。\n")
    assert cds._check_formula_legend(text) == []


def test_effect_figure_must_not_be_interface_style():
    """效果说明用界面图会让页签、面包屑、指标卡占掉大半版面，对比被挤在中间。"""
    text = ("[IMAGE: 界面。真实产品页面观感的效果诊断页截图风格，顶部为页签栏与三个指标卡，"
            "主区为左右两栏对照 | 调控执行效果分析界面]\n")
    codes = {f["code"] for f in cds._check_effect_uses_chart(text)}
    assert codes == {"effect_should_be_chart"}


def test_effect_figure_as_chart_passes():
    text = ("[IMAGE: 附图。白底数据对比图，左右并排两幅同尺度折线图，无任何页面外壳与导航元素，"
            "横轴为 0 至 60 分钟带刻度标签 | 两种方法削减功率对照图]\n")
    assert cds._check_effect_uses_chart(text) == []


def test_non_effect_interface_figure_is_untouched():
    text = ("[IMAGE: 界面。真实产品页面观感的平台总览页截图风格，左侧为深色竖向导航栏 | 运行监视界面]\n")
    assert cds._check_effect_uses_chart(text) == []


def test_cn_numeral_with_unit_is_caught():
    """中文数字 + 计量单位。原判据只列了几个固定短语，
    「二米温度」「十米风速」「十五分钟累计降水」全部漏网（光伏稿实测漏 3 处）。"""
    for s in ("十五分钟累计降水", "二米相对湿度", "十米风向风速",
              "保留十米与百米两层原值", "功率为一千瓦"):
        assert any(p.search(s) for p, _ in cds.CN_NUM_MISUSE), f"漏报：{s}"


def test_cn_numeral_gate_does_not_overfire():
    """两处易错都要防住：
       ① 单位后不能加「非中文」lookahead——中文正文里单位后面本就跟中文；
       ② 数词必须以纯数字字结尾，否则裸写的「千瓦」会被拆成「千」+「瓦」误报。
    """
    for s in ("三个阶段、两条通道、四类约束", "装机容量20至480千瓦", "平滑项取1.0瓦每平方米",
              "十分重要的一步", "按三次样条插值加密", "采样间隔 15min、高度 10m",
              "统一参数映射框架", "第三步骤中依次执行", "风速2.4米每秒"):
        assert not any(p.search(s) for p, _ in cds.CN_NUM_MISUSE), f"误报：{s}"


def test_raw_symbol_notation_is_caught():
    """七类漏法各来一条——旧判据按「基符+下标」的结构匹配，这些全部漏网，
    用户在第五份稿子里一次抓出四种。"""
    cases = {
        "P_pv_meas": "多层下划线",
        "c_i^om": "带上标",
        "dθ_out/dt": "前面紧挨拉丁字母 d",
        "F^{-1}": "只有上标没有下标",
        "x̂_net(t)": "基符带组合重音",
        "q'_τ(t)": "撇号 + 希腊字母下标",
        "Ṗ_pv": "点重音",
        "W̄": "只有重音、无上下标",
        "8640^{-1}": "数字开头",
        "S′k": "撇号后跟字母而非下标",
        "e^{-j2\\pi fn/N}|^{2}": "整段 LaTeX",
    }
    for s, why in cases.items():
        assert cds._check_raw_symbols(s), f"漏报（{why}）：{s}"


def test_raw_symbol_gate_does_not_overfire():
    """已套行内公式的、公式标记里的、以及正常单位、比值、路径不该被报。"""
    for s in ("其中 $P_{pv,meas}$ 为实测出力", "[FORMULA: P_{pv} = \\eta P]",
              "采集周期为 15min、量纲取 kW", "装机容量 480kW、效率 0.95",
              "[IMAGE_ASSET: 素材库/AI生图/08_运行监视界面.png | 运行监视界面]",
              "误差降幅 23.1%，覆盖率 89.6%", "单位为 MW·h/℃", "电价 0.35 元/kWh",
              "分辨率 3km×3km", "辐照度 920W/m²",
              "本方法以「换一台承接」解决", "该值决定聚合体对外的净出力偏差"):
        assert not cds._check_raw_symbols(s), f"误报：{s}"


def test_cn_numeral_scale_labels_are_not_values():
    """「十分钟级」「百兆瓦级」是定性尺度标签，不是量值——
    夹在「小时级、分钟级」中间写成「10min 级」反而不伦不类。"""
    for s in ("时间尺度分别为小时级、十分钟级与分钟级", "百兆瓦级的调节能力", "毫秒级响应"):
        assert not any(p.search(s) for p, _ in cds.CN_NUM_MISUSE), f"误报：{s}"


def test_banned_word_exempt_for_technical_term():
    """「唯一标识」是数据结构术语，不是绝对化宣传用语。

    禁用语清单按宣传口吻收录「唯一」，裸词匹配会把算法类专利几乎必然用到的
    「唯一标识」「唯一性」一并判红，逼着撰写者换成不准确的近义词。
    """
    ok = "每条要求项被赋予在全文范围内的唯一标识，其唯一性由章节路径保证。"
    assert [e for e in cds._check_banned(ok) if "唯一" in e["msg"]] == []


def test_banned_word_still_fires_on_promotional_use():
    """豁免只认紧跟其后的构词——宣传口吻的「唯一」照旧报红。"""
    bad = "本方法是解决该问题的唯一途径。"
    assert [e for e in cds._check_banned(bad) if "唯一" in e["msg"]]


def test_mixed_use_in_one_line_still_fires():
    """同一行里既有术语用法又有宣传用法时，不得整行豁免。"""
    mixed = "该唯一标识使本方法成为唯一可行的方案。"
    assert [e for e in cds._check_banned(mixed) if "唯一" in e["msg"]]


def test_interface_prompt_with_table_must_lock_row_values():
    """声明了表格却不给行值，模型必然自造数字。

    实测：同一批图里凡锁死的数值全对，只说"一张四维对账结果表"而没给行值的，
    生成的表里写着 1248 与 1236，正文写的却是 186 与 185。伪造发生在图像内部，
    `figure_only_value` 查提示词、装配对账查文字，两道闸都看不见。
    """
    bad = ("[IMAGE: 界面。浅色商务风页面，左侧深色竖向导航栏，主区上半部为一张四维"
           "对账结果表，表头为维度、分章侧、整本侧、偏差率与判定 | 对账报告界面图]")
    codes = [e["code"] for e in cds._check_figure_values_unlocked(bad)]
    assert codes == ["figure_table_values_unlocked"]


def test_interface_prompt_with_locked_values_passes():
    ok = ("[IMAGE: 界面。浅色商务风页面，左侧深色竖向导航栏，主区上半部为一张四维"
          "对账结果表，表头为维度、分章侧、整本侧、偏差率与判定，逐行数值锁定为 "
          "标题数 186 185 0.0054 阻断、图数 34 34 0 通过。"
          "图中不得出现上述之外的任何数字 | 对账报告界面图]")
    assert cds._check_figure_values_unlocked(ok) == []


def test_figure_paradigm_without_table_is_not_flagged():
    """附图范式与不含表格的界面图不受这条约束。"""
    a = "[IMAGE: 附图。白底黑线流程图，纵向三阶段串联，框右侧细引线标注输出物 | 流程图]"
    b = ("[IMAGE: 界面。浅色商务风配置页，顶部为页签栏，主区以表单为主，"
         "列出六个参数输入框与两个下拉框 | 参数配置页]")
    assert cds._check_figure_values_unlocked(a) == []
    assert cds._check_figure_values_unlocked(b) == []


def test_unparsable_structure_is_reported_not_silently_passed():
    """没有标题层级的稿子必须报出，而不是打印 ✅。

    绝大多数判据都挂在 `_blocks()` 切出的块上。稿子若用纯文本行写标题，
    切不出块，这些判据一条都不执行而闸照样全绿——实测一整章 3.7 万字符的
    技术方案就是这样连过三轮，直到终审按锚查贯通才暴露。
    """
    plain = ("5.技术方案\n本发明围绕三个核心环节构建技术体系。\n\n"
             "5.1 某某方法\n" + "本方法的核心在于把判定对象换成结构关系。" * 20 + "\n")
    codes = [e["code"] for e in cds._check_structure_parsable(plain)]
    assert codes == ["structure_unparsed"]


def test_proper_headings_pass_structure_check():
    ok = ("## 5.技术方案\n本发明围绕三个核心环节构建技术体系。\n\n"
          "### 5.1 某某方法 [P1]\n" + "本方法的核心在于把判定对象换成结构关系。" * 20 + "\n")
    assert cds._check_structure_parsable(ok) == []


def test_short_single_line_draft_is_not_flagged():
    """发明名称这类单行短稿本来就没有下级标题，不该被拦。"""
    assert cds._check_structure_parsable("一种基于要求项映射的技术标文档自动生成方法\n") == []


def test_param_range_with_unit_on_both_ends_is_recognized():
    """化工习惯把单位贴在区间两端，判据必须认得。

    电类写 `0.008~0.018`（单位提到区间外），化工写 `60℃~80℃`、`5 mol/L~6 mol/L`
    （单位贴在两端）。原正则只认前者，后者的数字与波浪号之间隔着单位而匹配不上，
    一篇参数写得满满当当的工艺稿会被整章判为「无参数取值范围」（实测 5 处）。
    """
    for s in ("温度取 60℃~80℃", "粒径 1 mm~3 mm", "盐酸 5 mol/L~6 mol/L",
              "保温 3 min~8 min", "系数 0.008~0.018", "转速 300 r/min~500 r/min"):
        assert cds.PARAM_RE.search(s), s


def test_param_range_regex_does_not_match_plain_prose():
    """不能宽到把普通行文里的数字也当成参数区间。"""
    for s in ("共 3 个阶段", "分为两类", "第 5 章给出了论证"):
        assert not cds.PARAM_RE.search(s), s


def test_process_patent_ch6_must_not_be_software_screenshots():
    """工艺/装置类的第 6 章实况不能画成软件截图。

    第 6 章要的是"实况"——证明方案真的在现场跑起来了。软件类的现场在屏幕上，
    工艺装置类的现场在物理世界里。范式原先一律把第 6 章定成界面范式（按软件类定的），
    结果一条回收产线的实施例配四张软件截图，代理师看到的是一套管理系统而不是产线。
    """
    two_iface = ("[IMAGE: 界面。浅色商务风页面，顶部为页签栏，主区左右两栏对照 | 记录界面图]\n"
                 "[IMAGE: 界面。浅色商务风页面，左侧深色竖向导航栏，多列数据表格 | 核算界面图]")
    assert [e["code"] for e in cds._check_ch6_paradigm_by_type(two_iface, {"专利类型": "工艺"})] \
        == ["wrong_paradigm_by_type"]
    assert [e["code"] for e in cds._check_ch6_paradigm_by_type(two_iface, {"专利类型": "装置"})] \
        == ["wrong_paradigm_by_type"]


def test_software_patent_ch6_interfaces_are_fine():
    """软件类的第 6 章本来就该配界面图，不受这条约束。"""
    two_iface = ("[IMAGE: 界面。浅色商务风页面，顶部为页签栏，主区左右两栏对照 | 记录界面图]\n"
                 "[IMAGE: 界面。浅色商务风页面，左侧深色竖向导航栏，多列数据表格 | 核算界面图]")
    for pt in ("方法", "系统"):
        assert cds._check_ch6_paradigm_by_type(two_iface, {"专利类型": pt}) == []


def test_process_patent_with_scene_plus_one_interface_passes():
    """实景为主体、另配 1 张记录界面作辅证是允许的。"""
    mixed = ("[IMAGE: 实景。工业现场实景照片观感，不锈钢浸出槽正在搅拌并可见深棕色悬浮液 | 浸出工位实景图]\n"
             "[IMAGE: 界面。浅色商务风页面，顶部为页签栏，主区多列数据表格 | 记录界面图]")
    assert cds._check_ch6_paradigm_by_type(mixed, {"专利类型": "工艺"}) == []


def test_prompt_typo_prone_word():
    """图上要写「阈值」→ 报 prompt_typo_prone_word（点名也拦不住，只能换词）。"""
    md = (
        "## 5.技术方案\n"
        "判据流程如下图所示。\n\n"
        "[IMAGE: 附图。某系统白底黑线判据流程图，纵向三个圆角矩形框依次串联，"
        "第三框前有菱形判断框写指标是否不低于阈值，两条分支标注通过与排除 | 判据流程图]\n"
    )
    cs = codes(md, stage="visual")
    assert "prompt_typo_prone_word" in cs


def test_prompt_typo_guard_clause_is_not_enough():
    """只加一句"必须写作阈值"仍然要报——实测线条流程图照写「阀值」。"""
    md = (
        "## 5.技术方案\n"
        "判据流程如下图所示。\n\n"
        "[IMAGE: 附图。某系统白底黑线判据流程图，纵向三个圆角矩形框依次串联，"
        "第三框前有菱形判断框写指标是否不低于阈值，两条分支标注通过与排除；"
        "图中的阈值二字必须写作阈值，不得写成阀值 | 判据流程图]\n"
    )
    cs = codes(md, stage="visual")
    assert "prompt_typo_prone_word" in cs


def test_prompt_typo_word_substituted():
    """图上改用「限值」就不再报（正文照旧写阈值）。"""
    md = (
        "## 5.技术方案\n"
        "判据流程如下图所示。\n\n"
        "[IMAGE: 附图。某系统白底黑线判据流程图，纵向三个圆角矩形框依次串联，"
        "第三框前有菱形判断框写指标是否不低于限值，两条分支标注通过与排除 | 判据流程图]\n"
    )
    cs = codes(md, stage="visual")
    assert "prompt_typo_prone_word" not in cs


def test_prompt_sublabel_unguarded():
    """括号列要点词却没禁止再展开 → 报 prompt_sublabel_unguarded。"""
    md = (
        "## 5.技术方案\n"
        "整体架构如下图所示。\n\n"
        "[IMAGE: 附图。某系统白底黑线总体架构示意图，横向三段式：左段为对齐模块"
        "（分段建模、不确定度合成、置信度判定），中段为监视模块，右段为仲裁模块，"
        "三段之间用粗箭头串联 | 系统整体架构图]\n"
    )
    cs = codes(md, stage="visual")
    assert "prompt_sublabel_unguarded" in cs


def test_prompt_sublabel_guarded():
    """补了禁止子标签的话就不再报。"""
    md = (
        "## 5.技术方案\n"
        "整体架构如下图所示。\n\n"
        "[IMAGE: 附图。某系统白底黑线总体架构示意图，横向三段式：左段为对齐模块"
        "（分段建模、不确定度合成、置信度判定），中段为监视模块，右段为仲裁模块，"
        "三段之间用粗箭头串联；每个框内只写上面给定的文字，"
        "不得添加任何括号补充说明或子标签 | 系统整体架构图]\n"
    )
    cs = codes(md, stage="visual")
    assert "prompt_sublabel_unguarded" not in cs


def test_lead_in_without_figure_is_flagged():
    """写了「如下图所示」却没插图 → 静默漏图，必须报。"""
    md = (
        "## 5.技术方案\n"
        "本方法的整体路线如下图所示。\n\n"
        "### 5.1 某方法 [P1]\n"
        "正文若干。\n"
    )
    assert "lead_in_without_visual" in codes(md, stage="visual")


def test_lead_in_with_figure_passes():
    """引出句后紧跟图标记则不报。"""
    md = (
        "## 5.技术方案\n"
        "本方法的整体路线如下图所示。\n\n"
        "[IMAGE: 附图。某系统白底黑线技术路线示意图，横向三段式，左段中段右段各用圆角矩形框"
        "并以粗箭头串联，底部一条横向箭头标注数据流向 | 技术路线图]\n"
    )
    assert "lead_in_without_visual" not in codes(md, stage="visual")


def test_lead_in_without_table_is_flagged():
    """表同理。"""
    md = (
        "## 5.技术方案\n"
        "各项参数如下表所示。\n\n"
        "### 5.1 某方法 [P1]\n"
        "正文若干。\n"
    )
    assert "lead_in_without_visual" in codes(md, stage="visual")


def test_prompt_placeholder_label_is_flagged():
    """提示词里的「输出物」是元描述，模型会原样画上去。"""
    md = (
        "## 5.技术方案\n"
        "整体流程如下图所示。\n\n"
        "[IMAGE: 附图。某系统白底黑线方法流程图，横向四个圆角矩形框依次串联，"
        "每框下方各引出一条细引线标注该环节的输出物，末框右侧输出结论 | 方法流程图]\n"
    )
    assert "prompt_placeholder_label" in codes(md, stage="visual")


def test_prompt_named_labels_pass():
    """把占位换成真正要写的名称就不报。"""
    md = (
        "## 5.技术方案\n"
        "整体流程如下图所示。\n\n"
        "[IMAGE: 附图。某系统白底黑线方法流程图，横向四个圆角矩形框依次串联，"
        "四框下方的细引线自左至右依次只写候选清单、四类毛收益、单次循环净收益、"
        "候选动作表，末框右侧输出结论 | 方法流程图]\n"
    )
    assert "prompt_placeholder_label" not in codes(md, stage="visual")


def test_blacklist_substring_in_normal_word_is_exempt():
    """「图例中标注」里的「中标」不是投标串味，不该报。"""
    md = (
        "## 6.实施例\n"
        "分区关系如下图所示。\n\n"
        "[IMAGE: 附图。某系统白底黑线二维散点分区图，图中只画两类散点并各自在图例中标注，"
        "图例文字只能是甲判据与乙判据，两条虚线围出准入区 | 二维散点分区图]\n"
    )
    assert "banned_words" not in codes(md, stage="visual")


def test_blacklist_real_hit_still_flagged():
    """真的串味仍要报。"""
    md = "## 6.实施例\n本次中标后按招标文件执行。\n"
    assert "banned_words" in codes(md)


def test_vague_geometry_is_flagged():
    """只说「依次增大」不给值到位置的映射 → 报。"""
    md = (
        "## 6.实施例\n"
        "偏差水平如下图所示。\n\n"
        "[IMAGE: 附图。某方法白底黑线误差棒图，横轴为四个档位，纵轴为平均绝对偏差，"
        "四根误差棒的长度依次增大，各棒中点分别标注21.6、38.2、187.5 | 误差棒图]\n"
    )
    assert "prompt_vague_geometry" in codes(md, stage="visual")


def test_anchored_geometry_passes():
    """给了「位于纵轴约几成高处」就不报。"""
    md = (
        "## 6.实施例\n"
        "偏差水平如下图所示。\n\n"
        "[IMAGE: 附图。某方法白底黑线误差棒图，横轴为四个档位，纵轴顶端刻度为200，"
        "各棒中点高度与其数值成正比，21.6 位于纵轴约一成高处、187.5 位于约九成高处，"
        "四根误差棒的长度依次增大 | 误差棒图]\n"
    )
    assert "prompt_vague_geometry" not in codes(md, stage="visual")


def test_scene_figure_exempt_from_geometry_rule():
    """实景图写「依次增大」是正常的场景描述，不该按数值图的坐标口径拦。"""
    md = (
        "## 6.实施例\n"
        "样机在试验台上的装机形态如下图所示。\n\n"
        "[IMAGE: 实景。某救援装置样机在模拟破碎面试验台上完成顶撑的实景照片，"
        "画面主体是一台立式液压顶撑杆与其下端的自适应支撑座，正在发生的动作是顶杆伸出到位后棘爪锁死，"
        "三种模拟面型的起伏幅度依次增大，物料为灰白色混凝土碎块与深灰色钢制杆体，侧向自然光"
        " | 样机在模拟破碎面上完成顶撑的实景图]\n"
    )
    cs = codes(md, stage="visual")
    assert "prompt_vague_geometry" not in cs
    assert "prompt_sublabel_unguarded" not in cs


def test_line_figure_still_bound_by_geometry_rule():
    """附图仍受「值→位置」约束。"""
    md = (
        "## 6.实施例\n"
        "偏差水平如下图所示。\n\n"
        "[IMAGE: 附图。某方法白底黑线误差棒图，横轴为四个档位，纵轴为平均绝对偏差，"
        "四根误差棒的长度依次增大，各棒中点分别标注21.6、38.2、187.5 | 误差棒图]\n"
    )
    assert "prompt_vague_geometry" in codes(md, stage="visual")


# ───────────── 实景图不得被当成界面图（否定式提及「界面」）
# 回归基线是真实误报：装置类稿的实景提示词几乎都要写一句免责——
# 「画面中不出现软件界面、人物面孔与厂名品牌」——这句里的「界面」二字被关键词
# 匹配吃掉，三张实景图全被判成界面图并要求声明导航形态与主区结构。
# 判据只能看类型标记，不能看提示词里有没有出现这两个字。

_SCENE = ("## 6.实施例\n设备形态如下图所示。\n"
          "[IMAGE: 实景。真实照片观感的设备特写：管道周向排列八只银灰色储气瓶，"
          "以卡箍固定于管体外壁，车间照明、浅景深、背景虚化。"
          "画面中不出现软件界面、人物面孔与任何厂名品牌文字。 | 消波段喷射组件实景]\n")


def test_scene_prompt_mentioning_interface_negatively_is_not_an_interface_shot():
    from check_draft_scope import check
    codes = [f["code"] for f in check(_SCENE, stage="visual")]
    assert "interface_chrome_undeclared" not in codes
    assert "interface_layout_duplicated" not in codes


def test_two_scene_shots_do_not_trigger_chrome_duplication():
    from check_draft_scope import check
    text = _SCENE + ("另一处如下图所示。\n"
                     "[IMAGE: 实景。真实照片观感的设备特写：管道周向排列六只白色储粉罐，"
                     "罐体下部经法兰与喷射器连接，车间照明、浅景深。"
                     "画面中不出现软件界面与厂名品牌文字。 | 抑爆段喷射器实景]\n")
    codes = [f["code"] for f in check(text, stage="visual")]
    assert "interface_chrome_duplicated" not in codes


def test_real_interface_shot_still_requires_chrome_declaration():
    """修误报不能把闸修哑：真正的界面图仍须声明外框。"""
    from check_draft_scope import check
    text = ("## 6.实施例\n界面如下图所示。\n"
            "[IMAGE: 界面。真实产品页面观感的监控看板截图风格，主区为一张大幅曲线图，"
            "配色为企业蓝。 | 运行监视看板]\n")
    codes = [f["code"] for f in check(text, stage="visual")]
    assert "interface_chrome_undeclared" in codes


def test_decision_box_side_hung_is_flagged():
    """交付稿栽过的原句：主链五框依次直连，判断框挂在第二框下方 → 判断框被绕过。"""
    md = (
        "## 5.技术方案\n"
        "归集流程如下图所示。\n\n"
        "[IMAGE: 附图。白底黑线流程图。横向自左向右五个圆角框，依次写取请求级记录、"
        "按预填解码分两通道计数、预填乘每token能耗、解码按平均批量取能耗相乘、"
        "两通道相加得IT功率，相邻框用向右细箭头连接。第二个框下方一个菱形判断框写请求是否跨时段，"
        "是分支向下接一框写按生成时刻分摊到各时段，否分支向右回主链，箭头旁标是与否"
        " | 双通道计量流程图]\n"
    )
    assert "prompt_decision_bypassed" in codes(md, stage="visual")


def test_decision_box_in_chain_passes():
    """主链在判断框处断开、两支再汇合 → 放行。"""
    md = (
        "## 5.技术方案\n"
        "归集流程如下图所示。\n\n"
        "[IMAGE: 附图。白底黑线流程图。横向自左向右四个圆角框，依次写取请求级记录、"
        "按预填解码分两通道计数、预填乘每token能耗、两通道相加得IT功率，相邻框用向右细箭头连接。"
        "第二个框的箭头先进入一个菱形判断框写请求是否跨时段，其是分支接一框写按生成时刻分摊到各时段后"
        "汇入第三个框，其否分支直接汇入第三个框，箭头旁标是与否 | 双通道计量流程图]\n"
    )
    assert "prompt_decision_bypassed" not in codes(md, stage="visual")


def test_decision_box_without_chain_declaration_passes():
    """没声明主链依次直连的（单支流程），不在本规则射程内。"""
    md = (
        "## 5.技术方案\n"
        "判据流程如下图所示。\n\n"
        "[IMAGE: 附图。白底黑线流程图。顶部一个框写取实测功率，其下一个菱形判断框写残差是否超差，"
        "是分支向左接一框写按批量区间分段标定，否分支向右接一框写接受标定结果 | 标定判据流程图]\n"
    )
    assert "prompt_decision_bypassed" not in codes(md, stage="visual")


def test_scene_figure_exempt_from_decision_rule():
    """实景图里出现「判断框」字样也不按流程图口径拦。"""
    md = (
        "## 6.实施例\n"
        "现场看板形态如下图所示。\n\n"
        "[IMAGE: 实景。某机房运维台的实景照片，画面主体是操作员与其面前的两台工控机，"
        "墙面挂板上贴着手绘的判断框示意，环境为冷白光 | 运维台实景图]\n"
    )
    assert "prompt_decision_bypassed" not in codes(md, stage="visual")
