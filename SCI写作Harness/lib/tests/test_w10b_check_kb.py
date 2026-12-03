"""W10-B · `check_kb.py`（S1_5 闸，只读）：每条规则正反各一。

夹具 `fixtures/bib`：refs.bib 三条（hyndman2006 带 DOI、ke2017、csg2026），期刊画像 TII/regular_paper。

| rule | severity | 正例（该报） | 反例（不该报） |
|---|---|---|---|
| `kb_note_missing`（缺口 `kb_note_missing:<key>`） | review gap / submission block | refs.bib 条目没有知识库笔记 | 按键或按 DOI 找到了笔记；没有 refs.bib |
| `kb_note_incomplete`（同一缺口） | 同上 | 笔记缺固定标题或某节空着 | 七节齐全 |
| `kb_provenance_missing` | block | meta 缺/坏/缺来源；存储文件 sha256 不符或未登记 | 合规 meta |
| `kb_fulltext_without_license` | block | 存了全文却没有开放许可/用户自备依据 | CC BY + open_license；user_supplied + 说明 |
| `kb_quote_too_long` | block | 可引句 16 词 | 15 词 |
| `kb_quote_malformed` | block | 可引句缺页码/节号或没加引号 | 合规 |
| `bib_recent_share_low` | warn | 近 5 年占比 < 阈值（画像给或缺省 0.3） | ≥ 阈值 |
| `candidates_untriaged` | warn | 候选没有 triage 或仍 pending | 全部 include/exclude |
| `queries_invalid` / `candidates_invalid` | block | 不过 schema | — |
"""
from __future__ import annotations

import json

import pytest

from core import paths
from d2_helpers import load_script, rules, run_script
from w10b_helpers import full_notes, read_json, write_json, write_kb_entry

KEYS = ("hyndman2006", "ke2017", "csg2026")


@pytest.fixture
def proj(tmp_project, monkeypatch):
    root = tmp_project("bib")
    monkeypatch.setattr(load_script("check_kb"), "current_year", lambda: 2026)
    return root


def complete_kb(root):
    write_kb_entry(root, "hyndman2006", doi="10.1016/j.ijforecast.2006.03.001", title="Another look", year=2006)
    write_kb_entry(root, "ke2017", doi=None, title="LightGBM", year=2017)
    write_kb_entry(root, "csg2026", doi=None, title="赛题说明", year=2026, source_url="file:bib/materials/csg.pdf",
                   license="internal-material")


def findings(res, rule):
    return [f for f in res["findings"] if f["rule"] == rule]


# ——————————————————————————— kb_note_missing / kb_note_incomplete ———————————————————————————

def test_empty_kb_is_one_gap_per_bib_entry(proj):
    code, res = run_script("check_kb", ["--target", "review"])
    assert code == 1 and res["execution_status"] == "ok"
    assert sorted(g["gap_id"] for g in res["gaps"]) == sorted(f"kb_note_missing:{k}" for k in KEYS)
    assert {f["extra"]["key"] for f in findings(res, "kb_note_missing")} == set(KEYS)
    assert all(f["severity"] == "gap" for f in findings(res, "kb_note_missing"))
    code, res = run_script("check_kb", ["--target", "submission"])
    assert code == 2 and all(f["severity"] == "block" for f in findings(res, "kb_note_missing"))


def test_complete_kb_has_no_note_findings(proj):
    complete_kb(proj)
    code, res = run_script("check_kb", ["--target", "submission"])
    assert code == 0, res
    assert res["findings"] == [] and res["gaps"] == []


def test_note_found_by_doi_under_a_different_key(proj):
    complete_kb(proj)
    (proj / "bib" / "kb" / "hyndman2006").rename(proj / "bib" / "kb" / "hyndman_koehler")
    meta = read_json(proj / "bib" / "kb" / "hyndman_koehler" / "meta.json")
    meta["key"] = "hyndman_koehler"
    write_json(proj / "bib" / "kb" / "hyndman_koehler" / "meta.json", meta)
    code, res = run_script("check_kb")
    assert code == 0, res


