import subprocess
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "check_effective_thickness.py"


class PreResearchScopeTests(unittest.TestCase):
    def _run(self, name: str, content: str):
        with tempfile.TemporaryDirectory() as td:
            draft = Path(td) / name
            draft.write_text(content, encoding="utf-8")
            return subprocess.run(
                ["python3", str(SCRIPT), "--strict", "--preresearch", str(draft)],
                capture_output=True,
                text=True,
            )

    def test_preresearch_result_gate_does_not_apply_to_project_overview(self):
        result = self._run(
            "17_项目概况.md",
            "## 项目背景\n\n本项目围绕投资项目开展评价，并形成管理改进依据。\n",
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("预研究缺关键小节", result.stdout)

    def test_preresearch_result_gate_still_applies_to_service_scheme(self):
        result = self._run(
            "18_服务方案.md",
            "## 总体方案\n\n本方案说明评价方法、资料核验和报告编制程序。\n",
        )
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("预研究缺关键小节", result.stdout)

    def test_preresearch_thickness_baseline_does_not_block_supporting_chapter(self):
        result = self._run(
            "22_进度计划.md",
            "## 进度计划\n\n项目按启动、研究、评审和交付组织，形成节点清单并实施跟踪。\n" * 6,
        )
        self.assertEqual(result.returncode, 0, result.stdout)


if __name__ == "__main__":
    unittest.main()


class VisualDensityTests(unittest.TestCase):
    def _run(self, name: str, content: str):
        with tempfile.TemporaryDirectory() as td:
            draft = Path(td) / name
            draft.write_text(content, encoding="utf-8")
            return subprocess.run(
                ["python3", str(SCRIPT), str(draft)],
                capture_output=True, text=True,
            )

    def test_low_visual_density_warns(self):
        # 4000字、仅1表0图 → 密度≈0.25 远低于下限，应⚠️提示
        body = "## 专题\n\n" + ("本段说明评价方法与实施步骤。" * 20 + "\n\n") * 12 + "[TABLE: 指标表]\n"
        r = self._run("18_服务方案.md", body)
        self.assertIn("视觉密度", r.stdout)
        self.assertIn("⚠️ 视觉密度", r.stdout)

    def test_healthy_visual_density_ok(self):
        # 4000字、配足表图（>1.5/千字）→ ✅
        blocks = ""
        for i in range(12):
            blocks += "本段说明评价方法与实施步骤。" * 20 + "\n\n"
            blocks += f"[TABLE: 表{i}]\n[IMAGE: 图{i}]\n"
        r = self._run("18_服务方案.md", "## 专题\n\n" + blocks)
        self.assertIn("✅ 视觉密度", r.stdout)


class SoftwareCoreThicknessTests(unittest.TestCase):
    """软件平台类核心方案章的厚度硬判（两路由通用·节级归类）+ 五级解析。
    修复前：硬判只认服务类'服务方案'文件、且只解析到####，软件类空洞技术标退0漏过。"""

    def _run(self, name: str, content: str):
        with tempfile.TemporaryDirectory() as td:
            draft = Path(td) / name
            draft.write_text(content, encoding="utf-8")
            # 软件类不加 --preresearch
            return subprocess.run(["python3", str(SCRIPT), "--strict", str(draft)],
                                  capture_output=True, text=True)

    def _leaves(self, n, para_text, n_para):
        # n 个五级(#####)叶子，每叶 n_para 段
        body = ""
        for i in range(n):
            body += f"##### 子功能{i}\n\n" + "\n\n".join([para_text] * n_para) + "\n\n"
        return body

    def test_software_core_thin_five_level_leaves_fail(self):
        # 详细方案>设计方案>功能模块 下 6 个薄五级叶(每叶1段短句) → 核心方案章硬判退1
        content = "## 详细方案\n\n### 设计方案\n\n#### 某功能模块\n\n" + self._leaves(6, "本功能负责处理数据。", 1)
        r = self._run("16_技术.md", content)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("核心方案章硬判", r.stdout)

    def test_software_core_thick_leaves_pass(self):
        # 同结构但每叶2段、每段≥170字 → 退0
        para = "本功能负责在平台内完成设备数据的接入、校验、建模与结果输出并留痕。" * 6
        content = "## 详细方案\n\n### 设计方案\n\n#### 某功能模块\n\n" + self._leaves(6, para, 2)
        r = self._run("16_技术.md", content)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_software_support_section_thin_does_not_fail(self):
        # 进度计划(支撑章·非核心方案) 薄五级叶 → 不硬判、退0
        content = "## 进度计划管控\n\n### 项目实施计划\n\n#### 阶段划分\n\n" + self._leaves(6, "本步骤完成相应工作。", 1)
        r = self._run("20_进度计划.md", content)
        self.assertEqual(r.returncode, 0, r.stdout)

    # —— Codex 审计反例锁定：支撑章排除 / 核心同义词 / 薄叶占比 ——
    def test_support_section_under_core_ancestor_is_excluded(self):
        # ##技术方案 > ###进度计划 > 薄叶：祖先含支撑词"进度"，即便挂在"技术方案"核心祖先下也不硬判 → 退0
        content = "## 技术方案\n\n### 进度计划\n\n#### 阶段\n\n" + self._leaves(6, "本步骤完成相应工作。", 1)
        r = self._run("16_技术.md", content)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_core_synonym_platform_function_matched(self):
        # ##平台功能建设：核心同义词，薄叶应硬判 → 退1（原core正则漏判此类）
        content = "## 平台功能建设\n\n### 功能模块\n\n" + self._leaves(6, "本功能处理数据。", 1)
        r = self._run("16_技术.md", content)
        self.assertEqual(r.returncode, 1, r.stdout)

    def test_thin_ratio_catches_few_huge_leaves_masking(self):
        # 4薄叶+1超厚叶：均值可能达标但薄叶占比80%>0.65 → 硬判退1（防超厚叶拉均值蒙混）
        thick = "本功能完成设备数据接入校验建模与输出并留痕说明其机制。" * 10
        content = ("## 详细方案\n\n### 设计方案\n\n#### 模块\n\n" + self._leaves(4, "短句。", 1)
                   + f"##### 厚叶\n\n{thick}\n\n{thick}\n\n{thick}\n\n")
        r = self._run("16_技术.md", content)
        self.assertEqual(r.returncode, 1, r.stdout)
