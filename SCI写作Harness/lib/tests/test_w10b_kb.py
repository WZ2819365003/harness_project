"""W10-B · 知识库目录约定、notes.md 解析、`build_kb_index.py`、家族缓存（`kb_cache.py`）。

目录约定 `bib/kb/<key>/{meta.json, abstract.txt, fulltext.txt?, notes.md}`；
notes.md 固定七个标题：问题 / 方法 / 数据 / 指标 / 关键数字 / 与本文主张的关系 / 可引句；
可引句一行一条：`- "<≤ 15 词的原句>" (<页码或节号>)`。

家族缓存 `~/.sci_harness/kb/<sha256(doi)>/`（测试用 `SCI_HARNESS_KB_CACHE` 指到 tmp）：
项目内**复制** meta + abstract + notes，**软链** fulltext（缺省策略）。
"""
from __future__ import annotations

import json
import os

import pytest

from d2_helpers import run_script
from kb_kit import kb as K
from kb_kit import notes as N
from tex_kit import bib as B
from w10b_helpers import full_notes, read_json, sha256_text, write_kb_entry


# ——————————————————————————— notes.md ———————————————————————————

def test_count_words_english_and_cjk():
    assert N.count_words("the proposed methodology outperforms two benchmarks") == 6
    assert N.count_words("state-of-the-art GEFCom2014 3.5% error") == 4
    assert N.count_words("节假日效应") == 5                  # 每个汉字算一个词（偏严）


def test_parse_complete_notes():
    notes = N.parse_notes(full_notes("k1"))
    assert notes.complete and notes.missing == [] and notes.empty == []
    assert notes.present == list(N.REQUIRED_HEADINGS)
    assert [(q.location, q.words) for q in notes.quotes] == [("abstract", 10), ("p.3 §2", 5)]
    assert notes.malformed == []
    assert N.find_quote(notes, "p.3  §2") is notes.quotes[1]          # 定位按空白规范化后比
    assert N.find_quote(notes, "p.4") is None


def test_missing_and_empty_headings_make_notes_incomplete():
    text = full_notes("k1").replace("## 指标\npinball loss。\n", "").replace("GEFCom2014 负荷轨道。", "<!-- 待补 -->")
    notes = N.parse_notes(text)
    assert not notes.complete
    assert notes.missing == ["指标"] and notes.empty == ["数据"]


def test_malformed_quote_lines_are_reported():
    notes = N.parse_notes(full_notes("k1", quotes=['- "no location here"', "- p.3: not quoted", '- "ok" (p.1)']))
    assert [raw for _, raw in notes.malformed] == ['- "no location here"', "- p.3: not quoted"]
    assert [q.text for q in notes.quotes] == ["ok"]


def test_template_has_all_headings_and_is_incomplete_until_filled():
    t = N.template("k1", "Some title")
    notes = N.parse_notes(t)
    assert notes.present == list(N.REQUIRED_HEADINGS)
    assert not notes.complete                                          # 只有提示注释 = 空


# ——————————————————————————— 许可 ———————————————————————————

@pytest.mark.parametrize("lic, ok", [
    ("https://creativecommons.org/licenses/by/4.0/", True),
    ("http://creativecommons.org/licenses/by-nc-nd/4.0", True),
    ("CC-BY-4.0", True), ("cc0", True), ("CCBY", True), ("public-domain", True),
    ("https://www.elsevier.com/tdm/userlicense/1.0/", False),
    ("https://ieeexplore.ieee.org/Xplorehelp/downloads/license-information/IEEE.html", False),
    ("arXiv non-exclusive distribution license", False), (None, False), ("", False), ("unknown", False),
])
def test_is_open_license(lic, ok):
    assert K.is_open_license(lic) is ok


# ——————————————————————————— build_kb_index ———————————————————————————

def test_build_kb_index_summarises_entries(tmp_project):
    root = tmp_project("bib")
    write_kb_entry(root, "hyndman2006", doi="10.1016/j.ijforecast.2006.03.001", title="Another look", year=2006)
    write_kb_entry(root, "ke2017", doi=None, notes=full_notes("ke2017").replace("## 关键数字\n", ""))
    code, res = run_script("build_kb_index")
    assert code == 0, res
    idx = read_json(root / "bib" / "kb_index.json")
    assert not B.schema_errors(idx, "kb_index.schema.json")
    assert list(idx["entries"]) == ["hyndman2006", "ke2017"]
    h = idx["entries"]["hyndman2006"]
    assert h["doi"] == "10.1016/j.ijforecast.2006.03.001" and h["year"] == 2006
    assert h["files"] == {"meta": True, "abstract": True, "fulltext": False, "notes": True}
    assert h["notes_complete"] is True and h["quote_count"] == 2
    assert h["notes_headings"] == list(N.REQUIRED_HEADINGS)
    k = idx["entries"]["ke2017"]
    assert k["notes_complete"] is False and "关键数字" not in k["notes_headings"]


