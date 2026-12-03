#!/usr/bin/env python3
"""装配完整性闸：对账「整本投标文件 docx」←→「各技术分章 docx」。

assemble_into_framework / assemble_tech_sections 做的是"删段再插入"的 XML 手术，
一旦标题定位错位或图片 rels 搬运失败，内容会静默丢失——而 verify_bid 只验收分章
docx，整本文件此前没有任何闸。本脚本补上产线最后一环：

对每个技术章（章号 ≥ 技术标起始章号、且分章 docx 已生成），核对整本中：
  · 缺章：整本里找不到该章标题段（一级标题或与章标题精确同名）→ ERROR
  · 字数缩水：该章切片中文字数 < 分章 docx 的 ratio（默认 95%）→ ERROR
  · 丢图：该章切片嵌入图片数（a:blip）< 分章 docx → ERROR
  · 丢标题：分章的小节标题在该章切片里找不到（编号归一化后比对）→ ERROR
  · 重复配图：同一章内同一张图片（media 二进制哈希相同）出现 ≥2 次 → ERROR
    （插图脚本重复运行/一图两插的典型事故，必须 ban；确属有意复用须换图或书面豁免）

整本还做两道"格式服从框架"校验（装配内容必须服从框架格式，不能带私货）：
  · 悬空样式：document.xml 引用了 styles.xml 里不存在的 pStyle（源分章样式被原样
    复制、框架里没有 → Word 回退 Normal，格式与多级编号全坏）→ ERROR
  · 字体（main 执行）：整本按 verify_bid 同口径查违禁字体与中文 eastAsia 落宋体 → ERROR

切片口径：整本按"章标题段 → 下一个章标题段/一级标题段"划界。技术章之后若紧跟
非配置章（商务章），其内容会被并入前一章切片——只会让字数偏多，不会造成误报
（所有判据都是"不得少于分章"的单向下限）。

用法：
  python3 lib/scripts/check_assembly.py                       # 默认 输出/<整本输出名>
  python3 lib/scripts/check_assembly.py --assembled 输出/xxx.docx
  python3 lib/scripts/check_assembly.py --ratio 0.9
"""
from __future__ import annotations

import argparse
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa: E402
from load_config import load_merged  # noqa: E402

try:
    from docx import Document
    from docx.text.paragraph import Paragraph
except ImportError:
    # 缺依赖 = 基础设施失败，不得静默 exit 0 冒充"装配对账通过"（Codex P1-4b）。
    print("❌ 【基础设施】python-docx 未安装，无法装配对账（非通过）。pip install python-docx", file=sys.stderr)
    sys.exit(3)

NS_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
NS_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _cjk(s: str) -> int:
    return len(re.findall(r"[一-鿿]", s))


def _norm(s: str) -> str:
    """归一化标题：去各级编号（含"第X章/部分"前缀）、空白、标点，留核心字。"""
    s = re.sub(r"^\s*第\s*[一二三四五六七八九十0-9]+\s*[章部分节篇]\s*", "", str(s).strip())
    s = re.sub(r"^\s*（[一二三四五六七八九十0-9]+）\s*", "", s)
    s = re.sub(r"^[一二三四五六七八九十]+[、.．。\)）\s]+", "", s)
    # 去阿拉伯编号前缀。注意：只在"多级编号(含点)"或"单级编号后跟分隔符"时才剥，
    # 否则会误伤本身以数字开头的标题（如「7×24小时分级运维响应机制」被剥成「×24小时…」）。
    s = re.sub(r"^(?:\d+(?:[.．]\d+)+[、.．。\)）\s]*|\d+[、.．。\)）\s]+)", "", s)
    return re.sub(r"[\s、，,。.：:（）()\-—·/]+", "", s)


def _style_norm(par) -> str:
    try:
        return (par.style.name or "").strip().lower().replace(" ", "").replace("　", "")
    except Exception:
        return ""


def _is_heading(par) -> bool:
    sty = _style_norm(par)
    return sty.startswith("heading") or sty.startswith("标题")


def _is_h1(par) -> bool:
    return _style_norm(par) in ("heading1", "标题1")


def _el_text(el) -> str:
    """元素内全部 w:t 文本。不能用 itertext()：python-docx 的 CT_P/CT_R 重写了
    .text 属性，lxml itertext 会在 p/r/t 各层重复吐同一段文本（三倍计数）。"""
    return "".join(t.text or "" for t in el.iter(f"{NS_W}t"))


R_EMBED = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"


