from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import build_writing_tasks
import check_refined_outline
import hook_reference_ready
import project_route


REPO_ROOT = Path(__file__).resolve().parents[2]


class ProjectRouteTests(unittest.TestCase):
    def test_explicit_service_research_route_wins(self):
        cfg = {"方案路由": "服务研究类", "标的类型": "虚拟电厂平台"}
        self.assertEqual(project_route.solution_route(cfg), "服务研究类")

    def test_research_block_routes_to_service_research(self):
        cfg = {"内容单元块型": "块型9·研究/咨询专题"}
        self.assertTrue(project_route.is_service_research(cfg))

    def test_service_route_selects_service_outline_assets(self):
        cfg = {"方案路由": "服务研究类"}
        self.assertEqual(project_route.outline_refinement_profile(cfg), "服务类")
        self.assertTrue(project_route.requires_outline_refinement(cfg))

    def test_software_platform_with_operations_service_stays_software(self):
        cfg = {"标的类型": "城市级虚拟电厂平台建设+5年运营服务"}
        self.assertEqual(project_route.solution_route(cfg), "软件平台类")
        self.assertEqual(project_route.outline_refinement_profile(cfg), "")
        self.assertFalse(project_route.requires_outline_refinement(cfg))


class OutlineRefinementAssetTests(unittest.TestCase):
    def test_generic_skill_and_service_route_assets_exist(self):
        skill = REPO_ROOT / "skills" / "深化大纲"
        self.assertTrue((skill / "SKILL.md").is_file())
        self.assertEqual((REPO_ROOT / ".agents" / "skills" / "深化大纲").resolve(), skill.resolve())
        service_assets = REPO_ROOT / "assets" / "大纲范例" / "服务类"
        self.assertTrue((service_assets / "_索引.md").is_file())
        self.assertTrue((service_assets / "示例标段3_产创融合调研咨询_大纲样例.md").is_file())
        self.assertTrue((service_assets / "示例标段_协同规划研究_大纲样例.md").is_file())

    def test_service_reference_corpora_exist_for_both_good_examples(self):
        corpora = REPO_ROOT / "参考语料"
        self.assertTrue((corpora / "标3_新兴业务产创融合调研咨询" / "_索引.md").is_file())
        self.assertTrue((corpora / "标5_配电网城市更新协同规划研究" / "_索引.md").is_file())

    def test_service_specific_skill_is_replaced_by_generic_skill(self):
        self.assertFalse((REPO_ROOT / "skills" / "service-outline-refinement" / "SKILL.md").exists())

    def test_hook_configs_resolve_the_real_repository_root(self):
        for rel in (".codex/hooks.json", ".claude/settings.json"):
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("git rev-parse --show-toplevel", text)
            self.assertIn("repo_root", text)
            self.assertNotIn("CLAUDE_PROJECT_DIR:-", text)
            # 兜底路径不得写死本机绝对路径（换机器即失效）
            self.assertNotIn("/Users/", text)
        # .codex 不得依赖 Claude 专用变量 $CLAUDE_PROJECT_DIR（Codex 不承诺注入）——用 git-root 兜底 pwd
        codex_text = (REPO_ROOT / ".codex/hooks.json").read_text(encoding="utf-8")
        self.assertNotIn("CLAUDE_PROJECT_DIR", codex_text)
        self.assertIn("|| pwd", codex_text)

    def test_service_guidance_defines_heading_admission_and_natural_paragraph_boundaries(self):
        guidance = (REPO_ROOT / "assets" / "大纲范例" / "服务类" / "服务类大纲深化写法.md").read_text(encoding="utf-8")
        self.assertIn("标题准入", guidance)
        self.assertIn("创新点和关键难点", guidance)
        self.assertIn("才独立成节", guidance)
        self.assertIn("评分项", guidance)


