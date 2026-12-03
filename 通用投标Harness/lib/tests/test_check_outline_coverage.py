from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import json

import check_outline_coverage as cov


class OutlineCoverageTests(unittest.TestCase):
    def test_norm_strips_numbering_and_markdown(self):
        self.assertEqual(cov._norm("#### 7.3.1 平台基础与资产接入"), "平台基础与资产接入")
        self.assertEqual(cov._norm("## 三、系统详细功能设计（12分）"), "系统详细功能设计12分")
        self.assertEqual(cov._norm("- 3.2 核心能源资产管理（光伏/储能）"), "核心能源资产管理光伏储能")

    def test_covered_matches_module_inside_numbered_heading(self):
        heads = [cov._norm("#### 7.3.1 平台基础与资产接入"), cov._norm("## 二、工作大纲")]
        self.assertTrue(cov._covered("平台基础与资产接入", heads))
        self.assertFalse(cov._covered("电力交易", heads))

    def test_module_names_parses_requirement_tree(self):
        p = Path(tempfile.mktemp(suffix=".md"))
        p.write_text(
            "# 需求清单\n## 模块 · 平台基础与资产接入\n### 统一物联接入\n"
            "- **多协议接入**：x\n## 模块 · 电力交易\n### 交易看板\n",
            encoding="utf-8",
        )
        self.assertEqual(cov.module_names(p), ["平台基础与资产接入", "电力交易"])

    def test_score_item_names_strips_circled_and_flags_func_design(self):
        cfg = {
            "技术标起始章号": 7,
            "章节": {"07": {"章号": 7, "评分子项": [
                "①需求理解描述（12分）：x",
                "③系统详细功能设计（12分）：y",
            ]}},
        }
        items = cov.score_item_names(cfg)
        self.assertEqual(items[0], ("需求理解描述", False))
        self.assertEqual(items[1], ("系统详细功能设计", True))

    def test_framework_and_score_titles_parse_technical_chapters_only(self):
        cfg = {
            "技术标起始章号": 2,
            "章节": {
                "1": {"章号": 1, "标题": "商务文件", "评分项标题": ["商务偏差"]},
                "2": {"章号": 2, "标题": "技术服务方案", "评分项标题": ["总体技术方案", "功能模块介绍"]},
                "8": {"章号": 8, "标题": "其他文件资料", "评分项标题": ["点对点应答"]},
            },
        }
        self.assertEqual(cov.framework_chapter_names(cfg), ["技术服务方案", "其他文件资料"])
        self.assertEqual(cov.score_title_names(cfg), ["总体技术方案", "功能模块介绍", "点对点应答"])

    def test_outline_headings_collects_headings_and_bullets(self):
        p = Path(tempfile.mktemp(suffix=".md"))
        p.write_text("# 大纲\n## 一、需求理解\n- 1.1 背景\n正文不算\n", encoding="utf-8")
        heads = cov.outline_headings(p)
        self.assertIn("## 一、需求理解", heads)
        self.assertIn("- 1.1 背景", heads)
        self.assertNotIn("正文不算", heads)

    def test_check_blocks_outline_missing_framework_chapters(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            config = root / "config"
            config.mkdir()
            (config / "项目配置.json").write_text(json.dumps({
                "技术标起始章号": 1,
                "章节": {
                    "1": {"章号": 1, "标题": "科技项目技术服务方案", "评分子项": ["平台功能设计（15分）"]},
                    "2": {"章号": 2, "标题": "组织机构框图", "评分子项": ["项目负责人（10分）"]},
                    "8": {"章号": 8, "标题": "其他文件资料", "评分子项": ["点对点应答"]},
                },
            }, ensure_ascii=False), encoding="utf-8")
            (config / "需求清单.md").write_text("## 模块·平台功能设计\n", encoding="utf-8")
            outline = root / "大纲.md"
            outline.write_text(
                "# 技术标大纲\n## 一、科技项目技术服务方案\n"
                "- 平台功能设计\n- 项目负责人\n- 点对点应答\n",
                encoding="utf-8",
            )

            with patch.object(cov, "CONFIG", config):
                result = cov.check(outline)

        self.assertFalse(result["passed"])
        self.assertIn("组织机构框图", "、".join(result["framework_missing"]))
        self.assertIn("其他文件资料", "、".join(result["framework_missing"]))

    def test_check_blocks_outline_missing_score_items(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            config = root / "config"
            config.mkdir()
            (config / "项目配置.json").write_text(json.dumps({
                "技术标起始章号": 1,
                "章节": {
                    "1": {
                        "章号": 1,
                        "标题": "科技项目技术服务方案",
                        "评分子项": ["山东二期虚拟电厂平台安全防护（5分）"],
                        "评分项标题": ["虚拟电厂网络安全拓扑方案"],
                    },
                },
            }, ensure_ascii=False), encoding="utf-8")
            (config / "需求清单.md").write_text("## 模块·平台功能设计\n", encoding="utf-8")
            outline = root / "大纲.md"
            outline.write_text("# 技术标大纲\n## 一、科技项目技术服务方案\n- 平台功能设计\n", encoding="utf-8")

            with patch.object(cov, "CONFIG", config):
                result = cov.check(outline)

        self.assertFalse(result["passed"])
        self.assertIn("山东二期虚拟电厂平台安全防护", "、".join(result["items_missing"]))
        self.assertIn("虚拟电厂网络安全拓扑方案", "、".join(result["score_titles_missing"]))


class ConstraintCoverageTests(unittest.TestCase):
    """S2 覆盖闸（合并后）：只留既有闸未覆盖的『进度节存在性』；业务应用表功能项/子项
    已并入 需求清单.md，由既有 module_names 模块覆盖闸接管，不在此重复。"""

    def test_empty_constraints_no_effect(self):
        cc = cov.constraint_coverage([], ["任意"])
        self.assertFalse(cc["schedule_required"])
        self.assertFalse(cc["schedule_section_present"])

    def test_schedule_guard_section_not_mistaken_for_schedule(self):
        # "进度保障措施" 不是排期节，不能蒙混（P2-3）
        cons = [{"category": ["schedule"], "value": "阶段一"}]
        heads = [cov._norm(h) for h in ["## 进度保障措施", "### 进度控制机制"]]
        cc = cov.constraint_coverage(cons, heads)
        self.assertTrue(cc["schedule_required"])
        self.assertFalse(cc["schedule_section_present"])

    def test_real_schedule_section_present(self):
        cons = [{"category": ["schedule"], "value": "阶段一"}]
        heads = [cov._norm(h) for h in ["## 项目实施进度计划", "### 总体进度"]]
        self.assertTrue(cov.constraint_coverage(cons, heads)["schedule_section_present"])

    def test_std_section_missing_is_warn_by_default(self):
        # 普通保障项仍作提醒；未启用点对点时不凭通用清单要求补写。
        heads = [cov._norm(h) for h in ["## 需求分析", "## 服务保障方案", "### 安全应急响应", "### 培训方案"]]
        sc = cov.std_section_coverage({}, heads)
        self.assertNotIn("点对点应答", sc["std_missing_warn"])
        self.assertIn("质量保证", sc["std_missing_warn"])
        self.assertEqual(sc["std_missing_error"], [])          # 未标必备 → 不升 ERROR
        self.assertNotIn("应急预案", sc["std_missing_warn"])   # 应急已覆盖

    def test_std_section_config_required_becomes_error(self):
        # config『必备章节』列了点对点应答，大纲缺 → 升 ERROR
        heads = [cov._norm(h) for h in ["## 需求分析"]]
        sc = cov.std_section_coverage({"必备章节": ["点对点应答"]}, heads)
        self.assertIn("点对点应答", sc["std_missing_error"])
        self.assertNotIn("点对点应答", sc["std_missing_warn"])

    def test_enabled_point_to_point_cannot_be_satisfied_by_a_deviation_table(self):
        sc = cov.std_section_coverage({"点对点应答": {"启用": True}}, [cov._norm("技术偏离表")])
        self.assertIn("点对点应答", sc["std_missing_error"])

    def test_single_element_third_level_is_checked_on_software_outline(self):
        text = "# 第三章 平台功能\n## 3.1 平台\n### 3.1.6 消息中心\n#### 3.1.6.1 消息中心\n- 写作要素：事件提醒。\n"
        warnings = cov.single_child_warnings(text)
        self.assertEqual(len(warnings), 1)
        self.assertIn("单子标题", warnings[0])
        self.assertEqual(cov.single_child_warnings(text.replace("#### 3.1.6.1 消息中心\n", "")), [])
        self.assertEqual(cov.single_child_warnings(text + "#### 3.1.6.2 消息办理\n"), [])

    def test_single_child_check_is_wired_into_the_normal_coverage_result(self):
        with tempfile.TemporaryDirectory() as td:
            config = Path(td) / "config"
            config.mkdir()
            (config / "项目配置.json").write_text('{"方案路由":"软件平台类"}', encoding="utf-8")
            outline = config / "大纲.md"
            outline.write_text("# 平台\n## 功能\n### 消息中心\n#### 消息中心\n正文\n", encoding="utf-8")
            with patch.object(cov, "CONFIG", config):
                result = cov.check(outline)
            self.assertTrue(result["passed"])
            self.assertIn("单子标题", "；".join(result["warnings"]))

    def test_corrupt_constraints_json_blocks(self):
        # 项目约束.json 存在但损坏 → 硬阻断，不静默 PASS（P2-4）
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            config = root / "config"
            config.mkdir()
            (config / "项目配置.json").write_text(json.dumps({
                "技术标起始章号": 1,
                "章节": {"1": {"章号": 1, "标题": "技术方案", "评分子项": []}},
            }, ensure_ascii=False), encoding="utf-8")
            (config / "需求清单.md").write_text("", encoding="utf-8")
            (config / "项目约束.json").write_text("{ 坏的 json ", encoding="utf-8")
            outline = root / "大纲.md"
            outline.write_text("# 大纲\n## 一、技术方案\n- 总体架构\n", encoding="utf-8")
            with patch.object(cov, "CONFIG", config):
                result = cov.check(outline)
        self.assertFalse(result["passed"])
        self.assertIn("约束事实源不可用", "、".join(result["errors"]))

    def test_check_blocks_outline_missing_schedule_section(self):
        # 有进度约束、但大纲无排期节 → 硬阻断（进度须照规范书排期）
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            config = root / "config"
            config.mkdir()
            (config / "项目配置.json").write_text(json.dumps({
                "技术标起始章号": 1,
                "章节": {"1": {"章号": 1, "标题": "技术方案", "评分子项": []}},
            }, ensure_ascii=False), encoding="utf-8")
            (config / "需求清单.md").write_text("", encoding="utf-8")
            (config / "项目约束.json").write_text(json.dumps({
                "constraints": [{"category": ["schedule"], "value": "阶段一"}]
            }, ensure_ascii=False), encoding="utf-8")
            outline = root / "大纲.md"
            outline.write_text("# 大纲\n## 一、技术方案\n- 总体架构\n", encoding="utf-8")
            with patch.object(cov, "CONFIG", config):
                result = cov.check(outline)
        self.assertFalse(result["passed"])
        self.assertIn("进度", "、".join(result["errors"]))


if __name__ == "__main__":
    unittest.main()
