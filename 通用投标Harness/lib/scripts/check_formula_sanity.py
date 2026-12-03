#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""公式与变量健全性闸 —— 薄包装（判据真源在 `formula_kit/sanity.py`）。

哨兵句：**判据真源在共用模块 formula_kit，本文件只做本 harness 的口径适配。**

## 来历

本文件原是从通用专利 Harness 抄来的 446 行独立实现（七类失效模式）。
2026-09-07 三个 harness（专利/售前/投标）的公式四件抽成共用模块 `公式模块/`，
由 `公式模块/sync.py --to <harness>` 同步进 `lib/scripts/formula_kit/`。
判据（量纲换算、不可乘、符号未定义、两记号、两定义、两单位）一条没改；
共用模块只改了三处：统一输入层（`[FORMULA:]` / ```formula 围栏 / 行内 `$…$`
三种源码形态进同一个 corpus）、退出码协议可配、去掉对各 harness 私有模块的依赖。

要改判据请改 `公式模块/formula_kit/sanity.py` 再 sync，别在这里补丁——
本地改动会被下一次 sync 覆盖，且 `sync.py --to . --check` 会报漂移。

## 本 harness 的两条口径（这就是这层包装存在的理由）

* **退出码 = three（0 通过 / 1 仅提示级 / 2 有阻断级或执行错误）**。
  投标 harness 新接的闸（check_compliance、check_visual_anchors、check_assembly、
  check_refined_draft_coverage）都是这个协议；`verify_bid.py` 消费本闸用的是
  「非零即不达标」，改成 three 后严格程度与原来的 0/1 完全一致（原实现也是
  「有任何一条命中就返 1」），但多出「阻断/提示」的分级供后续用。
  执行错误在 three 下返 2，绝不返 0——钩子只看退出码，返 0 等于静默放行没查过的稿。
* **strictness = loose**。`assets/contracts/块级要素契约.md`「行间公式与变量说明」
  第③条白纸黑字写着：闸的**硬底线＝该符号在正文任意处出现即算通过**
  （"定义得好不好"靠写法自觉，不由闸卡）。strict 是售前口径（必须有符号说明行
  或带定义提示词的定义句），套到投标的连续叙述正文上会批量误报。

## 兼容面（别动）

`lib/tests/test_formula_sanity.py` 直接 import 本模块的函数并传**纯文本**、
比对**字典列表**（`check(text)`、`check_symbol_defined(text) == []`、
`_mul_terms`、`_flat`、`SUBBED_RE`）。这些兼容入口在下面原样保留：
接受 str 或 Corpus，返回旧格式的 dict 列表。新代码请直接用 `formula_kit.sanity`。

用法：
  python3 lib/scripts/check_formula_sanity.py                     # 默认扫本项目 草稿/
  python3 lib/scripts/check_formula_sanity.py 草稿/16_技术.md --verbose
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa: E402

from formula_kit import corpus, protocol, sanity  # noqa: E402
# 判据常量与内部工具原样透出：老测试与老调用方按名字取用（SUBBED_RE/_flat/_mul_terms 等）
from formula_kit.corpus import UNIT_KIND, _flat  # noqa: E402,F401
from formula_kit.sanity import (  # noqa: E402,F401
    BAD_MUL, CONV_RE, LEVEL, LOOSE, NEEDS_60, STRICT, SUBBED_RE, SYM_RE,
    Finding, _core, _is_op, _mul_terms,
)

# ── 本 harness 的口径（改这两行就是改本 harness 的判法，判据本身不动）────────
PROTOCOL = protocol.THREE      # verify_bid 按「非零即不达标」消费；分级留给后续
STRICTNESS = LOOSE             # 块级要素契约③：符号在正文任意处出现即算通过


def _as_corpus(source):
    """兼容入口：接受纯文本（老测试/老调用方）或已建好的 Corpus。"""
    if isinstance(source, corpus.Corpus):
        return source
    return corpus.build_from_text(source)


def _d(f) -> dict:
    """Finding → 旧版 dict 格式（code/line/msg/lines），兼容老测试与老调用方。"""
    return {"code": f.code, "level": f.level, "file": f.file, "line": f.line,
            "msg": f.msg, "lines": [ln for _, ln in f.sites],
            "sites": ["%s:%d" % s for s in f.sites]}


# ── 兼容入口：签名与返回格式同老版（文本进、dict 列表出）────────────────────
def check(source, verbose: bool = False, strictness: str = None, units: dict = None) -> list:
    """七类判据全跑。`verbose` 老版只影响打印，这里保留形参不改调用方。"""
    return [_d(f) for f in sanity.check(_as_corpus(source), strictness or STRICTNESS, units)]


def check_symbol_defined(source, strictness: str = None) -> list:
    return [_d(f) for f in sanity.check_symbol_defined(_as_corpus(source), strictness or STRICTNESS)]


def check_two_notations(source) -> list:
    return [_d(f) for f in sanity.check_two_notations(_as_corpus(source))]


def check_two_definitions(source) -> list:
    return [_d(f) for f in sanity.check_two_definitions(_as_corpus(source))]


def check_unit_conflict(source) -> list:
    return [_d(f) for f in sanity.check_unit_conflict(_as_corpus(source))]


def check_dimensions(source, units: dict = None, unit_kind: dict = None) -> list:
    c = _as_corpus(source)
    return [_d(f) for f in sanity.check_dimensions(c, units or c.units, unit_kind or UNIT_KIND)]


def check_addsub(source, units: dict = None, unit_kind: dict = None) -> list:
    c = _as_corpus(source)
    return [_d(f) for f in sanity.check_addsub(c, units or c.units, unit_kind or UNIT_KIND)]


def collect_units(source) -> dict:
    """老版的同名函数：抽「符号 → 单位」表。现由 corpus 在建库时一并抽好。"""
    return _as_corpus(source).units


def default_drafts() -> list:
    """本 harness 的默认草稿集：活动项目的 草稿/[0-9][0-9]_*.md（不含 00_）。

    共用模块刻意不猜路径（猜错的后果是"扫到 0 个文件、闸返 0"的静默假绿），
    路径约定由各 harness 的包装提供——这里就是投标 harness 那一份。
    """
    return sorted(p for p in (DATA_ROOT / "草稿").glob("[0-9][0-9]_*.md")
                  if not p.name.startswith("00_"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="公式与变量健全性闸（七类失效模式）")
    ap.add_argument("drafts", nargs="*", help="要检查的 md（缺省扫本项目 草稿/）")
    ap.add_argument("--verbose", action="store_true", help="打印抽到的符号单位表")
    ap.add_argument("--strictness", choices=[LOOSE, STRICT], default=STRICTNESS,
                    help="symbol_undefined 口径；投标契约口径为 loose")
    ap.add_argument("--units-json", default=None, help="外扩单位表 {单位: 量纲}（跨行业）")
    ap.add_argument("--protocol", choices=list(protocol.PROTOCOLS), default=PROTOCOL)
    a = ap.parse_args(sys.argv[1:] if argv is None else argv)

    paths = [Path(p) for p in a.drafts] or default_drafts()
    if not paths:
        print("❌ 找不到草稿（%s/草稿/）" % DATA_ROOT)
        return protocol.error_code(a.protocol)

    try:
        units = sanity.load_units(a.units_json) if a.units_json else None
        c = corpus.build(paths, units)
        findings = sanity.check(c, a.strictness, units)
    except Exception as e:                                   # noqa: BLE001
        print("❌ check_formula_sanity 执行错误：%s: %s" % (type(e).__name__, e))
        return protocol.error_code(a.protocol)

    if a.verbose:
        print("抽到符号单位 %d 项：" % len(c.units))
        for k, v in sorted(c.units.items()):
            print("    %-16s %s" % (k, v))
        print()
    sanity.report(findings, len(c.display()), len(c.files))
    return protocol.exit_code(findings, a.protocol)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
