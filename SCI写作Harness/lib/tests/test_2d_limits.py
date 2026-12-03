"""2D · 篇幅：`check_limits`（页数 / 摘要词数 / Index Terms 按画像；画像未核定分目标）。

对应计划 §3D、§6D-21（`profile_uncalibrated`：review warn / submission block，正式覆盖切片 1 §8-1）。
自定义画像走 `paths.journals_dir` 的 monkeypatch——真实加载路径照走，只换目录。
"""
from __future__ import annotations

import pytest

from core import paths
from scripts.check_limits import count_words
from test_2d_helpers import TEX_FIXTURE, findings, journals_with, rules, run, snapshot


@pytest.fixture
def profile(tmp_path, monkeypatch):
    def _set(**fields):
        d = journals_with(tmp_path, **fields)
        monkeypatch.setattr(paths, "journals_dir", lambda: d)
        return d

    return _set


def test_uncalibrated_profile_is_review_warn_submission_block(td_project):
    code, res = run("check_limits", ["--target", "review"])
    assert (code, rules(res)) == (1, ["profile_uncalibrated"])
    assert res["findings"][0]["severity"] == "warn"
    code, res = run("check_limits", ["--target", "submission"])
    assert code == 2 and findings(res, "profile_uncalibrated")[0]["severity"] == "block"


def test_calibrated_profile_within_limits_passes(td_project, profile):
    profile(calibrated=True, page_limit=8, abstract_word_limit=250, index_terms={"min": 3, "max": 10})
    for target in ("review", "submission"):
        code, res = run("check_limits", ["--target", target])
        assert (code, rules(res)) == (0, []), target


def test_page_limit_exceeded_blocks_when_calibrated(td_project, profile):
    profile(calibrated=True, page_limit=0)
    code, res = run("check_limits")
    assert code == 2 and findings(res, "page_limit_exceeded")[0]["extra"]["pages"] == 1


def test_limits_on_uncalibrated_profile_are_warn(td_project, profile):
    profile(calibrated=False, page_limit=0, abstract_word_limit=10, index_terms=1)
    code, res = run("check_limits", ["--target", "review"])
    assert code == 1
    assert sorted(rules(res)) == ["abstract_too_long", "index_terms_count", "page_limit_exceeded", "profile_uncalibrated"]
    assert {f["severity"] for f in res["findings"]} == {"warn"}


def test_abstract_too_long_blocks(td_project, profile):
    profile(calibrated=True, abstract_word_limit=20)
    code, res = run("check_limits")
    assert code == 2
    f = findings(res, "abstract_too_long")[0]
    assert f["extra"] == {"words": 50, "limit": 20, "calibrated": True}
    assert f["file"] == "paper/sections/abstract.tex"


@pytest.mark.parametrize("spec", [{"min": 4}, 2, {"min": 1, "max": 2}])
def test_index_terms_count_blocks(td_project, profile, spec):
    profile(calibrated=True, index_terms=spec)
    code, res = run("check_limits")
    assert code == 2 and findings(res, "index_terms_count")[0]["extra"]["count"] == 3


def test_abstract_missing_is_warn(td_project, profile):
    profile(calibrated=True, abstract_word_limit=200)
    (td_project / "paper" / "sections" / "abstract.tex").unlink()
    code, res = run("check_limits")
    assert (code, rules(res)) == (1, ["abstract_missing"])


def test_pdf_missing_blocks(td_project):
    (td_project / "build" / "paper.pdf").unlink()
    code, res = run("check_limits")
    assert code == 2 and "pdf_missing" in rules(res)


def test_word_count_rules():
    """去注释、去命令；`\\EV` 与 `$…$` 各算一个词；`\\cite`/`\\ref` 的参数不算。"""
    tex = "We propose \\EV{k} method $x^2$ with \\cite{a} and~\\ref{b}. % a comment here\n\\textbf{Bold} words."
    assert count_words(tex) == 9
    assert count_words((TEX_FIXTURE / "paper" / "sections" / "abstract.tex").read_text(encoding="utf-8")) == 50


def test_bad_profile_shape_is_error(td_project, profile):
    profile(calibrated=True, index_terms=True)
    code, res = run("check_limits")
    assert (code, res["execution_status"]) == (2, "error")


def test_check_limits_is_read_only(td_project):
    before = snapshot(td_project)
    run("check_limits")
    assert snapshot(td_project) == before
