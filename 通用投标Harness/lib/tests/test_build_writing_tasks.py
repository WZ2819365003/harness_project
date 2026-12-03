import unittest
import tempfile
from pathlib import Path

import build_writing_tasks as tasks
import json
import pytest


def test_explicit_base_outline_cannot_bypass_a_required_refinement(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config/项目配置.json").write_text(json.dumps({"方案路由": "服务研究类"}), encoding="utf-8")
    base = tmp_path / "config/大纲.md"
    base.write_text("### 2.2 专题一\n", encoding="utf-8")
    with pytest.raises(ValueError, match="深化大纲"):
        tasks.validate_outline_source(tmp_path, base)


class BuildWritingTasksTests(unittest.TestCase):
    def test_rebuild_preserves_manual_plan_in_backup(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            old = "# 写作任务清单\n## 论证安排 3.1\n- 核心问题：接口失序\n"
            out = tasks.save_task_list(root, old)
            tasks.save_task_list(root, "# 新大纲任务\n")
            saved = list((root / "config/写作任务备份").glob("*.md"))
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0].read_text(), old)
            self.assertEqual(out.read_text(), "# 新大纲任务\n")
            tasks.save_task_list(root, "# 新大纲任务\n")
            self.assertEqual(len(list((root / "config/写作任务备份").glob("*.md"))), 1)

    def test_extracts_leaf_tasks_from_outline_headings(self):
        outline = "\n".join(
            [
                "# 投标技术方案大纲",
                "## 3 系统建设方案",
                "### 3.2 系统详细功能设计",
                "#### 3.2.1 用户管理",
                "- 覆盖组织、角色、权限、审计日志。",
                "#### 3.2.2 告警管理",
                "- 覆盖规则、通知、闭环处置。",
            ]
        )

        extracted = tasks.extract_tasks(outline)

        self.assertEqual([t.task_id for t in extracted], ["3.2.1", "3.2.2"])
        self.assertEqual(extracted[0].title, "用户管理")
        self.assertEqual(extracted[0].block_type, "H5")

    def test_mixed_depth_keeps_shallow_leaves(self):
        # 混合层级：7.1/7.2 是浅叶子，7.3.1/7.4.1 是深叶子，父节点 7.3/7.4 不算任务。
        outline = "\n".join(
            [
                "## 7.1 总体设计",
                "## 7.2 架构设计",
                "## 7.3 系统详细功能设计",
                "### 7.3.1 平台基础",
                "### 7.3.2 虚拟电厂运营",
                "## 7.4 实施方案",
                "### 7.4.1 实施组织",
            ]
        )
        ids = [t.task_id for t in tasks.extract_tasks(outline)]
        self.assertEqual(ids, ["7.1", "7.2", "7.3.1", "7.3.2", "7.4.1"])
        self.assertNotIn("7.3", ids)
        self.assertNotIn("7.4", ids)

    def test_render_tasks_allows_exactly_one_active_row(self):
        outline = "\n".join(
            [
                "#### 3.2.1 用户管理",
                "#### 3.2.2 告警管理",
            ]
        )
        extracted = tasks.extract_tasks(outline)

        rendered = tasks.render_tasks(extracted, active_id="3.2.1")

        self.assertIn("| active | 3.2.1 | 用户管理 |", rendered)
        self.assertIn("| pending | 3.2.2 | 告警管理 |", rendered)
        self.assertEqual(rendered.count("| active |"), 1)

    def test_argument_notes_do_not_change_active_task_parsing(self):
        from harness_doctor import _parse_writing_task_rows

        extracted = tasks.extract_tasks("### 3.1 接口接入\n### 3.2 优化求解")
        rendered = tasks.render_tasks(extracted, active_id="3.2")
        rendered += "\n## 论证安排 3.1\n- 核心问题：迟到数据处理\n- 展开方式：沿数据流转，保留异常边界\n"
        rows = _parse_writing_task_rows(rendered)
        self.assertEqual([row["块ID"] for row in rows], ["3.1", "3.2"])
        self.assertEqual([row["块ID"] for row in rows if row["状态"] == "active"], ["3.2"])


class BareOutlineTasksTests(unittest.TestCase):
    BARE = "\n".join([
        "## （一）需求分析方案 【评分子项：需求分析方案（12分）】",
        "- 写作要素：不是块",
        "### 现状分析",
        "### 系统功能设计",
        "#### 运营中心大屏",
        "##### 总览大屏",
        "##### 光伏监控大屏",
        "#### 区域用能管理",
        "##### 能源流向分析",
    ])

    def test_bare_outline_yields_positional_leaf_tasks(self):
        got = tasks.extract_tasks(self.BARE)
        self.assertEqual([t.task_id for t in got], ["1.1", "1.2.1.1", "1.2.1.2", "1.2.2.1"])
        self.assertEqual([t.title for t in got], ["现状分析", "总览大屏", "光伏监控大屏", "能源流向分析"])
        self.assertTrue(all("不是块" not in t.title for t in got))

    def test_numbered_outline_wins_over_bare_headings(self):
        mixed = "### 7.3 系统功能设计\n#### 7.3.1 运营中心大屏\n#### 无编号的杂项标题"
        self.assertEqual([t.task_id for t in tasks.extract_tasks(mixed)], ["7.3.1"])

    def test_is_bare_outline(self):
        self.assertTrue(tasks.is_bare_outline(self.BARE))
        self.assertFalse(tasks.is_bare_outline("### 7.3 系统功能设计"))

    def test_bare_rows_parse_downstream_and_note_rendered(self):
        from harness_doctor import _parse_writing_task_rows
        rendered = tasks.render_tasks(tasks.extract_tasks(self.BARE), active_id="1.2.1.1", note=tasks.BARE_NOTE)
        rows = _parse_writing_task_rows(rendered)
        self.assertEqual([r["块ID"] for r in rows if r["状态"] == "active"], ["1.2.1.1"])
        self.assertEqual(len(rows), 4)
        self.assertIn("裸标题", rendered)


if __name__ == "__main__":
    unittest.main()
