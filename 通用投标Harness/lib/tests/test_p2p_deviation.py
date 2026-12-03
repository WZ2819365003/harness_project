import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_point_to_point as B
import pytest

SRC = """### 采购服务内容及要求

**1. 2.1.1**

**招标要求：**2.1.1 分布式资源接入管理

**应答：**理解并满足。分项落实。

**2. 2.1.1（1）**

**招标要求：**提供统一的设备注册与认证机制，支持设备信息采集。

**应答：**理解并满足。一机一证。

**招标要求：**提供统一的设备注册与认证机制，支持设备信息采集。

**应答：**理解并满足。一机一证。

**建设定位**

**招标要求：**本项目旨在构建平台，实现聚合。

**应答：**理解并满足。三模块协同。
"""


def test_restyle_groups_titles_and_dedup():
    out = B.restyle_narrative(SRC)
    assert "#### 分布式资源接入管理" in out
    assert "分项落实" not in out
    assert "**提供统一的设备注册与认证机制**" in out
    assert out.count("一机一证") == 1
    assert "**建设定位**" in out and "三模块协同" in out
    assert "**1. " not in out and "**2. " not in out


def test_short_title_rules():
    assert B.short_title("2.1 虚拟电厂运营商（资源聚合）模块构建虚拟电厂资源聚合管理平台") == "虚拟电厂运营商模块"
    assert B.short_title("基于历史数据和实时数据，建立负荷预测模型，支持短期预测") == "建立负荷预测模型"
    assert len(B.short_title("核心开发团队成员须具备3年以上Java开发经验并熟悉微服务架构")) <= B.TITLE_MAX
    assert B.is_heading_only("2.1.1 分布式资源接入管理")
    assert not B.is_heading_only("提供统一的设备注册与认证机制，支持采集。")


def test_deviation_slash_form():
    md = "项目名称：X\n\n| 序号 | 条目号 | 条款 | 响应文件偏离情况 | 说明 |\n| --- | --- | --- | --- | --- |\n| 1 | 第五章 | 全部 | 无偏离 | 见26.1 |\n\n日期：\n"
    out = B.slash_deviation_table(md, 3)
    assert "| 1 | / | / | 无偏离 | / |" in out and "| 3 | / | / | 无偏离 | / |" in out
    assert "见26.1" not in out and "项目名称：X" in out and "日期：" in out


def test_commitment_title_not_boxed_heading_and_fig_skip():
    assert B.short_title("★供应商须提供供应商网络及信息安全承诺书★，承诺内容详见第六章").endswith("要求")
    import check_figure_coverage as F
    lines = ["## 点对点应答", "#### 资源调度与控制", "x", "## 国产化适配说明", "#### 部署", "y"]
    assert F.drop_point_to_point(lines) == ["## 国产化适配说明", "#### 部署", "y"]


def test_title_no_midword_and_label_strip():
    assert B.short_title("验收要求项目验收分为功能验收和最终验收两个阶段，须逐项") .startswith("项目验收")
    t = B.short_title("全部功能模块均已开发完成并通过功能验收，测试报告齐全")
    assert t == "全部功能模块均已开发完成"
    assert B.short_title("服务考核标准考核结果应用，按季度") == "考核结果应用"


def test_title_drops_dangling_tail():
    assert B.short_title("测试类型须包括但不限于：单元测试、集成测试") == "测试类型"
    assert B.short_title("本次询比的报价方式为：总价包干") == "本次询比的报价方式"


def test_detection_does_not_treat_a_generic_other_documents_anchor_as_a_request(tmp_path, monkeypatch):
    import json
    (tmp_path / "config").mkdir()
    (tmp_path / "config/模板解析.json").write_text(json.dumps({"章节": [
        {"标题": "技术规范书规定的其他应提交的文件", "节编号": "2.8"}
    ]}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(B, "ROOT", tmp_path)
    monkeypatch.setattr(B, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(B, "P2P_CFG", tmp_path / "config/点对点应答配置.json")
    monkeypatch.setattr(B, "MANIFEST", tmp_path / "inputs/归档清单.json")
    need, reasons = B.detect_need()
    assert not need, reasons


def test_detection_reads_full_pdf_and_respects_explicit_request(tmp_path, monkeypatch):
    import shutil
    import subprocess
    from unittest.mock import Mock
    (tmp_path / "inputs/招标文件").mkdir(parents=True)
    source = tmp_path / "inputs/招标文件/招标.pdf"
    source.write_bytes(b"%PDF-placeholder-for-reader-seam")
    monkeypatch.setattr(B, "ROOT", tmp_path)
    monkeypatch.setattr(B, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(B, "P2P_CFG", tmp_path / "config/点对点应答配置.json")
    monkeypatch.setattr(B, "MANIFEST", tmp_path / "inputs/归档清单.json")
    monkeypatch.setattr(shutil, "which", lambda name: "/bin/pdftotext")
    reader = Mock(return_value=subprocess.CompletedProcess([], 0, "前文\n须逐条响应技术规范书全部条款。".encode(), b""))
    monkeypatch.setattr(subprocess, "run", reader)
    need, reasons = B.detect_need()
    assert need, reasons
    args = reader.call_args.args[0]
    assert str(source) in args
    assert "-l" not in args  # 要求可能在第8页之后，不能用归档抽样来判定。


def test_unreadable_source_is_not_reported_as_no_requirement(tmp_path, monkeypatch):
    (tmp_path / "inputs/招标文件").mkdir(parents=True)
    source = tmp_path / "inputs/招标文件/扫描.pdf"
    source.write_bytes(b"%PDF")
    monkeypatch.setattr(B, "content_snippet", lambda *args, **kwargs: "")
    with pytest.raises(ValueError, match="无法读取"):
        B.detect_need(project_root=tmp_path)


def test_model_read_decision_with_source_basis_can_route_a_scanned_pdf(tmp_path, monkeypatch):
    import json
    (tmp_path / "config").mkdir()
    (tmp_path / "config/项目配置.json").write_text(json.dumps({"点对点应答": {
        "启用": False, "依据": "已直接阅读原PDF投标文件格式，无独立逐条应答要求"
    }}, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "inputs/招标文件").mkdir(parents=True)
    (tmp_path / "inputs/招标文件/扫描.pdf").write_bytes(b"%PDF")
    monkeypatch.setattr(B, "content_snippet", lambda *args, **kwargs: "")
    need, reasons = B.detect_need(project_root=tmp_path)
    assert not need
    assert any("原PDF" in reason for reason in reasons)


def test_partial_pdf_reader_failure_does_not_mean_no_request(tmp_path, monkeypatch):
    import shutil
    import subprocess
    from unittest.mock import Mock
    (tmp_path / "inputs/招标文件").mkdir(parents=True)
    source = tmp_path / "inputs/招标文件/损坏后页.pdf"
    source.write_bytes(b"%PDF")
    monkeypatch.setattr(shutil, "which", lambda name: "/bin/pdftotext")
    reader = Mock(return_value=subprocess.CompletedProcess([], 1, b"first readable page", b"failed remaining pages"))
    monkeypatch.setattr(subprocess, "run", reader)
    with pytest.raises(ValueError, match="无法读取"):
        B.detect_need(project_root=tmp_path)
