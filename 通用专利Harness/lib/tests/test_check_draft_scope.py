

# ---- 口语语体闸 ----

def test_colloquial_register_is_flagged():
    """口语评价词与句式一律报。

    实测踩过：一份装置类交底书第 3 章积了 21 处口语（主体扛不住、不是泄爆件不够用、
    被这条传力路径限死了），而十二道闸全绿——banned_words 是精确词表匹配，
    词表里一个口语词都没有。
    """
    import check_draft_scope as cds
    text = "## 3.背景技术\n装置的连续试验能力被这条传力路径限死了——不是泄爆件不够用，是主体扛不住。\n"
    codes = [f["code"] for f in cds._check_colloquial(text)]
    assert codes.count("colloquial_register") >= 3


def test_colloquial_regex_entry_works():
    """`re:` 开头的条目按正则匹配。"""
    import check_draft_scope as cds
    hits = cds._check_colloquial("初温、初湿与初压全都跟着外界走。\n")
    assert hits and "跟着外界走" in hits[0]["msg"]


def test_written_register_passes():
    """写得直接、具体、有判断是合格的书面语，不该被误伤。

    这道闸管语体不管语气——判据只收有明确书面对应词的口语表达。
    """
    import check_draft_scope as cds
    text = ("该经验时长在特定容器、特定温度与特定充装量下标定，外场条件下并不成立；"
            "装置上没有任何构件能在点火时刻给出各层浓度均落入允许带这一结论。\n")
    assert cds._check_colloquial(text) == []


def test_colloquial_skips_headings_and_quotes():
    """标题行与引用行不参与判定（与 banned_words 口径一致）。"""
    import check_draft_scope as cds
    assert cds._check_colloquial("# 主体扛不住\n> 主体扛不住\n") == []


def test_colloquial_list_missing_file_is_tolerated(tmp_path, monkeypatch):
    """清单文件不存在时静默跳过，不崩。"""
    import check_draft_scope as cds
    monkeypatch.setattr(cds, "HARNESS_ROOT", tmp_path)
    assert cds.load_colloquial() == []


def test_formula_legend_accepts_latex_greek_index():
    """希腊字母指标写成行内公式 `$\\Omega_i$` 也算已交代。

    两道闸曾互相打架：指标提取侧把 `\\sum_{\\tau \\in \\Omega_i}` 归一成 `Ωi`，
    而正文里的 `$\\Omega_i$` 压平只得到 `Omegai`，本闸误报；作者改写成裸的
    `Ω_i` 去迁就，又被 `raw_symbol_notation` 拦下——希腊字母指标因而无解。
    """
    import check_draft_scope as cds
    text = ("[FORMULA: k_i = \\sum_{\\tau \\in \\Omega_i} \\Delta P(\\tau)]\n"
            "式中 $k_i$ 为响应系数，其中求和指标 τ 遍历错位窗口 $\\Omega_i$ 内的全部时段。\n")
    assert cds._check_formula_legend(text) == []


def test_formula_legend_still_flags_truly_missing_index():
    """真没交代的指标照报，修复不得放水。"""
    import check_draft_scope as cds
    text = ("[FORMULA: k_i = \\sum_{\\tau \\in \\Omega_i} \\Delta P(\\tau)]\n"
            "式中 $k_i$ 为响应系数。该系数用于后续外推。\n")
    assert cds._check_formula_legend(text)


# ---------- 大纲 → 草稿的体例泄漏 / 无提示词占位 ----------
def _codes(text, stage="text", cfg=None):
    import check_draft_scope as c
    return [f["code"] for f in c.check(text, stage=stage, cfg=cfg)]


def test_outline_label_residue_is_caught():
    assert "outline_label_residue" in _codes("## 4.发明目的\n收束段：通过本发明的实施，可以提升预测水平。\n")


def test_item_label_style_off_exemplar():
    got = _codes("## 4.发明目的\n目标（1）：在报价公开之前重构供给堆叠 [P1]\n")
    assert "item_style_off_exemplar" in got


def test_anchor_on_plain_paragraph_without_landing():
    assert "anchor_not_on_item" in _codes("## 7.发明效果\n本方法提升了预测水平。[P1] 通过分解实现。\n")


def test_anchor_repeated_in_paragraph_under_anchored_heading_is_fine():
    """历史认可稿的写法：锚在小节标题上落点，段落里再提一次——不许误伤。"""
    got = _codes("## 4.发明目的\n### 4.1 日前概率功率基线 [P1]\n第一项目标是形成受约束的基线。[P1]\n")
    assert "anchor_not_on_item" not in got


def test_ch7_written_but_zero_items_is_not_exempt():
    body = "效果一：" + "本方法通过分解重构使供给堆叠可在闭市前得到，相比现有做法外推更稳。" * 8
    assert "ch7_no_items" in _codes("## 7.发明效果\n" + body + "\n")


def test_figure_placeholder_without_prompt_blocks_visual_stage():
    text = "## 5.技术方案\n整体路线如下图所示。\n\n[FIGURE: 方法整体技术路线图]\n"
    assert "figure_without_prompt" in _codes(text, stage="visual")
    assert "figure_without_prompt" in _codes(text, stage="final")


