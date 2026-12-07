#!/usr/bin/env python3
"""对标同类型标书成品 —— 对比评审脚本（评标专家把关 SOP 的量化部分）
用法: python3 lib/scripts/compare_with_reference.py 28
对比我方草稿 vs 同类型标书成品对应章节的"对比要素 + 内容详实度"，输出量化差距 + 参考章节标题清单。
有参考范式时额外读取 config/映射表.md，核对映射要素覆盖与小节标题缺失。
只读，不改文件。"""
import sys, re, json
from pathlib import Path

import sys as _s; _s.path.insert(0, str(Path(__file__).resolve().parent)); from _paths import DATA_ROOT as ROOT, HARNESS_ROOT  # 活动项目根；框架资源用 HARNESS_ROOT
sys.path.insert(0, str(Path(__file__).parent))
from load_config import load_merged
CFG = load_merged()
DRAFT = ROOT / CFG.get("草稿目录", "草稿")
MAP_PATH = ROOT / CFG.get("映射表", "config/映射表.md")

def _resolve_ref_dir():
    configured = CFG.get("参考成品目录", "参考标书")
    raw = Path(configured)
    if raw.is_absolute():
        candidates = [raw]
    else:
        candidates = [ROOT / raw, HARNESS_ROOT / raw]
    for d in candidates:
        if d.exists():
            return d
    cands = sorted(ROOT.glob(CFG.get("参考成品目录匹配", "参考标书*")))
    if not cands:
        cands = sorted(HARNESS_ROOT.glob(CFG.get("参考成品目录匹配", "参考标书*")))
    d = candidates[0]
    return cands[0] if cands else d
REF_DIR = _resolve_ref_dir()

try:
    from docx import Document
except ImportError:
    print("需要 python-docx：pip install python-docx"); sys.exit(0)

# 章节 → 我方草稿 + 参考成品（来自配置）；小节级"参考哪一段"见 config/映射表.md
MAP = {prefix: {"draft": c["draft"], "refs": c.get("参考成品", []),
                "chinese": c.get("中文编号", ""), "title": c["标题"],
                "note": f"{c['标题']}对标（详实度达成比下限 {int(c.get('对标达成比下限',0)*100)}%，小节级参考见 映射表.md）"}
       for prefix, c in CFG.get("章节", {}).items()}
FUNC_RE = re.compile(r'^\s*(#{2,4}\s*)?\*{0,2}(（[0-9一二三四五六七八九十]+）|\([0-9]+\)|[0-9]+[）\.]、?)')
HEAD_RE = re.compile(r'^\s*([一二三四五六七八九十]+、|（[一二三四五六七八九十]+）|\d+\.\d+|\d+、)')
SECTION_RE = re.compile(r'^##\s*(?:（([一二三四五六七八九十]+)）|([一二三四五六七八九十]+)章)\s*(.*)$')
SPLIT_ELEM = re.compile(r'[、，；→/+\|]+')
MIN_TOKEN_LEN = 3  # 要素 token 最少汉字数，过滤过短碎片

def cjk(s):
    return len(re.findall(r'[一-鿿]', s))

def resolve_reference_paths(refs, ref_dir):
    """解析配置中的参考成品。

    refs 可以是具体文件名，也可能是"examples/xxx 某章节说明"这类人工备注。
    当逐项解析不到实际文件时，回退扫描参考目录下所有 docx，避免范式A对标静默失效。
    """
    paths = []
    for ref in refs or []:
        raw = Path(ref)
        if raw.is_absolute():
            candidates = [raw]
        else:
            candidates = [ref_dir / raw, ROOT / raw, HARNESS_ROOT / raw]
        for p in candidates:
            if p.exists() and p.is_file() and p.suffix.lower() == ".docx":
                paths.append(p)
                break
    if not paths and ref_dir.exists():
        paths = sorted(ref_dir.glob("*.docx"))
    return paths

def scan_ref(path):
    d = Document(str(path))
    paras = [p.text.strip() for p in d.paragraphs if p.text.strip()]
    chars = sum(cjk(t) for t in paras)
    funcs = sum(1 for t in paras if FUNC_RE.match(t))
    heads = [t for t in paras if (HEAD_RE.match(t) and len(t) < 40)]
    h2 = sum(1 for t in paras if re.match(r'^\d+\.\d+\s', t) and not re.match(r'^\d+\.\d+\.\d+', t))
    h3 = sum(1 for t in paras if re.match(r'^\d+\.\d+\.\d+\s', t))
    return {"chars": chars, "paras": len(paras), "tables": len(d.tables),
            "imgs": len(d.inline_shapes), "funcs": funcs, "heads": heads,
            "h2": h2, "h3": h3}

