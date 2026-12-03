import tempfile
import unittest
from pathlib import Path

from docx import Document

import build_writing_tasks
import check_figure_coverage
import preprocess_inputs


class ClassifierVetoTests(unittest.TestCase):
    def _make_docx(self, dirpath: str, name: str, paragraphs: list[str]) -> Path:
        p = Path(dirpath) / name
        d = Document()
        for t in paragraphs:
            d.add_paragraph(t)
        d.save(str(p))
        return p

    def test_tender_named_as_tech_file_reclassified(self):
        # "技术文件.docx" 但正文是招标文件本体（含投标人须知/评标办法）→ 按内容改判招标文件
        with tempfile.TemporaryDirectory() as d:
            p = self._make_docx(d, "技术文件.docx", [
                "第一章 招标公告", "第二章 投标人须知", "第三章 评标办法",
                "评标委员会按下列程序评审。",
            ])
            cat, reason = preprocess_inputs.classify_file(p, {})
        self.assertEqual(cat, "招标文件")
        self.assertIn("按内容改判", reason)

    def test_real_template_keeps_category(self):
        # 真·投标文件格式（正文无招标特征）→ 仍判标书模板
        with tempfile.TemporaryDirectory() as d:
            p = self._make_docx(d, "投标文件格式.docx", [
                "一、投标函", "二、法定代表人身份证明", "三、技术标编制格式",
            ])
            cat, _ = preprocess_inputs.classify_file(p, {})
        self.assertEqual(cat, "标书模板")

    def test_tender_feature_hits(self):
        self.assertEqual(preprocess_inputs.tender_feature_hits("投标人须知……评标办法……"), 2)
        self.assertEqual(preprocess_inputs.tender_feature_hits("普通技术文档"), 0)


class FigureCoverageFallbackTests(unittest.TestCase):
    H5_DOC = "## 5.6 功能\n#### 模块甲\n##### 子功能一\n正文\n[TABLE: 表]\n"
    H4_DOC = "## 4 功能模块\n### 模块甲\n#### 资源接入建模\n正文\n[IMAGE_ASSET: 素材库/a.png | 图]\n#### 出力监测\n正文\n"

    def test_h5_doc_uses_h5_units(self):
        subs, leaf = check_figure_coverage.parse_units(self.H5_DOC.splitlines(), None)
        self.assertEqual(leaf, "#####")
        self.assertEqual([s[1] for s in subs], ["子功能一"])

    def test_h4_only_doc_falls_back(self):
        subs, leaf = check_figure_coverage.parse_units(self.H4_DOC.splitlines(), None)
        self.assertEqual(leaf, "####")
        self.assertEqual([s[1] for s in subs], ["资源接入建模", "出力监测"])
        self.assertEqual(subs[0][0], "模块甲")


class SuspiciousLeavesTests(unittest.TestCase):
    OUTLINE = (
        "### （二）总体技术方案\n"
        "- 1. 项目目标（四可、300MW）\n"
        "- 2. 项目研究开发技术路线\n"
        "  - 4.1 发电类聚合与调控功能模块开发\n"
        "  - 4.2 储能类聚合与调控功能模块开发\n"
        "- 评分落点：技术方案的理论深度\n"
    )

    def test_single_number_leaves_reported(self):
        missed = build_writing_tasks.suspicious_leaves(self.OUTLINE)
        self.assertEqual(len(missed), 2)
        self.assertTrue(missed[0].startswith("1"))

    def test_two_level_ids_still_extracted_not_reported(self):
        tasks = build_writing_tasks.extract_tasks(self.OUTLINE)
        self.assertEqual([t.task_id for t in tasks], ["4.1", "4.2"])
        missed = build_writing_tasks.suspicious_leaves(self.OUTLINE)
        self.assertFalse(any("4.1" in m for m in missed))


if __name__ == "__main__":
    unittest.main()
