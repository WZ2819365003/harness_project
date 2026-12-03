#!/usr/bin/env python3
"""现有技术底稿：为第 3 章「背景技术」备料。

这一轮检索面向**「现有技术有什么毛病」**——产出的是缺陷条目，是第 3 章的原料。
与前置审查阶段面向「本发明能不能授权」的检索（build_search_queries.py）是两个
目的、两份产物，不要合并。

🔥 底稿是内部工作材料，**不进正文**：实例的背景技术直接叙述缺陷，不引专利号、
不列参考文献，照此办理。

用法：
  python3 lib/scripts/retrieve_prior_art.py --init    # 生成底稿骨架
  python3 lib/scripts/retrieve_prior_art.py --check   # 校验底稿完备性
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import load_config  # noqa: E402

HEADER = """# 现有技术底稿（内部工作底稿，不进正文）

> 用途：为第 3 章背景技术备料。每条 = 技术要点 + **缺陷** + 来源。
> 🔥 底稿不进正文——正文照实例的写法直接叙述缺陷，不引专利号、不列参考文献。
> 缺陷条目数应 ≥ 支柱数（实例是 4 条缺陷对 3 个支柱）。

"""

ENTRY_TPL = """## {did} <一句话概括这类现有技术>
- 技术要点：<现有技术怎么做的>
- 缺陷：{desc}
- 来源：{src}

"""

_FIELDS = ("技术要点", "缺陷", "来源")


def parse_prior_art(md: str) -> list[dict]:
    """解析底稿 Markdown → [{"id","标题","技术要点","缺陷","来源"}]"""
    items: list[dict] = []
    cur: dict | None = None
    for line in md.splitlines():
        m = re.match(r"^##\s+(D\d+)\s*(.*)$", line.strip())
        if m:
            cur = {"id": m.group(1), "标题": m.group(2).strip()}
            for f in _FIELDS:
                cur[f] = ""
            items.append(cur)
            continue
        if cur is None:
            continue
        m = re.match(r"^-\s*(技术要点|缺陷|来源)\s*[:：]\s*(.*)$", line.strip())
        if m:
            cur[m.group(1)] = m.group(2).strip()
    return items


def check(cfg: dict, items: list[dict]) -> list[str]:
    errs: list[str] = []
    n_pillars = len(cfg.get("支柱") or [])
    if len(items) < n_pillars:
        errs.append(
            f"缺陷条目数 {len(items)} 少于支柱数 {n_pillars}——每个支柱至少要有一条对应缺陷"
        )
    for it in items:
        did = it.get("id", "?")
        # 「技术要点」必须校验：骨架由 config 预填了缺陷与来源，只有技术要点是
        # 真正需要去检索才能填的字段。不查它，未填的骨架会直接放行。
        for f in ("技术要点", "缺陷", "来源"):
            v = (it.get(f) or "").strip()
            if not v or v.startswith("<"):
                errs.append(f"{did} 的「{f}」为空或仍是占位符")
    cfg_ids = {d.get("id") for d in (cfg.get("现有技术缺陷") or [])}
    md_ids = {it["id"] for it in items}
    for missing in sorted(cfg_ids - md_ids):
        errs.append(f"config 声明了缺陷 {missing}，底稿里没有对应条目")
    return errs


def init_report(cfg: dict) -> str:
    body = []
    for d in cfg.get("现有技术缺陷") or []:
        body.append(
            ENTRY_TPL.format(
                did=d.get("id", "D?"),
                desc=d.get("描述", "<现有技术的问题>"),
                src=d.get("来源", "<检索 / 自有资料>"),
            )
        )
    return HEADER + "".join(body)


def _path() -> Path:
    return load_config.CONFIG_DIR / "现有技术.md"


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="现有技术底稿")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--init", action="store_true", help="生成底稿骨架")
    g.add_argument("--check", action="store_true", help="校验底稿完备性")
    a = ap.parse_args(argv)

    cfg = load_config.load_project_config()
    p = _path()

    if a.init:
        if p.exists():
            print(f"⚠️  底稿已存在，未覆盖: {p}")
            return 0
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(init_report(cfg), encoding="utf-8")
        print(f"✅ 已生成底稿骨架: {p}")
        print("   下一步：用 WebSearch/WebFetch 逐条检索并填实（技术要点/缺陷/来源）")
        return 0

    if not p.exists():
        print(f"❌ 底稿不存在: {p}（先跑 --init）")
        return 1
    errs = check(cfg, parse_prior_art(p.read_text(encoding="utf-8")))
    if errs:
        print(f"❌ 现有技术底稿未通过（{len(errs)} 项）：")
        for e in errs:
            print(f"  - {e}")
        return 1
    print("✅ 现有技术底稿完备")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
