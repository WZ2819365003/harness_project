#!/usr/bin/env python3
"""从招标文件抽取【业务需求清单】（功能模块→子功能→功能描述 表格）成结构化骨架。

为什么要它：招标文件是撰写标书的唯一内容源，系统功能设计的模块/子功能必须逐条对齐
招标需求清单。但需求清单常埋在 docx 表格里，靠人/记忆去抠极易跑偏（用成品的心智模型
代替招标内容）。本脚本把需求清单原样抽出来，规划者据此建大纲与"必备功能清单"，写作者
据此点题——把"对齐需求清单"从口号变成机制。

识别：表头含（模块|功能模块）+（子功能|功能）+（描述|功能描述）的表，按功能模块分组、
子功能去重，原样保留招标用词。

产出（默认写到当前活动项目 config/需求清单.md，并打印子功能清单供填 必备功能清单）：
  config/需求清单.md  —— 功能模块 / 子功能 / 功能描述，逐条照招标原文

用法：
  python3 lib/scripts/extract_requirements.py                  # 抽当前项目 inputs/招标文件/ 下的招标 docx
  python3 lib/scripts/extract_requirements.py --src 路径.docx  # 指定招标文件
  python3 lib/scripts/extract_requirements.py --print-only     # 只打印不写文件
"""
from __future__ import annotations
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa

try:
    import docx
except ImportError:
    print("❌ 需要 python-docx：pip install python-docx", file=sys.stderr)
    sys.exit(1)

# 表头变体：兼容招标「功能模块/子功能/功能描述」与技术规范书业务应用表「功能项/功能子项/功能说明」。
# 业务应用表是详细方案层级的权威源（功能项=三级、功能子项=四级），须与招标需求表并入同一份需求清单。
MOD_HDR = ("模块", "功能模块", "功能项")
SUB_HDR = ("子功能", "功能", "功能子项")
DESC_HDR = ("描述", "功能描述", "说明", "功能说明")


def find_tender(src: str | None) -> Path | None:
    if src:
        p = Path(src)
        return p if p.is_absolute() else DATA_ROOT / p
    cands = sorted((DATA_ROOT / "inputs" / "招标文件").glob("*.docx"))
    if not cands:
        cands = sorted((DATA_ROOT / "输入").glob("*.docx")) + sorted((DATA_ROOT / "inputs").rglob("*.docx"))
    return cands[0] if cands else None


def find_sources(src: str | None) -> list[Path]:
    """需求内容源 = 招标文件 + 技术规范书（业务应用表在规范书里）。--src 指定则只用它。
    招标优先在前（其模块名靠前分组），规范书业务应用表并入同一清单。"""
    if src:
        p = Path(src)
        p = p if p.is_absolute() else DATA_ROOT / p
        return [p] if p.exists() else []
    roots = [DATA_ROOT / "inputs", DATA_ROOT / "输入"]
    docs: list[Path] = []
    for r in roots:
        if r.exists():
            docs += r.rglob("*.docx")
    docs = sorted(set(p for p in docs if not p.name.startswith("~$")))
    spec = [p for p in docs if re.search(r"规范|技术要求", p.name)]
    tender = [p for p in docs if p not in spec]
    return tender + spec   # 招标在前、规范书在后


def hdr_match(cells: list[str]) -> tuple[int, int, int] | None:
    """返回 (模块列, 子功能列, 描述列) 的下标；不是需求清单表则 None。"""
    idx_mod = idx_sub = idx_desc = -1
    for i, c in enumerate(cells):
        c = c.strip()
        if idx_mod < 0 and c in MOD_HDR:
            idx_mod = i
        elif idx_sub < 0 and c in SUB_HDR:
            idx_sub = i
        elif idx_desc < 0 and any(h == c for h in DESC_HDR):
            idx_desc = i
    if idx_sub >= 0 and idx_desc >= 0:
        return idx_mod, idx_sub, idx_desc
    return None


def extract(doc_path: Path) -> list[dict]:
    d = docx.Document(str(doc_path))
    needs: list[dict] = []
    seen_tables = []
    for t in d.tables:
        if not t.rows:
            continue
        hdr = [c.text.strip() for c in t.rows[0].cells]
        m = hdr_match(hdr)
        if not m:
            continue
        im, isub, idesc = m
        # 去掉与前一张表完全相同的重复（招标常在正文+附件重复需求清单）
        sig = tuple((r.cells[isub].text.strip(), r.cells[idesc].text.strip()) for r in t.rows[1:])
        if sig in seen_tables:
            continue
        seen_tables.append(sig)
        cur_mod = ""
        items: list[tuple[str, str, str]] = []
        last_sub = None
        for r in t.rows[1:]:
            cells = [c.text.strip() for c in r.cells]
            mod = cells[im].strip() if im >= 0 and im < len(cells) else ""
            sub = cells[isub].strip() if isub < len(cells) else ""
            desc = cells[idesc].strip() if idesc < len(cells) else ""
            if mod:
                cur_mod = mod
            if sub and sub != last_sub:
                items.append((cur_mod, sub, desc))
                last_sub = sub
        if items:
            needs.append({"module": items[0][0] or f"需求表{len(needs)+1}", "items": items})
    return needs


