import re
import unittest

import audit_materials as A


class AuditUnitTests(unittest.TestCase):
    def test_param_regex_keeps_hard_tech_drops_commercial(self):
        # 硬技术参数保留
        self.assertTrue(A.PARAM_RE.search("合同生效之日起12个月内完成"))
        self.assertTrue(A.PARAM_RE.search("驻场不少于12人月"))
        self.assertTrue(A.SEC_RE.search("安全防护等保三级"))
        self.assertTrue(A.PERF_RE.search("平台可用率≥99.97%"))
        self.assertTrue(A.PERF_RE.search("网络延时≤500ms"))
        # 商务/引用噪声不被 PARAM_RE 抓
        self.assertIsNone(A.PARAM_RE.search("最高投标限价290.00万元"))
        self.assertIsNone(A.PARAM_RE.search("符合GB/T13702标准"))

    def test_module_completeness_detects_gap(self):
        reqlist = "## 模块·市场结算服务\n内容\n## 模块·绿证统计分析\n内容\n"
        resp = "本平台提供市场结算服务的日出清与月度结算。"  # 缺 绿证统计分析
        miss = A.audit_2_completeness(reqlist, resp)
        names = [n for _, n in miss]
        self.assertIn("绿证统计分析", names)
        self.assertNotIn("市场结算服务", names)

    def test_scoring_titles_vs_items_severity(self):
        cfg = {"章节": {"1": {"评分项标题": ["平台架构设计"],
                              "评分子项": ["平台架构完整性（6分）"]}}}
        titles = A._all_scoring_titles(cfg)
        self.assertIn("平台架构设计", titles)
        self.assertNotIn("平台架构完整性", titles)  # 子项不算标题

    def test_deviation_flags_explicit_deviation_words(self):
        reqlist = "## 模块·A\nx\n"
        resp = "对某条要求我方部分满足，其余完全响应。模块A已覆盖。"
        devi, unresp = A.audit_5_deviation(reqlist, resp)
        self.assertTrue(any("部分满足" in d for d in devi))
        self.assertEqual(unresp, [])


if __name__ == "__main__":
    unittest.main()
