

def test_adopted_figure_stale_value(tmp_path):
    """已回填图的存档提示词里有正文已不存在的数 → 报 adopted_figure_stale_value。"""
    import json
    import check_example_data as ced
    d = tmp_path / "素材库" / "AI生图"
    d.mkdir(parents=True)
    (d / "提示词存档.json").write_text(json.dumps(
        {"01_图甲.png": {"提示词": "柱状图，柱顶标 123.45 与 678.90"}}, ensure_ascii=False), encoding="utf-8")
    text = "正文写 123.45 与 678.91。\n[IMAGE_ASSET: 素材库/AI生图/01_图甲.png | 图甲]\n"
    errs = ced.check_adopted_figure_values(text, tmp_path)
    assert [e["code"] for e in errs] == ["adopted_figure_stale_value"]
    assert "678.90" in errs[0]["msg"] and "123.45" not in errs[0]["msg"]
