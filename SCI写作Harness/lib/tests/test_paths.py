"""路径单一真源：环境变量优先、坏指针硬报错、不回落（计划 §3.2 / 用例 1）。"""
from __future__ import annotations

from pathlib import Path

import pytest

from core import paths as P
from core.paths import ProjectPointerError


def test_harness_root_is_repo_root(harness_root):
    assert P.HARNESS_ROOT == harness_root
    assert (P.HARNESS_ROOT / "assets" / "contracts" / "阶段表.json").is_file()


# ——————————— SCI_PROJECT 优先 ———————————

def test_env_var_wins_over_current_project(tmp_project):
    """仓库根的 .current_project 是空的（解析它会抛错）。这里能解析出来，就证明 env 优先。"""
    proj = tmp_project("synthetic")
    assert P.data_root() == proj.resolve()


def test_env_var_accepts_relative_path(monkeypatch):
    """相对路径按 HARNESS_ROOT 解析，不按 cwd——脚本在哪跑都一样。"""
    monkeypatch.setenv("SCI_PROJECT", "lib/tests/fixtures/synthetic")
    assert P.data_root() == (P.HARNESS_ROOT / "lib/tests/fixtures/synthetic").resolve()


def test_project_name_points_at_the_copy(tmp_project):
    tmp_project("real_t1", as_name="20260922_城市负荷预测")
    assert P.project_name() == "20260922_城市负荷预测"


# ——————————— 坏指针硬报错，不回落 ———————————

def test_missing_dir_raises(monkeypatch, tmp_path):
    monkeypatch.setenv("SCI_PROJECT", str(tmp_path / "并不存在"))
    with pytest.raises(ProjectPointerError) as e:
        P.data_root()
    assert "不存在" in str(e.value)


def test_not_a_project_raises(monkeypatch, tmp_path):
    """目录存在但缺 config/ —— 这不是项目，不能当项目用。"""
    (tmp_path / "空壳").mkdir()
    monkeypatch.setenv("SCI_PROJECT", str(tmp_path / "空壳"))
    with pytest.raises(ProjectPointerError) as e:
        P.data_root()
    assert "config" in str(e.value)


def test_pointer_to_file_raises(monkeypatch, tmp_path):
    f = tmp_path / "一个文件"
    f.write_text("x", encoding="utf-8")
    monkeypatch.setenv("SCI_PROJECT", str(f))
    with pytest.raises(ProjectPointerError):
        P.data_root()



# ——————————— project_paths ———————————

EXPECTED_KEYS = {
    "root", "config", "inputs", "evidence", "evidence_data", "evidence_predictions",
    "bib", "outline", "figures", "paper", "sections", "tables", "build",
    "ledger_dir", "output", "revision",
}


def test_project_paths_keys_and_values(tmp_project):
    proj = tmp_project("synthetic")
    p = P.project_paths()
    assert EXPECTED_KEYS <= set(p)
    assert p["root"] == proj.resolve()
    assert p["config"] == proj.resolve() / "config"
    assert p["evidence_data"] == proj.resolve() / "evidence" / "data"
    assert p["sections"] == proj.resolve() / "paper" / "sections"
    # 中文目录名按家族规矩落盘，键名是英文
    assert p["ledger_dir"].name == "台账"
    assert p["output"].name == "输出"


def test_project_paths_accepts_explicit_root(tmp_path):
    p = P.project_paths(tmp_path)
    assert p["root"] == tmp_path
    assert p["build"] == tmp_path / "build"


def test_fixture_dirs_exist(tmp_project):
    proj = tmp_project("synthetic")
    p = P.project_paths()
    for key in ("config", "inputs", "evidence", "evidence_data", "outline", "sections"):
        assert p[key].is_dir(), key
    assert (p["evidence"] / "ledger_spec.json").is_file()
    assert (p["outline"] / "assertions.lock.json").is_file()
    assert proj.name == "synthetic"


# ——————————— 框架层资源路径 ———————————

def test_framework_resource_paths_exist():
    assert P.stage_table_path().is_file()
    assert (P.contracts_dir() / "闸协议.md").is_file()
    assert (P.contracts_dir() / "任务卡模板.md").is_file()
    assert P.schemas_dir().is_dir()
    assert P.journal_profile("TII", "regular_paper", "initial").is_file()


def test_journal_profile_only_builds_path():
    """不存在的画像只返回路径，不抛错——存在性由 check_scoping 判并记 block。"""
    p = P.journal_profile("NOPE", "regular_paper", "initial")
    assert isinstance(p, Path)
    assert not p.exists()
