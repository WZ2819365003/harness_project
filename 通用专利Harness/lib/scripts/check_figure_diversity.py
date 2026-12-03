#!/usr/bin/env python3
"""跨稿配图骨架闸：查"这一份的第 6 章配图与既有各稿是同一个模子"。

**为什么必须是跨稿的**：单份稿内的每一道闸都只看这一份——图有没有引出句、
数值有没有出处、界面图外框是否雷同，全都在一份稿之内判。而"又套了一遍上一份的
图位"这件事，**在任何单份稿里都看不出异常**：它结构完整、编号连续、判据全过。
只有把多份稿摆在一起才看得见。

实测踩过：连续 7 份软件类交底书的第 6 章配图完全同骨架——
「一次XX的全链路示意图 → XX系统四层架构分层示意图 → XX界面图 → XX界面图」，
连措辞都是复制的；11 份稿一路全绿，没有任何一道闸报过。

判据
  figure_skeleton_reused  本稿第 6 章的图名骨架与既有稿重复达门限
  figure_skeleton_denied  本稿用了黑名单里的模板腔骨架（不看历史计数，一经入册永久生效）

骨架的取法：把图名里的专有名词与限定语抹掉，只留下"图型词 + 结构词"。
例如「一次套利决策从候选生成到指令下达的全链路示意图」→「一次…的全链路示意图」，
「储能分层账本与逐时归属结果界面图」→「…界面图」。

用法：
  python3 lib/scripts/check_figure_diversity.py                 # 查当前项目
  python3 lib/scripts/check_figure_diversity.py --all           # 列出全部项目的骨架分布
  python3 lib/scripts/check_figure_diversity.py --max-reuse 2   # 调门限
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import HARNESS_ROOT, DATA_ROOT  # noqa: E402

CAP_RE = re.compile(r"\[(?:IMAGE|IMAGE_ASSET|FIGURE)\s*[:：][^\]]*\|\s*([^\]]+)\]")

# 🔥 只有**版面型**图型词才构成骨架。
#
# 版面型（下表）：图型词本身就规定了版面长什么样——「全链路示意图」必是一条横向流水线、
# 「四层架构分层示意图」必是四条横带、「界面图」必是一个窗口套若干面板。换题材只换框里的
# 字，版面照旧，这才是"套模板"。
#
# 取材型（不入表，故不计数）：图型词只说明**取材与表达方式**，版面完全由内容决定——
# 「实景图」拍的是什么物、从哪个角度拍，由这一节要证明的东西决定，两份稿都有实景图
# 并不意味着它们长得像；「曲线图」「散点图」「时序图」「柱状图」同理，其形态由数据决定。
# 把取材型也计数会得出荒谬结论：20 份稿里 11 份有实景图 → 装置类新稿一律报红，
# 而装置类恰恰**必须**配实景图。闸只该对它真能判断的事说话。
LAYOUT_TYPE_WORDS = [
    "全链路示意图", "四层架构分层示意图", "架构分层示意图", "分层示意图",
    "整体技术路线图", "技术路线图", "总体架构图", "整体构型图",
    "界面图", "流程图",
    "对比示意图", "关系示意图", "构成关系示意图", "分布示意图",
    "结构图", "示意图",
]
# 结构限定语：出现即并入骨架，因为它决定图位而非内容
STRUCT_WORDS = ["一次", "全链路", "四层", "分层", "整体", "总体"]

DEFAULT_MAX_REUSE = 2
DENY_FILE = "assets/presets/配图骨架黑名单.md"


def load_denylist() -> list[str]:
    """持久化的模板腔骨架黑名单。

    **为什么不能只靠历史计数**：只比对既有稿的话，闸是自毁的——把历史稿清理干净，
    计数降到门限以下，照抄旧模板的新稿反而畅通无阻。实测清理 8 份之后，
    三个模板腔骨架的现存计数全部归零，新稿报出 0 项。
    """
    f = HARNESS_ROOT / DENY_FILE
    if not f.exists():
        return []
    out = []
    for line in f.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("- ") and not s.startswith("- ["):
            out.append(s[2:].strip())
    return out


def skeleton(caption: str) -> str:
    """图名 → 版面骨架；不是版面型图型的返回空串（表示"本闸不判"）。

    以前这里对认不出图型词的图名取"末四字"当粗骨架，结果造出「射二部图」「布甘特图」
    这类碎片当骨架用——既判不出复用，又把分布表刷满噪声。认不出就说认不出。
    """
    cap = caption.strip()
    typ = next((w for w in LAYOUT_TYPE_WORDS if cap.endswith(w)), None)
    if typ is None:
        return ""
    struct = [w for w in STRUCT_WORDS if w in cap]
    return ("+".join(struct) + "|" + typ) if struct else typ


def chapter6_captions(proj: Path) -> list[str]:
    f = proj / "草稿" / "06_实施例.md"
    if not f.exists():
        return []
    return CAP_RE.findall(f.read_text(encoding="utf-8"))


def all_projects() -> list[Path]:
    root = HARNESS_ROOT / "projects"
    if not root.exists():
        return []
    return sorted(p for p in root.iterdir() if (p / "草稿").is_dir())


def check(target: Path, max_reuse: int = DEFAULT_MAX_REUSE) -> list[str]:
    """本稿的每个骨架，在**其他**稿里已出现过几次。"""
    others = defaultdict(list)
    for p in all_projects():
        if p.resolve() == target.resolve():
            continue
        for cap in chapter6_captions(p):
            sk = skeleton(cap)
            if sk:
                others[sk].append(p.name)

    errs = []
    mine = chapter6_captions(target)
    if not mine:
        return errs

    deny = load_denylist()
    for cap in mine:
        sk = skeleton(cap)
        if sk and sk in deny:
            errs.append(
                f"配图骨架入册禁用：图「{cap}」的骨架「{sk}」在黑名单中——"
                f"该骨架曾连续多份雷同，已判定为模板腔，不看历史计数一律不得再用。"
                f"回到「这一节要证明什么」重选图型，见 assets/presets/配图骨架黑名单.md")

    for cap in mine:
        sk = skeleton(cap)
        used = others.get(sk, []) if sk else []
        if len(used) >= max_reuse:
            errs.append(
                f"配图骨架复用：图「{cap}」的骨架「{sk}」已在 {len(used)} 份既有稿里"
                f"用过（{'、'.join(used[:4])}{'…' if len(used) > 4 else ''}）——"
                f"第 6 章的图位不该由模板决定。请回到「这一节要证明什么」重选图型："
                f"时序、分布、拓扑、因果、对照、现场形态各有其图，"
                f"表格能替代的就不配图")
    # 本稿内部也不该自我重复
    seen = defaultdict(list)
    for cap in mine:
        sk = skeleton(cap)
        if sk:
            seen[sk].append(cap)
    for sk, caps in seen.items():
        if len(caps) >= 3:
            errs.append(
                f"配图骨架自重复：本稿第 6 章有 {len(caps)} 张图共用骨架「{sk}」"
                f"（{'、'.join(caps)}）——一章之内也不该拿同一种图型充数")
    return errs


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="跨稿配图骨架闸")
    ap.add_argument("--all", action="store_true", help="列出全部项目的骨架分布")
    ap.add_argument("--max-reuse", type=int, default=DEFAULT_MAX_REUSE,
                    help=f"同骨架在其他稿里出现多少份即报（默认 {DEFAULT_MAX_REUSE}）")
    a = ap.parse_args(argv)

    if a.all:
        dist = defaultdict(list)
        skipped = 0
        for p in all_projects():
            for cap in chapter6_captions(p):
                sk = skeleton(cap)
                if sk:
                    dist[sk].append(p.name)
                else:
                    skipped += 1
        print(f"全部项目第 6 章配图骨架分布（共 {len(all_projects())} 个项目，"
              f"另有 {skipped} 张为取材型图型，版面由内容决定，本闸不判）\n")
        for sk, ps in sorted(dist.items(), key=lambda kv: -len(kv[1])):
            flag = "  ⚠️ 过度复用" if len(ps) > DEFAULT_MAX_REUSE else ""
            print(f"  {len(ps):>2} 份 │ {sk}{flag}")
        return 0

    errs = check(DATA_ROOT, a.max_reuse)
    print(f"· 活动项目：{DATA_ROOT.name}")
    if errs:
        print(f"\n❌ 跨稿配图骨架闸未通过（{len(errs)} 项）：")
        for e in errs:
            print(f"  - {e}")
        return 1
    print("✅ 跨稿配图骨架闸通过：第 6 章配图骨架未与既有稿雷同")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
