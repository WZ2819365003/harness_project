"""项目隔离：.current_project 指针的解析行为。

树里同时躺着多个项目，指针写错若静默回落到 harness 根，
后续脚本会报「项目配置不存在，先跑 harness_start.py --new」——
把人指向错误的修法。这里锁住"指错要当场说清楚"。
"""
import importlib
import sys
import pathlib

import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import _paths  # noqa: E402  收集期指针有效，先导入以拿到异常类
HARNESS_ROOT = SCRIPTS.parents[1]
POINTER = HARNESS_ROOT / ".current_project"


@pytest.fixture(autouse=True)
def _no_env_pin(monkeypatch):
    """PATENT_PROJECT 优先级高于 .current_project，不清掉就测不到指针行为。

    实测：跑测试的 shell 里 export 了 PATENT_PROJECT 之后，
    本文件里查指针的用例全部失真。
    """
    monkeypatch.delenv("PATENT_PROJECT", raising=False)


@pytest.fixture
def pointer():
    """改真实指针后必还原——它是全框架的活动项目开关。"""
    orig = POINTER.read_text(encoding="utf-8") if POINTER.exists() else None
    yield POINTER
    if orig is None:
        POINTER.unlink(missing_ok=True)
    else:
        POINTER.write_text(orig, encoding="utf-8")


def _reload():
    import _paths
    return importlib.reload(_paths)


def test_dangling_pointer_raises_with_available_projects(pointer):
    pointer.write_text("projects/根本不存在的项目\n", encoding="utf-8")
    # reload 会重新定义异常类，抛出的与顶层导入拿到的不是同一个类对象，
    # 故按基类 RuntimeError 捕获、再按类名断言。
    with pytest.raises(RuntimeError) as e:
        _reload()
    assert type(e.value).__name__ == "ProjectPointerError"
    msg = str(e.value)
    assert "根本不存在的项目" in msg
    assert "现有项目" in msg, "报错要列出可选项目，否则还得自己去 ls"
    assert "--new" in msg and ".current_project" in msg, "两条修法都要给"


def test_valid_pointer_resolves_to_that_project(pointer):
    real = next(d for d in (HARNESS_ROOT / "projects").glob("*")
                if (d / "config" / "项目配置.json").exists())
    pointer.write_text(f"projects/{real.name}\n", encoding="utf-8")
    m = _reload()
    assert m.DATA_ROOT == real.resolve()
    assert m.project_name() == real.name


def test_missing_pointer_falls_back_to_harness_root(pointer):
    """指针缺失是"还没建项目"，不是"指错了"——保持旧的兼容回落。"""
    pointer.unlink(missing_ok=True)
    m = _reload()
    assert m.DATA_ROOT == m.HARNESS_ROOT
    assert "无活动项目" in m.project_name()


def test_env_var_pins_project_against_pointer_flips(pointer, monkeypatch):
    """长流程的护栏：另一个会话把 .current_project 切走，本次流水线也不该跟着漂。

    实测踩过：一条流水线跑到一半，指针被切到别的项目，
    图片回填读了错的根、渲染出件落进了别人的 输出/。
    """
    projs = sorted(d for d in (HARNESS_ROOT / "projects").glob("*")
                   if (d / "config" / "项目配置.json").exists())
    mine, other = projs[0], projs[-1]
    assert mine != other, "需要至少两个项目才能验证隔离"
    pointer.write_text(f"projects/{other.name}\n", encoding="utf-8")   # 别人切走了指针
    monkeypatch.setenv("PATENT_PROJECT", f"projects/{mine.name}")      # 我钉死了自己的
    m = _reload()
    assert m.DATA_ROOT == mine.resolve(), "环境变量必须压过 .current_project"


def test_env_var_pointing_nowhere_raises(pointer, monkeypatch):
    monkeypatch.setenv("PATENT_PROJECT", "projects/不存在")
    with pytest.raises(RuntimeError) as e:
        _reload()
    assert "PATENT_PROJECT" in str(e.value)
