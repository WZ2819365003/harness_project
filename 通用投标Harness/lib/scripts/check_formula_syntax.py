#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""公式语法层审查闸 —— 薄包装（判据真源在 `formula_kit/syntax.py`）。

哨兵句：**判据真源在共用模块 formula_kit，本文件只做本 harness 的口径适配。**

## 为什么本 harness 需要这道闸（既有 check_formula_sanity 不覆盖）

`check_formula_sanity` 查的是**内容层**——量纲能不能乘、符号有没有定义、
一符是不是两定义；它假定 LaTeX 本身是完整的。本闸查的是**语法层**：

  latex_syntax       环境配对、\\left/\\right 配对、花括号平衡、**控制字符残骸**、
                     裸命令残骸、\\operatorname 格式                        （阻断）
  piecewise_logic    \\begin{cases} 分支覆盖、条件重复、有无兜底分支          （提示）
  unknown_command    公式里出现渲染器不认的 \\命令（清单由 formula.js 导出）   （提示）

**残骸的根因**（这是本闸存在的直接原因，不是假想）：写入路径吃掉反斜杠——
Python 非 raw 字符串把 `"\\begin{cases}"` 变成 `'\\x08egin{cases}'`（`\\b` = 退格）、
`"\\varnothing"` 变成 `'\\x0barnothing'`（`\\v` = 垂直制表）。控制字符不可见，
一路带到 Word 被吞掉，成了肉眼可见的 `begincases`。用户在交付的十份稿里
逐一手改过这类残骸。因为 `\\b \\v \\a \\f \\n \\r \\t` 到控制字符的映射是**双射**，
这一类的修复可证明唯一，故 `--fix` 只自动修它们；`\\left/\\right` 不配对、
分段函数缺分支、符号与量纲问题一律只报告不改（补哪端/补什么会改变数学含义）。

## 本 harness 的口径

* 退出码 three（0/1/2），同 `check_formula_sanity`；`verify_bid.py` 按
  「语法残骸算不达标」消费。执行错误返 2。
* strictness = loose（同 sanity；见 `assets/contracts/块级要素契约.md` 第③条）。
* **只对含公式的文件跑**：无公式的草稿（服务类的大多数章）不进 corpus，
  免得给一堆本就没有公式的章刷无关输出。

用法：
  python3 lib/scripts/check_formula_syntax.py                      # 扫本项目含公式的草稿
  python3 lib/scripts/check_formula_syntax.py 草稿/16_技术.md
  python3 lib/scripts/check_formula_syntax.py 草稿/16_技术.md --fix  # 自动修语法残骸（先留 .bak）
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_formula_sanity import default_drafts  # noqa: E402
from formula_kit import corpus, protocol, sanity, syntax  # noqa: E402
from formula_kit.sanity import LOOSE, STRICT  # noqa: E402,F401

PROTOCOL = protocol.THREE
STRICTNESS = LOOSE


def has_formula(path) -> bool:
    """这份稿里到底有没有公式（三种源码形态任一）。

    用 corpus 自己判，不另写一套正则——判据与"有没有"若各用一套匹配，
    迟早出现"扫得到却判不到"或反过来的静默偏差。
    """
    p = Path(path)
    if not p.exists():
        return False
    try:
        return bool(corpus.build([p]).formulas)
    except corpus.CorpusError:
        # 围栏未闭合之类本身就是要报的错，别在筛选阶段把它筛掉
        return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="公式语法层审查闸（可自动修复语法残骸）")
    ap.add_argument("drafts", nargs="*", help="要检查的 md（缺省扫本项目 草稿/ 里含公式的）")
    ap.add_argument("--fix", action="store_true", help="自动修复可确定修复的语法残骸（先留 .bak）")
    ap.add_argument("--no-delegate", action="store_true",
                    help="不跑委托给 sanity 的符号/量纲两类（verify_bid 里 sanity 单独跑，可加此项去重）")
    ap.add_argument("--strictness", choices=[LOOSE, STRICT], default=STRICTNESS)
    ap.add_argument("--units-json", default=None)
    ap.add_argument("--commands-json", default=None,
                    help="渲染器命令清单；缺省用 formula_kit/supported_commands.json")
    ap.add_argument("--protocol", choices=list(protocol.PROTOCOLS), default=PROTOCOL)
    a = ap.parse_args(sys.argv[1:] if argv is None else argv)

    paths = [Path(p) for p in a.drafts] or default_drafts()
    paths = [p for p in paths if has_formula(p)]
    if not paths:
        print("ℹ️  没有含公式的草稿——语法闸跳过（无公式即无语法残骸）。")
        return 0

    try:
        units = sanity.load_units(a.units_json) if a.units_json else None
        commands = syntax.load_commands(a.commands_json)
        c = corpus.build(paths, units)
        findings = syntax.check(c, commands, not a.no_delegate, a.strictness, units)
        fixed_total = 0
        if a.fix:
            for p in paths:
                todo = [f for f in findings if f.auto_fixable and f.file == Path(p).name]
                if todo:
                    shutil.copy2(str(p), str(p) + ".bak")
                    fixed_total += syntax.fix(p, todo)
    except Exception as e:                                   # noqa: BLE001
        print("❌ check_formula_syntax 执行错误：%s: %s" % (type(e).__name__, e))
        return protocol.error_code(a.protocol)

    syntax.report(findings, fixed_total, a.fix)
    remaining = [f for f in findings if not (a.fix and f.auto_fixable)]
    return protocol.exit_code(remaining, a.protocol)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