# 叙述体编号需求（无表格时的回退）：规范书常写成「2.1 模块名 → 2.1.1 子功能名 → （1）描述」。
# 只在技术规范书类来源上启用（招标正文的须知/评审章节也有 1.1/1.1.1 编号，会误收）。
NARR_MOD = re.compile(r"^(\d+\.\d+)\s*([^\d\s][^。；;，,：:]{1,30})$")
NARR_SUB = re.compile(r"^(\d+\.\d+\.\d+)\s*([^\d\s][^。；;，,：:]{1,30})$")
NARR_DESC = re.compile(r"^[（(]\d+[）)]\s*(.+)$")


def extract_narrative(doc_path: Path) -> list[dict]:
    """叙述体回退：按段落编号层级抽 模块→子功能→描述。至少含 1 个带描述子功能的模块才收，
    纯描述无子功能的条目（如运维服务要求）不算功能模块。产出形状与 extract() 一致。"""
    d = docx.Document(str(doc_path))
    needs: list[dict] = []
    cur_mod, cur_sub, descs = "", "", []
    items: list[tuple[str, str, str]] = []

    def flush_sub():
        nonlocal cur_sub, descs
        if cur_mod and cur_sub and descs:
            items.append((cur_mod, cur_sub, "；".join(descs)))
        cur_sub, descs = "", []

    def flush_mod():
        nonlocal items
        flush_sub()
        if items:
            needs.append({"module": items[0][0], "items": items})
        items = []

    for p in d.paragraphs:
        t = re.sub(r"\s+", " ", p.text).strip()
        if not t:
            continue
        if m := NARR_SUB.match(t):
            flush_sub()
            if cur_mod:
                cur_sub = m.group(2).strip()
            continue
        if m := NARR_MOD.match(t):
            flush_mod()
            cur_mod = m.group(2).strip()
            continue
        if cur_sub and (m := NARR_DESC.match(t)):
            descs.append(m.group(1).strip())
        elif cur_sub and descs and not re.match(r"^[一二三四五六七八九十]+、", t):
            descs[-1] += t          # 描述的续行（如采集内容分项）
        elif re.match(r"^[一二三四五六七八九十]+、", t):
            flush_mod()
            cur_mod = ""
    flush_mod()
    return needs


def structured(needs: list[dict]) -> list[dict]:
    """结构化单一真源：[{module(功能项), 功能子项:[{name,desc}...]}]（跨表按模块列重组、子功能去重）。
    供 check_outline_coverage / verify_bid 直接机器消费，取代"手抄进 必备功能清单"的双写。"""
    order: list[str] = []
    groups: dict[str, list[tuple[str, str]]] = {}
    seen: dict[str, set] = {}
    for n in needs:
        for mod, sub, desc in n["items"]:
            key = mod or n["module"]
            if key not in groups:
                groups[key] = []
                seen[key] = set()
                order.append(key)
            if sub and sub not in seen[key]:
                seen[key].add(sub)
                groups[key].append((sub, desc))
    return [{"module": mod, "功能子项": [{"name": s, "desc": d[:300]} for s, d in groups[mod]]}
            for mod in order]


def render_md(needs: list[dict]) -> str:
    """按 `## 模块·<名称>` 约定渲染（check_outline_coverage 只认这类标题作待覆盖模块；
    辅助小节一律用 ###，避免被覆盖闸误判为模块）。"""
    out = ["# 业务需求清单（从招标文件抽取 · 系统功能设计骨架基准）", "",
           "> 这是写技术标系统功能设计的**内容源**：模块/子功能必须逐条对齐下表（用招标原词点题）。",
           "> 成品标书只供格式/颗粒度参考，业务内容一律以本清单为准。",
           "> 机器约定：`## 模块·<名称>` = 覆盖闸核对的待覆盖模块；其余信息用 `###`；",
           "> 覆盖闸只读大纲的标题行与 bullet 行、**不读表格行**——模块名须逐字出现在大纲标题或 bullet 里。", ""]
    # 跨表按"功能模块"列重新分组（同一模块可能散在多张表/多行）
    groups: dict[str, list[tuple[str, str]]] = {}
    order: list[str] = []
    for n in needs:
        for mod, sub, desc in n["items"]:
            key = mod or n["module"]
            if key not in groups:
                groups[key] = []
                order.append(key)
            groups[key].append((sub, desc))
    allsubs: list[str] = []
    for mod in order:
        out.append(f"## 模块·{mod}")
        out.append("")
        out.append("| 子功能 | 功能描述 |")
        out.append("|---|---|")
        for sub, desc in groups[mod]:
            allsubs.append(sub)
            out.append(f"| {sub} | {desc[:200]} |")
        out.append("")
    out.append("### 子功能清单（填入 项目配置.json 必备功能清单）")
    out.append("")
    out.append("、".join(dict.fromkeys(allsubs)))
    out.append("")
    return "\n".join(out)


