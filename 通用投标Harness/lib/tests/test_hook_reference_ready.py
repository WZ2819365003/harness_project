import json
import tempfile
import unittest
from pathlib import Path

import hook_reference_ready as hook


class HookReferenceReadyTests(unittest.TestCase):
    def _write_ready_fanshi_a_project(self, root: Path, harness_root: Path):
        inputs = root / "inputs"
        for cat, fn in (("招标文件", "招标.docx"), ("技术规范书", "规范.docx"), ("标书模板", "模板.docx")):
            p = inputs / cat / fn
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"docx placeholder")
        (inputs / "归档清单.json").write_text(
            json.dumps(
                {
                    "必备检查": {"招标文件": True, "技术规范书": True, "标书模板": True},
                    "主文件": {
                        "招标文件": "inputs/招标文件/招标.docx",
                        "技术规范书": "inputs/技术规范书/规范.docx",
                        "标书模板": "inputs/标书模板/模板.docx",
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        corpus = harness_root / "参考语料" / "天津生态城"
        corpus.mkdir(parents=True, exist_ok=True)
        (corpus / "0425_培训方案.md").write_text("x", encoding="utf-8")
        (root / "config").mkdir()
        (root / "config" / "项目配置.json").write_text(
            json.dumps({"范式": "A", "映射表": "config/映射表.md"}, ensure_ascii=False),
            encoding="utf-8",
        )
        (root / "config" / "业务素材库.md").write_text("# 业务素材库\n", encoding="utf-8")
        (root / "config" / "样板确认.md").write_text("状态：已确认\n", encoding="utf-8")
        (root / "config" / "映射表.md").write_text(
            "| 单元 | 锁定参考md | 取什么 |\n|---|---|---|\n| 培训方案 | 参考语料/天津生态城/0425_培训方案.md | 取整章 |\n",
            encoding="utf-8",
        )

    def test_blocks_fanshi_a_draft_write_without_required_context(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "project"
            root.mkdir()
            (root / "config").mkdir()
            (root / "config" / "项目配置.json").write_text(
                json.dumps({"范式": "A", "映射表": "config/映射表.md"}, ensure_ascii=False),
                encoding="utf-8",
            )
            event = {
                "tool_name": "Write",
                "tool_input": {"file_path": str(root / "草稿" / "07_服务方案.md")},
            }

            code, payload = hook.evaluate_event(event, root, root)

        self.assertEqual(code, 2)
        self.assertIn("blocking", payload)
        self.assertIn("业务素材库", payload)
        self.assertIn("映射表", payload)
        self.assertIn("样板确认", payload)
        self.assertIn("总述 + 子功能逐段展开", payload)

    def test_blocks_fanshi_a_draft_write_without_active_task_and_reference_pack(self):
        with tempfile.TemporaryDirectory() as td:
            harness_root = Path(td) / "harness"
            root = harness_root / "project"
            root.mkdir(parents=True)
            self._write_ready_fanshi_a_project(root, harness_root)
            event = {
                "tool_name": "Write",
                "tool_input": {"file_path": str(root / "草稿" / "07_服务方案.md")},
            }

            code, payload = hook.evaluate_event(event, root, harness_root)

        self.assertEqual(code, 2)
        self.assertIn("写作任务清单", payload)

    def test_allows_fanshi_a_draft_write_with_active_task_and_reference_pack(self):
        with tempfile.TemporaryDirectory() as td:
            harness_root = Path(td) / "harness"
            root = harness_root / "project"
            root.mkdir(parents=True)
            self._write_ready_fanshi_a_project(root, harness_root)
            (root / "config" / "写作任务清单.md").write_text(
                "\n".join(
                    [
                        "| 状态 | 块ID | 标题 | 块型 | 需求切片 | 格式参考 | 允许写入范围 |",
                        "|---|---|---|---|---|---|---|",
                        "| active | 3.2.1 | 用户管理 | H5 | 评分点 | config/retrieval_log/3.2.1.md | 草稿/07.md#3.2.1 |",
                    ]
                ),
                encoding="utf-8",
            )
            (root / "config" / "retrieval_log").mkdir()
            (root / "config" / "retrieval_log" / "3.2.1.md").write_text(
                "# 格式参考材料\n\n### 1. [格式参考] 天津培训方案\n"
                "- 来源：参考语料/天津生态城/0425_培训方案.md\n",
                encoding="utf-8",
            )
            event = {
                "tool_name": "Write",
                "tool_input": {"file_path": str(root / "草稿" / "07_服务方案.md")},
            }

            code, payload = hook.evaluate_event(event, root, harness_root)

        self.assertEqual(code, 0)
        self.assertIn("写作深度契约", payload)
        self.assertIn("业务场景", payload)
        self.assertIn("两阶段", payload)
        self.assertIn("第一阶段", payload)
        self.assertIn("第二阶段", payload)
        self.assertIn("正文与必要[TABLE]表格", payload)
        self.assertIn("多个真实独立要素再拆四级", payload)
        self.assertIn("三级只有一个要素不深化", payload)

    def test_non_fanshi_a_draft_write_gets_depth_context(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "project"
            root.mkdir()
            (root / "config").mkdir()
            (root / "config" / "项目配置.json").write_text(
                json.dumps({"范式": "B"}, ensure_ascii=False),
                encoding="utf-8",
            )
            event = {
                "tool_name": "Write",
                "tool_input": {"file_path": str(root / "草稿" / "07_服务方案.md")},
            }

            code, payload = hook.evaluate_event(event, root, root)

        self.assertEqual(code, 0)
        self.assertIn("写作深度契约", payload)

    def test_ignores_non_draft_markdown_write(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "project"
            root.mkdir()
            event = {
                "tool_name": "Write",
                "tool_input": {"file_path": str(root / "config" / "大纲.md")},
            }

            code, payload = hook.evaluate_event(event, root, root)

        self.assertEqual(code, 0)
        self.assertEqual(payload, "")


if __name__ == "__main__":
    unittest.main()
