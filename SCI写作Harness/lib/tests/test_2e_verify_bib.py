"""2E · `verify_bib.py`（§6E-25·26 / §7E-13）：自动核定五条件 + 唯一性、DOI 冲突、网络故障保留状态、
不覆盖 DOI、只回填 DOI、`--offline` 不联网、DataCite 兜底、缓存与 User-Agent。

全部离线：夹具 `bib/cache/` 是真实 Crossref 响应（精简字段、结构不变）；要「联网」的测试给
`proj.http` 一个假函数（`e2_bib` 缺省禁网，任何真实请求都会让测试失败）。
"""
from __future__ import annotations

import copy
import json

import pytest

from tex_kit import bib as B

HYNDMAN_DOI_LINE = "  doi = {10.1016/j.ijforecast.2006.03.001},\n"


def status_of(proj, key):
    return proj.ver()["entries"][key]["identity"]["status"]


def drop_hyndman_doi(proj):
    text = proj.bib_text()
    assert HYNDMAN_DOI_LINE in text
    proj.write_bib(text.replace(HYNDMAN_DOI_LINE, ""))
    return proj.bib_text()


def search_env(proj):
    return proj.fixture_response("crossref_search_hyndman2006.json")


def put_search(proj, items):
    env = search_env(proj)
    resp = copy.deepcopy(env["response"])
    resp["message"]["items"] = items
    return proj.put_cache(env["url"], "crossref_search", resp)


def true_item(proj):
    return copy.deepcopy(search_env(proj)["response"]["message"]["items"][0])


# —— 离线基线 ——

def test_offline_baseline(e2_bib):
    proj = e2_bib()
    before = proj.bib_text()
    code, _ = proj.verify()
    assert code == 0 and proj.http_calls == []
    doc = proj.ver()
    assert B.schema_errors(doc, "bib_verification.schema.json") == []
    h = doc["entries"]["hyndman2006"]
    assert h["identity"]["status"] == "verified" and h["identity"]["method"] == "crossref"
    assert h["identity"]["matched"] == {"title_score": 1.0, "first_author_match": True, "year_match": True,
                                        "container_match": True, "container_identity_match": True,
                                        "type_match": True}
    env = json.loads((proj.root / "bib/cache" / B.cache_name(h["identity"]["source_url"])).read_text())
    assert h["identity"]["response_sha256"] == B.response_sha256(env["response"])
    assert h["identity"]["matcher_version"] == B.MATCHER_VERSION
    assert h["network"]["status"] == "ok"
    ke = doc["entries"]["ke2017"]["identity"]
    assert ke["status"] == "unverified" and len(ke["candidates"]) == 3        # 真实检索：无 ≥0.9 候选
    assert all(c["title_score"] < B.RECALL_THRESHOLD for c in ke["candidates"])
    csg = doc["entries"]["csg2026"]
    assert csg["identity"]["status"] == "unverified" and csg["identity"]["method"] is None
    assert csg["network"]["status"] == "not_attempted"
    assert proj.bib_text() == before                                             # 有 DOI 的不动、没核定的不动


def test_offline_without_cache_never_touches_network(e2_bib):
    proj = e2_bib()
    for p in (proj.root / "bib" / "cache").glob("*.json"):
        p.unlink()
    code, _ = proj.verify()
    assert code == 0 and proj.http_calls == []
    doc = proj.ver()
    assert {k: v["network"]["status"] for k, v in doc["entries"].items()} == \
        {"hyndman2006": "not_attempted", "ke2017": "not_attempted", "csg2026": "not_attempted"}
    assert {k: v["identity"]["status"] for k, v in doc["entries"].items()} == \
        {"hyndman2006": "unverified", "ke2017": "unverified", "csg2026": "unverified"}


# —— 无 DOI：检索自动核定 + 只回填 DOI ——

