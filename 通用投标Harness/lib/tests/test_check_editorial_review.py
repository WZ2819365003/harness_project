import hashlib
import tempfile
import unittest
from pathlib import Path

import check_editorial_review as cer


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


class EditorialReviewGateTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        root = Path(self.td.name)
        self.draft = root / "草稿" / "6_技术标.md"
        self.draft.parent.mkdir()
        self.draft.write_text("## 一\n正文\n", encoding="utf-8")
        self.rep_dir = root / "config" / "整章编辑审查"
        self.rep_dir.mkdir(parents=True)

    def tearDown(self):
        self.td.cleanup()

    def _report(self, sha: str, verdict: str):
        (self.rep_dir / "6_技术标.md").write_text(
            f"# 报告\n- **源文件 SHA256**：`{sha}`\n- 结论：{verdict}\n"
            "有未解决 P1 为“需修订”（此行是 SOP 引文，不是结论）\n", encoding="utf-8")

    def test_missing_report(self):
        self.assertEqual(cer.check(self.draft, self.rep_dir)[0], "MISS")

    def test_pass_with_matching_sha(self):
        self._report(_sha(self.draft), "整章编辑审查通过")
        self.assertEqual(cer.check(self.draft, self.rep_dir)[0], "OK")

    def test_stale_when_draft_changed(self):
        self._report(_sha(self.draft), "整章编辑审查通过")
        self.draft.write_text("## 一\n正文改了\n", encoding="utf-8")
        self.assertEqual(cer.check(self.draft, self.rep_dir)[0], "STALE")

    def test_open_when_needs_revision(self):
        self._report(_sha(self.draft), "需修订（P1 未闭合）")
        self.assertEqual(cer.check(self.draft, self.rep_dir)[0], "OPEN")

    def test_no_hash_flagged(self):
        (self.rep_dir / "6_技术标.md").write_text("- 结论：整章编辑审查通过\n", encoding="utf-8")
        self.assertEqual(cer.check(self.draft, self.rep_dir)[0], "NOHASH")

    def test_v3_completed_record_is_lightweight(self):
        record = self.draft.parent.parent / "config" / "成稿审查.json"
        record.write_text('{"completed": true, "issues": [{"id": "P1", "status": "已修改"}]}', encoding="utf-8")
        self.draft.write_text("## 一\n正文在记录后发生一次最终修订\n", encoding="utf-8")
        self.assertEqual(cer.check_completed_record(record)[0], "OK")

    def test_v3_pending_issue_blocks_record(self):
        record = self.draft.parent.parent / "config" / "成稿审查.json"
        record.write_text('{"completed": true, "issues": [{"id": "P1", "status": "待处理"}]}', encoding="utf-8")
        self.assertEqual(cer.check_completed_record(record)[0], "OPEN")


if __name__ == "__main__":
    unittest.main()
