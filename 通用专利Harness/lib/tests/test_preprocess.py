import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import preprocess  # noqa: E402


def _project(tmp_path):
    for sub in ("inputs", "config", "草稿", "输出", "素材库"):
        (tmp_path / sub).mkdir()
    return tmp_path


def test_run_extracts_text_files(tmp_path):
    p = _project(tmp_path)
    (p / "inputs" / "a.txt").write_text("空调负荷可调能力建模资料", encoding="utf-8")
    (p / "inputs" / "b.md").write_text("# 方案要点", encoding="utf-8")
    res = preprocess.run(p)
    assert (p / "inputs" / "_text" / "a.txt").exists()
    assert "空调负荷" in (p / "inputs" / "_text" / "a.txt").read_text(encoding="utf-8")
    assert len(res["文本"]) == 2


def test_run_indexes_images_into_material_library(tmp_path):
    p = _project(tmp_path)
    (p / "inputs" / "驾驶舱首页.png").write_bytes(b"\x89PNG\r\n\x1a\n fake")
    (p / "inputs" / "拓扑.jpg").write_bytes(b"\xff\xd8\xff fake")
    res = preprocess.run(p)
    idx = (p / "素材库" / "索引.md").read_text(encoding="utf-8")
    assert "驾驶舱首页.png" in idx and "拓扑.jpg" in idx
    assert "语义描述" in idx  # 表头含待填的语义描述列
    assert len(res["图片"]) == 2


def test_run_is_idempotent(tmp_path):
    p = _project(tmp_path)
    (p / "inputs" / "a.txt").write_text("资料", encoding="utf-8")
    (p / "inputs" / "x.png").write_bytes(b"\x89PNG fake")
    first = preprocess.run(p)
    second = preprocess.run(p)
    assert first["文本"] == second["文本"]
    idx = (p / "素材库" / "索引.md").read_text(encoding="utf-8")
    assert idx.count("| x.png |") == 1, "重复跑不应把同一张图写进索引两次"


def test_run_preserves_manual_semantic_description(tmp_path):
    """人工填的语义描述在重跑后必须保留——否则每次预处理都要重填一遍。"""
    p = _project(tmp_path)
    (p / "inputs" / "驾驶舱.png").write_bytes(b"\x89PNG fake")
    preprocess.run(p)
    idx_file = p / "素材库" / "索引.md"
    idx_file.write_text(
        idx_file.read_text(encoding="utf-8").replace(
            "| 驾驶舱.png | inputs/驾驶舱.png |  |",
            "| 驾驶舱.png | inputs/驾驶舱.png | P3 全链路闭环控制驾驶舱首页 |",
        ),
        encoding="utf-8",
    )
    preprocess.run(p)
    assert "P3 全链路闭环控制驾驶舱首页" in idx_file.read_text(encoding="utf-8")


def test_run_skips_unreadable_binary_without_raising(tmp_path):
    p = _project(tmp_path)
    (p / "inputs" / "weird.bin").write_bytes(b"\x00\x01\x02\x03")
    res = preprocess.run(p)
    assert res["跳过"], "无法解析的文件应记入跳过清单而不是抛异常"


def test_run_extracts_pptx(tmp_path):
    """方案类 PPT 常是交底书的主要素材，此前会被整份跳过。"""
    from pptx import Presentation
    from pptx.util import Inches

    p = _project(tmp_path)
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[5])
    s.shapes.title.text = "多资源协同调控技术概述"
    tb = s.shapes.add_textbox(Inches(1), Inches(2), Inches(6), Inches(2))
    tb.text_frame.text = "统一接入空调、储能、充电桩、光伏等分散的可调资源"
    prs.save(str(p / "inputs" / "方案.pptx"))

    res = preprocess.run(p)
    assert "方案.pptx" in res["文本"], f"pptx 未被提取: {res}"
    out = (p / "inputs" / "_text" / "方案.txt").read_text(encoding="utf-8")
    assert "多资源协同调控" in out and "第 1 页" in out
    assert "方案.pptx" not in res["跳过"]
