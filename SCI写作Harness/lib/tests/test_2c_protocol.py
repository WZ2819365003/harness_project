"""2C · 闸协议（设计稿 §5.1）：坏指针 / 非项目 → 2；中文帮助；能作为子进程跑（runner 的起法）；
阶段表 S3/S4 的闸条目指向本任务的脚本；`build_figure_spec_md.py`；`STYLE_VERSION` 与契约同步。"""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from d2_helpers import LIB_ROOT, rules, run_script

#: (脚本, 额外参数)
GATES = [
    ("check_figure_spec", []),
    ("check_figure_style", []),
    ("review_figures", ["--check"]),
    ("draw_figures", ["--dry-run"]),
    ("build_figure_spec_md", []),
]


@pytest.mark.parametrize("gate, extra", GATES)
def test_broken_project_pointer_exits_2(gate, extra, tmp_path, monkeypatch):
    monkeypatch.setenv("SCI_PROJECT", str(tmp_path / "没有这个项目"))
    code, result = run_script(gate, extra)
    assert (code, result["execution_status"], result["publication_eligible"]) == (2, "error", False)


@pytest.mark.parametrize("gate, extra", GATES)
def test_directory_without_config_is_not_a_project(gate, extra, tmp_path, monkeypatch):
    (tmp_path / "空壳").mkdir()
    monkeypatch.setenv("SCI_PROJECT", str(tmp_path / "空壳"))
    code, result = run_script(gate, extra)
    assert (code, result["execution_status"]) == (2, "error")


@pytest.mark.parametrize("gate, extra", GATES)
def test_help_is_chinese(gate, extra):
    proc = subprocess.run([sys.executable, str(LIB_ROOT / "scripts" / f"{gate}.py"), "--help"],
                          capture_output=True, text=True, check=False)
    assert proc.returncode == 0 and "--target" in proc.stdout and "审阅" in proc.stdout


@pytest.mark.parametrize("gate, extra", [("check_figure_spec", []), ("review_figures", ["--check"])])
def test_runs_as_subprocess_like_the_runner(gate, extra, c2_project):
    env = {**os.environ, "SCI_PROJECT": str(c2_project)}
    proc = subprocess.run(
        [sys.executable, str(LIB_ROOT / "scripts" / f"{gate}.py"), *extra, "--target", "review", "--json"],
        capture_output=True, text=True, env=env, check=False,
    )
    payload = json.loads(proc.stdout)
    assert payload["target"] == "review" and payload["execution_status"] == "ok"
    assert proc.returncode in (0, 1)


def test_stage_table_s3_s4_gates_point_at_2c_scripts():
    from core.state import gate_argv, load_stage_table

    table = load_stage_table()
    s3 = [gate_argv(g) for g in table.stage("S3").gates]
    s4 = [gate_argv(g) for g in table.stage("S4").gates]
    assert ("check_figure_spec.py",) in [tuple(a) for a in s3]
    assert [tuple(a) for a in s4] == [("check_figure_style.py",), ("review_figures.py", "--check")]
    for argv in [*s3, *s4]:
        assert (LIB_ROOT / "scripts" / argv[0]).is_file()
    assert "assets/contracts/图表风格契约.md" in table.stage("S4").rule_inputs


def test_build_figure_spec_md(c2_project):
    code, res = run_script("build_figure_spec_md", [])
    assert (code, rules(res)) == (0, [])
    md = (c2_project / "figures" / "spec.md").read_text("utf-8")
    assert md.startswith("# 图规格（由 `figures/figure_spec.json` 生成，勿手改）")
    assert "`fig_ablation`" in md and "`ape | model == baseline`" in md and "mean(ape) by model" in md


def test_build_figure_spec_md_refuses_invalid_spec(c2_project):
    p = c2_project / "figures" / "figure_spec.json"
    doc = json.loads(p.read_text("utf-8"))
    del doc["figures"][0]["kind"]
    p.write_text(json.dumps(doc, ensure_ascii=False))
    code, res = run_script("build_figure_spec_md", [])
    assert code == 2 and res["execution_status"] == "error"
    assert not (c2_project / "figures" / "spec.md").exists()


def test_contract_header_and_attribution():
    from figure_kit import sci_style

    text = sci_style.CONTRACT_PATH.read_text("utf-8")
    assert text.splitlines()[:3] == ["---", "version: 1.2", "---"]   # W7 升 1.1；W9-3 升 1.2
    assert sci_style.STYLE_VERSION == "1.2"
    assert ("Chen Liu. *figures4papers: Python scripts for high-quality figures*. GitHub, "
            "https://github.com/ChenLiu-1996/figures4papers （CC BY-NC 4.0）. "
            "本 harness 借鉴其图形设计原则，未复用其代码与文本。") in text
    for clause in ("C-01", "C-02", "C-03", "C-04", "C-05", "C-06", "C-07", "C-08", "C-09", "C-10", "C-11"):
        assert f"**{clause}" in text
