from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import check_refined_draft_coverage as coverage


class RefinedDraftCoverageTests(unittest.TestCase):
    def _project(self, refined: str, draft: str) -> Path:
        root = Path(tempfile.mkdtemp())
        (root / "config").mkdir()
        (root / "草稿").mkdir()
        (root / "config" / "项目配置.json").write_text(
            json.dumps({
                "方案路由": "服务研究类",
                "草稿目录": "草稿",
                "章节": {"18": {"标题": "服务方案", "draft": "18_服务方案.md"}},
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        (root / "config" / "深化大纲.md").write_text(refined, encoding="utf-8")
        (root / "草稿" / "18_服务方案.md").write_text(draft, encoding="utf-8")
        return root

    def test_missing_direct_section_is_blocking(self):
        root = self._project(
            """## 二、服务方案
### 2.1 总体研究思路
### 2.2 专题研究
### 2.3 工作程序
""",
            """## 总体研究思路
正文。
## 专题研究
正文。
""",
        )
        result = coverage.check(root)
        self.assertFalse(result.passed)
        self.assertIn("工作程序", "、".join(result.missing))

    def test_missing_whole_draft_file_surfaces_warning(self):
        # 整章草稿文件缺失：不能静默通过（passed=True 且无信号），必须回一条 warning，
        # 供 verify_bid 在 --final 升级为阻断，否则会显示"✅ 0个章内小节"把漏写整章盖过去。
        root = self._project(
            """## 二、服务方案
### 2.1 总体研究思路
### 2.2 专题研究
""",
            "占位",
        )
        (root / "草稿" / "18_服务方案.md").unlink()
        result = coverage.check(root)
        self.assertTrue(any("草稿不存在" in w for w in result.warnings))
        self.assertEqual(result.checked, 0)
        # 出件闸口径（独立脚本入口）：整章草稿缺失默认失败；仅过程期显式降级才放行
        self.assertFalse(coverage.coverage_ok(result))
        self.assertTrue(coverage.coverage_ok(result, allow_missing_draft=True))

    def test_all_direct_sections_pass(self):
        root = self._project(
            """## 二、服务方案
### 2.1 总体研究思路
### 2.2 专题研究
""",
            """## 总体研究思路
正文。
## 专题研究
正文。
""",
        )
        self.assertTrue(coverage.check(root).passed)

    def test_explicit_merge_note_exempts_duplicate_heading(self):
        root = self._project(
            """## 二、服务方案
### 2.1 项目创新点
### 2.8 项目创新点
#### 2.8.1 与2.1合并处理
""",
            """## 项目创新点
正文。
""",
        )
        self.assertTrue(coverage.check(root).passed)


if __name__ == "__main__":
    unittest.main()