def test_search_unique_match_verifies_and_backfills_only_doi(e2_bib):
    proj = e2_bib()
    no_doi = drop_hyndman_doi(proj)
    proj.put_cache(search_env(proj)["url"], "crossref_search", search_env(proj)["response"])
    code, _ = proj.verify("--key", "hyndman2006")
    assert code == 0
    ident = proj.ver()["entries"]["hyndman2006"]["identity"]
    assert ident["status"] == "verified" and ident["doi"] == "10.1016/j.ijforecast.2006.03.001"
    assert ident["source_url"].startswith("https://api.crossref.org/works?query.bibliographic=")
    new = proj.bib_text()
    # 只多了一行 doi，其余字节原样
    assert new.replace("\n  doi = {10.1016/j.ijforecast.2006.03.001},", "", 1) == no_doi
    assert ident["entry_digest"] == B.entry_digest(B.parse_bib_text(new).by_key["hyndman2006"])
    code, res = proj.check()
    assert "hyndman2006" not in {f["extra"].get("key") for f in res["findings"]
                                  if f["rule"].startswith("identity")}


def _mut_title(it):
    it["title"] = ["A look at measures of forecast accuracy"]          # 0.9286：召回但 < 0.95


def _mut_author(it):
    it["author"][0]["family"], it["author"][1]["family"] = "Koehler", "Hyndman"


def _mut_year(it):
    for k in ("issued", "published", "published-print"):
        if k in it:
            it[k] = {"date-parts": [[2007, 1]]}


def _mut_type(it):
    it["type"] = "book-chapter"


def _mut_container(it):
    it["container-title"] = ["Journal of Forecasting"]
    it["short-container-title"] = ["J. Forecast."]


@pytest.mark.parametrize("mutate,why", [
    (_mut_title, "题名相似度"),
    (_mut_author, "首作者姓"),
    (_mut_year, "年份"),
    (_mut_type, "出版物类型"),
    (_mut_container, "出版物名"),
], ids=["title_0.92", "first_author", "year", "type", "container"])
def test_auto_verify_condition_counterexamples(e2_bib, mutate, why):
    """唯一候选但五条件之一不满足 → unverified + candidates，不回填 DOI。"""
    proj = e2_bib()
    no_doi = drop_hyndman_doi(proj)
    items = copy.deepcopy(search_env(proj)["response"]["message"]["items"])
    mutate(items[0])
    put_search(proj, items)
    code, _ = proj.verify("--key", "hyndman2006")
    assert code == 0
    ident = proj.ver()["entries"]["hyndman2006"]["identity"]
    assert ident["status"] == "unverified", ident
    assert len(ident["candidates"]) == 1 and why in ident["conflict_note"]
    assert proj.bib_text() == no_doi


def test_title_092_is_recalled_but_not_auto_verified(e2_bib):
    proj = e2_bib()
    drop_hyndman_doi(proj)
    it = true_item(proj)
    _mut_title(it)
    put_search(proj, [it])
    proj.verify("--key", "hyndman2006")
    cand = proj.ver()["entries"]["hyndman2006"]["identity"]["candidates"]
    assert B.RECALL_THRESHOLD <= cand[0]["title_score"] < B.AUTO_TITLE_THRESHOLD


def test_two_candidates_is_not_unique(e2_bib):
    proj = e2_bib()
    no_doi = drop_hyndman_doi(proj)
    dup = true_item(proj)
    dup["DOI"] = "10.9999/duplicate.2006.001"
    put_search(proj, [true_item(proj), dup])
    proj.verify("--key", "hyndman2006")
    ident = proj.ver()["entries"]["hyndman2006"]["identity"]
    assert ident["status"] == "unverified" and "不唯一" in ident["conflict_note"]
    assert {c["doi"] for c in ident["candidates"]} == {"10.1016/j.ijforecast.2006.03.001",
                                                       "10.9999/duplicate.2006.001"}
    assert proj.bib_text() == no_doi


# —— 有 DOI：元数据不符 → conflict，且 DOI 不被覆盖 ——

