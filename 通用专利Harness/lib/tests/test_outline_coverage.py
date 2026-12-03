import sys
import pathlib

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import outline  # noqa: E402
import check_outline_coverage as coc  # noqa: E402
from conftest import make_cfg, make_outline  # noqa: E402


def test_parse_collects_seven_chapters():
    o = outline.parse(make_outline(make_cfg()))
    assert sorted(o["章"]) == [1, 2, 3, 4, 5, 6, 7]


def test_parse_collects_anchors_per_chapter():
    o = outline.parse(make_outline(make_cfg()))
    assert o["锚"]["P1"]["章"] == {4, 5, 6, 7}
    assert o["锚"]["D1"]["章"] == {3}
    assert o["锚"]["P1"]["子点"] == {"P1-1", "P1-2", "P1-3"}


def test_parse_collects_figures_and_tables():
    """生成器对齐范例比例：3 支柱 → 11 图 16 表（范例实测同值）。"""
    o = outline.parse(make_outline(make_cfg()))
    assert len(o["图"]) == 11, f"图数 {len(o['图'])}，范例 3 支柱是 11 张"
    assert len(o["表"]) == 16, f"表数 {len(o['表'])}，范例 3 支柱是 16 张"


def test_parse_records_pillar_order_per_chapter():
    o = outline.parse(make_outline(make_cfg()))
    assert o["章内支柱序"][5] == ["P1", "P2", "P3"]
    assert o["章内支柱序"][6] == ["P1", "P2", "P3"]


def test_coverage_passes_on_well_formed_outline():
    cfg = make_cfg()
    assert coc.check(cfg, outline.parse(make_outline(cfg))) == []


def test_coverage_reports_missing_chapter():
    cfg = make_cfg()
    md = make_outline(cfg).split("## 6.实施例")[0]
    errs = coc.check(cfg, outline.parse(md))
    assert any("第 6 章" in e for e in errs)
    assert any("第 7 章" in e for e in errs)


def test_coverage_reports_pillar_without_section_in_ch5():
    cfg = make_cfg()
    errs = coc.check(cfg, outline.parse(make_outline(cfg, break_ch=5)))
    assert any("5" in e and "P1" in e for e in errs)


def test_coverage_reports_insufficient_figures():
    cfg = make_cfg()
    md = make_outline(cfg)
    md = md.replace("- [FIGURE: 技术路线图]\n", "")
    for pid, name, _ in [("P1", "空调负荷热-电耦合可调能力建模方法", None),
                         ("P2", "基于扰动约束的调控目标优化分解方法", None),
                         ("P3", "基于执行偏差补偿的全链路闭环控制方法", None)]:
        md = md.replace(f"- [FIGURE: {name}流程图]\n", "")
    md = md.replace("- [FIGURE: 日前邀约响应调控全链路示意图]\n", "")
    errs = coc.check(cfg, outline.parse(md))
    assert any("图" in e and "落位" in e for e in errs)


def test_coverage_reports_empty_section():
    cfg = make_cfg()
    name = cfg["支柱"][0]["名称"]
    md = make_outline(cfg).replace(
        f"### 6.1 {name}实施 [P1]\n"
        "- 正文：本次参与响应的资源接入与执行情况\n"
        f"- [FIGURE: {name}实施结果界面图]\n"
        f"- [TABLE: {name}实施数据表]",
        f"### 6.1 {name}实施 [P1]",
    )
    errs = coc.check(cfg, outline.parse(md))
    assert any("空条目" in e or "空节" in e for e in errs)


def test_coverage_accepts_single_pillar_mini_sample():
    """冒烟小样本：1 支柱 × 2 小点、3 图 4 表，也必须能过覆盖闸。"""
    cfg = make_cfg(n_pillars=1, n_sub=2)
    assert coc.check(cfg, outline.parse(make_outline(cfg))) == []


# ---- 大纲兑现（草稿里的图张数不得少于大纲排的图位）----
# 回归基线是真实翻车：第 6 章正文写完直接进装配，一张图没插。
# `--stage visual` 逐文件跑时没有图就无图可查、空过；跨稿骨架闸只看已有图名；
# 装配对账只对草稿与 docx。三道闸没有一道会说「你少了三张」——同款连漏两次。

