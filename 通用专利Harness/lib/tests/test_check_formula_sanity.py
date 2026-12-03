

def test_set_builder_is_not_a_product():
    """集合构造式里并列的条件不算相乘（曾误报功率×时间缺换算）。"""
    import check_formula_sanity as cfs
    text = "[FORMULA: \\mathcal{F} = \\{ i : g_i \\le g_F \\} \\cap \\{ i : L_i \\le L_F \\}]\n"
    units = {"g_i": "MW", "L_i": "s"}
    assert [e for e in cfs.check_dimensions(text, units) if e["code"] == "dim_conversion_missing"] == []
