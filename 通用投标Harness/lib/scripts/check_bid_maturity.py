#!/usr/bin/env python3
"""
成熟标书特征闸（问题7：查"像不像成熟标书 / 是否可验收 / 有没有证据"）。

特征来源：对成品标书切片（参考语料/庐江虚拟电厂、天津生态城，共 ~300 段）统计得出——
成熟标书的**实质方案/实施/性能/服务/应急/运维章**普遍具备两类密度：
  · 验收口径密度（≤≥/指标/SLA/达标/可用率/响应时限/周期…）：性能/验收/质量类章常达 5–20/千字；
  · 证据·交付密度（报告/手册/清单/记录/台账/凭据/证明…）：实施阶段/服务类章常达 5–25/千字。
（定义类小节接近 0 属正常，故只对"实质大章"卡，不误伤短节。）

本闸对每个"实质大章"（中文≥阈值，默认2500）核三件事，建议级、不阻断：
  ① 验收口径缺失：验收密度 < 下限（默认2.5/千字）——方案/服务承诺缺可量化验收口径。
  ② 证据不足：证据·交付密度 < 下限（默认2.0/千字）——承诺多、交付物/记录少。
  ③ 无证据承诺：出现"承诺/保证/确保/满足/达到"但同段无任何验收口径或证据词——空承诺。

用法：python3 lib/scripts/check_bid_maturity.py [草稿/*.md ...]
"""
from __future__ import annotations
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT

DRAFTS = DATA_ROOT / "草稿"

SUBSTANTIVE_CJK = 2500       # "实质大章"字数门槛
ACCEPT_FLOOR = 2.5           # 验收口径密度下限(每千字)
EVID_FLOOR = 2.0             # 证据/交付密度下限(每千字)

ACCEPT = re.compile(r"[≤≥]|不(?:低于|超过|少于|大于)|达标|指标(?!性)|SLA|口径|响应时[间限]|"
                    r"可用率|准确率|完整率|成功率|覆盖率|偏差|刷新|周期|时限|\d+\s*(?:小时|分钟|秒|天|日历天|%)")
EVID = re.compile(r"报告|手册|清单|记录|台账|凭据|证明材料|验收报告|测试报告|方案书|说明书|交付物|留痕")
PROMISE = re.compile(r"承诺|保证|确保|满足|达到|做到|实现(?=[^，。]{0,8}(?:要求|标准|指标))")


def cjk(s: str) -> int:
    return len(re.findall(r"[一-鿿]", s))


def paragraphs(text: str):
    for p in re.split(r"\n\s*\n", text):
        s = p.strip()
        if cjk(s) >= 40 and not s.startswith(("#", "|", "[", ">")):
            yield s


def analyze(md: Path):
    text = md.read_text(encoding="utf-8")
    c = cjk(text)
    k = max(c / 1000, 0.001)
    acc = len(ACCEPT.findall(text))
    ev = len(EVID.findall(text))
    empty_promise = []
    for p in paragraphs(text):
        if PROMISE.search(p) and not ACCEPT.search(p) and not EVID.search(p):
            empty_promise.append(p[:34])
    return dict(cjk=c, acc_d=acc / k, ev_d=ev / k, empty=empty_promise)


def main() -> int:
    args = [Path(a) for a in sys.argv[1:]]
    if not args:
        args = sorted(DRAFTS.glob("*.md")) if DRAFTS.exists() else []
    if not args:
        print("无草稿可核。", file=sys.stderr)
        return 0

    print("=" * 60)
    print("成熟标书特征核对（建议级·不阻断）")
    print("  基线：实质方案章 验收口径≥%.1f/千字、证据交付≥%.1f/千字（据成品切片标定）"
          % (ACCEPT_FLOOR, EVID_FLOOR))
    print("=" * 60)
    for md in sorted(args):
        if not md.exists():
            continue
        r = analyze(md)
        substantive = r["cjk"] >= SUBSTANTIVE_CJK
        tag = "实质大章" if substantive else "短节(免densi卡)"
        print(f"\n▪ {md.name}  中文{r['cjk']}字 [{tag}]")
        print(f"   验收口径密度 {r['acc_d']:.1f}/千字   证据交付密度 {r['ev_d']:.1f}/千字")
        if substantive:
            if r["acc_d"] < ACCEPT_FLOOR:
                print(f"   ⚠️ 验收口径偏少（<{ACCEPT_FLOOR}）——方案/承诺缺可量化验收口径(≤≥/指标/时限/率)")
            if r["ev_d"] < EVID_FLOOR:
                print(f"   ⚠️ 证据/交付偏少（<{EVID_FLOOR}）——承诺应配交付物/报告/记录支撑")
        if r["empty"]:
            print(f"   ⚠️ 疑似无证据承诺 {len(r['empty'])} 处（承诺但同段无验收口径/交付物）：")
            for e in r["empty"][:4]:
                print(f"        · {e}…")
    print("\n（成熟标书=承诺可验收、方案有交付物；空承诺与缺验收口径是最常见'不像标书'的病灶）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
