"""W10-B · 论断支持引知识库可引句（`claims_supported[].support_from_kb`）。

确认文件的论断块可多一行 `知识库: <KB 键> <可引句定位>`（别名 `kb:`）：

```text
论断: <正文那一句原样>
定位: p.3 §3
知识库: ke2017 p.3 §2          # 指向 bib/kb/ke2017/notes.md「可引句」里定位为 p.3 §2 的那一句
```

`bib_confirm` 登记为 `support_from_kb = {key, location, quote_sha256}`（找不到笔记或那一句 → 拒绝
`kb_support_unknown`，一字不写）；`check_bib` 复核（笔记没了、那一句改了或没了 → `kb_support_unbacked`
block；记录与确认文件不符 → `manual_record_unbacked`），并在人类可读输出里把它算作**超出题名层面**的支持。
"""
from __future__ import annotations

import io

from core import protocol
from d2_helpers import load_script
from tex_kit import bib as B
from w10b_helpers import full_notes, write_kb_entry

SENT = ("Gradient boosting libraries such as LightGBM \\cite{ke2017} outperform earlier implementations "
        "in training speed on large tabular data.")


def conf_path(proj, key):
    return proj.root / "bib" / "confirmations" / f"{key}.txt"


def add_kb_line(proj, line="知识库: ke2017 p.3 §2"):
    p = conf_path(proj, "ke2017")
    text = p.read_text(encoding="utf-8")
    anchor = f"论断: {SENT}\n定位: p.3 §3\n"
    assert anchor in text
    p.write_text(text.replace(anchor, anchor + line + "\n"), encoding="utf-8")


def kb_project(e2_bib):
    proj = e2_bib().baseline()
    write_kb_entry(proj.root, "ke2017", doi=None, title="LightGBM", year=2017)
    return proj


def snapshot(proj):
    return {p: p.read_bytes() for p in proj.root.rglob("*") if p.is_file()}


# ——————————————————————————— 确认文件解析 ———————————————————————————

def test_parse_confirmation_reads_kb_line():
    conf = B.parse_confirmation(
        "姓名: 张明\n日期: 2026-09-20\n材料: m.txt\n论断: x y z\n定位: p.3 §3\n知识库: ke2017  p.3 §2\n")
    assert conf.errors == []
    c = conf.claims[0]
    assert (c.kb_key, c.kb_location) == ("ke2017", "p.3 §2")
    plain = B.parse_confirmation("姓名: 张明\n日期: 2026-09-20\n材料: m.txt\n论断: x\n定位: p.3 §3\n")
    assert plain.claims[0].kb_key is None and plain.claims[0].kb_location is None


def test_parse_confirmation_kb_line_errors():
    before = B.parse_confirmation("姓名: 张明\n日期: 2026-09-20\n材料: m.txt\n知识库: ke2017 p.3\n")
    assert any("知识库" in e for e in before.errors)
    no_loc = B.parse_confirmation("姓名: 张明\n日期: 2026-09-20\n材料: m.txt\n论断: x\n定位: p.3 §3\nkb: ke2017\n")
    assert any("定位" in e or "可引句" in e for e in no_loc.errors)


# ——————————————————————————— bib_confirm ———————————————————————————

def test_bib_confirm_records_support_from_kb(e2_bib):
    proj = kb_project(e2_bib)
    add_kb_line(proj)
    code, res = proj.confirm("ke2017")
    assert code == 0, res
    claims = proj.ver()["entries"]["ke2017"]["claims_supported"]
    kb = [c for c in claims if c.get("support_from_kb")]
    assert len(kb) == 1
    s = kb[0]["support_from_kb"]
    assert s["key"] == "ke2017" and s["location"] == "p.3 §2" and len(s["quote_sha256"]) == 64
    assert not B.schema_errors(proj.ver(), "bib_verification.schema.json")
    assert all("support_from_kb" not in c for c in claims if c is not kb[0])
    assert proj.check("review")[0] == 0 and proj.check("submission")[0] == 0


def test_bib_confirm_refuses_unknown_kb_support(e2_bib):
    proj = kb_project(e2_bib)
    add_kb_line(proj, "知识库: ke2017 p.99")
    before = snapshot(proj)
    code, res = proj.confirm("ke2017")
    assert code == 2 and res["findings"][0]["rule"] == "kb_support_unknown"
    assert snapshot(proj) == before
    add_kb_line(proj, "知识库: nosuchkey p.3 §2")
    code, res = proj.confirm("ke2017")
    assert code == 2 and res["findings"][0]["rule"] == "kb_support_unknown"


# ——————————————————————————— check_bib ———————————————————————————

def test_check_bib_blocks_when_kb_quote_changes_or_disappears(e2_bib):
    proj = kb_project(e2_bib)
    add_kb_line(proj)
    assert proj.confirm("ke2017")[0] == 0
    notes = proj.root / "bib" / "kb" / "ke2017" / "notes.md"
    notes.write_text(full_notes("ke2017", quotes=['- "holiday effects are modelled implicitly" (p.3 §2)']),
                     encoding="utf-8")
    code, res = proj.check("review")
    assert code == 2 and [f["rule"] for f in res["findings"]] == ["kb_support_unbacked"]
    notes.unlink()
    code, res = proj.check("review")
    assert code == 2 and "kb_support_unbacked" in [f["rule"] for f in res["findings"]]


def test_hand_written_support_from_kb_is_unbacked(e2_bib):
    proj = kb_project(e2_bib)
    doc = proj.ver()
    c = doc["entries"]["ke2017"]["claims_supported"][0]
    c["support_from_kb"] = {"key": "ke2017", "location": "p.3 §2"}       # 确认文件里没有这一行
    proj.write_ver(doc)
    code, res = proj.check("review")
    assert code == 2 and "manual_record_unbacked" in [f["rule"] for f in res["findings"]]


def test_check_bib_reports_kb_backed_support_as_beyond_title_level(e2_bib, capsys):
    proj = kb_project(e2_bib)
    add_kb_line(proj)
    assert proj.confirm("ke2017")[0] == 0
    mod = load_script("check_bib")
    capsys.readouterr()
    code = protocol.gate_main(mod.main, ["--target", "review"], stream=io.StringIO())
    out = capsys.readouterr().out
    assert code == 0
    assert "kb_backed_claims=1" in out and "other_claims=3" in out


def test_schema_rejects_malformed_support_from_kb():
    base = {"version": 1, "entries": {"k": {"identity": {"status": "unverified", "method": None,
                                                         "entry_digest": "0" * 64, "matcher_version": "2e.1"},
                                            "claims_supported": [], "network": None}}}
    good = {"claim_text": "x", "claim_digest": "1" * 64, "location": "p.3 §3", "material_sha256": "2" * 64,
            "verified_by": {"person": "张明", "time": "2026-09-20"},
            # W10-D：quote 必填（与 quote_sha256 并列）；缺 quote 的拒绝见 test_w10d_kb_quotes
            "support_from_kb": {"key": "ke2017", "location": "p.3 §2", "quote": "holiday effects are modelled",
                                "quote_sha256": "3" * 64}}
    base["entries"]["k"]["claims_supported"] = [good]
    assert not B.schema_errors(base, "bib_verification.schema.json")
    for bad in ({"key": "ke2017"}, {"key": "ke 2017", "location": "p.3"}, {"key": "k", "location": "p.3", "x": 1}):
        good["support_from_kb"] = bad
        assert B.schema_errors(base, "bib_verification.schema.json"), bad
