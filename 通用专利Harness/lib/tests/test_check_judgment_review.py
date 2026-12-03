"""判断项独立复核闸的机械校验部分（**不触发任何 codex 调用**）。

闸的价值在于两条：**没有有效记录就不许出件**、**稿子一改旧记录立即失效**——
验收报告第三节那 7 个 `☐` 空格子谁都不会去勾，等于判断项从来没被核过。
全部用例把 codex 调用 mock 掉；真调用要花钱又慢，测试里不许发生。
"""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import acceptance_check as acc  # noqa: E402
from conftest import make_cfg  # noqa: E402

CFG = make_cfg(n_pillars=3)

# 七章最小成稿：内容不重要，闸只做机械校验；重要的是「改一个字摘要就变」。
CHAPTERS = {
    "01_发明名称.md": "## 1.发明名称\n一种全链路协同感知的空调虚拟电厂调节方法。\n",
    "02_技术领域.md": "## 2.所属技术领域\n本发明涉及虚拟电厂技术领域。\n",
    "03_背景技术.md": "## 3.背景技术\n现有技术存在缺陷。\n",
    "04_发明目的.md": "## 4.发明目的\n本发明的目的是提供一种方法。\n",
    "05_技术方案.md": "## 5.技术方案\n可调系数取值范围为 0.95~1.05。\n",
    "06_实施例.md": "## 6.实施例\n本次实测可调系数为 1.0175。\n",
    "07_发明效果.md": "## 7.发明效果\n响应偏差降低 12%。\n",
}


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    """建一个最小项目：七章草稿 + config 目录。"""
    p = tmp_path / "proj"
    (p / "草稿").mkdir(parents=True)
    (p / "config").mkdir(parents=True)
    for name, body in CHAPTERS.items():
        (p / "草稿" / name).write_text(body, encoding="utf-8")
    monkeypatch.setenv("PATENT_PROJECT", str(p))
    for m in ("_paths", "check_judgment_review"):
        sys.modules.pop(m, None)
    mod = importlib.import_module("check_judgment_review")
    yield p, mod
    # 别把钉在 tmp 项目上的模块留在 sys.modules 里污染后续用例
    for m in ("_paths", "check_judgment_review"):
        sys.modules.pop(m, None)


def _write_record(p: Path, mod, *, digest=None, concl="通过", issues=None,
                  names=None, extra=None):
    digest = mod.draft_digest() if digest is None else digest
    names = [n for n, _ in acc.JUDGMENT] if names is None else names
    book = {}
    for n in names:
        one = {"结论": concl, "稿件摘要": digest}
        if issues:
            one["问题"] = issues
        if extra:
            one.update(extra)
        book[n] = one
    (p / "config" / "判断项复核.json").write_text(
        json.dumps({"复核": book}, ensure_ascii=False), encoding="utf-8")


# ── 机械校验 ────────────────────────────────────────────────────────────

def test_missing_record_blocks(proj, capsys):
    """没有复核记录 → 阻断。「核过了」不落盘就等于没核过。"""
    p, mod = proj
    assert mod.main([]) == 1
    out = capsys.readouterr().out
    assert "无复核记录" in out
    assert "技术方案可复现" in out


def test_valid_record_passes(proj, capsys):
    p, mod = proj
    _write_record(p, mod)
    assert mod.main([]) == 0
    assert "判断项复核闸通过" in capsys.readouterr().out


def test_partial_record_blocks(proj, capsys):
    """只核了一部分不算核过——7 项缺一项就阻断。"""
    p, mod = proj
    _write_record(p, mod, names=["实施例可信"])
    assert mod.main([]) == 1
    out = capsys.readouterr().out
    assert "客体适格" in out and "6/7" in out


def test_draft_change_invalidates_record(proj, capsys):
    """稿子一改旧记录必须失效——否则「改了稿但记录还在」就是一条绕过路径。

    判断项核的是跨章对照（第 7 章的数字能不能在第 6 章找到），
    改哪一章都可能让别章的结论不再成立，故摘要绑全部七章。
    """
    p, mod = proj
    _write_record(p, mod)
    assert mod.main([]) == 0
    d = p / "草稿" / "06_实施例.md"
    d.write_text(d.read_text(encoding="utf-8").replace("1.0175", "1.2500"), encoding="utf-8")
    capsys.readouterr()
    assert mod.main([]) == 1
    assert "稿件已改动" in capsys.readouterr().out


