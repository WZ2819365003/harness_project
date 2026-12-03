"""事实表 + 数值台账生成（build_fact_sheet.py）。

夹具全用抽象量名（a、b、r.g1.x、表甲），不含任何行业词。
核心验收：生成的「台账 × 事实表」能被 check_numeric_consistency.check_anchored 原样回读通过。
"""
from __future__ import annotations

import copy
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

import build_fact_sheet as bfs  # noqa: E402
import check_numeric_consistency as cnc  # noqa: E402


def _const(v, fmt="g", unit=""):
    return {"类型": "常量", "值": v, "显示": format(v, fmt), "单位": unit, "格式": fmt, "出处": "参数"}


def _der(v, expr, inputs, fmt=".2f", tol=0.01, unit=""):
    return {"类型": "派生", "值": v, "显示": format(v, fmt), "单位": unit, "格式": fmt,
            "表达式": expr, "入": inputs, "容差": tol, "出处": "算例"}


def make_result() -> dict:
    q = {"a": _const(2.5), "b": _const(4)}
    rows_jia = []
    ck_jia = {}
    for i in (1, 2, 3):
        x = 2.5 * i
        q[f"r.g{i}.x"] = _der(x, "a*n", {"a": 2.5, "n": i}, unit="m")
        # 入 里写已登记键名：应在台账里落成数
        q[f"r.g{i}.y"] = _der(x + 4, "x+b", {"x": f"r.g{i}.x", "b": 4}, unit="m")
        rows_jia.append({"组": f"g{i}", "x": x, "y": x + 4})
        ck_jia[f"g{i}/x"] = f"r.g{i}.x"
        ck_jia[f"g{i}/y"] = f"r.g{i}.y"
    # 表乙：1 行 × 8 数据列 → 自动转置；第 1 列是常量 a
    cols_yi = [{"标题": f"量{i} $q_{{{i}}}$", "键": f"c{i}", "单位": "", "格式": ".2f"} for i in range(1, 9)]
    row_yi = {"组": "s1"}
    ck_yi = {}
    for i in range(1, 9):
        if i == 1:
            row_yi["c1"] = 2.5
            ck_yi["s1/c1"] = "a"
        else:
            q[f"w.{i}"] = _der(2.5 * i, "a*i", {"a": 2.5, "i": i})
            row_yi[f"c{i}"] = 2.5 * i
            ck_yi[f"s1/c{i}"] = f"w.{i}"
    # 表丙：分组拆成两张
    q["u.1"] = _der(1.25, "a/2", {"a": 2.5})
    q["v.1"] = _der(10.0, "a*b", {"a": 2.5, "b": 4})
    q["d"] = {"类型": "声明", "值": "12.5%", "显示": "12.5%", "出处": "示意统计值"}
    q["t"] = {"类型": "文本", "值": "档一", "显示": "档一"}
    return {
        "模型指纹": "f" * 64, "引擎指纹": "e" * 64, "生成时间": "2026-01-01T00:00:00",
        "量": q,
        "表": {
            "表甲": {"行键": "组", "布局": "横排", "行": rows_jia, "单元格键": ck_jia,
                   "列": [{"标题": "量A $x$", "键": "x", "单位": "m", "格式": ".2f"},
                          {"标题": "$y$", "键": "y", "单位": "m", "格式": ".2f"}]},
            "表乙": {"行键": "组", "布局": "转置", "布局声明": "自动", "行": [row_yi],
                   "单元格键": ck_yi, "列": cols_yi},
            "表丙": {"行键": "组", "布局": "横排", "行": [{"组": "h1", "u": 1.25, "v": 10.0}],
                   "单元格键": {"h1/u": "u.1", "h1/v": "v.1"},
                   "列": [{"标题": "量U", "键": "u", "单位": "", "格式": ".2f"},
                          {"标题": "量V", "键": "v", "单位": "", "格式": ".2f"}],
                   "分组": [["u"], ["v"]], "分组表名": ["表丙之一", "表丙之二"]},
        },
    }


def _sample(ledger, name):
    return [it for it in ledger["校验项"] if it["名称"] == name][0]["样本"]


# ─── 核心：生成物能被 check_anchored 回读 ─────────────────────────────────────

def test_build_self_verifies_with_check_anchored():
    out = bfs.build(make_result())
    assert out["errors"] == []
    errs, anchored, loose = cnc.check_anchored(out["ledger"], out["md"])
    assert errs == []
    # 表甲 6 格 + 表乙 8 格（含常量 a）+ 表丙 2 格
    assert anchored == 16
    assert cnc.check(out["ledger"], out["md"]) == []