def _element_stats(elements, doc) -> dict:
    """一组 body 元素的 {cjk, images, headings, blip_rids, fonts, ea}。
    fonts/ea 采自 w:rFonts 属性（不含 w:lang），用于"技术章切片字体服从"校验——
    只扫装配进来的技术章内容，框架自带的商务章/封面用什么字体是框架自己的格式，不管。"""
    cjk_total, images, headings, blip_rids = 0, 0, [], []
    fonts: set[str] = set()
    ea: set[str] = set()
    for el in elements:
        cjk_total += _cjk(_el_text(el))
        blips = el.findall(f".//{NS_A}blip")
        images += len(blips)
        blip_rids.extend(b.get(R_EMBED) for b in blips if b.get(R_EMBED))
        for rf in el.iter(f"{NS_W}rFonts"):
            for attr in ("ascii", "hAnsi", "cs"):
                v = rf.get(f"{NS_W}{attr}")
                if v:
                    fonts.add(v)
            v = rf.get(f"{NS_W}eastAsia")
            if v:
                ea.add(v)
                fonts.add(v)
        if el.tag == f"{NS_W}p":
            par = Paragraph(el, doc)
            if _is_heading(par) and par.text.strip():
                headings.append(par.text.strip())
    return {"cjk": cjk_total, "images": images, "headings": headings,
            "blip_rids": blip_rids, "fonts": fonts, "ea": ea}


def _media_hash_map(path: Path) -> dict[str, str]:
    """rId → 图片二进制 md5（据 document.xml.rels 与 media 内容）。"""
    import hashlib
    out: dict[str, str] = {}
    try:
        with zipfile.ZipFile(path) as z:
            rels = z.read("word/_rels/document.xml.rels").decode("utf-8", "ignore")
            for rid, target in re.findall(r'Id="(rId\d+)"[^>]*Target="(media/[^"]+)"', rels):
                try:
                    out[rid] = hashlib.md5(z.read(f"word/{target}")).hexdigest()
                except KeyError:
                    continue
    except Exception:
        pass
    return out


def dangling_styles(path: Path) -> list[str]:
    """document.xml 里引用、但 styles.xml 未定义的 pStyle（装配把源样式带进框架的私货，
    Word 会回退 Normal——格式与多级编号全坏，是"不服从框架格式"的客观信号）。"""
    try:
        with zipfile.ZipFile(path) as z:
            doc = z.read("word/document.xml").decode("utf-8", "ignore")
            sty = z.read("word/styles.xml").decode("utf-8", "ignore")
    except Exception:
        return []
    defined = set(re.findall(r'w:styleId="([^"]+)"', sty))
    used = set(re.findall(r'<w:pStyle w:val="([^"]+)"', doc))
    # Word 内置 Heading1/Heading2 等样式可由应用提供而不写入 styles.xml；
    # 它们不是装配私带样式，也不会造成回退 Normal，不能误判为悬空。
    builtins = {f"Heading{i}" for i in range(1, 10)} | {f"标题{i}" for i in range(1, 10)}
    return sorted(used - defined - builtins)


def doc_stats(path: Path) -> dict:
    """分章 docx 的整体统计。"""
    doc = Document(str(path))
    return _element_stats(list(doc.element.body.iterchildren()), doc)


def assembled_stats(path: Path, chapter_titles: list[str]) -> dict[str, dict]:
    """整本 docx 按章标题切片，返回 {章标题: {cjk, images, headings}}。
    章标题段本身不计入该章 headings（避免与分章的章标题重复比对）。"""
    doc = Document(str(path))
    norm_titles = {_norm(t): t for t in chapter_titles if _norm(t)}
    buckets: dict[str, list] = {}
    current: str | None = None
    for el in doc.element.body.iterchildren():
        if el.tag == f"{NS_W}p":
            par = Paragraph(el, doc)
            text_n = _norm(par.text)
            if text_n and (_is_h1(par) or text_n in norm_titles):
                matched = norm_titles.get(text_n)
                if matched is None and _is_h1(par):
                    # 一级标题但按后缀匹配（框架章标题常带"（七）"等前缀编号）
                    matched = next((t for n, t in norm_titles.items() if text_n.endswith(n)), None)
                if matched is not None:
                    current = matched
                    buckets.setdefault(current, [])
                    continue
                if _is_h1(par):
                    current = None  # 进入非对账章（商务章等）
                    continue
        if current is not None:
            buckets[current].append(el)
    return {t: _element_stats(els, doc) for t, els in buckets.items()}


