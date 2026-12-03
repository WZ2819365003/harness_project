#!/usr/bin/env python3
"""生成技术标合规响应矩阵骨架。

矩阵用于把评分项、关键词、实质性响应章、点对点技术条款统一拉成清单，
供审查者逐条补证据材料位置与核对状态。脚本只生成骨架，不替代人工判断。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa: E402
from load_config import load_merged  # noqa: E402


def build_rows(cfg: dict, p2p_clauses: list[dict] | None = None) -> list[list[str]]:
    rows: list[list[str]] = []
    chapters = cfg.get("章节", {})
    for key, chapter in sorted(chapters.items()):
        chapter_label = f"第{key}章 {chapter.get('标题', '')}".strip()
        source = f"config/项目配置.json → 章节.{key}"

        for title in chapter.get("评分项标题", []):
            rows.append(["评分项", title, chapter_label, source, "待核对"])

        for keyword in chapter.get("关键词", []):
            rows.append(["关键词", keyword, chapter_label, source, "待核对"])

        if not chapter.get("评分") and chapter.get("评分说明"):
            rows.append(["实质性响应", chapter["评分说明"], chapter_label, source, "待核对"])

    for clause in p2p_clauses or []:
        clause_id = clause.get("条款编号", "")
        original = clause.get("规范书原文", "")
        requirement = f"{clause_id} {original}".strip()
        rows.append(["技术条款", requirement, "点对点应答/对应技术章节", "config/点对点应答清单.json", "待核对"])

    return rows


def render_markdown(rows: list[list[str]]) -> str:
    lines = [
        "# 合规响应矩阵",
        "",
        f"> 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "> 用途：交标前逐条核对评分项、技术条款、实质性响应和证明材料位置。",
        "",
        "| 类别 | 要求/条款 | 响应章节 | 证据材料/来源 | 状态 |",
        "|---|---|---|---|---|",
    ]
    for row in rows:
        safe = [str(cell).replace("\n", " ").replace("|", "｜") for cell in row]
        lines.append("| " + " | ".join(safe) + " |")
    lines.append("")
    return "\n".join(lines)


def _load_p2p_clauses(path: Path) -> list[dict]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return data.get("条款", []) or data.get("clauses", [])
    return []


def main() -> int:
    ap = argparse.ArgumentParser(description="生成 config/合规响应矩阵.md 骨架")
    ap.add_argument("--write", action="store_true", help="写入 config/合规响应矩阵.md；默认输出到 stdout")
    ap.add_argument("--out", default="config/合规响应矩阵.md", help="输出路径，默认 config/合规响应矩阵.md")
    args = ap.parse_args()

    cfg = load_merged()
    p2p = _load_p2p_clauses(DATA_ROOT / "config" / "点对点应答清单.json")
    markdown = render_markdown(build_rows(cfg, p2p))

    if args.write:
        out = DATA_ROOT / args.out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(markdown, encoding="utf-8")
        print(f"✅ 已生成 {out.relative_to(DATA_ROOT)}")
    else:
        print(markdown)
    return 0


if __name__ == "__main__":
    sys.exit(main())
