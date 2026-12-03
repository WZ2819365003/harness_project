"""W10-D · `support_from_kb` 带可引句原文（`quote`），两道闸核它逐字成立。

起因：`support_from_kb` 只有 `{key, location, quote_sha256}`，复核人看不到那一句原文，也核不了它是不是摘要里的原句。

约定（W10-D）：

- `bib_verification.schema.json`：`support_from_kb.quote` **必填**（非空字符串；≤ 15 词由闸按
  `kb_kit.notes.count_words` 口径核），与 `location`、`quote_sha256` 并列；
- `bib_confirm` 登记时写 `quote` = 笔记「可引句」里那一句；
- `check_bib`（S2）：记录的 `quote` 缺、与 `quote_sha256` 不符、超过 15 词 → `kb_quote_mismatch`（block）；
  那一句在笔记里没了/改了仍是 `kb_support_unbacked`（`quote_sha256` 把两者串起来：记录的原文 = 笔记那一句）；
- `check_kb`（S1_5）：笔记「可引句」必须逐字（只许空白差异）出现在存档的 `abstract.txt` / `fulltext.txt` 里
  → 否则 `kb_quote_mismatch`（block）。没有存档原文可核的（没存摘要/全文；或只存了摘要、句子定位在正文页码）不报；
- `bib_confirm --backfill-quotes [--dry-run]`：按 `quote_sha256` 从笔记回填旧记录缺的 `quote`，填不上的逐条报
  `kb_quote_unfilled`（warn）；`--dry-run` 一字不写。
"""
from __future__ import annotations

import copy
import io

import pytest

from core import protocol
from d2_helpers import load_script, run_script
from kb_kit import notes as N
from tex_kit import bib as B
from test_w10b_bib_kb import add_kb_line, kb_project, snapshot
from w10b_helpers import full_notes, read_json, write_json, write_kb_entry

QUOTE = "holiday effects are modelled explicitly"          # full_notes() 缺省第二句（p.3 §2）


def kb_claim(proj):
    claims = proj.ver()["entries"]["ke2017"]["claims_supported"]
    (c,) = [c for c in claims if c.get("support_from_kb")]
    return c


def edit_kb_claim(proj, fn):
    doc = proj.ver()
    for c in doc["entries"]["ke2017"]["claims_supported"]:
        if c.get("support_from_kb"):
            fn(c["support_from_kb"])
    proj.write_ver(doc)


@pytest.fixture
def confirmed(e2_bib):
    proj = kb_project(e2_bib)
    add_kb_line(proj)
    code, res = proj.confirm("ke2017")
    assert code == 0, res
    return proj


def rule_list(res):
    return [f["rule"] for f in res["findings"]]


# ——————————————————————————— schema ———————————————————————————

def _doc(sfk):
    claim = {"claim_text": "x", "claim_digest": "1" * 64, "location": "p.3 §3", "material_sha256": "2" * 64,
             "verified_by": {"person": "张明", "time": "2026-09-20"}, "support_from_kb": sfk}
    return {"version": 1, "entries": {"k": {"identity": {"status": "unverified", "method": None,
                                                         "entry_digest": "0" * 64, "matcher_version": "2e.1"},
                                            "claims_supported": [claim], "network": None}}}


def test_schema_requires_quote_in_support_from_kb():
    good = {"key": "ke2017", "location": "p.3 §2", "quote": QUOTE, "quote_sha256": N.quote_digest(QUOTE)}
    assert not B.schema_errors(_doc(good), "bib_verification.schema.json")
    no_quote = {k: v for k, v in good.items() if k != "quote"}
    errs = B.schema_errors(_doc(no_quote), "bib_verification.schema.json")
    assert errs and any("quote" in msg for _p, msg in errs)
    for bad in ({**good, "quote": ""}, {**good, "quote": None},
                {k: v for k, v in good.items() if k != "quote_sha256"}):
        assert B.schema_errors(_doc(bad), "bib_verification.schema.json"), bad


# ——————————————————————————— bib_confirm 写 quote ———————————————————————————

def test_bib_confirm_writes_quote_text(confirmed):
    s = kb_claim(confirmed)["support_from_kb"]
    assert s["quote"] == QUOTE and s["quote_sha256"] == N.quote_digest(QUOTE)
    assert not B.schema_errors(confirmed.ver(), "bib_verification.schema.json")
    assert confirmed.check("review")[0] == 0 and confirmed.check("submission")[0] == 0


