import tempfile
import unittest
from pathlib import Path

import retrieve_format_reference as retriever


class RetrieveFormatReferenceTests(unittest.TestCase):
    def test_builds_auditable_reference_pack_with_format_and_fact_sources(self):
        with tempfile.TemporaryDirectory() as td:
            harness_root = Path(td) / "harness"
            project_root = harness_root / "projects" / "active"
            (harness_root / "参考语料" / "天津生态城").mkdir(parents=True)
            (harness_root / "参考语料" / "天津生态城" / "0001_用户管理.md").write_text(
                "\n".join(
                    [
                        "#### 用户管理",
                        "##### 组织权限配置",
                        "[TABLE: 用户权限矩阵]",
                        "| 对象 | 权限 |",
                        "|---|---|",
                        "| 管理员 | 新增、停用、授权 |",
                    ]
                ),
                encoding="utf-8",
            )
            (harness_root / "projects" / "good" / "草稿").mkdir(parents=True)
            (harness_root / "projects" / "good" / "草稿" / "07_项目服务方案.md").write_text(
                "##### 用户管理\n围绕组织、角色、权限、审计日志分层展开。\n",
                encoding="utf-8",
            )
            (project_root / "config").mkdir(parents=True)
            (project_root / "config" / "业务素材库.md").write_text(
                "本项目建设综合能源智能管控平台，覆盖用户管理、权限配置和审计日志。",
                encoding="utf-8",
            )

            snippets = retriever.collect_snippets(harness_root, project_root)
            ranked = retriever.rank_snippets("用户管理 权限 审计", snippets, limit=5)
            pack = retriever.build_reference_pack("用户管理 权限 审计", ranked)

        self.assertIn("格式参考材料", pack)
        self.assertIn("内容事实来源", pack)
        self.assertIn("参考语料/天津生态城/0001_用户管理.md", pack)
        self.assertIn("config/业务素材库.md", pack)
        self.assertIn("可借", pack)
        self.assertIn("禁用", pack)
        self.assertIn("只借写法", pack)
        self.assertIn("写法提炼卡", pack)
        self.assertIn("清单入表", pack)
        self.assertIn("论点句", pack)
        self.assertIn("结构随内容变", pack)
        self.assertIn("是什么", pack)
        self.assertIn("怎么干", pack)
        self.assertIn("能做什么", pack)
        self.assertIn("表格属于内容成稿", pack)

    def test_blacklist_terms_are_called_out_as_forbidden(self):
        snippet = retriever.Snippet(
            source="参考语料/滨旅微网/0002_平台概述.md",
            title="平台概述",
            content="滨旅绿色智慧微网平台采用集群型虚拟电厂模式。",
            kind="format_reference",
        )
        ranked = [retriever.RankedSnippet(snippet=snippet, score=5, matched_terms=("平台",))]

        pack = retriever.build_reference_pack("平台概述", ranked, forbidden_terms=["滨旅"])

        self.assertIn("成品特有词黑名单", pack)
        self.assertIn("滨旅", pack)

    def test_collect_snippets_skips_reference_index_files(self):
        with tempfile.TemporaryDirectory() as td:
            harness_root = Path(td) / "harness"
            project_root = harness_root / "projects" / "active"
            (harness_root / "参考语料" / "写法样板库").mkdir(parents=True)
            (harness_root / "参考语料" / "写法样板库" / "_索引.md").write_text(
                "# 写法样板库索引\n| 样板 | 场景 |\n",
                encoding="utf-8",
            )
            (harness_root / "参考语料" / "写法样板库" / "0001_产品管理.md").write_text(
                "# 产品管理样板\n##### 产品管理\n[TABLE: 字段表]\n",
                encoding="utf-8",
            )

            snippets = retriever.collect_snippets(harness_root, project_root)
            sources = {s.source for s in snippets}

        self.assertIn("参考语料/写法样板库/0001_产品管理.md", sources)
        self.assertNotIn("参考语料/写法样板库/_索引.md", sources)

    def test_approved_writing_samples_are_ranked_before_raw_references(self):
        raw = retriever.Snippet(
            source="参考语料/旧项目/0001_产品管理.md",
            title="产品管理",
            content="产品管理支持新增、编辑、删除、查询、导入、导出等功能，提升管理效率。",
            kind="format_reference",
        )
        sample = retriever.Snippet(
            source="参考语料/写法样板库/0001_功能子项_产品管理.md",
            title="功能子项产品管理内容成稿样板",
            content="\n".join(
                [
                    "---",
                    "sample_status: approved",
                    "sample_type: writing_pattern",
                    "block_type: 功能模块·子功能",
                    "---",
                    "##### 产品管理",
                    "产品管理用于建立跨厂家设备的统一产品模型，说明这块是什么、怎么干、能做什么。",
                    "[TABLE: 产品模型关键字段表]",
                    "| 字段 | 用途 |",
                    "|---|---|",
                    "| 产品编码 | 设备实例挂接与追溯 |",
                ]
            ),
            kind="format_reference",
        )

        ranked = retriever.rank_snippets("产品管理 产品模型 字段", [raw, sample], limit=2)
        pack = retriever.build_reference_pack("产品管理", ranked)

        self.assertEqual(ranked[0].snippet.source, "参考语料/写法样板库/0001_功能子项_产品管理.md")
        self.assertIn("[优质写法样板]", pack)
        self.assertIn("sample_status: approved", pack)


if __name__ == "__main__":
    unittest.main()
