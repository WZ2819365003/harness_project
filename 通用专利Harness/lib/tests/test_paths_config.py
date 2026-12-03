import json
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import load_config  # noqa: E402


def _pillar(pid="P1", defects=("D1",), sub=2):
    return {
        "id": pid,
        "名称": "空调负荷热-电耦合可调能力建模方法",
        "对应缺陷": list(defects),
        "目标": "实现可调能力动态建模",
        "效果": "可调容量估算精度提升",
        "关键区别": "将舒适度约束经热动态方程反向映射为功率调节边界",
        "子点": [{"id": f"{pid}-{i}", "名称": f"子点{i}"} for i in range(1, sub + 1)],
    }


def _cfg(pillars=None, defects=None):
    return {
        "发明名称": "一种全链路协同感知的空调虚拟电厂调节方法",
        "技术领域": "虚拟电厂与电力需求侧响应",
        "支柱": pillars if pillars is not None else [_pillar()],
        "现有技术缺陷": defects
        if defects is not None
        else [{"id": "D1", "描述": "可调能力难以动态量化", "来源": "检索"}],
    }


def test_validate_config_accepts_minimal_valid():
    assert load_config.validate_config(_cfg()) == []


def test_validate_config_rejects_unknown_defect_ref():
    cfg = _cfg(pillars=[_pillar(defects=("D9",))])
    errs = load_config.validate_config(cfg)
    assert any("D9" in e for e in errs)


def test_validate_config_rejects_pillar_count_out_of_range():
    pillars = [_pillar(f"P{i}") for i in range(1, 6)]
    errs = load_config.validate_config(_cfg(pillars=pillars))
    assert any("支柱数" in e for e in errs)


def test_validate_config_rejects_subpoint_count_out_of_range():
    errs = load_config.validate_config(_cfg(pillars=[_pillar(sub=6)]))
    assert any("子点数" in e for e in errs)


def test_validate_config_accepts_four_subpoints_like_exemplar():
    """范例的 5.3 有 4 个小点——框架必须能表达自己的范例。"""
    assert load_config.validate_config(_cfg(pillars=[_pillar(sub=4)])) == []


def test_validate_config_rejects_unclaimed_defect():
    defects = [
        {"id": "D1", "描述": "a", "来源": "检索"},
        {"id": "D2", "描述": "b", "来源": "检索"},
    ]
    errs = load_config.validate_config(_cfg(defects=defects))
    assert any("D2" in e and "未被" in e for e in errs)


def test_validate_config_reports_missing_top_field():
    cfg = _cfg()
    del cfg["技术领域"]
    assert any("技术领域" in e for e in load_config.validate_config(cfg))


def test_pillars_and_defect_ids_read_from_config(tmp_path, monkeypatch):
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    (cfg_dir / "项目配置.json").write_text(
        json.dumps(_cfg(), ensure_ascii=False), encoding="utf-8"
    )
    monkeypatch.setattr(load_config, "CONFIG_DIR", cfg_dir)
    assert [p["id"] for p in load_config.pillars()] == ["P1"]
    assert load_config.defect_ids() == ["D1"]


def test_template_config_is_valid_shape():
    tpl = (
        pathlib.Path(__file__).resolve().parents[2]
        / "assets"
        / "templates"
        / "项目配置.template.json"
    )
    cfg = json.loads(tpl.read_text(encoding="utf-8"))
    # 模板是占位骨架：结构必须合法（3 支柱、每柱 3 子点、缺陷全被认领）
    assert load_config.validate_config(cfg) == []
