import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import outline  # noqa: E402
import check_pillar_alignment as cpa  # noqa: E402
from conftest import make_cfg, make_outline  # noqa: E402


def test_passes_on_well_formed_outline():
    cfg = make_cfg()
    assert cpa.check(cfg, outline.parse(make_outline(cfg))) == []


def test_reports_orphan_pillar_missing_in_ch7():
    """支柱在第 7 章没有效果条目 —— 孤点，必须拦。"""
    cfg = make_cfg()
    errs = cpa.check(cfg, outline.parse(make_outline(cfg, break_ch=7)))
    assert any("P1" in e and "7" in e for e in errs)
    assert len([e for e in errs if "未落点" in e or "无落点" in e]) >= 3


def test_reports_orphan_defect_missing_in_ch3():
    cfg = make_cfg()
    errs = cpa.check(cfg, outline.parse(make_outline(cfg, break_ch=3)))
    assert any("D1" in e for e in errs)


def test_reports_pillar_order_mismatch_between_ch5_and_ch6():
    """5.1 讲 P1 而 6.1 写成 P2 —— 串位，必须拦。"""
    cfg = make_cfg()
    errs = cpa.check(cfg, outline.parse(make_outline(cfg, swap_ch6=True)))
    assert any("串位" in e or "顺序" in e for e in errs)


def test_reports_missing_subpoint():
    cfg = make_cfg()
    errs = cpa.check(cfg, outline.parse(make_outline(cfg, drop_subpoint=True)))
    assert any("P1-3" in e for e in errs)


def test_does_not_false_positive_on_many_to_many():
    """一个 6.n 节同时支撑两个支柱是合法的，不许误报。"""
    cfg = make_cfg()
    errs = cpa.check(cfg, outline.parse(make_outline(cfg, multi_anchor_ch6=True)))
    assert errs == [], f"多对多被误报: {errs}"


def test_reports_unknown_anchor_not_in_config():
    cfg = make_cfg()
    md = make_outline(cfg).replace("[P3]", "[P9]")
    errs = cpa.check(cfg, outline.parse(md))
    assert any("P9" in e for e in errs)


def test_defect_claimed_by_multiple_pillars_is_legal():
    """4 条缺陷对 3 个支柱（实例的真实形态）不报错。"""
    cfg = make_cfg()
    assert len(cfg["现有技术缺陷"]) == 4 and len(cfg["支柱"]) == 3
    assert cpa.check(cfg, outline.parse(make_outline(cfg))) == []


def test_anchor_in_plain_prose_is_not_a_landing_point():
    """codex 复现的绕过：锚随便撒在正文句子里，章节全删也能过闸。"""
    cfg = make_cfg(n_pillars=1, n_sub=2)
    bad = """## 1.发明名称
一种X方法
## 2.所属技术领域
本发明涉及Y领域。
## 3.背景技术
现有技术不行。 [D1] [D4]
## 4.发明目的
目标若干。 [P1]
## 5.技术方案
随便一句话 [P1] 还有 [P1-1] 和 [P1-2]。
## 6.实施例
随便一句 [P1]。
## 7.发明效果
随便一句 [P1]。
"""
    errs = cpa.check(cfg, outline.parse(bad))
    assert errs, "锚撒在正文里也算落点——这正是审计抓到的漏洞"
    assert any("不算落点" in e for e in errs)


def test_chapter7_chinese_ordinal_counts_as_item():
    """第 7 章「一是…」是范例的固定句式（自然段非列表项），必须算落点。"""
    cfg = make_cfg(n_pillars=1, n_sub=2)
    o = outline.parse("## 7.发明效果\n一是实现了某项能力。 [P1] 相比传统做法明显改善。\n")
    assert 7 in o["锚"]["P1"]["落点章"]
