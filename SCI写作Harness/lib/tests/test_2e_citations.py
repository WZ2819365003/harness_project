"""2E · `build_citation_candidates.py`（§7H-19）与 `check_citations.py`（S5；§6E-29 / §7G-18）。

候选清单：只含内容（section/行号/claim_digest/cite 键/是否带标记），**不含**缺口状态、J9 结论、时间戳；
同一正文逐字节可复现；不随审查记录或缺口变化——J9 通过不会改变自己的输入（第 4 轮阻断）。

check_citations 三条规则各一正一反：`cite_key_unknown`、`citation_claim_unsupported`、
`citation_support_unreviewed`（有效 J9 section 记录覆盖 `claim:<digest>` 且最新一条 pass → 视为已复核）。
"""
from __future__ import annotations

import json
import re

import pytest

from tex_kit import bib as B

TEX = "paper/sections/related_work.tex"
ALLOWED_CANDIDATE_KEYS = {"section", "file", "line", "claim_digest", "text", "cite_keys", "marked",
                          "bib_markers", "comparative_terms"}
FORBIDDEN = re.compile(r"status|verdict|gap|time|when|_at$|checked|record|review|eligible", re.I)


def rules(res):
    return [f["rule"] for f in res["findings"]]


def tex_path(proj):
    return proj.root / TEX


def edit_tex(proj, old, new):
    t = tex_path(proj).read_text(encoding="utf-8")
    assert old in t
    tex_path(proj).write_text(t.replace(old, new), encoding="utf-8")


def build(proj):
    code, _ = proj.run("build_citation_candidates")
    assert code == 0
    p = proj.root / "台账" / "citation_candidates.json"
    return p, json.loads(p.read_text(encoding="utf-8"))


def unmarked_digest(proj):
    _, doc = build(proj)
    [c] = [c for c in doc["candidates"] if not c["marked"]]
    return c["claim_digest"]


# —— build_citation_candidates ——

def test_candidates_content_only(e2_bib):
    proj = e2_bib()
    _, doc = build(proj)
    assert set(doc) == {"version", "generator", "lexicon_version", "lexicon", "candidates"}
    for c in doc["candidates"]:
        assert set(c) == ALLOWED_CANDIDATE_KEYS
        assert not [k for k in c if FORBIDDEN.search(k)]
    assert [(c["line"], c["marked"], c["cite_keys"], c["comparative_terms"]) for c in doc["candidates"]] == [
        (5, True, ["ke2017"], ["outperform"]),
        (6, False, ["ke2017", "csg2026"], ["unlike"]),
    ]
    assert doc["candidates"][0]["bib_markers"] == [{"key": "ke2017", "location": "p.3 §3"}]
    assert all(c["section"] == "related_work" and c["file"] == TEX for c in doc["candidates"])


def test_candidates_digest_matches_claim_normalization(e2_bib):
    proj = e2_bib()
    _, doc = build(proj)
    for c in doc["candidates"]:
        assert c["claim_digest"] == B.claim_digest(c["text"])


def test_candidates_deterministic_and_independent_of_review_state(e2_bib):
    proj = e2_bib().baseline()
    p, _ = build(proj)
    first = p.read_bytes()
    proj.add_review("section_rw_1", [unmarked_digest(proj)])            # J9 通过
    (proj.root / "台账" / "gaps.review.json").write_text('{"gaps": [{"gap_id": "x"}]}', encoding="utf-8")
    assert proj.citations("review")[0] == 0
    p, _ = build(proj)
    assert p.read_bytes() == first                                       # 输入不因 J9/缺口而变


def test_non_comparative_and_commented_sentences_are_not_candidates(e2_bib):
    proj = e2_bib()
    edit_tex(proj, "The scoring rule", "% Our method is the first to beat \\cite{ke2017}.\nThe scoring rule")
    _, doc = build(proj)
    assert [c["line"] for c in doc["candidates"]] == [5, 6]


# —— check_citations：基线 ——

def test_baseline_unreviewed_comparative_is_gap(e2_bib):
    proj = e2_bib().baseline()
    code, res = proj.citations("review")
    assert (code, rules(res)) == (1, ["citation_support_unreviewed"])
    assert [g["gap_id"] for g in res["gaps"]] == ["citation_support_unreviewed:related_work:6"]
    assert res["findings"][0]["severity"] == "gap" and res["publication_eligible"] is False
    code, res = proj.citations("submission")
    assert (code, rules(res)) == (2, ["citation_support_unreviewed"])
    assert res["findings"][0]["severity"] == "block"


def test_gate_is_read_only(e2_bib):
    proj = e2_bib().baseline()
    before = {p: p.read_bytes() for p in proj.root.rglob("*") if p.is_file()}
    proj.citations("review")
    proj.citations("submission")
    assert {p: p.read_bytes() for p in proj.root.rglob("*") if p.is_file()} == before


# —— cite_key_unknown ——

def test_cite_key_unknown_blocks(e2_bib):
    proj = e2_bib().baseline()
    edit_tex(proj, "\\cite{hyndman2006}", "\\cite{hyndman2006,nosuch2020}")
    code, res = proj.citations("review")
    assert code == 2 and "cite_key_unknown" in rules(res)
    f = next(f for f in res["findings"] if f["rule"] == "cite_key_unknown")
    assert (f["file"], f["line"], f["extra"]["key"]) == (TEX, 4, "nosuch2020")


def test_known_keys_and_commented_cites_pass(e2_bib):
    proj = e2_bib().baseline()
    edit_tex(proj, "The scoring rule", "% \\cite{nosuch2020} in a comment is ignored\nThe scoring rule")
    assert "cite_key_unknown" not in rules(proj.citations("review")[1])


