"""算例模型校验闸（check_example_model.py）测试。

夹具全用抽象量名（a、b.c、x、表甲），不含任何行业词。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HARNESS = Path(__file__).resolve().parents[2]
SCRIPTS = HARNESS / "lib" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import check_example_model as cem  # noqa: E402
import example_engine as ee  # noqa: E402

ENGINE_SRC = """
def run(E):
    E.import_params()
    E.derive("b.c", expr="a*2", inputs={"a": "a"}, fmt=".1f")
"""


def _base_model() -> dict:
    return {
        "版本": 1,
        "引擎": "工作底稿/算例引擎.py",
        "参数": {"a": {"值": 1.5, "范围": [1, 2], "说明": "量A"}},
        "时间轴": {"时序约束": [{"量": "b.c", "生成": "2026-01-09T18:00", "使用": "2026-01-10"}]},
        "表格": [{"名": "表甲", "行键": "行", "列": [{"标题": "x", "键": "x"}, {"标题": "y", "键": "y"}],
                  "分组": [["x"], ["y"]], "分组表名": ["表甲之一", "表甲之二"]}],
        "自检": [{"名": "上界", "断言": "{{b.c}} < 4"}],
    }


def _write_project(tmp_path: Path, model: dict, engine: str = ENGINE_SRC) -> Path:
    cfg = tmp_path / "config"
    (cfg / "工作底稿").mkdir(parents=True, exist_ok=True)
    (cfg / "算例模型.json").write_text(json.dumps(model, ensure_ascii=False), encoding="utf-8")
    (cfg / "工作底稿" / "算例引擎.py").write_text(engine, encoding="utf-8")
    return cfg


def _cli(project: Path, *args) -> subprocess.CompletedProcess:
    env = {**os.environ, "PATENT_PROJECT": str(project)}
    return subprocess.run([sys.executable, str(SCRIPTS / "check_example_model.py"), *args],
                          capture_output=True, text=True, env=env)


def test_valid_model_passes(tmp_path):
    cfg = _write_project(tmp_path, _base_model())
    assert cem.validate_model(_base_model(), cfg) == []
    state, errs, notes = cem.run_checks(cfg)
    assert state == "ok" and errs == [] and notes          # 尚无结果：提示但不判失败


def test_timing_constraint_reversed_fails(tmp_path):
    m = _base_model()
    m["时间轴"]["时序约束"][0].update({"生成": "2026-01-10T08:00", "使用": "2026-01-10"})
    errs = cem.validate_model(m, _write_project(tmp_path, m))
    assert any("时序约束[b.c]" in e and "早于使用" in e for e in errs)
    m["时间轴"]["时序约束"][0].update({"生成": "不是时间"})
    assert any("ISO" in e for e in cem.validate_model(m, tmp_path / "config"))


@pytest.mark.parametrize("mutate,needle", [
    (lambda m: m.pop("版本"), "缺字段「版本」"),
    (lambda m: m.update({"引擎": "工作底稿/无此文件.py"}), "引擎脚本不存在"),
    (lambda m: m["参数"].update({"有 空格": {"值": 1}}), "不合法"),
    (lambda m: m["参数"]["a"].update({"值": 3}), "范围"),
    (lambda m: m["参数"]["a"].pop("值"), "缺「值」"),
    (lambda m: m["表格"][0]["列"][1].update({"键": ""}), "「键」为空"),
    (lambda m: m["表格"][0].update({"分组表名": ["只有一个"]}), "等长"),
    (lambda m: m["表格"][0].update({"布局": "竖排"}), "布局"),
    (lambda m: m.update({"自检": [{"名": "空"}]}), "缺「断言」"),
    (lambda m: m.update({"载体": {"参数": {"a": {"值": 1}}}}), "只能登记一处"),
])
def test_model_errors_are_named(tmp_path, mutate, needle):
    m = _base_model()
    mutate(m)
    cfg = _write_project(tmp_path, m)
    errs = cem.validate_model(m, cfg)
    assert any(needle in e for e in errs), errs


def test_result_fresh_then_stale(tmp_path):
    cfg = _write_project(tmp_path, _base_model())
    ee.run_engine(cfg / "算例模型.json", cfg / "算例结果.json")
    state, errs, _ = cem.run_checks(cfg)
    assert state == "ok", errs

    m = _base_model()
    m["参数"]["a"]["说明"] = "改过"
    (cfg / "算例模型.json").write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    state, errs, _ = cem.run_checks(cfg)
    assert state == "fail" and any("STALE" in e and "--run" in e for e in errs)

    ee.run_engine(cfg / "算例模型.json", cfg / "算例结果.json")
    assert cem.run_checks(cfg)[0] == "ok"
    eng = cfg / "工作底稿" / "算例引擎.py"
    eng.write_text(eng.read_text(encoding="utf-8") + "\n# 改动\n", encoding="utf-8")
    state, errs, _ = cem.run_checks(cfg)
    assert state == "fail" and any("STALE" in e and "引擎" in e for e in errs)


def test_selftest_false_in_result_fails(tmp_path):
    cfg = _write_project(tmp_path, _base_model())
    res = ee.run_engine(cfg / "算例模型.json", cfg / "算例结果.json")
    res["量"]["b.c"]["值"] = 9.0                         # 结果被手改：自检不再成立
    (cfg / "算例结果.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    state, errs, _ = cem.run_checks(cfg)
    assert state == "fail" and any("自检[上界] 不成立" in e for e in errs)


def test_eval_with_refs():
    vals = {"a.b:1": 2.0, "x": 3.0, "t": "文本"}
    assert cem.eval_with_refs("{{a.b:1}} * x", vals) == 6.0
    assert cem.eval_with_refs("{{a.b:1}} < 3 and not x == 4", vals)
    assert not cem.eval_with_refs("{{a.b:1}} > 3 or x < 1", vals)
    with pytest.raises(KeyError, match="nope"):
        cem.eval_with_refs("{{nope}} + 1", vals)
    with pytest.raises(ValueError, match="不是数值"):
        cem.eval_with_refs("{{t}} + 1", vals)


def test_cli_noop_without_model(tmp_path):
    (tmp_path / "config").mkdir()
    r = _cli(tmp_path)
    assert r.returncode == 0 and "未启用算例模型" in r.stdout


def test_cli_fail_and_pass(tmp_path):
    m = _base_model()
    m["时间轴"]["时序约束"][0]["生成"] = "2026-01-11"
    _write_project(tmp_path, m)
    r = _cli(tmp_path)
    assert r.returncode == 1 and "早于使用" in r.stdout
    _write_project(tmp_path, _base_model())
    r = _cli(tmp_path)
    assert r.returncode == 0 and "通过" in r.stdout
    assert _cli(tmp_path, "--help").returncode == 0
