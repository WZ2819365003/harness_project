# -*- coding: utf-8 -*-
"""gen_image.py 离线单测（不打 API）：占位解析 / 提示词包装 / 文件名 slug / 开关逻辑。"""
import importlib.util, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
spec = importlib.util.spec_from_file_location("gen_image", ROOT / "lib" / "scripts" / "gen_image.py")
gi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gi)


class ImgReTests(unittest.TestCase):
    def test_typed_with_name(self):
        m = gi.IMG_RE.search("[IMAGE: 实况图。深色大屏xxxx | 资源监视实况图]")
        self.assertEqual(m.group(1), "实况图")
        self.assertEqual(m.group(2).strip(), "深色大屏xxxx")
        self.assertEqual(m.group(3).strip(), "资源监视实况图")

    def test_untyped(self):
        m = gi.IMG_RE.search("[IMAGE: 项目组织架构与三级例会机制示意图]")
        self.assertIsNone(m.group(1))
        self.assertIn("组织架构", m.group(2))

    def test_not_match_asset(self):
        self.assertIsNone(gi.IMG_RE.search("[IMAGE_ASSET: 素材库/x.png | 图名]"))

    def test_multiline_doc(self):
        doc = "正文\n[IMAGE: 流程图。A→B→C | 流程]\n更多\n[IMAGE: 非实况图。分层架构 | 架构]\n"
        self.assertEqual(len(gi.IMG_RE.findall(doc)), 2)


class WrapPromptTests(unittest.TestCase):
    def test_livefig_gets_dark_style(self):
        p = gi.wrap_prompt("实况图", "储能运行大屏")
        self.assertIn("深色", p)
        self.assertIn("图中不加任何标题", p)

    def test_flow_gets_light_style(self):
        p = gi.wrap_prompt("流程图", "响应闭环七节点")
        self.assertIn("白底", p)

    def test_no_double_style(self):
        raw = "深色科技数据大屏风格已内含的提示词"
        p = gi.wrap_prompt("实况图", raw)
        self.assertEqual(p.count("深色科技数据大屏"), 1)


class SlugTests(unittest.TestCase):
    def test_slug_strips_illegal(self):
        self.assertEqual(gi.slug("资源/监视:大屏 图", 3), "03_资源监视大屏图.png")

    def test_slug_empty_name(self):
        self.assertEqual(gi.slug("", 7), "07_图07.png")


class DefaultsTests(unittest.TestCase):
    def test_quality_default_low(self):
        # 网关 60s 超时约束：默认必须 low，改动会导致批量生图大面积超时
        self.assertEqual(gi.DEFAULT_QUALITY, "low")

    def test_size_default_16_9(self):
        self.assertEqual(gi.DEFAULT_SIZE, "1536x1024")


class PromptBudgetTests(unittest.TestCase):
    def test_flow_over_budget_warns_without_counting_image_text(self):
        warnings = gi.validate_prompt_budget("流程图，8个节点，最多1个判定", "流程图")
        self.assertTrue(any("8 个节点" in w for w in warnings))
        self.assertTrue(all("图片" not in w for w in warnings))

    def test_panels_and_dense_directive_warn(self):
        warnings = gi.validate_prompt_budget("实况图，7个面板，信息密度较高")
        self.assertEqual(len(warnings), 2)

    def test_summary_has_metadata_and_custom_budget(self):
        summary = gi.summarize_prompt_budget("流程图，A→B", "流程图",
                                            {"text_max": 80, "nodes_max": 5})
        self.assertEqual(summary["prompt_chars"], len("流程图，A→B"))
        self.assertEqual(summary["text_max"], 80)
        self.assertEqual(summary["nodes_max"], 5)
        self.assertEqual(summary["warnings"], [])


if __name__ == "__main__":
    unittest.main()
