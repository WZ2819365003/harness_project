"""验收闸测试。

与终审门禁的分工：终审只回答"有没有硬伤"（二值放行），验收回答"能不能交给
代理师"——出逐项报告、每条未通过都带整改建议、并形成改完重跑的闭环。
"""
import json
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import acceptance_check as acc  # noqa: E402
from conftest import make_cfg  # noqa: E402

CFG = make_cfg(n_pillars=3)


def _mech(passed_names, failed_names):
    out = []
    for n in passed_names:
        out.append({"名称": n, "通过": True, "阻断": True, "整改方向": "x",
                    "输出": [], "摘要": "✅"})
    for n in failed_names:
        out.append({"名称": n, "通过": False, "阻断": True, "整改方向": f"修{n}",
                    "输出": [f"- {n} 报错明细一", f"- {n} 报错明细二"], "摘要": "❌"})
    return out


def _comp(ratio=1.0):
    return {k: {"本稿": v * ratio, "范例": v, "达成度": ratio}
            for k, v in acc.EXEMPLAR.items() if k != "页"}


def test_all_green_yields_pass():
    """机械项全绿、判断项一项没核 → 放行，但标题只能替机械项说话。"""
    report, passed = acc.render_report(CFG, _mech(["项目配置", "终审门禁"], []), _comp())
    assert passed
    # 判断项未核时不许打无条件的「✅ 通过」——那正是本报告反对的虚假安全感
    assert "✅ 机械项通过" in report and "判断项待核" in report
    assert "7 项未复核" in report
    assert "**验收结论：✅ 通过**" not in report


def test_all_green_and_all_judged_yields_unconditional_pass():
    """判断项 7 项都有独立复核通过记录，才配打无条件的「✅ 通过」。"""
    judg = {n: {"状态": "通过", "问题": []} for n, _ in acc.JUDGMENT}
    report, passed = acc.render_report(CFG, _mech(["项目配置"], []), _comp(), judg)
    assert passed and "**验收结论：✅ 通过**" in report


def test_judgment_need_fix_is_reported_but_not_blocking():
    """判断项需整改交发明人裁量：不阻断验收，但问题必须落进报告。"""
    judg = {n: {"状态": "通过", "问题": []} for n, _ in acc.JUDGMENT}
    judg["实施例可信"] = {"状态": "需整改", "问题": ["06_实施例.md:2 —— 结论与表内数值相反"]}
    report, passed = acc.render_report(CFG, _mech(["项目配置"], []), _comp(), judg)
    assert passed
    assert "1 项需整改" in report and "结论与表内数值相反" in report


def test_any_blocking_failure_yields_fail():
    report, passed = acc.render_report(CFG, _mech(["项目配置"], ["数值复算闸"]), _comp())
    assert not passed
    assert "❌ 不通过" in report


def test_failed_item_carries_fix_direction():
    """每条未通过都必须带整改建议——这是验收与门禁的关键差别。"""
    report, _ = acc.render_report(CFG, _mech([], ["支柱贯通闸"]), _comp())
    assert "修支柱贯通闸" in report


def test_failed_item_lists_detail_lines():
    report, _ = acc.render_report(CFG, _mech([], ["写后闸·成稿"]), _comp())
    assert "未通过明细" in report
    assert "报错明细一" in report


def test_composition_thinness_is_reported_but_not_blocking():
    """构成偏薄要提示，但不阻断验收——密度是建议不是硬伤。"""
    report, passed = acc.render_report(CFG, _mech(["项目配置"], []), _comp(ratio=0.3))
    assert passed, "构成偏薄不应阻断验收"
    assert "明显偏薄" in report


def test_judgment_checklist_is_always_emitted():
    """机械项全绿也要输出判断项清单——脚本判不了的必须交人核。"""
    report, _ = acc.render_report(CFG, _mech(["项目配置"], []), _comp())
    for k in ("技术方案可复现", "区别实质性", "过度主张", "客体适格"):
        assert k in report, f"判断项清单缺 {k}"
    # 没有复核记录时如实显示「未复核」，不再是谁都不会去勾的空格子
    assert "☐ 未复核" in report
    assert "check_judgment_review.py --run" in report


def test_report_contains_closed_loop_instructions():
    report, _ = acc.render_report(CFG, _mech([], ["终审门禁"]), _comp())
    assert "整改闭环" in report
    assert "改完重跑" in report


def test_mechanical_list_covers_every_gate():
    """验收必须把全部闸门都跑一遍，漏一道就等于没验。"""
    names = {m[0] for m in acc.MECHANICAL}
    for must in ("项目配置", "结构覆盖闸", "支柱贯通闸", "授权风险闸",
                 "写后闸·成稿", "数值复算闸", "装配对账", "终审门禁"):
        assert must in names, f"验收漏了 {must}"