def test_no_refs_bib_means_no_note_gaps(proj):
    (proj / "paper" / "refs.bib").unlink()
    code, res = run_script("check_kb")
    assert code == 0 and res["gaps"] == []


def test_note_without_notes_md_is_missing(proj):
    complete_kb(proj)
    (proj / "bib" / "kb" / "ke2017" / "notes.md").unlink()
    code, res = run_script("check_kb")
    assert code == 1 and [g["gap_id"] for g in res["gaps"]] == ["kb_note_missing:ke2017"]


def test_incomplete_note_is_the_same_gap(proj):
    complete_kb(proj)
    p = proj / "bib" / "kb" / "ke2017" / "notes.md"
    p.write_text(full_notes("ke2017").replace("## 与本文主张的关系\n背景：节假日效应的常见处理。\n", ""), encoding="utf-8")
    code, res = run_script("check_kb", ["--target", "review"])
    assert code == 1
    f = findings(res, "kb_note_incomplete")
    assert len(f) == 1 and "与本文主张的关系" in f[0]["message"]
    assert [g["gap_id"] for g in res["gaps"]] == ["kb_note_missing:ke2017"]


# ——————————————————————————— kb_provenance_missing ———————————————————————————

def test_valid_meta_has_no_provenance_finding(proj):
    complete_kb(proj)
    assert findings(run_script("check_kb")[1], "kb_provenance_missing") == []


@pytest.mark.parametrize("mutate, why", [
    (lambda d: (d / "meta.json").unlink(), "meta.json"),
    (lambda d: (d / "meta.json").write_text("{坏", encoding="utf-8"), "JSON"),
    (lambda d: _meta(d, source_url=""), "source_url"),
    (lambda d: _meta(d, drop="retrieved_on"), "retrieved_on"),
    (lambda d: (d / "abstract.txt").write_text("被改过的摘要", encoding="utf-8"), "sha256"),
    (lambda d: _meta(d, stored_files={}), "abstract.txt"),
    (lambda d: _meta(d, stored_files={"abstract.txt": "0" * 64, "extra.pdf": "1" * 64}), "extra.pdf"),
])
def test_provenance_problems_block(proj, mutate, why):
    complete_kb(proj)
    mutate(proj / "bib" / "kb" / "ke2017")
    code, res = run_script("check_kb")
    assert code == 2
    f = findings(res, "kb_provenance_missing")
    assert f and all(x["extra"]["key"] == "ke2017" for x in f)
    assert any(why in x["message"] for x in f), [x["message"] for x in f]


def _meta(d, drop=None, **kw):
    meta = read_json(d / "meta.json")
    if drop:
        meta.pop(drop)
    meta.update(kw)
    write_json(d / "meta.json", meta)


def test_kb_entry_not_in_refs_bib_is_still_checked_for_provenance(proj):
    write_kb_entry(proj, "extra_work", doi="10.1/extra")
    (proj / "bib" / "kb" / "extra_work" / "meta.json").unlink()
    code, res = run_script("check_kb")
    assert code == 2 and findings(res, "kb_provenance_missing")[0]["extra"]["key"] == "extra_work"


# ——————————————————————————— kb_fulltext_without_license ———————————————————————————

def test_fulltext_with_open_license_is_fine(proj):
    complete_kb(proj)
    write_kb_entry(proj, "ke2017", doi=None, fulltext="full body", license="https://creativecommons.org/licenses/by/4.0/",
                   fulltext_allowed=True, basis={"kind": "open_license", "detail": "CC BY 4.0（NeurIPS 页面）"})
    write_kb_entry(proj, "csg2026", doi=None, fulltext="赛题说明全文", license="internal-material",
                   fulltext_allowed=True, basis={"kind": "user_supplied", "detail": "用户自备 PDF：bib/materials/csg.pdf"},
                   source_url="file:bib/materials/csg.pdf")
    assert findings(run_script("check_kb")[1], "kb_fulltext_without_license") == []


