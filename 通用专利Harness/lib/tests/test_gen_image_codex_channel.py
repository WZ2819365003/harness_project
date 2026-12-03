"""Codex 通道的正门：--taskbook / --adopt / --show-prompt。

这条通道是首选出图通道，却曾经没有任何脚本入口——任务书手拼、路径手抄、回填靠临时脚本，
回填后提示词随标记消失。这里锁住三件事：全稿统一编号、认领前的硬核验（整批拒收）、
提示词存档可取回。
"""
from __future__ import annotations

import importlib
import json
import struct
import sys
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

P1 = "白底黑线专利附图风格。画竖向流程图：方框甲向下接方框乙再接方框丙，箭头单向，中文标注，共三个方框依次串联"
P2 = "白底黑线专利附图风格的数据图。画二维柱状图，横轴三个类目，纵轴顶端刻度十，三根柱按纵轴成数定位并在柱顶标数值"


def _png(w: int, h: int, salt: int = 0) -> bytes:
    def chunk(tag, data):
        c = tag + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)
    raw = b"".join(b"\x00" + bytes([salt % 256]) * w for _ in range(h))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    p = tmp_path / "proj"
    (p / "草稿").mkdir(parents=True)
    (p / "草稿" / "00_大纲.md").write_text("- [FIGURE: 不该被盘点]\n", encoding="utf-8")
    (p / "草稿" / "05_技术方案.md").write_text(
        f"## 5.技术方案\n流程如下图所示。\n\n[IMAGE: 附图。{P1} | 方法流程图]\n", encoding="utf-8")
    (p / "草稿" / "06_实施例.md").write_text(
        f"## 6.实施例\n对照如下图所示。\n\n[IMAGE: 附图。{P2} | 效果对照图]\n", encoding="utf-8")
    monkeypatch.setenv("PATENT_PROJECT", str(p))
    for m in ("_paths", "gen_image"):
        sys.modules.pop(m, None)
    return p, importlib.import_module("gen_image")


def _listing(tmp_path, *imgs) -> Path:
    paths = []
    for i, b in enumerate(imgs):
        f = tmp_path / f"exec-{i}.png"
        f.write_bytes(b)
        paths.append(str(f))
    lst = tmp_path / "paths.txt"
    lst.write_text("\n".join(paths) + "\n", encoding="utf-8")
    return lst


def test_inventory_numbers_across_drafts_and_skips_outline(proj):
    p, mod = proj
    inv = mod.inventory(p)
    assert [it["文件"] for it in inv] == ["01_方法流程图.png", "02_效果对照图.png"]


def test_taskbook_archives_prompts(proj, capsys):
    p, mod = proj
    assert mod.taskbook(p, 4) == 0
    out = capsys.readouterr().out
    assert "一次只生成一张" in out and P1 in out and P2 in out
    arch = json.loads((p / "素材库" / "AI生图" / mod.PROMPT_ARCHIVE).read_text(encoding="utf-8"))
    assert arch["02_效果对照图.png"]["提示词"] == P2 and arch["02_效果对照图.png"]["图名"] == "效果对照图"


def test_adopt_backfills_and_prompt_survives(proj, tmp_path, capsys):
    p, mod = proj
    mod.taskbook(p, 4)
    assert mod.adopt(p, _listing(tmp_path, _png(160, 90, 1), _png(160, 90, 2)), dry=False) == 0
    d5 = (p / "草稿" / "05_技术方案.md").read_text(encoding="utf-8")
    assert "[IMAGE_ASSET: 素材库/AI生图/01_方法流程图.png | 方法流程图]" in d5 and "[IMAGE:" not in d5
    assert (p / "素材库" / "AI生图" / "02_效果对照图.png").is_file()
    assert list((p / "备份").glob("草稿_回填前_*/05_技术方案.md"))
    capsys.readouterr()
    assert mod.show_prompt(p, "流程") == 0           # 回填后提示词仍取得回
    assert P1 in capsys.readouterr().out


