import unittest

import check_draft_scope

LONG_TAIL = "该机制围绕数据采集、口径核验与调控闭环展开论证，确保平台在规模化接入场景下保持稳定运行并可追溯。"


def _codes(issues):
    return [i.code for i in issues]


class ProseEnumerationTests(unittest.TestCase):
    def test_list_in_prose_flagged(self):
        text = "系统支持台账管理、运行监测、策略下发、收益测算、报表导出等功能，满足日常业务需要。\n"
        issues = check_draft_scope.check_mechanical_signals(text)
        self.assertIn("prose_enumeration", _codes(issues))
        self.assertEqual(issues[0].level, "WARN")

    def test_semicolon_enumeration_flagged(self):
        text = "平台提供资源接入；出力监测；策略生成；偏差核算等能力，覆盖交易全流程。\n"
        self.assertIn("prose_enumeration", _codes(check_draft_scope.check_mechanical_signals(text)))

    def test_table_rows_and_image_prompts_skipped(self):
        text = (
            "| 支持A、B、C、D、E |\n"
            "[IMAGE: 实况图。支持A、B、C、D的大屏展示，包含指标卡、曲线、拓扑、表格布局 | 大屏]\n"
        )
        self.assertEqual(check_draft_scope.check_mechanical_signals(text), [])

    def test_short_list_not_flagged(self):
        text = "系统支持日前、日内两级申报，衔接现货出清节奏。\n"
        self.assertEqual(check_draft_scope.check_mechanical_signals(text), [])


class RepeatedOpeningTests(unittest.TestCase):
    def test_same_prefix_openings_flagged(self):
        paras = [f"本模块以第{i}项业务为对象，{LONG_TAIL}" for i in range(5)]
        issues = check_draft_scope.check_mechanical_signals("\n\n".join(paras))
        self.assertIn("repeated_para_opening", _codes(issues))
        self.assertIn("本模块", issues[0].message)

    def test_zai_pattern_openings_flagged(self):
        paras = [f"在{w}上，{LONG_TAIL}" for w in ("数据采集", "策略生成", "权限管控", "运行监视")]
        issues = check_draft_scope.check_mechanical_signals("\n\n".join(paras))
        self.assertTrue(any("在××上" in i.message for i in issues))

    def test_varied_openings_not_flagged(self):
        paras = [
            f"发电类资源的接入{LONG_TAIL}",
            f"针对储能运行特性，{LONG_TAIL}",
            f"交易辅助环节则{LONG_TAIL}",
            f"绿证管理业务{LONG_TAIL}",
            f"安全防护设计{LONG_TAIL}",
        ]
        self.assertEqual(check_draft_scope.check_mechanical_signals("\n\n".join(paras)), [])

    def test_short_transition_paras_ignored(self):
        paras = ["由此可见。"] * 8
        self.assertEqual(
            [i for i in check_draft_scope.check_mechanical_signals("\n".join(paras))
             if i.code == "repeated_para_opening"], [])


class DuplicateImageAssetTests(unittest.TestCase):
    def test_same_asset_twice_is_error(self):
        text = (
            "正文一段。\n[IMAGE_ASSET: 素材库/截图素材/驾驶舱.png | 大屏一]\n"
            "另一段正文。\n[IMAGE_ASSET: 素材库/截图素材/驾驶舱.png | 大屏二]\n"
        )
        issues = check_draft_scope.check_draft(text, stage="visual")
        dup = [i for i in issues if i.code == "duplicate_image_asset"]
        self.assertEqual(len(dup), 1)
        self.assertEqual(dup[0].level, "ERROR")
        self.assertIn("驾驶舱.png", dup[0].message)

    def test_distinct_assets_ok(self):
        text = (
            "[IMAGE_ASSET: 素材库/a.png | 图一]\n正文。\n[IMAGE_ASSET: 素材库/b.png | 图二]\n"
        )
        issues = check_draft_scope.check_draft(text, stage="visual")
        self.assertFalse([i for i in issues if i.code == "duplicate_image_asset"])

    def test_text_stage_not_checked(self):
        text = "[IMAGE_ASSET: 素材库/a.png | 图]\n[IMAGE_ASSET: 素材库/a.png | 图]\n"
        issues = check_draft_scope.check_draft(text, stage="text")
        self.assertFalse([i for i in issues if i.code == "duplicate_image_asset"])


class WiredIntoCheckDraftTests(unittest.TestCase):
    def test_check_draft_includes_mechanical_signals(self):
        text = "系统支持台账管理、运行监测、策略下发、收益测算等功能，满足业务需要。\n"
        self.assertIn("prose_enumeration", _codes(check_draft_scope.check_draft(text, stage="text")))


if __name__ == "__main__":
    unittest.main()
