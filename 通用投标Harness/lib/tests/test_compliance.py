# -*- coding: utf-8 -*-
"""合规闸反例回归测试（重构路径A止血）。锁住两次真实纰漏被拦：
① 禁AI平台但写了智能体/agent → 禁止项违规；② 需求"加agent"→写前冲突提示。"""
from __future__ import annotations
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_compliance as C

# 事故规范书的禁止项约束（原子模型片段）
FORBID_AI = [{"modality": "forbidden", "value": "不涉及人工智能平台交互",
              "category": ["forbidden"], "quote": "（4）本项目不涉及人工智能平台交互。"}]


class ForbiddenGateTests(unittest.TestCase):
    def test_catches_positive_use_of_agent(self):
        # 正文以肯定关系用"智能体"——事故稿的真实情形，必须判违规
        lines = ["智能规划技术底座以智能体为核心引擎，自主完成数据接入与方案生成。"]
        hits = C.check_forbidden(FORBID_AI, lines)
        self.assertTrue(hits, "应判违规：正文肯定使用智能体")
        self.assertEqual(hits[0][0], "人工智能")

    def test_ignores_negation(self):
        # 否定句"不涉及人工智能平台"——是响应约束、不算违规
        lines = ["本平台不接入外部人工智能平台，计算均以确定性规则实现。"]
        self.assertFalse(C.check_forbidden(FORBID_AI, lines))

    def test_far_negation_does_not_exempt(self):
        # Codex 反例：同句里"不"在别处(不改变)、AI是正向使用——紧邻判定下仍应判违规
        lines = ["本平台采用人工智能模型且不改变既有业务流程。"]
        self.assertTrue(C.check_forbidden(FORBID_AI, lines), "远处否定不应豁免正向AI")

    def test_adjacent_negation_exempts(self):
        # 紧邻否定"不接入人工智能"——合规响应、豁免
        lines = ["本平台不接入外部人工智能平台，计算以确定性规则实现。"]
        self.assertFalse(C.check_forbidden(FORBID_AI, lines))

    def test_long_negation_not_false_positive(self):
        # Codex 二轮反例：长否定"不…接入…人工智能"是合规句，不应误判违规
        for line in ["本平台不主动接入任何外部人工智能平台。",
                     "本平台不计划在生产环境接入人工智能平台。",
                     "招标要求：“本项目不得通过外部服务方式接入人工智能平台”，我方承诺遵守。"]:
            self.assertFalse(C.check_forbidden(FORBID_AI, [line]), f"合规否定句被误判：{line}")

    def test_ignores_removal_meta(self):
        # 元讨论"不再以智能体（Agent）表述"——去除语境、不算违规
        lines = ["标题改为模型编排与计算服务，不再以智能体（Agent）表述。"]
        self.assertFalse(C.check_forbidden(FORBID_AI, lines))

    def test_ignores_ai_in_filepath(self):
        # 图片路径 素材库/AI生图/、AI图片/ 里的 AI 不算
        lines = ["[IMAGE_ASSET: 素材库/AI生图/02_总体技术路线.png | 总体技术路线]",
                 "（配图替换：图1-2 → 输出/修改/AI图片/总体技术路线.png）"]
        self.assertFalse(C.check_forbidden(FORBID_AI, lines))

    def test_ignores_point_to_point_quote(self):
        # 点对点摘招标原文——引用不计违规
        lines = ["招标要求：“本项目不涉及人工智能平台交互”，我方承诺严格遵守。"]
        self.assertFalse(C.check_forbidden(FORBID_AI, lines))


class RequestConflictTests(unittest.TestCase):
    def test_agent_request_conflicts(self):
        # 用户"带上agent功能"——写前必须提示冲突（当初漏的正是这步）
        conf = C.request_conflict(FORBID_AI, "最好能带上agent功能把数据接入进去")
        self.assertTrue(conf)
        self.assertEqual(conf[0][0], "人工智能")

    def test_normal_request_no_conflict(self):
        self.assertFalse(C.request_conflict(FORBID_AI, "帮我加个进度计划表"))


# 8 阶段规范书约束（带完整起止端点+锚点）——用于进度结构匹配
SPEC_SCHED = [
    {"category": ["schedule"], "modality": "must", "time_range": ["合同签订日", "2026年6月30日"], "anchors": ["主网侧"]},
    {"category": ["schedule"], "modality": "must", "time_range": ["2026年7月1日", "2026年9月30日"], "anchors": ["配网侧"]},
    {"category": ["schedule"], "modality": "must", "time_range": ["2026年10月1日", "2026年12月31日"], "anchors": ["仿真引擎"]},
    {"category": ["schedule"], "modality": "must", "time_range": ["2027年1月1日", "2027年3月31日"], "anchors": ["仿真引擎"]},
    {"category": ["schedule"], "modality": "must", "time_range": ["2027年4月1日", "2027年6月30日"], "anchors": ["全景规划展示", "出厂测试"]},
    {"category": ["schedule"], "modality": "must", "time_range": ["2027年7月1日", "2027年12月31日"], "anchors": ["第三方测试", "初验"]},
    {"category": ["schedule"], "modality": "must", "time_range": ["2028年1月1日", "2028年5月31日"], "anchors": ["试运行"]},
    {"category": ["schedule"], "modality": "must", "time_range": ["2028年6月1日", "2028年8月31日"], "anchors": ["验收"]},
]


