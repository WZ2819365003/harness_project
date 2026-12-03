#!/usr/bin/env python3
"""按单元取对应段（①的检索动作）：读当前项目映射表，给定单元名，解析其锁定的成品 md，
直接吐出对应段全文——写某单元前一条命令拿到"成品颗粒度标尺"，注入上下文/子代理备料。

不是模糊检索：定位靠映射表里人工锁定的成品 md（确定、可审），本脚本只负责把那一行
锁定的 md（含 0191~0196 区间、逗号/顿号列表、带标注的混乱写法）解析成真实文件并打印。

序号解析稳健：切片器把文件命名为 NNNN_<标题>.md，故按"成品目录 + 4位序号 glob"取文件，
不依赖映射表里把文件名写全/写对。

用法：
  python3 lib/scripts/fetch_reference.py --list                 # 列映射表所有单元
  python3 lib/scripts/fetch_reference.py 风险                   # 取含"风险"的单元锁定的成品段全文
  python3 lib/scripts/fetch_reference.py 实施工作方案 --paths   # 只列解析出的 md 路径（不打全文）
"""
from __future__ import annotations
import argparse
import re
import sys
from pathlib import Path

HARNESS_ROOT = Path(__file__).resolve().parent.parent   # 历史上指 lib/（命名沿用）
REPO_ROOT = Path(__file__).resolve().parents[2]          # 仓库根：.current_project / 参考语料 / assets 都在这
CORPUS = REPO_ROOT / "参考语料"
DIR_RE = re.compile(r"参考语料/([^/\s、,，|）)]+)/")
RANGE_RE = re.compile(r"(\d{4})\s*[~～\-—]\s*(\d{4})")
SEQ_RE = re.compile(r"\d{4}")
CHARS_RE = re.compile(r"字数:(\d+)")
THIN_FLOOR = 200        # 任何单元：低于此为过小（子功能锁 1 段 ~350 字属正常，不报）
PLAN_FLOOR = 1200       # 方案块：多节方案锁到的标尺应更厚，低于此 → 疑锁错/漏锁
# 方案块关键词：这些是"多节方案"，成品里通常有专门方案章，锁 1 段几百字必是锁错
PLAN_KW = ("培训", "应急", "实施", "质量", "风险", "运维", "验收", "测试", "服务保障", "售后")


def seg_chars(p: Path) -> int:
    """从 md 头注 `字数:N` 取该段中文字数。"""
    try:
        m = CHARS_RE.search(p.read_text(encoding="utf-8")[:120])
        return int(m.group(1)) if m else 0
    except Exception:
        return 0


def thin_warn(total: int, n: int, unit: str = "", take: str = "") -> str:
    """标尺体检：锁定段太薄就回一条提示（治'弱锁静默传导'）。
    子功能锁 1 段~350 字属正常、不报；方案块锁到 1 段/几百字才是锁错。"""
    if n == 0:
        return "  ⚠ 标尺为空：该单元没锁到任何成品段，必锁错/漏锁——先到 _索引.md 找对应段补进映射表。"
    is_plan = any(k in (unit + take) for k in PLAN_KW)
    if is_plan and total < PLAN_FLOOR:
        return (f"  ⚠ 方案块标尺偏薄：锁定 {n} 段/{total} 字（方案块应≥{PLAN_FLOOR} 字）。"
                "培训/应急/实施/质量等是多节方案，成品里通常有专门方案章（一整套小节）——"
                "别只锁到实施阶段里一句提及。到 _索引.md 找该方案的整章小节补全锁定。")
    if total < THIN_FLOOR:
        return f"  ⚠ 标尺偏薄：锁定段共 {total} 字（<{THIN_FLOOR}），确认是否漏锁。"
    return ""


def data_root() -> Path:
    cp = REPO_ROOT / ".current_project"
    try:
        if cp.exists():
            rel = cp.read_text(encoding="utf-8").strip()
            if rel and (REPO_ROOT / rel).exists():
                return (REPO_ROOT / rel).resolve()
    except Exception:
        pass
    return REPO_ROOT


def map_path() -> Path:
    droot = data_root()
    cfg = droot / "config" / "项目配置.json"
    rel = "config/映射表.md"
    try:
        import json
        rel = json.loads(cfg.read_text(encoding="utf-8")).get("映射表", rel)
    except Exception:
        pass
    return droot / rel


def parse_rows(md_text: str) -> list[dict]:
    """从映射表 markdown 表格里抽出 (单元, 锁定参考md cell, 取什么) 行。"""
    rows = []
    for line in md_text.splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2:
            continue
        unit = cells[0]
        if not unit or unit.startswith("-") or unit in ("成都单元", "单元") or "锁定参考" in cells[1]:
            continue  # 跳过表头/分隔行
        rows.append({"unit": unit, "lock": cells[1], "take": cells[2] if len(cells) > 2 else ""})
    return rows


