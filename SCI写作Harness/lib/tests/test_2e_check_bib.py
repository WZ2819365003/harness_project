"""2E · `check_bib.py`（S2 闸）：验收 5 全部子项 + 摘要失效 + 记录来源复核 + 人工记录 + 只读 + 真实入口退出码。

验收 5（计划 §4）：bib 无核验记录 → review 1（gap）/ submission 2；身份冲突 → 2（按 §6E-28：
review gap 1 / submission 2）；定位论断无支持性 → 2；重复键 → 2。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tex_kit import bib as B

ARMSTRONG = """
@article{armstrong1992,
  author = {Armstrong, J. Scott and Collopy, Fred},
  title = {Error measures for generalizing about forecasting methods: Empirical comparisons},
  journal = {International Journal of Forecasting},
  year = {1992},
  volume = {8},
  number = {1},
  pages = {69--80},
}
"""


def rules(res):
    return [f["rule"] for f in res["findings"]]


def gap_ids(res):
    return [g["gap_id"] for g in res["gaps"]]


# —— 基线 ——

@pytest.mark.parametrize("target", ["review", "submission"])
def test_baseline_passes(e2_bib, target):
    proj = e2_bib().baseline()
    code, res = proj.check(target)
    assert (code, rules(res), res["gaps"]) == (0, [], []), res


def test_gate_is_read_only(e2_bib):
    proj = e2_bib().baseline()
    before = {p: p.read_bytes() for p in proj.root.rglob("*") if p.is_file()}
    proj.check("review")
    proj.check("submission")
    assert {p: p.read_bytes() for p in proj.root.rglob("*") if p.is_file()} == before


# —— 验收 5-1：bib 无核验记录 → review 1 / submission 2 ——

def test_acceptance_5_1_entry_without_record(e2_bib):
    proj = e2_bib().baseline()
    proj.write_bib(proj.bib_text() + ARMSTRONG)
    code, res = proj.check("review")
    assert (code, rules(res), gap_ids(res)) == (1, ["identity_unverified"], ["bib:armstrong1992"])
    assert res["findings"][0]["severity"] == "gap" and res["publication_eligible"] is False
    code, res = proj.check("submission")
    assert (code, rules(res)) == (2, ["identity_unverified"])
    assert res["findings"][0]["severity"] == "block" and gap_ids(res) == ["bib:armstrong1992"]


def test_acceptance_5_1_unverified_record_is_same_gap(e2_bib):
    """记录存在但 unverified（Crossref 未命中、未人工确认）：同一缺口口径。"""
    proj = e2_bib()
    proj.verify()
    proj.confirm("csg2026")
    proj.confirm("hyndman2006", "--claims-only")
    proj.confirm("ke2017")
    doc = proj.ver()
    ke = doc["entries"]["ke2017"]
    ke["identity"] = {**ke["identity"], "status": "unverified", "method": None, "verified_by": None}
    proj.write_ver(doc)
    assert proj.check("review")[0] == 1
    code, res = proj.check("submission")
    assert code == 2 and rules(res) == ["identity_unverified"] and gap_ids(res) == ["bib:ke2017"]


# —— 验收 5-2：身份冲突 ——

def test_acceptance_5_2_identity_conflict(e2_bib):
    proj = e2_bib().baseline()
    proj.write_bib(proj.bib_text().replace("Hyndman, Rob J. and Koehler, Anne B.",
                                           "Armstrong, J. Scott and Koehler, Anne B."))
    assert proj.verify("--key", "hyndman2006")[0] == 0
    code, res = proj.check("review")
    assert (code, rules(res), gap_ids(res)) == (1, ["identity_conflict"], ["bib:hyndman2006"])
    code, res = proj.check("submission")
    assert (code, rules(res)) == (2, ["identity_conflict"])


# —— 验收 5-3：定位论断无支持性 → 2 ——

def _pos(proj):
    return proj.root / "config" / "positioning.md"


@pytest.mark.parametrize("target", ["review", "submission"])
def test_acceptance_5_3_positioning_claim_without_support(e2_bib, target):
    proj = e2_bib().baseline()
    doc = proj.ver()
    doc["entries"]["ke2017"]["claims_supported"] = [
        c for c in doc["entries"]["ke2017"]["claims_supported"] if not c["claim_text"].startswith("|")]
    proj.write_ver(doc)
    code, res = proj.check(target)
    assert (code, rules(res)) == (2, ["positioning_claim_unsupported"])
    assert res["findings"][0]["line"] == 9 and res["findings"][0]["extra"]["key"] == "ke2017"


@pytest.mark.parametrize("edit", [
    ("通用树模型，训练目标不与负荷竞赛评分对齐", "通用树模型，完全无法处理负荷数据"),     # 改论断 → 摘要变
    ("[bib:ke2017 p.3 §3]", "[bib:ke2017 p.9 §7]"),                                     # 换定位
    ("[bib:ke2017 p.3 §3]", ""),                                                         # 去掉依据标记
    ("[bib:ke2017 p.3 §3]", "[bib:ke2017]"),                                             # 缺定位
    ("[bib:ke2017 p.3 §3]", "[bib:nosuch2020 p.3 §3]"),                                  # 键不在 bib
], ids=["claim_edited", "location_changed", "no_marker", "no_location", "unknown_key"])
def test_positioning_row_mutations_block(e2_bib, edit):
    proj = e2_bib().baseline()
    _pos(proj).write_text(_pos(proj).read_text(encoding="utf-8").replace(*edit), encoding="utf-8")
    code, res = proj.check("review")
    assert (code, rules(res)) == (2, ["positioning_claim_unsupported"]), res


def test_positioning_new_row_needs_its_own_support(e2_bib):
    proj = e2_bib().baseline()
    with _pos(proj).open("a", encoding="utf-8") as fh:
        fh.write("| Hyndman & Koehler 2006（二） | 同上 | 同上 | 同上 | 另一条区别 | [bib:hyndman2006 p.684 §3] |\n")
    code, res = proj.check("review")
    assert (code, rules(res)) == (2, ["positioning_claim_unsupported"])


def test_positioning_empty_blocks(e2_bib):
    proj = e2_bib().baseline()
    _pos(proj).write_text("# 定位\n\n还没写。\n", encoding="utf-8")
    assert proj.check("review")[1]["findings"][0]["rule"] == "positioning_empty"


# —— 验收 5-4：重复键 → 2 ——

@pytest.mark.parametrize("target", ["review", "submission"])
def test_acceptance_5_4_duplicate_key(e2_bib, target):
    proj = e2_bib().baseline()
    proj.write_bib(proj.bib_text() + ARMSTRONG.replace("armstrong1992", "ke2017"))
    code, res = proj.check(target)
    assert code == 2 and "key_duplicate" in rules(res)
    dup = next(f for f in res["findings"] if f["rule"] == "key_duplicate")
    assert dup["extra"]["key"] == "ke2017" and dup["file"] == "paper/refs.bib"


# —— bib 结构 ——

def test_required_field_missing(e2_bib):
    proj = e2_bib().baseline()
    proj.write_bib(proj.bib_text().replace("  booktitle = {Advances in Neural Information Processing Systems},\n", ""))
    code, res = proj.check("review")
    assert code == 2 and "required_field_missing" in rules(res)


def test_parse_error_is_execution_error(e2_bib):
    proj = e2_bib().baseline()
    proj.write_bib(proj.bib_text() + "\n@article{broken, title = {unclosed\n")
    code, res = proj.check("review")
    assert code == 2 and res["execution_status"] == "error" and "bib_parse_error" in rules(res)


# —— 身份记录失效（§6E-26）——

def test_identity_record_stale_on_entry_edit(e2_bib):
    proj = e2_bib().baseline()
    proj.write_bib(proj.bib_text().replace("Another look at measures of forecast accuracy",
                                           "Another look at measures of forecast error"))
    code, res = proj.check("review")
    assert (code, rules(res)) == (2, ["identity_record_stale"])
    assert res["findings"][0]["extra"]["key"] == "hyndman2006"


def test_non_identity_field_edit_is_not_stale(e2_bib):
    proj = e2_bib().baseline()
    proj.write_bib(proj.bib_text().replace("pages = {679--688}", "pages = {679--689}"))
    assert proj.check("review")[0] == 0


def test_manual_record_stale_on_entry_edit(e2_bib):
    proj = e2_bib().baseline()
    proj.write_bib(proj.bib_text().replace("year = {2026}", "year = {2025}"))
    code, res = proj.check("review")
    assert (code, rules(res)) == (2, ["identity_record_stale"])


def test_matcher_version_upgrade_stales_auto_records(e2_bib):
    proj = e2_bib().baseline()
    doc = proj.ver()
    doc["entries"]["hyndman2006"]["identity"]["matcher_version"] = "2e.0"
    proj.write_ver(doc)
    code, res = proj.check("review")
    assert (code, rules(res)) == (2, ["identity_record_stale"])


# —— 自动核定记录必须能由缓存原始响应复核（防手写「verified」）——

def test_forged_verified_record_is_unbacked(e2_bib):
    """代理给 ke2017 手写一条 crossref verified 记录（编造 DOI）→ 找不到原始响应 → block。"""
    proj = e2_bib().baseline()
    bib = proj.bib_text().replace("  year = {2017},\n", "  year = {2017},\n  doi = {10.5555/fake.2017.001},\n")
    proj.write_bib(bib)
    entry = B.parse_bib_text(bib).by_key["ke2017"]
    doc = proj.ver()
    doc["entries"]["ke2017"]["identity"] = {
        "status": "verified", "method": "crossref", "doi": "10.5555/fake.2017.001",
        "source_url": B.crossref_work_url("10.5555/fake.2017.001"),
        "matched": {"title_score": 1.0, "first_author_match": True, "year_match": True, "container_match": True,
                    "container_identity_match": True, "type_match": True},
        "checked_at": "2026-09-23T00:00:00+08:00", "verified_by": None, "conflict_note": None,
        "related_versions": [], "entry_digest": B.entry_digest(entry), "response_sha256": "a" * 64,
        "matcher_version": B.MATCHER_VERSION, "candidates": []}
    proj.write_ver(doc)
    code, res = proj.check("review")
    assert (code, rules(res)) == (2, ["identity_record_unbacked"])


@pytest.mark.parametrize("method", [None, "orcid"])
def test_verified_without_channel_is_unbacked(e2_bib, method):
    """手写 `status=verified, method=null`（schema 允许 null）→ 没有渠道的 verified 不算数。"""
    proj = e2_bib().baseline()
    doc = proj.ver()
    ident = doc["entries"]["ke2017"]["identity"]
    ident.update(method=method, verified_by=None)
    proj.write_ver(doc)
    code, res = proj.check("review")
    assert code == 2 and "identity_record_unbacked" in rules(res)


def test_tampered_response_sha_is_unbacked(e2_bib):
    proj = e2_bib().baseline()
    doc = proj.ver()
    doc["entries"]["hyndman2006"]["identity"]["response_sha256"] = "b" * 64
    proj.write_ver(doc)
    assert rules(proj.check("review")[1]) == ["identity_record_unbacked"]


def test_cache_deleted_is_unbacked(e2_bib):
    proj = e2_bib().baseline()
    for p in (proj.root / "bib" / "cache").glob("*.json"):
        p.unlink()
    assert rules(proj.check("review")[1]) == ["identity_record_unbacked"]


def test_cached_response_that_conflicts_is_unbacked(e2_bib):
    """缓存响应被换成一条对不上的记录、sha 也跟着改 → 离线重判不是 verified → block。"""
    proj = e2_bib().baseline()
    ident = proj.ver()["entries"]["hyndman2006"]["identity"]
    cp = proj.root / "bib" / "cache" / B.cache_name(ident["source_url"])
    env = json.loads(cp.read_text())
    env["response"]["message"]["author"][0]["family"] = "Armstrong"
    cp.write_text(json.dumps(env))
    doc = proj.ver()
    doc["entries"]["hyndman2006"]["identity"]["response_sha256"] = B.response_sha256(env["response"])
    proj.write_ver(doc)
    code, res = proj.check("review")
    assert (code, rules(res)) == (2, ["identity_record_unbacked"])
    assert "重判" in res["findings"][0]["message"]


# —— 人工记录：不完整 / 无确认文件支撑 ——

@pytest.mark.parametrize("person", ["Claude", "opus5", "codex"])
def test_manual_record_person_edited_to_agent_is_unbacked(e2_bib, person):
    """W1：确认人是代理名不再判 manual_record_incomplete（原断言）；但只改记录、不改确认文件 →
    记录与确认文件对不上 → manual_record_unbacked，照样 2。"""
    proj = e2_bib().baseline()
    doc = proj.ver()
    doc["entries"]["csg2026"]["identity"]["verified_by"]["person"] = person
    proj.write_ver(doc)
    code, res = proj.check("review")
    assert code == 2 and rules(res) == ["manual_record_unbacked"]


def test_manual_record_missing_verified_by(e2_bib):
    proj = e2_bib().baseline()
    doc = proj.ver()
    del doc["entries"]["csg2026"]["identity"]["verified_by"]
    proj.write_ver(doc)
    code, res = proj.check("review")
    assert (code, rules(res)) == (2, ["manual_record_incomplete"])     # schema 缺字段不重复报


def test_manual_record_without_confirmation_file(e2_bib):
    proj = e2_bib().baseline()
    (proj.root / "bib" / "confirmations" / "csg2026.txt").unlink()
    code, res = proj.check("review")
    assert code == 2 and set(rules(res)) == {"manual_record_unbacked"}


def test_manual_record_material_swapped(e2_bib):
    proj = e2_bib().baseline()
    mat = proj.root / "bib" / "materials" / "ke2017_neurips.txt"
    mat.write_text(mat.read_text(encoding="utf-8") + "被换过\n", encoding="utf-8")
    code, res = proj.check("review")
    assert code == 2 and set(rules(res)) == {"manual_record_unbacked"}


def test_hand_written_claim_record_is_unbacked(e2_bib):
    """代理直接往 claims_supported 里塞一条（摘要对得上定位行），确认文件里没有 → block。"""
    proj = e2_bib().baseline()
    doc = proj.ver()
    row = B.parse_positioning((proj.root / "config/positioning.md").read_text(encoding="utf-8"))[0]
    doc["entries"]["hyndman2006"]["claims_supported"] = [{
        "claim_text": row.raw, "claim_digest": "c" * 64, "location": "p.684 §3", "quote": None,
        "material_sha256": "d" * 64, "verified_by": {"person": "李四", "time": "2026-09-21"}}]
    proj.write_ver(doc)
    code, res = proj.check("review")
    assert code == 2 and "manual_record_unbacked" in rules(res)


def test_network_error_is_warn_only(e2_bib):
    proj = e2_bib().baseline()
    doc = proj.ver()
    doc["entries"]["hyndman2006"]["network"] = {"status": "network_error", "checked_at": None, "detail": "x"}
    proj.write_ver(doc)
    code, res = proj.check("submission")
    assert (code, rules(res), res["publication_eligible"]) == (1, ["bib_network_error"], True)


def test_schema_invalid_verification_blocks(e2_bib):
    proj = e2_bib().baseline()
    doc = proj.ver()
    doc["entries"]["hyndman2006"]["identity"]["status"] = "maybe"
    proj.write_ver(doc)
    code, res = proj.check("review")
    assert code == 2 and "bib_verification_invalid" in rules(res)


# —— 真实入口：退出码经 protocol.exit_code，按 target 分 ——

HARNESS_ROOT = Path(__file__).resolve().parents[2]


def _cli(proj, target):
    env = dict(os.environ, SCI_PROJECT=str(proj.root))
    return subprocess.run([sys.executable, "lib/scripts/check_bib.py", "--target", target],
                          cwd=str(HARNESS_ROOT), env=env, capture_output=True, text=True, timeout=120)


def test_cli_exit_codes(e2_bib):
    proj = e2_bib().baseline()
    assert _cli(proj, "review").returncode == 0
    proj.write_bib(proj.bib_text() + ARMSTRONG)
    r, s = _cli(proj, "review"), _cli(proj, "submission")
    assert (r.returncode, s.returncode) == (1, 2), (r.stdout, s.stdout)
    assert "[identity_unverified]" in r.stdout and "bib:armstrong1992" in r.stdout
