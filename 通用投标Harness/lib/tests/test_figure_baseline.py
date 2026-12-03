# -*- coding: utf-8 -*-
"""成品图表密度基准提取（③ 回归·用户提议）测试。"""
from __future__ import annotations
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_figure_baseline as B
import check_effective_thickness as T


class AggregateTests(unittest.TestCase):
    def test_agg_medians(self):
        samples = [
            {"docx": "a", "图": 10, "表": 10, "子功能": 10, "字数": 10000},   # 密度 2.0
            {"docx": "b", "图": 20, "表": 10, "子功能": 10, "字数": 10000},   # 密度 3.0
        ]
        agg = B._agg(samples)
        self.assertEqual(agg["样本数"], 2)
        self.assertEqual(agg["视觉密度_每千字_中位"], 2.5)     # (2.0,3.0)中位
        self.assertEqual(agg["图每子功能_中位"], 1.5)          # (1.0,2.0)中位

    def test_pick_final_prefers_hint_then_size(self):
        # 名含"终版"优先；否则取最大
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "稿_终版.docx").write_bytes(b"x")
            big = d / "稿_大.docx"; big.write_bytes(b"x" * 100)
            self.assertEqual(B._pick_final([d / "稿_终版.docx", big]).name, "稿_终版.docx")
            # 无 hint → 最大
            self.assertEqual(B._pick_final([d / "稿_大.docx"]).name, "稿_大.docx")

    def test_tmp_excluded(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "_rendered_x.docx").write_bytes(b"x")
            self.assertIsNone(B._pick_final([d / "_rendered_x.docx"]))


class BaselineWiringTests(unittest.TestCase):
    def test_floor_is_070_of_median_when_baseline(self):
        # 有基准 → 下限=中位×0.7；此处只验函数不炸、返回三元组
        route, median, floor = T._route_density_baseline()
        if median is not None:
            self.assertAlmostEqual(floor, round(median * 0.7, 2), places=2)
        else:
            self.assertEqual(floor, T.VIS_DENSITY_FLOOR)   # 无基准回落写死值


if __name__ == "__main__":
    unittest.main()
