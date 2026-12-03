#!/usr/bin/env python3
"""判断项独立复核闸：验收报告第三节那 7 个判断项，每项必须有一份**独立上下文**的
复核记录，缺记录或判了需整改即阻断。

**为什么要有这道闸。** 验收报告一直把 7 个判断项列成 `☐ 通过 ☐ 需整改` 的空格子，
没有任何机制保证有人真去核——空格子谁都不会去勾，于是「判断项」实际等于不存在。
对抗测试里，下面这些缺陷**全部通过了 14 道机械闸**：

  · 实施例结论句与它自己表内的数值相反（表里偏差不足 0.2%，正文写「差异最大」）；
  · 第 7 章的效果数字在第 6 章实施例里找不到来源；
  · 实施例的参数取值越出第 5 章声明的取值范围；
  · 第 5 章声称会产出的中间量，第 6、7 章全无下落；
  · 一句话内部自相矛盾（1.0175 明明落在 0.95~1.05 内，却写成「在区间之外」）。

这些都不是正则判得了的，它们要求**读懂两处内容再对照**。

**为什么不能自己核自己。** 与配图复核闸同一个道理：判据早写在验收报告里，栽的时候
从来不是不知道判据，而是**核发生在自己写完之后的那一秒**——稿子是自己写的、正事
已经做完只差出件，这时候读自己的稿，矛盾处会被眼睛自动读通顺。所以本闸的机制不是
再写一遍判据，而是**换一个没写过这份稿、不知道进度压力的上下文去读**：`--run`
对每个判断项起一次独立的 codex 调用，只给它七章全文与该项的检查指引，不给它
「这是最后一步了」。它的回答按固定格式落盘，本闸只做机械校验。

记录带**稿件摘要**（全部章草稿内容的 sha256）：稿子一改，旧记录即失效，堵住
「改了稿但记录还在」这条绕过路径。

判断项清单不在本文件里另存一份——直接取 `acceptance_check.JUDGMENT`（单一真源），
本文件只补每项的**具体检查指引**。

用法：
  python3 lib/scripts/check_judgment_review.py            # 只校验记录（不花钱、不调用）
  python3 lib/scripts/check_judgment_review.py --run      # 对缺记录/记录失效的项起独立复核
  python3 lib/scripts/check_judgment_review.py --run --force        # 全部重核
  python3 lib/scripts/check_judgment_review.py --run --only 实施例  # 只核名字含该串的项
  python3 lib/scripts/check_judgment_review.py --json     # 机器可读

退出码：0 = 7 项都有有效记录且结论为通过；1 = 有缺记录、记录失效或判了需整改的项。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa: E402
import acceptance_check as acc  # noqa: E402  判断项清单的单一真源
import check_figure_review as cfr  # noqa: E402  复用已踩过坑的 codex 调用前缀

RECORD = "config/判断项复核.json"

# 一次复核递给模型的稿件全文上限。七章成稿通常在 5 万字符以内，12 万留足余量；
# 超了按章等分截断兜底——**证据给不全只会让复核方误判**（配图复核闸在证据窗上
# 栽过三次），所以宁可窗口开大，也不轻易砍内容。
BODY_CAP = 120000

# 每项的具体检查指引。写得越具体，复核方越不会滑成「通篇读下来没什么问题」——
# 下面每一条都对着一个真实漏网缺陷写，不是泛泛的检查清单。
GUIDANCE = {
    "技术方案可复现": (
        "1) 逐个小点看「输入是什么 → 怎么算/怎么做 → 输出是什么」三段是否都落到可执行的一层；"
        "停在「通过某算法实现」「采用智能优化方法」而不给出量、式或步骤的，逐条报出。\n"
        "2) **声明了却没有下落的输出量**：第 5 章说会产出的中间量、指标或输出（某系数、某标定值、"
        "某判定结果），到第 6、7 章必须看得到它被谁消费、怎么用；全文再也找不到的，报出来——"
        "这是复现链的断点，机械闸查不到。\n"
        "3) 关键参数是否给了取值或取值范围，还是只说「根据实际情况设定」。"
    ),
    "区别实质性": (
        "1) 每个支柱在第 5 章的「区别于现有技术」句，写的是**具体差异**（多做了哪一步、换用了什么量、"
        "约束条件怎么变）还是「更高效/更先进/更智能/非显而易见」这类贴标签；贴标签的逐条报出。\n"
        "2) 把区别句与第 3 章列的现有技术缺陷对着看：这条区别是否真的针对那条缺陷；"
        "答非所问（缺陷说的是 A，区别讲的是 B）的报出。\n"
        "3) 区别句里出现的技术特征，第 5 章正文是否真的写了。"
    ),
    "实施例可信": (
        "这一项是重点，**逐条硬核对**，不要通读印象：\n"
        "1) **结论句与表内数值方向是否一致**：每一句由表格支撑的结论（「差异最大」「显著改善」"
        "「明显偏高」），回到它所依据的那张表逐个数值核对；表里各行偏差不足 0.2% 却在正文写成"
        "「差异最大」这类**方向相反**的，必须报出。\n"
        "2) **第 7 章的效果数字是否在第 6 章有来源**：第 7 章出现的每个具体数字（百分比、绝对量），"
        "要能在第 6 章实施例中找到同一个值或由它直接算得；找不到、或与第 6 章对不上的，报出。\n"
        "3) **实施例取值是否落在第 5 章声明的范围内**：第 5 章给出取值范围或约束的参数，"
        "第 6 章的实际取值必须落在其中；越界的报出（点名参数名、第 5 章的范围、第 6 章的取值）。\n"
        "4) **句内自相矛盾**：给出数值后紧接着的判断词与该数值相反（值落在所述区间内却写"
        "「在区间之外」、比值小于 1 却写「高于」），报出。\n"
        "5) 合计与分项是否相符、单位与量级是否合理。"
    ),
    "术语一致": (
        "1) 同一概念全文是否用同一个词；同义词漂移（「可调容量/可调能力/调节潜力」「聚合商/运营商/"
        "服务商」混指同一对象）逐组报出，指出出现位置。\n"
        "2) 符号是否首次出现即定义、后文不改写形（下标、上标、大小写变来变去）。\n"
        "3) 同一个量在不同章节是否换了单位或量纲而没有说明。\n"
        "只报会让代理师读岔的混用；写法上的小出入不报。"
    ),
    "过度主张": (
        "1) 有没有把实际做到的说大一号：只做了加权求和却称「联合概率分布」、只是离线批处理却称"
        "「实时」、只有固定阈值却称「自适应」、局部搜索称「全局最优」——点名原句。\n"
        "2) 效果章的每个「提升 X%/降低 X%」是否有第 6 章实施例支撑；无支撑的报出。\n"
        "3) 「首创」「完全消除」「彻底解决」「100%」这类绝对化表述。"
    ),
    "图文一致": (
        "1) 每个 [IMAGE_ASSET:]/[TABLE:] 标记前的引出句说的对象，与图表名说的是不是同一件事。\n"
        "2) 图表里出现的模块名、字段名、指标名、数值，正文里是否都写过；图表独有、正文从未出现的要素报出。\n"
        "3) 正文写了「如下表所示」而该处并没有表、或有图表而正文通篇不引用的，报出。\n"
        "（看不到图片本身，只核标记、图表名、引出句与正文之间的对应关系；图片内容另有配图复核闸管。）"
    ),
    "客体适格": (
        "1) 技术方案是否落在技术手段上（量测采集、建模计算、控制执行、装置结构与配合关系）。\n"
        "2) 有没有整节整段写的是定价规则、费用分摊办法、考核与结算办法、商业流程、组织分工——"
        "这类内容可能被认定为智力活动规则；有则点名位置，并说明该段是否与技术手段绑定"
        "（是否落到了具体的采集量、控制量或装置动作上）。\n"
        "3) 权利要求式的核心句里，解决的是不是技术问题、取得的是不是技术效果。"
    ),
}

PROMPT = """你在做专利技术交底书的独立复核。你没有参与这份稿子的撰写，也不必顾及任何进度。
本次**只核下面这一个判断项**，不要顺带评论别的方面。