@pytest.mark.parametrize("kw", [
    dict(fulltext_allowed=False),
    dict(fulltext_allowed=True, basis={"kind": "open_license", "detail": "以为是开放的"}),
    dict(fulltext_allowed=True, basis={"kind": "user_supplied", "detail": ""}),
    dict(fulltext_allowed=True, basis={"kind": "not_allowed", "detail": "x"}),
])
def test_fulltext_without_license_blocks(proj, kw):
    complete_kb(proj)
    write_kb_entry(proj, "ke2017", doi=None, fulltext="full body",
                   license="https://www.elsevier.com/tdm/userlicense/1.0/", **kw)
    code, res = run_script("check_kb")
    assert code == 2
    assert [f["extra"]["key"] for f in findings(res, "kb_fulltext_without_license")] == ["ke2017"]


def test_fulltext_file_without_meta_record_blocks(proj):
    complete_kb(proj)
    (proj / "bib" / "kb" / "ke2017" / "fulltext.txt").write_text("偷偷放进来的全文", encoding="utf-8")
    code, res = run_script("check_kb")
    assert code == 2
    assert findings(res, "kb_fulltext_without_license") and findings(res, "kb_provenance_missing")


# ——————————————————————————— 可引句 ———————————————————————————

def test_quote_of_fifteen_words_is_fine_sixteen_blocks(proj):
    complete_kb(proj)
    fifteen = " ".join(["word"] * 15)
    p = proj / "bib" / "kb" / "ke2017" / "notes.md"
    p.write_text(full_notes("ke2017", quotes=[f'- "{fifteen}" (p.2)']), encoding="utf-8")
    assert findings(run_script("check_kb")[1], "kb_quote_too_long") == []
    p.write_text(full_notes("ke2017", quotes=[f'- "{fifteen} more" (p.2)']), encoding="utf-8")
    code, res = run_script("check_kb")
    assert code == 2
    f = findings(res, "kb_quote_too_long")
    assert len(f) == 1 and f[0]["extra"]["words"] == 16 and f[0]["file"] == "bib/kb/ke2017/notes.md"
    assert f[0]["line"] > 0


def test_malformed_quote_blocks(proj):
    complete_kb(proj)
    p = proj / "bib" / "kb" / "ke2017" / "notes.md"
    p.write_text(full_notes("ke2017", quotes=['- "a quote without any location"']), encoding="utf-8")
    code, res = run_script("check_kb")
    assert code == 2 and len(findings(res, "kb_quote_malformed")) == 1


# ——————————————————————————— bib_recent_share_low ———————————————————————————

def journals_without_profile(tmp_path, profile=None):
    """只含 TII/regular_paper/initial.json（+ 可选画像）的期刊目录：不受 W10-A 真画像影响。"""
    jdir = tmp_path / "journals"
    real = paths.journals_dir()
    (jdir / "TII" / "regular_paper").mkdir(parents=True)
    (jdir / "TII" / "regular_paper" / "initial.json").write_text(
        (real / "TII" / "regular_paper" / "initial.json").read_text(encoding="utf-8"), encoding="utf-8")
    if profile is not None:
        write_json(jdir / "TII" / "regular_paper" / "exemplar_profile.json", profile)
    return jdir


def test_recent_share_default_threshold(proj, monkeypatch, tmp_path):
    jdir = journals_without_profile(tmp_path)
    monkeypatch.setattr(paths, "journals_dir", lambda: jdir)
    complete_kb(proj)
    assert findings(run_script("check_kb")[1], "bib_recent_share_low") == []      # 2026 年：1/3 ≥ 0.3
    monkeypatch.setattr(load_script("check_kb"), "current_year", lambda: 2040)
    code, res = run_script("check_kb")
    f = findings(res, "bib_recent_share_low")
    assert code == 1 and len(f) == 1 and f[0]["severity"] == "warn"
    assert f[0]["extra"]["threshold"] == 0.3 and f[0]["extra"]["threshold_source"] == "default"


