# -*- coding: utf-8 -*-
"""V3 冻结契约、轻量写作包及正文机械检查的端到端回归。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import build_packs  # noqa: E402
import check_bid_contract as checker  # noqa: E402
import freeze_bid  # noqa: E402


def test_native_point_table_and_placeholder_are_both_recognized(tmp_path):
    import build_point_to_point
    clauses = [{"条款编号": "二-2.2.1", "规范书原文": "2.2.1 支持资源数据采集。", "所属节": "二", "节标题": "技术要求"}]
    generated = build_point_to_point.build_markdown(clauses, {})
    records = checker.response_records(generated)
    assert len(records) == 1
    assert records[0].number == "二-2.2.1"
    assert not checker.has_response(records[0].answer)
    filled = generated.replace("〔待填写〕", "通过边缘网关采集并校验时间戳，异常数据进入复核队列。")
    assert checker.has_response(checker.response_records(filled)[0].answer)


def test_point_number_is_checked_independently_from_quote(tmp_path):
    root = _project(tmp_path)
    _mapping(root, point_to_point=True)
    (root / "草稿/25.md").write_text(
        "# 方案\n## 测试\n\n| 条款编号 | 规范书条款（原文） | 投标人理解 | 响应结论 |\n"
        "|---|---|---|---|\n| 2.2.1 | 2.2.1原文... | 完成技术要求。 | 满足（无偏差） |\n", encoding="utf-8")
    assert not any(f.level == "ERROR" for f in checker.check_project(root))
    source = (root / "草稿/25.md").read_text()
    (root / "草稿/25.md").write_text(source.replace("| 2.2.1 |", "| 2.1 |"), encoding="utf-8")
    assert any(f.code == "original_mismatch" for f in checker.check_project(root))


def test_numbered_measures_do_not_truncate_quotes_or_answers():
    source = ("**1. 2.2.1**\n**招标要求：**系统要求：\n1. 子要求一\n2. 子要求二\n"
              "**应答：**\n1. 校验输入\n2. 留存结果\n")
    record = checker.response_records(source)[0]
    assert record.number == "2.2.1"
    assert "2. 子要求二" in record.quote
    assert "2. 留存结果" in record.answer
    assert checker.own_text("**招标要求：**系统要求：\n1. 子要求一\n2. 子要求二\n**应答：**") == ""


def _project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / "config").mkdir(parents=True)
    (root / "草稿").mkdir()
    (root / "config/大纲.md").write_text("# 方案\n## 测试\n正文\n", encoding="utf-8")
    (root / "config/项目配置.json").write_text(
        json.dumps({"草稿目录": "草稿"}, ensure_ascii=False), encoding="utf-8")
    (root / "草稿/25.md").write_text(
        "# 方案\n## 测试\n\n初稿内容。\n", encoding="utf-8")
    return root


def _mapping(root: Path, *, point_to_point: bool = False):
    value = {
        "version": 1,
        "elements": [{
            "要素ID": "E1", "名称": "测试", "来源": "技术条款",
            "原文编号": "2.2.1", "原文摘句": "2.2.1原文...",
            "主响应位置": {"草稿": "25.md", "标题路径": ["方案", "测试"]},
            "证据位置": [], "应答类型": "机制应答",
        }],
    }
    if point_to_point:
        value["elements"][0]["点对点"] = True
    (root / "config/要素大纲对照.json").write_text(
        json.dumps(value, ensure_ascii=False), encoding="utf-8")
    (root / "config/事实基线.json").write_text(
        json.dumps({"version": 1, "facts": []}, ensure_ascii=False), encoding="utf-8")


def test_prepare_edit_freeze_is_idempotent_then_versioned(tmp_path):
    root = _project(tmp_path)

    assert freeze_bid.prepare(root)  # 空候选映射应提示 WARN，仍允许后续人工编辑
    _mapping(root)
    first = freeze_bid.freeze(root)
    second = freeze_bid.freeze(root)
    assert first["version"] == 1
    assert second["version"] == first["version"]
    assert freeze_bid.check(root) == []

    data = json.loads((root / "config/要素大纲对照.json").read_text(encoding="utf-8"))
    data["elements"][0]["原文摘句"] = "2.2.1更新后的原文..."
    (root / "config/要素大纲对照.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")
    changed = freeze_bid.freeze(root)
    assert changed["version"] == first["version"] + 1
    assert freeze_bid.check(root) == []

    (root / "config/事实基线.json").write_text("{}", encoding="utf-8")
    assert freeze_bid.check(root)


def test_freeze_rejects_missing_or_unmapped_elements(tmp_path):
    root = _project(tmp_path)
    (root / "config/要素大纲对照.json").write_text(
        json.dumps({"version": 1, "elements": [{"要素ID": "E1"}]}, ensure_ascii=False),
        encoding="utf-8")
    (root / "config/事实基线.json").write_text('{"facts": []}', encoding="utf-8")
    try:
        freeze_bid.freeze(root)
    except ValueError as exc:
        assert "主响应位置" in str(exc)
    else:
        raise AssertionError("未定位要素不应冻结")


def test_build_pack_keeps_original_and_only_truncates_reference(tmp_path):
    root = _project(tmp_path)
    _mapping(root)
    facts = {"version": 1, "facts": [{"事实ID": "F1", "主体": "容量",
             "值": "30", "单位": "MW", "适用块": ["E1"]}]}
    (root / "config/事实基线.json").write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")
    reference = "参考材料" * 1200
    records = build_packs.build(root, root / "packs", reference)
    content = Path(records[0]["path"]).read_text(encoding="utf-8")
    reference_section = content.split("## 写法参考（非本项目事实）", 1)[1]
    assert reference_section.endswith(reference[:3000] + "\n")
    assert reference_section.count("参考材料") == 750
    assert "2.2.1原文..." in content
    assert "F1 容量" in content
    assert "不做逐块要素审/对标审" in content


def test_table_checker_handles_escaped_pipes_and_code_fences(tmp_path):
    text = (
        "| 字段 | 说明 |\n|---|---|\n| A\\|B | 正常 |\n\n"
        "```md\n| fake | table |\n| bad | row |\n```\n"
    )
    assert checker.table_findings(text) == []
    bad = "| 字段 | 说明 |\n|---|---|\n| A | B | C |\n"
    findings = checker.table_findings(bad)
    assert any(f.code == "table_columns" for f in findings)


def test_original_quote_does_not_count_as_answer_and_missing_asset_is_error(tmp_path):
    root = _project(tmp_path)
    _mapping(root, point_to_point=True)
    (root / "草稿/25.md").write_text(
        "# 方案\n## 测试\n\n招标要求：2.2.1原文...\n应答：满足（无偏差）\n"
        "[IMAGE_ASSET: 素材库/AI生图/missing.png | 图]\n", encoding="utf-8")
    findings = checker.check_project(root)
    codes = {f.code for f in findings}
    assert "response_empty" in codes
    assert "p2p_placeholder" in codes
    assert "image_missing" in codes


def test_mechanical_checker_does_not_infer_attachments_or_semantic_formula(tmp_path):
    root = _project(tmp_path)
    _mapping(root)
    (root / "config/事实基线.json").write_text(json.dumps({"facts": [{
        "事实ID": "F1", "主体": "容量", "值": "30", "单位": "MW"
    }]}, ensure_ascii=False), encoding="utf-8")
    (root / "草稿/25.md").write_text(
        "# 方案\n## 测试\n\n响应采用公式，计算结果为999 MW。\n",
        encoding="utf-8")
    findings = checker.check_project(root)
    assert not any(f.code in {"attachment_missing", "semantic_formula", "formula_wrong"}
                   for f in findings)
    assert all(f.level == "WARN" for f in findings)


def test_missing_mapping_is_warning_gate_only(tmp_path):
    root = _project(tmp_path)
    findings = checker.check_project(root)
    assert any(f.code == "mapping_unchecked" and f.level == "WARN" for f in findings)
    assert not any(f.level == "ERROR" for f in findings)



def test_bid_contract_uses_coverage_normalizer():
    import bid_contract
    import check_outline_coverage
    for t in ("25.5.2 虚拟电厂运营商（资源聚合）模块", "第三章 总体技术方案（5分）", "项目实施沟通协调；变更管理"):
        assert bid_contract.normalize(t) == check_outline_coverage._norm(bid_contract.title_text(t)).lower()


def test_skeleton_clause_ids_not_required_in_p2p_text():
    # 骨架内部 ID（节号-条号）招标原文没有，点对点摘原文即可；真实编号仍须一致。
    assert checker._number_ok("二-2.1-3", "2.1")
    assert checker._number_ok("二-2.1-3", "")
    assert checker._number_ok("3.4.1", "3.4.1")
    assert not checker._number_ok("3.4.1", "3.4.2")


def test_find_section_strips_chapter_root_absent_from_draft(tmp_path):
    import bid_contract
    (tmp_path / "config").mkdir()
    (tmp_path / "草稿").mkdir()
    (tmp_path / "config/项目配置.json").write_text(json.dumps(
        {"章节": {"25": {"标题": "项目建议书", "draft": "25_项目建议书.md"},
                  "26": {"标题": "其他资料", "draft": "26_其他资料.md"}}}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "草稿/25_项目建议书.md").write_text("## 系统功能\n\n### 资源调度\n\n正文。\n", encoding="utf-8")
    (tmp_path / "草稿/26_其他资料.md").write_text("## 点对点应答\n\n正文。\n", encoding="utf-8")
    with_name = {"主响应位置": {"草稿": "25_项目建议书.md", "标题路径": ["项目建议书", "系统功能", "资源调度"]}}
    no_name = {"主响应位置": {"标题路径": ["其他资料", "点对点应答"]}}
    wrong_root = {"主响应位置": {"标题路径": ["别的章", "点对点应答"]}}
    assert bid_contract.find_section(tmp_path, with_name)[1].title == "资源调度"
    assert bid_contract.find_section(tmp_path, no_name)[0].name == "26_其他资料.md"
    assert bid_contract.find_section(tmp_path, wrong_root) == (None, None)
