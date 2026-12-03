"""2D · 编译：`compile_paper`（干净临时目录 + 编译记录 + deps）与 `check_compile`（先核记录、再看日志）。

对应计划 §6D-19 / §6D-21 / §6D-23 / §7D-11，验收 §4 的 7-3（`\\ref` 未定义 → 2）与 8（删 bib 条目 →
undefined citation → 2）。**tectonic 真跑**（`td_compiled_base` 会话级编译一次，变异用例各自重编）。
"""
from __future__ import annotations

import re

import pytest

from core import paths
from pdf_kit import compile_log as CL
from test_2d_helpers import (
    compile_,
    edit,
    findings,
    journals_with,
    read_json,
    rules,
    run,
    severities,
    snapshot,
    write_json,
)

HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _line_of(root, rel, needle):
    for i, line in enumerate((root / rel).read_text(encoding="utf-8").split("\n"), start=1):
        if needle in line:
            return i
    raise AssertionError(f"{rel} 里没有 {needle!r}")


def _blocks(res):
    return [f for f in res["findings"] if f["severity"] == "block"]


# ——————————————————————————— 正例：夹具真编译 ———————————————————————————

def test_fixture_really_compiles_with_tectonic(td_project):
    rec = read_json(td_project / "build" / "compile_record.json")
    assert rec["rc"] == 0 and rec["mode"] == "review"
    assert rec["pages"] >= 1
    assert rec["tectonic_version"].startswith("Tectonic 0.17")
    # §7D-11：强制 --bundle，记录 URL 与摘要
    assert rec["command"][rec["command"].index("--bundle") + 1] == rec["bundle"]["url"]
    assert rec["bundle"]["url"].startswith("https://")
    assert HEX64.match(rec["bundle"]["digest"] or ""), rec["bundle"]
    # §6D-19：输入摘要覆盖 paper/** + figures/out/** + 模板
    inputs = {(i["scope"], i["path"]) for i in rec["inputs"]}
    assert {
        ("project", "paper/main.tex"), ("project", "paper/evidence.tex"), ("project", "paper/refs.bib"),
        ("project", "paper/sections/abstract.tex"), ("project", "paper/sections/introduction.tex"),
        ("project", "paper/sections/experiments.tex"), ("project", "figures/out/fig_demo.pdf"),
        ("harness", "assets/templates/ieeetran/main.tex.tmpl"),
    } <= inputs
    b = td_project / "build"
    assert rec["pdf_sha"] == CL.sha256_file(b / "paper.pdf")
    assert rec["log_sha"] == CL.sha256_file(b / "main.log")
    assert not list(b.glob("tmp_*")), "临时编译目录应在成功后删掉"
    # 双栏 IEEEtran、letter 幅面
    from pdf_kit.common import run_pdfinfo

    info = run_pdfinfo(b / "paper.pdf")
    assert (info.page_w_pt, info.page_h_pt) == (612.0, 792.0)


def test_deps_json_parsed_and_engine_agree(td_project):
    deps = read_json(td_project / "build" / "deps.json")
    parsed = {f["path"]: f for f in deps["files"]}
    assert parsed["paper/main.tex"]["kind"] == "tex"
    assert parsed["figures/out/fig_demo.pdf"]["kind"] == "figure"
    assert parsed["paper/refs.bib"]["kind"] == "bib"
    assert parsed["paper/evidence.tex"]["exists"] is True
    assert parsed["assets/templates/ieeetran/main.tex.tmpl"]["scope"] == "harness"
    assert all(f["sha256"] for f in deps["files"])
    # tectonic --makefile-rules 报告的实际读取文件 ⊆ 解析出的依赖
    assert "paper/sections/experiments.tex" in deps["engine_files"]
    assert "figures/out/fig_demo.pdf" in deps["engine_files"]
    assert deps["engine_only"] == []
    assert deps["missing"] == []


def test_clean_fixture_passes_check_compile(td_project):
    code, res = run("check_compile")
    assert _blocks(res) == []
    # lock 未记 bundle URL 时只有这一条 warn（fable 写进 lock 后变 0）
    assert set(rules(res)) <= {"bundle_unlocked"}
    assert code in (0, 1)


