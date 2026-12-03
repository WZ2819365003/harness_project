# -*- coding: utf-8 -*-
"""extract_requirements 表头识别测试：兼容招标需求表 + 技术规范书业务应用表（合并后）。"""
from __future__ import annotations
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import extract_requirements as R


class HdrMatchTests(unittest.TestCase):
    def test_tender_requirement_table(self):
        # 招标需求表：功能模块/子功能/功能描述
        hdr = ["功能模块", "子功能", "功能描述"]
        self.assertEqual(R.hdr_match(hdr), (0, 1, 2))

    def test_business_app_table_variant(self):
        # 技术规范书业务应用表：功能项(模块)/功能子项(子功能)/功能说明(描述)
        hdr = ["应用域", "应用", "一级应用模块", "二级应用模块", "功能项", "功能子项", "功能说明", "调整类型"]
        m = R.hdr_match(hdr)
        self.assertIsNotNone(m)
        im, isub, idesc = m
        self.assertEqual(hdr[im], "功能项")
        self.assertEqual(hdr[isub], "功能子项")
        self.assertEqual(hdr[idesc], "功能说明")

    def test_non_requirement_table_rejected(self):
        self.assertIsNone(R.hdr_match(["序号", "指标名称", "数值"]))

    def test_missing_desc_column_rejected(self):
        # 只有模块/子功能、无描述列 → 不认（保持原判据）
        self.assertIsNone(R.hdr_match(["功能模块", "子功能"]))


class StructuredSingleSourceTests(unittest.TestCase):
    """P1-5：结构化 需求清单.json 单一真源（功能项→功能子项），供覆盖闸/终审直接消费。"""
    def _needs(self):
        return [{"module": "主网侧储能优化配置", "items": [
            ("主网侧储能优化配置", "基础数据管理", "描述A"),
            ("主网侧储能优化配置", "储能规划方案生成", "描述B"),
            ("主网侧储能优化配置", "基础数据管理", "重复应去重"),
        ]}]

    def test_groups_by_module_and_dedups(self):
        s = R.structured(self._needs())
        self.assertEqual(len(s), 1)
        self.assertEqual(s[0]["module"], "主网侧储能优化配置")
        names = [x["name"] for x in s[0]["功能子项"]]
        self.assertEqual(names, ["基础数据管理", "储能规划方案生成"])   # 去重、保序

    def test_desc_carried(self):
        s = R.structured(self._needs())
        self.assertEqual(s[0]["功能子项"][0]["desc"], "描述A")


if __name__ == "__main__":
    unittest.main()
