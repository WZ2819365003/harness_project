import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
ASSETS = ROOT / "assets"


def test_core_assets_exist():
    for rel in (
        "methodology.md",
        "禁用语.md",
        "contracts/块级要素契约.md",
        "presets/交底书.json",
        "presets/生图范式.md",
        "templates/项目配置.template.json",
        "templates/大纲.template.md",
    ):
        assert (ASSETS / rel).exists(), f"缺资产 {rel}"


def test_banned_words_parse_and_cover_key_categories():
    import sys
    sys.path.insert(0, str(ROOT / "lib" / "scripts"))
    import check_draft_scope as cds

    words = cds.load_banned_words()
    assert len(words) >= 15, f"禁用语太少: {len(words)}"
    for w in ("最佳", "唯一", "满足招标要求", "本条要求"):
        assert w in words, f"禁用语清单缺 {w}"


def test_preset_has_required_style_fields():
    cfg = json.loads((ASSETS / "presets" / "交底书.json").read_text(encoding="utf-8"))
    assert cfg["正文"]["字号pt"] == 12
    assert cfg["正文"]["中文字体"] == "宋体"
    assert cfg["章标题"]["字号pt"] == 14
    assert cfg["章标题"]["中文字体"] == "黑体"
    assert cfg["图注"]["字号pt"] == 10.5
    assert cfg["编号"]["图号"] == "全文连续"


def test_examples_sliced_into_seven_chapters():
    ex = sorted((ASSETS / "examples").glob("0*.md"))
    assert len(ex) == 7, f"实例切片应为 7 章，实得 {len(ex)}"
    for p in ex:
        head = p.read_text(encoding="utf-8")[:400]
        assert "业务内容零参考" in head, f"{p.name} 缺内容防火墙头注"
        assert "颗粒度基准" in head, f"{p.name} 缺颗粒度基准头注"


def test_figure_paradigm_has_both_styles():
    md = (ASSETS / "presets" / "生图范式.md").read_text(encoding="utf-8")
    assert "附图范式" in md and "界面范式" in md
    assert "数字锁正文" in md, "界面范式必须写明图上数字取自正文"


def test_preset_line_spacing_matches_exemplar_style():
    """范例的 Normal 样式是 1.5 倍行距 + 两端对齐——这些写在 styles.xml 里，
    用 python-docx 的 paragraph_format 读段落级属性会得到 None 而误判为单倍。"""
    cfg = json.loads((ASSETS / "presets" / "交底书.json").read_text(encoding="utf-8"))
    assert cfg["正文"]["行距"] == 1.5, "正文行距必须 1.5（范例 w:line=360）"
    assert cfg["正文"]["对齐"] == "both", "正文必须两端对齐（范例 w:jc=both）"
    assert cfg["表格"]["行距"] == 1.0, "表格内保持单倍（范例 w:line=240）"
