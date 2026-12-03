import json
import tempfile
import unittest
from pathlib import Path

import harness_doctor as doctor


class HarnessDoctorTests(unittest.TestCase):
    def _write_valid_manifest(self, root: Path):
        inputs = root / "inputs"
        bid = inputs / "招标文件" / "招标.docx"
        spec = inputs / "技术规范书" / "规范.docx"
        tmpl = inputs / "标书模板" / "模板.docx"
        for p in (bid, spec, tmpl):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"docx placeholder")
        (inputs / "归档清单.json").write_text(
            json.dumps(
                {
                    "必备检查": {
                        "招标文件": True,
                        "技术规范书": True,
                        "标书模板": True,
                    },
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

    def _write_active_writing_task(self, root: Path, task_id: str = "3.2.1"):
        (root / "config").mkdir(exist_ok=True)
        (root / "config" / "写作任务清单.md").write_text(
            "\n".join(
                [
                    "| 状态 | 块ID | 标题 | 块型 | 需求切片 | 格式参考 | 允许写入范围 |",
                    "|---|---|---|---|---|---|---|",
                    f"| active | {task_id} | 用户管理 | H5 | 评分点:用户权限 | config/retrieval_log/{task_id}.md | 草稿/07_项目服务方案.md#{task_id} |",
                    "| pending | 3.2.2 | 告警管理 | H5 | 评分点:告警闭环 |  | 草稿/07_项目服务方案.md#3.2.2 |",
                ]
            ),
            encoding="utf-8",
        )
        log_dir = root / "config" / "retrieval_log"
        log_dir.mkdir(exist_ok=True)
        (log_dir / f"{task_id}.md").write_text(
            "# 格式参考材料\n\n### 1. [格式参考] 天津培训方案\n"
            "- 来源：参考语料/天津生态城/0425_培训方案.md\n",
            encoding="utf-8",
        )

    def test_reports_missing_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "project"
            root.mkdir()

            checks = doctor.run_checks(root, root)

        codes = {c.code for c in checks if c.level == "ERROR"}
        self.assertIn("manifest_missing", codes)

    def test_accepts_manifest_with_existing_required_files(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "project"
            root.mkdir()
            self._write_valid_manifest(root)

            checks = doctor.run_checks(root, root)

        errors = [c for c in checks if c.level == "ERROR"]
        self.assertEqual(errors, [])

    def test_warns_when_locked_reference_segment_is_missing(self):
        with tempfile.TemporaryDirectory() as td:
            harness_root = Path(td) / "harness"
            root = harness_root / "project"
            root.mkdir(parents=True)
            self._write_valid_manifest(root)
            (root / "config").mkdir()
            (root / "config" / "项目配置.json").write_text(
                json.dumps(
                    {
                        "范式": "A",
                        "映射表": "config/映射表.md",
                        "参考成品目录": "examples/不存在",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (root / "config" / "映射表.md").write_text(
                "\n".join(
                    [
                        "| 单元 | 锁定参考md | 取什么 |",
                        "|---|---|---|",
                        "| 培训方案 | 参考语料/天津生态城/0425_培训方案.md | 取整章 |",
                    ]
                ),
                encoding="utf-8",
            )

            checks = doctor.run_checks(root, harness_root)

        codes = {c.code for c in checks if c.level == "ERROR"}
        self.assertIn("mapping_reference_unresolved", codes)

    def test_fanshi_a_requires_business_material_mapping_and_sample_confirmation(self):
        with tempfile.TemporaryDirectory() as td:
            harness_root = Path(td) / "harness"
            root = harness_root / "project"
            root.mkdir(parents=True)
            self._write_valid_manifest(root)
            (root / "config").mkdir()
            (root / "config" / "项目配置.json").write_text(
                json.dumps({"范式": "A", "映射表": "config/映射表.md"}, ensure_ascii=False),
                encoding="utf-8",
            )

            checks = doctor.run_checks(root, harness_root)

        errors = {c.code for c in checks if c.level == "ERROR"}
        self.assertIn("business_material_missing", errors)
        self.assertIn("mapping_missing", errors)
        self.assertIn("sample_confirmation_missing", errors)
        self.assertIn("writing_task_list_missing", errors)

    def test_fanshi_a_accepts_confirmed_sample_and_locked_mapping(self):
        with tempfile.TemporaryDirectory() as td:
            harness_root = Path(td) / "harness"
            root = harness_root / "project"
            root.mkdir(parents=True)
            self._write_valid_manifest(root)
            corpus = harness_root / "参考语料" / "天津生态城"
            corpus.mkdir(parents=True)
            (corpus / "0425_培训方案.md").write_text("x", encoding="utf-8")
            (root / "config").mkdir()
            (root / "config" / "项目配置.json").write_text(
                json.dumps({"范式": "A", "映射表": "config/映射表.md"}, ensure_ascii=False),
                encoding="utf-8",
            )
            (root / "config" / "业务素材库.md").write_text("# 业务素材库\n", encoding="utf-8")
            (root / "config" / "样板确认.md").write_text("状态：已确认\n", encoding="utf-8")
            self._write_active_writing_task(root)
            (root / "config" / "映射表.md").write_text(
                "\n".join(
                    [
                        "| 单元 | 锁定参考md | 取什么 |",
                        "|---|---|---|",
                        "| 培训方案 | 参考语料/天津生态城/0425_培训方案.md | 取整章 |",
                    ]
                ),
                encoding="utf-8",
            )

            checks = doctor.run_checks(root, harness_root)

        errors = {c.code for c in checks if c.level == "ERROR"}
        self.assertNotIn("business_material_missing", errors)
        self.assertNotIn("mapping_missing", errors)
        self.assertNotIn("sample_confirmation_missing", errors)
        self.assertNotIn("sample_confirmation_unconfirmed", errors)
        self.assertNotIn("writing_task_list_missing", errors)
        self.assertNotIn("format_reference_missing", errors)
        self.assertNotIn("format_reference_empty", errors)  # helper 写的是有效 log

    def test_format_reference_empty_when_log_未召回(self):
        # retrieval log 存在但只有"未召回格式参考"——文件在 ≠ 真召回，应报 format_reference_empty。
        with tempfile.TemporaryDirectory() as td:
            harness_root = Path(td) / "harness"
            root = harness_root / "project"
            root.mkdir(parents=True)
            self._write_valid_manifest(root)
            (root / "config").mkdir(exist_ok=True)
            (root / "config" / "项目配置.json").write_text(
                json.dumps({"范式": "A", "映射表": "config/映射表.md"}, ensure_ascii=False),
                encoding="utf-8",
            )
            (root / "config" / "业务素材库.md").write_text("# 业务素材库\n", encoding="utf-8")
            (root / "config" / "样板确认.md").write_text("状态：已确认\n", encoding="utf-8")
            (root / "config" / "映射表.md").write_text("| 单元 | 锁定参考md | 取什么 |\n|---|---|---|\n", encoding="utf-8")
            self._write_active_writing_task(root)
            # 覆盖成"未召回"空 log
            (root / "config" / "retrieval_log" / "3.2.1.md").write_text(
                "# 格式参考材料\n\n未召回格式参考材料。\n", encoding="utf-8")

            checks = doctor.run_checks(root, harness_root)

        codes = {c.code for c in checks if c.level == "ERROR"}
        self.assertIn("format_reference_empty", codes)

    def test_fanshi_a_requires_one_active_task_and_matching_reference_log(self):
        with tempfile.TemporaryDirectory() as td:
            harness_root = Path(td) / "harness"
            root = harness_root / "project"
            root.mkdir(parents=True)
            self._write_valid_manifest(root)
            corpus = harness_root / "参考语料" / "天津生态城"
            corpus.mkdir(parents=True)
            (corpus / "0425_培训方案.md").write_text("x", encoding="utf-8")
            (root / "config").mkdir()
            (root / "config" / "项目配置.json").write_text(
                json.dumps({"范式": "A", "映射表": "config/映射表.md"}, ensure_ascii=False),
                encoding="utf-8",
            )
            (root / "config" / "业务素材库.md").write_text("# 业务素材库\n", encoding="utf-8")
            (root / "config" / "样板确认.md").write_text("状态：已确认\n", encoding="utf-8")
            (root / "config" / "映射表.md").write_text(
                "\n".join(
                    [
                        "| 单元 | 锁定参考md | 取什么 |",
                        "|---|---|---|",
                        "| 培训方案 | 参考语料/天津生态城/0425_培训方案.md | 取整章 |",
                    ]
                ),
                encoding="utf-8",
            )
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

            checks = doctor.run_checks(root, harness_root)

        errors = {c.code for c in checks if c.level == "ERROR"}
        self.assertIn("format_reference_missing", errors)

    def test_fanshi_a_rejects_multiple_active_writing_tasks(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "project"
            root.mkdir()
            self._write_valid_manifest(root)
            (root / "config").mkdir()
            (root / "config" / "项目配置.json").write_text(
                json.dumps({"范式": "A"}, ensure_ascii=False),
                encoding="utf-8",
            )
            (root / "config" / "业务素材库.md").write_text("# 业务素材库\n", encoding="utf-8")
            (root / "config" / "样板确认.md").write_text("状态：已确认\n", encoding="utf-8")
            (root / "config" / "写作任务清单.md").write_text(
                "\n".join(
                    [
                        "| 状态 | 块ID | 标题 | 块型 | 需求切片 | 格式参考 | 允许写入范围 |",
                        "|---|---|---|---|---|---|---|",
                        "| active | 3.2.1 | 用户管理 | H5 | 评分点 | config/retrieval_log/3.2.1.md | 草稿/07.md#3.2.1 |",
                        "| active | 3.2.2 | 告警管理 | H5 | 评分点 | config/retrieval_log/3.2.2.md | 草稿/07.md#3.2.2 |",
                    ]
                ),
                encoding="utf-8",
            )

            checks = doctor.run_checks(root, root)

        errors = {c.code for c in checks if c.level == "ERROR"}
        self.assertIn("writing_task_active_multiple", errors)

    def test_range_lock_tolerates_numbering_gaps(self):
        """区间锁（如 0425~0440）只要解析出≥1段就算通过，不因成品编号跳号误报。"""
        with tempfile.TemporaryDirectory() as td:
            harness_root = Path(td) / "harness"
            root = harness_root / "project"
            root.mkdir(parents=True)
            self._write_valid_manifest(root)
            # 区间内只放 0425 与 0431（0426~0430、0432~0440 为空档）
            corpus = harness_root / "参考语料" / "天津生态城"
            corpus.mkdir(parents=True)
            (corpus / "0425_培训方案.md").write_text("x", encoding="utf-8")
            (corpus / "0431_内容五大模块.md").write_text("x", encoding="utf-8")
            (root / "config").mkdir()
            (root / "config" / "项目配置.json").write_text(
                json.dumps({"范式": "A", "映射表": "config/映射表.md"}, ensure_ascii=False),
                encoding="utf-8",
            )
            (root / "config" / "映射表.md").write_text(
                "\n".join(
                    [
                        "| 单元 | 锁定参考md | 取什么 |",
                        "|---|---|---|",
                        "| 培训方案 | 参考语料/天津生态城/0425~0440 | 取整章 |",
                    ]
                ),
                encoding="utf-8",
            )

            checks = doctor.run_checks(root, harness_root)

        codes = {c.code for c in checks if c.level == "WARN"}
        self.assertNotIn("mapping_reference_unresolved", codes)

    def test_spec_folded_into_tender_is_warn_not_error(self):
        """技术规范书未单列但招标文件在（单文件招标）→ 提示不阻断。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "project"
            root.mkdir()
            inputs = root / "inputs"
            for cat, fn in (("招标文件", "招标.docx"), ("标书模板", "模板.docx")):
                p = inputs / cat / fn
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"docx placeholder")
            (inputs / "归档清单.json").write_text(
                json.dumps(
                    {
                        "必备检查": {"招标文件": True, "技术规范书": False, "标书模板": True},
                        "主文件": {
                            "招标文件": "inputs/招标文件/招标.docx",
                            "标书模板": "inputs/标书模板/模板.docx",
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            checks = doctor.run_checks(root, root)

        error_codes = {c.code for c in checks if c.level == "ERROR"}
        warn_codes = {c.code for c in checks if c.level == "WARN"}
        self.assertNotIn("required_技术规范书_missing", error_codes)
        self.assertIn("spec_folded_in_tender", warn_codes)


if __name__ == "__main__":
    unittest.main()
