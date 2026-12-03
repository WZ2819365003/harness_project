import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import check_figure_diversity as fd  # noqa: E402


def test_skeleton_strips_proper_nouns():
    """不同题材的同一图型应归一到同一骨架。"""
    a = fd.skeleton("一次套利决策从候选生成到指令下达的全链路示意图")
    b = fd.skeleton("一次在线检测从取样到出结论的全链路示意图")
    assert a == b


def test_skeleton_separates_real_types():
    """图型不同则骨架不同。"""
    assert fd.skeleton("某系统四层架构分层示意图") != fd.skeleton("某某界面图")


def test_material_type_figures_have_no_skeleton():
    """取材型图型不构成版面骨架——版面由内容决定，本闸不判。

    实景图拍什么物、从哪个角度拍，由这一节要证明的东西决定；曲线图的形态由数据决定。
    两份稿都有实景图并不意味着它们长得像。
    """
    for cap in ["样机装配实景图", "某参数随时长的收敛曲线图",
                "两组初态散布的对照散点图", "各通道触发时刻偏差的时序图"]:
        assert fd.skeleton(cap) == "", cap


def test_unrecognized_caption_yields_no_skeleton():
    """认不出图型词就说认不出，不要拿末四字造碎片骨架。"""
    assert fd.skeleton("某某莫名其妙的东西") == ""


def test_material_type_not_flagged_across_projects(tmp_path, monkeypatch):
    """装置类稿都配实景图，不该因此互相报红。"""
    root = tmp_path / "projects"
    for i, cap in enumerate(["甲装置样机实景图", "乙装置样机实景图",
                             "丙装置样机实景图", "丁装置样机实景图"]):
        d = root / f"p{i}" / "草稿"
        d.mkdir(parents=True)
        (d / "06_实施例.md").write_text(f"[IMAGE_ASSET: x.png | {cap}]\n", encoding="utf-8")
    monkeypatch.setattr(fd, "HARNESS_ROOT", tmp_path)
    assert fd.check(root / "p3", max_reuse=2) == []


def test_reuse_across_projects_is_flagged(tmp_path, monkeypatch):
    """同骨架在其他稿里出现达门限即报。"""
    root = tmp_path / "projects"
    for i, cap in enumerate(["一次甲流程的全链路示意图",
                             "一次乙流程的全链路示意图",
                             "一次丙流程的全链路示意图"]):
        d = root / f"p{i}" / "草稿"
        d.mkdir(parents=True)
        (d / "06_实施例.md").write_text(f"[IMAGE_ASSET: x.png | {cap}]\n", encoding="utf-8")
    monkeypatch.setattr(fd, "HARNESS_ROOT", tmp_path)
    errs = fd.check(root / "p2", max_reuse=2)
    assert errs and "配图骨架复用" in errs[0]


def test_distinct_skeletons_pass(tmp_path, monkeypatch):
    """图型各不相同则不报。"""
    root = tmp_path / "projects"
    for i, cap in enumerate(["一次甲流程的全链路示意图",
                             "乙装置装配实景图",
                             "丙参数分布示意图"]):
        d = root / f"p{i}" / "草稿"
        d.mkdir(parents=True)
        (d / "06_实施例.md").write_text(f"[IMAGE_ASSET: x.png | {cap}]\n", encoding="utf-8")
    monkeypatch.setattr(fd, "HARNESS_ROOT", tmp_path)
    assert fd.check(root / "p2", max_reuse=2) == []


def test_self_repetition_is_flagged(tmp_path, monkeypatch):
    """一章之内三张同骨架也要报。"""
    root = tmp_path / "projects"
    d = root / "solo" / "草稿"
    d.mkdir(parents=True)
    (d / "06_实施例.md").write_text(
        "[IMAGE_ASSET: a.png | 甲界面图]\n"
        "[IMAGE_ASSET: b.png | 乙界面图]\n"
        "[IMAGE_ASSET: c.png | 丙界面图]\n", encoding="utf-8")
    monkeypatch.setattr(fd, "HARNESS_ROOT", tmp_path)
    errs = fd.check(root / "solo", max_reuse=2)
    assert any("自重复" in e for e in errs)


def test_denylisted_skeleton_flagged_even_with_zero_history(tmp_path, monkeypatch):
    """黑名单骨架不看历史计数——历史清空后仍要拦住。

    这条防的是闸的自毁性质：只比对既有稿的话，把历史稿清理干净之后计数归零，
    照抄旧模板的新稿反而畅通无阻（实测清理 8 份后新稿报出 0 项）。
    """
    root = tmp_path / "projects"
    d = root / "新稿" / "草稿"
    d.mkdir(parents=True)
    (d / "06_实施例.md").write_text(
        "[IMAGE_ASSET: a.png | 某某核算结果界面图]\n", encoding="utf-8")
    deny = tmp_path / "assets" / "presets"
    deny.mkdir(parents=True)
    (deny / "配图骨架黑名单.md").write_text(
        "# 黑名单\n\n- 界面图\n", encoding="utf-8")
    monkeypatch.setattr(fd, "HARNESS_ROOT", tmp_path)
    errs = fd.check(root / "新稿", max_reuse=2)          # 既有稿为零
    assert errs and "入册禁用" in errs[0]


def test_denylist_missing_file_is_tolerated(tmp_path, monkeypatch):
    """黑名单文件不存在时不应崩，只是退回纯计数口径。"""
    monkeypatch.setattr(fd, "HARNESS_ROOT", tmp_path)
    assert fd.load_denylist() == []