class RefinedOutlineTests(unittest.TestCase):
    def _project(self, cfg: dict, base: str, refined: str | None = None) -> Path:
        root = Path(tempfile.mkdtemp())
        config = root / "config"
        config.mkdir()
        (config / "项目配置.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        (config / "大纲.md").write_text(base, encoding="utf-8")
        if refined is not None:
            (config / "深化大纲.md").write_text(refined, encoding="utf-8")
        return root

    def test_service_research_requires_refined_outline(self):
        root = self._project({"方案路由": "服务研究类"}, "### 2.2 专题一\n")
        result = check_refined_outline.check(root)
        self.assertFalse(result.passed)
        self.assertIn("缺少深化大纲", "；".join(result.errors))

    def test_outline_id_extraction_ignores_dates_and_numbers_in_guidance(self):
        text = """### 2.2 专题一
- 服务期至2026.12.20，形成2-3个方向。
- 2.2.1 政策分析技术
"""
        self.assertEqual(check_refined_outline._outline_ids(text), {"2.2", "2.2.1"})

    _RESULT_UNIT = """#### 2.2.9 结合广州供电局的成果应用及实效
- **结果呈现**：形成四方向政策机会比较表、关注方向图和逐项解读。
- **分析判断与路径**：形成近期验证—中期建设—持续跟踪的分层判断与路径。
- **事实边界**：具体数值以甲方提供资料为准。
"""

    def test_complete_method_application_unit_passes(self):
        refined = """# 深化大纲
### 2.2 专题一
#### 2.2.1 政策影响传导分析技术
##### 2.2.1.1 政策条款分类与业务影响传导
- **方法与技术**：说明分类方法、输入、处理步骤与输出。
- **项目素材**：使用 `assets/领域知识/新兴业务.md` 与 `config/业务素材库.md`。
- **结合实际**：代入广州四类新兴业务开展政策影响分析。
- **结果呈现**：形成政策比较表、影响传导图和文字解读。
- **分析判断与路径**：判断机会窗口、优先方向和实施顺序。
""" + self._RESULT_UNIT
        root = self._project({"方案路由": "服务研究类"}, "### 2.2 专题一\n", refined)
        result = check_refined_outline.check(root)
        self.assertTrue(result.passed, result.errors)
        self.assertEqual(result.unit_count, 1)
        self.assertEqual(result.result_count, 1)

    def test_topic_with_only_methods_and_no_worked_result_fails(self):
        # 专题只报方法、无完整成果应用单元 —— 命中"方法多结果无"（包1-Codex 病灶）
        refined = """# 深化大纲
### 2.2 专题一
#### 2.2.1 政策影响传导分析技术
##### 2.2.1.1 政策条款分类与业务影响传导
- **方法与技术**：说明分类方法、输入、处理步骤与输出。
- **项目素材**：使用 `assets/领域知识/新兴业务.md`。
- **结合实际**：代入本项目业务场景。
- **结果呈现**：形成政策比较表。
- **分析判断与路径**：判断优先方向。
"""
        root = self._project({"方案路由": "服务研究类"}, "### 2.2 专题一\n", refined)
        result = check_refined_outline.check(root)
        self.assertFalse(result.passed)
        self.assertIn("缺完整预结果单元", "；".join(result.errors))

    def test_general_route_phrase_with_topic_word_is_not_treated_as_a_research_topic(self):
        refined = """# 深化大纲
### 2.1 总体研究路线
#### 2.1.1 专题衔接与成果组织
##### 2.1.1.1 研究流程组织
- **方法与技术**：说明专题之间的输入输出关系。
- **项目素材**：使用 `assets/领域知识/a.md`。
- **结合实际**：代入本项目研究流程。
- **结果呈现**：形成总体技术路线图。
- **分析判断与路径**：形成研究实施顺序。
"""
        root = self._project({"方案路由": "服务研究类"}, "### 2.1 总体研究路线\n", refined)
        result = check_refined_outline.check(root)
        self.assertTrue(result.passed, result.errors)

    def test_stub_result_unit_is_flagged(self):
        # 成果应用节只是一句"展示××"的残桩 —— 须给 worked 结果
        refined = """# 深化大纲
### 2.2 专题一
#### 2.2.1 政策影响传导分析技术
##### 2.2.1.1 政策条款分类与业务影响传导
- **方法与技术**：说明分类方法、输入、处理步骤与输出。
- **项目素材**：使用 `assets/领域知识/新兴业务.md`。
- **结合实际**：代入本项目业务场景。
- **结果呈现**：形成政策比较表。
- **分析判断与路径**：判断优先方向。
#### 2.2.9 结合广州供电局的成果应用及实效
- 展示指标矩阵和评价样式，说明工具如何工作。
"""
        root = self._project({"方案路由": "服务研究类"}, "### 2.2 专题一\n", refined)
        result = check_refined_outline.check(root)
        self.assertFalse(result.passed)
        self.assertIn("预结果单元闭环缺少", "；".join(result.errors))

    _METHOD_BODY = """- **方法与技术**：说明分类方法、输入、处理步骤与输出。
- **项目素材**：使用 `assets/领域知识/新兴业务.md`。
- **结合实际**：代入本项目业务场景。
- **结果呈现**：形成政策比较表和结果解读。
- **分析判断与路径**：判断优先方向和实施顺序。
"""

    def test_empty_logic_chain_errors(self):
        # 写了逻辑链却是"采集→处理→输出"空链 —— 硬拦
        refined = ("# 深化大纲\n### 2.2 专题一\n#### 2.2.1 分析技术\n##### 2.2.1.1 分类分析\n"
                   "- **逻辑链＋关键词**：采集 → 处理 → 输出\n" + self._METHOD_BODY + self._RESULT_UNIT)
        root = self._project({"方案路由": "服务研究类"}, "### 2.2 专题一\n", refined)
        result = check_refined_outline.check(root)
        self.assertFalse(result.passed)
        self.assertIn("空链", "；".join(result.errors))

    def test_concrete_logic_chain_passes(self):
        # 带真对象/真技术词的逻辑链 —— 通过、不报空链
        refined = ("# 深化大纲\n### 2.2 专题一\n#### 2.2.1 分析技术\n##### 2.2.1.1 分类分析\n"
                   "- **逻辑链＋关键词**：三级政策文本 → 四维拆到最小条款 → 支持力度标注 → 解构矩阵 → 缺口判读\n"
                   + self._METHOD_BODY + self._RESULT_UNIT)
        root = self._project({"方案路由": "服务研究类"}, "### 2.2 专题一\n", refined)
        result = check_refined_outline.check(root)
        self.assertTrue(result.passed, result.errors)
        self.assertNotIn("空链", "；".join(result.errors))

    def test_missing_logic_chain_warns_not_errors(self):
        # 缺逻辑链字段 —— 只告警不阻断（认可稿深化大纲尚无此字段）
        refined = ("# 深化大纲\n### 2.2 专题一\n#### 2.2.1 分析技术\n##### 2.2.1.1 分类分析\n"
                   + self._METHOD_BODY + self._RESULT_UNIT)
        root = self._project({"方案路由": "服务研究类"}, "### 2.2 专题一\n", refined)
        result = check_refined_outline.check(root)
        self.assertTrue(result.passed, result.errors)
        self.assertIn("逻辑链", "；".join(result.warnings))

    def test_method_titled_unit_with_result_word_stays_method(self):
        # "客户画像构建方法" 字面含"画像"，但标题明示是方法——不得被 RESULT_HEADING 误判为结果单元
        # （否则专题只剩结果、方法单元清零，触发假的"没有完整通过的方法应用型单元"）。
        refined = ("# 深化大纲\n### 2.2 专题一\n#### 2.2.1 客户画像构建方法\n##### 2.2.1.1 客户画像构建\n"
                   + self._METHOD_BODY + self._RESULT_UNIT)
        root = self._project({"方案路由": "服务研究类"}, "### 2.2 专题一\n", refined)
        result = check_refined_outline.check(root)
        self.assertTrue(result.passed, result.errors)
        self.assertEqual(result.unit_count, 1)   # 该单元按方法计，而非结果

    def test_method_titled_unit_with_trailing_qualifier_stays_method(self):
        # 尾部括号补注（"（AI辅助）""（示意）"）不得把方法尾词顶开而误判为结果单元
        for tail in ("客户画像构建方法（AI辅助）", "成效评价模型（示意）"):
            refined = (f"# 深化大纲\n### 2.2 专题一\n#### 2.2.1 {tail}\n##### 2.2.1.1 具体构建\n"
                       + self._METHOD_BODY + self._RESULT_UNIT)
            root = self._project({"方案路由": "服务研究类"}, "### 2.2 专题一\n", refined)
            result = check_refined_outline.check(root)
            self.assertTrue(result.passed, (tail, result.errors))
            self.assertEqual(result.unit_count, 1, tail)

    def test_logic_chain_without_keyword_subsegment_warns(self):
        # 有逻辑链字段、链具体，但完全没有"关键词：…"子段——契约要求≥3个，须告警
        refined = ("# 深化大纲\n### 2.2 专题一\n#### 2.2.1 分析技术\n##### 2.2.1.1 分类分析\n"
                   "- **逻辑链＋关键词**：三级政策文本 → 四维拆条款 → 支持力度标注 → 解构矩阵\n"
                   + self._METHOD_BODY + self._RESULT_UNIT)
        root = self._project({"方案路由": "服务研究类"}, "### 2.2 专题一\n", refined)
        result = check_refined_outline.check(root)
        self.assertTrue(result.passed, result.errors)
        self.assertIn("关键词", "；".join(result.warnings))

    def test_logic_chain_with_too_few_keywords_warns(self):
        # 有"逻辑链＋关键词"标签、链具体，但关键词不足3个——契约要求≥3，给告警（不阻断）
        refined = ("# 深化大纲\n### 2.2 专题一\n#### 2.2.1 分析技术\n##### 2.2.1.1 分类分析\n"
                   "- **逻辑链＋关键词**：三级政策文本 → 四维拆条款 → 支持力度标注 → 解构矩阵 关键词：政策、四维\n"
                   + self._METHOD_BODY + self._RESULT_UNIT)
        root = self._project({"方案路由": "服务研究类"}, "### 2.2 专题一\n", refined)
        result = check_refined_outline.check(root)
        self.assertTrue(result.passed, result.errors)
        self.assertIn("关键词不足3个", "；".join(result.warnings))

    def test_method_unit_may_be_third_level_leaf(self):
        # 方法单元可为三级标题(####)叶子、不强制拆到四级——避免"一个三级标题只挂一个四级标题"的单子结构。
        # 闭环完整 + 专题含结果单元即通过。
        refined = """# 深化大纲
### 2.2 专题一
#### 2.2.1 政策影响传导分析技术
- **方法与技术**：说明分类方法、输入、处理步骤与输出。
- **项目素材**：使用 `assets/领域知识/新兴业务.md`。
- **结合实际**：代入本项目业务场景。
- **结果呈现**：形成比较表和结果解读。
- **分析判断与路径**：形成优先方向和实施顺序。
""" + self._RESULT_UNIT
        root = self._project({"方案路由": "服务研究类"}, "### 2.2 专题一\n", refined)
        result = check_refined_outline.check(root)
        self.assertTrue(result.passed, result.errors)
        self.assertEqual(result.unit_count, 1)

    def test_single_child_nesting_warns_not_errors(self):
        # 一个标题下只挂一个子标题 = 无意义嵌套 → 告警不阻断（认可稿包3大量如此）
        refined = """# 深化大纲
### 2.2 专题一
#### 2.2.1 政策影响传导分析技术
##### 2.2.1.1 政策条款分类与业务影响传导
- **方法与技术**：说明分类方法、输入、处理步骤与输出。
- **项目素材**：使用 `assets/领域知识/新兴业务.md`。
- **结合实际**：代入本项目业务场景。
- **结果呈现**：形成比较表和结果解读。
- **分析判断与路径**：形成优先方向和实施顺序。
""" + self._RESULT_UNIT
        root = self._project({"方案路由": "服务研究类"}, "### 2.2 专题一\n", refined)
        result = check_refined_outline.check(root)
        self.assertTrue(result.passed, result.errors)
        self.assertIn("单子标题", "；".join(result.warnings))

    def test_method_unit_without_results_fails(self):
        refined = """# 深化大纲
### 2.2 专题一
#### 2.2.1 政策影响传导分析技术
- **方法与技术**：说明分类方法和处理步骤。
- **项目素材**：使用 `assets/领域知识/新兴业务.md`。
"""
        root = self._project({"方案路由": "服务研究类"}, "### 2.2 专题一\n", refined)
        result = check_refined_outline.check(root)
        self.assertFalse(result.passed)
        self.assertIn("结果", "；".join(result.errors))

    def test_general_outline_unit_is_not_forced_into_method_application_contract(self):
        refined = """# 深化大纲
### 1.1 项目背景
#### 1.1.1 外部环境
- **写作目标**：说明项目必要性。
- **素材依据**：`inputs/招标.txt`。
### 2.2 专题一
#### 2.2.1 分析技术
##### 2.2.1.1 分类分析与结论解释
- **方法与技术**：说明分类方法和处理步骤。
- **项目素材**：使用 `assets/领域知识/a.md`。
- **结合实际**：代入本项目业务场景。
- **结果呈现**：形成比较表和结果解读。
- **分析判断与路径**：形成优先方向和实施顺序。
""" + self._RESULT_UNIT
        root = self._project({"方案路由": "服务研究类"}, "### 1.1 项目背景\n### 2.2 专题一\n", refined)
        result = check_refined_outline.check(root)
        self.assertTrue(result.passed, result.errors)

    def test_identifiable_material_code_satisfies_material_traceability(self):
        refined = """# 深化大纲
### 2.2 专题一
#### 2.2.1 分析技术
##### 2.2.1.1 分类分析与结论解释
- **方法与技术**：说明分类方法和处理步骤。
- **项目素材**：使用P3-A01与P3-F03。
- **结合实际**：代入本项目业务场景。
- **结果呈现**：形成比较表和结果解读。
- **分析判断与路径**：形成优先方向和实施顺序。
""" + self._RESULT_UNIT
        root = self._project({"方案路由": "服务研究类"}, "### 2.2 专题一\n", refined)
        result = check_refined_outline.check(root)
        self.assertTrue(result.passed, result.errors)

    def test_forbidden_scaffolding_fails(self):
        refined = """# 深化大纲
### 2.2 专题一
#### 2.2.1 分析技术
- **方法与技术**：步骤。
- **项目素材**：`assets/领域知识/a.md`。
- **结合实际**：应用。
- **结果呈现**：预研究成果表。
- **分析判断与路径**：建议。
"""
        root = self._project({"方案路由": "服务研究类"}, "### 2.2 专题一\n", refined)
        result = check_refined_outline.check(root)
        self.assertFalse(result.passed)
        self.assertIn("写作脚手架", "；".join(result.errors))

    def test_innovation_and_difficulty_sections_must_use_natural_paragraphs(self):
        refined = """# 深化大纲
### 2.2 项目创新点
#### 2.2.1 创新点一
### 2.3 专题一
#### 2.3.1 分析技术
##### 2.3.1.1 指标分析
- **方法与技术**：说明方法和步骤。
- **项目素材**：`assets/领域知识/a.md`。
- **结合实际**：代入项目场景。
- **结果呈现**：形成分析表。
- **分析判断与路径**：形成改进路径。
"""
        root = self._project({"方案路由": "服务研究类"}, "### 2.2 项目创新点\n### 2.3 专题一\n", refined)
        result = check_refined_outline.check(root)
        self.assertFalse(result.passed)
        self.assertIn("自然段", "；".join(result.errors))

    def test_merged_innovation_placeholder_is_not_treated_as_real_subdivision(self):
        # 原框架兼容编号可保留“与前文合并处理”占位，正文不重复展开时不得误报。
        refined = """# 深化大纲
### 2.2 项目创新点
- **写作要求**：以总述和自然段列举，不设创新点一、二等编号。
### 2.3 专题一
#### 2.3.1 分析技术
##### 2.3.1.1 指标分析
- **方法与技术**：说明方法和步骤。
- **项目素材**：`assets/领域知识/a.md`。
- **结合实际**：代入项目场景。
- **结果呈现**：形成分析表。
- **分析判断与路径**：形成改进路径。
#### 2.3.2 成果应用及实效
##### 2.3.2.1 示意项目判断
- **结果呈现**：形成示意评分与问题清单。
- **分析判断与路径**：形成整改路径。
- **事实边界**：以甲方资料为准。
### 2.8 项目创新点
#### 2.8.1 与2.2合并处理
"""
        root = self._project({"方案路由": "服务研究类"}, "### 2.2 项目创新点\n### 2.3 专题一\n### 2.8 项目创新点\n", refined)
        result = check_refined_outline.check(root)
        self.assertTrue(result.passed, result.errors)

    def test_explanatory_factor_chain_is_not_a_valid_deep_heading(self):
        refined = """# 深化大纲
### 2.3 专题一
#### 2.3.1 分析技术
##### 2.3.1.1 光伏项目评价：容量—发电—消纳—运维
- **方法与技术**：说明方法和步骤。
- **项目素材**：`assets/领域知识/a.md`。
- **结合实际**：代入项目场景。
- **结果呈现**：形成分析表。
- **分析判断与路径**：形成改进路径。
"""
        root = self._project({"方案路由": "服务研究类"}, "### 2.3 专题一\n", refined)
        result = check_refined_outline.check(root)
        self.assertFalse(result.passed)
        self.assertIn("正文提要", "；".join(result.errors))

    def test_software_route_skips_refined_outline_gate(self):
        root = self._project({"标的类型": "虚拟电厂平台建设+运营服务"}, "### 7.3 功能设计\n")
        result = check_refined_outline.check(root)
        self.assertTrue(result.passed)


class WritingTaskRoutingTests(unittest.TestCase):
    def _write_project(self, cfg: dict, base: str, refined: str | None = None) -> Path:
        root = Path(tempfile.mkdtemp())
        config = root / "config"
        config.mkdir()
        (config / "项目配置.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        (config / "大纲.md").write_text(base, encoding="utf-8")
        if refined is not None:
            (config / "深化大纲.md").write_text(refined, encoding="utf-8")
        return root

    def test_service_research_selects_refined_outline(self):
        root = self._write_project({"方案路由": "服务研究类"}, "### 2.2 专题一\n", "### 2.2 专题一\n")
        self.assertEqual(build_writing_tasks.select_outline(root), root / "config" / "深化大纲.md")

    def test_software_selects_base_outline(self):
        root = self._write_project({"标的类型": "虚拟电厂平台建设+运营服务"}, "### 7.3 功能设计\n")
        self.assertEqual(build_writing_tasks.select_outline(root), root / "config" / "大纲.md")


class WritingHookRoutingTests(unittest.TestCase):
    def test_service_research_draft_write_is_blocked_without_refined_outline(self):
        root = Path(tempfile.mkdtemp())
        (root / "config").mkdir()
        (root / "草稿").mkdir()
        (root / "config" / "项目配置.json").write_text(
            json.dumps({"范式": "B", "方案路由": "服务研究类"}, ensure_ascii=False), encoding="utf-8"
        )
        (root / "config" / "大纲.md").write_text("### 2.2 专题一\n", encoding="utf-8")
        event = {"tool_name": "Write", "tool_input": {"file_path": str(root / "草稿" / "19_服务方案.md")}}
        code, payload = hook_reference_ready.evaluate_event(event, root, root)
        self.assertEqual(code, 2)
        self.assertIn("深化大纲", payload)

    def test_software_draft_write_is_not_blocked_by_refined_outline_gate(self):
        root = Path(tempfile.mkdtemp())
        (root / "config").mkdir()
        (root / "草稿").mkdir()
        (root / "config" / "项目配置.json").write_text(
            json.dumps({"范式": "B", "标的类型": "虚拟电厂平台建设+运营服务"}, ensure_ascii=False), encoding="utf-8"
        )
        event = {"tool_name": "Write", "tool_input": {"file_path": str(root / "草稿" / "07_技术方案.md")}}
        code, payload = hook_reference_ready.evaluate_event(event, root, root)
        self.assertEqual(code, 0)
        self.assertNotIn("大纲深化", payload)


if __name__ == "__main__":
    unittest.main()
