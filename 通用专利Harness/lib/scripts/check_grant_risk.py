#!/usr/bin/env python3
"""★ 授权风险闸：高风险支柱阻断进入撰写。

判据（全部 ERROR，退出码 1）：
  1. 每个支柱都有分析节
  2. 五个字段齐全且不是占位符
  3. 风险等级 ∈ {高, 中, 低}
  4. 风险等级为「高」且该节没有 `- 已处理：…` 行 → 阻断
  5. **每个支柱有可追溯的检索结果文件**，且条目数达下限、每条含公开号或文献标识

🔥 第 5 条是补的：此前只查分析表的字段非空，`config/检索结果/` 整个空着也照样放行
（codex 与 GPT 两轮审计独立指出）。结论看着可靠、实际不可复核，这比没有闸更危险。

放行不等于能授权——本闸只保证"高风险已被识别并处理过"，不做授权裁决。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import load_config  # noqa: E402
import analyze_grant_prospect as agp  # noqa: E402

MIN_HITS_PER_PILLAR = 5          # 每支柱至少召回几条
# 一条检索结果要能被代理师复核，至少得能定位到原文
ID_PAT = re.compile(r"(CN\d{6,}|US\d{6,}|EP\d{6,}|WO\d{4}/\d+|arXiv[:：]?\s*\d{4}\.\d{4,}|doi[:：]|https?://)", re.I)


def _retrieval_evidence(pid: str) -> tuple[int, int]:
    """返回（条目数, 含可定位标识的条目数）。文件缺失返回 (-1, -1)。"""
    p = load_config.CONFIG_DIR / "检索结果" / f"{pid}.md"
    if not p.exists():
        return -1, -1
    entries = [
        ln.strip() for ln in p.read_text(encoding="utf-8").splitlines()
        if re.match(r"^\s*(?:[-*]|\d+[.、]|#{2,4})\s+\S", ln)
    ]
    return len(entries), sum(1 for e in entries if ID_PAT.search(e))


def check(cfg: dict, report: dict[str, dict]) -> list[str]:
    errs: list[str] = []
    for p in cfg.get("支柱") or []:
        pid = p["id"]
        rec = report.get(pid)
        if rec is None:
            errs.append(f"支柱 {pid}（{p.get('名称','')}）在授权前景分析表里没有对应小节")
            continue

        for f in agp.FIELDS:
            v = (rec.get(f) or "").strip()
            if not v:
                errs.append(f"{pid} 的「{f}」为空")
            elif v == agp.PLACEHOLDER or v.startswith("<"):
                errs.append(f"{pid} 的「{f}」仍是占位符 {agp.PLACEHOLDER}")

        n_all, n_id = _retrieval_evidence(pid)
        if n_all < 0:
            errs.append(
                f"{pid} 没有检索结果文件 config/检索结果/{pid}.md"
                f"——授权前景分析必须可追溯，否则结论无法复核"
            )
        elif n_all < MIN_HITS_PER_PILLAR:
            errs.append(
                f"{pid} 的检索结果只有 {n_all} 条 < 下限 {MIN_HITS_PER_PILLAR} 条，检索面不足"
            )
        elif n_id == 0:
            errs.append(
                f"{pid} 的检索结果没有一条带可定位标识（公开号/arXiv号/DOI/链接）"
                f"——代理师无法复核"
            )

        risk = (rec.get("风险等级") or "").strip()
        if risk.startswith("<"):
            continue          # 占位符已在上面报过，不再重复报"不合法"
        if risk and risk not in agp.RISK_LEVELS:
            errs.append(
                f"{pid} 的「风险等级」= {risk!r} 不合法，须为 高/中/低 之一"
            )
        elif risk == "高":
            resolved = (rec.get(agp.RESOLVED_FIELD) or "").strip()
            if not resolved or resolved.startswith("<"):
                errs.append(
                    f"{pid} 判为**高风险**（区别特征已被单篇对比文件公开）且未处理"
                    f"——阻断撰写。回大纲改这个支柱的关键区别或换支柱，"
                    f"改完在该节补一行「- 已处理：<怎么改的>」"
                )
    return errs


def main(argv: list[str]) -> int:
    cfg = load_config.load_project_config()
    p = agp.report_path()
    if not p.exists():
        print(f"❌ 授权前景分析表不存在: {p}")
        print("   先跑: python3 lib/scripts/analyze_grant_prospect.py --init")
        return 1

    report = agp.parse_report(p.read_text(encoding="utf-8"))
    errs = check(cfg, report)
    if errs:
        print(f"❌ 授权风险闸未通过（{len(errs)} 项）：")
        for e in errs:
            print(f"  - {e}")
        return 1

    dist = {}
    for rec in report.values():
        r = (rec.get("风险等级") or "?").strip()
        dist[r] = dist.get(r, 0) + 1
    summary = "、".join(f"{k}风险 {v} 个" for k, v in sorted(dist.items()))
    print(f"✅ 授权风险闸通过：{summary}；无未处理的高风险支柱")
    print("   注：本闸输出的是风险提示，不是授权结论。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