# ——————————————————————————— check_bib：kb_quote_mismatch ———————————————————————————

def test_hand_edited_quote_is_kb_quote_mismatch(confirmed):
    edit_kb_claim(confirmed, lambda s: s.update(quote="holiday effects are modelled implicitly"))
    code, res = confirmed.check("review")
    assert code == 2 and rule_list(res) == ["kb_quote_mismatch"]
    f = res["findings"][0]
    assert f["severity"] == "block" and f["extra"]["key"] == "ke2017" and "quote_sha256" in f["message"]


def test_whitespace_only_difference_is_not_a_mismatch(confirmed):
    edit_kb_claim(confirmed, lambda s: s.update(quote="holiday  effects are\nmodelled explicitly "))
    assert confirmed.check("review")[0] == 0


def test_missing_quote_is_kb_quote_mismatch_pointing_to_backfill(confirmed):
    edit_kb_claim(confirmed, lambda s: s.pop("quote"))
    code, res = confirmed.check("review")
    assert code == 2 and rule_list(res) == ["kb_quote_mismatch"]      # schema 的「缺 quote」并进这一条
    assert "--backfill-quotes" in res["findings"][0]["message"]


def test_quote_over_fifteen_words_is_kb_quote_mismatch(confirmed):
    long = " ".join(["word"] * 16)
    edit_kb_claim(confirmed, lambda s: s.update(quote=long, quote_sha256=N.quote_digest(long)))
    code, res = confirmed.check("review")
    assert code == 2 and "kb_quote_mismatch" in rule_list(res)
    assert any("15" in f["message"] for f in res["findings"] if f["rule"] == "kb_quote_mismatch")


def test_changed_note_is_still_kb_support_unbacked_only(confirmed):
    notes = confirmed.root / "bib" / "kb" / "ke2017" / "notes.md"
    notes.write_text(full_notes("ke2017", quotes=['- "holiday effects are modelled implicitly" (p.3 §2)']),
                     encoding="utf-8")
    code, res = confirmed.check("review")
    assert code == 2 and rule_list(res) == ["kb_support_unbacked"]   # 记录自身一致：不重复报 kb_quote_mismatch


# ——————————————————————————— check_kb：可引句逐字在存档原文里 ———————————————————————————

@pytest.fixture
def kbproj(tmp_project, monkeypatch):
    root = tmp_project("bib")
    monkeypatch.setattr(load_script("check_kb"), "current_year", lambda: 2026)
    write_kb_entry(root, "hyndman2006", doi="10.1016/j.ijforecast.2006.03.001", title="Another look", year=2006)
    write_kb_entry(root, "ke2017", doi=None, title="LightGBM", year=2017)
    write_kb_entry(root, "csg2026", doi=None, title="赛题说明", year=2026, source_url="file:bib/materials/csg.pdf",
                   license="internal-material")
    return root


def mismatches(res):
    return [f for f in res["findings"] if f["rule"] == "kb_quote_mismatch"]


def test_check_kb_accepts_quotes_found_in_stored_abstract(kbproj):
    code, res = run_script("check_kb", ["--target", "review"])
    assert mismatches(res) == [] and code == 0, res


def test_check_kb_blocks_abstract_quote_not_in_stored_abstract(kbproj):
    write_kb_entry(kbproj, "ke2017", doi=None, title="LightGBM", year=2017,
                   abstract="We present a gradient boosting framework with two novel techniques.")
    code, res = run_script("check_kb", ["--target", "review"])
    assert code == 2
    (f,) = mismatches(res)
    assert f["severity"] == "block" and f["file"] == "bib/kb/ke2017/notes.md" and f["line"] > 0
    assert f["extra"]["key"] == "ke2017" and f["extra"]["location"] == "abstract"


def test_check_kb_whitespace_normalised_match_is_fine(kbproj):
    write_kb_entry(kbproj, "ke2017", doi=None, title="LightGBM", year=2017,
                   abstract="Results: the proposed   methodology\noutperforms two multiple linear\tregression "
                            "based benchmarks.")
    assert mismatches(run_script("check_kb")[1]) == []


