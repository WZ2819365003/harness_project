"""W1 · 移除「agent 不得代写文献确认」禁止（计划 2026-09-23-Word导出与规则调整 §1；设计稿 §3.3「确认记录」行）。

用户 2026-09-23 决定：idea 与实验由作者本人完成时，agent 起草初稿与文献确认均可。口径：
- 禁止整体移除，**不依赖** `trial_mode`；`--trial` 只是 `--by-agent` 的兼容别名；
- 来源如实记录：`verified_by.person` 写实际确认人，agent 起草（名字是代理名或带 `--by-agent`）时
  `verified_by.by_agent: true`；人确认的不带 `by_agent`。**这是记录，不是闸**；
- `check_bib` 不再因确认人是代理名报 `manual_record_incomplete`，`trial_confirmation` 废止，
  改在人类可读输出里给一行 `agent_confirmed_count`（不影响退出码）；
- 格式要求保留：确认文件缺、字段缺、材料缺，照样退 2、一字不写。
"""
from __future__ import annotations

import io
import json

import pytest

from d2_helpers import load_script
from tex_kit import bib as B

AGENT_NAMES = ["agent", "Claude Opus 5", "opus5", "Codex", "GPT-5.5", "AI助手", "bot", "agent(trial)"]
README_LINE = "文献确认：{n} 条由 agent 起草、{m} 条由人确认（by_agent 记录，计入 AI 使用披露）"


def conf_path(proj, key):
    return proj.root / "bib" / "confirmations" / f"{key}.txt"


def rewrite_person(proj, key, person):
    text = conf_path(proj, key).read_text(encoding="utf-8")
    lines = [f"姓名: {person}" if ln.startswith("姓名:") else ln for ln in text.splitlines()]
    conf_path(proj, key).write_text("\n".join(lines) + "\n", encoding="utf-8")


def set_trial_mode(proj, on):
    p = proj.root / "config" / "paper.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    if on is None:
        doc.pop("trial_mode", None)
    else:
        doc["trial_mode"] = on
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def snapshot(proj):
    return {p: p.read_bytes() for p in proj.root.rglob("*") if p.is_file()}


def rules(res):
    return sorted({f["rule"] for f in res["findings"]})


def agent_ready(e2_bib, person="agent", *flags):
    """正式项目（无 trial_mode）：ke2017 由 agent 起草确认；csg2026 / hyndman2006 照旧由人确认。"""
    proj = e2_bib()
    set_trial_mode(proj, None)
    rewrite_person(proj, "ke2017", person)
    steps = [proj.verify(), proj.confirm("csg2026"), proj.confirm("ke2017", *flags),
             proj.confirm("hyndman2006", "--claims-only")]
    assert [c for c, _ in steps] == [0, 0, 0, 0], steps
    return proj


# ——————————————————— bib_confirm ———————————————————

@pytest.mark.parametrize("person", AGENT_NAMES)
def test_w1_agent_confirmation_registered_with_by_agent(e2_bib, person):
    proj = agent_ready(e2_bib, person)
    doc = proj.ver()
    assert B.schema_errors(doc, "bib_verification.schema.json") == []
    rec = doc["entries"]["ke2017"]
    ident = rec["identity"]
    assert (ident["status"], ident["method"]) == ("verified", "manual")
    vb = ident["verified_by"]
    assert vb["person"] == person and vb["by_agent"] is True and "trial" not in vb
    assert vb["material_sha256"] == B.sha256_file(proj.root / "bib" / "materials" / "ke2017_neurips.txt")
    assert len(rec["claims_supported"]) == 2
    assert all(c["verified_by"] == {"person": person, "time": "2026-09-20", "by_agent": True}
               for c in rec["claims_supported"])


def test_w1_by_agent_flag_marks_human_named_file(e2_bib):
    """确认文件写的是人名，但由 agent 起草：`--by-agent` 如实记来源。"""
    proj = agent_ready(e2_bib, "张明", "--by-agent")
    rec = proj.ver()["entries"]["ke2017"]
    assert rec["identity"]["verified_by"]["person"] == "张明"
    assert rec["identity"]["verified_by"]["by_agent"] is True
    assert all(c["verified_by"]["by_agent"] is True for c in rec["claims_supported"])


