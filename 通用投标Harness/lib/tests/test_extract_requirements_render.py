import tempfile
import unittest
from pathlib import Path

import check_outline_coverage
import extract_requirements


class RenderMdConventionTests(unittest.TestCase):
    NEEDS = [{
        "module": "能量管理",
        "items": [
            ("能量管理", "运行监测", "实时监测各资源点出力"),
            ("能量管理", "策略下发", "调度指令自动分解下发"),
            ("交易辅助", "报价测算", "按现货规则生成报价建议"),
        ],
    }]

    def test_modules_use_prefix_heading(self):
        md = extract_requirements.render_md(self.NEEDS)
        self.assertIn("## 模块·能量管理", md)
        self.assertIn("## 模块·交易辅助", md)

    def test_auxiliary_section_is_h3_not_h2(self):
        md = extract_requirements.render_md(self.NEEDS)
        self.assertIn("### 子功能清单", md)
        self.assertNotIn("## 子功能清单", md.replace("### 子功能清单", ""))

    def test_rendered_md_yields_exact_modules_for_coverage_gate(self):
        md = extract_requirements.render_md(self.NEEDS)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "需求清单.md"
            p.write_text(md, encoding="utf-8")
            self.assertEqual(check_outline_coverage.module_names(p), ["能量管理", "交易辅助"])


class ModuleNamesPriorityTests(unittest.TestCase):
    def _names(self, text: str) -> list[str]:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "需求清单.md"
            p.write_text(text, encoding="utf-8")
            return check_outline_coverage.module_names(p)

    def test_prefixed_headings_exclude_plain_h2(self):
        text = "## 模块·发电聚合\n内容\n## 模块·储能聚合\n内容\n## 子功能清单（辅助）\n甲、乙\n"
        self.assertEqual(self._names(text), ["发电聚合", "储能聚合"])

    def test_legacy_all_h2_when_no_prefix(self):
        text = "## 发电聚合\n内容\n## 储能聚合\n内容\n"
        self.assertEqual(self._names(text), ["发电聚合", "储能聚合"])


class SkeletonTests(unittest.TestCase):
    def test_skeleton_contains_machine_conventions(self):
        self.assertIn("## 模块·", extract_requirements.SKELETON)
        self.assertIn("不读表格行", extract_requirements.SKELETON)
        self.assertIn("### ", extract_requirements.SKELETON)


if __name__ == "__main__":
    unittest.main()