def resolve_mds(lock_cell: str) -> list[Path]:
    """把映射表'锁定参考md'单元格解析成真实 md 路径列表。
    每个 4 位序号归属其在文本中最近的前一个 参考语料/<目录>/。区间 NNNN~MMMM 展开。"""
    # 找每个目录出现的位置
    dir_marks = [(m.start(), m.group(1)) for m in DIR_RE.finditer(lock_cell)]
    if not dir_marks:
        return []

    def dir_for(pos: int) -> str:
        cur = dir_marks[0][1]
        for start, name in dir_marks:
            if start <= pos:
                cur = name
            else:
                break
        return cur

    wanted: list[tuple[str, int]] = []  # (目录, 序号)
    consumed: set[tuple[int, int]] = set()
    for m in RANGE_RE.finditer(lock_cell):
        consumed.add((m.start(1), m.end(1)))
        consumed.add((m.start(2), m.end(2)))
        d = dir_for(m.start())
        for n in range(int(m.group(1)), int(m.group(2)) + 1):
            wanted.append((d, n))
    for m in SEQ_RE.finditer(lock_cell):
        if any(s <= m.start() < e for s, e in consumed):
            continue
        wanted.append((dir_for(m.start()), int(m.group())))

    out: list[Path] = []
    seen: set[Path] = set()
    for d, n in wanted:
        for f in sorted((CORPUS / d).glob(f"{n:04d}_*.md")):
            if f not in seen:
                seen.add(f)
                out.append(f)
    return out


# 注意：本文件的 HARNESS_ROOT 历史上指 lib/（命名沿用，别改动）；语料清单与 参考语料/ 在仓库根，取 REPO_ROOT。
CORPUS_LIST = REPO_ROOT / "assets" / "参考语料清单.md"


def corpus_note(md: Path) -> str:
    """语料质量标注（R4 治语料污染）：按 assets/参考语料清单.md（单一真源）的行，若该 md 所在语料
    被标为 备选/旁参/偏浅/违doctrine，取段时随段打 ⚠——别让写作者把浅稿当颗粒度标尺、把违规配图法学走。"""
    try:
        rel = md.resolve().relative_to((REPO_ROOT / "参考语料").resolve())
    except ValueError:
        return ""
    corpus = rel.parts[0] if rel.parts else ""
    if not corpus or not CORPUS_LIST.exists():
        return ""
    for line in CORPUS_LIST.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|") or f"参考语料/{corpus}/" not in line:
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 6:
            continue
        quality, use = cells[4], cells[5]
        flags = []
        if "备选" in use or "旁参" in use:
            flags.append(f"该语料定位「{use}」")
        if any(k in quality for k in ("偏浅", "待复核")):
            flags.append(f"深度「{quality}」")
        if "⚠" in use or "违doctrine" in use or "违doctrine" in quality:
            flags.append("含违 doctrine 做法（如配图法）——只借层级/写法，不借其配图")
        if flags:
            return "  ⚠ 语料标注：" + "；".join(flags) + "。深度对标以首选语料为准（见 assets/参考语料清单.md）。"
        return ""
    return ""


def main() -> int:
    ap = argparse.ArgumentParser(description="按映射表单元取锁定的成品对应段（注入载体）")
    ap.add_argument("unit", nargs="?", help="单元名（子串匹配映射表'单元'列）")
    ap.add_argument("--list", action="store_true", help="列出映射表所有单元")
    ap.add_argument("--paths", action="store_true", help="只打印解析出的 md 路径，不打全文")
    args = ap.parse_args()

    mp = map_path()
    if not mp.exists():
        print(f"❌ 映射表不存在：{mp}（先建 config/映射表.md 并锁定成品 md）", file=sys.stderr)
        return 1
    rows = parse_rows(mp.read_text(encoding="utf-8"))

    if args.list or not args.unit:
        print(f"映射表：{mp.relative_to(REPO_ROOT)}（{len(rows)} 个单元）\n")
        for r in rows:
            mds = resolve_mds(r["lock"])
            total = sum(seg_chars(f) for f in mds)
            mark = " ⚠薄" if thin_warn(total, len(mds), r["unit"], r.get("take", "")) else ""
            print(f"  • {r['unit']}  →  {len(mds)} 段/{total} 字{mark}"
                  + (f"｜取：{r['take']}" if r['take'] else ""))
        if not args.unit:
            print("\n用法：fetch_reference.py <单元名>  取该单元锁定的成品段全文")
        return 0

    hits = [r for r in rows if args.unit in r["unit"]]
    if not hits:
        print(f"⚠ 映射表里没有含「{args.unit}」的单元。--list 看全部。", file=sys.stderr)
        return 1

    for r in hits:
        mds = resolve_mds(r["lock"])
        total = sum(seg_chars(f) for f in mds)
        print(f"# 单元：{r['unit']}")
        if r["take"]:
            print(f"# 取什么：{r['take']}")
        print(f"# 锁定成品段：{len(mds)} 个 / 共 {total} 字")
        w = thin_warn(total, len(mds), r["unit"], r.get("take", ""))
        if w:
            print(w)
        print()
        if not mds:
            print(f"  ⚠ 该行锁的 md 没解析到文件（检查映射表写法或先跑 slice_reference_to_md.py）：{r['lock']}\n")
            continue
        for f in mds:
            if args.paths:
                print(f"  {f.relative_to(REPO_ROOT)}")
            else:
                print(f"\n========== {f.relative_to(REPO_ROOT)} ==========")
                note = corpus_note(f)
                if note:
                    print(note)
                print(f.read_text(encoding="utf-8").rstrip())
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