SKELETON = """# 需求清单（人工整理骨架 · 招标需求为非标准表/叙述体时用）

> `extract_requirements.py` 未识别到标准"功能模块/子功能/功能描述"表，已生成本骨架。
> 从招标/技术规范书**逐条照抄**整理，不靠记忆、不套既往项目功能划分。填法见
> `assets/templates/需求清单.template.md`。三条机器约定（覆盖闸依赖，勿改格式）：
> 1. 每个待覆盖的功能模块用 `## 模块·<名称>` 标出（`check_outline_coverage` 只认这类标题）；
> 2. 背景/约束/成果/人员/里程碑等非模块信息一律用 `### ` 承载（不算待覆盖模块）；
> 3. 覆盖闸只读大纲的标题行与 bullet 行、**不读表格行**——模块名/评分点原文须逐字出现在大纲标题或 bullet 文本里。

## 模块·<功能模块名，照招标原词>
<该模块的招标原文要点：子功能、对象字段、硬约束（数字/时限加粗）>

### 一、项目定位（背景类，不算模块）
<一期现状 / 建设目标 / 规模指标>

### 二、成果与指标硬约束
<交付物 / 技术指标 / 里程碑>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description="从招标文件抽取业务需求清单成结构化骨架")
    ap.add_argument("--src", help="指定招标文件 docx（默认取 inputs/招标文件/）")
    ap.add_argument("--print-only", action="store_true", help="只打印，不写 config/需求清单.md")
    args = ap.parse_args()

    sources = find_sources(args.src)
    if not sources:
        print("❌ 找不到招标文件/技术规范书 docx（放到 inputs/ 或用 --src 指定）", file=sys.stderr)
        return 1
    needs: list[dict] = []
    for src in sources:
        got = extract(src)
        if got:
            print(f"   ← 《{src.name}》抽到 {len(got)} 组", file=sys.stderr)
        needs += got
    if not needs:
        # 无需求表 → 叙述体编号回退，只看规范书类来源（--src 指定时即用它）
        narr_src = sources if args.src else [p for p in sources if re.search(r"规范|技术要求", p.name)]
        narr_src = list({p.name: p for p in narr_src}.values())   # inputs/ 与 输入/ 同名副本只抽一次
        for src in narr_src:
            got = extract_narrative(src)
            if got:
                print(f"   ← 《{src.name}》叙述体编号抽到 {len(got)} 个模块", file=sys.stderr)
            needs += got
    tender = sources[0]
    if not needs:
        print(f"⚠ 在 {len(sources)} 份来源里均未识别到'功能模块/子功能/功能描述'或业务应用表"
              "（功能项/功能子项/功能说明）结构的表。可能用了别的表头或非表格形式，需人工抠。", file=sys.stderr)
        out = DATA_ROOT / "config" / "需求清单.md"
        if not args.print_only and not out.exists():
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(SKELETON, encoding="utf-8")
            print(f"📄 已生成人工整理骨架 {out.relative_to(DATA_ROOT)}"
                  "（`## 模块·<名称>` 约定见文件头注，照招标原文逐条填）", file=sys.stderr)
        return 2
    md = render_md(needs)
    # 按最终分组（同 render_md：跨表按功能模块列重组）统计，避免按"表数"误报模块数
    grouped: dict[str, int] = {}
    for n in needs:
        for mod, sub, _ in n["items"]:
            grouped.setdefault(mod or n["module"], 0)
            grouped[mod or n["module"]] += 1
    total = sum(grouped.values())
    print(f"✅ 抽取 {len(grouped)} 个需求模块、{total} 个子功能（源：{len(sources)} 份）。")
    for mod, cnt in grouped.items():
        print(f"   • {mod}：{cnt} 子功能")
    if args.print_only:
        print("\n" + md)
    else:
        out = DATA_ROOT / "config" / "需求清单.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        # 结构化单一真源（md 只是视图）：功能项/功能子项供覆盖闸与终审直接消费，免手工双写。
        jout = DATA_ROOT / "config" / "需求清单.json"
        jout.write_text(json.dumps(structured(needs), ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n📄 已写 {out.relative_to(DATA_ROOT)} + {jout.name}（规划者据此建大纲；覆盖闸/终审直接读 json）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
