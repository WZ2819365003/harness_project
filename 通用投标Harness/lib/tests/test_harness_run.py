# -*- coding: utf-8 -*-
"""harness_run 阶段编排入口测试（重构 #1）。"""
from __future__ import annotations
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import harness_run as H


class OrphanSelfCheckTests(unittest.TestCase):
    """严谨保障：任何 check_*/verify_*/leak_words 闸都必须归位（阶段/聚合/钩子）。
    新增闸若忘挂阶段，此测试即红——防"组件建了不起作用"。"""
    def test_no_orphan_gates(self):
        orphans = H.orphan_gates()
        self.assertEqual(orphans, [], f"存在孤儿闸（须挂阶段或登记聚合/钩子）：{orphans}")

    def test_no_orphan_components(self):
        # P2-3：所有脚本都须起作用（挂阶段/聚合/钩子/被import/被skill调用）。新脚本没接线即红。
        orphans = H.orphan_components()
        self.assertEqual(orphans, [], f"存在孤儿组件（脚本没起作用，须接线或豁免）：{orphans}")

    def test_every_gate_accounted_for(self):
        all_g = H.all_gate_scripts()
        covered = H.staged_gate_scripts() | H.aggregated_in_verify() | H.NON_STAGE
        self.assertTrue(all_g <= covered, f"未归位：{all_g - covered}")

    def test_aggregated_derived_from_verify_source(self):
        # 聚合集合【扫源码派生】而非手工——每个都必须真被 verify_bid.py import 或 subprocess 引用
        agg = H.aggregated_in_verify()
        self.assertTrue(agg, "应从 verify_bid.py 扫出聚合闸")
        src = (Path(H.SCRIPT_DIR) / "verify_bid.py").read_text(encoding="utf-8")
        for g in agg:
            self.assertTrue(f"{g}.py" in src or f"from {g} import" in src or f"import {g}" in src,
                            f"{g} 派生为聚合闸，但 verify_bid.py 未真正引用")
        # 已知应聚合的代表闸确在派生集合里（防正则漏抓）
        for g in ("check_compliance", "check_figure_coverage", "check_assembly", "leak_words"):
            self.assertIn(g, agg)


class StageOrderTests(unittest.TestCase):
    def test_s2_dry_run_does_not_execute_or_save(self):
        import io
        from contextlib import redirect_stdout
        from unittest.mock import patch
        output = io.StringIO()
        with patch("sys.argv", ["harness_run.py", "run", "s2", "--dry-run"]), \
                patch.object(H, "run_stage", side_effect=AssertionError("dry-run executed stage")), \
                patch.object(H, "save_manifest", side_effect=AssertionError("dry-run wrote manifest")), \
                redirect_stdout(output):
            self.assertEqual(H.main(), 0)
        self.assertIn("S2.5", output.getvalue())
        self.assertIn("freeze_bid --check", output.getvalue())

    def test_prior_required_s2_includes_the_real_s1_route_gate(self):
        pr = H.prior_required("s2")
        self.assertIn("s0", pr)          # s0 有闸 → 门控
        self.assertIn("s1", pr)
        self.assertIn(("project_route", ["--check"], False), H.STAGES["s1"]["gates"])

    def test_prior_required_s5_chain(self):
        pr = H.prior_required("s5")
        self.assertIn("s0", pr)
        self.assertIn("s2", pr)
        self.assertIn("s3", pr)          # s3 有聚合器 verify_bid → 门控
        self.assertIn("s4", pr)

    def test_all_stages_present_and_ordered(self):
        self.assertEqual(list(H.STAGES.keys()), H.STAGE_ORDER)

    def test_v3_s2_exposes_substeps_and_freeze_products(self):
        self.assertEqual(len(H.STAGES["s2"]["substeps"]), 5)
        for rel in ("config/要素大纲对照.json", "config/事实基线.json",
                    "config/事实基线.md", "config/评审索引表.md", "config/流程冻结.json"):
            self.assertIn(rel, H.STAGES["s2"]["products"])
            self.assertIn(rel, H.STAGES["s3"]["depends"])

    def test_editorial_is_not_run_twice_at_s5(self):
        self.assertEqual([g[0] for g in H.STAGES["s5"]["gates"]], ["verify_bid"])


