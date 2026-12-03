from __future__ import annotations

import measure_scale as ms


def _ch5(n_subpoints: int, hanzi_each: int, formulas_each: int = 0) -> str:
    parts = ["## 5. 技术方案", "### 5.1 第一方法"]
    for i in range(1, n_subpoints + 1):
        parts.append(f"#### （{i}）小点{i}")
        parts.append("调" * hanzi_each)
        parts += [f"[FORMULA: 式{i}-{k}]" for k in range(formulas_each)]
    return "\n".join(parts)


def test_hanzi_skips_latex_image_prompt_and_quotes():
    """口径与范例一致：只数正文与表格汉字，LaTeX 源码、生图提示词、引用说明都不算。"""
    text = "\n".join([
        "设备 $\\varphi_j$ 的功率为 $P_{\\mathrm{dc}}$。",
        "[IMAGE: 一张很长的生图提示词描述数据中心机房 | 图1 系统结构]",
        "> 编者注：这行是给发明人的说明",
        "[FORMULA: P = \\text{额定功率} \\cdot \\eta]",
        "| 参数 | 取值 |",
    ])
    assert ms.hanzi(text) == len("设备的功率为") + len("参数取值")


def test_split_units_attributes_body_to_subpoint():
    units = ms.split_units(_ch5(2, 10, formulas_each=1))
    sps = [u for u in units if u["小点"]]
    assert [u["汉字"] for u in sps] == [10, 10]
    assert [u["公式"] for u in sps] == [1, 1]
    assert all(u["章"] == 5 and u["节"] == "5.1" for u in sps)


def test_doc_overlong_blocks_only_above_hard_ceiling():
    """目标与上限之间只告警；超硬上限才阻断。"""
    warn_only = ms.ceiling_findings("## 3. 背景技术\n" + "字" * (ms.DOC_HANZI_TARGET + 1))
    doc = [f for f in warn_only if f["code"] == "doc_overlong"]
    assert doc and not doc[0]["blocking"]

    blocked = ms.ceiling_findings("## 3. 背景技术\n" + "字" * (ms.DOC_HANZI_MAX + 1))
    doc = [f for f in blocked if f["code"] == "doc_overlong"]
    assert doc and doc[0]["blocking"]


def test_unit_and_formula_overruns_never_block():
    """小点超长、公式超额只告警：范例自己就有超 750 字的小点，设阻断会逼子代理先砍区别句。"""
    text = _ch5(1, ms.CH5_UNIT_MAX + 1, formulas_each=ms.FORMULA_PER_SUBPOINT_MAX + 1)
    finds = ms.ceiling_findings(text)
    codes = {f["code"] for f in finds}
    assert {"unit_overlong", "formula_overbudget"} <= codes
    assert not any(f["blocking"] for f in finds)


def test_table_count_blocks_above_ceiling():
    text = "## 5. 技术方案\n" + "\n".join(f"[TABLE: 表{i}]" for i in range(ms.TABLE_MAX + 1))
    finds = [f for f in ms.ceiling_findings(text) if f["code"] == "table_overbudget"]
    assert any(f["blocking"] for f in finds)


def test_exemplar_scale_passes_without_findings():
    text = _ch5(10, 550, formulas_each=4)
    assert ms.ceiling_findings(text) == []


def test_table_restatement_only_flagged_in_chapter_6():
    """第 5 章「式中…取值 a~b」与参数表同源是定义；第 6 章正文复写表里的数才是复述。"""
    body = "\n".join([
        "| 时段 | 负荷 | 削减 |",
        "| 1 | 125.6 | 38.2 |",
        "该时段负荷为 125.6 kW，削减 38.2 kW。",
    ])
    ch5 = "## 5. 技术方案\n### 5.1 方法\n" + body
    ch6 = "## 6. 实施例\n### 6.1 算例\n" + body
    assert ms.table_restatements(ch5) == []
    hits = ms.table_restatements(ch6)
    assert len(hits) == 1 and "125.6" in hits[0][1]


def test_draft_scope_length_findings_are_warn_only():
    """写后闸里的篇幅项一律 WARN：硬上限只在终审阻断，写作阶段只给压缩方向。"""
    import check_draft_scope as cds
    text = _ch5(1, ms.DOC_HANZI_MAX + 1, formulas_each=ms.FORMULA_PER_SUBPOINT_MAX + 1)
    finds = cds._check_length(text)
    assert finds and all(f["level"] == "WARN" for f in finds)
    assert "doc_overlong" not in {f["code"] for f in finds}


def test_example_data_advisory_codes_do_not_fail(monkeypatch, tmp_path, capsys):
    import check_example_data as ced
    draft = tmp_path / "06_实施例.md"
    draft.write_text("## 6. 实施例\n", encoding="utf-8")
    monkeypatch.setattr(ced, "check", lambda text: [
        {"code": c, "line": 1, "msg": "示例"} for c in sorted(ced.ADVISORY_CODES)])
    assert ced.main([str(draft)]) == 0
    assert "告警，不阻断" in capsys.readouterr().out

    monkeypatch.setattr(ced, "check", lambda text: [{"code": "sum_row_mismatch", "line": 1, "msg": "合计不符"}])
    assert ced.main([str(draft)]) == 1


def test_conclusion_sentence_with_new_numbers_is_not_restatement():
    """正文给出表外的对比结论（新数字过半）不算复述。"""
    text = "\n".join([
        "## 6. 实施例", "### 6.1 算例",
        "| 方案 | 成本 |", "| 甲 | 125.6 |",
        "相较对照方案降低 12.35%，峰谷差缩小 210 kW，成本 125.6 元。",
    ])
    assert ms.table_restatements(text) == []
