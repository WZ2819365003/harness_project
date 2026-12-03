#!/usr/bin/env python3
"""PostToolUse 钩子（可选，给 Claude Code 用户）：每次 Bash 后快速扫描 输出/*.docx，
即时拦截字体回归（违禁字体 / 中文 eastAsia 未落宋体）。只读、只打印警告。
配置驱动：从 config/项目配置.json 读 输出目录、违禁字体、以及"本框架负责生成的章节"前缀。

Claude Code 钩子约定：从 stdin 收到 JSON，形如 {"tool_name": "...", ...}。
本脚本不依赖具体字段，无条件做一次轻量扫描；有问题才输出。"""
from __future__ import annotations
import sys, re, zipfile, json
from pathlib import Path

import sys as _s; _s.path.insert(0, str(Path(__file__).resolve().parent)); from _paths import DATA_ROOT as ROOT, HARNESS_ROOT  # 活动项目根；框架资源用 HARNESS_ROOT
# 用三层合并配置（预设电网＋格式配置＋项目配置）——违禁字体与允许字体常来自 presets/<电网>.json，
# 只读 项目配置.json 会漏掉预设声明的合法字体（如国网标题黑体），造成误报。
try:
    from load_config import load_merged
    CFG = load_merged()
except Exception:
    try:
        CFG = json.loads((ROOT / "config" / "项目配置.json").read_text(encoding="utf-8"))
    except Exception:
        CFG = {}

TMPL = ROOT / CFG.get("输出目录", "输出")
# 只检查本框架负责生成的评分章节（其 out 文件前缀，如 28_/29_…）；
# 封面/偏差表/其它技术文件等模板原生章节不归 generate_docx.js 管，不扫描。
MANAGED_PREFIXES = tuple(c["out"].split("_")[0] + "_" for c in CFG.get("章节", {}).values())
BANNED = {b.lower() for b in CFG.get("违禁字体", ["calibri", "等线", "arial", "cambria"])}


def allowed_eastasia(cfg: dict) -> set[str]:
    """从合并配置的 格式.正文字体/标题字体.eastAsia 收集允许的中文字体（含预设电网声明的，如国网标题黑体）。"""
    allowed = {"宋体"}
    for font_key in ("正文字体", "标题字体"):
        configured = ((cfg.get("格式") or {}).get(font_key) or {}).get("eastAsia")
        if configured:
            allowed.add(str(configured))
    return allowed


ALLOWED_EA = allowed_eastasia(CFG)
FONT_ATTR = re.compile(r'w:(?:ascii|hAnsi|eastAsia|cs)="([^"]*)"')
EA = re.compile(r'w:eastAsia="([^"]*)"')

def scan(docx: Path, allowed_ea: set[str] | None = None):
    allowed_ea = allowed_ea or ALLOWED_EA
    banned, bad_ea = set(), set()
    try:
        with zipfile.ZipFile(docx) as z:
            doc = z.read("word/document.xml").decode("utf-8", "ignore")
            sty = ""
            try: sty = z.read("word/styles.xml").decode("utf-8", "ignore")
            except KeyError: pass
        for m in FONT_ATTR.finditer(doc + sty):
            v = m.group(1).lower()
            if any(b in v for b in BANNED):
                banned.add(m.group(1))
        for m in EA.finditer(doc):
            v = m.group(1).strip()
            if v and v not in allowed_ea:
                bad_ea.add(v)
    except Exception:
        pass
    return banned, bad_ea

def main() -> int:
    # 读掉 stdin（钩子负载），不强依赖其内容
    try:
        json.load(sys.stdin)
    except Exception:
        pass
    if not CFG or not TMPL.exists() or not MANAGED_PREFIXES:
        return 0
    problems = []
    for docx in sorted(TMPL.glob("*.docx")):
        if not docx.name.startswith(MANAGED_PREFIXES):
            continue
        banned, bad_ea = scan(docx)
        if banned:
            problems.append(f"  ⚠️  {docx.name} 违禁字体: {banned}")
        if bad_ea:
            problems.append(f"  ⚠️  {docx.name} 中文字体异常(eastAsia={bad_ea})")
    if problems:
        print("[字体即时检查] 发现问题（以项目配置声明字体为准）：")
        print("\n".join(problems))
    return 0


if __name__ == "__main__":
    sys.exit(main())