class ProductAndStaleTests(unittest.TestCase):
    """严谨硬化（Codex P1）：产物契约 + stale 门控。"""
    def test_missing_products_detected(self):
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "config").mkdir()
            with patch.object(H, "DATA_ROOT", Path(td)):
                miss = H.check_products("s0")   # 空项目 → 三个产物全缺
                self.assertTrue(any("需求清单" in m for m in miss))
                self.assertTrue(any("项目约束" in m for m in miss))

    def test_glob_product_needs_nonempty(self):
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "草稿").mkdir()
            (Path(td) / "草稿" / "empty.md").write_text("", encoding="utf-8")  # 空文件不算
            with patch.object(H, "DATA_ROOT", Path(td)):
                self.assertTrue(H.check_products("s3"))   # 只有空草稿 → 仍缺
            (Path(td) / "草稿" / "real.md").write_text("内容", encoding="utf-8")
            with patch.object(H, "DATA_ROOT", Path(td)):
                self.assertEqual(H.check_products("s3"), ["config/成稿审查.json"])
            (Path(td) / "config").mkdir()
            (Path(td) / "config" / "成稿审查.json").write_text(
                '{"completed": true, "issues": []}', encoding="utf-8")
            with patch.object(H, "DATA_ROOT", Path(td)):
                self.assertEqual(H.check_products("s3"), [])

    def test_prior_status_stale_on_input_change(self):
        from unittest.mock import patch
        m = {"stages": {"s0": {"result": "PASS", "fingerprint": "AAA", "checker": "c1",
                                "scripts_fp": H._scripts_fp("s0")}}}
        with patch.object(H, "_stage_fingerprint", return_value="AAA"):
            self.assertEqual(H._prior_status(m, "s0", "c1"), "PASS")
            self.assertEqual(H._prior_status(m, "s0", "c2"), "STALE")   # checker 变
        with patch.object(H, "_stage_fingerprint", return_value="BBB"):
            self.assertEqual(H._prior_status(m, "s0", "c1"), "STALE")   # 该阶段依赖/产物变

    def test_prior_status_non_pass(self):
        self.assertEqual(H._prior_status({"stages": {}}, "s0", "y"), "未运行")
        m = {"stages": {"s0": {"result": "FAIL", "fingerprint": "x", "checker": "y"}}}
        self.assertEqual(H._prior_status(m, "s0", "y"), "FAIL")

    def test_per_stage_fingerprint_scoped_to_depends_products(self):
        # 分阶段作用域：s0 指纹只由其 depends+products 决定，不含草稿（P1-3 不误伤）
        deps = set(H.STAGES["s0"].get("depends", [])) | set(H.STAGES["s0"].get("products", []))
        self.assertNotIn("草稿/*.md", deps)   # s0 不依赖草稿 → 改草稿不使 s0 STALE
        self.assertIn("草稿/*.md", set(H.STAGES["s3"].get("products", [])))


class ReleaseBoundaryTests(unittest.TestCase):
    """交付边界（P1-2）：上游未过/被 force/整本缺 → 拒发。"""
    def _all_pass(self):
        # 构造 s0..s4 全 PASS+fresh 的 manifest（patch 指纹与 checker 使 fresh）
        return {"stages": {s: {"result": "PASS", "fingerprint": "FP", "checker": "CK",
                               "scripts_fp": H._scripts_fp(s)}
                           for s in H.STAGE_ORDER}}

    def test_forced_upstream_blocks_release(self):
        from unittest.mock import patch
        m = self._all_pass()
        m["stages"]["s2"]["forced"] = {"reason": "x"}
        with patch.object(H, "_stage_fingerprint", return_value="FP"), \
             patch.object(H, "_final_docx", return_value=Path("/x.docx")):
            b = H.release_blockers(m, "CK")
        self.assertTrue(any("s2" in x and "forced" in x for x in b))

    def test_stale_upstream_blocks_release(self):
        from unittest.mock import patch
        with patch.object(H, "_stage_fingerprint", return_value="DIFFERENT"), \
             patch.object(H, "_final_docx", return_value=Path("/x.docx")):
            b = H.release_blockers(self._all_pass(), "CK")   # 指纹不匹配 → STALE
        self.assertTrue(any("STALE" in x for x in b))

    def test_missing_final_docx_blocks(self):
        from unittest.mock import patch
        with patch.object(H, "_stage_fingerprint", return_value="FP"), \
             patch.object(H, "_final_docx", return_value=None):
            b = H.release_blockers(self._all_pass(), "CK")
        self.assertTrue(any("整本" in x for x in b))

    def test_clean_upstream_no_blockers(self):
        from unittest.mock import patch
        with patch.object(H, "_stage_fingerprint", return_value="FP"), \
             patch.object(H, "_final_docx", return_value=Path("/x.docx")):
            self.assertEqual(H.release_blockers(self._all_pass(), "CK"), [])


