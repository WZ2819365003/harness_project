import json
import tempfile
import unittest
from pathlib import Path

import check_draft_scope
import hook_draft_scope
import leak_words

SAMPLE_MD = """# 串味黑名单（某项目）

内容防火墙：本标书内容唯一来源 = 本项目招标文件。

## 一、既往项目专名（绝对禁止出现）
南部县 / 庐江 / 皖能聚合 / H-VPP / 成都 / 华北

## 二、⚠️ 特别注意：本项目"虚拟电厂"是正题不是黑名单
与既往项目不同，"虚拟电厂"“一期平台”是本项目的合法核心词。

## 三、既往项目核心业务概念（与本项目不同域，禁止套用其内容）
- 南部县"县域虚拟电厂+需求响应主线"——本项目业务重心不同，不得把既往功能划分套进来（如"一企一策"等概念不得出现）。

## 四、本项目必须使用的语境锚点（正向校准）
- 业主：华电山东能源销售有限公司

## 五、自查口令
落盘前搜一遍第一节词表（grep）；命中即改。
"""


class ParseBlacklistTests(unittest.TestCase):
    def test_slash_list_section_parsed(self):
        words = leak_words.parse_blacklist_md(SAMPLE_MD)
        self.assertIn("南部县", words)
        self.assertIn("庐江", words)
        self.assertIn("H-VPP", words)
        self.assertIn("华北", words)

    def test_positive_anchor_sections_excluded(self):
        words = leak_words.parse_blacklist_md(SAMPLE_MD)
        self.assertNotIn("虚拟电厂", words)
        self.assertNotIn("一期平台", words)
        self.assertNotIn("华电山东能源销售有限公司", words)

    def test_prose_lines_in_included_sections_skipped(self):
        # 第三节标题含"禁止"会被纳入，但其行是叙述（含句号），不应拆出碎词
        words = leak_words.parse_blacklist_md(SAMPLE_MD)
        self.assertNotIn("业务重心不同", words)

    def test_dedup_keeps_order(self):
        words = leak_words.parse_blacklist_md("## 黑名单\n甲市 / 乙市 / 甲市\n")
        self.assertEqual(words, ["甲市", "乙市"])


class LoadLeakWordsTests(unittest.TestCase):
    def test_json_field_takes_priority(self):
        with tempfile.TemporaryDirectory() as d:
            cfg_dir = Path(d)
            (cfg_dir / "项目配置.json").write_text(
                json.dumps({"成品特有词黑名单": ["天津生态城"]}, ensure_ascii=False), encoding="utf-8")
            (cfg_dir / "串味黑名单.md").write_text(SAMPLE_MD, encoding="utf-8")
            self.assertEqual(leak_words.load_leak_words(cfg_dir), ["天津生态城"])

    def test_falls_back_to_md(self):
        with tempfile.TemporaryDirectory() as d:
            cfg_dir = Path(d)
            (cfg_dir / "项目配置.json").write_text("{}", encoding="utf-8")
            (cfg_dir / "串味黑名单.md").write_text(SAMPLE_MD, encoding="utf-8")
            self.assertIn("南部县", leak_words.load_leak_words(cfg_dir))

    def test_no_sources_returns_empty(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(leak_words.load_leak_words(Path(d)), [])


class CheckLeakWordsTests(unittest.TestCase):
    def test_leak_reported_as_error_with_lines(self):
        text = "第一段正常。\n本方案借鉴南部县项目经验。\n"
        issues = check_draft_scope.check_leak_words(text, ["南部县", "庐江"])
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].level, "ERROR")
        self.assertEqual(issues[0].code, "content_leak")
        self.assertIn("南部县", issues[0].message)
        self.assertIn("行 2", issues[0].message)

    def test_clean_text_no_issues(self):
        self.assertEqual(check_draft_scope.check_leak_words("干净正文。", ["南部县"]), [])

    def test_empty_words_no_issues(self):
        self.assertEqual(check_draft_scope.check_leak_words("南部县", []), [])


class HookLeakTests(unittest.TestCase):
    def test_hook_blocks_on_leak(self):
        with tempfile.TemporaryDirectory() as d:
            proj = Path(d)
            (proj / "config").mkdir()
            (proj / "草稿").mkdir()
            (proj / "config" / "串味黑名单.md").write_text(SAMPLE_MD, encoding="utf-8")
            draft = proj / "草稿" / "x.md"
            draft.write_text("正文提到庐江项目。\n", encoding="utf-8")
            code, _, err = hook_draft_scope.evaluate_event({
                "tool_name": "Write",
                "tool_input": {"file_path": str(draft), "content": "正文提到庐江项目。\n"},
            })
        self.assertEqual(code, 2)
        self.assertIn("庐江", err)


if __name__ == "__main__":
    unittest.main()
