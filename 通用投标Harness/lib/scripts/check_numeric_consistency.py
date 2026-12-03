#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""数值复算闸 —— 薄包装（判据真源在 `formula_kit/numeric.py`）。

哨兵句：**判据真源在共用模块 formula_kit，本文件只做本 harness 的口径适配。**

## 为什么本 harness 需要这道闸

既有的两道公式闸只验"排得对不对、符号全不全"，从不验**"这个数算不算得出来"**。
而评标专家/代理师拿计算器按一下就会发现——材料的可信度当场归零。
真实教训（专利 harness 交付的第一份交底书）：同一张表 6 行有 3 行的备用裕度
与公式对不上（为了让某时段落进目标档位而倒推数字）；煤机度电成本公式少除 1000。
这是外部审计复算出来的，不是自己发现的。

**做法是声明式台账，不做"公式↔表格自动对齐"**（那是 AI-complete 的）：
你在台账里声明什么，闸就替你算什么，并核正文/表格里出现的数字对不对得上。

## 台账位置

`<活动项目>/config/数值台账.json`（本 harness 的项目配置目录叫 `config`，
由 `_paths.DATA_ROOT` 定位活动项目）。格式：

    {
      "常量": {"P_coal": 865, "b": 298},
      "校验项": [
        {"名称": "煤机度电成本", "表达式": "P_coal * b / 1000", "容差": 5,
         "单位": "元/兆瓦时",
         "样本": [{"入": {}, "值": 257.8, "出处": "6.2 成本对比表", "区间": [210, 400]}]}
      ]
    }

`值`/`区间` 允许写 `"1,128"`（千分位）、`"12%"`、`"1.2e-3"`——台账是人手写的，
这三种写法几乎必然出现，共用模块已做归一（老实现直接 float() 会当场抛异常退出）。

## 无台账 = 跳过，不是不达标

绝大多数投标项目不需要登记数值台账（没有需要复算的关键量）。
**缺台账打印一行提示返 0**，不把闸变成"每个项目都得先建个空文件"的形式主义；
台账一旦登记，对不上就按阻断算（见 `verify_bid.py` 公式三道闸那段）。
注意区分：**台账缺失**返 0（跳过），**台账损坏**返 2（执行错误）——
后者是"你声明了要复算却坏了"，静默放行等于假绿。

用法：
  python3 lib/scripts/check_numeric_consistency.py                 # 默认台账 + 本项目草稿
  python3 lib/scripts/check_numeric_consistency.py 草稿/16_技术.md
  python3 lib/scripts/check_numeric_consistency.py --ledger config/数值台账.json
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa: E402

from check_formula_sanity import default_drafts  # noqa: E402
from formula_kit import numeric, protocol  # noqa: E402

PROTOCOL = protocol.THREE
LEDGER_REL = Path("config") / "数值台账.json"      # 本 harness 的项目配置目录叫 config


def default_ledger() -> Path:
    return DATA_ROOT / LEDGER_REL


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="数值复算闸：正文里的数字，按正文里的公式算得出来吗")
    ap.add_argument("drafts", nargs="*", help="要检查的 md（缺省扫本项目 草稿/）")
    ap.add_argument("--ledger", default=None,
                    help="数值台账 json（缺省 <活动项目>/config/数值台账.json）")
    ap.add_argument("--protocol", choices=list(protocol.PROTOCOLS), default=PROTOCOL)
    a = ap.parse_args(sys.argv[1:] if argv is None else argv)

    ledger_path = Path(a.ledger) if a.ledger else default_ledger()
    if not ledger_path.exists():
        print("ℹ️  没有数值台账（%s）——数值复算闸跳过。" % ledger_path)
        print("   有由公式算出来的关键数字时建议登记：登记后本闸会替你复算并核正文数字。")
        return 0

    paths = [Path(p) for p in a.drafts] or default_drafts()
    if not paths:
        print("❌ 找不到草稿（%s/草稿/）" % DATA_ROOT)
        return protocol.error_code(a.protocol)

    try:
        ledger = numeric.load_ledger(ledger_path)
        text = "\n".join(p.read_text(encoding="utf-8") for p in paths if p.exists())
        errs = numeric.check(ledger, text)
    except Exception as e:                                   # noqa: BLE001
        print("❌ check_numeric_consistency 执行错误：%s: %s" % (type(e).__name__, e))
        return protocol.error_code(a.protocol)

    if errs:
        print("❌ 数值复算闸未通过（%d 项）：" % len(errs))
        for e in errs:
            print("  - %s" % e)
        print("\n数字与公式对不上，评标专家按一下计算器就会发现——改数字或改公式，别放着。")
    else:
        n = sum(len(i.get("样本") or []) for i in ledger.get("校验项") or [])
        print("✅ 数值复算闸通过：%d 个样本按正文公式复算一致（台账 %s）" % (n, ledger_path))
    return protocol.exit_code(errs, a.protocol)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
