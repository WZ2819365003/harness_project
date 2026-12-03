"""2E · `bib_confirm.py`（§6E-27 / §7E-14）：只认 `bib/confirmations/<key>.txt`（W1 起人或 agent 均可写）。

拒绝（退 2、一字不写）：文件不存在、缺字段/日期在未来、材料不存在或在项目外、键不在 bib。
W1（用户 2026-09-23 决定）：确认人是代理名**不再拒绝**，改记 `verified_by.by_agent: true`（见 test_w1_agent_confirm）。
"""
from __future__ import annotations

import pytest

from tex_kit import bib as B


def conf_path(proj, key):
    return proj.root / "bib" / "confirmations" / f"{key}.txt"


def write_conf(proj, key, text):
    conf_path(proj, key).write_text(text, encoding="utf-8")


def snapshot(proj):
    return {p: p.read_bytes() for p in proj.root.rglob("*") if p.is_file()}


def test_missing_confirmation_file_refused(e2_bib):
    proj = e2_bib()
    proj.verify()
    conf_path(proj, "ke2017").unlink()
    before = snapshot(proj)
    code, res = proj.confirm("ke2017")
    assert code == 2 and res["findings"][0]["rule"] == "confirmation_missing"
    assert "人或 agent 均可" in res["findings"][0]["message"]           # W1：原断言「agent 不得代写」
    assert snapshot(proj) == before


@pytest.mark.parametrize("person", ["Claude", "opus", "Codex", "GPT-5.5", "opus5", "AI助手", "bot", "Agent",
                                    "Claude Opus 5"])
def test_agent_confirmer_recorded_as_by_agent(e2_bib, person):
    """W1：原断言「退 2 + confirmer_is_agent + 一字不写」→ 现在登记成功（0），记录如实带 by_agent: true。"""
    proj = e2_bib()
    proj.verify()
    write_conf(proj, "ke2017", f"姓名: {person}\n日期: 2026-09-20\n材料: bib/materials/ke2017_neurips.txt\n")
    code, res = proj.confirm("ke2017")
    assert code == 0 and res["findings"] == []
    vb = proj.ver()["entries"]["ke2017"]["identity"]["verified_by"]
    assert vb["person"] == person and vb["by_agent"] is True


@pytest.mark.parametrize("text,needle", [
    ("日期: 2026-09-20\n材料: bib/materials/ke2017_neurips.txt\n", "缺「姓名」"),
    ("姓名: 王五\n材料: bib/materials/ke2017_neurips.txt\n", "缺「日期」"),
    ("姓名: 王五\n日期: 2099-01-01\n材料: bib/materials/ke2017_neurips.txt\n", "未来"),
    ("姓名: 王五\n日期: 20/09/2026\n材料: bib/materials/ke2017_neurips.txt\n", "YYYY-MM-DD"),
    ("姓名: 王五\n日期: 2026-09-20\n", "缺「材料」"),
    ("姓名: 王五\n日期: 2026-09-20\n材料: bib/materials/ke2017_neurips.txt\n论断: x\n", "缺「定位」"),
])
def test_incomplete_confirmation_refused(e2_bib, text, needle):
    proj = e2_bib()
    write_conf(proj, "ke2017", text)
    code, res = proj.confirm("ke2017")
    assert code == 2 and res["findings"][0]["rule"] == "confirmation_invalid"
    assert needle in res["findings"][0]["message"]
    assert not proj.ver_path.exists()


@pytest.mark.parametrize("material", ["bib/materials/nope.pdf", "../../../etc/hosts", "/etc/hosts",
                                      "bib/confirmations/ke2017.txt"])
def test_material_must_exist_inside_project(e2_bib, material):
    proj = e2_bib()
    write_conf(proj, "ke2017", f"姓名: 王五\n日期: 2026-09-20\n材料: {material}\n")
    code, res = proj.confirm("ke2017")
    assert code == 2 and res["findings"][0]["rule"] == "material_missing"


def test_unknown_key_refused(e2_bib):
    proj = e2_bib()
    code, res = proj.confirm("nosuch2020")
    assert code == 2 and res["findings"][0]["rule"] == "bib_key_unknown"


def test_manual_confirmation_record(e2_bib):
    proj = e2_bib()
    proj.verify()
    code, _ = proj.confirm("csg2026")
    assert code == 0
    doc = proj.ver()
    assert B.schema_errors(doc, "bib_verification.schema.json") == []
    rec = doc["entries"]["csg2026"]
    ident = rec["identity"]
    material = proj.root / "bib" / "materials" / "csg2026_赛题说明_摘录.txt"
    assert (ident["status"], ident["method"]) == ("verified", "manual")
    assert ident["verified_by"]["person"] == "张明" and ident["verified_by"]["time"] == "2026-09-20"
    assert ident["verified_by"]["material_sha256"] == B.sha256_file(material)
    assert B.sha256_file(conf_path(proj, "csg2026")) in ident["verified_by"]["note"]
    assert ident["entry_digest"] == B.entry_digest(B.read_bib(proj.bib_path).by_key["csg2026"])
    [claim] = rec["claims_supported"]
    assert claim["location"] == "p.2 §2" and claim["material_sha256"] == ident["verified_by"]["material_sha256"]
    assert claim["verified_by"] == {"person": "张明", "time": "2026-09-20"}
    assert claim["quote"] == "平台得分按非对称误差惩罚计算"


def test_claims_only_keeps_auto_identity(e2_bib):
    proj = e2_bib()
    proj.verify()
    before = proj.ver()["entries"]["hyndman2006"]["identity"]
    code, _ = proj.confirm("hyndman2006", "--claims-only")
    assert code == 0
    after = proj.ver()["entries"]["hyndman2006"]
    assert after["identity"] == before and after["identity"]["method"] == "crossref"
    assert len(after["claims_supported"]) == 1


def test_claims_only_without_identity_refused(e2_bib):
    proj = e2_bib()
    code, res = proj.confirm("hyndman2006", "--claims-only")
    assert code == 2 and "还没有身份记录" in res["findings"][0]["message"]


def test_confirmation_file_is_single_source_of_claims(e2_bib):
    """确认文件删掉一条论断 → 重登记后 claims_supported 也少一条（整份替换，不累积）。"""
    proj = e2_bib()
    proj.verify()
    proj.confirm("ke2017")
    assert len(proj.ver()["entries"]["ke2017"]["claims_supported"]) == 2
    text = conf_path(proj, "ke2017").read_text(encoding="utf-8")
    write_conf(proj, "ke2017", text.split("\n论断: Gradient")[0] + "\n")
    proj.confirm("ke2017")
    assert len(proj.ver()["entries"]["ke2017"]["claims_supported"]) == 1
