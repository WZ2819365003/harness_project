#!/usr/bin/env python3
"""docx 原地精修：在最终成品 docx 上做 run 级查找替换，**保格式、不回炉改 md 重装配**。

为什么需要：装配成品后若发现零星文本问题（口语化、错字、个别串味词、口径措辞），
回炉"改 md → 重渲染 → 重装配"既重又易扰动其它内容；本工具直接在 docx 上原地替换，
继承命中处原有字体/字号/样式，图、表结构、编号一律不动。

难点与对策：Word 常把一句话拆成多个 run（拼音纠错、样式切换等），朴素 replace 会因
匹配串跨 run 而漏掉。本工具在**段落级**把匹配串跨 run 定位后，把替换文本落到匹配起始 run、
清空其余命中片段，从而跨 run 也能命中，且替换文本继承起始 run 的格式。

覆盖范围：正文段落 + 所有表格单元格（含嵌套表格）+ 页眉页脚。

用法：
  # 预览（不写盘），从 JSON 词表读 [{"find":..,"replace":..}, ...]
  python3 docx_replace.py 文件.docx --map 替换表.json --dry-run
  # 应用（自动备份 .bak）
  python3 docx_replace.py 文件.docx --map 替换表.json --apply
  # 直接命令行给单/多对
  python3 docx_replace.py 文件.docx --pair "难的是=>难点在于" --pair "咱们=>我方" --apply
  # 用内置口语词表（check_draft_scope.COLLOQUIAL）批量去口语化
  python3 docx_replace.py 文件.docx --colloquial --dry-run
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from docx import Document


def _replace_in_paragraph(p, find: str, repl: str) -> int:
    """段落内 run 级替换：跨 run 命中也能替换，替换文本继承匹配起始 run 的格式。
    右→左应用，避免偏移错乱与 repl⊇find 时的死循环。返回替换次数。"""
    runs = p.runs
    if not runs:
        return 0
    text = "".join(r.text for r in runs)
    positions = []
    start = 0
    while True:
        i = text.find(find, start)
        if i < 0:
            break
        positions.append(i)
        start = i + len(find)
    if not positions:
        return 0
    for pos in reversed(positions):
        end = pos + len(find)
        cum = 0
        bounds = []
        for r in runs:
            bounds.append((r, cum, cum + len(r.text)))
            cum += len(r.text)
        for r, rs, re_ in bounds:
            if re_ <= pos or rs >= end:
                continue  # 该 run 完全在匹配区间之外
            local_s = max(pos, rs) - rs
            local_e = min(end, re_) - rs
            if rs <= pos < re_:          # 含匹配起点的 run：落替换文本（继承其格式）
                r.text = r.text[:local_s] + repl + r.text[local_e:]
            else:                        # 中段/末段命中 run：清空命中片段
                r.text = r.text[:local_s] + r.text[local_e:]
    return len(positions)


def _iter_paragraphs(doc):
    """遍历正文、所有表格单元格（含嵌套）、页眉页脚的段落。"""
    def _cell_paras(tbl):
        for row in tbl.rows:
            for cell in row.cells:
                yield from cell.paragraphs
                for t in cell.tables:
                    yield from _cell_paras(t)
    yield from doc.paragraphs
    for tbl in doc.tables:
        yield from _cell_paras(tbl)
    for sec in doc.sections:
        for hf in (sec.header, sec.footer, sec.first_page_header, sec.first_page_footer):
            if hf is not None:
                yield from hf.paragraphs


def apply_replacements(doc, pairs: list[tuple[str, str]]) -> dict[str, int]:
    counts = {f"{a}=>{b}": 0 for a, b in pairs}
    for p in _iter_paragraphs(doc):
        for a, b in pairs:
            if a and a in p.text:
                counts[f"{a}=>{b}"] += _replace_in_paragraph(p, a, b)
    return counts


def _load_pairs(args) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    if args.map:
        data = json.loads(Path(args.map).read_text(encoding="utf-8"))
        for d in data:
            pairs.append((d["find"], d["replace"]))
    for pr in (args.pair or []):
        if "=>" not in pr:
            print(f"⚠️ 忽略格式错误的 --pair（需 find=>replace）：{pr}", file=sys.stderr)
            continue
        a, b = pr.split("=>", 1)
        pairs.append((a, b))
    if args.colloquial:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import check_draft_scope
        for a, b in check_draft_scope.COLLOQUIAL.items():
            pairs.append((a, b))
    # 去重、去空
    seen, out = set(), []
    for a, b in pairs:
        if a and (a, b) not in seen:
            seen.add((a, b))
            out.append((a, b))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="docx 原地精修（run 级查找替换，保格式，不回炉）")
    ap.add_argument("docx")
    ap.add_argument("--map", help="JSON 词表：[{\"find\":..,\"replace\":..}, ...]")
    ap.add_argument("--pair", action="append", help="单对替换 find=>replace，可多次")
    ap.add_argument("--colloquial", action="store_true", help="加载内置口语词表批量去口语化")
    ap.add_argument("--apply", action="store_true", help="写盘（默认仅预览）")
    ap.add_argument("--dry-run", action="store_true", help="仅预览命中数，不写盘")
    args = ap.parse_args()

    path = Path(args.docx)
    if not path.exists():
        print(f"❌ 找不到文件：{path}", file=sys.stderr)
        return 1
    pairs = _load_pairs(args)
    if not pairs:
        print("❌ 未提供任何替换对（--map / --pair / --colloquial）。", file=sys.stderr)
        return 1

    doc = Document(str(path))
    counts = apply_replacements(doc, pairs)
    total = sum(counts.values())
    hit = {k: v for k, v in counts.items() if v}
    miss = [k for k, v in counts.items() if not v]

    print("=" * 60)
    print(f"docx 原地精修 · {path.name} · 替换对 {len(pairs)} 组 · 命中 {total} 处")
    print("=" * 60)
    for k, v in hit.items():
        print(f"  ✓ {k}   ×{v}")
    if miss:
        print(f"  （未命中 {len(miss)} 组：{'、'.join(m.split('=>')[0] for m in miss[:12])}"
              f"{'…' if len(miss) > 12 else ''}）")

    do_write = args.apply and not args.dry_run
    if do_write and total:
        from check_template_format import prepare_derived_output, stamp_derived_output
        try:
            format_context = prepare_derived_output(path)
        except (ValueError, OSError) as exc:
            print(f"❌ 框架格式：{exc}", file=sys.stderr)
            return 2
        bak = path.with_suffix(path.suffix + ".bak")
        if not bak.exists():
            shutil.copy2(str(path), str(bak))
        doc.save(str(path))
        stamp_derived_output(format_context, path)
        print(f"\n✅ 已原地写盘（备份：{bak.name}）。图/表/编号未改，仅替换文本、保留格式。")
    elif total:
        print("\n（预览模式：加 --apply 写盘；会先备份 .bak）")
    else:
        print("\n（无命中，未改动。）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