def test_recent_share_threshold_from_exemplar_profile(proj, tmp_path, monkeypatch):
    complete_kb(proj)
    jdir = journals_without_profile(tmp_path, {"version": 1, "thresholds": {"refs_recent_share_min": 0.5}})
    monkeypatch.setattr(paths, "journals_dir", lambda: jdir)
    code, res = run_script("check_kb")
    f = findings(res, "bib_recent_share_low")
    assert len(f) == 1 and f[0]["extra"]["threshold"] == 0.5
    assert f[0]["extra"]["threshold_source"].endswith("exemplar_profile.json")


def test_explicit_bib_threshold_wins_over_refs_threshold(proj, tmp_path, monkeypatch):
    complete_kb(proj)
    jdir = journals_without_profile(tmp_path, {"version": 1, "thresholds": {
        "refs_recent_share_min": 0.5, "bib_recent_share_min": 0.2, "recent_window_years": 5}})
    monkeypatch.setattr(paths, "journals_dir", lambda: jdir)
    assert findings(run_script("check_kb")[1], "bib_recent_share_low") == []      # 1/3 ≥ 0.2


def test_kb_entries_outside_refs_count_towards_recent_share(proj, monkeypatch):
    complete_kb(proj)
    monkeypatch.setattr(load_script("check_kb"), "current_year", lambda: 2040)
    for i in range(3):
        write_kb_entry(proj, f"new{i}", doi=f"10.1/new{i}", year=2039)
    assert findings(run_script("check_kb")[1], "bib_recent_share_low") == []      # 3/6 ≥ 0.3


# ——————————————————————————— candidates / queries ———————————————————————————

def cand(i, triage=None):
    c = {"id": f"doi:10.1/c{i}", "doi": f"10.1/c{i}", "arxiv_id": None, "title": f"Work {i}",
         "title_norm": f"work {i}", "year": 2024, "venue": None, "authors": [], "abstract": None, "oa_url": None,
         "license": None, "cited_by": None, "sources": ["crossref"], "queries": ["q1"], "retrieved_on": "2026-09-27"}
    if triage:
        c["triage"] = {"decision": triage, "reason": "测试", "by": "agent"}
    return c


def test_untriaged_candidates_warn(proj):
    complete_kb(proj)
    write_json(proj / "bib" / "candidates.json",
               {"version": 1, "candidates": [cand(1, "include"), cand(2), cand(3, "pending"), cand(4, "exclude")]})
    code, res = run_script("check_kb")
    f = findings(res, "candidates_untriaged")
    assert code == 1 and len(f) == 1 and f[0]["extra"]["count"] == 2
    assert f[0]["extra"]["ids"] == ["doi:10.1/c2", "doi:10.1/c3"]


def test_fully_triaged_candidates_are_quiet(proj):
    complete_kb(proj)
    write_json(proj / "bib" / "candidates.json",
               {"version": 1, "candidates": [cand(1, "include"), cand(2, "exclude")]})
    assert run_script("check_kb")[0] == 0


def test_invalid_candidates_and_queries_block(proj):
    complete_kb(proj)
    write_json(proj / "bib" / "candidates.json", {"version": 1, "candidates": [{"title": "no id"}]})
    write_json(proj / "bib" / "queries.json", {"version": 1, "queries": []})
    code, res = run_script("check_kb")
    assert code == 2 and "candidates_invalid" in rules(res) and "queries_invalid" in rules(res)


def test_check_kb_is_read_only(proj):
    complete_kb(proj)
    before = {p: p.read_bytes() for p in proj.rglob("*") if p.is_file()}
    run_script("check_kb", ["--target", "submission"])
    after = {p: p.read_bytes() for p in proj.rglob("*") if p.is_file()}
    assert before == after


def test_check_kb_json_passes_gate_schema(proj):
    from test_schemas import check

    code, res = run_script("check_kb")
    check("gate_result.schema.json", res)
    assert json.dumps(res)
