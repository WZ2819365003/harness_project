import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import retrieve_prior_art as rpa  # noqa: E402

MD = """# 现有技术底稿（内部工作底稿，不进正文）

## D1 静态参数评估可调能力
- 技术要点：现有系统以额定功率、报装容量等静态参数评估可调能力
- 缺陷：无法反映不同工况下的实际可调容量变化
- 来源：检索

## D2 目标分解未纳入用户侧约束
- 技术要点：以电网侧调节量最大化为目标做分解
- 缺陷：忽视用户舒适度扰动，执行中易被终止
- 来源：自有资料
"""

CFG = {
    "发明名称": "x",
    "技术领域": "y",
    "支柱": [
        {
            "id": "P1",
            "名称": "A",
            "对应缺陷": ["D1"],
            "目标": "t",
            "效果": "e",
            "关键区别": "k",
            "子点": [{"id": "P1-1", "名称": "a"}, {"id": "P1-2", "名称": "b"}],
        }
    ],
    "现有技术缺陷": [{"id": "D1", "描述": "d", "来源": "检索"}],
}


def test_parse_reads_all_entries():
    items = rpa.parse_prior_art(MD)
    assert [i["id"] for i in items] == ["D1", "D2"]
    assert items[0]["缺陷"].startswith("无法反映")
    assert items[1]["来源"] == "自有资料"


def test_check_passes_when_entries_cover_pillars():
    assert rpa.check(CFG, rpa.parse_prior_art(MD)) == []


def test_check_reports_when_fewer_defects_than_pillars():
    cfg = dict(CFG)
    cfg["支柱"] = CFG["支柱"] + [
        {
            "id": "P2",
            "名称": "B",
            "对应缺陷": ["D1"],
            "目标": "t",
            "效果": "e",
            "关键区别": "k",
            "子点": [{"id": "P2-1", "名称": "a"}, {"id": "P2-2", "名称": "b"}],
        },
        {
            "id": "P3",
            "名称": "C",
            "对应缺陷": ["D1"],
            "目标": "t",
            "效果": "e",
            "关键区别": "k",
            "子点": [{"id": "P3-1", "名称": "a"}, {"id": "P3-2", "名称": "b"}],
        },
    ]
    one = rpa.parse_prior_art(MD.split("## D2")[0])
    errs = rpa.check(cfg, one)
    assert any("缺陷条目数" in e for e in errs)


def test_check_reports_missing_source():
    md = MD.replace("- 来源：检索", "- 来源：")
    errs = rpa.check(CFG, rpa.parse_prior_art(md))
    assert any("来源" in e and "D1" in e for e in errs)


def test_init_report_contains_one_section_per_defect():
    md = rpa.init_report(CFG)
    assert "## D1" in md
    assert "内部工作底稿" in md, "底稿必须写明不进正文"


def test_check_rejects_unfilled_skeleton():
    """骨架预填了缺陷与来源，但技术要点是占位符——未检索就放行是闸门失效。"""
    md = rpa.init_report(CFG)
    errs = rpa.check(CFG, rpa.parse_prior_art(md))
    assert any("技术要点" in e for e in errs)


def test_check_rejects_missing_tech_point():
    md = MD.replace("- 技术要点：现有系统以额定功率、报装容量等静态参数评估可调能力", "- 技术要点：")
    errs = rpa.check(CFG, rpa.parse_prior_art(md))
    assert any("技术要点" in e and "D1" in e for e in errs)