@pytest.mark.parametrize("imgs,word", [
    ((_png(90, 160, 1), _png(160, 90, 2)), "不是横版"),
    ((_png(160, 90, 1), _png(160, 90, 1)), "同一张图"),
    ((b"<svg xmlns='http://www.w3.org/2000/svg'/>", _png(160, 90, 2)), "PNG/JPEG 位图"),
])
def test_adopt_rejects_whole_batch_on_hard_defect(proj, tmp_path, capsys, imgs, word):
    p, mod = proj
    mod.taskbook(p, 4)
    before = (p / "草稿" / "05_技术方案.md").read_text(encoding="utf-8")
    assert mod.adopt(p, _listing(tmp_path, *imgs), dry=False) == 1
    assert word in capsys.readouterr().out
    assert (p / "草稿" / "05_技术方案.md").read_text(encoding="utf-8") == before   # 一张都没动
    assert not list((p / "素材库" / "AI生图").glob("*.png")) if (p / "素材库").exists() else True


def test_adopt_refuses_count_mismatch(proj, tmp_path):
    p, mod = proj
    mod.taskbook(p, 4)
    with pytest.raises(SystemExit) as e:
        mod.adopt(p, _listing(tmp_path, _png(160, 90, 1)), dry=False)
    assert "≠" in str(e.value)


def test_draft_path_relative_to_active_project(proj):
    """skill 示例写的是 `--draft 草稿/05_x.md`；只按 cwd 解析会直接 FileNotFoundError。"""
    p, mod = proj
    assert mod.resolve_draft("草稿/05_技术方案.md") == p / "草稿" / "05_技术方案.md"


# ---------- codex 审查发现的回归 ----------
def test_adopt_requires_taskbook_and_detects_reordered_placeholders(proj, tmp_path):
    """任务书出了之后草稿占位换了序：条数照样相等，图会交叉回填——必须拒。"""
    p, mod = proj
    lst = _listing(tmp_path, _png(160, 90, 1), _png(160, 90, 2))
    with pytest.raises(SystemExit) as e:
        mod.adopt(p, lst, dry=False)
    assert "任务清单" in str(e.value)
    mod.taskbook(p, 4)
    d = p / "草稿" / "05_技术方案.md"
    d.write_text(d.read_text(encoding="utf-8").replace("方框甲", "方框子"), encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        mod.adopt(p, lst, dry=False)
    assert "变过" in str(e.value)


def test_numbering_uses_max_prefix_not_file_count(proj):
    """删过图后个数 < 最大编号；按个数编会撞旧文件名把旧图盖掉。"""
    p, mod = proj
    out = p / "素材库" / "AI生图"
    out.mkdir(parents=True)
    (out / "07_旧图.png").write_bytes(_png(160, 90, 9))
    assert [it["文件"][:2] for it in mod.inventory(p)] == ["08", "09"]


def test_truncated_png_is_rejected(proj, tmp_path, capsys):
    p, mod = proj
    mod.taskbook(p, 4)
    stub = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8 + (1600).to_bytes(4, "big") + (900).to_bytes(4, "big")
    assert mod.adopt(p, _listing(tmp_path, stub, _png(160, 90, 2)), dry=False) == 1
    assert "不是完整的" in capsys.readouterr().out


def test_same_caption_in_two_chapters_keeps_both_prompts(proj, capsys):
    p, mod = proj
    d = p / "草稿" / "06_实施例.md"
    d.write_text(d.read_text(encoding="utf-8").replace("| 效果对照图]", "| 方法流程图]"), encoding="utf-8")
    mod.taskbook(p, 4)
    capsys.readouterr()
    mod.show_prompt(p, "方法流程图")
    out = capsys.readouterr().out
    assert P1 in out and P2 in out


def test_adopt_syncs_source_draft_whose_prompt_holds_data_keys(proj, tmp_path, capsys):
    """源稿提示词写 {{键}}、成稿是解析后的数字——整条标记对不上时按图名认领，源稿不许漏回填。"""
    p, mod = proj
    (p / "草稿" / "源").mkdir()
    (p / "草稿" / "源" / "06_实施例.md").write_text(
        f"## 6.实施例\n对照如下图所示。\n\n[IMAGE: 附图。{P2.replace('十', '{{top}}')} | 效果对照图]\n",
        encoding="utf-8")
    mod.taskbook(p, 4)
    assert mod.adopt(p, _listing(tmp_path, _png(160, 90, 1), _png(160, 90, 2)), dry=False) == 0
    src = (p / "草稿" / "源" / "06_实施例.md").read_text(encoding="utf-8")
    assert "[IMAGE_ASSET: 素材库/AI生图/02_效果对照图.png | 效果对照图]" in src and "[IMAGE:" not in src
    assert "找不到" not in capsys.readouterr().out