def test_column_locator_is_header_without_formula_and_unit():
    out = bfs.build(make_result())
    loc = _sample(out["ledger"], "r.g1.x")[0]["位置"]
    assert loc == {"表": "表甲", "行": "g1", "列": "量A"}
    assert loc["列"] == cnc._strip_col_key("量A $x$")
    # 纯公式表头去掉后为空：退回表头全文，仍须唯一命中
    assert _sample(out["ledger"], "r.g1.y")[0]["位置"]["列"] == "$y$"


def test_inputs_by_key_name_become_numbers():
    out = bfs.build(make_result())
    assert _sample(out["ledger"], "r.g2.y")[0]["入"] == {"x": 5.0, "b": 4}


def test_constants_and_constant_location():
    out = bfs.build(make_result())
    led = out["ledger"]
    assert led["常量"] == {"a": 2.5, "b": 4}
    assert led["常量位置"]["a"] == {"表": "表乙", "行": "量1", "列": "s1"}
    assert "d" not in led["常量"] and led["_声明"] == {"d": "12.5%"}


def test_tampered_cell_is_caught():
    out = bfs.build(make_result())
    md = out["md"].replace("| g2 | 5.00 |", "| g2 | 5.50 |")
    assert md != out["md"]
    errs, _, _ = cnc.check_anchored(out["ledger"], md)
    assert errs and "5.5" in errs[0]


# ─── 版式：转置 / 分组 / 单位说明 ────────────────────────────────────────────

def test_auto_transpose_shape_and_ledger_follow_it():
    out = bfs.build(make_result())
    assert "[TABLE: 表乙]\n\n| 量 | s1 |" in out["md"]
    assert "| 量2 $q_{2}$ | 5.00 |" in out["md"]
    loc = _sample(out["ledger"], "w.2")[0]["位置"]
    assert loc == {"表": "表乙", "行": "量2", "列": "s1"}


@pytest.mark.parametrize("n_rows,n_cols,want", [
    (2, 8, "转置"), (1, 9, "转置"), (3, 8, "横排"), (2, 7, "横排"),
])
def test_auto_layout_rule(n_rows, n_cols, want):
    assert bfs._resolve_layout("自动", n_rows, n_cols) == want


def test_explicit_layout_and_bad_layout():
    assert bfs._resolve_layout("横排", 1, 20) == "横排"
    assert bfs._resolve_layout("转置", 10, 2) == "转置"
    with pytest.raises(bfs.BuildError):
        bfs._resolve_layout("竖排", 1, 1)


def test_model_declaration_overrides_result_layout():
    res = make_result()
    model = {"表格": [{"名": "表乙", "布局": "横排"}]}
    out = bfs.build(res, model)
    assert out["errors"] == []
    assert "[TABLE: 表乙]\n\n| 组 | 量1 $q_{1}$ |" in out["md"]


def test_grouping_splits_into_named_tables():
    out = bfs.build(make_result())
    assert "[TABLE: 表丙之一]" in out["md"] and "[TABLE: 表丙之二]" in out["md"]
    assert "[TABLE: 表丙]" not in out["md"]
    assert _sample(out["ledger"], "v.1")[0]["位置"]["表"] == "表丙之二"


def test_grouping_length_mismatch_is_error():
    res = make_result()
    res["表"]["表丙"]["分组表名"] = ["只有一个"]
    with pytest.raises(bfs.BuildError, match="等长"):
        bfs.build(res)


def test_grouping_unknown_column_is_error():
    res = make_result()
    res["表"]["表丙"]["分组"] = [["u"], ["zz"]]
    with pytest.raises(bfs.BuildError, match="zz"):
        bfs.build(res)


def test_unit_note_and_header_keeps_only_name():
    out = bfs.build(make_result())
    assert "单位说明：表中各量单位均为 m。" in out["md"]
    assert "| 组 | 量A $x$ | $y$ |" in out["md"]
    assert bfs.unit_note([{"标题": "p", "键": "p", "单位": "s"}, {"标题": "q", "键": "q"}]) == \
        "单位说明：p 的单位为 s；其余列无单位。"


def test_data_dictionary_lists_every_quantity():
    res = make_result()
    out = bfs.build(res)
    dic = out["md"].split("## 数据字典", 1)[1]
    assert "| 键 | 显示值 | 单位 | 类型 | 说明/表达式 |" in dic
    for k in res["量"]:
        assert f"| `{k}` |" in dic
    assert "| `d` | 12.5% |  | 声明 | 示意统计值 |" in dic
    assert "`a*n`" in dic
    # 数据字典是裸表：不能被当成数据表解析（否则会与 [TABLE:] 表抢位置匹配）
    assert all(t["名"] != "数据字典" for t in cnc.parse_tables(out["md"]))


# ─── 失败与降级 ──────────────────────────────────────────────────────────────

