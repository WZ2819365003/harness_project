from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import harness_start as hs


class HarnessStartTests(unittest.TestCase):
    def test_orchestrates_child_scripts_from_lib_scripts(self):
        captured: list[list[str]] = []

        def fake_run(cmd: list[str]) -> int:
            captured.append(cmd)
            return 0

        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "harness"
            project = root / "projects" / "active"
            project.mkdir(parents=True)
            root.mkdir(exist_ok=True)
            old_root, old_harness_root, old_script_dir = hs.ROOT, hs.HARNESS_ROOT, hs.SCRIPT_DIR
            old_data_root, old_run = hs.data_root, hs.run
            try:
                hs.ROOT = root
                hs.HARNESS_ROOT = root
                hs.SCRIPT_DIR = root / "lib" / "scripts"
                hs.data_root = lambda: project
                hs.run = fake_run
                with mock.patch("sys.argv", ["harness_start.py", "--grid", "南网", "--skip-format"]):
                    hs.main()
            finally:
                hs.ROOT = old_root
                hs.HARNESS_ROOT = old_harness_root
                hs.SCRIPT_DIR = old_script_dir
                hs.data_root = old_data_root
                hs.run = old_run

        script_paths = [Path(cmd[1]) for cmd in captured if len(cmd) > 1]
        self.assertGreaterEqual(len(script_paths), 3)
        self.assertTrue(all(p.parent == root / "lib" / "scripts" for p in script_paths))

    def test_create_project_moves_root_drop_into_project_input(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "harness"
            drop = root / "输入"
            drop.mkdir(parents=True)
            (drop / "归类指引.json").write_text('{"归类": {"a.docx": "招标文件"}}', encoding="utf-8")
            (drop / "放这里_README.md").write_text("说明", encoding="utf-8")
            (drop / "a.docx").write_bytes(b"placeholder")

            old_root = hs.HARNESS_ROOT
            try:
                hs.HARNESS_ROOT = root
                rel = hs.create_project("测试项目", None)
            finally:
                hs.HARNESS_ROOT = old_root

            project_input = root / rel / "输入"
            self.assertTrue((project_input / "归类指引.json").exists())
            self.assertTrue((project_input / "a.docx").exists())
            self.assertFalse((project_input / "放这里_README.md").exists())
            self.assertFalse((drop / "归类指引.json").exists())
            self.assertFalse((drop / "a.docx").exists())
            self.assertTrue((drop / "放这里_README.md").exists())

    def test_create_project_keeps_explicit_from_source_by_copying(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "harness"
            source = Path(td) / "external_source"
            source.mkdir(parents=True)
            (source / "a.docx").write_bytes(b"placeholder")

            old_root = hs.HARNESS_ROOT
            try:
                hs.HARNESS_ROOT = root
                rel = hs.create_project("测试项目", str(source))
            finally:
                hs.HARNESS_ROOT = old_root

            project_input = root / rel / "输入"
            self.assertTrue((project_input / "a.docx").exists())
            self.assertTrue((source / "a.docx").exists())


if __name__ == "__main__":
    unittest.main()
