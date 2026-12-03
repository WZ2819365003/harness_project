from __future__ import annotations

import unittest

import preprocess as pre


class PreprocessOrchestrationTests(unittest.TestCase):
    def setUp(self):
        self._captured: list[list[str]] = []

        def fake_run(label, args):
            self._captured.append(args)
            return True, "ok"

        self._orig_run = pre._run
        self._orig_find = pre._find_template
        pre._run = fake_run

    def tearDown(self):
        pre._run = self._orig_run
        pre._find_template = self._orig_find

    def _flat(self) -> str:
        return " ".join(a for cmd in self._captured for a in cmd)

    def test_runs_requirements_even_without_template(self):
        pre._find_template = lambda: None
        rc = pre.main([])
        self.assertEqual(rc, 0)
        self.assertIn("extract_requirements.py", self._flat())
        self.assertNotIn("parse_template.py", self._flat())

    def test_runs_all_three_with_template_and_never_writes_project_config(self):
        pre._find_template = lambda: "/x/inputs/标书模板/框架.docx"
        rc = pre.main([])
        self.assertEqual(rc, 0)
        flat = self._flat()
        self.assertIn("extract_requirements.py", flat)
        self.assertIn("parse_template.py", flat)
        self.assertIn("extract_template_format.py", flat)
        # 关键安全约束：编排绝不带 --write-project，不覆盖规划者的项目配置
        self.assertNotIn("--write-project", flat)

    def test_runs_child_scripts_from_lib_scripts(self):
        pre._find_template = lambda: "/x/inputs/标书模板/框架.docx"
        rc = pre.main([])
        self.assertEqual(rc, 0)
        script_paths = [cmd[0] for cmd in self._captured]
        self.assertTrue(all("/lib/scripts/" in path for path in script_paths))


if __name__ == "__main__":
    unittest.main()
