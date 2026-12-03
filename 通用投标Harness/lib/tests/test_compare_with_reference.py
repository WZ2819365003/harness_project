import tempfile
import unittest
from pathlib import Path

import compare_with_reference as compare


class CompareWithReferenceTests(unittest.TestCase):
    def test_parse_mapping_rows_accepts_chapter_word_heading(self):
        with tempfile.TemporaryDirectory() as td:
            mapping = Path(td) / "映射表.md"
            mapping.write_text(
                "\n".join(
                    [
                        "# 映射表",
                        "",
                        "## 九章 建设方案及施工组织设计（40分核心）",
                        "| 大纲节(评分子项) | 参考对应 | 取用颗粒度 | 改写要点 |",
                        "|---|---|---|---|",
                        "| 9.1 软件系统整体方案设计(10) | 12.5.3系统总体架构 | 总体架构图→功能模块 | 覆盖评分点名单 |",
                        "",
                        "## 八章 技术服务和质保期承诺",
                        "| 大纲节 | 参考对应 | 取用颗粒度 | 改写要点 |",
                    ]
                ),
                encoding="utf-8",
            )
            old_map = compare.MAP_PATH
            compare.MAP_PATH = mapping
            try:
                rows = compare.parse_mapping_rows("九", "建设方案及施工组织设计")
            finally:
                compare.MAP_PATH = old_map

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["outline"], "9.1 软件系统整体方案设计(10)")
        self.assertIn("覆盖评分点名单", rows[0]["elements"])

    def test_resolve_ref_dir_falls_back_to_harness_root(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "project"
            harness_root = Path(td) / "harness"
            ref_dir = harness_root / "examples" / "天津生态城_样例"
            root.mkdir()
            ref_dir.mkdir(parents=True)

            old_root = compare.ROOT
            old_harness_root = compare.HARNESS_ROOT
            old_cfg = compare.CFG
            compare.ROOT = root
            compare.HARNESS_ROOT = harness_root
            compare.CFG = {"参考成品目录": "examples/天津生态城_样例"}
            try:
                resolved = compare._resolve_ref_dir()
            finally:
                compare.ROOT = old_root
                compare.HARNESS_ROOT = old_harness_root
                compare.CFG = old_cfg

        self.assertEqual(resolved, ref_dir)

    def test_resolve_reference_paths_falls_back_to_docx_in_reference_dir(self):
        with tempfile.TemporaryDirectory() as td:
            ref_dir = Path(td)
            docx = ref_dir / "投标文件（滨旅绿色智慧微网集群型虚拟电厂）V3-0601.docx"
            docx.write_bytes(b"placeholder")

            resolved = compare.resolve_reference_paths(
                ["examples/天津生态城_样例 系统总体架构设计"],
                ref_dir,
            )

        self.assertEqual(resolved, [docx])


if __name__ == "__main__":
    unittest.main()