@pytest.mark.parametrize("edit,why", [
    (("Hyndman, Rob J. and Koehler, Anne B.", "Armstrong, J. Scott and Collopy, Fred"), "首作者姓"),
    (("Another look at measures of forecast accuracy", "Error measures for generalizing about forecasting methods"),
     "题名"),
    (("year = {2006}", "year = {1992}"), "年份"),
    (("International Journal of Forecasting", "Journal of Forecasting"), "出版物名"),
])
def test_doi_metadata_mismatch_is_conflict_and_doi_untouched(e2_bib, edit, why):
    proj = e2_bib()
    proj.write_bib(proj.bib_text().replace(*edit))
    before = proj.bib_text()
    code, _ = proj.verify("--key", "hyndman2006")
    assert code == 0
    ident = proj.ver()["entries"]["hyndman2006"]["identity"]
    assert ident["status"] == "conflict" and why in ident["conflict_note"]
    assert ident["doi"] == "10.1016/j.ijforecast.2006.03.001"
    assert proj.bib_text() == before


def test_existing_doi_never_replaced_by_search_result(e2_bib):
    """有 DOI 就只走 DOI 路径：即使缓存里有一条能「检索核定」出别的 DOI，也不碰 bib。"""
    proj = e2_bib()
    other = true_item(proj)
    other["DOI"] = "10.9999/other"
    put_search(proj, [other])
    before = proj.bib_text()
    proj.verify()
    ident = proj.ver()["entries"]["hyndman2006"]["identity"]
    assert ident["source_url"] == B.crossref_work_url("10.1016/j.ijforecast.2006.03.001")
    assert ident["doi"] == "10.1016/j.ijforecast.2006.03.001"
    assert proj.bib_text() == before


# —— 网络故障 ≠ 未命中：保留上次身份，网络状态独立记 ——

def test_network_error_keeps_previous_identity(e2_bib):
    proj = e2_bib().baseline()
    before = proj.ver()["entries"]
    seen_ua = []

    def down(url, *, headers, timeout):
        seen_ua.append(headers["User-Agent"])
        raise ConnectionError("simulated outage")

    proj.http = down
    code, _ = proj.run("verify_bib", "--refresh")
    assert code == 0 and proj.http_calls                                      # 确实尝试过联网
    assert all("mailto:bib-fixture@example.org" in ua for ua in seen_ua)
    after = proj.ver()["entries"]
    assert after["hyndman2006"]["identity"] == before["hyndman2006"]["identity"]
    assert after["hyndman2006"]["network"]["status"] == "network_error"
    assert after["ke2017"]["identity"] == before["ke2017"]["identity"]         # 人工确认有效：不重核
    code, res = proj.check()
    assert code == 1 and [f["rule"] for f in res["findings"]] == ["bib_network_error"]
    assert res["publication_eligible"] is True                                # warn 不影响资格


def test_network_error_without_previous_record_is_unverified(e2_bib):
    proj = e2_bib()
    proj.http = lambda url, **kw: (_ for _ in ()).throw(TimeoutError("timed out"))
    proj.run("verify_bib", "--refresh", "--key", "hyndman2006")
    rec = proj.ver()["entries"]["hyndman2006"]
    assert rec["identity"]["status"] == "unverified" and rec["network"]["status"] == "network_error"


@pytest.mark.parametrize("status", [500, 503, 429])
def test_http_5xx_is_network_error_not_miss(e2_bib, status):
    proj = e2_bib()
    proj.http = lambda url, **kw: (status, "busy")
    proj.run("verify_bib", "--refresh", "--key", "hyndman2006")
    rec = proj.ver()["entries"]["hyndman2006"]
    assert rec["network"]["status"] == "network_error" and f"HTTP {status}" in rec["network"]["detail"]
    assert rec["identity"]["status"] == "unverified" and rec["identity"]["method"] is None


def test_fetch_writes_cache_and_offline_reuses_it(e2_bib):
    proj = e2_bib()
    for p in (proj.root / "bib" / "cache").glob("*.json"):
        p.unlink()
    work = proj.fixture_response("crossref_search_hyndman2006.json")["response"]["message"]["items"][0]
    body = json.dumps({"status": "ok", "message-type": "work", "message-version": "1.0.0", "message": work})
    proj.http = lambda url, **kw: (200, body)
    code, _ = proj.run("verify_bib", "--key", "hyndman2006")
    assert code == 0 and status_of(proj, "hyndman2006") == "verified"
    cached = list((proj.root / "bib" / "cache").glob("*.json"))
    assert len(cached) == 1 and json.loads(cached[0].read_text())["kind"] == "crossref_work"
    proj.http = None
    proj.http_calls.clear()
    code, _ = proj.verify("--key", "hyndman2006")
    assert code == 0 and proj.http_calls == [] and status_of(proj, "hyndman2006") == "verified"


