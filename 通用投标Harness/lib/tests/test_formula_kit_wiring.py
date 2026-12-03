# -*- coding: utf-8 -*-
"""共用公式模块（formula_kit）接进本 harness 之后的**接线**测试。

判据本身在共用模块 `公式模块/tests/` 里测（88 条）；这里只测本 harness 关心的三件事：

1. **三个薄包装的退出码是不是本 harness 的口径**（three：0 通过 / 1 提示 / 2 阻断或执行错误）。
   闸的价值全在退出码上——钩子与 verify_bid 只看它，不解析 stdout。
2. **verify_bid 真的会因为公式问题报条目**。"机制建了没入口等于没建"：
   语法闸与数值闸若只存在于 lib/scripts/ 而没接进终审，跳过它们不会有任何代价。
3. **formula.js 是转发件、副本与共用模块源没漂移**。

反例都取自实测：`\x08egin{cases}` 是 `\begin{cases}` 被 Python 非 raw 字符串
吃掉反斜杠留下的控制字符残骸（`\b` = 退格），它不可见、一路带进 Word 变成
肉眼可见的 `begincases`——用户在十份交付稿里逐一手改过这类东西。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

HARNESS = Path(__file__).resolve().parents[2]
SCRIPTS = HARNESS / "lib" / "scripts"
SHARED = HARNESS.parent / "公式模块"          # 共用模块的源（可能不在——harness 单独拷走时）

SANITY = SCRIPTS / "check_formula_sanity.py"
SYNTAX = SCRIPTS / "check_formula_syntax.py"
NUMERIC = SCRIPTS / "check_numeric_consistency.py"

# `\x08egin{cases}` 必须是**真的控制字符**，不是字面的反斜杠 x 0 8。
# 写成字面串这条测试会永远通过（闸根本没被触发），是最典型的空断言。
WRECK = ("## 5.技术方案\n"
         "分段调节量由下式确定：\n\n"
         "[FORMULA: y = \x08egin{cases} a & x>0 \\\\ b & x \\le 0 \\end{cases}]\n\n"
         "式中 $a$ 为上界、$b$ 为下界、$y$ 为输出、$x$ 为输入。\n")

CLEAN = ("## 5.技术方案\n"
         "分段调节量由下式确定：\n\n"
         "[FORMULA: y = \\begin{cases} a & x>0 \\\\ b & x \\le 0 \\end{cases}]\n\n"
         "式中 $a$ 为上界、$b$ 为下界、$y$ 为输出、$x$ 为输入。\n")

NO_FORMULA = "## 5.技术方案\n本章不含任何公式，只有普通叙述。\n"


def run(script: Path, *args, cwd=None):
    r = subprocess.run([sys.executable, str(script), *[str(a) for a in args]],
                       capture_output=True, text=True, cwd=str(cwd) if cwd else None)
    return r.returncode, r.stdout + r.stderr


class SyntaxGateTests(unittest.TestCase):
    """语法闸：控制字符残骸必须阻断，--fix 之后必须放行。"""

    def setUp(self):
        import tempfile
        self.d = tempfile.mkdtemp()
        self.md = Path(self.d) / "05_技术.md"

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_control_char_wreck_is_blocking(self):
        self.md.write_text(WRECK, encoding="utf-8")
        code, out = run(SYNTAX, self.md)
        self.assertEqual(code, 2, f"控制字符残骸必须按阻断算（three 协议返 2）：\n{out}")
        self.assertIn("控制字符", out)

    def test_fix_repairs_wreck_and_gate_passes(self):
        """--fix 之后**重跑必须放行**（残骸真的从盘上没了）。

        注意 `--fix` 那一趟自己仍可能返 2：报告是**修复前**扫出来的，
        残骸会连带派生一条「缺 \\begin{cases}」的不可自动修复项，而退出码按
        修复前的清单算。所以"修好了没有"要看重跑，不看 --fix 那趟的码。
        （这一点已作为共用模块的可用性瑕疵回报，本 harness 不本地分叉。）
        """
        self.md.write_text(WRECK, encoding="utf-8")
        code, out = run(SYNTAX, self.md, "--fix")
        self.assertIn("已自动修复 1 处", out, out)
        # 残骸真的从盘上消失了，且改盘前留了 .bak
        body = self.md.read_text(encoding="utf-8")
        self.assertNotIn("\x08", body)
        self.assertIn("\\begin{cases}", body)
        self.assertTrue(Path(str(self.md) + ".bak").exists(), "改盘前应留 .bak")
        # 重跑（不带 --fix）必须干净放行
        code2, out2 = run(SYNTAX, self.md)
        self.assertEqual(code2, 0, f"--fix 之后重跑仍未放行：\n{out2}")

    def test_clean_piecewise_passes(self):
        """写对的分段函数不能被报——误报比漏报更致命，一道天天喊狼来了的闸会被绕过。"""
        self.md.write_text(CLEAN, encoding="utf-8")
        code, out = run(SYNTAX, self.md)
        self.assertEqual(code, 0, out)

    def test_file_without_formula_is_skipped(self):
        self.md.write_text(NO_FORMULA, encoding="utf-8")
        code, out = run(SYNTAX, self.md)
        self.assertEqual(code, 0)
        self.assertIn("跳过", out)


class SanityGateTests(unittest.TestCase):
    """健全性闸：口径是 three 协议 + loose（块级要素契约第③条）。"""

    def setUp(self):
        import tempfile
        self.d = tempfile.mkdtemp()
        self.md = Path(self.d) / "05_技术.md"

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_undefined_symbol_is_blocking(self):
        self.md.write_text("## 5\n由下式计算：\n\n[FORMULA: L = L_{base} + L_{net\\_pv}]\n\n"
                           "正文只提到基线负荷。\n", encoding="utf-8")
        code, out = run(SANITY, self.md)
        self.assertEqual(code, 2, f"symbol_undefined 是阻断级，three 协议应返 2：\n{out}")
        self.assertIn("symbol_undefined", out)

    def test_symbol_mentioned_anywhere_passes(self):
        """契约硬底线：该符号在正文任意处出现即算通过（loose，不是售前的 strict）。"""
        self.md.write_text("## 5\n由下式计算：\n\n[FORMULA: L = L_{base}]\n\n"
                           "式中 $L_{base}$ 为基线负荷。\n", encoding="utf-8")
        code, out = run(SANITY, self.md)
        self.assertEqual(code, 0, out)

    def test_default_strictness_is_loose(self):
        import check_formula_sanity as cfs
        self.assertEqual(cfs.STRICTNESS, "loose")
        self.assertEqual(cfs.PROTOCOL, "three")


class NumericGateTests(unittest.TestCase):
    """数值复算闸：无台账跳过（0）、数字对不上阻断（2）、台账损坏是执行错误（2）。"""

    def setUp(self):
        import tempfile
        self.d = Path(tempfile.mkdtemp())
        self.md = self.d / "05_技术.md"
        self.md.write_text("## 5\n煤机度电成本为 257.8 元/兆瓦时。\n", encoding="utf-8")
        self.ledger = self.d / "数值台账.json"

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _write_ledger(self, claimed):
        self.ledger.write_text(json.dumps({
            "常量": {"P_coal": 865, "b": 298},
            "校验项": [{"名称": "煤机度电成本", "表达式": "P_coal * b / 1000",
                        "容差": 0.5, "单位": "元/兆瓦时",
                        "样本": [{"入": {}, "值": claimed, "出处": "5 成本表"}]}],
        }, ensure_ascii=False), encoding="utf-8")

    def test_missing_ledger_is_skip_not_failure(self):
        """多数投标项目不需要台账——缺台账返 0，别把闸变成"人人先建个空文件"的形式主义。"""
        code, out = run(NUMERIC, self.md, "--ledger", self.d / "不存在.json")
        self.assertEqual(code, 0, out)
        self.assertIn("跳过", out)

    def test_matching_number_passes(self):
        self._write_ledger(257.77)      # 865*298/1000 = 257.77，正文写 257.8，在容差内
        code, out = run(NUMERIC, self.md, "--ledger", self.ledger)
        self.assertEqual(code, 0, out)

    def test_mismatched_number_is_blocking(self):
        self._write_ledger(0.2578)      # 少除了 1000——正是实测踩过的那类错
        code, out = run(NUMERIC, self.md, "--ledger", self.ledger)
        self.assertEqual(code, 2, f"数字与公式对不上必须阻断：\n{out}")
        self.assertIn("对不上", out)

    def test_broken_ledger_is_execution_error_not_pass(self):
        """台账损坏 ≠ 无台账。前者返 2（你声明了要复算却坏了），静默返 0 就是假绿。"""
        self.ledger.write_text("{ 这不是 json", encoding="utf-8")
        code, out = run(NUMERIC, self.md, "--ledger", self.ledger)
        self.assertEqual(code, 2, out)


class VerifyBidWiringTests(unittest.TestCase):
    """verify_bid 终审真的会因公式问题报条目——"机制建了没入口等于没建"。

    做法：把 lib/scripts 与 assets/presets 拷进一个**临时 harness 根**再跑 verify_bid。
    `_paths.HARNESS_ROOT` 是按脚本文件位置算的，所以副本天然指向副本自己的
    `.current_project`——既能端到端跑通，又完全不碰真 harness 的活动项目。
    """

    @classmethod
    def setUpClass(cls):
        import tempfile
        cls.d = Path(tempfile.mkdtemp())
        (cls.d / "lib").mkdir()
        (cls.d / "assets").mkdir()
        shutil.copytree(SCRIPTS, cls.d / "lib" / "scripts",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(HARNESS / "assets" / "presets", cls.d / "assets" / "presets")
        proj = cls.d / "projects" / "p"
        for sub in ("config", "草稿", "输出", "输入"):
            (proj / sub).mkdir(parents=True)
        (cls.d / ".current_project").write_text("projects/p", encoding="utf-8")
        (proj / "config" / "项目配置.json").write_text(json.dumps({
            "章节": {"05": {"中文编号": "五", "章号": 5, "标题": "技术方案",
                            "draft": "05_技术.md", "out": "05_技术.docx",
                            "评分": 0, "关键词": [], "min_chars": 0,
                            "min_img": 0, "min_para": 0}}}, ensure_ascii=False),
            encoding="utf-8")
        cls.draft = proj / "草稿" / "05_技术.md"
        cls.verify = cls.d / "lib" / "scripts" / "verify_bid.py"

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def test_wreck_draft_produces_formula_entry(self):
        self.draft.write_text(WRECK, encoding="utf-8")
        _code, out = run(self.verify, "--final")
        self.assertIn("公式", out, f"verify_bid 终审没报公式条目：\n{out}")
        self.assertIn("公式语法残骸", out)

    def test_undefined_symbol_draft_produces_formula_entry(self):
        self.draft.write_text("## 5.技术方案\n由下式计算：\n\n"
                              "[FORMULA: L = L_{base} + L_{net\\_pv}]\n\n"
                              "正文只提到基线负荷。\n", encoding="utf-8")
        _code, out = run(self.verify, "--final")
        self.assertIn("公式健全性提示", out, out)
        # V3 keeps semantic formula findings advisory even during final
        # verification; the output must place this finding in the warning area.
        warning_at = out.find("⚠️  警告")
        formula_at = out.find("公式健全性提示")
        self.assertGreaterEqual(warning_at, 0, out)
        self.assertGreaterEqual(formula_at, warning_at, out)

    def test_recorded_core_thickness_remains_final_blocker(self):
        self.draft.write_text("## 系统功能\n\n### 资源功能模块\n\n" +
                              "\n".join(f"#### 子功能{i}\n\n本功能完成设备数据接入。\n" for i in range(6)),
                              encoding="utf-8")
        code, out = run(self.verify, "--final")
        self.assertNotEqual(code, 0, out)
        self.assertGreater(out.find("有效厚度不达标"), out.find("❌ 错误"), out)

    def test_thickness_is_advisory_while_drafting(self):
        self.draft.write_text("## 系统功能\n\n### 资源功能模块\n\n" +
                              "\n".join(f"#### 子功能{i}\n\n本功能完成设备数据接入。\n" for i in range(6)),
                              encoding="utf-8")
        _code, out = run(self.verify)
        self.assertIn("有效厚度不达标", out)
        self.assertGreater(out.find("有效厚度不达标"), out.find("⚠️  警告"), out)
        self.assertNotIn("公式健全性不达标", out, out)

    def test_clean_draft_has_no_formula_entry(self):
        self.draft.write_text(CLEAN, encoding="utf-8")
        _code, out = run(self.verify, "--final")
        self.assertNotIn("公式健全性不达标", out, out)
        self.assertNotIn("公式语法残骸", out, out)


class RegistryAndForwardTests(unittest.TestCase):
    def test_three_gates_are_registered_as_aggregated(self):
        """harness_run 的孤儿自检从 verify_bid 源码派生聚合闸集合——三道都得在里头。"""
        import harness_run as H
        agg = H.aggregated_in_verify()
        for g in ("check_formula_sanity", "check_formula_syntax", "check_numeric_consistency"):
            self.assertIn(g, agg, f"{g} 没被 verify_bid 引用，会被判成孤儿闸")
        self.assertEqual(H.orphan_gates(), [])

    def test_formula_js_is_a_forwarder_with_sentinel(self):
        """渲染器真源在共用模块。哨兵句退回时闸不会报错、只会安静失效，所以直接测它。"""
        src = (SCRIPTS / "formula.js").read_text(encoding="utf-8")
        self.assertIn('require("./formula_kit/formula.js")', src)
        self.assertIn("渲染器真源在共用模块，本文件只转发", src)
        self.assertTrue((SCRIPTS / "formula_kit" / "formula.js").exists())

    def test_version_stamp_exists(self):
        stamp = SCRIPTS / "formula_kit" / "FORMULA_KIT_VERSION"
        self.assertTrue(stamp.exists(), "sync.py 应写下版本指纹")
        self.assertTrue(stamp.read_text(encoding="utf-8").startswith("formula_kit "))

    @unittest.skipUnless((SHARED / "sync.py").exists(), "共用模块不在旁边（harness 被单独拷走）")
    def test_copy_has_not_drifted_from_shared_source(self):
        code, out = run(SHARED / "sync.py", "--to", HARNESS, "--check")
        self.assertEqual(code, 0, f"formula_kit 副本与共用模块源漂移：\n{out}")


if __name__ == "__main__":
    unittest.main()