class ScheduleStructuralTests(unittest.TestCase):
    def test_26week_with_a_year_still_flagged(self):
        # Codex 反例：仍是26周、但随便出现 2026/2028——结构匹配必须仍判不符（不能只看年份）
        draft = "第一阶段第1周需求分析…第六阶段第26周竣工验收（2026年启动、2028年收尾）。"
        warns = C.check_schedule(SPEC_SCHED, draft)
        self.assertTrue(any("进度" in w for w in warns), "26周蒙年份不应过闸")

    def test_full_eight_stage_passes(self):
        # 覆盖全部起止端点+锚点+8个阶段结构 → 通过
        draft = ("阶段一2026年6月30日主网侧…阶段二2026年9月30日配网侧…阶段三2026年12月31日仿真引擎…"
                 "阶段四2027年3月31日仿真引擎…阶段五2027年6月30日全景规划展示出厂测试…"
                 "阶段六2027年12月31日第三方测试初验…阶段七2028年5月31日试运行…阶段八2028年8月31日验收。"
                 "起始2026年7月1日、2026年10月1日、2027年1月1日、2027年4月1日、2027年7月1日、2028年1月1日、2028年6月1日。")
        self.assertFalse(C.check_schedule(SPEC_SCHED, draft))


class ManualForbiddenTests(unittest.TestCase):
    def test_generic_object_auto_checked_not_hardcoded(self):
        # 去写死后：任何禁止对象按对象串本身自动核（不再只认写死3类）——
        # "不涉及业务流程协作" 正文肯定使用即违规；对象可派生探测词 → 不进需人工。
        cons = [{"modality": "forbidden", "subject": "业务流程协作",
                 "value": "不涉及业务流程协作", "quote": "本项目不涉及业务流程协作。"}]
        self.assertTrue(C.check_forbidden(cons, ["本平台支持业务流程协作。"]))   # 自动抓到
        self.assertFalse(C.manual_forbidden(cons))                             # 不再落人工

    def test_multi_object_forbidden_all_detected(self):
        # 多对象禁止句原子化后，每个对象都被自动核（P1-6：不再只抓第一个）
        import extract_constraints as E
        cons = E.extract_forbidden([("p", "本项目不涉及人工智能平台、物联网、南网云交互。")], "spec.docx")
        hits = C.check_forbidden(cons, ["本平台引入物联网并对接南网云，内置AI。"])
        keys = {k for k, _, _, _ in hits}
        self.assertIn("物联网", keys)
        self.assertIn("南网云", keys)
        self.assertTrue(any(t in ("AI", "人工智能") for _, t, _, _ in hits))

    def test_degenerate_object_goes_manual(self):
        # 对象太短/派生不出有效探测词 → 仍列需人工
        cons = [{"modality": "forbidden", "subject": "", "value": "不涉及", "quote": "不涉及。"}]
        self.assertTrue(C.manual_forbidden(cons) or not C.check_forbidden(cons, ["任意"]))

    def test_positive_ai_in_quote_is_flagged(self):
        # Codex 反例：引号内【正向】使用AI（非否定句）不应被豁免
        lines = ["招标要求：“可采用人工智能平台交互能力”，我方响应并集成。"]
        self.assertTrue(C.check_forbidden(FORBID_AI, lines), "引号内正向AI应判违规")

    def test_crossline_split_caught(self):
        # 跨行拆分"智能\n体" → 归一后应被抓
        lines = ["本平台以智能", "体为核心完成方案自动生成。"]
        self.assertTrue(C.check_forbidden(FORBID_AI, lines))


class MetricTests(unittest.TestCase):
    def test_missing_metric_value_flagged(self):
        cons = [{"category": ["metric"], "value": "★③支持的节点数≥3000节点。"}]
        self.assertTrue(C.check_metrics(cons, "本平台支持大规模网络计算。"))   # 无3000 → 告警

    def test_present_metric_ok(self):
        cons = [{"category": ["metric"], "value": "★③支持的节点数≥3000节点。"}]
        self.assertFalse(C.check_metrics(cons, "本平台支持3000节点以上规模。"))

    def test_metric_number_without_unit_is_flagged(self):
        # P1-8：无关数字（3000万元）不算响应"3000节点"
        cons = [{"category": ["metric"], "value": "节点数≥3000节点"}]
        self.assertTrue(C.check_metrics(cons, "项目投资约3000万元，另设节点若干。"))


