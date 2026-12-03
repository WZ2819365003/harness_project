#!/usr/bin/env python3
"""★ 支柱贯通闸：缺陷 → 目的 → 方案 → 实施例 → 效果 五处必须对得上。

这是本框架最核心的一道闸，也是「三个大点 × 2-3 小点 + 实例」这条结构规律的
机器化落地。实例文档的真实形态是：4 条缺陷 → 3 条目标 → 5.1/5.2/5.3 →
6.1/6.2/6.3 → 一是/二是/三是，五处一一对得上；任一处缺位或串位，代理师读起来
就会发现"这个支柱怎么突然没了"。

判据（全部 ERROR）：
  1. 孤点——某支柱在 4/5/6/7 任一章无落点；某缺陷在第 3 章无落点。
     **落点 = 锚出现在标题行或列表条目上**；锚散落在正文句子里不算落点
     （否则章节被删光、只在正文留一句「如 [P1] 所述」也能过闸）
  2. 未知锚——大纲里的锚不在 config 里（拼错或漏改）
  3. 串位——同序号的 5.n 与 6.n 讲的不是同一个支柱（按每节的**首个**锚判定，
     所以 6.1 挂 [P1][P3] 这种"一节支撑多个支柱"仍算对得上 5.1）
  4. 子点——config 的子点集合与大纲第 5 章的子点锚集合不相等
  5. 多对多合法——一节同时挂多个支柱锚不报错（实例里缺陷与支柱本就是多对多）

不校验支柱个数：个数不是质量判据，贯通关系才是。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import load_config  # noqa: E402
import outline as outline_mod  # noqa: E402

PILLAR_CHAPTERS = (4, 5, 6, 7)
DEFECT_CHAPTER = 3


def _primary_anchors(o: dict, ch: int, pillar_ids: list[str]) -> dict[str, str]:
    """章内每节的主锚：`{节号后缀: 支柱ID}`，取该节标题上首个支柱锚。"""
    out: dict[str, str] = {}
    for num, _title, anchors in o["节"].get(ch, []):
        suffix = num.split(".", 1)[1]
        for a in anchors:
            base = a.split("-")[0]
            if base in pillar_ids:
                out[suffix] = base
                break
    return out


def check(cfg: dict, o: dict) -> list[str]:
    errs: list[str] = []
    pillar_ids = [p["id"] for p in (cfg.get("支柱") or [])]
    defect_ids = [d["id"] for d in (cfg.get("现有技术缺陷") or [])]
    known = set(pillar_ids) | set(defect_ids)

    # 2. 未知锚
    for a in sorted(o["锚"]):
        if a not in known:
            errs.append(f"大纲里的锚 {a} 不在 config 中（拼错了，或 config 漏改）")

    # 1. 孤点：支柱
    for pid in pillar_ids:
        rec = o["锚"].get(pid)
        if rec is None:
            errs.append(f"支柱 {pid} 在大纲里完全无落点")
            continue
        for ch in PILLAR_CHAPTERS:
            if ch not in rec["落点章"]:
                where = "（锚只出现在正文里，不算落点）" if ch in rec["章"] else ""
                errs.append(
                    f"支柱 {pid} 在第 {ch} 章（{outline_mod.CHAPTER_NAMES[ch]}）未落点{where}"
                )

    # 1. 孤点：缺陷
    for did in defect_ids:
        rec = o["锚"].get(did)
        if rec is None or DEFECT_CHAPTER not in rec["落点章"]:
            where = "（锚只出现在正文里，不算落点）" if rec and DEFECT_CHAPTER in rec["章"] else ""
            errs.append(f"缺陷 {did} 在第 {DEFECT_CHAPTER} 章（背景技术）未落点{where}")

    # 3. 串位：按节序号配对比较各节的主锚（首个支柱锚）
    primary5 = _primary_anchors(o, 5, pillar_ids)
    primary6 = _primary_anchors(o, 6, pillar_ids)
    for suffix in sorted(set(primary5) & set(primary6)):
        if primary5[suffix] != primary6[suffix]:
            errs.append(
                f"第 5/6 章支柱串位：5.{suffix} 讲 {primary5[suffix]}，"
                f"而 6.{suffix} 讲 {primary6[suffix]}——实施例必须与技术方案同序"
            )

    # 4. 子点
    cfg_subs = set(load_config.subpoint_ids(cfg))
    md_subs: set[str] = set()
    for pid in pillar_ids:
        rec = o["锚"].get(pid)
        if rec:
            md_subs |= rec["子点"]
    for missing in sorted(cfg_subs - md_subs):
        errs.append(f"config 声明了子点 {missing}，大纲第 5 章没有对应的 #### 小点")
    for extra in sorted(md_subs - cfg_subs):
        errs.append(f"大纲里的子点 {extra} 不在 config 中")

    return errs


def main(argv: list[str]) -> int:
    path = Path(argv[0]) if argv else None
    cfg = load_config.load_project_config()
    if path is None:
        path = outline_mod.find_outline(load_config.DATA_ROOT)
    if path is None or not Path(path).exists():
        print("❌ 找不到大纲（草稿/00_大纲.md）")
        return 1

    errs = check(cfg, outline_mod.parse_file(path))
    if errs:
        print(f"❌ 支柱贯通闸未通过（{len(errs)} 项）：")
        for e in errs:
            print(f"  - {e}")
        print("\n改法：回大纲补落点或改锚标记，不要靠正文里「写到了」糊过去。")
        return 1
    n = len(cfg.get("支柱") or [])
    print(f"✅ 支柱贯通闸通过：{n} 个支柱在 4/5/6/7 四章均有落点，5↔6 同序，子点齐全")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
