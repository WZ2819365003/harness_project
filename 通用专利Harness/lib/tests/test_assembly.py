import json
import subprocess
import sys
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib" / "scripts"))
import check_assembly  # noqa: E402
import check_table_headers as cth  # noqa: E402

GEN = ROOT / "lib" / "scripts" / "generate_docx.js"

DRAFT = """## 5.技术方案
本发明围绕建模、分解、控制三个环节构建技术体系，技术路线如下图所示。
[FIGURE: 技术路线图]

### 5.1 建模方法 [P1]
统一映射参数如下表所示。
[TABLE: 多类型资源统一参数映射表]

| 资源类型 | 电气参数 | 热力参数 |
|---|---|---|
| 水冷机组 | 额定功率与实时有功功率 | 出回水温度与冷量 |

本方法以统一变量空间承载异构资源，区别于现有技术按机型分别建模的做法。
"""


@pytest.fixture
def rendered(tmp_path):
    for sub in ("config", "草稿", "输出"):
        (tmp_path / sub).mkdir()
    (tmp_path / "config" / "项目配置.json").write_text(
        json.dumps({"发明名称": "一种测试方法"}, ensure_ascii=False), encoding="utf-8"
    )
    draft = tmp_path / "草稿" / "05_技术方案.md"
    draft.write_text(DRAFT, encoding="utf-8")
    out = tmp_path / "输出" / "交底书.docx"
    r = subprocess.run(
        ["node", str(GEN), str(draft), "--out", str(out)],
        capture_output=True, text=True, cwd=str(ROOT),
    )
    assert r.returncode == 0, r.stderr
    return draft, out


def test_reconciliation_passes_on_faithful_render(rendered):
    draft, out = rendered
    assert check_assembly.check([draft], out) == []


def test_detects_lost_figure(rendered):
    """草稿多一个图标记、docx 没有对应图注 → 必须报丢图。"""
    draft, out = rendered
    draft.write_text(
        draft.read_text(encoding="utf-8")
        + "\n补充说明如下图所示。\n[FIGURE: 补充示意图]\n",
        encoding="utf-8",
    )
    errs = check_assembly.check([draft], out)
    assert any("丢图" in e for e in errs)


def test_detects_lost_table(rendered):
    draft, out = rendered
    draft.write_text(
        draft.read_text(encoding="utf-8")
        + "\n约束条件如下表所示。\n[TABLE: 约束条件表]\n\n| A | B |\n|---|---|\n| 1 | 2 |\n",
        encoding="utf-8",
    )
    errs = check_assembly.check([draft], out)
    assert any("丢表" in e for e in errs)


def test_detects_missing_chapter(rendered):
    draft, out = rendered
    draft.write_text(
        draft.read_text(encoding="utf-8") + "\n## 6.实施例\n本次实施情况说明。\n",
        encoding="utf-8",
    )
    errs = check_assembly.check([draft], out)
    assert any("缺章" in e for e in errs)


def test_detects_word_count_shrink(rendered):
    draft, out = rendered
    draft.write_text(
        draft.read_text(encoding="utf-8") + "\n" + "补充论述内容。" * 200,
        encoding="utf-8",
    )
    errs = check_assembly.check([draft], out)
    assert any("字数缩水" in e for e in errs)


def test_detects_duplicate_image_asset(rendered):
    """同一张真实截图全稿只允许用一次。"""
    draft, out = rendered
    draft.write_text(
        draft.read_text(encoding="utf-8")
        + "\n界面如下图所示。\n[IMAGE_ASSET: 素材库/a.png | 首页]\n"
        + "\n另一处界面如下图所示。\n[IMAGE_ASSET: 素材库/a.png | 详情页]\n",
        encoding="utf-8",
    )
    errs = check_assembly.check([draft], out)
    assert any("重复配图" in e for e in errs)


def test_table_header_audit_reports_ratio(rendered):
    """表头一行率审计：渲染器的列宽算法应让表头全部一行。"""
    _draft, out = rendered
    ok, total, ratio, offenders = cth.audit([str(out)], 0.70)
    assert total >= 1
    assert ratio >= 0.70, f"表头一行率 {ratio:.0%} 低于 70%，列宽算法失效: {offenders}"


def test_stale_embedded_image_is_flagged(tmp_path):
    """渲染后又重画过图 → 素材库字节与 docx 里嵌的对不上，必须报。"""
    import hashlib
    import zipfile
    import check_assembly as ca

    docx = tmp_path / "x.docx"
    with zipfile.ZipFile(docx, "w") as z:
        z.writestr("word/media/image1.png", b"OLD-IMAGE-BYTES")
    root = tmp_path / "proj"
    (root / "素材库" / "AI生图").mkdir(parents=True)
    (root / "素材库" / "AI生图" / "a.png").write_bytes(b"NEW-IMAGE-BYTES")

    errs = ca._check_stale_images(docx, ["素材库/AI生图/a.png"], root)
    assert errs and "嵌图过期" in errs[0]


def test_matching_embedded_image_passes(tmp_path):
    """字节一致则不报。"""
    import zipfile
    import check_assembly as ca

    docx = tmp_path / "x.docx"
    with zipfile.ZipFile(docx, "w") as z:
        z.writestr("word/media/image1.png", b"SAME-IMAGE-BYTES")
    root = tmp_path / "proj"
    (root / "素材库" / "AI生图").mkdir(parents=True)
    (root / "素材库" / "AI生图" / "a.png").write_bytes(b"SAME-IMAGE-BYTES")

    assert ca._check_stale_images(docx, ["素材库/AI生图/a.png"], root) == []


def test_missing_asset_is_flagged(tmp_path):
    """草稿引用了素材库里没有的文件，同样要报。"""
    import zipfile
    import check_assembly as ca

    docx = tmp_path / "x.docx"
    with zipfile.ZipFile(docx, "w") as z:
        z.writestr("word/media/image1.png", b"BYTES")
    root = tmp_path / "proj"
    (root / "素材库").mkdir(parents=True)

    errs = ca._check_stale_images(docx, ["素材库/AI生图/missing.png"], root)
    assert errs and "素材缺失" in errs[0]


def test_header_audit_advice_points_at_the_fix():
    """折行表头要给整改方向：共用单位提进引出句、压重复前缀、列多则拆表。"""
    import check_table_headers as cth
    hdr = ["时段", "分支路径", "均值（元/MWh）", "价格分布标准差（元/MWh）", "90% 区间宽度（元/MWh）",
           "蒙特卡洛均值（元/MWh）", "蒙特卡洛价格分布标准差（元/MWh）", "蒙特卡洛 90% 区间宽度（元/MWh）"]
    tips = "\n".join(cth.advise(hdr, [1100] * 8))
    assert "元/MWh" in tips and "引出句" in tips
    assert "蒙特卡洛" in tips and "前缀" in tips
    assert "拆成两张表" in tips
    assert cth.advise(["项", "值"], [4000, 4000])[0].startswith("各列需求合计放得下")
    assert "列宽为 0" in cth.advise(["名称"], [0])[0]