class CodexAdversarialTests(unittest.TestCase):
    """Codex 严格复审复现的止血闸反例——全部须堵住。"""
    def test_comparison_constraint_not_forbidden_object(self):
        import extract_constraints as E
        fb = E.extract_forbidden([("p", "项目组不得少于3人。")], "x.docx")
        self.assertEqual(fb, [], "比较约束'少于3人'不应抽成禁止对象")

    def test_generic_tail_not_overstripped(self):
        self.assertEqual(C.object_core("业务系统"), "业务系统")   # 不剥成"业务"
        fb = [{"modality": "forbidden", "subject": "业务系统", "value": "不涉及业务系统"}]
        self.assertFalse(C.check_forbidden(fb, ["本平台优化业务流程。"]))   # "业务流程"不误判

    def test_negation_scope_stops_at_comma_and_turn(self):
        import extract_constraints as E
        st = E.extract_stack([("p", "不得使用MySQL数据库，应采用达梦数据库。")], "x.docx")
        dm = [c["modality"] for c in st if c["subject"] == "达梦"]
        self.assertEqual(dm, ["required"], "'应采用达梦'不应被前面的否定波及")
        # 顿号内并列仍全否定
        st2 = E.extract_stack([("p", "本项目不涉及人工智能、南网云交互。")], "y.docx")
        self.assertTrue(any(c["subject"] == "南网云" and c["modality"] == "forbidden" for c in st2))

    def test_required_backup_not_counted_as_response(self):
        req = [{"modality": "required", "category": ["tech_stack"], "value": "达梦"}]
        self.assertTrue(C.check_required(req, "达梦数据库仅作备选，不纳入本项目实施范围。"))  # 缺响应
        self.assertFalse(C.check_required(req, "数据层采用达梦数据库。"))                      # 真响应

    def test_metric_direction_enforced(self):
        up = [{"category": ["metric"], "value": "响应时间≤3秒"}]
        self.assertTrue(C.check_metrics(up, "系统响应时间超过3秒。"))    # 方向反 → 未响应
        self.assertFalse(C.check_metrics(up, "响应时间3秒。"))          # 方向合 → 响应
        low = [{"category": ["metric"], "value": "节点数≥3000节点"}]
        self.assertTrue(C.check_metrics(low, "仅支持少于3000节点。"))    # 方向反 → 未响应

    def test_negated_comparatives_and_min_unit(self):
        up = [{"category": ["metric"], "value": "协同响应时间≤15min"}]
        self.assertFalse(C.check_metrics(up, "周期为15秒。协同响应时间不大于15min。"))
        self.assertTrue(C.check_metrics(up, "协同响应时间超过15min。"))
        low = [{"category": ["metric"], "value": "指标数≥10个"}]
        self.assertFalse(C.check_metrics(low, "指标数不小于10个。"))


class ConstraintSourceTests(unittest.TestCase):
    def test_raw_copy_of_archived_reference_is_not_a_source(self):
        import tempfile
        import extract_constraints as E
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            name = "标的3_项目实施方案_深度修订稿.docx"
            for rel in ("inputs/参考标书/" + name, "输入/" + name, "inputs/技术规范书/ZB技术规范书.docx"):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_bytes(b"")
            old = E.DATA_ROOT
            E.DATA_ROOT = root
            try:
                tender, spec = E.find_inputs()
            finally:
                E.DATA_ROOT = old
            self.assertEqual([p.name for p in spec], ["ZB技术规范书.docx"])
            self.assertEqual(tender, [], "参考标书在 输入/ 的同名原件不应作为约束源")


class RequiredPositiveTests(unittest.TestCase):
    """P1-8：强制技术栈须肯定使用，否定语境不算响应。"""
    def test_negated_required_not_satisfied(self):
        req = [{"modality": "required", "category": ["tech_stack"], "value": "达梦"}]
        self.assertTrue(C.check_required(req, "我方不采用达梦，改用其它国产库。"))

    def test_positive_required_ok(self):
        req = [{"modality": "required", "category": ["tech_stack"], "value": "达梦"}]
        self.assertFalse(C.check_required(req, "数据层采用达梦数据库。"))


class CorpusAggregationTests(unittest.TestCase):
    """P1-7：进度/指标按全语料聚合核（多章标不再逐章误报缺）。"""
    def test_check_metrics_over_corpus(self):
        # 指标在语料某处满足即可，不要求每段都有
        cons = [{"category": ["metric"], "value": "节点数≥3000节点"}]
        corpus = "第一章 概述……\n第二章 性能：支持3000节点。"
        self.assertFalse(C.check_metrics(cons, corpus))


# 业务应用表 功能项/功能子项 覆盖已并入 extract_requirements → 需求清单.md，
# 由 test_check_outline_coverage（模块覆盖）与 test_extract_requirements* 覆盖，此处不再重复。


if __name__ == "__main__":
    unittest.main()
