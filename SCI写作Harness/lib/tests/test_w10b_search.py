"""W10-B · `search_literature.py` 与 `kb_kit.literature`（录制响应夹具，**不联网**）。

| 钉住什么 | 反例 |
|---|---|
| 四个源的响应都能解析成同一形的记录（DOI 小写、题名归一、arXiv 去版本号） | 同一篇在两个源里被当成两篇 |
| 去重：DOI → arXiv id → 题名归一；两边 DOI 不同的同名文章**不**合并 | 「A tutorial review」之类的通用题名把两篇并成一篇 |
| 合并**永不覆盖** `triage`（include/exclude/pending、reason、by）与 `kb_key` | 重跑一次检索，人/代理做过的筛选全没了 |
| 源不可用（503/429/超时/连接失败）→ 退避重试 → 仍不行记 `source_unavailable` **warn**，不是执行错误 | OpenAlex 一挂整次检索退 2，其他源的结果也不落盘 |
| Semantic Scholar 只在有 `S2_API_KEY` 时查 | 无 key 也去打，吃 429 |
| 限速与退避走注入的 `sleep`/时钟（arXiv 两次请求间隔 ≥ 3 s） | 测试真睡；或连打 arXiv 被封 |
| 输出过 `candidates.schema.json`，同样输入重跑逐字节相同 | — |
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from d2_helpers import load_script, rules, run_script
from kb_kit import literature as L
from tex_kit import bib as B
from w10b_helpers import LIT, FakeHttp, read_json, write_json

EMPTY_ATOM = ('<?xml version="1.0" encoding="UTF-8"?>\n'
              '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">'
              '<opensearch:totalResults>0</opensearch:totalResults></feed>')


# ——————————————————————————— 解析 ———————————————————————————

def test_parse_crossref_records():
    recs = L.parse_crossref(json.loads((LIT / "crossref_q1.json").read_text(encoding="utf-8")))
    assert len(recs) == 3
    first = recs[0]
    assert first["doi"] == "10.21203/rs.3.rs-8714881/v1"
    assert first["year"] == 2026
    assert first["license"] == "https://creativecommons.org/licenses/by/4.0/"
    assert first["abstract"] and "<jats:" not in first["abstract"]
    assert first["cited_by"] == 1
    third = recs[2]
    assert third["venue"] == "JOURNAL OF TECHNOLOGY & INNOVATION"          # HTML 实体已还原
    assert all(r["source"] == "crossref" for r in recs)
    assert all(r["doi"] == (r["doi"] or "").lower() for r in recs)


def test_parse_arxiv_records():
    recs = L.parse_arxiv((LIT / "arxiv_q1.xml").read_text(encoding="utf-8"))
    assert [r["arxiv_id"] for r in recs] == ["1603.01376", "1809.03561", "2310.15662"]
    assert recs[0]["doi"] == "10.1016/j.ijforecast.2016.01.001"
    assert recs[2]["doi"] is None
    assert recs[0]["oa_url"] == "https://arxiv.org/abs/1603.01376"
    assert recs[0]["license"] is None                                     # arXiv API 不给许可：未知 ≠ 开放
    assert recs[0]["year"] == 2016 and recs[0]["authors"]
    assert L.parse_arxiv(EMPTY_ATOM) == []


def test_parse_openalex_records_and_abstract_reconstruction():
    recs = L.parse_openalex(json.loads((LIT / "openalex_q2.json").read_text(encoding="utf-8")))
    assert len(recs) == 1
    r = recs[0]
    assert r["doi"] == "10.1016/j.ijforecast.2015.11.011"
    assert r["venue"] == "International Journal of Forecasting"
    assert r["year"] == 2016 and r["cited_by"] == 1394
    assert r["oa_url"] is None and r["abstract"] is None
    inv = {"Load": [0], "forecasting": [1, 4], "is": [2], "hard;": [3]}
    assert L.openalex_abstract(inv) == "Load forecasting is hard; forecasting"


def test_parse_s2_records():
    recs = L.parse_s2(json.loads((LIT / "s2_q1.json").read_text(encoding="utf-8")))
    assert recs[1]["doi"] == "10.9999/fixture.s2.0002"                    # DOI 一律小写
    assert recs[1]["oa_url"] == "https://example.org/fixture.pdf" and recs[1]["license"] == "CCBY"
    assert recs[0]["doi"] is None and recs[0]["cited_by"] == 3


def test_normalize_title_ignores_case_punctuation_and_accents():
    a = L.normalize_title("Interactive Generalized Additive Model and Its Applications in Electric Load Forecasting")
    b = L.normalize_title("Interactive generalized additive model and its applications in electric load forecasting.")
    assert a == b
    assert L.normalize_title("Bergmeir & Benítez: <i>Cross</i>-validation") == L.normalize_title("bergmeir benitez cross validation")


def test_merge_never_merges_same_title_with_different_dois():
    doc, _ = L.merge_candidates(None, [
        ("q1", {"source": "crossref", "doi": "10.1/a", "arxiv_id": None, "title": "A tutorial review", "year": 2016,
                "venue": None, "authors": [], "abstract": None, "oa_url": None, "license": None, "cited_by": 1}),
        ("q1", {"source": "crossref", "doi": "10.1/b", "arxiv_id": None, "title": "A Tutorial Review.", "year": 1983,
                "venue": None, "authors": [], "abstract": None, "oa_url": None, "license": None, "cited_by": 2}),
    ], retrieved_on="2026-09-27")
    assert [c["doi"] for c in doc["candidates"]] == ["10.1/a", "10.1/b"]


# ——————————————————————————— 脚本（假网络）———————————————————————————

@pytest.fixture
def proj(tmp_project):
    root = tmp_project("bib")
    write_json(root / "bib" / "queries.json", read_json(LIT / "queries.json"))
    return root


class Clock:
    """假时钟：`sleep(s)` 推进时间并记下来——限速与退避都不真睡。"""

    def __init__(self) -> None:
        self.t = 1000.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.slept.append(round(s, 3))
        self.t += s


@pytest.fixture
def net(monkeypatch):
    """装假网络与假时钟；返回 `install(routes)`。"""
    mod = load_script("search_literature")
    clock = Clock()
    monkeypatch.setattr(mod, "monotonic", clock.monotonic)
    monkeypatch.setattr(mod, "sleep", clock.sleep)
    monkeypatch.setattr(mod, "today", lambda: "2026-09-27")
    monkeypatch.delenv("S2_API_KEY", raising=False)
    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)

    def install(routes):
        fake = FakeHttp(routes)
        monkeypatch.setattr(mod, "http_get", fake)
        fake.clock = clock
        return fake

    return install


def base_routes(openalex_q2=(503, "openalex_503.json")):
    return [
        ("api.crossref.org/works?query=lunar", (200, "crossref_q1.json")),
        ("api.crossref.org/works?query=probabilistic", (200, "crossref_q2.json")),
        ("export.arxiv.org/api/query?search_query=all%3Alunar", (200, "arxiv_q1.xml")),
        ("export.arxiv.org/api/query?search_query=all%3Aprobabilistic", (200, EMPTY_ATOM)),
        ("api.openalex.org/works?search=lunar", (503, "openalex_503.json")),
        ("api.openalex.org/works?search=probabilistic", openalex_q2),
    ]


def candidates(root: Path) -> list[dict]:
    return read_json(root / "bib" / "candidates.json")["candidates"]


def by_doi(root: Path, doi: str) -> dict:
    hits = [c for c in candidates(root) if c.get("doi") == doi]
    assert len(hits) == 1, (doi, hits)
    return hits[0]


def test_search_writes_deduped_candidates_and_openalex_outage_is_warn(proj, net):
    fake = net(base_routes())
    code, res = run_script("search_literature", ["--sources", "crossref,arxiv,openalex", "--mailto", "x@example.org"])
    assert code == 1, res                                     # warn，不是执行错误
    assert res["execution_status"] == "ok"
    unavailable = [f for f in res["findings"] if f["rule"] == "source_unavailable"]
    assert {(f["extra"]["source"], f["extra"]["query_id"]) for f in unavailable} == {("openalex", "q1"), ("openalex", "q2")}
    # 503 → 退避重试：每条检索式 1 + 3 次
    assert len(fake.urls("api.openalex.org")) == 2 * 4
    doc = read_json(proj / "bib" / "candidates.json")
    assert not B.schema_errors(doc, "candidates.schema.json")
    # Crossref 3 + 2，arXiv 3；arXiv 的两条带 DOI，与 Crossref 不重合 → 8 条，全部可追溯到检索式
    assert len(doc["candidates"]) == 8
    assert all(c["queries"] and c["sources"] and c["retrieved_on"] == "2026-09-27" for c in doc["candidates"])
    assert all("triage" not in c for c in doc["candidates"])


def test_doi_dedup_across_sources(proj, net):
    net(base_routes(openalex_q2=(200, "openalex_q2.json")))
    code, res = run_script("search_literature", ["--sources", "crossref,arxiv,openalex", "--mailto", "x@example.org"])
    assert code == 1                                          # q1 的 OpenAlex 仍是 503
    hong = by_doi(proj, "10.1016/j.ijforecast.2015.11.011")
    assert hong["sources"] == ["crossref", "openalex"] and hong["queries"] == ["q2"]
    assert hong["cited_by"] == 1394                           # 取两源较大者
    assert len(candidates(proj)) == 8


def test_rerun_preserves_triage_and_unseen_entries(proj, net):
    net(base_routes())
    run_script("search_literature", ["--sources", "crossref,arxiv", "--mailto", "x@example.org"])
    p = proj / "bib" / "candidates.json"
    doc = read_json(p)
    target = next(c for c in doc["candidates"] if c.get("doi") == "10.1016/j.ijforecast.2015.11.011")
    target["triage"] = {"decision": "include", "reason": "最接近工作：概率负荷预测综述", "by": "agent"}
    target["kb_key"] = "hong2016probabilistic"
    doc["candidates"].append({
        "id": "doi:10.5555/manual", "doi": "10.5555/manual", "arxiv_id": None, "title": "Manually added work",
        "title_norm": "manually added work", "year": 2020, "venue": None, "authors": [], "abstract": None,
        "oa_url": None, "license": None, "cited_by": None, "sources": ["manual"], "queries": ["manual"],
        "retrieved_on": "2026-09-20", "triage": {"decision": "exclude", "reason": "不相关", "by": "张三"}})
    write_json(p, doc)

    net(base_routes(openalex_q2=(200, "openalex_q2.json")))
    run_script("search_literature", ["--sources", "crossref,arxiv,openalex", "--mailto", "x@example.org"])
    hong = by_doi(proj, "10.1016/j.ijforecast.2015.11.011")
    assert hong["triage"] == {"decision": "include", "reason": "最接近工作：概率负荷预测综述", "by": "agent"}
    assert hong["kb_key"] == "hong2016probabilistic"
    assert hong["sources"] == ["crossref", "openalex"]
    manual = by_doi(proj, "10.5555/manual")
    assert manual["triage"]["decision"] == "exclude" and manual["retrieved_on"] == "2026-09-20"
    assert not B.schema_errors(read_json(p), "candidates.schema.json")


def test_s2_is_used_only_with_api_key(proj, net, monkeypatch):
    routes = base_routes() + [("api.semanticscholar.org", (200, "s2_q1.json"))]
    fake = net(routes)
    code, res = run_script("search_literature", ["--sources", "arxiv,s2", "--mailto", "x@example.org"])
    assert fake.urls("semanticscholar") == []
    assert any(f["rule"] == "source_unavailable" and f["extra"]["source"] == "s2" for f in res["findings"])

    monkeypatch.setenv("S2_API_KEY", "fixture-key")
    fake = net(base_routes() + [("api.semanticscholar.org", (200, "s2_q1.json"))])
    code, res = run_script("search_literature", ["--sources", "arxiv,s2", "--mailto", "x@example.org"])
    assert fake.urls("semanticscholar")
    assert all(h.get("x-api-key") == "fixture-key" for u, h in fake.calls if "semanticscholar" in u)
    # 与 arXiv 2310.15662 只能按题名归一去重（S2 那条没有 arXiv id、没有 DOI）
    gam = [c for c in candidates(proj) if c["title_norm"].startswith("interactive generalized additive model")]
    assert len(gam) == 1 and gam[0]["sources"] == ["arxiv", "s2"] and gam[0]["arxiv_id"] == "2310.15662"


def test_default_sources_skip_s2_without_key(proj, net):
    fake = net(base_routes())
    code, res = run_script("search_literature", ["--mailto", "x@example.org"])
    assert fake.urls("api.crossref.org") and fake.urls("export.arxiv.org") and fake.urls("api.openalex.org")
    assert fake.urls("semanticscholar") == []
    assert not any(f["extra"].get("source") == "s2" for f in res["findings"])


def test_mailto_goes_to_user_agent_and_polite_params(proj, net):
    fake = net(base_routes())
    run_script("search_literature", ["--sources", "crossref,openalex", "--mailto", "polite@example.org"])
    for u, h in fake.calls:
        assert "polite@example.org" in h["User-Agent"]
        assert "mailto=polite%40example.org" in u
    assert all("rows=10" in u for u in fake.urls("crossref"))


def test_mailto_defaults_to_contact_email_and_missing_is_warn(proj, net):
    fake = net(base_routes())
    run_script("search_literature", ["--sources", "crossref"])
    assert all("bib-fixture%40example.org" in u for u in fake.urls("crossref"))     # config/paper.json
    paper = read_json(proj / "config" / "paper.json")
    paper.pop("contact_email")
    write_json(proj / "config" / "paper.json", paper)
    net(base_routes())
    code, res = run_script("search_literature", ["--sources", "crossref"])
    assert "mailto_missing" in rules(res) and code == 1


def test_arxiv_requests_are_rate_limited(proj, net):
    fake = net(base_routes())
    run_script("search_literature", ["--sources", "arxiv", "--per-query", "3", "--mailto", "x@example.org"])
    assert len(fake.urls("export.arxiv.org")) == 2
    assert fake.clock.slept == [3.0]                         # 第二次 arXiv 请求前等满 3 s（假时钟，不真睡）
    assert all("max_results=3" in u for u in fake.urls("export.arxiv.org"))


def test_backoff_is_exponential_and_uses_injected_sleep(proj, net):
    fake = net(base_routes())
    run_script("search_literature", ["--sources", "openalex", "--mailto", "x@example.org"])
    # 两条检索式各 3 次重试后放弃；第二条的首个请求前还有 OpenAlex 的 0.2 s 限速间隔
    assert fake.clock.slept == [2.0, 4.0, 8.0, 0.2, 2.0, 4.0, 8.0]
    code, res = run_script("search_literature", ["--sources", "openalex", "--retries", "0", "--mailto", "x@example.org"])
    assert code == 1 and len(fake.urls("api.openalex.org")) == 8 + 2


def test_transport_exception_is_source_unavailable(proj, net):
    routes = [("api.crossref.org", (0, ConnectionError("连不上")))] + base_routes()
    net(routes)
    code, res = run_script("search_literature", ["--sources", "crossref,arxiv", "--mailto", "x@example.org"])
    assert code == 1 and res["execution_status"] == "ok"
    assert {f["extra"]["source"] for f in res["findings"] if f["rule"] == "source_unavailable"} == {"crossref"}
    assert len(candidates(proj)) == 3                        # arXiv 的结果照样落盘


def test_missing_or_invalid_queries_is_execution_error(proj, net):
    net(base_routes())
    (proj / "bib" / "queries.json").unlink()
    code, res = run_script("search_literature", ["--sources", "crossref"])
    assert code == 2 and res["execution_status"] == "error"
    write_json(proj / "bib" / "queries.json", {"version": 1, "queries": [{"id": "q 1", "text": ""}]})
    code, res = run_script("search_literature", ["--sources", "crossref"])
    assert code == 2 and "queries_invalid" in rules(res)
    assert not (proj / "bib" / "candidates.json").exists()


def test_unknown_source_is_rejected(proj, net):
    net(base_routes())
    code, res = run_script("search_literature", ["--sources", "crossref,google"])
    assert code == 2


def test_same_responses_give_identical_bytes(proj, net):
    net(base_routes())
    run_script("search_literature", ["--sources", "crossref,arxiv,openalex", "--mailto", "x@example.org"])
    first = (proj / "bib" / "candidates.json").read_bytes()
    net(base_routes())
    run_script("search_literature", ["--sources", "crossref,arxiv,openalex", "--mailto", "x@example.org"])
    assert (proj / "bib" / "candidates.json").read_bytes() == first