def test_derived_value_not_reproducible_fails():
    res = make_result()
    res["量"]["r.g2.x"]["值"] = 5.3          # a*n = 5.0，超出容差 0.01
    out = bfs.build(res)
    assert any("r.g2.x" in e for e in out["errors"])


def test_table_cell_disagrees_with_quantity_fails():
    res = make_result()
    res["表"]["表甲"]["行"][1]["x"] = 5.3    # 表里写 5.30，登记量为 5.0
    out = bfs.build(res)
    assert any("不一致" in e and "r.g2.x" in e for e in out["errors"])


def test_rounded_constant_is_warned_not_anchored():
    res = make_result()
    res["量"]["k"] = _const(0.123456)
    res["表"]["表丙"]["列"].append({"标题": "量K", "键": "k", "单位": "", "格式": ".2f"})
    res["表"]["表丙"]["行"][0]["k"] = 0.123456
    res["表"]["表丙"]["单元格键"]["h1/k"] = "k"
    res["表"]["表丙"]["分组"][1].append("k")
    out = bfs.build(res)
    assert out["errors"] == []
    assert "k" not in out["ledger"]["常量位置"]
    assert any("舍入" in w for w in out["warnings"])


def test_substring_row_labels_are_warned_not_anchored():
    res = make_result()
    res["量"]["z.1"] = _der(1.0, "n", {"n": 1})
    res["量"]["z.10"] = _der(10.0, "n", {"n": 10})
    res["表"]["表丁"] = {"行键": "序", "布局": "横排",
                       "行": [{"序": 1, "z": 1.0}, {"序": 10, "z": 10.0}],
                       "单元格键": {"1/z": "z.1", "10/z": "z.10"},
                       "列": [{"标题": "量Z", "键": "z", "单位": "", "格式": ".1f"}]}
    out = bfs.build(res)
    assert out["errors"] == []
    assert "位置" not in _sample(out["ledger"], "z.1")[0]      # "1" 是 "10" 的子串
    assert "位置" in _sample(out["ledger"], "z.10")[0]
    assert any("无法唯一定位" in w for w in out["warnings"])


def test_missing_quantities_object_is_error():
    with pytest.raises(bfs.BuildError, match="量"):
        bfs.build({"表": {}})


# ─── CLI ─────────────────────────────────────────────────────────────────────

def _run(project: Path, *args: str):
    env = os.environ.copy()
    env["PATENT_PROJECT"] = str(project)
    r = subprocess.run([sys.executable, str(SCRIPTS / "build_fact_sheet.py"), *args],
                       capture_output=True, text=True, cwd=str(HARNESS), env=env, timeout=60)
    return r.returncode, r.stdout + r.stderr


