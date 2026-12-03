from __future__ import annotations

import unittest

import check_visual_anchors as anchors


class VisualAnchorTests(unittest.TestCase):
    def test_image_before_first_paragraph_is_blocking(self):
        text = """## 项目目标
[IMAGE_ASSET: 素材库/AI生图/a.png | 项目目标图]
本项目形成统一评价体系。
"""
        codes = {issue.code for issue in anchors.check_text(text)}
        self.assertIn("image_before_first_paragraph", codes)

    def test_explained_image_can_end_a_section(self):
        text = """## 技术路线
本节说明技术路线及其应用关系。
[IMAGE: 流程图。研究技术路线 | 技术路线图]
## 专题一
正文。
"""
        codes = {issue.code for issue in anchors.check_text(text)}
        self.assertNotIn("image_without_followup_paragraph", codes)

    def test_prose_image_prose_sequence_passes(self):
        text = """## 技术路线
本节说明技术路线及其应用关系。
[IMAGE: 流程图。研究技术路线 | 技术路线图]
图中从资料归集、分析研判到成果应用形成完整闭环。
"""
        self.assertEqual(anchors.check_text(text), [])

    def test_image_result_table_then_interpretation_passes(self):
        text = """## 技术路线
本节说明技术路线及其应用关系。
[IMAGE: 流程图。研究技术路线 | 技术路线图]
[TABLE: 阶段结果]
| 阶段 | 输出 |
| --- | --- |
| 诊断 | 清单 |
图表共同表明研究由诊断进入实施安排。
"""
        self.assertEqual(anchors.check_text(text), [])

    def test_image_after_table_can_reuse_the_section_lead(self):
        text = """## 结果说明
本节以表图结合方式呈现结果并进行判断。
[TABLE: 结果]
| 项目 | 状态 |
| --- | --- |
| A | 完成 |
[IMAGE_ASSET: 素材库/AI生图/a.png | 结果图]
"""
        self.assertEqual(anchors.check_text(text), [])


if __name__ == "__main__":
    unittest.main()
