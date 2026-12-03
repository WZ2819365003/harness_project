import unittest

import assemble_subsections as asub


class AssembleSubsectionsTests(unittest.TestCase):
    def test_split_subsections(self):
        d = asub.split_subsections("##### A\na1\na2\n\n##### B\nb1\n")
        self.assertEqual(set(d), {"A", "B"})
        self.assertIn("a1", d["A"])
        self.assertIn("b1", d["B"])

    def test_replace_only_target(self):
        lines = "##### A\n旧A\n\n##### B\n旧B\n".split("\n")
        lines, ok = asub.replace_subsection(lines, "A", "新A内容")
        self.assertTrue(ok)
        t = "\n".join(lines)
        self.assertIn("新A内容", t)
        self.assertNotIn("旧A", t)
        self.assertIn("旧B", t)  # 其它子功能不动

    def test_miss_returns_false(self):
        lines = "##### A\n旧A\n".split("\n")
        _, ok = asub.replace_subsection(lines, "不存在", "x")
        self.assertFalse(ok)

    def test_replace_stops_at_module_boundary(self):
        # A 区块到下一个 #### 模块边界为止，不吞掉后面的模块内容
        lines = "##### A\n旧A\n#### 模块2\n模块2正文\n".split("\n")
        lines, ok = asub.replace_subsection(lines, "A", "新A")
        t = "\n".join(lines)
        self.assertTrue(ok)
        self.assertIn("#### 模块2", t)
        self.assertIn("模块2正文", t)
        self.assertNotIn("旧A", t)


if __name__ == "__main__":
    unittest.main()
