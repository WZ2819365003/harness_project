#!/usr/bin/env python3
"""按「图名 → 真实截图」映射，把 docx 里的 [IMAGE: …] 提示词占位替换为真实截图（出 _插图版，非破坏）。

用途：图片增强定稿后，把素材库里的真实平台截图嵌进已渲染的分章 docx 或已装配的整本
docx，替换掉深色大屏提示词占位框。**匹配（图名↔哪张截图）是判断活**，由控制器/人按
`assets/标书素材/精华索引.md` 或项目 `素材库/素材索引.md` 语义完成、写进映射文件；
**本脚本只做机械插入**：定位图注前的 `[IMAGE:` 占位段 → 清掉灰底边框 → 居中嵌真图 → 按版心宽缩放。

映射文件（JSON）：
  {
    "图名核心": "截图相对路径",
    "图名核心2": ["路径A", "路径B"]     // 同一图名在文中出现多次时给列表，按出现顺序依次取
  }
  · 图名核心 = 图注（如「图6-2 区域用能总览大屏…」）里能唯一命中的一段文字；
  · 路径相对 --assets 基目录（默认 assets/标书素材/截图素材），也可写绝对路径。

红线：**同一张截图全稿只允许用一次**（重复配图是必拦事故）——脚本发现同一文件被映射/插入
两次即报错退出，与装配闸【重复配图】ERROR 同口径。

用法：
  python3 lib/scripts/insert_screenshots.py --docx 输出/6_技术标.docx --map config/图映射.json
  python3 lib/scripts/insert_screenshots.py --docx 输出/整本.docx --map config/图映射.json --width-cm 14.6 --out 输出/整本_插图版.docx
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

try:
    import docx
    from docx.shared import Cm
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
except ImportError:
    print("❌ 需要 python-docx：pip install python-docx", file=sys.stderr)
    sys.exit(1)

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from _paths import DATA_ROOT, HARNESS_ROOT  # noqa
except Exception:  # 允许脱离项目直接跑
    DATA_ROOT = Path.cwd()
    HARNESS_ROOT = Path(__file__).resolve().parent.parent.parent

A_BLIP = qn("a:blip")
W_T = qn("w:t")
R_EMBED = qn("r:embed")
DEFAULT_ASSETS = HARNESS_ROOT / "assets" / "标书素材" / "截图素材"


# ── 幂等/查重工具（保留：供 dedup 与外部复用）──────────────────────────────
def blip_hashes_after(p, doc, lookahead: int = 6) -> set[str]:
    """锚点段之后 lookahead 个块里已嵌图片的 md5 集合——用于避免同图重复插入。"""
    hashes: set[str] = set()
    el = p._p
    for _ in range(lookahead):
        el = el.getnext()
        if el is None:
            break
        blips = el.findall(f".//{A_BLIP}")
        for b in blips:
            part = doc.part.related_parts.get(b.get(R_EMBED))
            if part is not None:
                hashes.add(hashlib.md5(part.blob).hexdigest())
        if not blips:
            text = "".join(t.text or "" for t in el.findall(f".//{W_T}")).strip()
            if text and not text.startswith("▲"):
                break
    return hashes


# ── 通用插入 ────────────────────────────────────────────────────────────
def _strip_box(p) -> None:
    """清空占位段文字并去掉灰底与边框，供嵌图。"""
    for r in list(p.runs):
        r._element.getparent().remove(r._element)
    pPr = p._p.find(qn("w:pPr"))
    if pPr is not None:
        for tag in ("w:shd", "w:pBdr"):
            e = pPr.find(qn(tag))
            if e is not None:
                pPr.remove(e)


def _placeholder_before(paras, cap_idx: int, back: int = 4) -> int | None:
    """图注前最近的 `[IMAGE:` 占位段下标。"""
    for j in range(cap_idx - 1, max(-1, cap_idx - back), -1):
        if paras[j].text.strip().startswith("[IMAGE:"):
            return j
    return None


def _resolve(png: str, assets_base: Path) -> Path:
    p = Path(png)
    return p if p.is_absolute() else (assets_base / png)


def load_map(map_path: Path) -> dict:
    return json.loads(Path(map_path).read_text(encoding="utf-8"))


def insert_by_map(doc, mapping: dict, assets_base: Path, width_cm: float):
    """按映射把真图替换进占位。返回 (done, missing_placeholder, missing_file, dup_files)。"""
    # 图名 → 待用文件队列（列表支持同名多处）
    queues: dict[str, list[Path]] = {}
    for core, val in mapping.items():
        vals = val if isinstance(val, list) else [val]
        queues[core] = [_resolve(v, assets_base) for v in vals]

    used_files: dict[str, str] = {}   # md5 → 首次用它的图名（查重）
    dup_files, missing_file, missing_ph, done = [], [], [], []
    paras = doc.paragraphs
    for i, p in enumerate(paras):
        cap = p.text.strip()
        if not cap.startswith("图"):
            continue
        core = next((c for c in queues if c in cap and queues[c]), None)
        if core is None:
            continue
        png = queues[core].pop(0)
        if not png.exists():
            missing_file.append((cap[:34], str(png)))
            continue
        digest = hashlib.md5(png.read_bytes()).hexdigest()
        if digest in used_files:
            dup_files.append((cap[:34], png.name, used_files[digest]))
            continue  # 同图不重复插（重复配图必拦）
        ph = _placeholder_before(paras, i)
        if ph is None:
            missing_ph.append(cap[:34])
            continue
        pp = paras[ph]
        _strip_box(pp)
        pp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pp.add_run().add_picture(str(png), width=Cm(width_cm))
        used_files[digest] = cap[:20]
        done.append((cap[:38], png.name))
    return done, missing_ph, missing_file, dup_files


def main() -> int:
    ap = argparse.ArgumentParser(description="按图名映射把真实截图替换进 docx 占位（出 _插图版）")
    ap.add_argument("--docx", required=True, help="目标 docx（分章或整本）")
    ap.add_argument("--map", required=True, help="图名→截图 映射 JSON")
    ap.add_argument("--assets", help="截图基目录（默认 assets/标书素材/截图素材）")
    ap.add_argument("--width-cm", type=float, default=14.6, help="嵌图宽度 cm（默认版心宽 14.6）")
    ap.add_argument("--out", help="输出路径（默认原名加 _插图版）")
    ap.add_argument("--strict", action="store_true", help="有重复图/缺文件即非零退出")
    args = ap.parse_args()

    docx_path = Path(args.docx)
    if not docx_path.is_absolute():
        docx_path = DATA_ROOT / docx_path
    if not docx_path.exists():
        print(f"❌ docx 不存在：{docx_path}", file=sys.stderr)
        return 2
    map_path = Path(args.map)
    if not map_path.is_absolute():
        map_path = DATA_ROOT / map_path
    assets_base = Path(args.assets) if args.assets else DEFAULT_ASSETS
    if not assets_base.is_absolute():
        assets_base = DATA_ROOT / assets_base

    from check_template_format import prepare_derived_output, stamp_derived_output
    try:
        format_context = prepare_derived_output(docx_path)
    except (ValueError, OSError) as exc:
        print(f"❌ 框架格式：{exc}", file=sys.stderr)
        return 2
    doc = docx.Document(str(docx_path))
    done, miss_ph, miss_file, dup = insert_by_map(doc, load_map(map_path), assets_base, args.width_cm)
    out = Path(args.out) if args.out else docx_path.with_name(docx_path.stem + "_插图版.docx")
    if not out.is_absolute():
        out = DATA_ROOT / out
    if format_context is not None and out.resolve() == format_context[2].resolve():
        print("❌ 输出路径不能覆盖原框架 Word", file=sys.stderr)
        return 2
    doc.save(str(out))
    stamp_derived_output(format_context, out)

    print(f"✅ 插入真图 {len(done)} 张 → {out.name}")
    for cap, fn in done:
        print(f"   · {cap}  ←  {fn}")
    if miss_ph:
        print(f"⚠ 命中图注但未找到 [IMAGE: 占位段（{len(miss_ph)}）：{miss_ph}")
    if miss_file:
        print(f"⚠ 截图文件缺失（{len(miss_file)}）：{[f for _, f in miss_file]}")
    if dup:
        print(f"❌ 重复配图（同一截图被映射到多处，已跳过第二次）：{dup}")
    fail = bool(args.strict and (dup or miss_file))
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
