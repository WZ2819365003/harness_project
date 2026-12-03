import unittest

import check_figure_coverage as cov


class CheckFigureCoverageTests(unittest.TestCase):
    def test_classify_counts_each_visual_type(self):
        body = ("[IMAGE_ASSET: 素材库/x.png | 真截]\n"
                "[IMAGE: 实况图。深色大屏 | 图]\n"
                "[IMAGE: 流程图。白底 | 图]\n"
                "[IMAGE: 非实况图。白底 | 图]\n"
                "[TABLE: 表]")
        asset, live, diag, tbl = cov.classify(body)
        self.assertEqual((asset, live, diag, tbl), (1, 1, 2, 1))

    def test_parse_subsections_scoped(self):
        lines = ("## 5.6 功能设计\n"
                 "#### 模块\n"
                 "##### 子功能一\n正文\n[TABLE: t]\n"
                 "##### 子功能二\n正文2\n"
                 "## 5.7 人员\n"
                 "#### 模块X\n##### 不该出现\n正文\n").split("\n")
        subs = cov.parse_subsections(lines, "5.6")
        titles = [s[1] for s in subs]
        self.assertEqual(titles, ["子功能一", "子功能二"])
        # 每条带模块名与内容
        self.assertEqual(subs[0][0], "模块")
        self.assertIn("[TABLE: t]", subs[0][2])


if __name__ == "__main__":
    unittest.main()


class ClassifyAndFloorTests(unittest.TestCase):
    """缺陷C修复回归：架构图/示意图 标签计入；全文口径含章节级图。"""

    def test_classify_counts_arch_and_diagram_labels(self):
        import check_figure_coverage as cov
        body = ("[IMAGE: 架构图。某平台总体架构 | 架构图]\n"
                "[IMAGE: 示意图。某流程示意 | 示意图]\n"
                "[IMAGE: 流程图。某闭环 | 流程图]\n"
                "[IMAGE: 非实况图。某分层 | 分层图]\n"
                "[IMAGE_ASSET: 素材库/x.png | 实况]\n")
        asset, live, diag, tbl = cov.classify(body)
        self.assertEqual(asset, 1)
        self.assertEqual(diag, 4)  # 架构图+示意图+流程图+非实况图 全计入