@pytest.fixture(autouse=True)
def _isolate_data_root(tmp_path_factory, monkeypatch):
    """本模块的判据会去读 DATA_ROOT 下的草稿。不隔离就会读到当前活动项目，
    单元测试的结果随手头在写哪份交底书而变——默认指到一个空目录。"""
    monkeypatch.setattr(coc.load_config, "DATA_ROOT",
                        tmp_path_factory.mktemp("empty_project"))


def _project(tmp_path, o, ch6_figs: int):
    """造一个带草稿的项目目录：第 5 章按大纲排满，第 6 章插 ch6_figs 张图。"""
    d = tmp_path / "草稿"
    d.mkdir(parents=True)
    (d / "05_技术方案.md").write_text(
        "## 5.技术方案\n" + "[IMAGE: 提示词 | 甲图]\n" * len(o["图按章"].get(5, [])),
        encoding="utf-8")
    (d / "06_实施例.md").write_text(
        "## 6.实施例\n" + "[IMAGE: 提示词 | 乙图]\n" * ch6_figs, encoding="utf-8")
    return tmp_path


def test_draft_short_of_outline_figures_is_caught(tmp_path, monkeypatch):
    cfg = make_cfg()
    o = outline.parse(make_outline(cfg))
    want6 = len(o["图按章"].get(6, []))
    assert want6 > 0, "生成器的大纲第 6 章应当排了图位，否则本测试无意义"
    monkeypatch.setattr(coc.load_config, "DATA_ROOT", _project(tmp_path, o, 0))
    errs = coc.check(cfg, o)
    assert any("第 6 章大纲排了" in e and "只有 0 个" in e for e in errs)


def test_draft_meeting_outline_figures_passes(tmp_path, monkeypatch):
    cfg = make_cfg()
    o = outline.parse(make_outline(cfg))
    want6 = len(o["图按章"].get(6, []))
    monkeypatch.setattr(coc.load_config, "DATA_ROOT", _project(tmp_path, o, want6))
    assert [e for e in coc.check(cfg, o) if "大纲排了" in e] == []


def test_more_figures_than_outline_is_allowed(tmp_path, monkeypatch):
    """正文多配几张不是错——本判据只拦少，不拦多。"""
    cfg = make_cfg()
    o = outline.parse(make_outline(cfg))
    want6 = len(o["图按章"].get(6, []))
    monkeypatch.setattr(coc.load_config, "DATA_ROOT", _project(tmp_path, o, want6 + 2))
    assert [e for e in coc.check(cfg, o) if "大纲排了" in e] == []


def test_no_draft_yet_skips_the_check(tmp_path, monkeypatch):
    """大纲阶段草稿还没写，本判据必须静默跳过而不是把整份大纲判红。"""
    cfg = make_cfg()
    monkeypatch.setattr(coc.load_config, "DATA_ROOT", tmp_path)
    assert coc.check(cfg, outline.parse(make_outline(cfg))) == []


_OUTLINE_TXT = "## 5.技术方案\n### 5.1 甲方法 [P1]\n#### （1）旧的小点名 [P1-1]\n## 6.实施例\n### 6.1 甲的实施 [P1]\n"


def _drafts(tmp_path, ch5, ch6):
    d = tmp_path / "草稿"
    d.mkdir()
    (d / "05_技术方案.md").write_text(ch5, encoding="utf-8")
    (d / "06_实施例.md").write_text(ch6, encoding="utf-8")
    return tmp_path


def test_title_drift_between_outline_and_draft_is_caught(tmp_path):
    root = _drafts(tmp_path, "## 5.技术方案\n### 5.1 甲方法 [P1]\n#### （1）新的小点名 [P1-1]\n",
                   "## 6.实施例\n### 6.1 甲的实施 [P1]\n")
    errs = coc._check_title_drift(_OUTLINE_TXT, root)
    assert len(errs) == 1 and "P1-1" in errs[0] and "新的小点名" in errs[0]


def test_same_anchor_in_ch5_and_ch6_compared_per_chapter(tmp_path):
    root = _drafts(tmp_path, "### 5.1 甲方法 [P1]\n#### （1）旧的小点名 [P1-1]\n",
                   "### 6.1 甲的实施 [P1]\n")
    assert coc._check_title_drift(_OUTLINE_TXT, root) == []
