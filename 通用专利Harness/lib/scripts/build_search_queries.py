#!/usr/bin/env python3
"""前置审查①：为每个支柱构造授权风险检索式。

与 retrieve_prior_art.py 的分工：
  retrieve_prior_art  →  "现有技术有什么毛病"，产出第 3 章的缺陷原料
  build_search_queries →  "本发明能不能授权"，产出对比文件与风险判级的检索面

脚本只**生成检索式**，不联网——实际检索由执行者用 WebSearch/WebFetch 跑，
结果落 `config/检索结果/<支柱ID>.md`。专利库没有稳定免费 API，硬编爬虫会是
最先烂掉的部分，所以判断留给人、机械活留给脚本。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import load_config  # noqa: E402

# 停用词：这些字眼进检索式只会稀释检索面
STOPWORDS = {
    "方法", "系统", "装置", "一种", "基于", "的", "与", "及", "和", "或",
    "实现", "进行", "以及", "通过", "用于", "本发明", "技术", "领域",
}

IPC_HINTS = [
    ("电网|电力|负荷|调度|虚拟电厂|需求响应", "H02J 3/00（交流电网络系统）、H02J 3/14（负荷控制）"),
    ("预测|模型|神经网络|机器学习|算法优化", "G06N 3/00（基于生物模型的计算）、G06Q 10/04（预测）"),
    ("空调|制冷|供热|温度", "F24F 11/00（空调控制）"),
    ("通信|协议|接入|网关", "H04L 67/00（网络应用协议）"),
    ("储能|电池|充放电", "H02J 7/00（电池充电）"),
    ("数据|采集|监测|传感", "G01D 21/00（测量组合）、G06F 16/00（数据检索）"),
]


def _terms(text: str) -> list[str]:
    """从中文短语里粗切出检索词：按标点与连接词断开，去停用词。"""
    parts = re.split(r"[，,、；;。\s（）()「」《》/]+", text or "")
    out: list[str] = []
    for p in parts:
        p = p.strip()
        if not p or p in STOPWORDS:
            continue
        for sw in STOPWORDS:
            if p.endswith(sw) and len(p) > len(sw) + 1:
                p = p[: -len(sw)]
        if len(p) >= 2:
            out.append(p)
    seen, uniq = set(), []
    for t in out:
        if t not in seen:
            seen.add(t)
            uniq.append(t)
    return uniq


def _ipc_hint(text: str) -> str:
    hits = [h for pat, h in IPC_HINTS if re.search(pat, text)]
    return "；".join(hits) if hits else "按技术主题在 IPC 分类表中自行定位"


def build(cfg: dict) -> dict[str, list[str]]:
    """每支柱产出一组检索式：中文关键词组合 + 英文关键词 + IPC 建议。"""
    domain_terms = _terms(cfg.get("技术领域", ""))
    out: dict[str, list[str]] = {}

    for p in cfg.get("支柱") or []:
        key_terms = _terms(p.get("关键区别", ""))
        name_terms = _terms(p.get("名称", ""))
        core = (key_terms + name_terms)[:4]
        domain = domain_terms[:2]

        queries: list[str] = []
        if core:
            queries.append("中文·精确：" + " AND ".join(f'"{t}"' for t in core[:3]))
        if core and domain:
            queries.append(
                "中文·放宽：" + " AND ".join([f'"{core[0]}"'] + [f'"{d}"' for d in domain])
            )
        if len(core) >= 2:
            queries.append("中文·同义：" + " OR ".join(f'"{t}"' for t in core[:4]))
        queries.append(
            "英文：" + " AND ".join(f'"{t}"' for t in (core[:2] + domain[:1]))
            + "  ← 检索前把中文词替换为本领域通行英文术语"
        )
        queries.append(
            f"IPC 建议：{_ipc_hint(p.get('名称', '') + p.get('关键区别', '') + cfg.get('技术领域', ''))}"
        )
        out[p["id"]] = queries
    return out


def render(cfg: dict, queries: dict[str, list[str]]) -> str:
    lines = [
        "# 授权风险检索式",
        "",
        "> 用途：前置审查——判断每个支柱的授权前景。**不是**第 3 章背景技术的备料"
        "（那份走 retrieve_prior_art.py）。",
        "> 执行者按下列检索式用 WebSearch/WebFetch 逐支柱检索，每支柱召回 5–10 篇，",
        "> 结果落 `config/检索结果/<支柱ID>.md`，再跑 analyze_grant_prospect.py 汇总。",
        "",
    ]
    for p in cfg.get("支柱") or []:
        pid = p["id"]
        lines += [f"## {pid} {p['名称']}", "", f"**关键区别**：{p.get('关键区别','')}", ""]
        for q in queries.get(pid, []):
            lines.append(f"- {q}")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="生成授权风险检索式")
    ap.add_argument("--write", action="store_true", help="写入 config/检索式.md")
    a = ap.parse_args(argv)

    cfg = load_config.load_project_config()
    queries = build(cfg)
    md = render(cfg, queries)

    if a.write:
        out = load_config.CONFIG_DIR / "检索式.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        (load_config.CONFIG_DIR / "检索结果").mkdir(exist_ok=True)
        print(f"✅ 已写入 {out}")
        print("   下一步：逐支柱检索 → config/检索结果/<支柱ID>.md")
    else:
        print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
