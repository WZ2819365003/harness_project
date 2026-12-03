

def test_pi_is_available_for_geometry_ledgers():
    """装置类台账离不开圆周率：没有 pi 就只能写死 3.1416，复算闸校的就成了抄写精度。"""
    import check_numeric_consistency as m
    assert abs(m.safe_eval("pi*D*L", {"D": 0.150, "L": 3.0}) - 1.413717) < 1e-5
    assert abs(m.safe_eval("pi*d**2/4*L", {"d": 0.050, "L": 80.0}) - 0.157080) < 1e-5