def test_build_kb_index_on_empty_kb_writes_empty_index_and_is_deterministic(tmp_project):
    root = tmp_project("bib")
    assert run_script("build_kb_index")[0] == 0
    first = (root / "bib" / "kb_index.json").read_bytes()
    assert json.loads(first)["entries"] == {}
    assert run_script("build_kb_index")[0] == 0
    assert (root / "bib" / "kb_index.json").read_bytes() == first     # 无时间戳：重跑逐字节相同


def test_build_kb_index_survives_broken_meta(tmp_project):
    root = tmp_project("bib")
    d = write_kb_entry(root, "k1")
    (d / "meta.json").write_text("{坏", encoding="utf-8")
    assert run_script("build_kb_index")[0] == 0                       # 判定归 check_kb，构建器只汇总
    e = read_json(root / "bib" / "kb_index.json")["entries"]["k1"]
    assert e["meta_valid"] is False and e["doi"] is None


# ——————————————————————————— 家族缓存 ———————————————————————————

@pytest.fixture
def cache(tmp_path, monkeypatch):
    c = tmp_path / "family_cache"
    monkeypatch.setenv("SCI_HARNESS_KB_CACHE", str(c))
    return c


def test_cache_dir_is_sha256_of_normalised_doi(cache):
    d1 = K.cache_dir_for("https://doi.org/10.1016/J.IJFORECAST.2006.03.001")
    assert d1 == cache / sha256_text("10.1016/j.ijforecast.2006.03.001")
    assert K.family_cache_root() == cache


def test_cache_root_defaults_to_home(monkeypatch):
    monkeypatch.delenv("SCI_HARNESS_KB_CACHE", raising=False)
    assert str(K.family_cache_root()) == os.path.expanduser("~/.sci_harness/kb")


def test_push_then_pull_copies_meta_abstract_notes_and_symlinks_fulltext(tmp_project, cache):
    src = tmp_project("bib", as_name="src")
    write_kb_entry(src, "wolpert", doi="10.1016/S0893-6080(05)80023-1", fulltext="full text body",
                   license="https://creativecommons.org/licenses/by/4.0/", fulltext_allowed=True,
                   basis={"kind": "open_license", "detail": "CC BY 4.0（出版社页面）"})
    code, res = run_script("kb_cache", ["--push", "wolpert"])
    assert code == 0, res
    cdir = K.cache_dir_for("10.1016/s0893-6080(05)80023-1")
    assert sorted(p.name for p in cdir.iterdir()) == ["abstract.txt", "fulltext.txt", "meta.json", "notes.md"]

    dst = tmp_project("bib", as_name="dst")
    code, res = run_script("kb_cache", ["--pull", "wolpert2", "--doi", "10.1016/S0893-6080(05)80023-1"])
    assert code == 0, res
    d = dst / "bib" / "kb" / "wolpert2"
    for name in ("meta.json", "abstract.txt", "notes.md"):
        assert (d / name).is_file() and not (d / name).is_symlink()    # 复制：项目可以改自己的 notes
    assert (d / "fulltext.txt").is_symlink()
    assert os.path.realpath(d / "fulltext.txt") == os.path.realpath(cdir / "fulltext.txt")
    assert read_json(d / "meta.json")["key"] == "wolpert2"             # 键随项目
    res = run_script("check_kb")[1]                                   # 拉下来的条目自身合规
    assert not [f for f in res["findings"]
                if f["rule"] in ("kb_provenance_missing", "kb_fulltext_without_license")], res


def test_push_refuses_without_doi_or_meta(tmp_project, cache):
    root = tmp_project("bib")
    write_kb_entry(root, "nodoi", doi=None)
    code, res = run_script("kb_cache", ["--push", "nodoi"])
    assert code == 2 and res["execution_status"] == "error"
    code, res = run_script("kb_cache", ["--pull", "x", "--doi", "10.1/none"])
    assert code == 2                                                   # 缓存里没有


def test_pull_refuses_to_overwrite_existing_entry(tmp_project, cache):
    root = tmp_project("bib")
    write_kb_entry(root, "k1", doi="10.1/k1")
    assert run_script("kb_cache", ["--push", "k1"])[0] == 0
    code, res = run_script("kb_cache", ["--pull", "k1", "--doi", "10.1/k1"])
    assert code == 2                                                   # 已存在：不覆盖项目里的笔记


def test_pull_copy_fulltext_option(tmp_project, cache):
    src = tmp_project("bib", as_name="src")
    write_kb_entry(src, "k1", doi="10.1/k1", fulltext="body", license="CC-BY-4.0", fulltext_allowed=True,
                   basis={"kind": "open_license", "detail": "CC BY"})
    assert run_script("kb_cache", ["--push", "k1"])[0] == 0
    dst = tmp_project("bib", as_name="dst")
    assert run_script("kb_cache", ["--pull", "k1", "--doi", "10.1/k1", "--copy-fulltext"])[0] == 0
    f = dst / "bib" / "kb" / "k1" / "fulltext.txt"
    assert f.is_file() and not f.is_symlink()
