"""2G · 匿名作者块 + 方法事实宏接入 `main.tex`（计划 §15-3 / §15-5）。

- `build_main_tex.py --anonymous`，或 `config/paper.json.anonymous: true` / `submission_mode: double_blind`
  （自动生效）：作者行 `Anonymous (trial draft)`（试用稿 `trial_mode: true`）或 `Anonymous`，无 `\\thanks` 脚注、
  无简介；`authorship.json` 里的姓名/单位/邮箱一个字都不进 main.tex。
- `check_assembly` 用同一 `render_main_tex()` 重渲染：匿名项目不报 `main_tex_stale`；
  署名项目手动 `--anonymous` 出的 main.tex 与配置不符 → `main_tex_stale`（配置是真源）。
- 真编译：匿名项目 `check_anonymization` → 0（反例：署名 PDF → `anonymization_leak`，见 test_2d_anonymization）。
- `paper/method_facts.tex` 存在 → main.tex 在 `\\input{evidence.tex}` 之后 `\\input{method_facts.tex}`；不存在 → 不引。
"""
from __future__ import annotations

import json

from test_2d_helpers import build, compile_, findings, read_json, rules, run, write_json

ANON = "Anonymous (trial draft)"


def _paper(root, **fields):
    doc = read_json(root / "config" / "paper.json")
    doc.update(fields)
    write_json(root / "config" / "paper.json", doc)


def _main(root) -> str:
    return (root / "paper" / "main.tex").read_text(encoding="utf-8")


def _author_names(root) -> list[str]:
    doc = json.loads((root / "config" / "authorship.json").read_text(encoding="utf-8"))
    return [a["name"] for a in doc["authors"]]


def _identity_strings(root) -> list[str]:
    doc = json.loads((root / "config" / "authorship.json").read_text(encoding="utf-8"))
    return [str(a[k]) for a in doc["authors"] for k in ("name", "affiliation", "email") if a.get(k)]


def test_signed_view_unchanged(td_project):
    code, _ = build(td_project)
    text = _main(td_project)
    assert code in (0, 1)
    assert ANON not in text and "\\thanks{" in text
    assert all(n.replace(" ", "~") in text for n in _author_names(td_project))


def test_paper_json_anonymous_renders_anonymous_block(td_project):
    _paper(td_project, anonymous=True, trial_mode=True)
    code, res = build(td_project)
    text = _main(td_project)
    assert code in (0, 1) and "anonymous_view_not_implemented" not in rules(res)
    assert f"\\author{{{ANON}}}" in text and "\\thanks" not in text and "IEEEbiography" not in text
    for s in _identity_strings(td_project):
        assert s not in text and s.replace(" ", "~") not in text, s
    assert "harness-view: anonymous" in text


def test_double_blind_without_trial_mode_is_plain_anonymous(td_project):
    _paper(td_project, submission_mode="double_blind")
    build(td_project)
    text = _main(td_project)
    assert "\\author{Anonymous}" in text and "\\thanks" not in text


def test_anonymous_flag_forces_anonymous_block(td_project):
    _paper(td_project, trial_mode=True)
    code, _ = run("build_main_tex", ["--mode", "review", "--anonymous"], root=td_project)
    assert code in (0, 1) and f"\\author{{{ANON}}}" in _main(td_project)


def test_check_assembly_accepts_anonymous_main_tex(td_project):
    _paper(td_project, anonymous=True, trial_mode=True)
    build(td_project)
    code, res = run("check_assembly", ["--target", "review"], root=td_project)
    assert "main_tex_stale" not in rules(res), findings(res, "main_tex_stale")


def test_anonymous_flag_on_signed_project_is_stale(td_project):
    """配置是真源：署名项目手动 --anonymous → check_assembly 判 main_tex_stale。"""
    run("build_main_tex", ["--mode", "review", "--anonymous"], root=td_project)
    code, res = run("check_assembly", ["--target", "review"], root=td_project)
    assert code == 2 and "main_tex_stale" in rules(res)


def test_anonymous_compiled_pdf_passes_anonymization(td_project):
    _paper(td_project, anonymous=True, trial_mode=True)
    code, res = build(td_project)
    assert code in (0, 1), res
    code, res = compile_(td_project)
    assert code == 0, res
    code, res = run("check_anonymization", ["--target", "review"], root=td_project)
    assert (code, rules(res)) == (0, []), res


def test_method_facts_tex_is_input_when_present(td_project):
    build(td_project)
    assert "\\input{method_facts.tex}" not in _main(td_project)
    (td_project / "paper" / "method_facts.tex").write_text(
        "\\makeatletter\n\\newcommand{\\MF}[1]{\\@nameuse{MF@#1}}\n\\makeatother\n", encoding="utf-8")
    build(td_project)
    text = _main(td_project)
    assert "\\input{evidence.tex}\n\\input{method_facts.tex}" in text
    code, res = run("check_assembly", ["--target", "review"], root=td_project)
    assert "main_tex_stale" not in rules(res)