@pytest.mark.parametrize("trial_mode", [None, False, True])
def test_w1_trial_is_alias_and_ignores_trial_mode(e2_bib, trial_mode):
    """`--trial` = `--by-agent`：不再要求 trial_mode，也不再要求姓名逐字 agent(trial)，不写 trial 字段。"""
    proj = e2_bib()
    set_trial_mode(proj, trial_mode)
    proj.verify()
    code, res = proj.confirm("ke2017", "--trial")          # 夹具确认文件的姓名是人名 张明
    assert code == 0, res
    vb = proj.ver()["entries"]["ke2017"]["identity"]["verified_by"]
    assert vb["person"] == "张明" and vb["by_agent"] is True and "trial" not in vb


def test_w1_human_confirmation_has_no_by_agent(e2_bib):
    proj = e2_bib().baseline()
    doc = proj.ver()
    for key in ("csg2026", "ke2017"):
        vb = doc["entries"][key]["identity"]["verified_by"]
        assert vb.get("by_agent", False) is False, key
    for key in ("csg2026", "ke2017", "hyndman2006"):
        assert all(c["verified_by"].get("by_agent", False) is False
                   for c in doc["entries"][key]["claims_supported"]), key


@pytest.mark.parametrize("case,rule", [
    ("no_file", "confirmation_missing"),
    ("no_date", "confirmation_invalid"),
    ("no_material_line", "confirmation_invalid"),
    ("material_absent", "material_missing"),
])
def test_w1_agent_confirmation_format_still_required(e2_bib, case, rule):
    """身份不再设闸，但格式要求保留：缺文件/缺字段/材料不存在 → 退 2、一字不写。"""
    proj = e2_bib()
    proj.verify()
    cp = conf_path(proj, "ke2017")
    if case == "no_file":
        cp.unlink()
    elif case == "no_date":
        cp.write_text("姓名: agent\n材料: bib/materials/ke2017_neurips.txt\n", encoding="utf-8")
    elif case == "no_material_line":
        cp.write_text("姓名: agent\n日期: 2026-09-20\n", encoding="utf-8")
    else:
        cp.write_text("姓名: agent\n日期: 2026-09-20\n材料: bib/materials/nope.pdf\n", encoding="utf-8")
    before = snapshot(proj)
    code, res = proj.confirm("ke2017", "--by-agent")
    assert code == 2 and rules(res) == [rule]
    assert snapshot(proj) == before


def test_w1_missing_file_message_allows_agent(e2_bib):
    proj = e2_bib()
    conf_path(proj, "ke2017").unlink()
    code, res = proj.confirm("ke2017")
    msg = res["findings"][0]["message"]
    assert code == 2 and "人或 agent 均可" in msg and "不得代写" not in msg


# ——————————————————— check_bib ———————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
@pytest.mark.parametrize("person", ["agent", "Claude Opus 5", "张明"])
def test_w1_check_bib_accepts_agent_confirmations(e2_bib, target, person):
    """正式项目（无 trial_mode）里 agent 起草的确认：不 block、不 warn、不进缺口 → 两目标都 0。"""
    proj = agent_ready(e2_bib, person, "--by-agent")
    code, res = proj.check(target)
    assert (code, res["findings"], res["gaps"]) == (0, [], [])


def test_w1_legacy_trial_records_still_pass(e2_bib):
    """2G 试用稿写下的旧记录（`person=agent(trial)`、`trial: true`、无 by_agent）在关掉 trial_mode 后照样 0。"""
    proj = agent_ready(e2_bib, "agent(trial)")
    doc = proj.ver()
    rec = doc["entries"]["ke2017"]
    for vb in [rec["identity"]["verified_by"]] + [c["verified_by"] for c in rec["claims_supported"]]:
        vb.pop("by_agent")
        vb["trial"] = True
    proj.write_ver(doc)
    for mode in (None, False, True):
        set_trial_mode(proj, mode)
        code, res = proj.check("submission")
        assert (code, res["findings"]) == (0, []), mode


def test_w1_agent_record_still_needs_backing(e2_bib):
    """来源不设闸，但记录照样要由确认文件支撑：删掉确认文件 → manual_record_unbacked（2）。"""
    proj = agent_ready(e2_bib, "agent")
    conf_path(proj, "ke2017").unlink()
    code, res = proj.check("review")
    assert code == 2 and "manual_record_unbacked" in rules(res)
    assert "manual_record_incomplete" not in rules(res)


def _check_bib_human(target="review"):
    """不带 --json 跑 check_bib：`(退出码, main 打到 stdout 的信息行 + 结果)`。"""
    from core import protocol

    mod = load_script("check_bib")
    buf = io.StringIO()
    code = protocol.gate_main(mod.main, ["--target", target], stream=buf)
    return code, buf.getvalue()


