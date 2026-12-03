#!/usr/bin/env python3
"""一键从 inputs/ 初始化项目配置（电网预设 + 模板解析 + 运行时配置合并）。

用法:
  python3 lib/scripts/init_from_inputs.py --grid 南网
  python3 lib/scripts/init_from_inputs.py --grid 国网 --write-project
  python3 lib/scripts/init_from_inputs.py --grid 国网 --detect

步骤:
  1. 扫描 inputs/招标文件、inputs/技术规范书、inputs/标书模板
  2. 加载 presets/{电网}.json
  3. 解析标书模板 → config/格式配置.json
  4. 合并写出 config/运行时配置.json
  5. （可选）生成 config/项目配置.json 章节骨架草案
"""
from __future__ import annotations
import argparse
import json
import subprocess
import sys
from pathlib import Path

import sys as _s; _s.path.insert(0, str(Path(__file__).resolve().parent)); from _paths import DATA_ROOT as ROOT, HARNESS_ROOT  # 活动项目根；框架资源用 HARNESS_ROOT
SCRIPT_DIR = Path(__file__).resolve().parent
INPUT_DIRS = {
    "招标文件": ROOT / "inputs" / "招标文件",
    "技术规范书": ROOT / "inputs" / "技术规范书",
    "标书模板": ROOT / "inputs" / "标书模板",
    "参考标书": ROOT / "inputs" / "参考标书",
}


def scan_inputs() -> dict:
    found = {}
    for name, folder in INPUT_DIRS.items():
        if not folder.exists():
            folder.mkdir(parents=True, exist_ok=True)
        docs = sorted(folder.glob("*.docx")) + sorted(folder.glob("*.pdf"))
        found[name] = [str(p.relative_to(ROOT)) for p in docs]
    return found


def detect_grid(inputs: dict) -> str:
    """从招标文件/模板文本粗判南网或国网。"""
    texts = []
    for key in ("招标文件", "标书模板"):
        for rel in inputs.get(key, [])[:1]:
            p = ROOT / rel
            if p.suffix.lower() != ".docx":
                continue
            try:
                r = subprocess.run(
                    [sys.executable, str(SCRIPT_DIR / "extract_docx_text.py"), str(p)],
                    capture_output=True, text=True, timeout=60,
                )
                texts.append(r.stdout[:8000])
            except Exception:
                pass
    blob = "\n".join(texts)
    sg_score = sum(1 for k in ("南方电网", "南网", "广东电网", "广西电网", "云南电网", "贵州电网", "海南电网") if k in blob)
    nw_score = sum(1 for k in ("国家电网", "国网", "华北", "华东", "华中", "东北", "西北") if k in blob)
    if sg_score > nw_score:
        return "南网"
    if nw_score > sg_score:
        return "国网"
    # 模板结构：第二章含「技术」倾向国网
    if "第二章" in blob and "技术" in blob:
        return "国网"
    return "南网"


def load_primary_template() -> str | None:
    manifest = ROOT / "inputs" / "归档清单.json"
    if not manifest.exists():
        return None
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        return data.get("主文件", {}).get("标书模板")
    except json.JSONDecodeError:
        return None


def main():
    ap = argparse.ArgumentParser(description="从 inputs/ 初始化电网格式与项目配置")
    ap.add_argument("--grid", choices=["南网", "国网"], help="指定电网预设")
    ap.add_argument("--detect", action="store_true", help="自动从招标文件/模板推断电网")
    ap.add_argument("--write-project", action="store_true", help="生成/覆盖项目配置.json 草案")
    ap.add_argument("--template", help="指定标书模板路径")
    args = ap.parse_args()

    inputs = scan_inputs()
    print("=" * 60)
    print("inputs/ 扫描结果")
    print("=" * 60)
    for name, files in inputs.items():
        status = "✅" if files else "⚠️ 空"
        print(f"  {status} {name}: {', '.join(files) if files else '（请放入 docx/pdf）'}")

    grid = args.grid
    if args.detect or not grid:
        grid = detect_grid(inputs)
        print(f"\n🔍 自动推断电网: {grid}")

    cmd = [sys.executable, str(SCRIPT_DIR / "parse_template.py"), "--grid", grid]
    template = args.template or load_primary_template()
    if template:
        cmd += ["--template", template]
        print(f"📎 标书模板主文件: {template}")
    if args.write_project:
        cmd.append("--write-project")
    print(f"\n▶ 运行模板解析（电网={grid}）…")
    r = subprocess.run(cmd, cwd=str(ROOT))
    if r.returncode != 0:
        sys.exit(r.returncode)

    print("\n" + "=" * 60)
    print("下一步（规划者）")
    print("=" * 60)
    manifest = ROOT / "inputs" / "归档清单.json"
    if manifest.exists():
        print(f"  0. 核对 {manifest.relative_to(ROOT)} — 标书模板主文件与必备三件")
    print("  1. 查看 config/模板解析.json — 确认章节骨架与技术标起始位置")
    print("  2. 用 extract_docx_text.py 抽 inputs/招标文件，补全 config/项目配置.json 评分项")
    print("  3. 人工确认 config/大纲.md 后，再进入理解者→写作者流水线")
    print("  4. 生成 docx 前确保已运行本脚本或 parse_template（刷新 运行时配置.json）")


if __name__ == "__main__":
    main()
