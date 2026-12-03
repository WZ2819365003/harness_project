# -*- coding: utf-8 -*-
"""路由测试：半软半科（路径B·S1）。"""
from __future__ import annotations
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import project_route as R
import json
import pytest


class HybridRouteTests(unittest.TestCase):
    def test_explicit_hybrid(self):
        self.assertEqual(R.solution_route({"方案路由": "半软半科"}), R.HYBRID_ROUTE)
        self.assertEqual(R.solution_route({"方案路由": "软硬结合"}), R.HYBRID_ROUTE)

    def test_signal_hybrid(self):
        # 既有平台开发、又有算法/仿真 → 半软半科
        cfg = {"标题": "源网荷储全景规划运行模拟平台开发", "项目概述": "含潮流、储能选址定容算法与多时间尺度仿真"}
        self.assertEqual(R.solution_route(cfg), R.HYBRID_ROUTE)

    def test_pure_software_still_software(self):
        cfg = {"标题": "某信息化系统建设", "项目概述": "平台功能模块开发与部署"}
        self.assertEqual(R.solution_route(cfg), R.SOFTWARE_ROUTE)

    def test_pure_service_still_service(self):
        self.assertEqual(R.solution_route({"方案路由": "研究咨询"}), R.SERVICE_ROUTE)
        self.assertTrue(R.is_service_research({"标书等于预研究": True}))

    def test_hybrid_profile(self):
        p = R.route_profile({"方案路由": "半软半科"})
        self.assertIn("块型1", p["深化策略"])
        self.assertIn("worked", p["深化策略"])
        self.assertIn("半软半科", p["大纲范例"])

    def test_hybrid_refinement_enabled(self):
        self.assertTrue(R.requires_outline_refinement({"方案路由": "半软半科"}))


class ProfileAssetsTests(unittest.TestCase):
    """P2-1：route_profile 声明的 asset 路径必须真实存在（防指向不存在目录，drift 即红）。"""
    def test_all_routes_assets_exist(self):
        for cfg in ({"方案路由": "研究咨询"}, {"方案路由": "软件平台"}, {"方案路由": "半软半科"}):
            missing = R.verify_profile_assets(cfg)
            self.assertEqual(missing, [], f"{R.solution_route(cfg)} profile 缺 asset：{missing}")

    def test_software_not_refinement(self):
        # 软件平台类不写深化大纲（走块型1），此为设计而非缺陷
        self.assertFalse(R.requires_outline_refinement({"方案路由": "软件平台"}))


if __name__ == "__main__":
    unittest.main()


def test_operational_algorithms_do_not_turn_a_platform_into_research():
    cfg = {"标题": "虚拟电厂平台建设", "项目概述": "包含负荷预测、算法模型库和优化模型"}
    assert R.solution_route(cfg) == R.SOFTWARE_ROUTE


def test_explicit_unknown_route_is_not_silently_guessed():
    with pytest.raises(ValueError, match="方案路由"):
        R.solution_route({"方案路由": "写错的路由", "标的类型": "软件平台"})


def test_conflicting_route_aliases_are_reported():
    with pytest.raises(ValueError, match="冲突"):
        R.solution_route({"方案路由": "软件平台类", "技术方案路由": "服务研究类"})


def test_refinement_selection_comes_from_the_route_profile(monkeypatch):
    monkeypatch.setitem(R.ROUTE_PROFILES[R.SOFTWARE_ROUTE], "深化资产", "软件类")
    assert R.outline_refinement_profile({"方案路由": "软件平台类"}) == "软件类"


def test_reference_mode_b_does_not_require_an_unused_mode_a_corpus(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "HARNESS_ROOT", tmp_path)
    profile = R.route_profile({"方案路由": "软件平台类"})
    for name in ("大纲范例", "写法样板", "通用块写法"):
        path = tmp_path / profile[name]
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix:
            path.write_text("写法参考", encoding="utf-8")
        else:
            path.mkdir(exist_ok=True)
    assert not R.verify_profile_assets({"方案路由": "软件平台类", "范式": "B"})
    assert any("范式A语料" in x for x in R.verify_profile_assets({"方案路由": "软件平台类", "范式": "A"}))


