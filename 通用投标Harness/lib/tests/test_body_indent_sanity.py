"""正文首行缩进=2字符：框架正文样本被封面/落款缩进(如7字)带偏时不得采信。"""
import re, subprocess, unittest
from pathlib import Path

import extract_template_format as etf

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


class BodyIndentSanityTests(unittest.TestCase):
    def test_plausible_range(self):
        self.assertTrue(etf.plausible_body_indent_chars(200))
        self.assertFalse(etf.plausible_body_indent_chars(700))
        self.assertFalse(etf.plausible_body_indent_chars(0))
        self.assertFalse(etf.plausible_body_indent_chars(None))

    def test_generate_docx_sanitizer(self):
        src = (SCRIPTS / "generate_docx.js").read_text(encoding="utf-8")
        fn = re.search(r"function sanitizeIndentChars\(v\) \{.*?\n\}", src, re.S).group(0)
        js = fn + ";console.log([700,200,350,null,'x'].map(sanitizeIndentChars).join(','))"
        out = subprocess.run(["node", "-e", js], capture_output=True, text=True).stdout.strip()
        self.assertEqual(out, "200,200,350,200,200")
        # twips 由字符派生：2 字 × 小四(24 半磅) = 480
        self.assertIn("BODY_INDENT = Math.round(BODY_INDENT_CHARS / 100 * BODY_SIZE * 10)", src)


if __name__ == "__main__":
    unittest.main()
