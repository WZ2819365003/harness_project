"""W10-D · 节复核证据包带上知识库材料（`review_core.packet`、`review_core.judgment`）。

起因：第三轮节复核（引言、相关工作）的复核人核不了 13 句 `[bib:key abstract]`——证据包里只有
`bib/verification.json`（`support_from_kb` 只有键、定位与摘要值），没有 `bib/kb/<key>/notes.md` 与存档摘要。

约定（W10-D）：

- `section` 包（以及其他阶段里带 J9 的包）对正文 `\\cite{…}` 的每个键附上 `bib/kb/<key>/notes.md`、
  `abstract.txt`、`fulltext.txt`（≤ 200 KB 才附）——在就附；逻辑名 `kb_notes` / `kb_abstract` / `kb_fulltext`；
- 它们进 `packet_manifest.json.files` 与 `fingerprint_inputs.files`：改一条笔记 → 指纹变 → 旧记录失效；
- 没有笔记的被引键列进清单的 `kb_missing`；超过 200 KB 没附的全文列进 `kb_omitted`；
- prompt 告诉复核人：归属与引句对照这些材料核。preflight 包不变（没有正文，也没有 J9）。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.protocol import exit_code
from review_core import criteria as C
from review_core import judgment
from review_core import packet as K
from review_core import verdict as V
from test_schemas import check
from test_w5_helpers import set_reviewer
from w10b_helpers import full_notes, write_kb_entry

SECTION_ITEMS = ("J1", "J2", "J5", "J7", "J9")

CITES = (
    "\n% @P exp.p9\n"
    "Scaled errors were proposed as an alternative \\cite{hyndman2006}.\n"
    "Boosting libraries \\citep[p.~3]{ke2017, csg2026} are fast.\n"
    "% A commented-out citation \\cite{ghost2020} does not count.\n"
)


@pytest.fixture
def root(b2_project):
    set_reviewer(b2_project, None)                       # 缺省 agent 后端：只导出，不调模型
    tex = b2_project / "paper" / "sections" / "experiments.tex"
    tex.write_text(tex.read_text(encoding="utf-8") + CITES, encoding="utf-8")
    write_kb_entry(b2_project, "hyndman2006", doi="10.1016/j.ijforecast.2006.03.001", title="Another look", year=2006)
    write_kb_entry(b2_project, "ke2017", doi=None, title="LightGBM", year=2017, fulltext="LightGBM full text body.",
                   license="https://creativecommons.org/licenses/by/4.0/", fulltext_allowed=True,
                   basis={"kind": "open_license", "detail": "CC BY 4.0"})
    write_kb_entry(b2_project, "uncited2019", doi="10.1/uncited", title="Never cited", year=2019)
    return b2_project


def kb_files(pk: K.Packet) -> dict[str, str]:
    return {f.path: f.logical for f in pk.files if f.logical.startswith("kb_")}


def section_packet(root: Path) -> K.Packet:
    return K.build(root, "section", SECTION_ITEMS, section="experiments")


# ——————————————————————————— 组包 ———————————————————————————

def test_section_packet_carries_kb_files_for_cited_keys(root):
    pk = section_packet(root)
    assert pk.complete
    assert kb_files(pk) == {
        "bib/kb/hyndman2006/notes.md": "kb_notes",
        "bib/kb/hyndman2006/abstract.txt": "kb_abstract",
        "bib/kb/ke2017/notes.md": "kb_notes",
        "bib/kb/ke2017/abstract.txt": "kb_abstract",
        "bib/kb/ke2017/fulltext.txt": "kb_fulltext",
    }
    # 没被引的知识库条目不进包；注释里的 \cite 不算
    assert not any("uncited2019" in f.path or "ghost2020" in f.path for f in pk.files)
    assert pk.kb_missing == ["csg2026"]                                   # 被引、却没有笔记
    fp_paths = [p for p, _sha in pk.fingerprint_inputs["files"]]
    assert set(kb_files(pk)) <= set(fp_paths)                             # 进指纹前像


def test_written_manifest_lists_kb_files_and_missing_keys(root):
    pk = section_packet(root)
    rid = "section_experiments_20260927T230000000000-abcdef"
    out = K.write(root, pk, rid, created_at="2026-09-27T23:00:00")
    mf = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    check("review_packet_manifest.schema.json", mf)
    assert mf["kb_missing"] == ["csg2026"] and mf["kb_omitted"] == []
    listed = {f["path"]: f["logical"] for f in mf["files"]}
    assert listed["bib/kb/hyndman2006/notes.md"] == "kb_notes"
    copy = root / K.packet_file_path(rid, "bib/kb/hyndman2006/notes.md")
    assert copy.read_text(encoding="utf-8").splitlines()[0] == "bib/kb/hyndman2006/notes.md:1: # hyndman2006"
    ok, why = K.verify_record_packet(root, rid, fingerprint=pk.fingerprint)
    assert ok, why


def test_large_fulltext_is_left_out_and_reported(root):
    big = "word " * (K.KB_FULLTEXT_MAX_BYTES // 5 + 10)
    write_kb_entry(root, "ke2017", doi=None, title="LightGBM", year=2017, fulltext=big,
                   license="https://creativecommons.org/licenses/by/4.0/", fulltext_allowed=True,
                   basis={"kind": "open_license", "detail": "CC BY 4.0"})
    pk = section_packet(root)
    assert "bib/kb/ke2017/fulltext.txt" not in kb_files(pk)
    assert {"bib/kb/ke2017/notes.md", "bib/kb/ke2017/abstract.txt"} <= set(kb_files(pk))
    (om,) = pk.kb_omitted
    assert om["path"] == "bib/kb/ke2017/fulltext.txt" and om["bytes"] > K.KB_FULLTEXT_MAX_BYTES


def test_kb_entry_found_by_doi_when_key_differs(root):
    write_kb_entry(root, "csg_rules_doc", doi="10.9999/csg.2026", title="赛题说明", year=2026)
    bib = root / "paper" / "refs.bib"
    bib.write_text(bib.read_text(encoding="utf-8")
                   + "\n@misc{csg2026,\n  title = {赛题说明},\n  doi = {10.9999/CSG.2026},\n  year = {2026}\n}\n",
                   encoding="utf-8")
    pk = section_packet(root)
    assert "bib/kb/csg_rules_doc/notes.md" in kb_files(pk)
    assert pk.kb_missing == []


# ——————————————————————————— 指纹 ———————————————————————————

def test_changed_note_or_abstract_changes_the_fingerprint(root):
    before = section_packet(root).fingerprint
    notes = root / "bib" / "kb" / "hyndman2006" / "notes.md"
    notes.write_text(full_notes("hyndman2006").replace("线性模型", "线性模型（改）"), encoding="utf-8")
    after_note = section_packet(root).fingerprint
    assert after_note != before
    (root / "bib" / "kb" / "ke2017" / "abstract.txt").write_text("changed abstract", encoding="utf-8")
    assert section_packet(root).fingerprint != after_note
    # 没被引的条目改了：指纹不动
    now = section_packet(root).fingerprint
    (root / "bib" / "kb" / "uncited2019" / "notes.md").write_text("# changed\n", encoding="utf-8")
    assert section_packet(root).fingerprint == now


def test_adding_a_missing_note_changes_the_fingerprint(root):
    before = section_packet(root)
    assert before.kb_missing == ["csg2026"]
    write_kb_entry(root, "csg2026", doi=None, title="赛题说明", year=2026)
    after = section_packet(root)
    assert after.kb_missing == [] and after.fingerprint != before.fingerprint


def test_preflight_packet_is_unchanged(root):
    pk = K.build(root, "preflight", ["J1", "J3", "J8"])
    assert kb_files(pk) == {} and pk.kb_missing is None
    mf = pk.manifest("preflight_J1_20260927T230000000000-abcdef", "2026-09-27T23:00:00")
    assert "kb_missing" not in mf and "kb_omitted" not in mf


def test_final_packet_with_j9_carries_kb_but_other_groups_do_not(root):
    g3 = K.build(root, "final", ["J3", "J9", "J10"])
    assert "bib/kb/hyndman2006/notes.md" in kb_files(g3) and g3.kb_missing == ["csg2026"]
    g4 = K.build(root, "final", ["J4", "J6"])
    assert kb_files(g4) == {} and g4.kb_missing is None


# ——————————————————————————— 导出 / 回收 / 失效 ———————————————————————————

def test_prompt_tells_reviewer_to_check_attributions_against_kb(root):
    judgment.run("section", root=root, section="experiments")
    (it,) = K.list_pending(root)
    prompt = (it["dir"] / "prompt.md").read_text(encoding="utf-8")
    assert "【知识库材料】" in prompt
    for rel in ("bib/kb/hyndman2006/notes.md", "bib/kb/ke2017/abstract.txt"):
        assert f"`{K.packet_file_path(it['record_id'], rel)}`" in prompt
    assert "csg2026" in prompt and "kb_missing" in prompt
    assert "support_from_kb.quote" in prompt and "逐字" in prompt
    # 判断项契约 J9 的新句：超出题名的归属对照存档摘要/笔记；题名层面的引用只能承载题名本身
    j9 = C.load_criteria().item("J9").prompt_zh
    assert "超出题名" in j9 and "只能承载题名本身" in j9
    assert j9.strip() in prompt


def test_changed_note_invalidates_the_section_record(root):
    judgment.run("section", root=root, section="experiments")
    (it,) = K.list_pending(root)
    rid = it["record_id"]
    mf = json.loads((it["dir"] / "packet_manifest.json").read_text(encoding="utf-8"))
    seen = [K.packet_file_path(rid, f["path"]) for f in mf["files"]]
    items = [{"item_id": i, "verdict": "pass", "issues": []} for i in mf["item_ids"]]
    (it["dir"] / K.RESULT_FILE).write_text(json.dumps(
        {"verdict": "pass", "reason": None, "recommended_action": None, "items": items, "issues": [],
         "evidence_seen": seen}, ensure_ascii=False), encoding="utf-8")
    res = judgment.ingest(rid, root=root)
    assert res.execution_status == "ok"
    (rec,) = V.load_records(root, "section")[0]
    assert V.compute_status(root, rec) == ("valid", "")
    # evidence_seen 必须覆盖知识库文件：漏一个就不收
    notes = root / "bib" / "kb" / "hyndman2006" / "notes.md"
    notes.write_text(notes.read_text(encoding="utf-8") + "\n补一句。\n", encoding="utf-8")
    status, why = V.compute_status(root, rec)
    assert status == "invalidated" and "指纹" in why
    assert exit_code(judgment.check("section", root=root), "review") == 1   # 回到「缺有效记录」


def test_evidence_seen_must_cover_kb_files(root):
    judgment.run("section", root=root, section="experiments")
    (it,) = K.list_pending(root)
    rid = it["record_id"]
    mf = json.loads((it["dir"] / "packet_manifest.json").read_text(encoding="utf-8"))
    seen = [K.packet_file_path(rid, f["path"]) for f in mf["files"] if not f["logical"].startswith("kb_")]
    items = [{"item_id": i, "verdict": "pass", "issues": []} for i in mf["item_ids"]]
    (it["dir"] / K.RESULT_FILE).write_text(json.dumps(
        {"verdict": "pass", "reason": None, "recommended_action": None, "items": items, "issues": [],
         "evidence_seen": seen}, ensure_ascii=False), encoding="utf-8")
    res = judgment.ingest(rid, root=root)
    assert res.execution_status == "error"
    assert [f.rule for f in res.findings] == ["review_result_invalid"]
    assert "evidence_seen" in res.findings[0].message
