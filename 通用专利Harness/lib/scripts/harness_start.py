#!/usr/bin/env python3
"""建项目：落 topic、收资料、铺目录、写项目配置骨架。

一个交底书项目独占 `projects/<时间戳>_<项目名>/`，内部分五个目录：
  inputs/   招标外的自有技术资料原件（可为空——无素材时实施例走"老套路"路径）
  config/   项目配置、现有技术底稿、检索式、授权前景分析
  草稿/     撰写中的 Markdown（00_大纲.md 与 01..07 分章）
  输出/     渲染出的 docx
  素材库/   本项目图片资产（真实截图与 AI 生图）

用法：
  python3 lib/scripts/harness_start.py --new 空调VPP调节 --topic "一种全链路协同感知的空调虚拟电厂调节方法" --from ~/Downloads/资料
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import HARNESS_ROOT  # noqa: E402

SUBDIRS = ("inputs", "config", "草稿", "输出", "素材库")


def _template() -> dict:
    tpl = HARNESS_ROOT / "assets" / "templates" / "项目配置.template.json"
    if not tpl.exists():
        raise FileNotFoundError(f"配置模板不存在: {tpl}")
    return json.loads(tpl.read_text(encoding="utf-8"))


def create_project(name: str, topic: str, src: Path | str | None = None,
                   switch: bool = True) -> Path:
    """建项目目录并写入配置骨架，返回项目根路径。"""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    proj = HARNESS_ROOT / "projects" / f"{stamp}_{name}"
    for sub in SUBDIRS:
        (proj / sub).mkdir(parents=True, exist_ok=True)

    cfg = _template()
    cfg["发明名称"] = topic
    (proj / "config" / "项目配置.json").write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    if src:
        src = Path(src).expanduser()
        if src.is_dir():
            shutil.copytree(src, proj / "inputs", dirs_exist_ok=True)
        elif src.is_file():
            shutil.copy2(src, proj / "inputs" / src.name)

    rel = proj.relative_to(HARNESS_ROOT).as_posix()
    if switch:
        # `.current_project` 是全局唯一的可变指针。同一棵树上有第二个会话
        # （另一个 agent、另一个终端）在跑别的项目时，建项目顺手切指针会把
        # 对方的流水线掐断——实测发生过：渲染出件落进了别人的 输出/。
        # 并行场景请用 --no-switch 建项目，再用 PATENT_PROJECT 环境变量钉住。
        (HARNESS_ROOT / ".current_project").write_text(rel + "\n", encoding="utf-8")
    return proj


# ---------- 同题目既有项目 ----------
# 实测踩过：同一个题目隔了几小时再次「端到端写一篇」，上一轮已经写完七章、只差拼装，
# 而 .current_project 指着别的项目——若照流程直接 --new，会多出一个空壳，几万字成稿被晾在一边。
# 建项目前先比对项目名与发明名称，撞上了就停下来让人选：接着做，还是确认另起。
def _bigrams(t: str) -> set[str]:
    import re
    t = re.sub(r"[\s一种基于的与及和方法系统装置]", "", t or "")
    return {t[i:i + 2] for i in range(len(t) - 1)}


def _progress(proj: Path) -> str:
    drafts = list((proj / "草稿").glob("0[1-9]_*.md"))
    if list((proj / "输出").glob("*_交底书.docx")):
        return "已出件"
    if drafts:
        return f"已写 {len(drafts)} 章、未出件"
    if (proj / "草稿" / "00_大纲.md").exists():
        return "有大纲"
    return "仅配置"


def similar_projects(name: str, topic: str, threshold: float = 0.45) -> list[tuple[float, Path, str]]:
    want_n, want_t = _bigrams(name), _bigrams(topic)
    out = []
    for d in sorted((HARNESS_ROOT / "projects").glob("*")):
        cfg_f = d / "config" / "项目配置.json"
        if not cfg_f.exists():
            continue
        try:
            title = json.loads(cfg_f.read_text(encoding="utf-8")).get("发明名称", "")
        except Exception:
            title = ""
        best = 0.0
        # 先比精确相等：极短的名字清洗后不足两个字、bigram 集为空，完全同名反而比不出来
        if name.strip() == d.name.split("_", 2)[-1] or (topic.strip() and topic.strip() == title.strip()):
            best = 1.0
        for a, b in ((want_n, _bigrams(d.name.split("_", 2)[-1])), (want_t, _bigrams(title)),
                     (want_n, _bigrams(title))):
            if a and b:
                best = max(best, len(a & b) / min(len(a), len(b)))
        if best >= threshold:
            out.append((best, d, title))
    return sorted(out, key=lambda x: -x[0])


def switch_project(key: str) -> int:
    hits = [d for d in sorted((HARNESS_ROOT / "projects").glob("*"))
            if key in d.name and (d / "config" / "项目配置.json").exists()]
    if len(hits) != 1:
        print(f"❌ 「{key}」匹配到 {len(hits)} 个项目" + ("：" + "、".join(h.name for h in hits) if hits else ""))
        return 1
    rel = hits[0].relative_to(HARNESS_ROOT).as_posix()
    (HARNESS_ROOT / ".current_project").write_text(rel + "\n", encoding="utf-8")
    print(f"✅ 活动项目 → {rel}（{_progress(hits[0])}）")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="建交底书项目")
    ap.add_argument("--new", metavar="项目名")
    ap.add_argument("--topic", metavar="一句话技术点")
    ap.add_argument("--switch", metavar="项目名片段", help="把活动项目切到既有项目（接着做）")
    ap.add_argument("--force-new", action="store_true",
                    help="已有同题目项目时仍然另起一个（默认会停下来让你选）")
    ap.add_argument("--from", dest="src", default=None, metavar="资料目录")
    ap.add_argument("--no-switch", action="store_true",
                    help="不改 .current_project（同一棵树上有别的会话在跑时必须加）")
    a = ap.parse_args(argv)
    if a.switch:
        return switch_project(a.switch)
    if not (a.new and a.topic):
        ap.error("--new 与 --topic 必须同时给（或用 --switch 切到既有项目）")

    sim = similar_projects(a.new, a.topic)
    if sim and not a.force_new:
        print(f"⚠️  已有 {len(sim)} 个同题目或近似题目的项目，未新建：")
        for score, d, title in sim[:5]:
            print(f"   · {d.name}（{_progress(d)}，相似度 {score:.0%}）{title[:40]}")
        print(f"   接着做：python3 lib/scripts/harness_start.py --switch {sim[0][1].name.split('_', 2)[-1]}")
        print("   确认另起：原命令加 --force-new")
        return 2

    proj = create_project(a.new, a.topic, a.src, switch=not a.no_switch)
    n = sum(1 for _ in (proj / "inputs").rglob("*") if _.is_file())
    print(f"✅ 已建项目: {proj.relative_to(HARNESS_ROOT)}")
    if a.no_switch:
        print(f"   未切换 .current_project；后续命令请带 "
              f"PATENT_PROJECT={proj.relative_to(HARNESS_ROOT)}")
    print(f"   资料 {n} 份 → inputs/")
    print(f"   配置骨架 → config/项目配置.json（下一步：填支柱与现有技术缺陷）")
    if n:
        print("   下一步跑: python3 lib/scripts/preprocess.py")
    else:
        print("   无资料：实施例将走『无素材』路径（照实例套路写场景化叙事）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
