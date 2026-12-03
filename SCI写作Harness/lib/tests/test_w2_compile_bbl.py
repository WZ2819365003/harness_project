"""W2 · compile_paper 的 bbl 一处改动：`build/main.bbl` + `compile_record.bbl_sha`；旧记录无此字段 check_compile 不报错。"""
from __future__ import annotations

import json

from pdf_kit import compile_log as CL
from test_2d_helpers import compile_, run


def test_bbl_copied_and_recorded(w2_project):
    rec = json.loads((w2_project / "build" / "compile_record.json").read_text(encoding="utf-8"))
    bbl = w2_project / "build" / "main.bbl"
    assert bbl.is_file() and "\\bibitem{hong2016probabilistic}" in bbl.read_text(encoding="utf-8")
    assert rec["bbl_sha"] == CL.sha256_file(bbl)


def test_old_record_without_bbl_sha_still_passes_check_compile(w2_project):
    p = w2_project / "build" / "compile_record.json"
    rec = json.loads(p.read_text(encoding="utf-8"))
    rec.pop("bbl_sha")
    p.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    code, res = run("check_compile", root=w2_project)
    assert [f for f in res["findings"] if f["severity"] == "block"] == []
    assert code in (0, 1)


def test_failed_compile_leaves_no_stale_bbl(w2_project):
    sec = w2_project / "paper" / "sections" / "experiments.tex"
    sec.write_text(sec.read_text(encoding="utf-8") + "\n\\undefinedcommandthatbreaks\n", encoding="utf-8")
    code, res = compile_(w2_project, "--only-cached")
    assert code == 2
    assert not (w2_project / "build" / "main.bbl").exists()
    rec = json.loads((w2_project / "build" / "compile_record.json").read_text(encoding="utf-8"))
    assert rec["bbl_sha"] is None
