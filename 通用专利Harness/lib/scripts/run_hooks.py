#!/usr/bin/env python3
"""钩子运行器：按阶段跑 lib/scripts/hooks/ 下的插件，出 Formula Check Report。

**这是钩子的正门。** harness 的一条硬教训是「机制建了没入口等于没建」——
钩子模块本身不会自己跑起来，必须有一个固定的命令、并被写进流程文档与验收脚本。

用法：
  python3 lib/scripts/run_hooks.py --stage after_formula                 # 只报告
  python3 lib/scripts/run_hooks.py --stage after_formula --json          # 机器可读
  python3 lib/scripts/run_hooks.py --stage after_formula --fix           # 顺带自动修可修的
  python3 lib/scripts/run_hooks.py --stage after_formula 草稿/05_技术方案.md
  python3 lib/scripts/run_hooks.py --list                                # 看有哪些钩子

退出码：0 = 无问题；1 = 有问题（`--fix` 修完仍有剩余则仍为 1）。

`--fix` 的边界：只改钩子标了 `是否自动修复=True` 的条目，按具体残骸串定位替换，
不整式重写，因而不会覆盖人工已经改好的内容。改盘前自动留一份 `.bak`。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa: E402
import hooks as hooks_pkg  # noqa: E402


def default_drafts() -> list[Path]:
    d = DATA_ROOT / "草稿"
    return sorted(p for p in d.glob("*.md") if not p.name.startswith("00_")) if d.is_dir() else []


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="按阶段运行 harness 钩子")
    ap.add_argument("paths", nargs="*", help="要检查的文件；缺省为当前项目 草稿/ 下的正文各章")
    ap.add_argument("--stage", default="after_formula", help="阶段名，缺省 after_formula")
    ap.add_argument("--fix", action="store_true", help="顺带自动修复可确定修复的问题")
    ap.add_argument("--json", action="store_true", help="输出 JSON 报告")
    ap.add_argument("--list", action="store_true", help="列出已注册的钩子后退出")
    a = ap.parse_args(argv)

    if a.list:
        for h in hooks_pkg.discover():
            print("  %-18s stage=%-14s %s" % (h.name, h.stage, h.desc))
        return 0

    paths = [Path(p) for p in a.paths] or default_drafts()
    paths = [p for p in paths if p.exists()]
    if not paths:
        print("⚠️  没有可检查的文件（草稿尚未落盘？）")
        return 0

    hs = hooks_pkg.discover(a.stage)
    if not hs:
        print("⚠️  阶段 %s 上没有注册任何钩子" % a.stage)
        return 0

    all_findings = []
    fixed_total = 0
    for h in hs:
        fs = h.run(paths)
        if a.fix and h.fix:
            for p in paths:
                todo = [f for f in fs if f.是否自动修复 and f.位置.startswith(p.name + ":")]
                if todo:
                    shutil.copy2(p, p.with_suffix(p.suffix + ".bak"))
                    fixed_total += h.fix(p, todo)
        all_findings += fs

    if a.json:
        print(json.dumps({"stage": a.stage, "已自动修复": fixed_total,
                          "Formula Check Report": [f.as_report() for f in all_findings]},
                         ensure_ascii=False, indent=2))
    else:
        _print_report(a.stage, all_findings, fixed_total, a.fix)

    remaining = [f for f in all_findings if not (a.fix and f.是否自动修复)]
    return 1 if remaining else 0


def _print_report(stage: str, findings, fixed_total: int, did_fix: bool) -> None:
    print("=" * 60)
    print("Formula Check Report · 阶段 %s" % stage)
    print("=" * 60)
    if not findings:
        print("✅ 未发现问题")
        return
    auto = sum(1 for f in findings if f.是否自动修复)
    print("共 %d 项：可自动修复 %d 项，需人工确认 %d 项%s\n"
          % (len(findings), auto, len(findings) - auto,
             ("；本次已自动修复 %d 处" % fixed_total) if did_fix else ""))
    by_kind: dict[str, list] = {}
    for f in findings:
        by_kind.setdefault(f.问题类型, []).append(f)
    for kind, fs in by_kind.items():
        print("── %s（%d 项）" % (kind, len(fs)))
        for f in fs:
            print("  公式位置  : %s" % f.位置)
            print("  原公式    : %s" % (f.原公式[:110] + ("…" if len(f.原公式) > 110 else "")))
            print("  问题类型  : %s" % f.问题类型)
            print("  问题描述  : %s" % f.问题描述)
            print("  修正建议  : %s" % f.修正建议)
            print("  是否自动修复: %s" % ("是" if f.是否自动修复 else "否（涉及技术含义，须人工确认）"))
            print()
    if auto and not did_fix:
        print("提示：加 --fix 可自动修复上述 %d 项语法残骸（改盘前自动留 .bak）。" % auto)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
