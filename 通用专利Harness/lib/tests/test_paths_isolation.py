"""项目隔离：.current_project 指针的解析行为。

树里同时躺着多个项目，指针写错若静默回落到 harness 根，
后续脚本会报「项目配置不存在，先跑 harness_start.py --new」——
把人指向错误的修法。这里锁住"指错要当场说清楚"。
"""
from pathlib import Path
import runpy
import shutil
from types import SimpleNamespace

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.fixture
def pointer(tmp_path, monkeypatch):
    monkeypatch.delenv("PATENT_PROJECT", raising=False)
    scripts = tmp_path / "lib" / "scripts"
    scripts.mkdir(parents=True)
    shutil.copyfile(SCRIPTS / "_paths.py", scripts / "_paths.py")
    for name in ("项目甲", "项目乙"):
        config = tmp_path / "projects" / name / "config"
        config.mkdir(parents=True)
        (config / "项目配置.json").write_text("{}", encoding="utf-8")
    return tmp_path / ".current_project"


def _load(pointer):
    script = pointer.parent / "lib" / "scripts" / "_paths.py"
    return SimpleNamespace(**runpy.run_path(str(script)))


def test_dangling_pointer_raises_with_available_projects(pointer):
    pointer.write_text("projects/根本不存在的项目\n", encoding="utf-8")
    with pytest.raises(RuntimeError) as e:
        _load(pointer)
    assert type(e.value).__name__ == "ProjectPointerError"
    msg = str(e.value)
    assert "根本不存在的项目" in msg
    assert "现有项目" in msg, "报错要列出可选项目，否则还得自己去 ls"
    assert "--new" in msg and ".current_project" in msg, "两条修法都要给"


def test_valid_pointer_resolves_to_that_project(pointer):
    real = next(d for d in (pointer.parent / "projects").glob("*")
                if (d / "config" / "项目配置.json").exists())
    pointer.write_text(f"projects/{real.name}\n", encoding="utf-8")
    m = _load(pointer)
    assert m.DATA_ROOT == real.resolve()
    assert m.project_name() == real.name


def test_missing_pointer_falls_back_to_harness_root(pointer):
    """指针缺失是"还没建项目"，不是"指错了"——保持旧的兼容回落。"""
    pointer.unlink(missing_ok=True)
    m = _load(pointer)
    assert m.DATA_ROOT == m.HARNESS_ROOT
    assert "无活动项目" in m.project_name()


def test_env_var_pins_project_against_pointer_flips(pointer, monkeypatch):
    """长流程的护栏：另一个会话把 .current_project 切走，本次流水线也不该跟着漂。

    实测踩过：一条流水线跑到一半，指针被切到别的项目，
    图片回填读了错的根、渲染出件落进了别人的 输出/。
    """
    projs = sorted(d for d in (pointer.parent / "projects").glob("*")
                   if (d / "config" / "项目配置.json").exists())
    mine, other = projs[0], projs[-1]
    assert mine != other, "需要至少两个项目才能验证隔离"
    pointer.write_text(f"projects/{other.name}\n", encoding="utf-8")   # 别人切走了指针
    monkeypatch.setenv("PATENT_PROJECT", f"projects/{mine.name}")      # 我钉死了自己的
    m = _load(pointer)
    assert m.DATA_ROOT == mine.resolve(), "环境变量必须压过 .current_project"


def test_env_var_pointing_nowhere_raises(pointer, monkeypatch):
    monkeypatch.setenv("PATENT_PROJECT", "projects/不存在")
    with pytest.raises(RuntimeError) as e:
        _load(pointer)
    assert "PATENT_PROJECT" in str(e.value)
