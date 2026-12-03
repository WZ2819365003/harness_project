"""W2 · word_diff：按书签逐段对照改过的 docx；新数字标 ⚠；书签丢失单列；**不写回 LaTeX**。"""
from __future__ import annotations

from scripts.word_diff import highlight, new_numbers
from test_w2_helpers import docx_path, findings, mutate_docx, rules, snapshot, word_diff

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _edited(root, tmp_path, fn, name="edited.docx"):
    return mutate_docx(root, fn, dst=tmp_path / name)


def _replace(old, new):
    def fn(d):
        n = 0
        for p in d.paragraphs:
            for r in p.runs:
                if old in r.text:
                    r.text = r.text.replace(old, new)
                    n += 1
        assert n, old
    return fn


def _report(root):
    (rep,) = sorted((root / "台账" / "word_diff").glob("*.md"))
    return rep.read_text(encoding="utf-8")


def test_unchanged_copy_reports_nothing(w2_project, tmp_path):
    code, res = word_diff(w2_project, docx_path(w2_project))
    assert code == 0 and res["findings"] == []
    rep = _report(w2_project)
    assert "改动 0 段" in rep and "书签丢失 0 段" in rep


def test_changed_number_is_flagged(w2_project, tmp_path):
    ed = _edited(w2_project, tmp_path, _replace("is 8.83.", "is 9.10."))
    code, res = word_diff(w2_project, ed)
    assert code == 1
    (f,) = findings(res, "word_diff_new_number")
    assert f["extra"] == {"paragraph_id": "exp.p1", "numbers": ["9.10"]}
    assert f["file"] == "paper/sections/experiments.tex"
    rep = _report(w2_project)
    assert "### exp.p1（`paper/sections/experiments.tex:" in rep
    assert "⚠ 新数字：`9.10`——须走台账：先登记 ledger_spec/method_facts，再用 \\EV/\\MF" in rep
    assert "~~8.83.~~ **9.10.**" in rep
    assert "该段原有渲染值：`\\EV[decimal_2]{td.demo.mape}` = 8.83" in rep


def test_text_only_edit_is_reported_without_warning(w2_project, tmp_path):
    ed = _edited(w2_project, tmp_path, _replace("fully synthetic", "entirely synthetic"))
    code, res = word_diff(w2_project, ed)
    assert code == 0 and res["findings"] == []
    rep = _report(w2_project)
    assert "改动 1 段" in rep and "### intro.p1" in rep and "~~fully~~ **entirely**" in rep


def test_existing_numbers_are_not_new(w2_project, tmp_path):
    """该段原文里已有的数字（渲染值、引用号）挪位置不算新数字。"""
    ed = _edited(w2_project, tmp_path, _replace("window of 28 days", "window of 28 days (see [1])"))
    code, res = word_diff(w2_project, ed)
    assert code == 0 and rules(res) == []


def test_bookmark_lost_listed_separately(w2_project, tmp_path):
    def drop(d):
        for bs in list(d.element.body.iter(f"{{{W}}}bookmarkStart")):
            if bs.get(f"{{{W}}}name") == "P_intro_p1":
                bs.getparent().remove(bs)

    ed = _edited(w2_project, tmp_path, drop)
    code, res = word_diff(w2_project, ed)
    assert code == 1
    (f,) = findings(res, "word_diff_bookmark_lost")
    assert f["extra"]["paragraph_id"] == "intro.p1"
    rep = _report(w2_project)
    lost = rep.split("## 书签丢失的段落")[1]
    assert "### intro.p1" in lost and "Short-term load forecasting" in lost


def test_stale_baseline_is_warned(w2_project, tmp_path):
    sec = w2_project / "paper" / "sections" / "experiments.tex"
    sec.write_text(sec.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    code, res = word_diff(w2_project, docx_path(w2_project))
    assert code == 1 and rules(res) == ["word_diff_baseline_stale"]


def test_word_diff_never_writes_latex(w2_project, tmp_path):
    ed = _edited(w2_project, tmp_path, _replace("is 8.83.", "is 9.10."))
    before = {k: v for k, v in snapshot(w2_project).items() if not k.startswith("台账/word_diff/")}
    word_diff(w2_project, ed)
    after = {k: v for k, v in snapshot(w2_project).items() if not k.startswith("台账/word_diff/")}
    assert after == before


def test_missing_inputs_are_execution_errors(w2_project, tmp_path):
    code, res = word_diff(w2_project, tmp_path / "nope.docx")
    assert code == 2 and res["execution_status"] == "error"
    (w2_project / "build" / "docx" / "export_record.json").unlink()
    code, res = word_diff(w2_project, docx_path(w2_project))
    assert code == 2 and "export_docx" in res["findings"][0]["message"]


def test_number_helpers():
    assert new_numbers("rose by +0.392 points [1]", "rose by +0.40 points [1], [3]") == ["0.40", "3"]
    assert new_numbers("a", "value 0.392", [{"text": "+0.392 points"}]) == []
    assert new_numbers("x", "model M5 and p_1") == []          # 字母后的数字不是数字 token（与 check_numbers 同口径）
    assert highlight("a b c", "a x c") == "a ~~b~~ **x** c"
