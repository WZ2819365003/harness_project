import tempfile
import unittest
import zipfile
from pathlib import Path

import verify_bid as verify_bid


def _make_docx(dirpath: str, document_xml: str, styles_xml: str = "") -> Path:
    p = Path(dirpath) / "t.docx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml", document_xml)
        if styles_xml:
            z.writestr("word/styles.xml", styles_xml)
    return p


class CheckFontsTests(unittest.TestCase):
    """字体检查只认 w:rFonts —— w:lang 的 eastAsia（如 zh-CN）是语言标记不是字体。"""

    def setUp(self):
        self._banned, self._ea = verify_bid.BANNED_FONTS, verify_bid.ALLOWED_EA
        verify_bid.BANNED_FONTS = {"calibri", "等线", "arial", "cambria"}
        verify_bid.ALLOWED_EA = {"宋体"}

    def tearDown(self):
        verify_bid.BANNED_FONTS, verify_bid.ALLOWED_EA = self._banned, self._ea

    def test_lang_eastasia_not_flagged(self):
        xml = ('<w:document><w:r><w:rPr>'
               '<w:rFonts w:ascii="Times New Roman" w:eastAsia="宋体"/>'
               '<w:lang w:val="en-US" w:eastAsia="zh-CN"/>'
               '</w:rPr></w:r></w:document>')
        with tempfile.TemporaryDirectory() as d:
            banned, bad_ea = verify_bid.check_fonts(_make_docx(d, xml))
        self.assertEqual(banned, set())
        self.assertEqual(bad_ea, set())

    def test_rfonts_bad_eastasia_still_flagged(self):
        xml = '<w:document><w:rFonts w:eastAsia="楷体"/></w:document>'
        with tempfile.TemporaryDirectory() as d:
            _, bad_ea = verify_bid.check_fonts(_make_docx(d, xml))
        self.assertEqual(bad_ea, {"楷体"})

    def test_banned_font_in_styles_still_flagged(self):
        doc = '<w:document><w:rFonts w:eastAsia="宋体"/></w:document>'
        sty = '<w:styles><w:rFonts w:ascii="Calibri"/></w:styles>'
        with tempfile.TemporaryDirectory() as d:
            banned, _ = verify_bid.check_fonts(_make_docx(d, doc, sty))
        self.assertEqual(banned, {"Calibri"})


class VerifyBidTests(unittest.TestCase):
    def test_image_placeholders_warn_in_draft_mode(self):
        level, message = verify_bid.classify_image_placeholders("建设方案", 2, strict=False)

        self.assertEqual(level, "WARN")
        self.assertIn("剩余 2 个占位符", message)

    def test_image_placeholders_error_in_strict_mode(self):
        level, message = verify_bid.classify_image_placeholders("建设方案", 2, strict=True)

        self.assertEqual(level, "ERROR")
        self.assertIn("终稿仍有 2 个图片占位符", message)

    def test_final_ignores_allow_placeholder_switch(self):
        level, _ = verify_bid.classify_image_placeholders("建设方案", 1, strict=True, allowed=True)
        self.assertEqual(level, "ERROR")                     # 终稿无视『允许图片提示词占位』
        level, _ = verify_bid.classify_image_placeholders("建设方案", 1, strict=False, allowed=True)
        self.assertIsNone(level)                              # 过程期仍按开关放行

    def test_parse_figure_exemptions_section(self):
        out = ("缺口清单\n\n配图豁免（需人工确认）（2 项，来自项目配置『配图豁免』）：\n"
               "  ◇ 运维报告 —— 理由：总表承载\n  ◇ 知识库 —— 理由：同上\n\n其它\n")
        got = verify_bid.parse_exemptions(out, "a.md")
        self.assertEqual(got, ["[a.md] 运维报告 —— 理由：总表承载", "[a.md] 知识库 —— 理由：同上"])

    def test_missing_output_errors_in_strict_mode(self):
        level, message = verify_bid.classify_missing_output("建设方案", strict=True)

        self.assertEqual(level, "ERROR")
        self.assertIn("终稿缺少 docx", message)

    def test_refined_outline_failure_is_final_error(self):
        level, message = verify_bid.classify_refined_outline(False, ["缺少深化大纲"], strict=True)
        self.assertEqual(level, "ERROR")
        self.assertIn("缺少深化大纲", message)

    def test_refined_outline_failure_is_draft_warning(self):
        level, message = verify_bid.classify_refined_outline(False, ["缺少深化大纲"], strict=False)
        self.assertEqual(level, "WARN")

    def test_refined_draft_coverage_failure_is_final_error(self):
        level, message = verify_bid.classify_refined_draft_coverage(False, ["服务方案→工作程序"], strict=True)
        self.assertEqual(level, "ERROR")
        self.assertIn("工作程序", message)

    def test_missing_whole_draft_is_final_error(self):
        # 整章草稿缺失（只回 warnings、passed=True）：终稿必须阻断，不能显示"✅ 0个章内小节"
        level, message = verify_bid.classify_coverage_missing_draft(["草稿不存在，暂不核对：19_服务方案.md"], strict=True)
        self.assertEqual(level, "ERROR")
        self.assertIn("草稿不存在", message)

    def test_missing_whole_draft_is_draft_warning(self):
        # 过程期（非终稿）：整章草稿缺失只告警，不阻断（还没写到）
        level, _ = verify_bid.classify_coverage_missing_draft(["草稿不存在，暂不核对：19_服务方案.md"], strict=False)
        self.assertEqual(level, "WARN")

    def test_no_missing_draft_is_silent(self):
        level, message = verify_bid.classify_coverage_missing_draft([], strict=True)
        self.assertIsNone(level)
        self.assertEqual(message, "")


if __name__ == "__main__":
    unittest.main()