def scan_draft(path):
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    chars = imgs = tables = funcs = h1 = h2 = h3 = h4 = 0
    heads = []
    for ln in lines:
        s = ln.strip()
        if not s: continue
        if "[IMAGE:" in s: imgs += 1; continue
        if s.startswith("[TABLE:"): tables += 1
        if re.match(r'^\|[-:| ]+\|?\s*$', s): continue
        if s.startswith("|"): continue
        if s.startswith("# "): h1 += 1; heads.append(s[2:]); continue
        if s.startswith("## "): h2 += 1; heads.append("  " + s[3:]); continue
        if s.startswith("### "): h3 += 1; heads.append("    " + s[4:]); continue
        if s.startswith("#### "):
            h4 += 1; heads.append("      " + s[5:])
        if FUNC_RE.match(s): funcs += 1
        chars += cjk(s)
    return {"chars": chars, "imgs": imgs, "tables": tables, "funcs": funcs,
            "h1": h1, "h2": h2, "h3": h3, "h4": h4, "heads": heads,
            "text": "\n".join(ln for ln in lines)}

def _clean_token(t):
    t = re.sub(r'\*+', '', t)
    t = re.sub(r'[（(][^）)]*[）)]', '', t)  # 去掉括号说明，保留核心词
    t = re.sub(r'[≥≤<>％%0-9]', '', t)
    return t.strip()

def extract_element_tokens(element_text):
    """从映射表「要写出的要素」列拆出可核对的关键词。"""
    if not element_text or element_text.strip() in ("—", "-", "…", "..."):
        return []
    raw = SPLIT_ELEM.split(element_text)
    tokens = []
    seen = set()
    for part in raw:
        t = _clean_token(part)
        if cjk(t) < MIN_TOKEN_LEN:
            continue
        if t in seen:
            continue
        seen.add(t)
        tokens.append(t)
    return tokens[:12]  # 每行最多核对 12 个 token，避免噪声

def parse_mapping_rows(chinese_num, chapter_title):
    """从 config/映射表.md 解析当前章的映射行。"""
    if not MAP_PATH.exists():
        return []
    text = MAP_PATH.read_text(encoding="utf-8")
    section = None
    for line in text.splitlines():
        m = SECTION_RE.match(line.strip())
        if m:
            num = m.group(1) or m.group(2)
            title = m.group(3).strip()
            if num == chinese_num or (chapter_title and chapter_title in title):
                section = []
                continue
        if section is not None:
            if line.startswith("## "):
                break
            if line.startswith("|") and not re.match(r'^\|[\s\-:|]+\|', line):
                cols = [c.strip() for c in line.strip().strip("|").split("|")]
                if len(cols) >= 4 and not cols[0].startswith("大纲节") and cols[0] != "----":
                    section.append({
                        "outline": cols[0],
                        "elements": cols[-1] if cols[-1] not in ("要素", "要写出的要素") else cols[3],
                    })
    return section or []

def check_mapping_coverage(draft_info, mapping_rows):
    """核对映射表要素与小节标题在草稿中的覆盖情况。"""
    text = draft_info["text"]
    head_text = "\n".join(draft_info["heads"])
    section_miss, elem_miss, section_ok, elem_ok = [], [], [], []

    for row in mapping_rows:
        outline = row["outline"]
        # 大纲节：取 "3.1 项目理解" 中标题部分，或整段关键片段
        outline_key = re.sub(r'^\d+(\.\d+)*\s*', '', outline).split("·")[0].strip()
        outline_key = outline_key.split("：")[0].strip()
        if outline_key and outline_key not in text and outline_key not in head_text:
            # 放宽：取前 4 字核对
            short = outline_key[:4] if len(outline_key) >= 4 else outline_key
            if short and short not in text:
                section_miss.append(outline)
            else:
                section_ok.append(outline)
        else:
            section_ok.append(outline)

        for tok in extract_element_tokens(row["elements"]):
            # token 命中：全文或标题树中出现，或出现 token 前 4 字
            hit = tok in text or tok in head_text
            if not hit and len(tok) >= 4:
                hit = tok[:4] in text
            if hit:
                elem_ok.append(tok)
            else:
                elem_miss.append(f"{outline} → {tok}")

    return {
        "section_miss": section_miss,
        "elem_miss": elem_miss,
        "section_ok": len(section_ok),
        "elem_ok": len(elem_ok),
        "elem_total": len(elem_ok) + len(elem_miss),
    }

