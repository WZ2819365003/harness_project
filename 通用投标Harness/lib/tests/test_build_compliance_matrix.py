import unittest

import build_compliance_matrix as matrix


class BuildComplianceMatrixTests(unittest.TestCase):
    def test_build_rows_includes_scoring_keywords_and_p2p_clauses(self):
        cfg = {
            "章节": {
                "09": {
                    "标题": "建设方案及施工组织设计",
                    "评分": 40,
                    "评分项标题": ["软件系统整体方案设计"],
                    "关键词": ["总体架构"],
                    "out": "09_技术_建设方案及施工组织设计.docx",
                }
            }
        }
        clauses = [{"条款编号": "一-1", "规范书原文": "平台应满足二级等保要求"}]

        rows = matrix.build_rows(cfg, clauses)

        row_text = "\n".join("|".join(r) for r in rows)
        self.assertIn("评分项", row_text)
        self.assertIn("软件系统整体方案设计", row_text)
        self.assertIn("关键词", row_text)
        self.assertIn("总体架构", row_text)
        self.assertIn("技术条款", row_text)
        self.assertIn("一-1", row_text)

    def test_render_markdown_contains_review_columns(self):
        markdown = matrix.render_markdown([["评分项", "软件系统整体方案设计", "第09章", "项目配置", "待核对"]])

        self.assertIn("| 类别 | 要求/条款 | 响应章节 | 证据材料/来源 | 状态 |", markdown)
        self.assertIn("软件系统整体方案设计", markdown)


if __name__ == "__main__":
    unittest.main()
