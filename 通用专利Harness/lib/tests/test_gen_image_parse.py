"""生图占位解析：类型词表要对得上本框架的范式，且不许静默漏图。

两条都是实测踩出来的：
  1. 类型词表沿用了投标 harness 的「实况图/流程图/架构图」，专利侧一个都匹配不上，
     9 张图全被标成「未标类型」，范式校验形同虚设。
  2. 标记后面粘着正文（`[IMAGE: …]接着写…`）时正则不匹配，该图被**静默跳过**，
     占位 9 张、盘点只出 8 张，一路漏到装配环节才暴露。
"""
import sys
import pathlib

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import gen_image  # noqa: E402


def _hits(text):
    return [(m.group(1), m.group(3)) for m in gen_image.IMG_RE.finditer(text)]


def test_type_vocabulary_matches_the_two_paradigms():
    text = ("[IMAGE: 附图。白底黑线技术路线示意图，横向三段式串联三个环节 | 技术路线图]\n"
            "[IMAGE: 界面。真实产品页面观感的平台总览页截图风格，左侧深色导航栏 | 运行监视界面]\n")
    assert _hits(text) == [("附图", "技术路线图"), ("界面", "运行监视界面")]


def test_stale_bid_harness_types_are_not_the_vocabulary():
    """旧词表若还在，这条会把它揪出来。"""
    assert "实况图" not in gen_image.IMG_RE.pattern
    assert "附图" in gen_image.IMG_RE.pattern and "界面" in gen_image.IMG_RE.pattern


def test_marker_with_trailing_prose_aborts_instead_of_silently_skipping(tmp_path, capsys):
    proj = tmp_path / "projects" / "p"
    (proj / "草稿").mkdir(parents=True)
    (proj / "config").mkdir()
    (proj / "config" / "项目配置.json").write_text('{"AI生图": {"启用": false}}', encoding="utf-8")
    draft = proj / "草稿" / "05_技术方案.md"
    draft.write_text(
        "[IMAGE: 附图。白底黑线技术路线示意图，横向三段式串联三个环节 | 好图]\n"
        "[IMAGE: 附图。白底黑线分层架构示意图，自上而下三层 | 坏图]后面还粘着一句正文。\n",
        encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        gen_image.batch(draft, go=False, apply=False, only=None,
                        size="1536x1024", quality="low", force=False)
    assert e.value.code == 1
    out = capsys.readouterr().out
    assert "静默漏图" in out and "坏图" in out