def main():
    if len(sys.argv) < 2 or sys.argv[1] not in MAP:
        print(f"用法: python3 lib/scripts/compare_with_reference.py <{'/'.join(MAP)}>"); sys.exit(1)
    n = sys.argv[1]; cfg = MAP[n]
    dpath = DRAFT / cfg["draft"]
    if not dpath.exists():
        print(f"❌ 我方草稿不存在: {dpath}"); sys.exit(1)
    ours = scan_draft(dpath)

    refs = {}
    for p in resolve_reference_paths(cfg["refs"], REF_DIR):
        try:
            refs[p.name] = scan_ref(p)
        except Exception as e:
            print(f"  (读取参考失败 {p}: {e})")
    ref_tot = {"chars": sum(r["chars"] for r in refs.values()),
               "tables": sum(r["tables"] for r in refs.values()),
               "imgs": sum(r["imgs"] for r in refs.values()),
               "funcs": sum(r["funcs"] for r in refs.values()),
               "h2": sum(r["h2"] for r in refs.values()),
               "h3": sum(r["h3"] for r in refs.values())}

    print("=" * 64)
    print(f"对标评审 · 第{n}章 —— {cfg['note']}")
    print("=" * 64)
    print(f"{'指标':<14}{'我方草稿':>12}{'同类成品合计':>14}{'达成比':>10}")
    def row(label, o, r):
        ratio = f"{(o/r*100):.0f}%" if r else "—"
        flag = "  ⚠偏薄" if (r and o < r * 0.7) else ""
        print(f"{label:<14}{o:>12}{r:>14}{ratio:>10}{flag}")
    row("中文字数", ours["chars"], ref_tot["chars"])
    row("功能/要点条目", ours["funcs"], ref_tot["funcs"])
    row("表格数", ours["tables"], ref_tot["tables"])
    row("配图数", ours["imgs"], ref_tot["imgs"])

    print(f"\n标题层级对比:")
    print(f"  我方: H2={ours['h2']} H3={ours['h3']} H4={ours['h4']}（子模块）")
    if ref_tot["h2"] or ref_tot["h3"]:
        print(f"  参考: H2≈{ref_tot['h2']} H3≈{ref_tot['h3']}")
        if ref_tot["h3"] and ours["h3"] < ref_tot["h3"] * 0.5:
            print(f"  ⚠ 子节深度偏少：参考 H3≈{ref_tot['h3']}，我方仅 H3={ours['h3']}，可能未拆到子模块")
        if ref_tot["funcs"] and ours["h4"] + ours["funcs"] < ref_tot["funcs"] * 0.5:
            print(f"  ⚠ 功能拆解偏少：参考要点≈{ref_tot['funcs']}，我方子模块+要点={ours['h4']+ours['funcs']}")

    # 映射表要素覆盖（有参考范式）
    mapping_rows = parse_mapping_rows(cfg["chinese"], cfg["title"])
    if mapping_rows:
        cov = check_mapping_coverage(ours, mapping_rows)
        rate = f"{cov['elem_ok']/cov['elem_total']*100:.0f}%" if cov["elem_total"] else "—"
        print(f"\n—— 映射表要素覆盖（config/映射表.md · {cfg['title']}）——")
        print(f"  大纲节命中 {cov['section_ok']}/{len(mapping_rows)}；要素 token 命中 {cov['elem_ok']}/{cov['elem_total']}（{rate}）")
        if cov["section_miss"]:
            print(f"  ❌ 可能缺失的大纲节（草稿中未找到对应标题/关键词）:")
            for s in cov["section_miss"][:15]:
                print(f"      · {s}")
        if cov["elem_miss"]:
            print(f"  ⚠ 可能缺失的映射要素（成品有、我方草稿未体现）:")
            for e in cov["elem_miss"][:20]:
                print(f"      · {e}")
        if not cov["section_miss"] and cov["elem_total"] and cov["elem_ok"] / cov["elem_total"] >= 0.7:
            print("  ✅ 映射要素覆盖较好，结合人工核对颗粒度是否对齐成品")
    elif MAP_PATH.exists():
        print(f"\n（映射表存在但未找到「（{cfg['chinese']}）{cfg['title']}」对应章节，请检查 config/映射表.md）")
    else:
        print(f"\n（无 config/映射表.md，跳过要素覆盖核对；有参考范式建议理解者产出映射表）")

    print("\n—— 同类成品的章节要素（逐参考列出，核对我方是否有对应要素/是否漏项）——")
    for rf, r in refs.items():
        print(f"\n【{rf}】字数{r['chars']} 表{r['tables']} 图{r['imgs']} 要点{r['funcs']} H2≈{r['h2']} H3≈{r['h3']}")
        for h in r["heads"][:30]:
            print(f"    · {h[:46]}")

    print("\n—— 我方草稿标题树（与上面对比，看要素覆盖与详实度）——")
    for h in ours["heads"]:
        print(f"  {h[:50]}")

    print("\n评审提示：①逐条核对'同类成品有、我方无'的要素是否需补；②任一指标⚠偏薄需结合业务写实补充；"
          "③映射表要素缺失项优先补写；④详实度标杆参考成品'功能→子模块逐条详述'写法。")

if __name__ == "__main__":
    main()