class PlannedEnforcementTests(unittest.TestCase):
    """配图预声明（图谱 planned 段）→ 每功能子项图数/类型强制（点2）。"""
    def _subs(self):
        return [
            ("主网侧储能优化配置", "惯量支撑匹配验证", "引出。\n[IMAGE: 流程图。惯量 | 图1]"),
            ("主网侧储能优化配置", "储能规划方案生成", "引出。\n[IMAGE: 非实况图。方案 | 图2]"),
        ]

    def test_min_figures_shortfall_flagged(self):
        plan = {cov._norm_unit("储能规划方案生成"): {"unit": "储能规划方案生成", "min_figures": 2}}
        viol = cov.check_planned(self._subs(), plan)
        self.assertTrue(any("储能规划方案生成" in v and "图 1<声明 2" in v for v in viol))

    def test_declared_type_missing_flagged(self):
        # 声明要实况图，实际只有流程图（解释类）→ 缺声明类型
        plan = {cov._norm_unit("惯量支撑匹配验证"): {"unit": "惯量支撑匹配验证", "types": ["实况图"]}}
        viol = cov.check_planned(self._subs(), plan)
        self.assertTrue(any("惯量支撑匹配验证" in v and "缺声明图类型" in v for v in viol))

    def test_satisfied_declaration_no_violation(self):
        plan = {cov._norm_unit("惯量支撑匹配验证"): {"unit": "惯量支撑匹配验证", "min_figures": 1, "types": ["流程图"]}}
        self.assertEqual(cov.check_planned(self._subs(), plan), [])

    def test_no_plan_no_effect(self):
        self.assertEqual(cov.check_planned(self._subs(), {}), [])

    def test_registered_live_asset_satisfies_live_only(self):
        subs = [("M", "监控", "[IMAGE_ASSET: 素材库/真截.png | 监控]")]
        plan = {cov._norm_unit("监控"): {"unit": "监控", "types": ["实况图"]}}
        types = {"素材库/真截.png": "实况图"}
        self.assertEqual(cov.check_planned(subs, plan, asset_types=types), [])
        plan[cov._norm_unit("监控")]["types"] = ["非实况图"]
        self.assertTrue(cov.check_planned(subs, plan, asset_types=types))

    def test_generated_asset_cannot_satisfy_live_declaration(self):
        subs = [("M", "监控", "[IMAGE_ASSET: 素材库/生成.png | 图]")]
        plan = {cov._norm_unit("监控"): {"unit": "监控", "types": ["实况图"]}}
        self.assertTrue(cov.check_planned(subs, plan, asset_types={"素材库/生成.png": "非实况图"}))

    def test_unknown_asset_retains_explanatory_fallback(self):
        subs = [("M", "监控", "[IMAGE_ASSET: 素材库/未知.png | 图]")]
        plan = {cov._norm_unit("监控"): {"unit": "监控", "types": ["非实况图"]}}
        self.assertEqual(cov.check_planned(subs, plan), [])

    def test_cli_filters_other_source_draft_and_uses_registered_type(self):
        import json, subprocess, sys, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "config").mkdir()
            (root / "草稿").mkdir()
            md = root / "草稿" / "01.md"
            md.write_text("## 系统功能\n### 监控\n#### 状态\n说明。\n[IMAGE_ASSET: 素材库/真截.png | 图]\n", encoding="utf-8")
            plan = {"planned": [
                {"unit": "监控", "source_draft": "01.md", "types": ["实况图"]},
                {"unit": "其他章", "source_draft": "02.md", "min_figures": 2}],
                "images": [{"file": "素材库/真截.png", "type": "实况图"}]}
            (root / "config" / "配图图谱.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
            result = subprocess.run([sys.executable, str(Path(cov.__file__)), str(md), "--strict"],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("核 1 个功能子项", result.stdout)

    def test_min_tables_enforced(self):
        plan = {cov._norm_unit("惯量支撑匹配验证"): {"unit": "惯量支撑匹配验证", "min_tables": 1}}
        # _subs 的惯量单元只有图无表 → 表不足
        self.assertTrue(any("表" in v and "声明" in v for v in cov.check_planned(self._subs(), plan)))

    def test_position_table_before_figure_flagged(self):
        subs = [("M", "惯量支撑匹配验证", "引出。\n[TABLE: t]\n[IMAGE: 流程图。x|图]")]
        plan = {cov._norm_unit("惯量支撑匹配验证"): {"unit": "惯量支撑匹配验证", "position": "段→图→段→表"}}
        self.assertTrue(any("位置" in v for v in cov.check_planned(subs, plan)))

    def test_declared_unit_missing_from_draft_flagged(self):
        # 声明"全景方案导出"，但 _subs 无此单元 → 漏写
        plan = {cov._norm_unit("全景方案导出"): {"unit": "全景方案导出", "min_figures": 1}}
        self.assertTrue(any("漏写" in v for v in cov.check_planned(self._subs(), plan)))


class FigurePlanSchemaTests(unittest.TestCase):
    """配图图谱两形兼容 + planned 空时回落扁平 list（不惊扰既有登记表）。"""
    def test_list_shape_read_as_images(self):
        import figure_plan
        import tempfile, json
        from pathlib import Path
        p = Path(tempfile.mktemp(suffix=".json"))
        p.write_text(json.dumps([{"index": 1, "file": "x.png"}]), encoding="utf-8")
        self.assertEqual(len(figure_plan.images(p)), 1)
        self.assertEqual(figure_plan.planned(p), [])

    def test_object_shape_roundtrip_and_fallback(self):
        import figure_plan
        import tempfile, json
        from pathlib import Path
        p = Path(tempfile.mktemp(suffix=".json"))
        figure_plan.dump(p, {"planned": [{"unit": "x"}], "images": [{"index": 1}]})
        self.assertIsInstance(json.loads(p.read_text(encoding="utf-8")), dict)   # 有 planned → 对象形
        self.assertEqual(len(figure_plan.planned(p)), 1)
        figure_plan.dump(p, {"planned": [], "images": [{"index": 1}]})
        self.assertIsInstance(json.loads(p.read_text(encoding="utf-8")), list)   # planned 空 → 回落扁平 list


class LeafScopeAndExemptionTests(unittest.TestCase):
    """降级按 #### 盘点时只盘核心方案章；书面豁免须带理由，可落在叶子或其上级模块。"""

    def test_support_chapter_leaves_not_counted_in_fallback(self):
        lines = ["## 系统功能", "### 资源模块", "#### 资源接入", "正文",
                 "## 培训方案", "### 培训大纲", "#### 终端用户培训", "正文"]
        scope = cov.leaf_scope(lines, "####")
        self.assertTrue(scope[("资源模块", "资源接入")])
        self.assertFalse(scope[("培训大纲", "终端用户培训")])
        self.assertEqual(cov.leaf_scope(lines, "#####"), {})   # 有 ##### 时功能子项全盘

    def test_exemption_requires_reason(self):
        import json, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "项目配置.json"
            f.write_text(json.dumps({"配图豁免": {"运维报告": "总表承载", "知识库": " "}}, ensure_ascii=False),
                         encoding="utf-8")
            ex = cov.exemptions(f)
            self.assertIn(cov._norm_unit("运维报告"), ex)
            self.assertNotIn(cov._norm_unit("知识库"), ex)

    def test_used_exemption_printed_in_gate_output(self):
        import json, subprocess, sys, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "config").mkdir(); (root / "草稿").mkdir()
            (root / "config" / "项目配置.json").write_text(
                json.dumps({"配图豁免": {"运维报告": "总表统一承载"}}, ensure_ascii=False), encoding="utf-8")
            md = root / "草稿" / "x.md"
            md.write_text("## 系统功能\n### 资源模块\n#### 运维报告\n正文\n", encoding="utf-8")
            script = Path(cov.__file__)
            out = subprocess.run([sys.executable, str(script), str(md)], capture_output=True, text=True).stdout
            self.assertIn("配图豁免（需人工确认）", out)
            self.assertIn("◇ 运维报告 —— 理由：总表统一承载", out)