def test_check_kb_page_quote_checked_against_fulltext_when_stored(kbproj):
    kw = dict(doi=None, title="LightGBM", year=2017, license="https://creativecommons.org/licenses/by/4.0/",
              fulltext_allowed=True, basis={"kind": "open_license", "detail": "CC BY 4.0"})
    write_kb_entry(kbproj, "ke2017", fulltext="Section 2. Here holiday effects are handled implicitly.", **kw)
    (f,) = mismatches(run_script("check_kb")[1])
    assert f["extra"]["location"] == "p.3 §2"
    write_kb_entry(kbproj, "ke2017", fulltext=f"Section 2. Here {QUOTE} in the model.", **kw)
    assert mismatches(run_script("check_kb")[1]) == []


def test_check_kb_does_not_flag_quotes_without_stored_source(kbproj):
    # 没存摘要/全文：无从核（不报）；只存摘要、句子定位在正文页码（p.3 §2）：同样不报——由复核人看笔记判断
    write_kb_entry(kbproj, "ke2017", doi=None, title="LightGBM", year=2017, abstract=None)
    assert mismatches(run_script("check_kb")[1]) == []


# ——————————————————————————— bib_confirm --backfill-quotes ———————————————————————————

def test_backfill_dry_run_reports_and_writes_nothing(confirmed, capsys):
    edit_kb_claim(confirmed, lambda s: s.pop("quote"))
    before = snapshot(confirmed)
    mod = load_script("bib_confirm")
    capsys.readouterr()
    code = protocol.gate_main(mod.main, ["--backfill-quotes", "--dry-run"], add_arguments=mod._add_arguments,
                              stream=io.StringIO())
    out = capsys.readouterr().out
    assert code == 0 and "would_fill=1" in out and "unfilled=0" in out
    assert snapshot(confirmed) == before


def test_backfill_fills_from_notes_by_sha(confirmed):
    edit_kb_claim(confirmed, lambda s: s.pop("quote"))
    assert confirmed.check("review")[0] == 2
    code, res = confirmed.run("bib_confirm", "--backfill-quotes")
    assert code == 0, res
    s = kb_claim(confirmed)["support_from_kb"]
    assert s["quote"] == QUOTE and N.quote_digest(s["quote"]) == s["quote_sha256"]
    assert confirmed.check("review")[0] == 0
    # 再跑一次：没有要填的，文件不动
    before = snapshot(confirmed)
    assert confirmed.run("bib_confirm", "--backfill-quotes")[0] == 0
    assert snapshot(confirmed) == before


def test_backfill_reports_entries_it_cannot_fill(confirmed):
    edit_kb_claim(confirmed, lambda s: s.pop("quote"))
    notes = confirmed.root / "bib" / "kb" / "ke2017" / "notes.md"
    notes.write_text(full_notes("ke2017", quotes=['- "holiday effects are modelled implicitly" (p.3 §2)']),
                     encoding="utf-8")
    code, res = confirmed.run("bib_confirm", "--backfill-quotes")
    assert code == 1
    (f,) = res["findings"]
    assert f["rule"] == "kb_quote_unfilled" and f["severity"] == "warn" and f["extra"]["key"] == "ke2017"
    assert "quote" not in kb_claim(confirmed)["support_from_kb"]


def test_backfill_function_counts(confirmed):
    edit_kb_claim(confirmed, lambda s: s.pop("quote"))
    mod = load_script("bib_confirm")
    doc = read_json(confirmed.ver_path)
    pristine = copy.deepcopy(doc)
    new, filled, unfilled = mod.backfill_quotes(doc, confirmed.root)
    assert [(x["entry"], x["kb_key"]) for x in filled] == [("ke2017", "ke2017")] and unfilled == []
    assert doc == pristine                                               # 不改传入的文档
    write_json(confirmed.ver_path, new)
    assert confirmed.check("review")[0] == 0


@pytest.mark.parametrize("argv", [
    ["--backfill-quotes", "--key", "ke2017"],
    ["--dry-run", "--key", "ke2017"],
    [],
])
def test_backfill_argument_combinations_are_refused(confirmed, argv):
    code, res = confirmed.run("bib_confirm", *argv)
    assert code == 2 and res["execution_status"] == "error"
