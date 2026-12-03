#!/usr/bin/env python3
"""串味黑名单加载器（黑名单单一真源接线）。

黑名单历史上有两个源：`项目配置.json → 成品特有词黑名单`（verify_bid 读）与
`config/串味黑名单.md`（标书理解阶段产物，只被子代理 prompt 引用）。两源不接线的
结果是：项目只写了 md 时，verify_bid 的串味硬闸实际空转。本模块统一加载顺序：

  1. 项目配置.json 的 "成品特有词黑名单" 数组（仍最优先，向后兼容）；
  2. 回落解析 config/串味黑名单.md 的"词表小节"。

md 解析约定（与既有各项目黑名单文件的自然写法一致，无须改造存量文件）：
  - 只收录标题含「专名 / 黑名单 / 禁止」且不含「不是黑名单 / 正题 / 锚点 / 正向 /
    自查 / 慎用 / 白名单」的小节；
  - 小节内跳过引用行（>）与叙述行（含句号「。」或破折号「——」的行按叙述处理）；
  - 词表行按 / 、 ， ; 切词；词长 2~15、不含括号引号冒号等标点的才收。

verify_bid（docx 终审）与 check_draft_scope / hook_draft_scope（md 写后闸）共用
本模块，黑名单一处维护、两级拦截。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

INCLUDE_RE = re.compile(r"(专名|黑名单|禁止)")
EXCLUDE_RE = re.compile(r"(不是黑名单|正题|锚点|正向|自查|慎用|白名单)")
HEADING_RE = re.compile(r"^#{1,6}\s+(.*)$")
SPLIT_RE = re.compile(r"[/、，,;；]")
BAD_CHARS_RE = re.compile(r"[（）()【】《》\[\]\"“”'‘’：:。！!？?—…\s]")


def _tokens(line: str) -> list[str]:
    out = []
    for raw in SPLIT_RE.split(line):
        t = raw.strip().lstrip("-*").strip()
        if 2 <= len(t) <= 15 and not BAD_CHARS_RE.search(t):
            out.append(t)
    return out


def parse_blacklist_md(text: str) -> list[str]:
    """从 串味黑名单.md 抽出机器可核对的词表（顺序去重）。"""
    words: list[str] = []
    include = False
    for line in text.splitlines():
        s = line.strip()
        m = HEADING_RE.match(s)
        if m:
            title = m.group(1)
            include = bool(INCLUDE_RE.search(title)) and not EXCLUDE_RE.search(title)
            continue
        if not include or not s or s.startswith(">"):
            continue
        if "。" in s or "——" in s:  # 叙述行（禁套概念的说明），不是词表
            continue
        words.extend(_tokens(s))
    seen: set[str] = set()
    out: list[str] = []
    for w in words:
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out


def load_leak_words(config_dir: Path | str, cfg: dict | None = None) -> list[str]:
    """加载串味黑名单词表。cfg 已在手（如 verify_bid 的合并配置）就直接传，
    否则本函数自己读 config_dir/项目配置.json；json 无词表时回落 md。"""
    config_dir = Path(config_dir)
    if cfg is None:
        p = config_dir / "项目配置.json"
        if p.exists():
            try:
                cfg = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                cfg = {}
        else:
            cfg = {}
    words = [str(w) for w in (cfg.get("成品特有词黑名单") or []) if str(w).strip()]
    if words:
        return words
    md = config_dir / "串味黑名单.md"
    if md.exists():
        try:
            return parse_blacklist_md(md.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []
