#!/usr/bin/env python3
"""预处理编排（一次跑齐提取器）：把招标文件 + 框架模板**一次性**提取成 config/ 下的
结构化材料，此后写作只引用这些预处理材料，招标/框架原文留到验收阶段才回看。

跑三步（每步失败只告警、不中断后续）：
  1. extract_requirements  → config/需求清单.md     （招标→需求树：模块/一级/二级）
  2. parse_template        → config/模板解析.json    （框架→章节骨架/填放槽）
  3. extract_template_format→ config/格式配置.json    （框架→实测格式，覆盖草案）

设计意图：固定"提取一次→引用提取物"的边界，强化内容防火墙——
写作环节不再各自去翻原文，降低串味与口径漂移；原文只在验收(verify_bid)时核对。

用法：
  python3 lib/scripts/preprocess.py
  python3 lib/scripts/preprocess.py --grid 国网   # 透传给 parse_template/extract_template_format
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT as ROOT, HARNESS_ROOT  # noqa: E402

SCRIPTS = Path(__file__).resolve().parent


def _find_template() -> str | None:
    for sub in ("inputs/标书模板", "inputs/标书框架", "inputs/框架"):
        d = ROOT / sub
        if d.exists():
            docs = sorted(d.glob("*.docx"))
            if docs:
                return str(docs[0])
    return None


def _run(label: str, args: list[str]) -> tuple[bool, str]:
    try:
        p = subprocess.run([sys.executable, *args], capture_output=True, text=True, cwd=str(HARNESS_ROOT))
        tail = (p.stdout or p.stderr).strip().splitlines()
        msg = tail[-1] if tail else ""
        return p.returncode == 0, msg
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="预处理编排：招标/框架→config/ 结构化材料")
    ap.add_argument("--grid", choices=["南网", "国网"], default=None)
    args = ap.parse_args(argv)

    tmpl = _find_template()
    grid = ["--grid", args.grid] if args.grid else []

    steps: list[tuple[str, list[str]]] = [
        ("需求清单（招标→需求树）", [str(SCRIPTS / "extract_requirements.py")]),
    ]
    if tmpl:
        # 不传 --write-project：已存在的 config/项目配置.json 不被覆盖（规划者的产物），
        # 仅产出提取材料（模板解析/格式配置）；新项目首跑时 parse_template 仍会建配置草案。
        steps.append(("模板解析（框架→章节骨架）",
                      [str(SCRIPTS / "parse_template.py"), "--template", tmpl, *grid]))
        steps.append(("格式配置（框架→实测格式）",
                      [str(SCRIPTS / "extract_template_format.py"), "--template", tmpl, *grid]))
    else:
        print("⚠ 未找到框架模板（inputs/标书模板/*.docx），跳过模板解析与格式提取。")

    print("预处理编排 · 提取到 config/")
    print("=" * 48)
    ok_all = True
    for label, cmd in steps:
        ok, msg = _run(label, cmd)
        ok_all = ok_all and ok
        print(f"{'✅' if ok else '❌'} {label}  {msg}")

    print("-" * 48)
    produced = [f for f in ("需求清单.md", "模板解析.json", "格式配置.json")
                if (ROOT / "config" / f).exists()]
    print("config/ 预处理产物：" + ("、".join(produced) if produced else "无"))
    print("铁律：此后写作只引用 config/ 预处理材料；招标/框架原文留到验收(verify_bid)才回看。")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
