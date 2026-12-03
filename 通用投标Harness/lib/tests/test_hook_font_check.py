from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

import hook_font_check as font_check


class HookFontCheckTests(unittest.TestCase):
    def test_configured_songti_sc_is_allowed(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "sample.docx"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("word/document.xml", '<w:rFonts w:eastAsia="Songti SC"/>')
            banned, bad_ea = font_check.scan(path, allowed_ea={"宋体", "Songti SC"})
        self.assertEqual(banned, set())
        self.assertEqual(bad_ea, set())

    def test_preset_title_font_allowed_via_merged_config(self):
        # 字体常声明在 presets/<电网>.json（如国网标题黑体），钩子须用合并配置的 格式 块，
        # 否则只读项目配置.json 会漏掉预设字体、把合法黑体标题误报为异常。
        cfg = {"格式": {"正文字体": {"eastAsia": "宋体"}, "标题字体": {"eastAsia": "黑体"}}}
        allowed = font_check.allowed_eastasia(cfg)
        self.assertIn("宋体", allowed)
        self.assertIn("黑体", allowed)


if __name__ == "__main__":
    unittest.main()
