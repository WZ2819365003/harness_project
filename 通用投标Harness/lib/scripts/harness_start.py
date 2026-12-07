#!/usr/bin/env python3
"""Harness 一键开工：新建/激活带时间戳的项目 → 输入预处理 → inputs 初始化 → 模板格式实测。

多项目隔离：每个标书一个 projects/<时间戳>_<名称>/ 目录
（输入/inputs/config/草稿/输出/备份），由 harness 根的 .current_project 指向当前活动项目；
换项目只切 .current_project，各项目互不污染。各数据脚本经 _paths.py 自动认活动项目。

标准工作流:
  1. 新建并激活项目（把原始文件放进该项目 输入/，或用 --from 指定来源目录一并导入）
  2. 本脚本归档 输入/→inputs/、初始化 config/、实测框架格式写 config/格式配置.json
  3. Agent 只读 inputs/ 与 config/ 跑五角色流水线，产出 草稿/→输出/
  4. 整本填充式框架：assemble_into_framework.py 灰填进框架出整本；分章式：generate_docx.js 分别出件

用法:
  # 把投标文件/框架/参考材料丢进 harness 根的投放区 输入/，再：
  python3 lib/scripts/harness_start.py --new 项目名称          # 默认把 root 投放区 输入/ 迁移到新项目 输入/
  python3 lib/scripts/harness_start.py --new 项目名称 --from ~/Downloads/投标材料   # 或显式指定来源目录
  python3 lib/scripts/harness_start.py                            # 在已激活项目上重跑预处理+初始化
  python3 lib/scripts/harness_start.py --grid 国网 --write-project --move
  python3 lib/scripts/harness_start.py --skip-preprocess          # inputs/ 已就绪时跳过归档
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import HARNESS_ROOT, data_root  # noqa

ROOT = HARNESS_ROOT  # 调用子脚本的工作目录（框架根）
SCRIPT_DIR = Path(__file__).resolve().parent


def manifest_path() -> Path:
    return data_root() / "inputs" / "归档清单.json"


def run(cmd: list[str]) -> int:
    print(f"\n▶ {' '.join(cmd)}")
    return subprocess.run(cmd, cwd=str(ROOT)).returncode


def check_manifest() -> bool:
    mf = manifest_path()
    if not mf.exists():
        return False
    try:
        data = json.loads(mf.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False
    checks = data.get("必备检查", {})
    return all(checks.get(k) for k in ("招标文件", "技术规范书", "标书模板"))


# root 投放区里的占位/说明文件，导入新项目时跳过；归类指引要随材料进入项目输入区才能生效。
DROP_SKIP = {"放这里_README.md", ".DS_Store", ".gitkeep"}


def create_project(name: str, src: str | None) -> str:
    """新建带时间戳的项目目录并设为活动项目，返回相对路径。
    src 未指定时默认从 harness 根的 投放区 `输入/` 迁移原始材料。"""
    if src and not Path(src).expanduser().is_dir():
        raise ValueError(f"--from 需要可读的材料目录：{src}")
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    safe = re.sub(r"[^\w一-鿿-]", "_", name).strip("_") or "项目"
    rel = f"projects/{ts}_{safe}"
    proj = HARNESS_ROOT / rel
    idx = 1
    while True:
        try:
            proj.mkdir(parents=True)
            break
        except FileExistsError:
            idx += 1
            rel = f"projects/{ts}_{safe}_{idx}"
            proj = HARNESS_ROOT / rel
    for d in ("输入", "inputs", "config", "草稿", "输出", "备份"):
        (proj / d).mkdir(parents=True, exist_ok=True)
    (HARNESS_ROOT / ".current_project").write_text(rel, encoding="utf-8")
    print(f"✅ 新建并激活项目: {rel}")
    # 默认从 root 投放区 输入/ 迁移；--from 可覆盖为外部来源复制
    from_root_drop = src is None
    srcp = Path(src).expanduser() if src else (HARNESS_ROOT / "输入")
    if not srcp.exists():
        if not from_root_drop:
            print(f"⚠️  --from 来源不存在: {srcp}")
        return rel
    n = 0
    for item in srcp.iterdir():
        if item.name in DROP_SKIP:
            continue
        dst = proj / "输入" / item.name
        if from_root_drop:
            shutil.move(str(item), str(dst))
        elif item.is_dir():
            shutil.copytree(item, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(item, dst)
        n += 1
    if n:
        print(f"   已从 {srcp} 导入 {n} 项到 {rel}/输入/")
        if from_root_drop:
            print("   （这些来自 root 投放区 输入/，已迁移进项目；root 投放区仅保留说明/占位文件）")
    elif from_root_drop:
        print(f"   ℹ root 投放区 输入/ 为空——把投标文件/框架/参考材料放进 {HARNESS_ROOT.name}/输入/ 再重跑，或用 --from 指定来源")
    return rel


def main():
    ap = argparse.ArgumentParser(description="Harness 一键开工：新建/激活项目 + 预处理 + 初始化 + 格式实测")
    ap.add_argument("--new", metavar="名称", help="新建并激活一个带时间戳的项目")
    ap.add_argument("--from", dest="frm", metavar="目录", help="配合 --new：指定导入来源目录（默认从 harness 根的投放区 输入/ 导入）")
    ap.add_argument("--skip-preprocess", action="store_true", help="跳过 输入→inputs 归档")
    ap.add_argument("--move", action="store_true", help="归档时移走 输入/ 源文件（默认复制）")
    ap.add_argument("--clean", action="store_true", help="归档前清空 inputs/ 旧文档")
    ap.add_argument("--grid", choices=["南网", "国网"], help="指定电网预设")
    ap.add_argument("--detect", action="store_true", help="自动推断电网（默认开启）")
    ap.add_argument("--write-project", action="store_true", help="生成项目配置.json 章节骨架草案")
    ap.add_argument("--template", help="指定标书模板路径（覆盖自动选择）")
    ap.add_argument("--skip-format", action="store_true", help="仅无框架 Word 时可跳过格式检查")
    ap.add_argument("--build-p2p", action="store_true", help="初始化后自动生成点对点应答 MD 骨架")
    args = ap.parse_args()

    print("=" * 60)
    print("通用投标 Harness · 开工")
    print("=" * 60)

    if args.frm and not args.new:
        ap.error("--from 须与 --new 一起使用")
    if args.new:
        try:
            rel = create_project(args.new, args.frm)
        except ValueError as exc:
            ap.error(str(exc))
        print(f"  活动项目目录: {rel}/（输入/inputs/config/草稿/输出/备份）")
    else:
        print(f"  活动项目: {data_root().name}")

    if not args.skip_preprocess:
        pre_cmd = [sys.executable, str(SCRIPT_DIR / "preprocess_inputs.py")]
        if args.move:
            pre_cmd.append("--move")
        if args.clean:
            pre_cmd.append("--clean")
        rc = run(pre_cmd)
        if rc not in (0, 2):
            sys.exit(rc)
        if rc == 2:
            print("\n⛔ 预处理未完成：必备三件不齐或存在未识别文件")
            sys.exit(2)
    elif not check_manifest():
        print("⚠️  跳过预处理但 inputs/归档清单.json 缺失或不完整，建议先运行 preprocess_inputs.py")

    init_cmd = [sys.executable, str(SCRIPT_DIR / "init_from_inputs.py")]
    if args.grid:
        init_cmd += ["--grid", args.grid]
    else:
        init_cmd.append("--detect")
    if args.write_project:
        init_cmd.append("--write-project")
    if args.template:
        init_cmd += ["--template", args.template]
    rc = run(init_cmd)
    if rc != 0:
        sys.exit(rc)

    # 框架格式实测（覆盖样式解析的退化值，取正文/页眉页脚的实际生效值）
    from check_template_format import discover_template
    try:
        has_template = discover_template(data_root(), args.template) is not None
    except ValueError as exc:
        print(f"⛔ {exc}", file=sys.stderr)
        sys.exit(2)
    if has_template or not args.skip_format:
        if has_template and args.skip_format:
            print("检测到框架 Word，--skip-format 不适用，执行强制格式实测。")
        fmt_cmd = [sys.executable, str(SCRIPT_DIR / "check_template_format.py"),
                   "--project-root", str(data_root()), "--ensure"]
        if args.template:
            fmt_cmd += ["--template", args.template]
        rc = run(fmt_cmd)
        if rc != 0:
            sys.exit(rc)

    # 点对点应答：检测并提示（可选自动生成骨架）
    run([sys.executable, str(SCRIPT_DIR / "build_point_to_point.py"), "--detect"])
    if args.build_p2p:
        run([sys.executable, str(SCRIPT_DIR / "build_point_to_point.py"), "--build", "--register", "--force"])

    template_primary = None
    mf = manifest_path()
    if mf.exists():
        try:
            template_primary = json.loads(mf.read_text(encoding="utf-8")).get("主文件", {}).get("标书模板")
        except json.JSONDecodeError:
            pass

    print("\n" + "=" * 60)
    print("开工完成 · Agent 从这里继续")
    print("=" * 60)
    print(f"  活动项目: {data_root().name}（勿直接读 输入/，读 inputs/ 与 config/）")
    print(f"  模板: {template_primary or 'inputs/标书模板/ 下主文件'}")
    print("  下一步: 核对归档，提取需求与约束，确认项目配置后执行 harness_run.py run s0")
    print("  纪律: 先出大纲并人工确认 → 重点章先写一节样板锁风格 → 每章过审查者自检再呈用户")
    print("  装配: 整本填充→assemble_into_framework.py；分章→generate_docx.js")
    print("  文档: skills/投标总纲/SKILL.md · skills/标书理解/references/输入预处理SOP.md")


if __name__ == "__main__":
    main()
