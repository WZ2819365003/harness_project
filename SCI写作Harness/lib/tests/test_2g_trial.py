"""2G · `--trial` 与试用稿记录（计划 §15-1；**W1 改口径**：计划 2026-09-23-Word导出与规则调整 §1）。

2G 原口径：`--trial` 只在 `trial_mode: true` 时可用、姓名须逐字 `agent(trial)`、记录带 `trial: true`、
`check_bib` 记 warn `trial_confirmation`、`trial_mode` 关掉后 trial 记录 block。
W1（用户 2026-09-23 决定：idea 与实验由作者本人完成时，agent 起草文献确认可以）：禁止整体移除，不依赖
`trial_mode`；`--trial` 只是 `--by-agent` 的兼容别名，记录带 `by_agent: true`（不再写 `trial`）；
`trial_confirmation` 废止；2G 写下的旧 trial 记录照样算数。本文件逐条保留 2G 的场景，断言改为新行为。
"""
from __future__ import annotations

import json

import pytest

from tex_kit import bib as B

TRIAL = "agent(trial)"


def conf_path(proj, key):
    return proj.root / "bib" / "confirmations" / f"{key}.txt"


def set_trial_mode(proj, on: bool | None):
    p = proj.root / "config" / "paper.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    if on is None:
        doc.pop("trial_mode", None)
    else:
        doc["trial_mode"] = on
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def rewrite_person(proj, key, person):
    """把夹具里的确认文件改成指定确认人（其余行不动）。"""
    text = conf_path(proj, key).read_text(encoding="utf-8")
    lines = [f"姓名: {person}" if ln.startswith("姓名:") else ln for ln in text.splitlines()]
    conf_path(proj, key).write_text("\n".join(lines) + "\n", encoding="utf-8")


def rules(res):
    return sorted({f["rule"] for f in res["findings"]})


def trial_ready(e2_bib):
    """trial_mode 开；ke2017 的确认改成 agent(trial) 起草并 --trial 登记；其余两条照旧由人确认。"""
    proj = e2_bib()
    set_trial_mode(proj, True)
    rewrite_person(proj, "ke2017", TRIAL)
    steps = [proj.verify(), proj.confirm("csg2026"), proj.confirm("ke2017", "--trial"),
             proj.confirm("hyndman2006", "--claims-only")]
    assert [c for c, _ in steps] == [0, 0, 0, 0], steps
    return proj


def as_legacy_trial(proj, key):
    """把 key 的记录改成 2G 旧版 `bib_confirm --trial` 写下的形状（`trial: true`、无 by_agent）。"""
    doc = proj.ver()
    rec = doc["entries"][key]
    for vb in [rec["identity"]["verified_by"]] + [c["verified_by"] for c in rec["claims_supported"]]:
        vb.pop("by_agent", None)
        vb["trial"] = True
    proj.write_ver(doc)


# ——————————————————— 原「反例」：W1 起不再拒绝 ———————————————————

def test_trial_flag_accepted_outside_trial_mode(e2_bib):
    """原：正式项目用 --trial → trial_mode_off（2）。W1：--trial 是 --by-agent 别名 → 0，记 by_agent。"""
    proj = e2_bib()
    proj.verify()
    rewrite_person(proj, "ke2017", TRIAL)
    code, res = proj.confirm("ke2017", "--trial")
    assert code == 0 and res["findings"] == []
    vb = proj.ver()["entries"]["ke2017"]["identity"]["verified_by"]
    assert vb["by_agent"] is True and "trial" not in vb


@pytest.mark.parametrize("flag", [False, None])
def test_trial_flag_accepted_when_trial_mode_not_true(e2_bib, flag):
    """原：trial_mode 为 false/缺省时 --trial → trial_mode_off（2）。W1：→ 0。"""
    proj = e2_bib()
    set_trial_mode(proj, flag)
    proj.verify()
    rewrite_person(proj, "ke2017", TRIAL)
    code, res = proj.confirm("ke2017", "--trial")
    assert code == 0, res


def test_agent_name_accepted_without_trial_flag(e2_bib):
    """原：不带 --trial 时代理名 → confirmer_is_agent（2）。W1：→ 0，名字是代理名自动记 by_agent。"""
    proj = e2_bib()
    set_trial_mode(proj, True)
    proj.verify()
    rewrite_person(proj, "ke2017", TRIAL)
    code, res = proj.confirm("ke2017")
    assert code == 0, res
    assert proj.ver()["entries"]["ke2017"]["identity"]["verified_by"]["by_agent"] is True