def test_need_fix_blocks_and_prints_the_issues(proj, capsys):
    """判了需整改就阻断，并把每条问题原样打出来——只说「需整改」等于没说。"""
    p, mod = proj
    _write_record(p, mod, names=["实施例可信"], concl="需整改",
                  issues=["06_实施例.md:2 —— 表内偏差不足 0.2%，正文却写「差异最大」",
                          "07_发明效果.md:2 —— 12% 在第 6 章找不到来源"])
    assert mod.main([]) == 1
    out = capsys.readouterr().out
    assert "差异最大" in out and "找不到来源" in out


def test_review_failure_is_surfaced_not_swallowed(proj, capsys):
    p, mod = proj
    _write_record(p, mod, names=["术语一致"], concl="复核失败",
                  extra={"原因": "codex 调用失败（退出码 1）"})
    assert mod.main([]) == 1
    assert "codex 调用失败" in capsys.readouterr().out


def test_no_drafts_is_a_failure(proj, capsys):
    """没有草稿时判断项无从核起，不能静默放行。"""
    p, mod = proj
    for f in (p / "草稿").glob("*.md"):
        f.unlink()
    assert mod.main([]) == 1
    assert "找不到草稿" in capsys.readouterr().out


def test_json_output_lists_the_bad_items(proj, capsys):
    p, mod = proj
    _write_record(p, mod, names=["图文一致"], concl="需整改", issues=["05_技术方案.md:2 —— x"])
    assert mod.main(["--json"]) == 1
    got = json.loads(capsys.readouterr().out)
    assert got["判断项数"] == 7
    assert {b["判断项"] for b in got["不通过"]} >= {"图文一致", "客体适格"}


# ── 单一真源与检查指引 ──────────────────────────────────────────────────

def test_judgment_list_comes_from_acceptance_check(proj):
    """清单只有一份真源：本闸直接用 acceptance_check.JUDGMENT 出题。"""
    _, mod = proj
    assert mod.acc.JUDGMENT is acc.JUDGMENT
    src = Path(mod.__file__).read_text(encoding="utf-8")
    assert "JUDGMENT = [" not in src, "本闸不许另存一份判断项清单（第二真源）"


def test_every_judgment_item_has_its_own_guidance(proj):
    """每项都要有具体指引——没指引的项，复核方只会通读一遍说「没什么问题」。"""
    _, mod = proj
    assert set(mod.GUIDANCE) == {n for n, _ in acc.JUDGMENT}


def test_example_guidance_names_the_real_defects(proj):
    """实施例可信的指引必须点名三类真实漏网缺陷，否则等于没写。"""
    _, mod = proj
    g = mod.GUIDANCE["实施例可信"]
    assert "0.2%" in g                    # 结论句与表内数值方向相反
    assert "第 7 章" in g and "第 6 章" in g  # 效果数字要有实施例来源
    assert "取值范围" in g                 # 实施例取值越界
    assert "自相矛盾" in g                 # 句内数值与判断词相反


def test_body_carries_filename_and_line_numbers(proj):
    """复核方要能点到位置，全文必须带「文件名:行号:」前缀。"""
    _, mod = proj
    body = mod.build_body()
    assert "06_实施例.md:2: 本次实测可调系数为 1.0175。" in body
    for n in CHAPTERS:
        assert n in body


def test_body_is_capped_per_chapter(proj):
    """总长超限时按章等分截断兜底，不能让某一章吃光额度。"""
    p, mod = proj
    (p / "草稿" / "05_技术方案.md").write_text("## 5\n" + "甲" * 50000, encoding="utf-8")
    body = mod.build_body(cap=21000)
    assert "本章过长" in body
    assert "07_发明效果.md" in body        # 后面的章照样在


# ── codex 调用与答案解析（全部 mock） ───────────────────────────────────

