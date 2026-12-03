import tempfile
import unittest
from pathlib import Path

from docx import Document

import slice_reference_to_md as slicer


class SliceReferenceToMdTests(unittest.TestCase):
    def test_default_sources_are_framework_examples_only(self):
        for _name, source in slicer.DEFAULT_SOURCES:
            self.assertTrue(source.startswith("examples/"), source)
            self.assertNotIn("/projects/", source)

    def test_slice_doc_recognizes_numbered_normal_style_headings(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "normal-style-headings.docx"
            doc = Document()
            doc.add_paragraph("1. 总体方案")
            doc.add_paragraph("总体方案正文。")
            doc.add_paragraph("1.1 实施步骤")
            doc.add_paragraph("实施步骤正文。")
            doc.save(path)

            segs = slicer.slice_doc("样例", path)

        self.assertEqual([s["title"] for s in segs], ["1. 总体方案", "1.1 实施步骤"])
        self.assertEqual(segs[1]["path"], ["1. 总体方案", "1.1 实施步骤"])
        self.assertIn("实施步骤正文", segs[1]["body"])


if __name__ == "__main__":
    unittest.main()
