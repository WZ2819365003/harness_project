# -*- coding: utf-8 -*-
"""框架装配标题样式映射：分章 docx 最深渲染到 6 级标题，框架映射须同步覆盖到 Heading6。"""
from __future__ import annotations
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import docx
import assemble_into_framework as A


class HeadingStyleMapTests(unittest.TestCase):
    def test_map_covers_heading6(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "框架.docx"
            d = docx.Document()
            for n in range(1, 7):
                d.add_paragraph(f"标题{n}", style=f"Heading {n}")
            d.save(path)
            hmap = A.build_heading_style_map(path)
        self.assertIn("Heading6", hmap)
        self.assertIn("Heading2", hmap)


if __name__ == "__main__":
    unittest.main()