def _fake(mod, monkeypatch, out, rc=0, err="", seen=None):
    box = {} if seen is None else seen   # 空 dict 是假值，不能写成 `seen or {}`

    class R:
        stdout, stderr, returncode = out, err, rc
    monkeypatch.setattr(mod.cfr, "_codex_cmd", lambda: ["codex"])
    monkeypatch.setattr(mod.subprocess, "run",
                        lambda cmd, **k: (box.setdefault("cmd", cmd), R())[1])


def test_pass_verdict_is_parsed(proj, monkeypatch):
    _, mod = proj
    _fake(mod, monkeypatch, "结论: 通过\n")
    got = mod.review_one("术语一致", "核什么", "正文")
    assert got == {"结论": "通过", "问题": []}


def test_issues_are_collected_and_capped(proj, monkeypatch):
    _, mod = proj
    body = "结论: 需整改\n" + "\n".join("问题%d: 06_实施例.md:%d —— 第%d条" % (i, i, i)
                                        for i in range(1, 12))
    _fake(mod, monkeypatch, body)
    got = mod.review_one("实施例可信", "核什么", "正文")
    assert got["结论"] == "需整改" and len(got["问题"]) == 8


def test_contradictory_verdict_is_tightened(proj, monkeypatch):
    """答了「通过」却列了问题——自相矛盾一律从严，按需整改处理。"""
    _, mod = proj
    _fake(mod, monkeypatch, "结论: 通过\n问题1: 06_实施例.md:2 —— 与表内数值相反\n")
    assert mod.review_one("实施例可信", "核什么", "正文")["结论"] == "需整改"


def test_prefix_lookalike_answers_are_not_accepted(proj, monkeypatch):
    """「通过不了」不是「通过」——放行结论不能建立在前缀巧合上。"""
    _, mod = proj
    _fake(mod, monkeypatch, "结论: 通过不了，有三处对不上\n")
    assert mod.review_one("术语一致", "核什么", "正文")["结论"] == "复核失败"


def test_conflicting_verdicts_are_a_failure(proj, monkeypatch):
    _, mod = proj
    _fake(mod, monkeypatch, "结论: 通过\n…\n结论: 需整改\n")
    got = mod.review_one("术语一致", "核什么", "正文")
    assert got["结论"] == "复核失败" and "矛盾" in got["原因"]


def test_missing_verdict_line_is_a_failure(proj, monkeypatch):
    _, mod = proj
    _fake(mod, monkeypatch, "我读完了，整体看没有什么大问题。\n")
    assert mod.review_one("术语一致", "核什么", "正文")["结论"] == "复核失败"


def test_codex_failure_is_reported_as_such(proj, monkeypatch):
    """codex 本身没跑起来（未登录/断网）要照实报，不能说成「未给出结论行」。"""
    _, mod = proj
    _fake(mod, monkeypatch, "", rc=1, err="not logged in")
    got = mod.review_one("术语一致", "核什么", "正文")
    assert got["结论"] == "复核失败" and "调用失败" in got["原因"]
    assert "not logged in" in got["原文"]


def test_prompt_separates_options_from_the_prompt_text(proj, monkeypatch):
    """`--` 之后才是提示词；提示词里要带上该项的检查指引与稿件全文。"""
    _, mod = proj
    seen = {}
    _fake(mod, monkeypatch, "结论: 通过\n", seen=seen)
    mod.review_one("实施例可信", "第 6 章的数据是否自洽？", mod.build_body())
    cmd = seen["cmd"]
    assert cmd[-2] == "--"
    assert "0.2%" in cmd[-1] and "06_实施例.md:2:" in cmd[-1]


def test_only_filter_limits_what_gets_reviewed(proj, monkeypatch):
    """改了指引之后只重核受影响的那一项，别把七项全烧一遍。"""
    p, mod = proj
    called = []
    monkeypatch.setattr(mod, "review_one",
                        lambda n, w, b: called.append(n) or {"结论": "通过", "问题": []})
    mod.main(["--run", "--only", "不存在的判断项"])
    assert called == []
    mod.main(["--run", "--only", "实施例"])
    assert called == ["实施例可信"]
    assert json.loads((p / "config" / "判断项复核.json").read_text(
        encoding="utf-8"))["复核"]["实施例可信"]["结论"] == "通过"