class ManifestTests(unittest.TestCase):
    def test_manifest_roundtrip(self):
        import tempfile, json
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            mf = Path(td) / "门禁清单.json"
            with patch.object(H, "MANIFEST", mf):
                self.assertEqual(H.load_manifest(), {"stages": {}})
                H.save_manifest({"stages": {"s0": {"result": "PASS"}}})
                self.assertEqual(H.load_manifest()["stages"]["s0"]["result"], "PASS")
                self.assertIsInstance(json.loads(mf.read_text(encoding="utf-8")), dict)


if __name__ == "__main__":
    unittest.main()


class S0RetryCapTests(unittest.TestCase):
    def test_third_s0_attempt_blocked_after_two_fails(self):
        m = {"stages": {}}
        for _ in range(2):
            self.assertFalse(H.retry_blocked("s0", m))
            m["stages"]["s0"] = {"result": "FAIL", "fail_streak": H.next_fail_streak("s0", m, False)}
        self.assertTrue(H.retry_blocked("s0", m))
        self.assertEqual(H.next_fail_streak("s0", m, True), 0)

    def test_script_fix_grants_one_rerun_but_streak_accumulates(self):
        m = {"stages": {"s0": {"result": "FAIL", "fail_streak": 2, "scripts_fp": "old-fingerprint"}}}
        self.assertFalse(H.retry_blocked("s0", m))          # 抽取脚本已改 → 多给一次
        self.assertEqual(H.next_fail_streak("s0", m, False), 3)   # 累计不清零
        m["stages"]["s0"].update(fail_streak=3, scripts_fp=H._scripts_fp("s0"))
        self.assertTrue(H.retry_blocked("s0", m))           # 同一脚本 → 再拦

    def test_hard_cap_blocks_even_after_script_change(self):
        m = {"stages": {"s0": {"result": "FAIL", "fail_streak": 4, "scripts_fp": "changed-again"}}}
        self.assertTrue(H.retry_blocked("s0", m))

    def test_other_stages_not_capped(self):
        m = {"stages": {"s3": {"result": "FAIL", "fail_streak": 5}}}
        self.assertFalse(H.retry_blocked("s3", m))


def _recorded_passes():
    return {"stages": {stage: {"result": "PASS", "checker": "CK", "fingerprint": "DATA",
                              "scripts_fp": H._scripts_fp(stage)} for stage in H.STAGE_ORDER}}


def test_uncommitted_gate_edit_invalidates_pass_and_downstream(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "SCRIPT_DIR", tmp_path)
    monkeypatch.setattr(H, "_stage_fingerprint", lambda stage: "DATA")
    gate = tmp_path / "extract_constraints.py"
    gate.write_text("print('before')\n")
    recorded = _recorded_passes()
    assert H._prior_status(recorded, "s0", "CK") == "PASS"
    gate.write_text("print('after')\n")
    assert H._prior_status(recorded, "s0", "CK") == "STALE"
    assert H._prior_status(recorded, "s1", "CK") == "STALE"
    monkeypatch.setattr(H, "_final_docx", lambda: tmp_path / "final.docx")
    assert any("s0" in error and "STALE" in error
               for error in H.release_blockers(recorded, "CK"))


def test_aggregator_edit_changes_s3_and_s4_code_fingerprints(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "SCRIPT_DIR", tmp_path)
    aggregator = tmp_path / "verify_bid.py"
    aggregator.write_text("print('before')\n")
    before = {stage: H._scripts_fp(stage) for stage in ("s0", "s3", "s4", "s5")}
    aggregator.write_text("print('after')\n")
    assert H._scripts_fp("s0") == before["s0"]
    for stage in ("s3", "s4", "s5"):
        assert H._scripts_fp(stage) != before[stage]


def test_transitive_local_dependency_edit_invalidates_pass(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "SCRIPT_DIR", tmp_path)
    monkeypatch.setattr(H, "_stage_fingerprint", lambda stage: "DATA")
    (tmp_path / "extract_constraints.py").write_text("from helper import run\n")
    (tmp_path / "helper.py").write_text("from leaf import run\n")
    leaf = tmp_path / "leaf.py"
    leaf.write_text("VALUE = 1\n")
    recorded = _recorded_passes()
    leaf.write_text("VALUE = 2\n")
    assert H._prior_status(recorded, "s0", "CK") == "STALE"