def _project(tmp_path: Path, result: dict | None) -> Path:
    proj = tmp_path / "proj"
    (proj / "config").mkdir(parents=True)
    if result is not None:
        (proj / "config" / "算例结果.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return proj


def test_cli_help():
    rc, out = _run(HARNESS, "--help")
    assert rc == 0 and "算例结果" in out


def test_cli_noop_without_model(tmp_path):
    rc, out = _run(_project(tmp_path, None))
    assert rc == 0 and "未启用算例模型" in out


def test_cli_model_without_result_fails(tmp_path):
    proj = _project(tmp_path, None)
    (proj / "config" / "算例模型.json").write_text("{}", encoding="utf-8")
    rc, out = _run(proj)
    assert rc == 1 and "example_engine.py --run" in out


def test_cli_writes_pair_and_gate_passes(tmp_path):
    proj = _project(tmp_path, make_result())
    rc, out = _run(proj)
    assert rc == 0, out
    md = (proj / "config" / "实施例数据事实表.md").read_text(encoding="utf-8")
    led = json.loads((proj / "config" / "数值台账.json").read_text(encoding="utf-8"))
    errs, anchored, _ = cnc.check_anchored(led, md)
    assert errs == [] and anchored == 16


def test_cli_self_verify_failure_writes_nothing(tmp_path):
    res = make_result()
    res["量"]["r.g2.x"]["值"] = 5.3
    proj = _project(tmp_path, res)
    rc, out = _run(proj)
    assert rc == 1 and "未落盘" in out
    assert not (proj / "config" / "实施例数据事实表.md").exists()
    assert not (proj / "config" / "数值台账.json").exists()


def test_cli_layout_overflow_exits_2_but_writes(tmp_path):
    res = make_result()
    long_cols = [{"标题": f"第{i}个相当冗长的量的名称", "键": f"L{i}", "单位": "", "格式": "g"} for i in range(8)]
    res["表"]["表戊"] = {"行键": "组", "布局": "横排", "单元格键": {}, "列": long_cols,
                       "行": [{"组": f"m{j}", **{f"L{i}": i + j for i in range(8)}} for j in range(3)]}
    proj = _project(tmp_path, res)
    rc, out = _run(proj)
    assert rc == 2, out
    assert "表戊" in out and "↳" in out
    assert (proj / "config" / "实施例数据事实表.md").exists()
    assert (proj / "config" / "数值台账.json").exists()


def test_percent_cell_is_warned_not_anchored():
    res = make_result()
    res["量"]["pc"] = {**_der(0.125, "a/20", {"a": 2.5}, fmt=".1%"), "显示": "12.5%", "舍入值": 0.125}
    res["表"]["表丙"]["列"].append({"标题": "量P", "键": "p", "单位": "", "格式": ".1%"})
    res["表"]["表丙"]["行"][0]["p"] = 0.125
    res["表"]["表丙"]["单元格键"]["h1/p"] = "pc"
    res["表"]["表丙"]["分组"][0].append("p")
    out = bfs.build(res)
    assert out["errors"] == []
    assert "| h1 | 1.25 | 12.5% |" in out["md"]
    assert "位置" not in _sample(out["ledger"], "pc")[0]
    assert any("百分数" in w for w in out["warnings"])


def test_unit_note_groups_same_unit():
    cols = [{"标题": "p", "键": "p", "单位": "s"}, {"标题": "q", "键": "q", "单位": "s"},
            {"标题": "r", "键": "r", "单位": "m"}]
    assert bfs.unit_note(cols) == "单位说明：p、q 的单位为 s；r 的单位为 m。"


def test_rounded_value_is_used_for_ledger():
    res = make_result()
    # 引擎口径：值 = 原值，舍入值 = 显示串对应的数；台账与表格都按读者看到的数
    res["量"]["u.1"].update({"值": 1.2549, "显示": "1.25", "舍入值": 1.25})
    res["表"]["表丙"]["行"][0]["u"] = 1.25
    out = bfs.build(res)
    assert out["errors"] == []
    assert _sample(out["ledger"], "u.1")[0]["值"] == 1.25


_TPL = HARNESS / "assets" / "templates"


@pytest.mark.skipif(not ((SCRIPTS / "example_engine.py").exists()
                         and (_TPL / "算例模型.template.json").exists()
                         and (_TPL / "算例引擎.template.py").exists()),
                    reason="算例引擎或模板尚未就位")
def test_end_to_end_with_engine_templates(tmp_path):
    """模板模型 → example_engine.py --run → build_fact_sheet.py → check_anchored 通过。"""
    import shutil
    proj = _project(tmp_path, None)
    (proj / "config" / "工作底稿").mkdir()
    shutil.copy2(_TPL / "算例模型.template.json", proj / "config" / "算例模型.json")
    shutil.copy2(_TPL / "算例引擎.template.py", proj / "config" / "工作底稿" / "算例引擎.py")
    env = os.environ.copy()
    env["PATENT_PROJECT"] = str(proj)
    r = subprocess.run([sys.executable, str(SCRIPTS / "example_engine.py"), "--run"],
                       capture_output=True, text=True, cwd=str(HARNESS), env=env, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    rc, out = _run(proj)
    assert rc in (0, 2), out
    md = (proj / "config" / "实施例数据事实表.md").read_text(encoding="utf-8")
    led = json.loads((proj / "config" / "数值台账.json").read_text(encoding="utf-8"))
    errs, anchored, _ = cnc.check_anchored(led, md)
    assert errs == [] and anchored > 0
    assert cnc.check(led, "") == []


def test_declared_row_key_column_not_duplicated():
    """声明列里就有行键那一列时，首列不再重复（曾出现「指标 | 指标 | …」）。"""
    import build_fact_sheet as bfs
    t = {"名": "表甲", "行键": "名", "布局": "横排", "单元格键": {}, "行键列": True,
         "列": [{"标题": "名称", "键": "名"}, {"标题": "x", "键": "x"}],
         "行": [{"名": "甲", "x": 1}, {"名": "乙", "x": 2}]}
    header, body, _ = bfs.render_table(t, {})
    assert header == ["名称", "x"]
    assert body[0][0] == "甲" and len(body[0]) == 2


def test_row_key_column_can_be_hidden():
    import build_fact_sheet as bfs
    t = {"名": "表乙", "行键": "格", "布局": "横排", "单元格键": {}, "行键列": False,
         "列": [{"标题": "h", "键": "h"}, {"标题": "j", "键": "j"}],
         "行": [{"格": "1/a", "h": 1, "j": "a"}]}
    header, body, _ = bfs.render_table(t, {})
    assert header == ["h", "j"] and body == [["1", "a"]]
