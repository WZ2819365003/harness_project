#!/usr/bin/env python3
"""判据回放：把写后闸 / 数据一致性闸 / 公式健全性闸在**全部已出件的历史项目**上跑一遍，看新判据会不会误伤认可稿。

**为什么有这个工具**：质量闸的下限不许把认可稿判成不合格。每加一条判据都该先回放——
这一步此前全靠临时脚本，于是真的漏过：`marker_not_own_line` 上线时没回放，公式体里的方括号
（`\\left[ … \\right]`）被判成「标记后粘着正文」，一口气误伤历史稿 64 处，被并行的测试员当场目击。
同一轮里 `anchor_not_on_item`（10 处）、`row_count_mismatch`（5 处）也都是靠回放才标定到 0。

用法：
  python3 lib/scripts/replay_gates.py --save            # 改判据**之前**：存基线
  python3 lib/scripts/replay_gates.py                   # 改判据**之后**：只列相对基线新增的命中
  python3 lib/scripts/replay_gates.py --codes a,b       # 只看某几个判据码
  python3 lib/scripts/replay_gates.py --all             # 不比基线，列全部命中

只读 projects/，不写任何项目文件。退出码：有新增命中 = 1（逐条看过、确认是真问题再更某集团线）。
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import HARNESS_ROOT  # noqa: E402
import check_draft_scope as cds  # noqa: E402
import check_example_data as ced  # noqa: E402
import check_formula_sanity as cfs  # noqa: E402

BASELINE = HARNESS_ROOT / ".replay_baseline.json"


def accepted_projects() -> list[Path]:
    """已出件的项目才算认可稿；半成品报红是应该的，不拿来标定。"""
    return [d for d in sorted((HARNESS_ROOT / "projects").glob("*"))
            if list((d / "输出").glob("*_交底书.docx")) and list((d / "草稿").glob("0[1-9]_*.md"))]


def run(include_warn: bool = False) -> dict[str, list[str]]:
    hits: dict[str, list[str]] = collections.defaultdict(list)
    for proj in accepted_projects():
        cfg = None
        try:
            cfg = json.loads((proj / "config" / "项目配置.json").read_text(encoding="utf-8"))
        except Exception:
            pass
        # 黑名单是按项目的：拿活动项目的串味词去判别的项目，会把人家的正题词全判红
        bl = proj / "config" / "黑名单.md"
        words = [x.strip().lstrip("-").strip() for x in (bl.read_text(encoding="utf-8").splitlines() if bl.exists() else [])]
        words = [w for w in words if w and not w.startswith(("#", ">"))]
        cds.load_project_blacklist = lambda words=words: words
        drafts = sorted((proj / "草稿").glob("0[1-9]_*.md"))
        texts = [(d, d.read_text(encoding="utf-8")) for d in drafts]
        for d, t in texts:
            lines = t.splitlines()
            for f in cds.check(t, stage="final", cfg=cfg):
                if f.get("level") == "WARN" and not include_warn:
                    continue
                src = lines[f["line"] - 1].strip()[:50] if 0 < f["line"] <= len(lines) else ""
                hits[f["code"]].append(f"{proj.name}/{d.name}:L{f['line']} {src}")
        whole = "\n".join(t for _, t in texts)
        for f in ced.check(whole):
            if f["code"] in ced.ADVISORY_CODES and not include_warn:
                continue
            hits[f["code"]].append(f"{proj.name} {f.get('msg', '')[:60]}")
        # 公式健全性闸也要回放：给正文侧加希腊字母归一化时，`\alpha_T` 与 `α_{T}` 一度被连带
        # 判成「两种记号」，误伤认可稿 5 处——当时本工具不含这道闸，是靠临时的修前/修后对比才看见的。
        for f in cfs.check(whole):
            hits[f["code"]].append(f"{proj.name} {f.get('msg', '')[:60]}")
    return hits


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="判据回放")
    ap.add_argument("--save", action="store_true", help="把当前命中存为基线")
    ap.add_argument("--all", action="store_true", help="不比基线，列全部命中")
    ap.add_argument("--codes", default="", help="逗号分隔的判据码")
    ap.add_argument("--warn", action="store_true", help="连告警级（WARN、内容自洽三条）一起列")
    a = ap.parse_args(argv)

    hits = run(include_warn=a.warn)
    want = {c for c in a.codes.split(",") if c}
    if want:
        hits = {k: v for k, v in hits.items() if k in want}
    n_proj = len(accepted_projects())

    if a.save:
        BASELINE.write_text(json.dumps(hits, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"✅ 基线已存：{n_proj} 个已出件项目，{sum(map(len, hits.values()))} 处既有命中 → {BASELINE.name}")
        return 0

    base = {} if a.all or not BASELINE.exists() else json.loads(BASELINE.read_text(encoding="utf-8"))
    if not a.all and not BASELINE.exists():
        print("ℹ️  没有基线（改判据前先跑 --save）——以下按全部命中列出")
    new = {k: [x for x in v if x not in set(base.get(k, []))] for k, v in hits.items()}
    new = {k: v for k, v in new.items() if v}
    if not new:
        print(f"✅ 回放通过：{n_proj} 个已出件项目上没有{'' if a.all else '新增'}命中")
        return 0
    print(f"❌ {n_proj} 个已出件项目上{'' if a.all else '新增'}命中 {sum(map(len, new.values()))} 处——"
          "逐条看：是认可稿的真问题，还是判据误伤？")
    for code, items in sorted(new.items(), key=lambda kv: -len(kv[1])):
        print(f"\n[{code}] {len(items)} 处")
        for x in items[:8]:
            print(f"  · {x}")
        if len(items) > 8:
            print(f"  … 另有 {len(items) - 8} 处")
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