def test_outline_file_is_skipped_by_cli(tmp_path, capsys):
    import check_draft_scope as c
    f = tmp_path / "00_大纲.md"
    f.write_text("## 5.技术方案\n- 正文：五要素\n", encoding="utf-8")
    ok = tmp_path / "02_所属技术领域.md"
    ok.write_text("## 2.所属技术领域\n本发明涉及电力市场出清电价预测方法技术领域。\n", encoding="utf-8")
    assert c.main([str(f), str(ok), "--stage", "visual"]) == 0
    assert "跳过" in capsys.readouterr().out


def test_checking_nothing_is_not_a_pass(tmp_path, capsys):
    """只传大纲 = 一份都没查，不能报成功；改名成 00_xx 也不能免检。"""
    import check_draft_scope as c
    f = tmp_path / "00_大纲.md"
    f.write_text("- 正文：五要素\n", encoding="utf-8")
    assert c.main([str(f), "--stage", "visual"]) == 1
    g = tmp_path / "00_正文.md"
    g.write_text("## 4.发明目的\n收束段：通过本发明的实施可以提升水平。\n", encoding="utf-8")
    assert c.main([str(g), "--stage", "text"]) == 1
    assert "outline_label_residue" in capsys.readouterr().out


def test_marker_glued_to_prose_is_caught():
    text = "## 5.技术方案\n流程如下图所示。\n说明[FIGURE: 流程图]\n"
    assert "marker_not_own_line" in _codes(text, stage="visual")
    text2 = "## 6.实施例\n结果如下图所示。\n\n[IMAGE_ASSET: 素材库/a.png | 结果图]随后进入下一步。\n"
    assert "marker_not_own_line" in _codes(text2, stage="final")


def test_formula_with_brackets_is_not_glued_marker():
    """公式体里的方括号不是「标记后粘着正文」——历史认可稿回放时误伤过 64 处。"""
    text = "## 5.技术方案\n期望偏移为：\n\n[FORMULA: E_t\\left[\\left|\\Delta P\\right|\\right] = p \\cdot \\mathbb{1}[x > 0]]\n\n式中 $p$ 为概率。\n"
    assert "marker_not_own_line" not in _codes(text, stage="final")


# ---------- opus 黑盒对抗的漏过清单 ----------
def test_patent_number_in_prose_is_blocked():
    """红线 1：检索产出不进正文。"""
    got = _codes("## 3.背景技术\n如中国发明专利 CN114897274A 所公开的方案存在上述缺陷。\n")
    assert "prior_art_citation" in got
    assert "prior_art_citation" not in _codes("## 3.背景技术\n机组容量为 300 MW，编号 G1~G8。\n")


def test_trademark_is_blocked_but_technical_optimum_is_not():
    assert "banned_words" in _codes("## 6.实施例\n本实施例在某公司的 MATLAB 平台上运行。\n")
    assert "banned_words" in _codes("## 5.技术方案\n本方法是最优的方案。\n")
    assert "banned_words" not in _codes("## 5.技术方案\n求解该问题的最优解并取最优值。\n")


def test_legend_left_behind_after_formula_removed():
    bad = "## 5.技术方案\n隐含报价的直接观测如下。\n\n式中 $\\pi_\\tau$ 为该时段的实际出清价格。\n"
    assert "legend_without_formula" in _codes(bad)
    ok = ("## 5.技术方案\n直接观测为：\n\n[FORMULA: \\hat\\lambda = \\pi_\\tau]\n\n"
          "式中 $\\hat\\lambda$ 为隐含报价。\n\n其中，$\\tau$ 遍历历史时段。\n\n式中 $\\pi_\\tau$ 为出清价格。\n")
    assert "legend_without_formula" not in _codes(ok)       # 认可稿里一个公式后跟两三段符号说明


def test_sections_and_items_must_be_in_order():
    assert "section_out_of_order" in _codes("## 6.实施例\n### 6.2 判据 [P2]\n甲。\n### 6.1 重构 [P1]\n乙。\n")
    assert "item_out_of_order" in _codes("## 4.发明目的\n（2）目标二 [P2]\n（1）目标一 [P1]\n")


def test_ch7_items_follow_pillar_order():
    cfg = {"支柱": [{"id": "P1"}, {"id": "P2"}]}
    body = "通过分解重构实现，相比现有做法外推更稳，实施例中偏差明显降低。"
    text = f"## 7.发明效果\n一是实现判据量化。[P2] {body}\n二是实现堆叠重构。[P1] {body}\n"
    assert "item_pillar_order" in _codes(text, cfg=cfg)


def test_block_copy_and_name_collisions():
    para = "本小点的输入为历史窗口内逐时段的实际出清价格序列、各机组同期的历史出力序列以及各机组的容量上限，" * 2
    text = f"## 5.技术方案\n{para}\n\n另起一段过渡。\n\n{para}\n"
    assert "paragraph_duplicate" in _codes(text)
    t2 = "## 6.实施例\n结果如下表所示。\n\n[TABLE: 重构的次日供给堆叠图]\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    assert "visual_name_kind_mismatch" in _codes(t2)


def test_text_stage_on_finished_draft_points_to_final(tmp_path, capsys):
    """成稿用 text 档跑，此前满屏「禁止插图」，把人指向去删图。"""
    import check_draft_scope as c
    f = tmp_path / "06_实施例.md"
    f.write_text("## 6.实施例\n结果如下图所示。\n\n[IMAGE_ASSET: 素材库/a.png | 结果图]\n", encoding="utf-8")
    assert c.main([str(f), "--stage", "text"]) == 1
    out = capsys.readouterr().out
    assert "--stage final" in out and "image_in_text_stage" not in out
