"""2B · 复核证据包与指纹（切片 2 §3B / §6B-12 / §7B-6；用例 11 缺输入、用例 14 失效的指纹面）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import paths
from review_core import criteria as C
from review_core import packet as K
from test_schemas import check


@pytest.fixture
def root(b2_project):
    return b2_project


def contract_copy(tmp_path: Path, monkeypatch, mutate) -> Path:
    """把判断项契约复制一份改掉，并让 `criteria.contract_path()` 指过去。"""
    doc = json.loads(C.contract_path().read_text(encoding="utf-8"))
    mutate(doc)
    p = tmp_path / "审查判断项.json"
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    monkeypatch.setattr(C, "contract_path", lambda: p)
    return p


def test_preflight_inputs_follow_required_inputs_by_phase(root):
    pk = K.build(root, "preflight", ["J1"])
    assert pk.complete and pk.item_ids == ("J1",)
    assert [f.path for f in pk.files] == ["config/claims.json", "config/experiments.json", "config/method_facts.json"]
    assert {f.logical for f in pk.files} == {"claims", "experiments", "method_facts"}
    # preflight 不含正文（§7-3）：改正文不动 preflight 指纹
    before = pk.fingerprint
    (root / "paper" / "sections" / "experiments.tex").write_text("changed\n", encoding="utf-8")
    assert K.build(root, "preflight", ["J1"]).fingerprint == before


def test_fingerprint_inputs_shape_and_digest(root):
    pk = K.build(root, "preflight", ["J8", "J1"])
    fi = pk.fingerprint_inputs
    assert set(fi) == {"phase", "section", "item_ids", "files", "schema_sha256", "criteria_version",
                       "profile_sha256", "contract_sha256"}
    assert fi["item_ids"] == ["J1", "J8"]                 # 按契约顺序，与传入顺序无关
    assert fi["section"] is None and fi["criteria_version"] == C.load_criteria().version
    assert pk.fingerprint == K.fingerprint_of(fi)
    assert K.build(root, "preflight", ["J1", "J8"]).fingerprint == pk.fingerprint


def test_write_is_schema_valid_and_line_prefixed(root):
    pk = K.build(root, "preflight", ["J1"])
    out = K.write(root, pk, "preflight_J1_20260923T101500000000-abcdef", created_at="2026-09-23T10:15:00")
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    check("review_packet_manifest.schema.json", manifest)
    assert manifest["fingerprint"] == pk.fingerprint
    copy = root / K.packet_file_path("preflight_J1_20260923T101500000000-abcdef", "config/claims.json")
    lines = copy.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("config/claims.json:1: ")
    assert all(ln.startswith(f"config/claims.json:{n}: ") for n, ln in enumerate(lines, 1))


def test_fingerprint_excludes_packet_id_and_time(root):
    pk = K.build(root, "preflight", ["J1"])
    a = json.loads((K.write(root, pk, "preflight_J1_20260923T101500000000-aaaaaa",
                            created_at="2026-09-23T10:15:00") / "manifest.json").read_text(encoding="utf-8"))
    b = json.loads((K.write(root, pk, "preflight_J1_20260923T111500000000-bbbbbb",
                            created_at="2026-09-23T11:15:00") / "manifest.json").read_text(encoding="utf-8"))
    assert a["fingerprint"] == b["fingerprint"] and a["fingerprint_inputs"] == b["fingerprint_inputs"]
    assert a["packet_id"] != b["packet_id"] and a["created_at"] != b["created_at"]


def test_missing_input_is_insufficient_evidence(root):
    (root / "config" / "symbols.json").unlink()
    pk = K.build(root, "preflight", ["J1", "J8"])
    assert not pk.complete
    assert pk.missing == [{"logical": "symbols", "path": "config/symbols.json", "item_ids": ["J8"]}]
    with pytest.raises(K.InsufficientEvidence, match="missing_inputs"):
        K.write(root, pk, "preflight_J8_20260923T101500000000-cccccc")
    assert not (K.packets_dir(root) / "preflight_J8_20260923T101500000000-cccccc").exists()


def test_j10_final_needs_near_duplicate_report(root):
    pk = K.build(root, "final", ["J3", "J9", "J10"])
    assert {m["logical"] for m in pk.missing} == {"reuse_sources", "near_duplicate_report"}
    assert all(m["item_ids"] == ["J10"] for m in pk.missing)


@pytest.mark.parametrize("rel", [
    "config/claims.json",          # 改主张
    "config/method_facts.json",    # 改方法事实
    "config/experiments.json",     # 改实验协议
])
def test_any_input_byte_changes_the_fingerprint(root, rel):
    before = K.build(root, "preflight", ["J1"]).fingerprint
    f = root / rel
    f.write_bytes(f.read_bytes() + b" ")
    assert K.build(root, "preflight", ["J1"]).fingerprint != before


def test_section_packet_has_only_that_section(root):
    (root / "paper" / "sections" / "method.tex").write_text("Method.\n", encoding="utf-8")
    pk = K.build(root, "section", ["J1", "J2"], section="experiments")
    tex = [f.path for f in pk.files if f.logical == "sections"]
    assert tex == ["paper/sections/experiments.tex"]
    before = pk.fingerprint
    (root / "paper" / "sections" / "method.tex").write_text("Method changed.\n", encoding="utf-8")
    assert K.build(root, "section", ["J1", "J2"], section="experiments").fingerprint == before
    final = K.build(root, "final", ["J4"])
    assert [f.path for f in final.files if f.logical == "sections"] == [
        "paper/sections/experiments.tex", "paper/sections/method.tex"]


def test_criteria_version_bump_changes_fingerprint(root, tmp_path, monkeypatch):
    before = K.build(root, "preflight", ["J1"]).fingerprint
    contract_copy(tmp_path, monkeypatch, lambda d: d.update(version="9.9"))
    after = K.build(root, "preflight", ["J1"])
    assert after.criteria_version == "9.9" and after.fingerprint != before


def test_guidance_edit_changes_fingerprint_via_contract_sha(root, tmp_path, monkeypatch):
    before = K.build(root, "preflight", ["J1"]).fingerprint

    def mutate(d):
        d["items"][0]["prompt_zh"] += "（改一个字）"

    contract_copy(tmp_path, monkeypatch, mutate)
    assert K.build(root, "preflight", ["J1"]).fingerprint != before


def test_profile_change_changes_fingerprint(root, tmp_path, monkeypatch):
    before = K.build(root, "preflight", ["J1"]).fingerprint
    prof = tmp_path / "profile.json"
    prof.write_text('{"calibrated": true}', encoding="utf-8")
    monkeypatch.setattr(paths, "journal_profile", lambda *a: prof)
    assert K.build(root, "preflight", ["J1"]).fingerprint != before


def test_unknown_logical_name_is_an_error(root, tmp_path, monkeypatch):
    contract_copy(tmp_path, monkeypatch,
                  lambda d: d["items"][0]["required_inputs_by_phase"]["preflight"].append("nonsense"))
    with pytest.raises(ValueError, match="nonsense"):
        K.build(root, "preflight", ["J1"])


def test_item_not_in_phase_is_an_error(root):
    with pytest.raises(KeyError, match="J4"):
        K.build(root, "preflight", ["J4"])


def test_writing_units(root):
    assert K.writing_units(root) == ["experiments"]
    paper = root / "config" / "paper.json"
    doc = json.loads(paper.read_text(encoding="utf-8"))
    doc["sections"] = ["introduction", {"name": "experiments.tex"}]
    paper.write_text(json.dumps(doc), encoding="utf-8")
    assert K.writing_units(root) == ["introduction", "experiments"]


def test_original_path_maps_packet_copies_back():
    pid = "preflight_J1_20260923T101500000000-abcdef"
    assert K.original_path(K.packet_file_path(pid, "config/claims.json")) == "config/claims.json"
    assert K.original_path(K.packet_file_path(pid, "{harness}/assets/x.md")) == "assets/x.md"
    assert K.original_path("./paper/sections/a.tex") == "paper/sections/a.tex"
