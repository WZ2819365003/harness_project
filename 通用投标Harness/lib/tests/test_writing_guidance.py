from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


class WritingGuidanceTests(unittest.TestCase):
    def test_writer_prompt_contains_non_mechanical_expression_kernel(self):
        text = (ROOT / "skills" / "逐块撰写" / "prompts" / "写作子代理.md").read_text(encoding="utf-8")
        for phrase in ("减量法", "清单入表", "每段一个论点", "结构随内容变", "严禁\"支持A、B、C、D"):
            self.assertIn(phrase, text)
        for phrase in ("内容成稿", "正文 + 表格", "图片增强", "是什么", "怎么干", "能做什么"):
            self.assertIn(phrase, text)
        self.assertNotIn("不插 `[IMAGE]` 提示词、不插 `[TABLE]` 表格", text)
        self.assertNotIn("只写报告式正文，不插 `[IMAGE]`、不插 `[TABLE]`", text)

    def test_contract_treats_tables_as_content_not_late_visuals(self):
        text = (ROOT / "assets" / "contracts" / "块级要素契约.md").read_text(encoding="utf-8")
        self.assertIn("第一阶段为内容成稿（正文 + 表格）", text)
        self.assertIn("第二阶段为图片增强", text)
        self.assertNotIn("可枚举的内容第二阶段抽进表", text)
        self.assertNotIn("第一阶段只做正文填充，不插 `[IMAGE]` 提示词、不插 `[TABLE]` 表格", text)


if __name__ == "__main__":
    unittest.main()
