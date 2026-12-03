#!/usr/bin/env python3
"""前置审查②：授权前景分析表（骨架生成 + 解析）。

脚本负责机械活：按支柱生成待填骨架、把填好的表解析成结构化数据。
**判断活留给执行者**——哪篇是最接近对比文件、区别特征算不算实质区别、
风险判到哪一级，这些要读懂技术才能定，脚本不猜。

风险判级口径（写进 skills/前置审查/references/风险判级口径.md）：
  高 = 区别特征已被单篇对比文件公开
  中 = 区别特征可由两篇对比文件显而易见地组合得到
  低 = 未检索到公开该区别特征的方案
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import load_config  # noqa: E402

FIELDS = ("最接近对比文件", "共同特征", "区别特征", "风险等级", "规避建议")
RESOLVED_FIELD = "已处理"
PLACEHOLDER = "<待填>"
RISK_LEVELS = ("高", "中", "低")

HEADER = """# 授权前景分析

> 前置审查产物：大纲定稿后、动笔前跑。此时支柱与关键区别刚成形、全稿一个字没写，
> 发现某个支柱撞了在先专利，改的是大纲不是几万字正文。
>
> **风险判级口径**：
> - **高** = 区别特征已被单篇对比文件公开 → 阻断撰写，必须先改支柱
> - **中** = 区别特征可由两篇对比文件显而易见地组合得到 → 放行，但要在正文强化协同关系论述
> - **低** = 未检索到公开该区别特征的方案 → 放行
>
> 高风险支柱改完后，在该节补一行 `- 已处理：<怎么改的>` 即可放行。
> 本表输出的是**风险提示与规避建议，不是授权结论**——能不能授权由审查员定。

"""

SECTION_TPL = """## {pid} {name}
- 最接近对比文件：{ph}
- 共同特征：{ph}
- 区别特征：{ph}
- 风险等级：{ph}
- 规避建议：{ph}

"""


def init_report(cfg: dict) -> str:
    body = "".join(
        SECTION_TPL.format(pid=p["id"], name=p.get("名称", ""), ph=PLACEHOLDER)
        for p in (cfg.get("支柱") or [])
    )
    return HEADER + body


def parse_report(md: str) -> dict[str, dict]:
    """解析分析表 → {支柱ID: {字段: 值}}"""
    out: dict[str, dict] = {}
    cur: dict | None = None
    for line in md.splitlines():
        s = line.strip()
        m = re.match(r"^##\s+(P\d+)\b\s*(.*)$", s)
        if m:
            cur = {"名称": m.group(2).strip()}
            out[m.group(1)] = cur
            continue
        if cur is None:
            continue
        m = re.match(r"^-\s*([^:：]+?)\s*[:：]\s*(.*)$", s)
        if m and m.group(1) in FIELDS + (RESOLVED_FIELD,):
            cur[m.group(1)] = m.group(2).strip()
    return out


def report_path() -> Path:
    return load_config.CONFIG_DIR / "授权前景分析.md"


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="授权前景分析表")
    ap.add_argument("--init", action="store_true", help="生成待填骨架")
    a = ap.parse_args(argv)

    cfg = load_config.load_project_config()
    p = report_path()

    if a.init:
        if p.exists():
            print(f"⚠️  分析表已存在，未覆盖: {p}")
            return 0
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(init_report(cfg), encoding="utf-8")
        print(f"✅ 已生成待填骨架: {p}")
        print("   下一步：逐支柱读检索结果，填五个字段，再跑 check_grant_risk.py")
        return 0

    if not p.exists():
        print(f"❌ 分析表不存在: {p}（先跑 --init）")
        return 1
    got = parse_report(p.read_text(encoding="utf-8"))
    for pid, rec in got.items():
        print(f"{pid} 风险等级={rec.get('风险等级','?')} 区别特征={rec.get('区别特征','')[:40]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