判断项：{name}
核什么：{what}

具体检查指引（逐条做，不要只凭通读印象）：
{guide}

判定口径：**只报会让代理师退稿、或让读者据此得出错误结论的实质问题**。
文风、措辞、详略、可改可不改的一律算通过。拿不准是否实质的，按通过处理；
但**前后矛盾、数字对不上、声明了没下落**这三类一律算实质问题。

输出格式严格如下，不要有任何别的内容：

结论: 通过|需整改

若为需整改，在结论行之后逐条列出问题（最多 8 条，每条一行，格式严格）：

问题1: <文件名>:<行号> —— <一句话说清哪里对不上>
问题2: <文件名>:<行号> —— <一句话说清哪里对不上>

结论为通过时，不要写任何「问题N:」行。

稿件全文如下，每行前缀为「文件名:行号:」，引用时请照抄该前缀：

{body}
"""


def _drafts() -> list[Path]:
    """七章成稿。与 acceptance_check._chapter_drafts 同口径（NN_*.md，不含 00_）。"""
    return acc._chapter_drafts(DATA_ROOT)


def draft_digest(drafts: list[Path] | None = None) -> str:
    """全部章草稿内容的摘要。**任何一章改一个字，7 条记录全部失效。**

    判断项核的是跨章对照（第 7 章的数字能不能在第 6 章找到、实施例取值有没有越出
    第 5 章的范围），改哪一章都可能让别章的结论不再成立——这里不做「只绑本章」的
    优化，那种优化正好漏掉本闸要拦的那类缺陷。
    """
    ds = _drafts() if drafts is None else drafts
    h = hashlib.sha256()
    for p in sorted(ds):
        h.update(p.name.encode("utf-8"))
        h.update(b"\0")
        h.update(p.read_bytes())
        h.update(b"\0")
    return h.hexdigest()[:16]


def build_body(drafts: list[Path] | None = None, cap: int = BODY_CAP) -> str:
    """把七章拼成一份带「文件名:行号:」前缀的全文——复核方报问题时要能点到位置。"""
    ds = _drafts() if drafts is None else drafts
    if not ds:
        return ""
    segs = []
    for p in ds:
        lines = p.read_text(encoding="utf-8").split("\n")
        segs.append((p.name, "\n".join("%s:%d: %s" % (p.name, i, ln) for i, ln in enumerate(lines, 1))))
    # 注水分配：总长不超上限就一字不砍；超了才截，短章用多少给多少，省下的额度匀给长章。
    # 旧做法按章数等分（120000/7≈1.7 万），短章用不完的额度白白浪费，长的实施例章反被砍掉尾部——
    # 章末效果表恰在尾部，复核方于是连续三轮报「第 7 章效果数字在第 6 章找不到」。
    quota = {n: len(sg) for n, sg in segs}
    if sum(quota.values()) > cap:
        left, pending = cap, sorted(quota, key=quota.get)
        while pending:
            share = max(2000, left // len(pending))
            n = pending[0]
            if quota[n] <= share:
                left -= quota[n]
                pending.pop(0)
            else:
                for m in pending:
                    quota[m] = share
                break
    parts = []
    for n, seg in segs:
        if len(seg) > quota[n]:
            seg = seg[:quota[n]] + "\n……（本章过长，此处截断）"
        parts.append("========== %s ==========\n%s" % (n, seg))
    return "\n\n".join(parts)


def _load() -> dict:
    f = DATA_ROOT / RECORD
    if not f.is_file():
        return {"_说明": "判断项复核记录：验收报告第三节的每个判断项一条，由独立上下文判定，"
                        "稿件摘要变化即失效。生成命令 check_judgment_review.py --run",
                "复核": {}}
    return json.loads(f.read_text(encoding="utf-8"))


def _save(rec: dict) -> None:
    f = DATA_ROOT / RECORD
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")


_CONCL_RE = re.compile(r"^\W*结论\s*[:：]\s*\**(通过|需整改)\**\s*[。.]?\s*$", re.M)
_ISSUE_RE = re.compile(r"^\W*问题\s*\d+\s*[:：]\s*(.+?)\s*$", re.M)


def review_one(name: str, what: str, body: str) -> dict:
    """对一个判断项起一次独立的 codex 调用。"""
    prompt = PROMPT.format(name=name, what=what,
                           guide=GUIDANCE.get(name, "（无专项指引，按「核什么」逐条核）"),
                           body=body)
    # 与配图复核闸同一套调用写法：`--` 把提示词与前面的选项分开、stdin 关掉
    # （codex 无提示词时会转去读 stdin，空输入直接退出，报出来的错与真因无关）。
    r = subprocess.run(cfr._codex_cmd() + ["exec", "-m", "gpt-5.5", "--skip-git-repo-check",
                                           "--", prompt],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=900)
    out = r.stdout or ""
    rc = getattr(r, "returncode", 0) or 0
    if rc != 0:
        # 调用本身失败（未登录、断网、模型名失效）要照实报，别让下面的格式解析
        # 把它说成「未给出结论行」
        return {"结论": "复核失败", "原因": cfr.codex_fail_reason(rc, getattr(r, "stderr", "") or ""),
                "原文": (getattr(r, "stderr", "") or "")[-600:]}
    got = _CONCL_RE.findall(out)
    if not got:
        return {"结论": "复核失败", "原因": "未按格式给出结论行", "原文": out[-600:]}
    if len(set(got)) > 1:
        return {"结论": "复核失败", "原因": "给了相互矛盾的多个结论", "原文": out[-600:]}
    concl = got[0]
    issues = [s.strip() for s in _ISSUE_RE.findall(out)][:8]
    if concl == "通过" and issues:
        concl = "需整改"   # 自相矛盾一律从严：列了问题就不是通过
    return {"结论": concl, "问题": issues}


def judgment_status(digest: str | None = None) -> dict:
    """给 acceptance_check 用：每个判断项一条 {状态, 问题}。

    状态取值：通过 / 需整改 / 未复核 / 失效（稿件已改动须重核）/ 复核失败。
    """
    rec = _load()
    book = rec.get("复核") or {}
    cur = draft_digest() if digest is None else digest
    out = {}
    for name, _what in acc.JUDGMENT:
        r = book.get(name)
        if not r:
            out[name] = {"状态": "未复核", "问题": []}
            continue
        if r.get("稿件摘要") != cur:
            out[name] = {"状态": "失效", "问题": []}
            continue
        concl = r.get("结论")
        if concl == "通过":
            out[name] = {"状态": "通过", "问题": []}
        elif concl == "需整改":
            out[name] = {"状态": "需整改", "问题": list(r.get("问题") or [])}
        else:
            out[name] = {"状态": "复核失败",
                         "问题": [r.get("原因") or "见 config/判断项复核.json"]}
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="判断项独立复核闸")
    ap.add_argument("--run", action="store_true", help="对缺记录或记录失效的判断项起独立复核")
    ap.add_argument("--force", action="store_true", help="配合 --run：全部重核")
    ap.add_argument("--only", default="", help="配合 --run：只核名字含该串的判断项")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    drafts = _drafts()
    if not drafts:
        msg = "❌ 找不到草稿（草稿/NN_*.md），判断项无从核起"
        print(json.dumps({"错误": msg}, ensure_ascii=False) if a.json else msg)
        return 1

    digest = draft_digest(drafts)
    rec = _load()
    book = rec.setdefault("复核", {})

    if a.run:
        body = build_body(drafts)
        for name, what in acc.JUDGMENT:
            if a.only and a.only not in name:
                continue
            old = book.get(name)
            # 调用没跑成的记录不是结论，--run 必须重试（否则额度恢复后仍在复读旧的失败）
            if old and old.get("稿件摘要") == digest and not a.force and old.get("结论") != "复核失败":
                continue
            print("· 独立复核 %s …" % name, flush=True,
                  file=sys.stderr if a.json else sys.stdout)
            got = review_one(name, what, body)
            got.update({"稿件摘要": digest, "复核方式": "codex gpt-5.5 独立上下文",
                        "时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
            book[name] = got
        _save(rec)

    status = judgment_status(digest)
    bad = [(n, s) for n, s in status.items() if s["状态"] != "通过"]

    if a.json:
        print(json.dumps({"判断项数": len(acc.JUDGMENT), "稿件摘要": digest,
                          "不通过": [{"判断项": n, "状态": s["状态"], "问题": s["问题"]}
                                     for n, s in bad]},
                         ensure_ascii=False, indent=1))
    elif bad:
        print("❌ 判断项复核闸未通过：%d/%d 项没有有效的独立复核通过记录"
              % (len(bad), len(acc.JUDGMENT)))
        for n, s in bad:
            hint = {"未复核": "无复核记录——加 --run 起一次独立复核",
                    "失效": "稿件已改动，旧结论失效——须重核",
                    "复核失败": "复核调用没跑成",
                    "需整改": "判为需整改"}.get(s["状态"], s["状态"])
            print("  · %s：%s" % (n, hint))
            for q in s["问题"]:
                print("      ✗ %s" % q)
    else:
        print("✅ 判断项复核闸通过：%d 项均有独立上下文的复核记录且结论为通过"
              % len(acc.JUDGMENT))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
