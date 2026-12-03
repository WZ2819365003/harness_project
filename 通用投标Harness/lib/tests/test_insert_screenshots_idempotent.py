import base64
import hashlib
import io
import unittest

from docx import Document

import insert_screenshots

PNG_A = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
# 另一张 1×1 PNG（红色像素，与 PNG_A 二进制不同）
PNG_B = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=="
)


class BlipHashesAfterTests(unittest.TestCase):
    def _doc_with_anchor(self, images: list[bytes]) -> tuple[Document, object]:
        d = Document()
        anchor = d.add_paragraph("图7-1 用户管理主界面示意")
        for img in images:
            p = d.add_paragraph()
            p.add_run().add_picture(io.BytesIO(img))
        d.add_paragraph("下一段正文，说明用户管理的角色分级机制与审计留痕设计。")
        return d, anchor

    def test_same_image_detected_after_anchor(self):
        d, anchor = self._doc_with_anchor([PNG_A])
        hashes = insert_screenshots.blip_hashes_after(anchor, d)
        self.assertIn(hashlib.md5(PNG_A).hexdigest(), hashes)

    def test_different_image_not_blocked(self):
        d, anchor = self._doc_with_anchor([PNG_A])
        hashes = insert_screenshots.blip_hashes_after(anchor, d)
        self.assertNotIn(hashlib.md5(PNG_B).hexdigest(), hashes)

    def test_no_picture_after_anchor(self):
        d, anchor = self._doc_with_anchor([])
        self.assertEqual(insert_screenshots.blip_hashes_after(anchor, d), set())

    def test_scan_stops_at_substantive_paragraph(self):
        d = Document()
        anchor = d.add_paragraph("图7-2 某锚点")
        d.add_paragraph("紧跟的实质正文段，图不会隔在它之后。")
        p = d.add_paragraph()
        p.add_run().add_picture(io.BytesIO(PNG_A))
        self.assertEqual(insert_screenshots.blip_hashes_after(anchor, d), set())


if __name__ == "__main__":
    unittest.main()


class InsertByMapTests(unittest.TestCase):
    """通用映射插入：占位替换、查重、同名多处按序取图。"""

    def _doc(self):
        d = Document()
        d.add_paragraph("引出句一。")
        d.add_paragraph("[IMAGE: 实况图。占位提示词一]")
        d.add_paragraph("图6-2 区域用能总览大屏（本项目平台界面示意）")
        d.add_paragraph("引出句二。")
        d.add_paragraph("[IMAGE: 实况图。占位提示词二]")
        d.add_paragraph("图6-5 储能控制策略管理界面")
        d.add_paragraph("引出句三。")
        d.add_paragraph("[IMAGE: 实况图。占位提示词三]")
        d.add_paragraph("图6-9 储能控制策略管理界面")
        return d

    def _write(self, tmp, name, blob):
        p = __import__("pathlib").Path(tmp) / name
        p.write_bytes(blob)
        return p

    def test_replaces_placeholder_and_embeds(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            a = self._write(tmp, "a.png", PNG_A)
            d = self._doc()
            done, miss_ph, miss_file, dup = insert_screenshots.insert_by_map(
                d, {"区域用能总览大屏": "a.png"}, a.parent, 14.6)
            self.assertEqual(len(done), 1)
            self.assertEqual(miss_file, [])
            self.assertEqual(dup, [])
            # 占位文字被清空、图片已嵌入
            self.assertEqual(len(d.element.body.findall(".//" + insert_screenshots.A_BLIP)), 1)

    def test_same_name_multiple_positions_take_in_order(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            a = self._write(tmp, "a.png", PNG_A)
            b = self._write(tmp, "b.png", PNG_B)
            d = self._doc()
            done, _, _, dup = insert_screenshots.insert_by_map(
                d, {"储能控制策略管理界面": ["a.png", "b.png"]}, a.parent, 14.6)
            self.assertEqual(len(done), 2)
            self.assertEqual(dup, [])
            self.assertEqual(len(d.element.body.findall(".//" + insert_screenshots.A_BLIP)), 2)

    def test_duplicate_same_file_is_flagged_and_skipped(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            a = self._write(tmp, "a.png", PNG_A)
            d = self._doc()
            done, _, _, dup = insert_screenshots.insert_by_map(
                d, {"储能控制策略管理界面": ["a.png", "a.png"]}, a.parent, 14.6)
            self.assertEqual(len(done), 1)      # 第二次同图被跳过
            self.assertEqual(len(dup), 1)       # 且被记为重复
            self.assertEqual(len(d.element.body.findall(".//" + insert_screenshots.A_BLIP)), 1)

    def test_missing_file_reported(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            d = self._doc()
            done, _, miss_file, _ = insert_screenshots.insert_by_map(
                d, {"区域用能总览大屏": "nope.png"}, __import__("pathlib").Path(tmp), 14.6)
            self.assertEqual(done, [])
            self.assertEqual(len(miss_file), 1)


if __name__ == "__main__":
    unittest.main()