# —— citation_claim_unsupported ——

def test_marked_claim_with_support_passes(e2_bib):
    proj = e2_bib().baseline()
    assert "citation_claim_unsupported" not in rules(proj.citations("review")[1])


@pytest.mark.parametrize("old,new", [
    ("in training speed on large tabular data.", "in accuracy on every benchmark."),   # 改句子 → 摘要变
    ("% [bib:ke2017 p.3 §3]", "% [bib:ke2017 p.4 §4]"),                                 # 换定位
    ("% [bib:ke2017 p.3 §3]", "% [bib:nosuch2020 p.3 §3]"),                             # 键不在 bib
])
def test_marked_claim_without_support_blocks(e2_bib, old, new):
    proj = e2_bib().baseline()
    edit_tex(proj, old, new)
    code, res = proj.citations("review")
    assert code == 2 and "citation_claim_unsupported" in rules(res)
    f = next(f for f in res["findings"] if f["rule"] == "citation_claim_unsupported")
    assert (f["file"], f["line"]) == (TEX, 5)


def test_marked_claim_support_removed_blocks(e2_bib):
    proj = e2_bib().baseline()
    doc = proj.ver()
    doc["entries"]["ke2017"]["claims_supported"] = [
        c for c in doc["entries"]["ke2017"]["claims_supported"] if c["claim_text"].startswith("|")]
    proj.write_ver(doc)
    assert "citation_claim_unsupported" in rules(proj.citations("submission")[1])


# —— citation_support_unreviewed 与 J9 section 记录 ——

@pytest.mark.parametrize("target", ["review", "submission"])
def test_valid_j9_pass_record_closes_gap(e2_bib, target):
    proj = e2_bib().baseline()
    proj.add_review("section_rw_1", [unmarked_digest(proj)])
    code, res = proj.citations(target)
    assert (code, rules(res), res["gaps"]) == (0, [], [])


@pytest.mark.parametrize("kwargs", [
    dict(status="invalidated"),
    dict(status="superseded"),
    dict(verdict="needs_fix"),
    dict(items=("J2",)),                       # 记录里没有 J9
], ids=["invalidated", "superseded", "needs_fix", "no_J9"])
def test_non_covering_records_keep_gap(e2_bib, kwargs):
    proj = e2_bib().baseline()
    proj.add_review("section_rw_1", [unmarked_digest(proj)], **kwargs)
    code, res = proj.citations("review")
    assert (code, rules(res)) == (1, ["citation_support_unreviewed"])


def test_record_for_other_digest_does_not_cover(e2_bib):
    proj = e2_bib().baseline()
    proj.add_review("section_rw_1", ["e" * 64])
    assert rules(proj.citations("review")[1]) == ["citation_support_unreviewed"]


def test_latest_record_wins_no_cherry_picking(e2_bib):
    proj = e2_bib().baseline()
    d = unmarked_digest(proj)
    proj.add_review("section_old", [d], verdict="pass", when="2026-09-23T10:00:00+08:00")
    proj.add_review("section_new", [d], verdict="needs_fix", when="2026-09-23T11:00:00+08:00")
    res = proj.citations("review")[1]
    assert rules(res) == ["citation_support_unreviewed"] and "needs_fix" in res["findings"][0]["message"]
    proj.add_review("section_newest", [d], verdict="pass", when="2026-09-23T12:00:00+08:00")
    assert proj.citations("review")[0] == 0


def test_schema_invalid_record_is_ignored(e2_bib):
    proj = e2_bib().baseline()
    p = proj.add_review("section_rw_1", [unmarked_digest(proj)])
    rec = json.loads(p.read_text())
    del rec["packet_fingerprint"]
    p.write_text(json.dumps(rec))
    assert rules(proj.citations("review")[1]) == ["citation_support_unreviewed"]


def test_editing_reviewed_sentence_reopens_gap(e2_bib):
    proj = e2_bib().baseline()
    proj.add_review("section_rw_1", [unmarked_digest(proj)])
    edit_tex(proj, "our training objective is aligned", "our objective is uniquely aligned")
    assert rules(proj.citations("review")[1]) == ["citation_support_unreviewed"]


def test_marking_the_sentence_moves_it_to_claim_support(e2_bib):
    """给比较句加 [bib:] 标记：不再是「未复核」缺口，而是必须有 claims_supported（没有 → block）。"""
    proj = e2_bib().baseline()
    edit_tex(proj, "competition score \\cite{csg2026}.", "competition score \\cite{csg2026}. % [bib:ke2017 p.3 §3]")
    code, res = proj.citations("review")
    assert (code, rules(res)) == (2, ["citation_claim_unsupported"])


# —— unused_entry ——

def test_unused_entry_warns(e2_bib):
    proj = e2_bib().baseline()
    proj.add_review("section_rw_1", [unmarked_digest(proj)])
    edit_tex(proj, "The scoring rule, including the asymmetric penalty, is defined by the organizer \\cite{csg2026}.",
             "The scoring rule is defined by the organizer.")
    edit_tex(proj, "aligned with the competition score \\cite{csg2026}.", "aligned with the competition score.")
    proj.add_review("section_rw_2", [unmarked_digest(proj)])
    code, res = proj.citations("review")
    assert (code, rules(res), res["publication_eligible"]) == (1, ["unused_entry"], True)
    assert res["findings"][0]["extra"]["key"] == "csg2026"
    edit_tex(proj, "The scoring rule is defined", "\\nocite{*}The scoring rule is defined")
    assert proj.citations("review")[0] == 0
