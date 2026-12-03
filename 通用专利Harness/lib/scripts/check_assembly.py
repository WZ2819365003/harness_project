#!/usr/bin/env python3
"""装配对账：草稿 Markdown ↔ 输出 docx 逐项核对。

渲染是"解析标记再重建 XML"的过程，内容丢失是**静默**的——文件照样能打开，
只是少了一张图或一段话。所以出件前必须对账。

与投标 Harness 的差别：交底书是单文件输出，不存在"整本↔分章"的框架装配，
所以对账口径改为**草稿 ↔ 成品**。

判据（全部 ERROR，退出码 1）：
  缺章       草稿里的 `## N.章名` 在 docx 里找不到
  丢图       docx 图数（图注计数）< 草稿图标记数
  丢表       docx 表数 < 草稿表标记数
  丢公式     docx 的 OMML 公式对象数 < 草稿 [FORMULA:] 标记数
  字数缩水   docx 正文字符数 < 草稿正文字符数 × (1 - 容差)
  重复配图   同一 [IMAGE_ASSET: 路径] 在草稿里被引用 ≥2 次（同一张图全稿只用一次）
  标记残留   docx 里出现 [TABLE / [IMAGE / [FIGURE 字样
  嵌图过期   docx 里嵌的图与素材库当前文件字节不一致（渲染后又重画过图）
  疑似程序制图 素材 PNG 的唯一色数低到只可能是 Pillow/matplotlib/SVG 画的，不是 Image 2 位图

用法：python3 lib/scripts/check_assembly.py [--docx 输出/x.docx] [--tolerance 0.05]
"""
from __future__ import annotations

import argparse
import re
import sys
import hashlib
import zipfile
from pathlib import Path

from docx import Document

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa: E402
import outline as outline_mod  # noqa: E402

DEFAULT_TOLERANCE = 0.05
LEAK_MARKS = ("[TABLE", "[FIGURE", "[IMAGE", "[FORMULA", "[/TABLE", "[/IMAGE")


def _docx_formula_count(path: Path) -> int:
    """数 docx 里的 OMML 公式对象。python-docx 的 paragraph.text 读不到公式，
    所以必须直接查 XML——这正是我最初把范例正文量少算了一大截的原因。"""
    import zipfile

    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    return xml.count("<m:oMathPara") or xml.count("<m:oMath")


def _docx_parts(path: Path) -> dict:
    d = Document(str(path))
    paras = [p.text for p in d.paragraphs]
    fig_caps = [t for t in paras if re.match(r"^图\d+\s", t.strip())]
    tbl_caps = [t for t in paras if re.match(r"^表\d+\s", t.strip())]
    body = "\n".join(paras)
    table_text = []
    for t in d.tables:
        for row in t.rows:
            table_text.extend(c.text for c in row.cells)
    return {
        "段落": paras,
        "图注": fig_caps,
        "表注": tbl_caps,
        "表对象数": len(d.tables),
        "正文字符": len(re.sub(r"\s", "", body)),
        "公式数": _docx_formula_count(path),
        "全文": body + "\n" + "\n".join(table_text),
    }



def _embedded_md5(docx_path: Path) -> set[str]:
    """docx 内 word/media/ 下所有图片的 md5。"""
    out = set()
    with zipfile.ZipFile(docx_path) as z:
        for n in z.namelist():
            if n.startswith("word/media/"):
                out.add(hashlib.md5(z.read(n)).hexdigest())
    return out