def check(assembled: Path, chapters: list[dict], out_dir: Path, ratio: float = 0.95,
          banned_fonts: set[str] | None = None, allowed_ea: set[str] | None = None) -> dict:
    errors, warnings, passed = [], [], []
    titles = [str(c.get("标题", "")).strip() for c in chapters]
    buckets = assembled_stats(assembled, titles)
    rid2hash = _media_hash_map(assembled)
    dangling = dangling_styles(assembled)
    if dangling:
        errors.append(f"【悬空样式】整本引用了框架未定义的段落样式 {dangling}——"
                      "装配内容未服从框架格式（Word 将回退 Normal，格式与多级编号损坏），"
                      "检查 retag_heading 映射或分章样式带入")
    for c in chapters:
        title = str(c.get("标题", "")).strip()
        src = out_dir / c.get("out", "")
        if not src.exists():
            warnings.append(f"分章未生成，跳过对账：{c.get('out', '?')}")
            continue
        s = doc_stats(src)
        b = buckets.get(title)
        if b is None:
            errors.append(f"【缺章】整本中未找到章「{title}」的标题段——装配可能失败或标题被改写")
            continue
        # 口径对齐：整本切片以章标题段为界、不含标题段本身，分章基数须扣掉章标题字数
        title_n = _norm(title)
        title_head = next((h for h in s["headings"] if _norm(h) == title_n), None)
        src_cjk = s["cjk"] - (_cjk(title_head) if title_head else 0)
        if src_cjk and b["cjk"] < src_cjk * ratio:
            errors.append(f"【字数缩水】「{title}」整本 {b['cjk']} 字 < 分章 {src_cjk} 字的 {ratio:.0%}——装配丢内容")
        if b["images"] < s["images"]:
            errors.append(f"【丢图】「{title}」整本嵌入图 {b['images']} < 分章 {s['images']}——图片关系(rels)搬运失败")
        # 重复配图（必须 ban）：同章内同一张图（media 哈希相同）出现 ≥2 次
        hash_count: dict[str, int] = {}
        for rid in b.get("blip_rids", []):
            h = rid2hash.get(rid)
            if h:
                hash_count[h] = hash_count.get(h, 0) + 1
        dups = {h: c for h, c in hash_count.items() if c >= 2}
        if dups:
            detail = "、".join(f"同一图×{c}" for c in sorted(dups.values(), reverse=True)[:5])
            errors.append(f"【重复配图】「{title}」有 {len(dups)} 张图片被重复插入（{detail}）——"
                          "插图脚本重复运行或一图两插；删重后重装配（确属有意复用须换图或书面豁免）")
        # 字体服从（只查装配进来的技术章切片；框架自带章节的字体是框架自己的格式，不查）
        if banned_fonts:
            bad = sorted({f for f in b.get("fonts", set())
                          if any(x in f.lower() for x in banned_fonts)})
            if bad:
                errors.append(f"【违禁字体】「{title}」切片出现 {bad}——装配内容未服从框架/配置字体")
        if allowed_ea:
            bad_ea = sorted(v for v in b.get("ea", set()) if v not in allowed_ea)
            if bad_ea:
                errors.append(f"【中文未落宋体】「{title}」切片 eastAsia 异常: {bad_ea}")
        norm_asm = [_norm(h) for h in b["headings"]]
        missing = [h for h in s["headings"]
                   if _norm(h) and _norm(h) != title_n
                   and not any(_norm(h) == x or _norm(h) in x for x in norm_asm)]
        if missing:
            shown = "、".join(missing[:5]) + ("…" if len(missing) > 5 else "")
            errors.append(f"【丢标题】「{title}」有 {len(missing)} 个分章小节标题在整本中找不到：{shown}")
        if not any(f"「{title}」" in e for e in errors):
            passed.append(f"✅ {title} — 字{b['cjk']}/{src_cjk} 图{b['images']}/{s['images']} 标题{len(b['headings'])}/{len(s['headings'])}")
    return {"errors": errors, "warnings": warnings, "passed": passed}


def main() -> int:
    ap = argparse.ArgumentParser(description="装配完整性闸：整本 docx 与分章 docx 对账")
    ap.add_argument("--assembled", help="整本 docx 路径（默认 输出/<整本输出名>）")
    ap.add_argument("--ratio", type=float, default=0.95, help="章字数下限比例（默认 0.95）")
    args = ap.parse_args()

    cfg = load_merged()
    out_dir = DATA_ROOT / cfg.get("输出目录", "输出")
    assembled = Path(args.assembled) if args.assembled else out_dir / cfg.get("整本输出名", "投标文件（技术标已填）.docx")
    if not assembled.exists():
        print(f"❌ 整本 docx 不存在：{assembled}")
        return 2
    start = int(cfg.get("技术标起始章号", 1))
    chapters = [c for c in cfg.get("章节", {}).values() if int(c.get("章号", 0)) >= start]
    if not chapters:
        print("⚠️  配置中无技术章，无从对账。")
        return 0

    # 字体口径与 verify_bid 同源（违禁字体 / 允许的中文 eastAsia，读项目配置）
    try:
        import verify_bid
        banned_fonts, allowed_ea = set(verify_bid.BANNED_FONTS), set(verify_bid.ALLOWED_EA)
    except Exception:
        banned_fonts, allowed_ea = None, None
    r = check(assembled, chapters, out_dir, ratio=args.ratio,
              banned_fonts=banned_fonts, allowed_ea=allowed_ea)
    print(f"装配完整性对账：{assembled.name}")
    print("=" * 48)
    for p in r["passed"]:
        print(p)
    for w in r["warnings"]:
        print(f"⚠️  {w}")
    for e in r["errors"]:
        print(f"❌ {e}")
    print("=" * 48)
    if r["errors"]:
        print("❌ 装配存在完整性缺口，修复后重新装配再出件。")
        return 2
    print("✅ PASS：整本与分章对账一致。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
