"""W10-B · 新 schema：`queries` / `candidates` / `kb_meta` / `kb_index`（正反都要有）。"""
from __future__ import annotations

import copy
import json

import pytest

from test_schemas import SCHEMA_FILES, check, refute
from w10b_helpers import LIT, read_json

NEW = ("queries.schema.json", "candidates.schema.json", "kb_meta.schema.json", "kb_index.schema.json")


def test_new_schemas_are_registered():
    assert set(NEW) <= set(SCHEMA_FILES)


# ——————————————————————————— queries ———————————————————————————

def test_queries_fixture_validates():
    check("queries.schema.json", read_json(LIT / "queries.json"))


@pytest.mark.parametrize("mutate", [
    lambda d: d.update(queries=[]),
    lambda d: d["queries"][0].update(id="q 1"),
    lambda d: d["queries"][0].update(text=""),
    lambda d: d["queries"][0].update(sources=["google"]),
    lambda d: d["queries"][0].update(surprise=1),
    lambda d: d.pop("version"),
])
def test_bad_queries_rejected(mutate):
    d = read_json(LIT / "queries.json")
    mutate(d)
    refute("queries.schema.json", d)


# ——————————————————————————— candidates ———————————————————————————

CAND = {"id": "doi:10.1/x", "doi": "10.1/x", "arxiv_id": None, "title": "X", "title_norm": "x", "year": 2024,
        "venue": None, "authors": ["A. B"], "abstract": None, "oa_url": None, "license": None, "cited_by": 3,
        "sources": ["crossref"], "queries": ["q1"], "retrieved_on": "2026-09-27"}


def test_candidate_with_and_without_triage_validates():
    check("candidates.schema.json", {"version": 1, "candidates": [CAND]})
    tri = {**CAND, "triage": {"decision": "include", "reason": "最接近工作", "by": "agent"}, "kb_key": "x2024"}
    check("candidates.schema.json", {"version": 1, "generator": "search_literature.py", "candidates": [tri]})


@pytest.mark.parametrize("mutate", [
    lambda c: c.update(doi="10.1/UPPER"),
    lambda c: c.update(sources=[]),
    lambda c: c.update(sources=["google"]),
    lambda c: c.update(queries=[]),
    lambda c: c.update(retrieved_on="昨天"),
    lambda c: c.update(triage={"decision": "maybe", "reason": "", "by": "x"}),
    lambda c: c.update(triage={"decision": "include"}),
    lambda c: c.pop("title"),
    lambda c: c.update(extra=1),
])
def test_bad_candidates_rejected(mutate):
    c = copy.deepcopy(CAND)
    mutate(c)
    refute("candidates.schema.json", {"version": 1, "candidates": [c]})


# ——————————————————————————— kb_meta ———————————————————————————

META = {"version": 1, "key": "ke2017", "doi": None, "title": "LightGBM", "year": 2017, "venue": "NeurIPS",
        "source_url": "https://papers.nips.cc/paper/6907", "license": "unknown", "retrieved_on": "2026-09-27",
        "stored_files": {"abstract.txt": "0" * 64},
        "fulltext_allowed": False, "fulltext_basis": {"kind": "not_allowed", "detail": "许可未知：只存摘要"}}


def test_kb_meta_validates():
    check("kb_meta.schema.json", META)
    ok = {**META, "stored_files": {"abstract.txt": "0" * 64, "fulltext.txt": "1" * 64}, "fulltext_allowed": True,
          "license": "https://creativecommons.org/licenses/by/4.0/",
          "fulltext_basis": {"kind": "open_license", "detail": "CC BY 4.0"}}
    check("kb_meta.schema.json", ok)


@pytest.mark.parametrize("mutate", [
    lambda m: m.pop("source_url"),
    lambda m: m.update(source_url=""),
    lambda m: m.pop("retrieved_on"),
    lambda m: m.pop("license"),
    lambda m: m.update(stored_files={"abstract.txt": "abc"}),
    lambda m: m.update(stored_files={"../escape.txt": "0" * 64}),
    lambda m: m.update(fulltext_basis={"kind": "because"}),
    lambda m: m.pop("fulltext_allowed"),
    lambda m: m.update(key="has space"),
])
def test_bad_kb_meta_rejected(mutate):
    m = copy.deepcopy(META)
    mutate(m)
    refute("kb_meta.schema.json", m)


# ——————————————————————————— kb_index ———————————————————————————

def test_kb_index_shape():
    idx = {"version": 1, "generator": "build_kb_index.py", "entries": {
        "ke2017": {"doi": None, "title": "LightGBM", "year": 2017, "venue": "NeurIPS", "license": "unknown",
                   "source_url": "https://papers.nips.cc/paper/6907", "retrieved_on": "2026-09-27",
                   "meta_valid": True, "fulltext_allowed": False, "fulltext_basis": "not_allowed",
                   "files": {"meta": True, "abstract": True, "fulltext": False, "notes": True},
                   "fulltext_link": None, "notes_headings": ["问题"], "notes_complete": False, "quote_count": 0}}}
    check("kb_index.schema.json", idx)
    bad = json.loads(json.dumps(idx))
    bad["entries"]["ke2017"]["quote_count"] = -1
    refute("kb_index.schema.json", bad)
