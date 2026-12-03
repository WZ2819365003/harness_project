

def test_formula_density_not_judged_for_non_algorithm_patents(tmp_path, monkeypatch):
    """装置/结构类不按算法类范例比公式密度——否则每份装置稿都永远顶着一条假警告。

    终审的公式下限对它们本来就自动关闭；颗粒度对照若不同口径关闭，
    这条警告会常年为真，把整块对照一起变成噪声。
    """
    import acceptance_check as m
    comp = {"正文": {"本稿": 4568.7, "范例": 3485, "达成度": 1.31},
            "公式": {"本稿": 3.0, "范例": 20.7, "达成度": 0.14,
                     "不适用": "装置/结构/工艺类：载体是构件与配合关系，公式不作要求"},
            "图": {"本稿": 4.0, "范例": 3.7, "达成度": 1.08},
            "表": {"本稿": 4.3, "范例": 5.3, "达成度": 0.82}}
    txt, ok = m.render_report({"发明名称": "某装置", "算法类": False}, [], comp)
    assert "明显偏薄" not in txt
    assert "偏薄项" not in txt
    assert "不适用" in txt
    # 机械项一条没跑也没有判断项复核记录时，标题不许打无条件的「✅ 通过」
    assert ok and "**验收结论：✅ 通过**" not in txt and "判断项待核" in txt
