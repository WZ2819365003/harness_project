"""D5 · 活动项目指针的「无指针」分支——**不看本机状态**。

`test_paths.py::test_no_pointer_at_all_raises` 与 `::test_blank_env_falls_through_to_pointer`
在真树的 `.current_project` 非空时会 `pytest.skip`。D5 按任务卡跑了
`harness_start.py --new 城市负荷预测 --journal TII`（不带 `--no-switch`），指针从此指向真实验证项目，
那两条于是永远跳过——**一条只在「本机恰好没有活动项目」时才跑的测试，等于没有这条测试**。

这里把同样两个分支换成在 tmp 影子树上跑（`monkeypatch.setattr(paths, "HARNESS_ROOT", …)`，
与 `test_runner.py::harness_tree` 同一手法），本机指针指向谁都不影响结论。
原来的两条留给 fable 决定要不要改（回传里已提）。
"""
from __future__ import annotations

import pytest

from core import paths as P
from core.paths import ProjectPointerError


@pytest.fixture
def empty_tree(tmp_path, monkeypatch):
    """一棵没有 `.current_project` 的影子 harness 树。"""
    root = tmp_path / "harness"
    (root / "projects").mkdir(parents=True)
    monkeypatch.setattr(P, "HARNESS_ROOT", root)
    monkeypatch.delenv(P.ENV_VAR, raising=False)
    return root


def test_no_pointer_at_all_raises_regardless_of_this_machine(empty_tree):
    """既没有 env 也没有 `.current_project` → 抛错，**不回落到 HARNESS_ROOT**。"""
    with pytest.raises(ProjectPointerError) as exc:
        P.data_root()
    assert "没有活动项目" in str(exc.value)


def test_blank_env_falls_through_to_pointer_regardless_of_this_machine(empty_tree, monkeypatch):
    """空白的 `SCI_PROJECT` 当没设（不是当成「当前目录」），于是落到指针，指针也没有 → 抛错。"""
    monkeypatch.setenv(P.ENV_VAR, "   ")
    with pytest.raises(ProjectPointerError):
        P.data_root()


def test_empty_pointer_file_is_not_an_active_project(empty_tree):
    """指针文件存在但是空的 → 同样抛错。空文件不是「当前目录」，也不是 harness 根。"""
    (empty_tree / ".current_project").write_text("\n", encoding="utf-8")
    with pytest.raises(ProjectPointerError) as exc:
        P.data_root()
    assert "是空的" in str(exc.value)


def test_pointer_to_a_non_project_directory_raises(empty_tree):
    """指针指向一个存在但没有 `config/` 的目录 → 抛错，并把现有项目列出来。"""
    (empty_tree / "projects" / "不是项目").mkdir()
    (empty_tree / ".current_project").write_text("projects/不是项目\n", encoding="utf-8")
    with pytest.raises(ProjectPointerError) as exc:
        P.data_root()
    assert "不是项目" in str(exc.value)
