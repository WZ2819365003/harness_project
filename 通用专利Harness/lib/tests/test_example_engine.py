"""算例引擎（example_engine.py）测试。

夹具全用抽象量名（a、b.c、x、表甲），不含任何行业词。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HARNESS = Path(__file__).resolve().parents[2]
SCRIPTS = HARNESS / "lib" / "scripts"
TEMPLATES = HARNESS / "assets" / "templates"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import check_example_model as cem  # noqa: E402
import example_engine as ee  # noqa: E402
from example_engine import Engine, EngineError, format_value  # noqa: E402


def _model(**over) -> dict:
    m = {
        "版本": 1,
        "引擎": "工作底稿/算例引擎.py",
        "载体": {"名称": "对象甲", "参数": {"cap": {"值": 100, "单位": "单位A", "符号": "$C$", "说明": "规模"}}},
        "参数": {"w": {"值": 0.4, "范围": [0.2, 0.6], "符号": "$w$", "支柱": "P1", "格式": ".2f", "说明": "权重"}},
        "声明值": {"eff.old": {"值": "12.0%", "出处": "示意统计值", "用于": "第7章"}},
    }
    m.update(over)
    return m


def _run_cli(project: Path, *args) -> subprocess.CompletedProcess:
    env = {**os.environ, "PATENT_PROJECT": str(project)}
    return subprocess.run([sys.executable, str(SCRIPTS / "example_engine.py"), *args],
                          capture_output=True, text=True, env=env)


def _project_from_templates(tmp_path: Path) -> Path:
    cfg = tmp_path / "config"
    (cfg / "工作底稿").mkdir(parents=True)
    shutil.copy(TEMPLATES / "算例模型.template.json", cfg / "算例模型.json")
    shutil.copy(TEMPLATES / "算例引擎.template.py", cfg / "工作底稿" / "算例引擎.py")
    return tmp_path


# ---------- 显示格式 ----------

@pytest.mark.parametrize("x,fmt,want", [
    (2.675, ".2f", "2.68"),        # 半档进位（float 内建 format 给 2.67）
    (0.125, ".2f", "0.13"),        # 非银行家舍入
    (-0.125, ".2f", "-0.13"),
    (0.2265, ".1%", "22.7%"),
    (26.0, "g", "26"),
    (0.4485, "g", "0.4485"),
    (2.5, "d", "3"),
    (0.0123, "+.4f", "+0.0123"),
    (1250.0, ".1e", "1.3e+03"),
    (1234.5, ",.0f", "1,235"),
    (-0.001, ".2f", "0.00"),       # 不印 -0.00
])
def test_format_value_half_up(x, fmt, want):
    assert format_value(x, fmt) == want


def test_display_quantum():
    assert ee.display_quantum("26.02") == pytest.approx(0.01)
    assert ee.display_quantum("22.6%") == pytest.approx(0.001)
    assert ee.display_quantum("3") == pytest.approx(1)


# ---------- derive ----------

def test_derive_auto_value_and_display():
    E = Engine({})
    E.const("a", 1.5)
    got = E.derive("b.c", expr="a*x+1", inputs={"a": "a", "x": 2.345}, fmt=".2f", unit="单位A")
    q = E.entry("b.c")
    assert q["类型"] == "派生"
    assert q["值"] == pytest.approx(1.5 * 2.345 + 1)          # 原值
    assert q["显示"] == "4.52"                                  # 4.5175 → 半档进位
    assert got == pytest.approx(4.52)                           # 返回舍入值
    assert q["入"] == {"a": 1.5, "x": 2.345}                    # 键引用在「入」里落成数
    assert q["入键"] == {"a": "a"}
    assert q["容差"] == pytest.approx(0.01)                     # 缺省 = 显示末位一个单位


def test_derive_given_value_within_tol_ok():
    E = Engine({})
    E.derive("m", expr="(a+b)/2", inputs={"a": 1.0, "b": 2.05}, value=1.53, tol=0.01, fmt=".2f")
    q = E.entry("m")
    assert q["值"] == 1.53 and q["复算"] == pytest.approx(1.525)


def test_derive_given_value_beyond_tol_raises():
    E = Engine({})
    with pytest.raises(EngineError) as ei:
        E.derive("m.bad", expr="a*b", inputs={"a": 2, "b": 3}, value=6.5, tol=0.1)
    msg = str(ei.value)
    for part in ("m.bad", "a*b", "6", "6.5", "容差"):
        assert part in msg
    assert not E.has("m.bad")


def test_derive_input_chain_uses_rounded_value():
    E = Engine({})
    E.const("a", 0.4485, fmt=".2f")                 # 印出来是 0.45
    E.derive("b", expr="a*10", inputs={"a": "a"}, fmt=".1f")
    assert E.entry("b")["值"] == pytest.approx(4.5)   # 按印出来的 0.45 算
    E2 = Engine({}, chain="原值")
    E2.const("a", 0.4485, fmt=".2f")
    E2.derive("b", expr="a*10", inputs={"a": "a"}, fmt=".3f")
    assert E2.entry("b")["值"] == pytest.approx(4.485)


def test_derive_unregistered_input_key_raises():
    E = Engine({})
    with pytest.raises(EngineError, match="未登记的键「no.such」"):
        E.derive("b", expr="a+1", inputs={"a": "no.such"})


def test_derive_expr_outside_inputs_raises():
    E = Engine({})
    with pytest.raises(EngineError, match="求值失败"):
        E.derive("b", expr="a+q", inputs={"a": 1})


def test_derive_text_input_rejected():
    E = Engine({})
    E.text("t", "甲档")
    with pytest.raises(EngineError, match="文本"):
        E.derive("b", expr="a+1", inputs={"a": "t"})


def test_key_rules_and_duplicates():
    E = Engine({})
    E.const("a.b:1", 1)
    with pytest.raises(EngineError, match="重复登记"):
        E.const("a.b:1", 2)
    with pytest.raises(EngineError, match="不合法"):
        E.const("有 空格", 1)
    with pytest.raises(EngineError, match="尚未登记"):
        E.get("zzz")


def test_const_returns_rounded_and_get_text():
    E = Engine({})
    assert E.const("a", 3.14159, fmt=".2f") == pytest.approx(3.14)
    assert E.get("a", raw=True) == pytest.approx(3.14159)
    E.text("t", "0.4~0.6")
    assert E.get("t") == "0.4~0.6"


def test_declare_requires_src_and_keeps_text():
    E = Engine({})
    E.declare("eff.x", "22.6%", src="示意统计值")
    assert E.entry("eff.x")["值"] == "22.6%" and E.entry("eff.x")["类型"] == "声明"
    E.declare("eff.y", 0.085, src="示意统计值", fmt=".1%")
    assert E.entry("eff.y")["显示"] == "8.5%"
    with pytest.raises(EngineError, match="出处"):
        E.declare("eff.z", 1)


def test_model_declared_values_registered_at_init_and_import_params():
    E = Engine(_model())
    assert E.entry("eff.old")["类型"] == "声明" and E.entry("eff.old")["出处"] == "示意统计值"
    added = E.import_params()
    assert set(added) == {"cap", "w"}
    w = E.entry("w")
    assert w["类型"] == "常量" and w["显示"] == "0.40" and w["符号"] == "$w$"
    assert w["范围"] == [0.2, 0.6] and w["支柱"] == "P1" and w["出处"] == "参数.w"
    assert E.params("cap") == 100
    with pytest.raises(EngineError, match="没有参数「nope」"):
        E.params("nope")


# ---------- bin ----------

def test_bin_left_closed_right_open():
    edges, labels = [0, 10, 20], ["L", "H"]
    assert Engine.bin(0, edges, labels) == "L"
    assert Engine.bin(9.999, edges, labels) == "L"
    assert Engine.bin(10, edges, labels) == "H"          # 左闭
    assert Engine.bin(20, edges, labels) == "H"          # 有界末档含右端
    with pytest.raises(EngineError, match="之外"):
        Engine.bin(20.1, edges, labels)
    with pytest.raises(EngineError, match="之外"):
        Engine.bin(-1, edges, labels)


def test_bin_open_last_bin_with_inf():
    edges = [0, 0.2, 0.4, float("inf")]
    labels = ["低", "中", "高"]
    assert Engine.bin(0.2, edges, labels) == "中"
    assert Engine.bin(0.4, edges, labels) == "高"
    assert Engine.bin(1e9, edges, labels) == "高"
    # labels == edges 个数：末档开口
    assert Engine.bin(5, [0, 1], ["x", "y"]) == "y"


def test_bin_right_closed_and_bad_args():
    assert Engine.bin(10, [0, 10, 20], ["L", "H"], right_open=False) == "L"
    assert Engine.bin(0, [0, 10, 20], ["L", "H"], right_open=False) == "L"
    with pytest.raises(EngineError, match="严格递增"):
        Engine.bin(1, [0, 0, 1], ["a", "b"])
    with pytest.raises(EngineError, match="labels 个数"):
        Engine.bin(1, [0, 1], ["a", "b", "c", "d"])


def test_assert_():
    Engine.assert_(True, "不会触发")
    with pytest.raises(EngineError, match="引擎自检失败：甲不成立"):
        Engine.assert_(False, "甲不成立")


# ---------- table ----------

def _decl_table(**over):
    t = {"名": "表甲", "来源": "r", "行键": "行", "行序": ["g1", "g2"],
         "列": [{"标题": "$x$", "键": "x", "单位": "单位A", "格式": ".1f"},
               {"标题": "$y$", "键": "y", "格式": ".2f"}], "布局": "自动"}
    t.update(over)
    return t


def _fill(E):
    for g, x in (("g1", 1.0), ("g2", 2.0)):
        E.const(f"r.{g}.x", x, fmt=".1f")
        E.derive(f"r.{g}.y", expr="x*1.5", inputs={"x": f"r.{g}.x"}, fmt=".2f")


def test_table_declared_cell_key_mapping_and_extra_keys_ignored():
    E = Engine({"表格": [_decl_table()]})
    _fill(E)
    rows = [{"行": "g2", "x": 2.0, "y": 3.0, "多余": 9}, {"行": "g1", "x": 1.0, "y": 1.5, "多余": 8}]
    t = E.table("表甲", rows)
    assert [r["行"] for r in t["行"]] == ["g1", "g2"]              # 按声明的行序
    assert "多余" not in t["行"][0]
    assert t["单元格键"] == {"g1/x": "r.g1.x", "g1/y": "r.g1.y", "g2/x": "r.g2.x", "g2/y": "r.g2.y"}
    assert t["布局"] == "横排" and t["来源"] == "r"
    assert t["呈现"]["表头"] == ["行", "$x$", "$y$"]
    assert t["呈现"]["行"][0] == ["g1", "1.0", "1.50"]


def test_table_autofill_from_registered_keys():
    E = Engine({"表格": [_decl_table()]})
    _fill(E)
    t = E.table("表甲")
    assert t["行"][1] == {"行": "g2", "x": 2.0, "y": 3.0}
    assert len(t["单元格键"]) == 4


def test_table_row_order_mismatch_raises():
    E = Engine({"表格": [_decl_table()]})
    _fill(E)
    with pytest.raises(EngineError, match="行序不一致"):
        E.table("表甲", [{"行": "g1", "x": 1.0, "y": 1.5}])


def test_table_undeclared_value_mapping_and_text_cells():
    E = Engine({})
    E.const("a", 7.25, fmt=".2f", unit="单位A")
    E.const("b", 3.0)
    E.const("b2", 3.0)                     # 与 b 同值 → 该格不映射（不唯一）
    t = E.table("表乙", [{"项": "甲", "u": 7.25, "v": 3.0, "档": "高"}], row_key="项")
    assert t["单元格键"] == {"甲/u": "a"}
    u = t["列"][0]
    assert u["单位"] == "单位A" and u["格式"] == ".2f"   # 未声明的列取对上登记量的单位/格式
    assert t["行"][0]["档"] == "高"
    assert t["呈现"]["行"][0] == ["甲", "7.25", "3", "高"]


def test_table_transposed_layout_and_auto_rule():
    cols = [{"标题": f"$c_{i}$", "键": f"c{i}", "格式": ".1f"} for i in range(8)]
    E = Engine({"表格": [{"名": "表丙", "行键": "行", "列": cols, "布局": "自动"},
                         {"名": "表丁", "行键": "行", "列": cols[:2], "布局": "转置"}]})
    row = {"行": "g1", **{f"c{i}": float(i) for i in range(8)}}
    t = E.table("表丙", [row])
    assert t["布局"] == "转置" and t["布局声明"] == "自动"      # 1 行 × 8 列 → 转置
    t2 = E.table("表丁", [row, {**row, "行": "g2"}])
    assert t2["布局"] == "转置"
    assert t2["呈现"]["表头"] == ["量", "g1", "g2"]
    assert t2["呈现"]["行"] == [["$c_0$", "0.0", "0.0"], ["$c_1$", "1.0", "1.0"]]
    E3 = Engine({"表格": [{"名": "表戊", "行键": "行", "列": cols[:7], "布局": "自动"}]})
    assert E3.table("表戊", [row])["布局"] == "横排"                # 7 列不转置


# ---------- finish / runner ----------

def test_finish_selftest_and_write(tmp_path):
    mp = tmp_path / "算例模型.json"
    ep = tmp_path / "引擎.py"
    rp = tmp_path / "算例结果.json"
    model = {"版本": 1, "引擎": "引擎.py", "自检": [{"名": "上界", "断言": "{{b.c}} < 10 and not {{a}} == 0"}]}
    mp.write_text(json.dumps(model, ensure_ascii=False), encoding="utf-8")
    ep.write_text("def run(E):\n    pass\n", encoding="utf-8")
    E = Engine(model, model_path=mp, engine_path=ep, result_path=rp)
    E.const("a", 2)
    E.derive("b.c", expr="a*3", inputs={"a": "a"})
    res = E.finish()
    assert rp.exists()
    saved = json.loads(rp.read_text(encoding="utf-8"))
    assert saved["模型指纹"] == cem.sha256_file(mp) and saved["引擎指纹"] == cem.sha256_file(ep)
    assert saved["自检"][0]["结果"] is True and res["量"]["b.c"]["显示"] == "6"

    E2 = Engine({"自检": [{"名": "上界", "断言": "{{b.c}} < 5"}]})
    E2.const("b.c", 6)
    with pytest.raises(EngineError, match="模型自检不成立"):
        E2.finish(write=False)
    E3 = Engine({"自检": [{"名": "引用", "断言": "{{nope}} < 5"}]})
    with pytest.raises(EngineError, match="nope"):
        E3.finish(write=False)


def test_run_engine_requires_run_function(tmp_path):
    cfg = tmp_path / "config"
    (cfg / "工作底稿").mkdir(parents=True)
    (cfg / "算例模型.json").write_text(json.dumps(_model(), ensure_ascii=False), encoding="utf-8")
    (cfg / "工作底稿" / "算例引擎.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(EngineError, match=r"run\(E\)"):
        ee.run_engine(cfg / "算例模型.json")


def test_template_end_to_end_cli(tmp_path):
    proj = _project_from_templates(tmp_path)
    r = _run_cli(proj, "--run")
    assert r.returncode == 0, r.stdout + r.stderr
    res = json.loads((proj / "config" / "算例结果.json").read_text(encoding="utf-8"))
    types = {q["类型"] for q in res["量"].values()}
    assert types == {"常量", "派生", "声明", "文本"}
    assert res["表"]["表甲 逐时段计算表"]["单元格键"]["T2/z"] == "calc.T2.z"
    assert all(s["结果"] for s in res["自检"])

    p = _run_cli(proj, "--print", "sum.z_mean")
    assert p.returncode == 0 and "\"显示\": \"20.57\"" in p.stdout
    assert _run_cli(proj, "--print", "no.such").returncode == 1
    lst = _run_cli(proj, "--list", "calc.T1")
    assert lst.returncode == 0 and "calc.T1.z" in lst.stdout and "calc.T2.z" not in lst.stdout


def test_cli_run_failure_is_nonzero_and_chinese(tmp_path):
    proj = _project_from_templates(tmp_path)
    eng = proj / "config" / "工作底稿" / "算例引擎.py"
    eng.write_text(eng.read_text(encoding="utf-8").replace("value=20.57", "value=25.0"), encoding="utf-8")
    r = _run_cli(proj, "--run")
    assert r.returncode == 1
    assert "sum.z_mean" in r.stdout and "对不上" in r.stdout
    assert not (proj / "config" / "算例结果.json").exists()


def test_cli_noop_without_model(tmp_path):
    (tmp_path / "config").mkdir()
    for args in (["--run"], ["--list"]):
        r = _run_cli(tmp_path, *args)
        assert r.returncode == 0 and "未启用算例模型" in r.stdout
    h = _run_cli(tmp_path, "--help")
    assert h.returncode == 0 and "--run" in h.stdout


def test_template_result_feeds_fact_sheet(tmp_path):
    """与下游契约：模板引擎的结果能被 build_fact_sheet 生成台账并通过锚定自验。"""
    bfs = pytest.importorskip("build_fact_sheet")
    proj = _project_from_templates(tmp_path)
    cfg = proj / "config"
    res = ee.run_engine(cfg / "算例模型.json")
    model = json.loads((cfg / "算例模型.json").read_text(encoding="utf-8"))
    out = bfs.build(res, model)
    assert out["errors"] == [], out["errors"]
    assert out["anchored"] > 0


# ---------- 红线 ----------

INDUSTRY_WORDS = ("光伏", "电价", "辐照", "风电", "储能", "负荷", "电网", "逆变器", "组件温度")


@pytest.mark.parametrize("path", [
    SCRIPTS / "example_engine.py", SCRIPTS / "check_example_model.py",
    TEMPLATES / "算例模型.template.json", TEMPLATES / "算例引擎.template.py",
])
def test_no_industry_words_in_mechanism(path):
    text = path.read_text(encoding="utf-8")
    assert not [w for w in INDUSTRY_WORDS if w in text]