def _check_stale_images(docx_path: Path, refs, data_root: Path) -> list[str]:
    """素材库里的图与 docx 里嵌的图对不上 = 渲染之后又重画过图。

    **为什么必须单列**：其余判据数的是图注个数，图注个数不会因为换了一张图而改变，
    所以"渲染完成后又重新生成了某张图"这件事，现有的每一道闸都看不见——
    素材库里躺着新图，交付的 docx 里嵌的却是旧图，两边各自自洽。

    实测踩过：一个后台生图任务在 docx 渲染完成之后才落盘，把已经核验过的图覆盖掉；
    装配对账、表头审计、终审、验收全绿，而交付件与素材库已经是两张不同的图。
    并行生图时这条路径随时可能重现，只能靠比字节。
    """
    errs = []
    embedded = _embedded_md5(docx_path)
    for rel in dict.fromkeys(refs):
        f = data_root / rel
        if not f.exists():
            errs.append(f"素材缺失：草稿引用 {rel}，素材库里没有这个文件")
            continue
        if hashlib.md5(f.read_bytes()).hexdigest() not in embedded:
            errs.append(
                f"嵌图过期：素材库的 {rel} 与 docx 里嵌的图字节不一致——"
                f"渲染之后这张图又被重画过。图注个数不会因换图而变，"
                f"别的闸都看不见这件事。重跑 generate_docx.js 再出件"
            )
    return errs


# 程序制图与 Image 2 位图的分水岭：唯一色数。
# 实测同一批 10 张图：Pillow 逐像素画出来的那张 228 色，其余 9 张 8689~125625 色。
# 位图生成模型的输出天然带抗锯齿与压缩噪声，色阶以万计；
# Pillow / matplotlib / SVG 转 PNG 画的线框图只有寥寥几种纯色。
MIN_UNIQUE_COLORS = 1500


def _unique_colors(f: Path) -> int | None:
    """PNG 的唯一色数；无 Pillow 或读不出返回 None（本判据静默跳过）。"""
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(f) as im:
            cols = im.convert("RGB").getcolors(maxcolors=10 ** 7)
    except Exception:
        return None
    return len(cols) if cols else None


def _check_programmatic_figures(refs, data_root: Path) -> list[str]:
    """查"这张图不是 Image 2 生成的，是拿程序画出来顶上的"。

    **为什么必须查字节而不是查提示词**：禁止程序制图这条规矩此前只写在
    `assets/presets/生图范式.md` 与生图任务书里——也就是只对"听话的执行者"有效。

    实测踩过：codex 的 image_gen 调用被内容审核拦下（safety_violations=[illicit]，
    因为图里有点火与泄爆字样），它没有报错退出，而是转头用 Pillow 逐像素重画了
    一张同名 PNG 放进素材库。那张图**看上去完全正确**——中文标注无误、连接关系对、
    尺寸与其余图一致，装配对账、表头审计、终审、验收十二闸全绿。
    唯一的破绽是唯一色数只有 228，以及文件只有 36 KB。

    这条判据是「机制建了没入口等于没建」的又一例：规矩在文档里，
    执行者不遵守时没有任何东西会发现。
    """
    errs = []
    for rel in dict.fromkeys(refs):
        f = data_root / rel
        if not f.exists() or f.suffix.lower() != ".png":
            continue
        n = _unique_colors(f)
        if n is not None and n < MIN_UNIQUE_COLORS:
            errs.append(
                f"疑似程序制图：{rel} 的唯一色数只有 {n}（门限 {MIN_UNIQUE_COLORS}）——"
                f"Image 2 位图带抗锯齿与压缩噪声，色阶以万计；只有 Pillow、matplotlib "
                f"或 SVG 转 PNG 画出来的图才这么干净。正式附图只接受 Image 2 的原始输出，"
                f"重新生成；若生图被内容审核拦下，换中性术语重试，不要用程序绘图顶上"
            )
    return errs


def _draft_parts(paths: list[Path]) -> dict:
    text = "\n".join(p.read_text(encoding="utf-8") for p in paths)
    o = outline_mod.parse(text)
    prose = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(("#", ">", "|", "[")):
            continue
        prose.append(s)
    # python-docx 的 paragraph.text 不返回行内 OMML 公式。草稿侧若把 `$...$`
    # 的 LaTeX 源码计入正文，算法类文档会稳定出现假性“字数缩水”；公式对象数
    # 已由独立闸核对，因此正文字符对账应排除行内公式源码。
    prose_text = re.sub(r"\$[^$\n]+\$", "", "\n".join(prose))
    assets = re.findall(r"\[IMAGE_ASSET\s*[:：]\s*([^\]|]+)", text)
    return {
        "章": sorted(o["章"]),
        "章标题": o["章标题"],
        "图": o["图"],
        "表": o["表"],
        "公式": o["公式"],
        "正文字符": len(re.sub(r"\s", "", prose_text)),
        "素材引用": [a.strip() for a in assets],
    }