def test_s1_check_requires_a_confirmed_route(tmp_path, capsys):
    (tmp_path / "config").mkdir()
    (tmp_path / "config/项目配置.json").write_text(json.dumps({"标题": "平台建设"}), encoding="utf-8")
    assert R.main(["--project-root", str(tmp_path), "--check", "--json"]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["guessed"] is True
    assert any("显式" in x for x in result["errors"])


def test_point_to_point_requires_a_real_request_not_a_generic_form_title():
    assert not R.point_to_point_required({"章节": {"6": {"标题": "投标响应表", "评分子项": ["技术响应承诺书"]}}})
    assert not R.point_to_point_required({"点对点应答": {"启用": False}})
    assert R.point_to_point_required({"点对点应答": {"启用": True}})
    assert R.point_to_point_required({"必备章节": ["技术规范书逐条响应"]})


def test_negated_point_to_point_request_does_not_enable_a_chapter():
    assert not R.point_to_point_requested("本次无需逐条应答，按要求编写技术方案。")
    assert R.point_to_point_requested("须逐条响应技术规范书。无需另附商务说明。")


def test_corrupt_route_config_is_reported_by_the_s1_entry(tmp_path, capsys):
    (tmp_path / "config").mkdir()
    (tmp_path / "config/项目配置.json").write_text("{bad json", encoding="utf-8")
    assert R.main(["--project-root", str(tmp_path), "--check", "--json"]) == 2
    assert "项目配置不可读取" in json.loads(capsys.readouterr().out)["errors"][0]


@pytest.mark.parametrize("kind", ["工程施工", "设备采购", "普通运维服务"])
def test_existing_block_type_nine_work_is_not_routed_to_software(kind):
    cfg = {"标的类型": kind, "内容单元块型": "块型9·按工序/设备/服务事项展开"}
    assert R.solution_route(cfg) == "通用技术类"
    assert not R.requires_outline_refinement(cfg)
    assert "块级要素契约" in R.route_profile(cfg)["写法样板"]


def test_generic_route_can_be_confirmed_explicitly():
    assert R.solution_route({"方案路由": "通用技术类"}) == "通用技术类"


def test_selected_mode_a_reference_wins_over_an_unused_recommendation(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "HARNESS_ROOT", tmp_path)
    profile = R.route_profile({"方案路由": "软件平台类"})
    for name in ("大纲范例", "写法样板", "通用块写法"):
        path = tmp_path / profile[name]
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix:
            path.write_text("写法参考", encoding="utf-8")
        else:
            path.mkdir(exist_ok=True)
    selected = tmp_path / "project/inputs/参考标书"
    selected.mkdir(parents=True)
    (selected / "认可稿.md").write_text("已确认同类成品的写法参考", encoding="utf-8")
    cfg = {"方案路由": "软件平台类", "范式": "A", "参考成品目录": "inputs/参考标书"}
    assert not R.verify_profile_assets(cfg, project_root=tmp_path / "project")


@pytest.mark.parametrize("title", ["技术规范书响应承诺书", "技术规范书应答承诺书", "技术规范书响应承诺函"])
def test_spec_prefixed_commitment_form_does_not_request_a_separate_response(title):
    assert not R.point_to_point_requested(title)
    assert not R.point_to_point_required({"章节": {"6": {"标题": title}}})
    assert R.point_to_point_requested(title + "；另须逐条响应技术规范书。")


def test_selected_reference_keeps_legacy_shared_harness_path_resolution(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "HARNESS_ROOT", tmp_path)
    profile = R.route_profile({"方案路由": "软件平台类"})
    for name in ("大纲范例", "写法样板", "通用块写法"):
        path = tmp_path / profile[name]
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix:
            path.write_text("写法参考", encoding="utf-8")
        else:
            path.mkdir(exist_ok=True)
    shared = tmp_path / "examples/认可稿"
    shared.mkdir(parents=True)
    (shared / "完整成品.md").write_text("认可写法参考", encoding="utf-8")
    project = tmp_path / "projects/test"
    project.mkdir(parents=True)
    cfg = {"方案路由": "软件平台类", "范式": "A", "参考成品目录": "examples/认可稿"}
    assert not R.verify_profile_assets(cfg, project_root=project)
