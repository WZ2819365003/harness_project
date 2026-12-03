"""2D · 匿名（最小）：`check_anonymization`——匿名投稿时 PDF 文字层与元数据不得含作者名/单位/邮箱。

切片 2 只生成署名视图，所以匿名项目用署名 PDF 必然泄露——这正是反例。
"""
from __future__ import annotations

from test_2d_helpers import findings, read_json, rules, run, snapshot, write_json


def _paper(root, **fields):
    doc = read_json(root / "config" / "paper.json")
    doc.update(fields)
    for k, v in list(doc.items()):
        if v is None:
            doc.pop(k)
    write_json(root / "config" / "paper.json", doc)


def test_signed_submission_is_silent(td_project):
    code, res = run("check_anonymization")
    assert (code, rules(res)) == (0, [])


def test_anonymous_with_signed_pdf_leaks_names_affiliations_emails(td_project):
    _paper(td_project, anonymous=True)
    code, res = run("check_anonymization")
    assert code == 2
    leaks = findings(res, "anonymization_leak")
    assert {f["extra"]["kind"] for f in leaks} == {"name", "affiliation", "email"}
    assert {f["extra"]["value"] for f in leaks if f["extra"]["kind"] == "name"} == {"Alice Example", "Bob Sample"}
    assert all(1 in f["extra"]["pages"] for f in leaks)


def test_double_blind_mode_counts_as_anonymous(td_project):
    _paper(td_project, submission_mode="double_blind", anonymous=None)
    code, res = run("check_anonymization")
    assert code == 2 and "anonymization_leak" in rules(res)


def test_metadata_leak_is_caught(td_project):
    """文字层干净、元数据 Author 泄露 → 仍阻断。"""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig = plt.figure(figsize=(3, 2))
    fig.text(0.1, 0.5, "An anonymous manuscript")
    fig.savefig(td_project / "build" / "paper.pdf", format="pdf", metadata={"Author": "Alice Example"})
    plt.close(fig)
    _paper(td_project, anonymous=True)
    code, res = run("check_anonymization")
    assert code == 2
    (leak,) = findings(res, "anonymization_leak")
    assert leak["extra"]["metadata_fields"] == ["Author"] and leak["extra"]["pages"] == []


def test_anonymous_with_authors_absent_from_pdf_passes(td_project):
    write_json(td_project / "config" / "authorship.json",
               {"authors": [{"name": "Zed Nobody", "affiliation": "Nowhere Institute", "email": "zed@nowhere.test"}]})
    _paper(td_project, anonymous=True)
    code, res = run("check_anonymization")
    assert (code, rules(res)) == (0, [])


def test_anonymous_without_any_author_info_is_unverifiable(td_project):
    (td_project / "config" / "authorship.json").unlink()
    _paper(td_project, anonymous=True)
    code, res = run("check_anonymization")
    assert code == 2 and rules(res) == ["anonymization_unverifiable"]


def test_anonymous_without_pdf_blocks(td_project):
    (td_project / "build" / "paper.pdf").unlink()
    _paper(td_project, anonymous=True)
    code, res = run("check_anonymization")
    assert code == 2 and rules(res) == ["pdf_missing"]


def test_check_anonymization_is_read_only(td_project):
    _paper(td_project, anonymous=True)
    before = snapshot(td_project)
    run("check_anonymization")
    assert snapshot(td_project) == before