def test_w1_check_bib_reports_agent_confirmed_count(e2_bib, capsys):
    """ke2017：身份 1 + 论断 2 由 agent；csg2026 身份 1 + 论断 1、hyndman2006 论断 1 由人。"""
    agent_ready(e2_bib, "agent")
    capsys.readouterr()
    code, out = _check_bib_human()
    printed = capsys.readouterr().out
    assert code == 0
    line = next(ln for ln in printed.splitlines() if "agent_confirmed_count=" in ln)
    assert "agent_confirmed_count=3" in line and "human_confirmed_count=3" in line
    assert "RESULT" in out and "block=0" in out and "warn=0" in out


def test_w1_check_bib_json_has_no_agent_finding(e2_bib, capsys):
    """--json 输出里 agent 确认不产生任何 finding（信息行只在人类可读输出里）。"""
    proj = agent_ready(e2_bib, "agent")
    capsys.readouterr()
    code, res = proj.check("review")
    assert code == 0 and res["findings"] == []
    assert "agent_confirmed_count" not in capsys.readouterr().out


# ——————————————————— 计数 · verify_bib 提示 ———————————————————

def test_w1_confirmation_counts():
    agent = {"person": "张明", "time": "2026-09-23", "material_sha256": "0" * 64, "by_agent": True}
    legacy = {"person": "agent(trial)", "time": "2026-09-23", "material_sha256": "0" * 64, "trial": True}
    human = {"person": "张明", "time": "2026-09-20", "material_sha256": "0" * 64}
    doc = {"version": 1, "entries": {
        "a": {"identity": {"method": "manual", "verified_by": agent},
              "claims_supported": [{"verified_by": {"person": "Claude", "time": "t"}}]},
        "b": {"identity": {"method": "manual", "verified_by": legacy}, "claims_supported": []},
        "c": {"identity": {"method": "manual", "verified_by": human},
              "claims_supported": [{"verified_by": {"person": "张明", "time": "t"}}]},
        "d": {"identity": {"method": "crossref", "verified_by": None},
              "claims_supported": [{"verified_by": {"person": "x", "time": "t", "by_agent": True}}]},
    }}
    assert B.confirmation_counts(doc) == {"agent_identity": 2, "agent_claims": 2,
                                          "human_identity": 1, "human_claims": 1}
    assert B.confirmation_counts({}) == {"agent_identity": 0, "agent_claims": 0,
                                         "human_identity": 0, "human_claims": 0}


def test_w1_verify_bib_hint_allows_agent(e2_bib):
    proj = e2_bib()
    proj.verify()
    note = proj.ver()["entries"]["csg2026"]["identity"]["conflict_note"]
    assert "人或 agent 均可" in note and "请人手写" not in note


# ——————————————————— 审阅稿 README ———————————————————

def _write_verification(root):
    agent_vb = {"person": "agent", "time": "2026-09-23", "material_sha256": "0" * 64, "note": "n", "by_agent": True}
    claim = {"claim_text": "x", "claim_digest": "1" * 64, "location": "p.1", "material_sha256": "0" * 64,
             "verified_by": {"person": "agent", "time": "2026-09-23", "by_agent": True}}
    doc = {"version": 1, "entries": {
        "k1": {"identity": {"status": "verified", "method": "manual", "verified_by": agent_vb},
               "claims_supported": [claim], "network": None},
        "k2": {"identity": {"status": "verified", "method": "crossref"}, "claims_supported": [claim, claim],
               "network": None},
        "k3": {"identity": {"status": "verified", "method": "manual",
                            "verified_by": {"person": "张明", "time": "2026-09-20", "material_sha256": "0" * 64}},
               "claims_supported": [], "network": None},
    }}
    p = root / "bib" / "verification.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _readme(root):
    return (root / "输出" / "审阅稿" / "README.md").read_text(encoding="utf-8")


def test_w1_review_readme_states_agent_and_human_counts(td_project):
    from test_2d_helpers import run

    _write_verification(td_project)          # 项目不是试用稿（无 trial_mode）
    code, res = run("build_review_pdf")
    assert code == 0, res
    readme = _readme(td_project)
    assert README_LINE.format(n=4, m=1) in readme
    assert "试用稿：文献确认为 agent 代写" not in readme and "trial_confirmation" not in readme