def test_subprocess_checker_and_js_dependency_changes_are_tracked(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "SCRIPT_DIR", tmp_path)
    (tmp_path / "verify_bid.py").write_text("run('check_extra.py')\n")
    checker = tmp_path / "check_extra.py"
    checker.write_text("print('before')\n")
    before = H._scripts_fp("s3")
    checker.write_text("print('after')\n")
    assert H._scripts_fp("s3") != before
    (tmp_path / "generate_docx.js").write_text("require('./formula');\n")
    formula = tmp_path / "formula.js"
    formula.write_text("module.exports = 1;\n")
    before = H._scripts_fp("s4")
    formula.write_text("module.exports = 2;\n")
    assert H._scripts_fp("s4") != before


def test_unrelated_renderer_edit_does_not_invalidate_s0(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "SCRIPT_DIR", tmp_path)
    monkeypatch.setattr(H, "_stage_fingerprint", lambda stage: "DATA")
    renderer = tmp_path / "generate_docx.js"
    renderer.write_text("// before\n")
    recorded = _recorded_passes()
    renderer.write_text("// after\n")
    assert H._prior_status(recorded, "s0", "CK") == "PASS"
    assert H._prior_status(recorded, "s4", "CK") == "STALE"


def test_stage_contract_edit_invalidates_pass(tmp_path, monkeypatch):
    import copy
    monkeypatch.setattr(H, "SCRIPT_DIR", tmp_path)
    monkeypatch.setattr(H, "STAGES", copy.deepcopy(H.STAGES))
    monkeypatch.setattr(H, "_stage_fingerprint", lambda stage: "DATA")
    recorded = _recorded_passes()
    H.STAGES["s0"]["gates"][0] = ("extract_constraints", ["--changed-option"], False)
    assert H._prior_status(recorded, "s0", "CK") == "STALE"


def test_legacy_pass_without_code_fingerprint_requires_rerun(monkeypatch):
    monkeypatch.setattr(H, "_stage_fingerprint", lambda stage: "DATA")
    recorded = {"stages": {"s0": {"result": "PASS", "fingerprint": "DATA", "checker": "CK"}}}
    assert H._prior_status(recorded, "s0", "CK") == "STALE"


def _isolated_runner(tmp_path, monkeypatch):
    import copy
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    monkeypatch.setattr(H, "SCRIPT_DIR", scripts)
    monkeypatch.setattr(H, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(H, "MANIFEST", tmp_path / "config/门禁清单.json")
    monkeypatch.setattr(H, "_checker_version", lambda: "CK")
    stages = copy.deepcopy(H.STAGES)
    for stage, gate in (("s0", "gate"), ("s1", "next_gate")):
        stages[stage].update(steps=[], depends=[], products=[], gates=[(gate, [], False)])
    monkeypatch.setattr(H, "STAGES", stages)
    return scripts


def test_runner_blocks_next_stage_until_changed_checker_is_rerun(tmp_path, monkeypatch):
    scripts = _isolated_runner(tmp_path, monkeypatch)
    gate = scripts / "gate.py"
    gate.write_text("print('checked')\n")
    marker = scripts / "ran-next"
    (scripts / "next_gate.py").write_text(
        "from pathlib import Path\nPath(__file__).with_name('ran-next').write_text('yes')\n")
    assert H.run_stage("s0", final=False, force=False) == 0
    gate.write_text("print('checked revised rules')\n")
    assert H.run_stage("s1", final=False, force=False) == 3
    assert not marker.exists()
    assert "s1" not in H.load_manifest()["stages"]
    assert H.run_stage("s0", final=False, force=False) == 0
    assert H.run_stage("s1", final=False, force=False) == 0
    assert marker.exists()


def test_code_change_during_gate_run_cannot_be_recorded_as_pass(tmp_path, monkeypatch):
    scripts = _isolated_runner(tmp_path, monkeypatch)
    (scripts / "gate.py").write_text(
        "from pathlib import Path\nPath(__file__).write_text(\"print('new rules')\\n\")\n")
    assert H.run_stage("s0", final=False, force=False) == 2
    record = H.load_manifest()["stages"]["s0"]
    assert record["result"] == "FAIL"
    assert any("代码" in message for message in record["infra_fail"])


def test_s0_can_be_retried_after_the_operator_corrects_the_inputs(monkeypatch):
    monkeypatch.setattr(H, "_stage_fingerprint", lambda stage: "corrected")
    record = {"stages": {"s0": {"result": "FAIL", "fail_streak": 4, "fingerprint": "previous"}}}
    assert not H.retry_blocked("s0", record)
    assert H.next_fail_streak("s0", record, False) == 1