def test_run_skips_items_already_valid_unless_forced(proj, monkeypatch):
    p, mod = proj
    _write_record(p, mod)
    called = []
    monkeypatch.setattr(mod, "review_one",
                        lambda n, w, b: called.append(n) or {"结论": "通过", "问题": []})
    assert mod.main(["--run"]) == 0
    assert called == []
    assert mod.main(["--run", "--force"]) == 0
    assert len(called) == 7


# ── 与验收报告的联动：三态标题 ──────────────────────────────────────────

def _mech(ok=True):
    return [{"名称": "终审门禁", "通过": ok, "阻断": True, "整改方向": "修",
             "输出": [], "摘要": "✅" if ok else "❌"}]


def _comp():
    return {k: {"本稿": v, "范例": v, "达成度": 1.0}
            for k, v in acc.EXEMPLAR.items() if k != "页"}


def _judg(**states):
    out = {n: {"状态": "未复核", "问题": []} for n, _ in acc.JUDGMENT}
    for n, s in states.items():
        out[n] = s if isinstance(s, dict) else {"状态": s, "问题": []}
    return out


def test_title_mechanical_failure_wins():
    report, passed = acc.render_report(
        CFG, _mech(ok=False), _comp(),
        _judg(**{n: "通过" for n, _ in acc.JUDGMENT}))
    assert not passed and "❌ 不通过" in report


def test_title_all_seven_reviewed_yields_unconditional_pass():
    report, passed = acc.render_report(
        CFG, _mech(), _comp(), _judg(**{n: "通过" for n, _ in acc.JUDGMENT}))
    assert passed
    assert "**验收结论：✅ 通过**" in report
    assert "☑ 通过（独立复核）" in report


def test_title_says_how_many_are_unreviewed():
    """一项未核就打无条件的「✅ 通过」，正是报告自己反对的虚假安全感。"""
    report, passed = acc.render_report(CFG, _mech(), _comp(), _judg())
    assert passed          # 未复核不阻断
    assert "机械项通过" in report and "7 项未复核" in report
    assert "✅ 通过**" not in report
    assert "☐ 未复核" in report


def test_need_fix_does_not_block_but_shows_the_issue():
    """判断项需整改交发明人裁量——不阻断验收，但问题必须落进表格。"""
    judg = _judg(**{n: "通过" for n, _ in acc.JUDGMENT})
    judg["实施例可信"] = {"状态": "需整改",
                         "问题": ["06_实施例.md:2 —— 表内偏差不足 0.2% 却写「差异最大」"]}
    report, passed = acc.render_report(CFG, _mech(), _comp(), judg)
    assert passed
    assert "1 项需整改" in report
    assert "☒ 需整改：" in report and "差异最大" in report


def test_stale_record_shows_as_needing_recheck():
    report, passed = acc.render_report(CFG, _mech(), _comp(), _judg(实施例可信="失效"))
    assert passed
    assert "☐ 稿件已改动须重核" in report


def test_issue_text_never_breaks_the_markdown_table():
    """问题句里带竖线或换行会把整张表拆散——必须先洗掉。"""
    judg = _judg(实施例可信={"状态": "需整改", "问题": ["06_实施例.md:2 —— a|b\nc"]})
    report, _ = acc.render_report(CFG, _mech(), _comp(), judg)
    row = [ln for ln in report.splitlines() if ln.startswith("| 实施例可信 |")][0]
    assert row.count("|") == 4 and "a/b c" in row


def test_acceptance_reads_the_record_file(proj):
    """验收报告确实是从 config/判断项复核.json 取结论，不是凭空造的。"""
    p, mod = proj
    _write_record(p, mod)
    sys.modules.pop("acceptance_check", None)
    fresh = importlib.import_module("acceptance_check")
    try:
        st = fresh.judgment_status()
        assert {v["状态"] for v in st.values()} == {"通过"}
    finally:
        sys.modules["acceptance_check"] = acc   # 还原，别让 tmp 项目版留在原处
