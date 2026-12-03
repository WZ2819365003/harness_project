from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
ASSET_ROOT = ROOT / "assets" / "标书素材"
SCREENSHOT_ROOT = ASSET_ROOT / "截图素材"


class BidAssetsTests(unittest.TestCase):
    def test_screenshot_assets_split_common_and_brand_specific_sets(self):
        common = [p for p in SCREENSHOT_ROOT.glob("*.png") if p.is_file()]
        hssj = list((SCREENSHOT_ROOT / "某公司盛景").glob("*.png"))
        htsd = list((SCREENSHOT_ROOT / "恒泰实达").glob("*.png"))

        self.assertEqual(len(common), 33)
        self.assertEqual(len(hssj), 49)  # 18 品牌差异 + 31 某公司盛景独有（2026-10-21）
        self.assertEqual(len(htsd), 18)
        self.assertFalse((ASSET_ROOT / "截图素材（恒泰实达）").exists())

    def test_screenshot_index_documents_brand_directory_usage(self):
        text = (ASSET_ROOT / "精华索引.md").read_text(encoding="utf-8")

        self.assertIn("截图素材/某公司盛景", text)
        self.assertIn("截图素材/恒泰实达", text)
        self.assertIn("公共截图", text)
        self.assertIn("品牌差异截图", text)


if __name__ == "__main__":
    unittest.main()
