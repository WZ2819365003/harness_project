from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import hook_draft_scope as hook


def _evt(path: str, tool: str = "Write", content: str | None = None) -> dict:
    ti = {"file_path": path}
    if content is not None:
        ti["content"] = content
    return {"tool_name": tool, "tool_input": ti}


class HookDraftScopeTests(unittest.TestCase):
    def _write(self, text: str) -> str:
        d = Path(tempfile.mkdtemp()) / "草稿"
        d.mkdir(parents=True)
        p = d / "07_服务方案.md"
        p.write_text(text, encoding="utf-8")
        return str(p)

    def test_ignores_non_draft_files(self):
        code, out, err = hook.evaluate_event(_evt("/tmp/somewhere/notes.md"))
        self.assertEqual(code, 0)
        self.assertEqual((out, err), ("", ""))

    def test_ignores_non_write_tools(self):
        code, out, err = hook.evaluate_event(_evt("/x/草稿/07.md", tool="Read"))
        self.assertEqual(code, 0)

    def test_warns_flat_service_section_with_fix_hint(self):
        body = "本节阐述项目实施方案的总体安排。" * 60
        path = self._write("## 7.4 项目实施方案\n\n### 7.4.1 实施总体安排\n\n" + body + "\n")
        code, out, err = hook.evaluate_event(_evt(path))
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("service_subsection_lacks_h4", out)
        self.assertIn("怎么改", out)

    def test_warns_service_h4_stub_even_with_headings(self):
        # 长 H3 + 几个空 H4 桩：标题有了但内容空 -> 保留质量 WARN
        intro = "实施总体安排概述与原则说明。" * 70
        path = self._write(
            "## 7.4 项目实施方案\n\n### 7.4.1 实施总体安排\n" + intro + "\n"
            "#### 组织\n负责。\n#### 进度\n控制。\n"
        )
        code, out, err = hook.evaluate_event(_evt(path))
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("service_h4_too_thin", out)


    def test_deep_layered_section_passes(self):
        # 真正写厚的 2 个 H4（各≥100字、含执行落地词）-> 放行
        seg_a = "组织架构按项目领导小组、项目经理、专项小组三级设置，明确各层职责与汇报流程，关键里程碑由领导小组确认。" * 3
        seg_b = "进度控制以周例会和里程碑双轨推进，建立进度台账与纠偏流程，交付物逐项留痕并纳入验收。" * 3
        path = self._write(
            "## 7.4 项目实施方案\n\n### 7.4.1 实施总体安排\n"
            f"#### 组织架构与职责\n{seg_a}\n[TABLE: 职责矩阵]\n"
            f"#### 进度控制与纠偏\n{seg_b}\n"
        )
        code, out, err = hook.evaluate_event(_evt(path))
        self.assertEqual(code, 0)
        self.assertEqual(err, "")

    def test_post_hook_text_stage_allows_complex_visual_before_image(self):
        body = (
            "全景监控工作台面向县域虚拟电厂运行值班场景，主视图按左侧资源树、顶部指标卡、中央地图与曲线区、右侧告警工单区组织，"
            "值班人员可以按园区、台区、企业和设备类型筛选资源，系统同步展示实时负荷、光伏出力、储能荷电状态、可调容量和响应执行偏差。"
            "页面数据由采集网关、计量接口和调度指令回执汇聚形成，经过状态清洗、时间对齐和异常剔除后进入监控服务，刷新失败时保留最近可信值并标注数据质量。"
            "当负荷越限、通信中断或响应偏差超过阈值时，系统触发告警分级、工单派发和处置闭环，处置结果反写运行台账并作为验收留痕。"
        )
        path = self._write(
            "### 系统详细功能设计\n\n"
            "#### 运行监控模块\n"
            "##### 全景监控工作台\n"
            f"{body}\n"
        )
        code, out, err = hook.evaluate_event(_evt(path))
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertNotIn("complex_visual_lacks_live_image", out + err)


    def test_new_content_scope_default_warn_not_block(self):
        # 默认 WARN：一次写 4 个子功能 -> 不阻断(exit 0)，但 additionalContext 给提示。
        txt = "#### 模块\n" + "".join(f"##### 子功能{i}\n内容{i}。\n" for i in range(4))
        path = self._write(txt)
        code, out, err = hook.evaluate_event(_evt(path, content=txt))
        self.assertEqual(code, 0)
        self.assertIn("new_content_too_many_h5", out)

    def test_new_content_scope_blocks_when_level_error(self):
        # 逐块子代理流程设 HARNESS_SCOPE_LEVEL=ERROR -> 一次 MultiEdit 写 4 个子功能阻断。
        import os
        txt = "#### 模块\n" + "".join(f"##### 子功能{i}\n内容{i}。\n" for i in range(4))
        path = self._write(txt)
        evt = {"tool_name": "MultiEdit",
               "tool_input": {"file_path": path,
                              "edits": [{"new_string": f"##### 子功能{i}\n内容{i}。"} for i in range(4)]}}
        os.environ["HARNESS_SCOPE_LEVEL"] = "ERROR"
        try:
            code, out, err = hook.evaluate_event(evt)
        finally:
            os.environ.pop("HARNESS_SCOPE_LEVEL", None)
        self.assertEqual(code, 2)
        self.assertIn("new_content_too_many_h5", err)


    def test_visual_stage_flag_silences_text_marker_noise(self):
        # 第二阶段：项目 config/visual_stage 存在时，[IMAGE]/[TABLE] 标记不再被当“第一阶段误插”报。
        body = "本节阐述总体架构设计与实现要点。" * 30
        txt = ("## 5.6 功能设计方案\n\n#### 模块\n##### 子功能\n" + body
               + "\n[IMAGE: 非实况图。白底架构示意图，端边云三层分布，标注各层职责与数据流向箭头 | 图1]\n")
        path = self._write(txt)
        proj = Path(path).parent.parent
        code, out, err = hook.evaluate_event(_evt(path))
        self.assertIn("text_stage_has_visual_marker", out + err)
        (proj / "config").mkdir(parents=True, exist_ok=True)
        (proj / "config" / "visual_stage").write_text("", encoding="utf-8")
        code, out, err = hook.evaluate_event(_evt(path))
        self.assertNotIn("text_stage_has_visual_marker", out + err)
        self.assertIn("第二阶段图表", out + err)

    def test_visual_stage_blocks_image_that_is_first_after_heading(self):
        txt = "## 项目目标\n[IMAGE: 流程图。项目目标关系图 | 项目目标图]\n本节说明目标。\n"
        path = self._write(txt)
        proj = Path(path).parent.parent
        (proj / "config").mkdir(parents=True, exist_ok=True)
        (proj / "config" / "visual_stage").write_text("", encoding="utf-8")
        code, out, err = hook.evaluate_event(_evt(path))
        self.assertEqual(code, 2)
        self.assertIn("image_before_first_paragraph", err)

    def test_scope_strict_flag_blocks_without_env(self):
        # 流程级严格：项目 config/scope_strict 存在时，不依赖 env 也硬卡（逐块深写流程）。
        txt = "#### 模块\n" + "".join(f"##### 子功能{i}\n内容{i}。\n" for i in range(4))
        path = self._write(txt)
        proj = Path(path).parent.parent
        (proj / "config").mkdir(parents=True, exist_ok=True)
        (proj / "config" / "scope_strict").write_text("", encoding="utf-8")
        code, out, err = hook.evaluate_event(_evt(path, content=txt))
        self.assertEqual(code, 2)
        self.assertIn("new_content_too_many_h5", err)


if __name__ == "__main__":
    unittest.main()
