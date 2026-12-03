#!/usr/bin/env python3
"""
标题编号装配验证——层级派生编号是否自洽 + 是否偏离大纲契约。

思路（对齐用户三步）：
  ① 大纲阶段把 ≥三级标题连编号列成"契约"（config/大纲.md 里形如 `3.1 / 3.1.1 / 3.1.1.1`）。
  ② 装配（generate_docx.js）按 ##/###/#### 层级 + 每表单基章号自动派生编号（勿手写数字）。
  ③ 本脚本读装配好的 docx，抽出每个标题的编号，校验：
       a. 自洽性：编号位数==标题层级；兄弟号连续不跳号；子号从 .1 起。
       b. 契约符合：若 config/大纲.md 有带编号标题清单，则装配编号应为其子集（不缺不错）。

机制层通用、行业无关：只解析编号形态，不含行业词。软/硬分级：
  自洽性破坏（跳号/层级错位）→ 错误(阻断)；契约缺项 → 警告(建议)。

用法：python3 lib/scripts/check_heading_numbering.py [docx...]
      不传参则自动扫描 输出/*.docx（跳过固定表单壳）。
退出码：0 无阻断；1 有自洽性错误。
"""
from __future__ import annotations
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT

OUT = DATA_ROOT / "输出"
OUTLINE = DATA_ROOT / "config" / "大纲.md"

try:
    from docx import Document
except ImportError:
    print("需要 python-docx：pip install python-docx", file=sys.stderr)
    sys.exit(2)

# 段首编号：3 / 3.1 / 3.1.1 / 3.1.1.1（允许全角空格、顿号/点分隔后接标题文本）
NUM_RE = re.compile(r"^\s*(\d+(?:\.\d+)+)\s*[　 、.]*\S")
HEAD_STYLE_RE = re.compile(r"Heading\s*([1-9])", re.I)


def heading_level(p) -> int | None:
    """标题层级：优先段落样式 Heading N；否则 None（非标题）。"""
    sty = (p.style.name if p.style else "") or ""
    m = HEAD_STYLE_RE.search(sty)
    if m:
        return int(m.group(1))
    return None


def extract_headings(docx: Path):
    """返回 [(level, number_str, text)]，仅取带层级派生编号的标题。"""
    doc = Document(str(docx))
    out = []
    for p in doc.paragraphs:
        lvl = heading_level(p)
        if lvl is None:
            continue
        txt = p.text.strip()
        m = NUM_RE.match(txt)
        if not m:
            continue  # 章标题(章号无小数)或无编号标题，跳过自洽校验
        out.append((lvl, m.group(1), txt))
    return out


def check_self_consistency(headings):
    """编号位数==层级；同父下兄弟号连续；子号从1起。返回错误列表。"""
    errs = []
    seen = {}  # 父前缀 -> 上一个兄弟末段号
    for lvl, num, txt in headings:
        parts = num.split(".")
        depth = len(parts)
        # a. 位数应与 Heading 层级一致（H2=2段…；章标题 H1 无小数已被过滤）
        # 允许基章号为多位（如 15），只看"段数==层级"
        if depth != lvl:
            errs.append(f"层级错位：{num}（{depth}段）却是 Heading{lvl} — {txt[:24]}")
            continue
        parent = ".".join(parts[:-1])
        last = int(parts[-1])
        prev = seen.get(parent)
        if prev is None:
            if last != 1:
                errs.append(f"子号未从 .1 起：{num}（父 {parent} 首现即 .{last}） — {txt[:24]}")
        else:
            if last != prev + 1:
                errs.append(f"兄弟跳号：{num}（父 {parent} 上一个 .{prev}，本次 .{last}） — {txt[:24]}")
        seen[parent] = last
    return errs


def outline_contract() -> set[str]:
    """从 config/大纲.md 抽带编号标题清单（形如 3.1 / 3.1.1）作为契约。
    只取"标题位/列表位"行首编号（^### 3.1 / ^- 3.1 / ^3.1 空格接标题），
    避开正文里的版本号/比值（2.0、3:2 等）误命中。"""
    if not OUTLINE.exists():
        return set()
    nums = set()
    head = re.compile(r"^\s*(?:#{1,6}\s*|[-*]\s*|\|\s*)?(\d+\.\d+(?:\.\d+)*)\s+\S")
    for line in OUTLINE.read_text(encoding="utf-8").splitlines():
        m = head.match(line)
        if m:
            nums.add(m.group(1))
    return nums


def contract_missing(contract: set[str], assembled: set[str]) -> list[str]:
    """返回未装配的编号契约。

    当模板采用“（一）章标题 + 无阿拉伯小节编号”的版式时，Word 段落中不存在
    可供本闸比较的编号，不能因此把整套 Markdown 大纲误报为缺失；此时自洽性
    校验仍照常完成，覆盖关系交由正文覆盖闸核验。
    """
    if not assembled:
        return []
    return sorted(contract - assembled, key=lambda s: [int(x) for x in s.split(".")])


def main() -> int:
    args = [Path(a) for a in sys.argv[1:]]
    if not args:
        args = sorted(p for p in OUT.glob("*.docx") if not p.name.startswith("~$")) if OUT.exists() else []
    if not args:
        print("无 docx 可验证。", file=sys.stderr)
        return 0

    contract = outline_contract()
    total_err = 0
    print("=" * 56)
    print("标题编号装配验证")
    print("=" * 56)
    assembled = set()
    for d in args:
        if not d.exists():
            continue
        heads = extract_headings(d)
        assembled |= {n for _, n, _ in heads}
        errs = check_self_consistency(heads)
        status = "✅" if not errs else "❌"
        print(f"\n{status} {d.name} — 带编号标题 {len(heads)} 个")
        for e in errs:
            print(f"    ❌ {e}")
        total_err += len(errs)

    if contract:
        missing = contract_missing(contract, assembled)
        if missing:
            print(f"\n⚠️ 契约缺项（大纲列了但装配未见）{len(missing)}：{'、'.join(missing[:20])}")
        elif not assembled:
            print("\n（模板未输出阿拉伯分级编号，跳过编号契约比对；正文覆盖由覆盖闸核验。）")
        else:
            print("\n✅ 装配编号完全覆盖大纲编号契约。")
    else:
        print("\n（config/大纲.md 未列带编号标题清单，跳过契约比对；建议大纲列到≥三级）")

    print("\n" + "=" * 56)
    print(f"汇总：自洽性错误 {total_err} 处" + ("（阻断）" if total_err else "，编号自洽"))
    print("=" * 56)
    return 1 if total_err else 0


if __name__ == "__main__":
    sys.exit(main())
