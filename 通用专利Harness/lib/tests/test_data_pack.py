"""任务书数据包（build_writing_tasks._data_pack）+ 验收登记 + 契约底线。

夹具全用抽象量名（a、b.c、eff.r、表甲），不含任何行业词。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[2]
SCRIPTS = HARNESS / "lib" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import build_writing_tasks as bwt  # noqa: E402
import load_config  # noqa: E402

MODEL = {
    "版本": 1,
    "载体": {"名称": "载体甲", "参数": {"cap": {"值": 120, "单位": "u", "符号": "$C$", "说明": "规模"}}},
    "参数": {
        "a": {"值": 0.98, "范围": [0.95, 0.99], "单位": "", "符号": "$\\lambda$", "支柱": "P1", "说明": "系数甲"},
        "k2": {"值": 20, "单位": "", "符号": "$\\kappa$", "支柱": "P2", "说明": "系数乙"},
        "g": {"值": 3, "单位": "s", "符号": "$g$", "说明": "公共量"},
        "h": {"值": 5, "单位": "", "符号": "$h$", "说明": "未登记量"},
    },
    "声明值": {"d": {"值": "12.5%", "出处": "示意统计值", "用于": "第7章效果表"}},
}
RESULTS = {
    "模型指纹": "x",
    "量": {
        "cap": {"类型": "常量", "值": 120, "显示": "120"},
        "a": {"类型": "常量", "值": 0.98, "显示": "0.98"},
        "k2": {"类型": "常量", "值": 20, "显示": "20"},
        "g": {"类型": "常量", "值": 3, "显示": "3"},
        "b.c": {"类型": "派生", "值": 26.0, "显示": "26.00", "出处": "中间量"},
        "eff.r": {"类型": "派生", "值": 0.3, "显示": "30.0%", "表达式": "1-b/c", "出处": "统计"},
        "m.q": {"类型": "派生", "值": 7.0, "显示": "7.0", "出处": "效果对比"},
        "d": {"类型": "声明", "值": "12.5%", "显示": "12.5%", "出处": "示意统计值"},
    },
    "表": {"表甲": {}},
}
FACT = "# 事实表\n\n[TABLE: 表甲]\n\n| 行 | x |\n|---|---|\n| r1 | 1.00 |\n\n## 数据字典\n\n| 键 | 显示值 |\n|---|---|\n| a | 0.98 |\n"


def setup_cfg(d: Path, *, results: bool = True, conv: bool = True) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    (d / "算例模型.json").write_text(json.dumps(MODEL, ensure_ascii=False), encoding="utf-8")
    if results:
        (d / "算例结果.json").write_text(json.dumps(RESULTS, ensure_ascii=False), encoding="utf-8")
    (d / "实施例数据事实表.md").write_text(FACT, encoding="utf-8")
    if conv:
        (d / "符号与公式约定.md").write_text("# 约定\n\n符号甲全文记为 $\\lambda$。\n", encoding="utf-8")
    return d


P1 = {"id": "P1", "名称": "支柱一", "子点": [{"id": "P1-1", "名称": "小点一"}, {"id": "P1-2", "名称": "小点二"}]}


def test_pack_empty_without_model_or_results(tmp_path):
    assert bwt._data_pack(5, {"支柱": P1}, tmp_path) == ""
    d = setup_cfg(tmp_path / "c", results=False)
    for ch in (5, 6, 7):
        assert bwt._data_pack(ch, {"支柱": P1}, d) == ""


def test_ch5_param_table_filtered_by_pillar_and_inlines_convention(tmp_path):
    d = setup_cfg(tmp_path)
    pack = bwt._data_pack(5, {"支柱": P1}, d)
    assert "## 二之一、参数与符号（算例模型）" in pack
    assert "`{{a}}`" in pack and "0.95~0.99" in pack      # 本支柱
    assert "`{{g}}`" in pack and "`{{cap}}`" in pack      # 无支柱标注的公共量 + 载体参数
    assert "{{k2}}" not in pack                           # 别的支柱
    assert "未登记为量" in pack and "{{h}}" not in pack     # 没登记的参数不给引用
    assert "符号甲全文记为" in pack
    pack2 = bwt._data_pack(5, {"支柱": {"id": "P2"}}, d)
    assert "{{k2}}" in pack2 and "{{a}}" not in pack2


def test_ch6_inlines_fact_sheet_and_rules(tmp_path):
    d = setup_cfg(tmp_path)
    pack = bwt._data_pack(6, {"支柱": P1}, d)
    assert "[TABLE: 表甲]" in pack and "## 数据字典" in pack
    assert "{{键}}" in pack and "不得自造数字" in pack and "[TABLE: 表名]" in pack


def test_ch7_lists_declared_and_effect_quantities(tmp_path):
    d = setup_cfg(tmp_path)
    pack = bwt._data_pack(7, {"支柱": P1}, d)
    assert "`{{d}}`" in pack and "示意统计值" in pack
    assert "`{{eff.r}}`" in pack and "`{{m.q}}`" in pack
    assert "{{b.c}}" not in pack


def test_ch3_ch4_have_no_pack(tmp_path):
    d = setup_cfg(tmp_path)
    assert bwt._data_pack(3, {"支柱": P1}, d) == ""
    assert bwt._data_pack(4, {"支柱": P1}, d) == ""


def _cfg():
    return {"发明名称": "一种量甲处理方法", "技术领域": "通用领域",
            "支柱": [dict(P1, 目标="目标一", 效果="效果一", 关键区别="区别一", 对应缺陷=["D1"])],
            "现有技术缺陷": [{"id": "D1", "描述": "缺陷一"}]}


def test_render_injects_pack_only_when_model_enabled(tmp_path, monkeypatch):
    cfg = _cfg()
    p = cfg["支柱"][0]
    block6 = {"id": "P1", "章": 6, "支柱": p, "子点": None, "标题": "支柱一", "锚": "P1"}
    block5 = {"id": "P1-1", "章": 5, "支柱": p, "子点": p["子点"][0], "标题": "小点一", "锚": "P1-1"}

    monkeypatch.setattr(load_config, "CONFIG_DIR", tmp_path / "空")
    plain6 = bwt.render(cfg, block6)
    assert "## 二之一" not in plain6 and "本项目启用了算例模型" not in plain6

    monkeypatch.setattr(load_config, "CONFIG_DIR", setup_cfg(tmp_path / "c"))
    md6 = bwt.render(cfg, block6)
    assert md6.index("## 二、项目事实") < md6.index("## 二之一") < md6.index("## 三、实施例走哪条路")
    assert "本项目启用了算例模型" in md6
    md5 = bwt.render(cfg, block5)
    assert "## 二之一、参数与符号（算例模型）" in md5


def test_acceptance_registers_data_layer_gates_before_numeric_gate():
    import acceptance_check as acc

    names = [m[0] for m in acc.MECHANICAL]
    cmds = {m[0]: m[1] for m in acc.MECHANICAL}
    for n in ("算例模型校验", "数据引用解析", "表头一行率"):
        assert n in names and names.index(n) < names.index("数值复算闸")
        assert dict((m[0], m[2]) for m in acc.MECHANICAL)[n] is True
    assert cmds["算例模型校验"] == ["check_example_model.py"]
    assert cmds["数据引用解析"] == ["resolve_data_refs.py", "--check"]
    assert cmds["表头一行率"] == ["check_table_headers.py", "--min", "0.70"]


def test_contract_common_floor_has_data_ref_rule():
    s = bwt._contract_slice(6)
    head = s.split("\n---\n")[0]
    assert "通用底线" in head and "启用算例模型的项目，数字一律 `{{键}}` 引用" in head
