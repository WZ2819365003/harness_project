import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import outline  # noqa: E402
import build_writing_tasks as bwt  # noqa: E402
from conftest import make_cfg, make_outline  # noqa: E402

CFG = make_cfg(n_pillars=3, n_sub=3)
OUTLINE = outline.parse(make_outline(CFG))


def test_chapter5_splits_into_one_block_per_subpoint():
    blocks = bwt.build(CFG, OUTLINE, chapter=5)
    assert len(blocks) == 9
    assert [b["id"] for b in blocks][:3] == ["P1-1", "P1-2", "P1-3"]


def test_chapter6_splits_into_one_block_per_pillar():
    blocks = bwt.build(CFG, OUTLINE, chapter=6)
    assert [b["id"] for b in blocks] == ["P1", "P2", "P3"]


def test_task_book_inlines_contract_in_full():
    """契约必须原样贴全——压缩成一句话会诱导子代理写成堆叠体（投标侧 45 处返工的教训）。"""
    md = bwt.render(CFG, bwt.build(CFG, OUTLINE, chapter=5)[0])
    assert "区别" in md and "解决的问题" in md and "输入" in md and "输出" in md
    assert "引出句" in md, "节奏条款必须出现在任务书里"
    assert "段→" in md or "段落→" in md


def test_task_book_carries_project_facts():
    md = bwt.render(CFG, bwt.build(CFG, OUTLINE, chapter=5)[0])
    p1 = CFG["支柱"][0]
    assert p1["关键区别"] in md
    assert p1["名称"] in md
    assert "现有技术缺陷D1" in md, "该支柱认领的缺陷描述要贴进去"


def test_task_book_forbids_subagent_writing_to_disk():
    md = bwt.render(CFG, bwt.build(CFG, OUTLINE, chapter=5)[0])
    assert "不落盘" in md and "回传" in md


def test_task_book_for_chapter6_carries_material_route():
    md = bwt.render(CFG, bwt.build(CFG, OUTLINE, chapter=6)[0])
    assert "有素材" in md and "无素材" in md


def test_stage_one_forbids_images_in_task_book():
    md = bwt.render(CFG, bwt.build(CFG, OUTLINE, chapter=5)[0])
    assert "不插" in md or "禁止插图" in md


def test_write_creates_one_file_per_block(tmp_path, monkeypatch):
    monkeypatch.setattr(bwt.load_config, "CONFIG_DIR", tmp_path)
    n = bwt.write_all(CFG, OUTLINE, chapter=5)
    files = sorted((tmp_path / "写作任务").glob("*.md"))
    assert n == len(files) == 9
    assert (tmp_path / "写作任务" / "05_P1-1.md").exists()


def test_chapter3_splits_into_one_block_per_defect():
    """背景技术每条缺陷单独成段——所以每条缺陷是一块。"""
    blocks = bwt.build(CFG, OUTLINE, chapter=3)
    assert [b["id"] for b in blocks] == ["D1", "D2", "D3", "D4"]
    md = bwt.render(CFG, blocks[0])
    assert "契约 D" in md, "第 3 章任务书要带契约 D（章1-4）"
    assert "单独成段" in md, "缺陷单独成段是硬要求，必须写进任务书"


def test_task_book_carries_length_budget_for_every_chapter():
    """篇幅预算必须在动笔前给到：此前闸门只有下限，子代理只会往厚里写。"""
    for ch, budget in ((3, 250), (4, 270), (5, 600), (6, 800), (7, 270)):
        md = bwt.render(CFG, bwt.build(CFG, OUTLINE, chapter=ch)[0])
        assert f"本块预算约 {budget} 汉字" in md, ch
        assert "正文不再复述" in md and "不许删" in md


def test_formula_budget_is_a_range_not_a_target():
    cfg = {**CFG, "算法类": True}
    md = bwt.render(cfg, bwt.build(cfg, OUTLINE, chapter=5)[0])
    assert "本小点 3~5 个" in md
    assert "纯定义式" in md


def test_chapter5_task_book_carries_formula_guidance():
    """行间公式是算法类专利的主力载体，任务书必须带写法。"""
    md = bwt.render(CFG, bwt.build(CFG, OUTLINE, chapter=5)[0])
    assert "[FORMULA:" in md
    assert "62 个行间公式" in md