def test_trial_flag_accepts_any_confirmer_name(e2_bib):
    """原：--trial 的姓名必须逐字 agent(trial)，否则 confirmation_invalid（2）。W1：姓名如实写谁都行 → 0，
    person 照原样记，by_agent: true。"""
    proj = e2_bib()
    set_trial_mode(proj, True)
    proj.verify()
    for person in ("张明", "Claude", "agent"):
        rewrite_person(proj, "ke2017", person)
        code, res = proj.confirm("ke2017", "--trial")
        assert code == 0, (person, res)
        vb = proj.ver()["entries"]["ke2017"]["identity"]["verified_by"]
        assert (vb["person"], vb["by_agent"]) == (person, True), person


def test_trial_records_still_count_when_trial_mode_is_switched_off(e2_bib):
    """原：关掉 trial_mode 后 trial 记录 → manual_record_incomplete（2）。W1：新记录（by_agent）与
    2G 旧记录（trial: true）都照样算数 → 两目标 0，也没有 trial_confirmation。"""
    proj = trial_ready(e2_bib)
    set_trial_mode(proj, False)
    for legacy in (False, True):
        if legacy:
            as_legacy_trial(proj, "ke2017")
        for target in ("review", "submission"):
            code, res = proj.check(target)
            assert (code, res["findings"]) == (0, []), (legacy, target)


def test_legacy_trial_flag_on_agent_record_passes_in_formal_mode(e2_bib):
    """原：正式项目（无 trial_mode）里带 trial:true 的代理记录 → manual_record_incomplete（2）。W1：→ 0。"""
    proj = trial_ready(e2_bib)
    as_legacy_trial(proj, "ke2017")
    set_trial_mode(proj, None)
    code, res = proj.check("review")
    assert (code, res["findings"]) == (0, [])


# ——————————————————— 正例 ———————————————————

def test_trial_confirmation_record_shape(e2_bib):
    """原：vb.trial is True、note 以 TRIAL 开头、论断 verified_by 带 trial。W1：带 by_agent，不写 trial。"""
    proj = trial_ready(e2_bib)
    doc = proj.ver()
    assert B.schema_errors(doc, "bib_verification.schema.json") == []
    rec = doc["entries"]["ke2017"]
    vb = rec["identity"]["verified_by"]
    assert (rec["identity"]["status"], rec["identity"]["method"]) == ("verified", "manual")
    assert vb["person"] == TRIAL and vb["by_agent"] is True and "trial" not in vb
    assert vb["material_sha256"] == B.sha256_file(proj.root / "bib" / "materials" / "ke2017_neurips.txt")
    assert vb["note"].startswith("by_agent")
    assert rec["claims_supported"] and all(
        c["verified_by"] == {"person": TRIAL, "time": "2026-09-20", "by_agent": True}
        for c in rec["claims_supported"])
    # 人确认的那两条不带 by_agent / trial 标记
    for vb_h in [doc["entries"]["csg2026"]["identity"]["verified_by"]] + \
            [c["verified_by"] for c in doc["entries"]["hyndman2006"]["claims_supported"]]:
        assert "by_agent" not in vb_h and "trial" not in vb_h


@pytest.mark.parametrize("target", ["review", "submission"])
def test_check_bib_neither_warns_nor_blocks_agent_records(e2_bib, target):
    """原：每键一条 warn trial_confirmation → 两目标 1。W1：trial_confirmation 废止 → 两目标 0，无 finding。"""
    proj = trial_ready(e2_bib)
    code, res = proj.check(target)
    assert (code, res["findings"], res["gaps"]) == (0, [], [])


def test_trial_claims_only_keeps_auto_identity(e2_bib):
    """--trial --claims-only：身份（Crossref）不动，论断支持记录带 by_agent（原：带 trial）。"""
    proj = e2_bib()
    set_trial_mode(proj, True)
    proj.verify()
    before = proj.ver()["entries"]["hyndman2006"]["identity"]
    rewrite_person(proj, "hyndman2006", TRIAL)
    code, _ = proj.confirm("hyndman2006", "--claims-only", "--trial")
    assert code == 0
    after = proj.ver()["entries"]["hyndman2006"]
    assert after["identity"] == before
    assert [c["verified_by"].get("by_agent") for c in after["claims_supported"]] == [True]
    assert all("trial" not in c["verified_by"] for c in after["claims_supported"])


def test_human_baseline_unchanged_in_trial_mode(e2_bib):
    """全由人确认的基线在 trial_mode 项目里照样两目标 0（未改）。"""
    proj = e2_bib()
    set_trial_mode(proj, True)
    proj.baseline()
    for target in ("review", "submission"):
        code, res = proj.check(target)
        assert (code, res["findings"]) == (0, []), target