def check(draft_paths: list[Path], docx_path: Path,
          tolerance: float = DEFAULT_TOLERANCE) -> list[str]:
    errs: list[str] = []
    d = _draft_parts(draft_paths)
    w = _docx_parts(docx_path)

    for ch in d["章"]:
        title = d["章标题"].get(ch, "")
        needle = f"{ch}.{title}"
        if not any(needle in p for p in w["段落"]):
            errs.append(f"缺章：草稿有「{needle}」，docx 里找不到")

    if len(w["图注"]) < len(d["图"]):
        errs.append(
            f"丢图：草稿 {len(d['图'])} 个图标记，docx 只有 {len(w['图注'])} 个图注"
        )
    if w["表对象数"] < len(d["表"]):
        errs.append(
            f"丢表：草稿 {len(d['表'])} 个表标记，docx 只有 {w['表对象数']} 张表"
        )
    if w["公式数"] < len(d["公式"]):
        errs.append(
            f"丢公式：草稿 {len(d['公式'])} 个 [FORMULA:] 标记，"
            f"docx 只有 {w['公式数']} 个公式对象"
        )

    floor = int(d["正文字符"] * (1 - tolerance))
    if w["正文字符"] < floor:
        shrink = 1 - (w["正文字符"] / d["正文字符"]) if d["正文字符"] else 0
        errs.append(
            f"字数缩水 {shrink:.1%}：草稿正文 {d['正文字符']} 字符，"
            f"docx 只有 {w['正文字符']}（容差 {tolerance:.0%}）"
        )

    seen: dict[str, int] = {}
    for a in d["素材引用"]:
        seen[a] = seen.get(a, 0) + 1
    for a, n in seen.items():
        if n >= 2:
            errs.append(f"重复配图：素材 {a} 被引用 {n} 次——同一张图全稿只允许用一次")

    errs += _check_stale_images(docx_path, d["素材引用"], DATA_ROOT)
    errs += _check_programmatic_figures(d["素材引用"], DATA_ROOT)

    for mark in LEAK_MARKS:
        if mark in w["全文"]:
            errs.append(f"标记残留：docx 里出现「{mark}」字样，渲染器容错未生效")

    return errs



def _chapter_drafts(root: Path) -> list[Path]:
    """章草稿 = 草稿/01_*.md .. 07_*.md。
    **排除 00_大纲.md**——大纲是计划不是章节，混进来会把图表标记重复计入。"""
    return sorted(
        p for p in (root / "草稿").glob("[0-9][0-9]_*.md")
        if not p.name.startswith("00_")
    )

def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="草稿↔docx 装配对账")
    ap.add_argument("--docx", default=None)
    ap.add_argument("--draft", nargs="*", default=None)
    ap.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE)
    a = ap.parse_args(argv)

    if a.draft:
        drafts = [Path(x) for x in a.draft]
    else:
        drafts = _chapter_drafts(DATA_ROOT)
    if not drafts:
        print("❌ 找不到草稿（草稿/NN_*.md）")
        return 1

    if a.docx:
        docx_path = Path(a.docx)
    else:
        cands = sorted((DATA_ROOT / "输出").glob("*.docx"))
        cands = [c for c in cands if not c.name.startswith("~$")]
        if not cands:
            print("❌ 找不到输出 docx")
            return 1
        docx_path = max(cands, key=lambda p: p.stat().st_mtime)

    errs = check(drafts, docx_path, a.tolerance)
    if errs:
        print(f"❌ 装配对账未通过（{len(errs)} 项）：")
        for e in errs:
            print(f"  - {e}")
        print("\n渲染丢内容是静默的——报红就别出件，回去查草稿标记与渲染日志。")
        return 1
    print(f"✅ 装配对账通过：{docx_path.name} 与 {len(drafts)} 个草稿一致")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
