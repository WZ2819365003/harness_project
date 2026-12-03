"""2D · 审阅稿：`build_review_pdf`（S6 后置构建器）+ runner 真接线（`state.run("S6")`）。

对应计划 §3D、§6D-24：只接受 `compile_record.mode == review`；复制到 `输出/审阅稿/paper_REVIEW_ONLY.pdf`；
README 绑定 `pdf_sha`、`mode`、`gaps.review.json` sha 与缺口数；缺口清单与 `build_gap_report --target review` 同源。
"""
from __future__ import annotations

from core import state as st
from pdf_kit import compile_log as CL
from test_2d_helpers import build_and_compile, read_json, rules, run, write_json

REVIEW = ("输出", "审阅稿")


def _gaps(root, ids):
    write_json(root / "台账" / "gaps.review.json", {
        "version": 2, "target": "review",
        "gaps": [{"gap_id": g, "blocked_claims": [], "closing_condition": "c", "owner": "o",
                  "status": "open", "extra": {"stage": "S6"}} for g in ids],
    })
    return root / "台账" / "gaps.review.json"


def test_review_pdf_is_copied_and_bound(td_project):
    gaps_file = _gaps(td_project, ["pending:t1.k", "pending:t1.k", "layout_unverified:fig_demo"])
    code, res = run("build_review_pdf")
    assert (code, rules(res)) == (0, [])
    out = td_project.joinpath(*REVIEW)
    rec = read_json(td_project / "build" / "compile_record.json")
    assert CL.sha256_file(out / "paper_REVIEW_ONLY.pdf") == rec["pdf_sha"]
    readme = (out / "README.md").read_text(encoding="utf-8")
    assert readme.startswith("# 审阅稿｜未满足投稿条件")
    assert f"| pdf_sha | `{rec['pdf_sha']}` |" in readme
    assert "| mode | `review` |" in readme
    assert f"| gaps.review.json sha256 | `{CL.sha256_file(gaps_file)}` |" in readme
    assert "| 缺口数（按 gap_id 去重） | 2 |" in readme
    assert (td_project / "输出" / "证据缺口清单.review.md").is_file()


def test_final_build_is_refused(td_project):
    assert build_and_compile(td_project, "final")[0] == 0
    code, res = run("build_review_pdf")
    assert code == 2 and rules(res) == ["not_review_build"]
    assert not td_project.joinpath(*REVIEW, "paper_REVIEW_ONLY.pdf").exists()


def test_tampered_pdf_is_refused(td_project):
    p = td_project / "build" / "paper.pdf"
    data = bytearray(p.read_bytes())
    data[100] ^= 0xFF
    p.write_bytes(bytes(data))
    code, res = run("build_review_pdf")
    assert code == 2 and rules(res) == ["pdf_sha_mismatch"]
    assert not td_project.joinpath(*REVIEW, "paper_REVIEW_ONLY.pdf").exists()


def test_no_record_is_error(td_project):
    (td_project / "build" / "compile_record.json").unlink()
    code, res = run("build_review_pdf")
    assert (code, res["execution_status"]) == (2, "error")


def test_runner_s6_end_to_end(td_project):
    """真阶段表、真 runner：五闸以子进程（uv）跑、输出过 gate_result schema；PASS 后后置构建器出审阅稿。

    上游 S0–S5 在夹具里没跑过，所以用 `--force --reason`（只验 S6 接线；结论记 `forced_upstream:S6` 缺口）。
    """
    out = st.run("S6", "review", root=td_project, force=True, reason="2D 测试：只验 S6 接线")
    assert out.ran_gates
    assert out.gate_codes == {
        "check_compile.py": out.gate_codes["check_compile.py"],
        "check_limits.py": 1, "check_assembly.py": 0, "check_layout.py": 0, "check_anonymization.py": 0,
    }
    assert out.gate_codes["check_compile.py"] in (0, 1)
    assert out.status == "PASS" and out.exit_code == 1
    # W5：S6 的后置构建器还有 export_docx（每次编译通过自动重出 Word 稿 + md，内含 check_docx）与 compare_layout
    # （夹具没开 word_compare → 什么都不做、退 0）；export_docx 在夹具上只有提示级（退 0/1），不阻断
    assert set(out.builders) == {"build_review_pdf.py", "export_docx.py", "build_figure_issue_report.py", "compare_layout.py"}
    assert out.builders["build_review_pdf.py"] == 0 and out.builders["compare_layout.py"] == 0
    # W12：Word 稿之后写图问题清单（审阅稿与可编辑稿目录各一份）
    assert out.builders["build_figure_issue_report.py"] == 0
    assert (td_project / "输出" / "审阅稿" / "图问题清单.md").is_file()
    assert (td_project / "输出" / "可编辑稿" / "图问题清单.md").is_file()
    assert out.builders["export_docx.py"] in (0, 1)
    assert (td_project / "输出" / "可编辑稿" / "paper_editable.docx").is_file()
    assert (td_project / "输出" / "可编辑稿" / "paper.md").is_file()
    assert out.missing == []
    review = td_project.joinpath(*REVIEW)
    assert (review / "paper_REVIEW_ONLY.pdf").is_file()
    readme = (review / "README.md").read_text(encoding="utf-8")
    assert "`forced_upstream:S6`" in readme
    gaps = read_json(td_project / "台账" / "gaps.review.json")
    assert "forced_upstream:S6" in {g["gap_id"] for g in gaps["gaps"]}
    assert read_json(td_project / "台账" / "stages.json")["S6"]["review"]["status"] == "PASS"
