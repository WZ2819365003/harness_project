import json
import sys
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib" / "scripts"))
import verify_patent  # noqa: E402

FIX = pathlib.Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(scope="module")
def cfg():
    return json.loads((FIX / "小样本_config.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def draft():
    """成稿态：图已回填为真实素材（[IMAGE: 提示词] 是未生图的占位，终审不放行）。"""
    text = "\n".join(
        p.read_text(encoding="utf-8") for p in sorted((FIX / "小样本").glob("*.md"))
    )
    return _backfill(text)


def _backfill(text: str) -> str:
    """模拟 AI生图阶段的回填：[IMAGE: 提示词 | 名] → [IMAGE_ASSET: 路径 | 名]"""
    import re

    n = [0]

    def sub(m):
        n[0] += 1
        cap = m.group(1).rsplit("|", 1)[-1].strip()
        return f"[IMAGE_ASSET: 素材库/fig{n[0]}.png | {cap}]"

    return re.sub(r"\[IMAGE\s*[:：]\s*([^\]]+)\]", sub, text)


def test_finished_draft_passes_final_gate(draft, cfg):
    assert verify_patent.verify(draft, cfg) == []


def test_missing_chapter_is_blocked(draft, cfg):
    bad = draft.split("## 7.发明效果")[0]
    errs = verify_patent.verify(bad, cfg)
    assert any("缺第 7 章" in e for e in errs)


def test_missing_difference_statement_is_blocked(draft, cfg):
    import re

    bad = re.sub(r"区别于现有技术[^\n]*\n", "", draft)
    errs = verify_patent.verify(bad, cfg)
    assert any("[区别]" in e and "P1" in e for e in errs)


def test_boilerplate_difference_only_is_blocked(cfg, draft):
    """只写「非显而易见」这类套话不算区别论述。"""
    import re

    bad = re.sub(
        r"区别于现有技术[^\n]*\n",
        "区别于现有技术，本方法具有创造性且非显而易见。\n",
        draft,
    )
    errs = verify_patent.verify(bad, cfg)
    assert any("[区别]" in e and "套话" in e for e in errs)


def test_unbackfilled_figure_placeholder_is_blocked(cfg):
    """[IMAGE: 提示词] 未生图就出件 → Word 里会是"待生图"灰框，必须拦。"""
    text = "\n".join(
        p.read_text(encoding="utf-8") for p in sorted((FIX / "小样本").glob("*.md"))
    )
    errs = verify_patent.verify(text, cfg)
    assert any("[占位]" in e for e in errs)


def test_todo_residue_is_blocked(draft, cfg):
    bad = draft.replace("本次调节的效果指标如下表所示。",
                        "本次调节的效果指标如下表所示。TODO 补充同比数据。")
    errs = verify_patent.verify(bad, cfg)
    assert any("[占位]" in e for e in errs)


def test_figure_without_lead_in_is_blocked(draft, cfg):
    bad = draft.replace(
        "其全链路如下图所示。\n", "本方法具备完整的实施链路。\n"
    )
    errs = verify_patent.verify(bad, cfg)
    assert any("[引用]" in e for e in errs)


def test_banned_word_is_blocked(draft, cfg):
    bad = draft.replace("本发明取得了良好的技术效果。",
                        "本发明取得了国际领先的技术效果。")
    errs = verify_patent.verify(bad, cfg)
    assert any("[禁用语]" in e for e in errs)


def test_thin_writing_unit_is_blocked(draft, cfg):
    """薄节：大纲期看不出来，成稿必须卡。"""
    import re

    bad = re.sub(
        r"(#### （1）基于运行数据的泵组工况在线辨识 \[P1-1\]\n).*?(?=#### （2）)",
        r"\1本步骤对运行数据做辨识处理。区别于现有技术，本方法用在线拟合。步骤为①采集②拟合③求交，窗口取30分钟。\n\n",
        draft,
        flags=re.S,
    )
    errs = verify_patent.verify(bad, cfg)
    assert any("[薄节]" in e for e in errs)


def test_pillar_anchor_dropped_is_blocked(draft, cfg):
    """成稿漂移：6.1 的支柱锚被删掉 → 贯通复校必须拦。"""
    bad = draft.replace("### 6.1 循环水泵群能效协同调节实施 [P1]",
                        "### 6.1 循环水泵群能效协同调节实施")
    errs = verify_patent.verify(bad, cfg)
    assert any("[贯通]" in e for e in errs)


def test_inequalities_in_inline_math_are_not_angle_placeholders():
    import verify_patent as vp
    assert vp._placeholders("②方向上，即 $e_k>0$ 时 $u_{i,k}<\\bar u_i$，反之 $e_k<0$ 时 $u_{i,k}>0$。") == []
    assert vp._placeholders("本参数取 <待填> 值。")
