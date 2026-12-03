#!/usr/bin/env python3
"""结构覆盖闸：大纲是否把 7 章、每个支柱的落点、图表落位都排到位。

判据（全部 ERROR，退出码 1）：
  1. 1–7 章标题齐全
  2. 每个支柱在第 5 章有 `5.n` 节、在第 6 章有 `6.n` 节
  3. 图表落位数量与支柱数匹配：图 ≥ 支柱数×3、表 ≥ 支柱数×4（范例实测 3.7 图/支柱、
     5.3 表/支柱，取其约 75% 作下限）
  4. 无空条目（标题下没有任何内容行）
  5. 草稿已落盘时，大纲排的每个图位在对应章的草稿里都真有一个图标记（大纲兑现）
  6. 草稿已落盘时，带锚标题（[P1]、[P1-2]）在大纲与草稿里逐字一致（标题漂移）

配套的贯通闸见 check_pillar_alignment.py——本闸管"结构齐不齐"，
贯通闸管"缺陷→目的→方案→实施例→效果 对不对得上"。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import load_config  # noqa: E402
import outline as outline_mod  # noqa: E402

# 下限按范例实测比例定（3 支柱 → 11 图 16 表，即 3.7 图/支柱、5.3 表/支柱），
# 取其 ~75% 作为**下限**：图 3/支柱、表 4/支柱。定得比范例低是为了不误伤精简大纲，
# 但比原先的「支柱数+2 图 / 支柱数×3 表」高——那个下限只有范例的一半，
# 刚好达标的文档会明显比范例薄。
FIG_PER_PILLAR = 3
TAB_PER_PILLAR = 4

# 🔥 大纲排了图位、正文却一张没插——这道判据是为它加的。
# 实测两次同款：第 6 章正文写完直接进装配，`--stage visual` 逐文件跑时**没有图就
# 无图可查、空过**，跨稿配图骨架闸只看已有图名、装配对账只对草稿与 docx，
# 三道闸没有一道会说「你少了三张」。第一次靠人工数图名发现，第二次又漏了一遍。
# 判据只查数量不查图名——正文的图名允许与大纲措辞不同，但**张数不许少**。
_IMG_MARK = re.compile(r"\[(IMAGE|IMAGE_ASSET|FIGURE)\s*[:：]")
_CH_FILE = re.compile(r"^0?(\d)_")


def _draft_figure_counts(data_root: Path) -> dict[int, int] | None:
    """各章草稿里的图标记张数；草稿目录不存在或无正文章节时返回 None（本判据跳过）。"""
    d = data_root / "草稿"
    if not d.is_dir():
        return None
    out: dict[int, int] = {}
    for f in sorted(d.glob("*.md")):
        m = _CH_FILE.match(f.name)
        if not m or m.group(1) == "0":       # 00_大纲.md 不算章
            continue
        out[int(m.group(1))] = len(_IMG_MARK.findall(f.read_text(encoding="utf-8")))
    return out or None


def _check_outline_fulfilled(o: dict, data_root: Path) -> list[str]:
    got = _draft_figure_counts(data_root)
    if got is None:
        return []                            # 还没动笔，本判据不适用
    want = {ch: len(caps) for ch, caps in o["图按章"].items()}
    errs = []
    for ch in sorted(want):
        if ch not in got:                    # 该章草稿还没写，不算漏
            continue
        if got[ch] < want[ch]:
            errs.append(
                f"第 {ch} 章大纲排了 {want[ch]} 个图位，草稿里只有 {got[ch]} 个图标记"
                f"（少 {want[ch] - got[ch]} 张）——视觉阶段逐文件跑时没有图就无图可查，会空过"
            )
    return errs


# 修订轮改了草稿小节标题、大纲还是旧标题——没有一道闸比对，大纲与成稿静默分叉。
# 按（章, 锚）配对比较，只比两边都有的锚；锚的缺漏归贯通闸管。
_ANCHORED_HEAD = re.compile(r"^(#{2,5})\s+(.+?)\s*$")
_ANCHOR = re.compile(r"\[(P\d+(?:-\d+)?)\]")
_CH_HEAD = re.compile(r"^##\s+(\d)\s*[.、．]")


def _anchored_titles(text: str, chapter: int | None = None) -> dict[tuple[int, str], str]:
    out: dict[tuple[int, str], str] = {}
    ch = chapter
    for ln in text.splitlines():
        m = _CH_HEAD.match(ln)
        if m:
            ch = int(m.group(1))
            continue
        m = _ANCHORED_HEAD.match(ln)
        if not m or ch is None:
            continue
        a = _ANCHOR.findall(m.group(2))
        if a:
            out.setdefault((ch, a[-1]), re.sub(r"\s+", "", m.group(2)))
    return out


def _check_title_drift(outline_text: str, data_root: Path) -> list[str]:
    d = data_root / "草稿"
    if not d.is_dir():
        return []
    want = _anchored_titles(outline_text)
    errs = []
    for f in sorted(d.glob("*.md")):
        m = _CH_FILE.match(f.name)
        if not m or m.group(1) == "0":
            continue
        got = _anchored_titles(f.read_text(encoding="utf-8"), int(m.group(1)))
        for key, title in sorted(got.items()):
            if key in want and want[key] != title:
                errs.append(f"标题漂移（第 {key[0]} 章 [{key[1]}]）：大纲「{want[key]}」≠ 草稿「{title}」——改大纲或改草稿，使两边一致")
    return errs


def check(cfg: dict, o: dict, outline_text: str | None = None) -> list[str]:
    errs: list[str] = []

    for ch in range(1, 8):
        if ch not in o["章"]:
            errs.append(f"缺第 {ch} 章（{outline_mod.CHAPTER_NAMES[ch]}）")

    pillars = cfg.get("支柱") or []
    for ch in (5, 6):
        if ch not in o["章"]:
            continue
        anchored = set()
        for _num, _title, anchors in o["节"].get(ch, []):
            anchored |= {a.split("-")[0] for a in anchors}
        for p in pillars:
            if p["id"] not in anchored:
                errs.append(
                    f"支柱 {p['id']}（{p['名称']}）在第 {ch} 章没有对应的 {ch}.n 节"
                )

    n = len(pillars)
    need_fig, need_tab = max(n * FIG_PER_PILLAR, 3), n * TAB_PER_PILLAR
    if len(o["图"]) < need_fig:
        errs.append(
            f"图落位不足：{len(o['图'])} 张 < 下限 {need_fig} 张（支柱数×{FIG_PER_PILLAR}，范例是 3.7/支柱）"
        )
    if len(o["表"]) < need_tab:
        errs.append(
            f"表落位不足：{len(o['表'])} 张 < 下限 {need_tab} 张（支柱数×{TAB_PER_PILLAR}，范例是 5.3/支柱）"
        )

    for h in o["空条目"]:
        errs.append(f"空条目（标题下无任何内容）：{h}")

    errs += _check_outline_fulfilled(o, load_config.DATA_ROOT)
    if outline_text is not None:
        errs += _check_title_drift(outline_text, load_config.DATA_ROOT)

    return errs


def main(argv: list[str]) -> int:
    path = Path(argv[0]) if argv else None
    cfg = load_config.load_project_config()
    if path is None:
        path = outline_mod.find_outline(load_config.DATA_ROOT)
    if path is None or not Path(path).exists():
        print("❌ 找不到大纲（草稿/00_大纲.md）")
        return 1

    errs = check(cfg, outline_mod.parse_file(path), Path(path).read_text(encoding="utf-8"))
    if errs:
        print(f"❌ 结构覆盖闸未通过（{len(errs)} 项）：")
        for e in errs:
            print(f"  - {e}")
        return 1
    print("✅ 结构覆盖闸通过：7 章齐全、每支柱在 5/6 章有落点、图表落位达标")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