def test_online_requires_contact_email(e2_bib):
    proj = e2_bib()
    paper = proj.root / "config" / "paper.json"
    doc = json.loads(paper.read_text())
    doc.pop("contact_email")
    paper.write_text(json.dumps(doc, ensure_ascii=False))
    code, res = proj.run("verify_bib")
    assert code == 2 and "contact_email" in res["findings"][0]["message"]
    assert proj.http_calls == [] and not proj.ver_path.exists()
    assert proj.verify()[0] == 0                                               # 离线不需要邮箱


# —— DataCite 兜底 ——

ARXIV = """
@misc{doe2020,
  author = {Doe, Jane and Roe, Richard},
  title = {A Preprint About Load Forecasting},
  howpublished = {arXiv},
  year = {2020},
  url = {https://arxiv.org/abs/2001.00001},
  doi = {10.48550/arXiv.2001.00001},
}
"""
DATACITE = {"data": {"id": "10.48550/arxiv.2001.00001", "type": "dois", "attributes": {
    "doi": "10.48550/arxiv.2001.00001",
    "titles": [{"title": "A Preprint About Load Forecasting"}],
    "creators": [{"name": "Doe, Jane", "nameType": "Personal", "givenName": "Jane", "familyName": "Doe"},
                 {"name": "Roe, Richard", "nameType": "Personal", "givenName": "Richard", "familyName": "Roe"}],
    "publisher": "arXiv", "publicationYear": 2020,
    "types": {"resourceTypeGeneral": "Preprint", "bibtex": "misc"}}}}


def test_crossref_404_falls_back_to_datacite(e2_bib):
    proj = e2_bib()
    proj.write_bib(proj.bib_text() + ARXIV)

    def fake(url, **kw):
        if url.startswith(B.CROSSREF_API):
            return 404, "Resource not found."
        return 200, json.dumps(DATACITE)

    proj.http = fake
    code, _ = proj.run("verify_bib", "--key", "doe2020")
    assert code == 0
    ident = proj.ver()["entries"]["doe2020"]["identity"]
    assert (ident["status"], ident["method"]) == ("verified", "datacite")
    assert [u.split("/")[2] for u in proj.http_calls] == ["api.crossref.org", "api.datacite.org"]
    _, res = proj.check()                                   # 缓存里的 DataCite 响应能离线复核
    assert "doe2020" not in {f["extra"].get("key") for f in res["findings"] if f["rule"].startswith("identity")}


def test_doi_unknown_everywhere_is_conflict(e2_bib):
    proj = e2_bib()
    proj.write_bib(proj.bib_text() + ARXIV)
    proj.http = lambda url, **kw: (404, "Resource not found.")
    proj.run("verify_bib", "--key", "doe2020")
    ident = proj.ver()["entries"]["doe2020"]["identity"]
    assert ident["status"] == "conflict" and "都查不到" in ident["conflict_note"]


# —— 人工确认不被自动核验冲掉；坏 bib 拒绝 ——

def test_rerun_keeps_valid_manual_records(e2_bib):
    proj = e2_bib().baseline()
    before = proj.ver()["entries"]
    proj.verify()
    after = proj.ver()["entries"]
    for k in ("csg2026", "ke2017"):
        assert after[k] == before[k] and after[k]["identity"]["method"] == "manual"
    assert after["hyndman2006"]["claims_supported"] == before["hyndman2006"]["claims_supported"]


def test_refuses_bib_with_duplicate_key(e2_bib):
    proj = e2_bib()
    proj.write_bib(proj.bib_text() + "\n@article{ke2017, title={dup}, author={A}, journal={J}, year={2000}}\n")
    code, res = proj.verify()
    assert code == 2 and not proj.ver_path.exists()
    assert "重复" in res["findings"][0]["message"]