def test_only_cached_recompile_works_offline(td_project):
    """首编已把包拉进缓存：`--only-cached`（禁网）重编必须成功——受限重编译的前提。"""
    code, res = compile_(td_project, "--only-cached")
    assert code == 0, res
    rec = read_json(td_project / "build" / "compile_record.json")
    assert rec["bundle"]["only_cached"] is True and "--only-cached" in rec["command"]


# ——————————————————————————— 编译记录：旧 PDF 假绿 ———————————————————————————

def test_record_missing_is_block(td_project):
    (td_project / "build" / "compile_record.json").unlink()
    code, res = run("check_compile")
    assert code == 2 and "compile_record_missing" in rules(res)


def test_tampered_pdf_one_byte_is_pdf_sha_mismatch(td_project):
    p = td_project / "build" / "paper.pdf"
    data = bytearray(p.read_bytes())
    data[len(data) // 2] ^= 0x01
    p.write_bytes(bytes(data))
    code, res = run("check_compile")
    assert code == 2 and "pdf_sha_mismatch" in rules(res)


def test_tampered_log_is_log_sha_mismatch(td_project):
    edit(td_project, "build/main.log", lambda t: t.replace("LaTeX", "LaTeX ", 1))
    code, res = run("check_compile")
    assert code == 2 and "log_sha_mismatch" in rules(res)


def test_section_edited_without_recompile_is_stale_then_green_after_recompile(td_project):
    edit(td_project, "paper/sections/experiments.tex", lambda t: t + "\nOne more sentence.\n")
    code, res = run("check_compile")
    assert code == 2 and "compile_inputs_stale" in rules(res)
    assert findings(res, "compile_inputs_stale")[0]["extra"]["changed"] == ["paper/sections/experiments.tex"]
    # 重编后回绿（反例先红后绿）
    assert compile_(td_project)[0] == 0
    code, res = run("check_compile")
    assert _blocks(res) == [] and code in (0, 1)


def test_new_or_removed_input_file_is_stale(td_project):
    (td_project / "paper" / "sections" / "notes.tex").write_text("% scratch\n", encoding="utf-8")
    code, res = run("check_compile")
    assert code == 2 and findings(res, "compile_inputs_stale")[0]["extra"]["added"] == ["paper/sections/notes.tex"]
    (td_project / "paper" / "sections" / "notes.tex").unlink()
    (td_project / "figures" / "out" / "fig_demo.pdf").rename(td_project / "fig_demo.pdf.bak")
    code, res = run("check_compile")
    assert code == 2 and findings(res, "compile_inputs_stale")[0]["extra"]["removed"] == ["figures/out/fig_demo.pdf"]


def test_failed_compile_leaves_no_old_pdf(td_project):
    """缺图 → tectonic 遇错即停；**旧的 build/paper.pdf 必须已被删掉**，check_compile 三条都报。"""
    assert (td_project / "build" / "paper.pdf").is_file()
    edit(td_project, "paper/sections/experiments.tex", lambda t: t.replace("{fig_demo}", "{fig_nowhere}"))
    code, res = compile_(td_project)
    assert code == 2 and rules(res) == ["compile_failed"]
    assert not (td_project / "build" / "paper.pdf").exists()
    rec = read_json(td_project / "build" / "compile_record.json")
    assert rec["rc"] != 0 and rec["pdf_sha"] is None
    code, res = run("check_compile")
    assert code == 2
    assert {"compile_error", "missing_file", "pdf_missing"} <= set(rules(res))
    assert findings(res, "missing_file")[0]["extra"]["name"] == "fig_nowhere"


# ——————————————————————————— 日志：未定义引用 / 文献 / 重复标签 ———————————————————————————

def test_undefined_ref_blocks_and_points_at_source(td_project):
    """验收 7-3：`\\ref` 未定义 → check_compile 2，定位到源码行。"""
    edit(td_project, "paper/sections/experiments.tex",
         lambda t: t + "\nThe appendix figure, Fig.~\\ref{fig:nope}, is not part of the fixture.\n")
    assert compile_(td_project)[0] == 0  # 未定义引用不致命：PDF 照出，显示 ??
    code, res = run("check_compile")
    assert code == 2
    f = findings(res, "undefined_reference")[0]
    assert f["extra"]["name"] == "fig:nope"
    assert f["file"] == "paper/sections/experiments.tex"
    assert f["line"] == _line_of(td_project, "paper/sections/experiments.tex", "fig:nope")


def test_deleting_bib_entry_gives_undefined_citation(td_project):
    """验收 8：删 bib 条目 → undefined citation → 2（定位到 \\cite 所在行）。"""
    edit(td_project, "paper/refs.bib",
         lambda t: re.sub(r"@article\{hyndman2006another,.*?\n\}\n", "", t, flags=re.S))
    assert "hyndman2006another" not in (td_project / "paper" / "refs.bib").read_text(encoding="utf-8")
    assert compile_(td_project)[0] == 0
    code, res = run("check_compile")
    assert code == 2
    f = findings(res, "undefined_citation")[0]
    assert f["extra"]["name"] == "hyndman2006another"
    assert f["file"] == "paper/sections/experiments.tex"
    assert f["line"] == _line_of(td_project, "paper/sections/experiments.tex", "hyndman2006another")


def test_multiply_defined_label_blocks(td_project):
    edit(td_project, "paper/sections/introduction.tex", lambda t: t + "\n\\label{fig:demo}\n")
    assert compile_(td_project)[0] == 0
    code, res = run("check_compile")
    assert code == 2 and findings(res, "multiply_defined")[0]["extra"]["name"] == "fig:demo"


def test_missing_glyph_is_block(td_project):
    """台账单位写成中文（「分」）→ Times 里没有字形 → PDF 静默丢字 → block（真实项目 dry-run 实测到的坑）。"""
    edit(td_project, "paper/sections/introduction.tex", lambda t: t + "\nThe score rises by 0.392~分.\n")
    assert compile_(td_project)[0] == 0  # 缺字形不致命：PDF 照出，字没了
    code, res = run("check_compile")
    assert code == 2
    (f,) = findings(res, "missing_character")
    assert f["extra"]["glyph"].startswith("分") and f["extra"]["count"] >= 1


# ——————————————————————————— overfull 阈值 ———————————————————————————

def test_overfull_small_is_warn_large_is_block(td_project):
    edit(td_project, "paper/sections/introduction.tex",
         lambda t: t + "\n\\noindent\\hbox to 10pt{\\hskip 12pt\\relax}\n")
    assert compile_(td_project)[0] == 0
    code, res = run("check_compile")
    assert severities(res, "overfull_hbox") == {"warn"} and code == 1
    edit(td_project, "paper/sections/introduction.tex",
         lambda t: t + "\n\\noindent\\hbox to 10pt{\\hskip 40pt\\relax}\n")
    assert compile_(td_project)[0] == 0
    code, res = run("check_compile")
    assert code == 2 and "block" in severities(res, "overfull_hbox")
    big = [f for f in findings(res, "overfull_hbox") if f["severity"] == "block"]
    assert len(big) == 1 and big[0]["extra"]["amount_pt"] == pytest.approx(30.0, abs=0.01)


def test_overfull_threshold_comes_from_profile(td_project, tmp_path, monkeypatch):
    edit(td_project, "paper/sections/introduction.tex",
         lambda t: t + "\n\\noindent\\hbox to 10pt{\\hskip 40pt\\relax}\n")
    assert compile_(td_project)[0] == 0
    monkeypatch.setattr(paths, "journals_dir", lambda: journals_with(tmp_path, overfull_pt_threshold=50))
    code, res = run("check_compile")
    assert severities(res, "overfull_hbox") == {"warn"} and code == 1


# ——————————————————————————— bundle 锁定 ———————————————————————————

def test_locked_bundle_with_wrong_digest_blocks(td_project, monkeypatch):
    monkeypatch.setattr(CL, "locked_bundle", lambda lock_path=None: (CL.FALLBACK_BUNDLE_URL, "0" * 64))
    assert compile_(td_project)[0] == 0
    rec = read_json(td_project / "build" / "compile_record.json")
    assert rec["bundle"]["source"] == "lock"
    code, res = run("check_compile")
    assert code == 2 and "bundle_digest_mismatch" in rules(res)


def test_locked_bundle_with_right_digest_is_clean(td_project, monkeypatch):
    digest = read_json(td_project / "build" / "compile_record.json")["bundle"]["digest"]
    monkeypatch.setattr(CL, "locked_bundle", lambda lock_path=None: (CL.FALLBACK_BUNDLE_URL, digest))
    assert compile_(td_project)[0] == 0
    code, res = run("check_compile")
    assert (code, rules(res)) == (0, [])


def test_lock_file_format_is_parsed(tmp_path):
    lock = tmp_path / "requirements.lock.md"
    lock.write_text(
        "- bundle URL：`https://relay.fullyjustified.net/default_bundle_v33.tar`\n"
        "- bundle 摘要（SHA-256）：`" + "ab" * 32 + "`\n",
        encoding="utf-8",
    )
    assert CL.locked_bundle(lock) == ("https://relay.fullyjustified.net/default_bundle_v33.tar", "ab" * 32)
    lock.write_text("tectonic 0.17.0\n", encoding="utf-8")
    assert CL.locked_bundle(lock) == (None, None)


# ——————————————————————————— 日志解析（单元） ———————————————————————————

def test_log_parser_unwraps_79_columns_and_classifies():
    long_label = "fig:a-very-long-label-name-that-will-certainly-wrap-the-tex-log-line"
    first = f"LaTeX Warning: Reference `{long_label}' on page 1 undefined on input line 2."
    wrapped = "\n".join([first[:79], first[79:]])
    text = "\n".join([
        "(sections/intro",
        wrapped,
        "",
        "LaTeX Warning: Citation `zzz' on page 1 undefined on input line 2.",
        "LaTeX Warning: Label `dup' multiply defined.",
        "Overfull \\hbox (37.30777pt too wide) detected at line 10",
        "Overfull \\hbox (1.5pt too wide) in paragraph at lines 3--5",
        "! LaTeX Error: File `missing_fig' not found.",
        "! Undefined control sequence.",
        'Missing character: There is no 分 ("5206) in font ptmr8t!',
    ])
    log = CL.parse_log(text)
    assert [i.name for i in log.undefined_references] == [long_label]
    assert log.undefined_references[0].log_line == 2
    assert [i.name for i in log.undefined_citations] == ["zzz"]
    assert [i.name for i in log.multiply_defined] == ["dup"]
    assert [i.amount_pt for i in log.overfull] == [37.30777, 1.5]
    assert [i.input_line for i in log.overfull] == [10, 3]
    assert [i.name for i in log.missing_files] == ["missing_fig"]
    assert [i.message for i in log.errors] == ["Undefined control sequence."]
    assert log.max_overfull_pt == 37.30777 and len(log.overfull_over(5.0)) == 1
    assert [i.name for i in log.missing_characters] == ['分 ("5206) / ptmr8t']


# ——————————————————————————— 执行错误一律 2 ———————————————————————————

def test_tectonic_not_installed_is_error(td_project, monkeypatch, tmp_path):
    monkeypatch.setenv(CL.TECTONIC_BIN_ENV, str(tmp_path / "no-such-tectonic"))
    code, res = compile_(td_project)
    assert (code, res["execution_status"]) == (2, "error")


def test_main_tex_without_mode_marker_is_error(td_project):
    edit(td_project, "paper/main.tex", lambda t: t.replace("% harness-mode: review", "% (marker removed)"))
    code, res = compile_(td_project)
    assert (code, res["execution_status"]) == (2, "error")


def test_corrupt_record_is_error(td_project):
    (td_project / "build" / "compile_record.json").write_text("{not json", encoding="utf-8")
    code, res = run("check_compile")
    assert (code, res["execution_status"]) == (2, "error")


def test_check_compile_is_read_only(td_project):
    before = snapshot(td_project)
    run("check_compile")
    assert snapshot(td_project) == before


def test_record_inputs_are_what_was_compiled(td_project):
    """记录里的输入摘要与 `compile_inputs()` 同口径：刚编完两者完全一致。"""
    rec = read_json(td_project / "build" / "compile_record.json")
    assert CL.diff_inputs(rec["inputs"], CL.compile_inputs(td_project)) == {"changed": [], "added": [], "removed": []}
    write_json(td_project / "paper" / ".DS_Store.json", {})  # 点开头的文件不算输入
    assert CL.diff_inputs(rec["inputs"], CL.compile_inputs(td_project))["added"] == []
