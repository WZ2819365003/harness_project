#!/usr/bin/env python3
"""配图复核闸：每张成图必须有一份**独立上下文**的逐条复核记录，缺记录或有硬伤即阻断。

**为什么不能由写提示词的人自己验。** 判据早就写全了（`assets/presets/生图范式.md`
的硬伤清单），栽的两次都不是不知道判据，而是**验收发生在自己画完之后的那一秒**：
提示词是自己写的、图是自己催出来的、正事已经做完只差出件——这时候看图，清单上的
硬伤会被读成 minor。第二次栽的那张（判断框旁挂、主链绕过判断）当时是"看过并放行"的。

所以本闸的机制不是"再写一遍判据"，而是**换一个没写过提示词、不知道进度压力的上下文
去看图**：`--run` 对每张图起一次独立的 codex 调用，只给它图片与判据，不给它提示词、
不给它"这是最后一张了"。它的回答按固定格式落盘，本闸只做机械校验。

记录带图片 sha256：图一重画，旧记录即失效，堵住"换了图但记录还在"的绕过路径。

用法：
  python3 lib/scripts/check_figure_review.py            # 只校验记录（不花钱、不调用）
  python3 lib/scripts/check_figure_review.py --run      # 对缺记录/记录失效的图起独立复核
  python3 lib/scripts/check_figure_review.py --run --force   # 全部重核
  python3 lib/scripts/check_figure_review.py --json     # 机器可读

退出码：0 = 每张图都有有效记录且结论为放行；1 = 有缺记录、记录失效或判定重画的图。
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

_CODEX_LEGACY = str(Path.home() / (".nvm/versions/node/v24.12.0/lib/node_modules"
                                   "/@openai/codex/bin/codex.js"))


def codex_fail_reason(rc: int, stderr: str) -> str:
    """调用失败时把 codex 自己的 ERROR 行带出来——额度用完、未登录与断网的处置完全不同，
    只报「退出码 1」会让人以为是稿子或提示词的问题。"""
    errs = [ln.strip() for ln in (stderr or "").splitlines() if ln.strip().startswith("ERROR")]
    tail = errs[-1][:200] if errs else ""
    hint = "（额度用完：等额度恢复后重跑 --run，失败记录会自动重试）" if "credits" in tail.lower() else ""
    return f"codex 调用失败（退出码 {rc}）" + (f"：{tail}{hint}" if tail else "")


def _codex_cmd() -> list[str]:
    """codex 的调用前缀。写死 node 版本号的路径，node 一升级本闸就整个哑掉、
    且报出来的是「第 1 问未按格式作答」这种与真因无关的话。按序找：
    环境变量 CODEX_BIN → PATH 上的 codex → 旧的固定路径。"""
    import os
    import shutil
    env = os.environ.get("CODEX_BIN")
    if env and Path(env).exists():
        return ["node", env] if env.endswith(".js") else [env]
    exe = shutil.which("codex")
    if exe:
        return [exe]
    if Path(_CODEX_LEGACY).exists():
        return ["node", _CODEX_LEGACY]
    raise SystemExit("❌ 找不到 codex：装 `npm i -g @openai/codex`，或用环境变量 CODEX_BIN 指给本闸")
RECORD = "素材库/AI生图/审图记录.json"
ASSET_RE = re.compile(r"\[IMAGE_ASSET:\s*([^|\]]+?)\s*\|\s*([^\]]+?)\s*\]")

# 逐条判据：措辞一律让「是」＝合格，便于机械校验；模型只能答 是/否/不适用
QUESTIONS = [
    ("横版", "这张图是横版吗（宽大于高）"),
    ("箭头落框", "每一条**连接**箭头都连到了某个框或构件吗（没有指向空白、没有走出图外）。"
              "**流向指示箭头不在此列**——管路图、剖视图里标注介质流向的箭头按惯例就画在通道中间、"
              "指向开阔处或图外，那是它的正常画法，不算指向空白，答是"),
    ("无绕过", "有没有哪条连线绕过了中间环节，使得**同一股物料或同一条流程**本应依次经过的框"
              "被一条直连线跳过（判断框被主链直连绕过、支路直连到输出等，都算有）；没有则答是。"
              "**分流不算绕过**——一股物料在某处分成两支、各支分别去往各自的去向，"
              "或并联的两台设备各自把产物送到同一终点，都是正常拓扑，答是"),
    ("无错字", "图上的文字有没有错字、乱码或断词；没有则答是"),
    ("数值一致", "图上标注的数值与所给正文片段逐个一致吗（正文片段里没有的数值不算错，"
                "若图上无数值则答不适用）"),
    ("次序一致", "多组同类元素（柱、点、线段）的高低长短次序与正文所述一致吗"
                "（图上无可比元素则答不适用）。**只看肉眼可辨的次序**："
                "两个元素的差值不足坐标轴跨度的百分之二、且图上已各自标出准确数值的，"
                "即便画反也答是——那种差别读图的人本来就是看标注而不是看高低"),
    ("无自造名", "图上有没有出现所给正文片段里没有的模块名、字段名或指标名；没有则答是"),
    # 图改了、引出句没跟着改，是只有同时看得见图和那一句话才查得出的错位。实测踩过：
    # 一张「分解前后隐含报价对照」因正文给不出逐日数值，改画成「策略加成与备用裕度序列」，
    # 图名跟着改了，引出句还在说「分解前的隐含报价历史序列……的对照如下图所示」，
    # 其余七问全是「是」、所有机械闸全绿，读者却会对着图找一条根本没画的曲线。
    ("引出句一致", "上面单独给出的「引出句」说这张图画的是什么——图上**实际画的主体内容**与它说的"
                  "是同一件事吗。只看主体对不对得上：引出句说的对象、曲线或流程，图上要找得到；"
                  "图上多画了辅助元素、或引出句说得比图概括，都不算不一致，答是。"
                  "引出句点名的主体在图上根本没有、或图的主体是引出句完全没提的另一件事，才答否"
                  "（未给出引出句则答不适用）"),
]

PROMPT_HEAD = """你在做专利附图的独立质检。你没有参与这张图的绘制，也不必顾及任何进度。
只看图，逐条回答下面 {n} 个问题，每条一行，格式严格为：

Q<编号>: 是|否|不适用 —— 一句依据

最后单独一行给结论，格式严格为：

结论: 放行|重画

判定口径：**只拦硬伤，瑕疵一律放行**。硬伤＝会让读图的人得出错误结论的问题。
尺寸比例不精确、点位略偏、条宽间距不匀、引线绕行、标注偏挤、字号线宽不齐，
这些一律算瑕疵，答「是」。任何一条答「否」，结论就必须是「重画」。

图名：{cap}

引出句（正文里紧挨在这张图前面、把读者引向它的那一句）：
{lead}

正文片段（判断数值、名称、次序是否一致的唯一依据）：
{ctx}

问题：
{qs}
"""


def _ref_digest(fig: dict) -> str:
    """图名与引出句的摘要。图片字节没变、但正文把引出句或图名改了，旧的「引出句一致」结论
    就不再成立。只绑这两样、不绑整段正文：正文任何一处改字都让全部图重核，代价与收益不成比例。"""
    return hashlib.sha256((fig.get("图名", "") + "\n" + (fig.get("引出句") or "")).encode("utf-8")).hexdigest()[:12]


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def _drafts() -> list[Path]:
    d = DATA_ROOT / "草稿"
    return sorted(p for p in d.glob("*.md") if not p.name.startswith("00_")) if d.is_dir() else []


_SECTION_H = re.compile(r"^###\s")


def _context(lines: list[str], idx: int, cap: int = 24000) -> str:
    """取图所在的**整个 5.x 节**作为判读依据；章级图（不在任何节内）取整章。

    这个窗口开小了两次，两次都让复核方判了「图上出现正文没有的名称」而把好图打回：
    一次是只取标记前后各 6 行，图上引出的「摆动幅度」写在同节的下一个小点里；
    一次是章级路线图坐在 5.1 之前，只截到章引言，而图上的「指数与空载标定」
    「适用区间」分散在 5.2 各小点中。**证据给不全，复核方只能误判**——
    这是闸自己的毛病，不是图的毛病。

    口径因而按图的层级定：小节图对着它所在的节判，章级总览图对着整章判。
    """
    lo, hi = None, len(lines)
    for j in range(idx, -1, -1):
        if _SECTION_H.match(lines[j]):
            lo = j
            break
    if lo is None:          # 章引言里的总览图 → 整章都是它的证据
        return "\n".join(s.strip() for s in lines
                         if s.strip() and not s.strip().startswith("[IMAGE"))[:cap]
    for j in range(idx + 1, len(lines)):
        if _SECTION_H.match(lines[j]):
            hi = j
            break
    out = [s.strip() for s in lines[lo:hi]
           if s.strip() and not s.strip().startswith("[IMAGE")]
    return "\n".join(out)[:cap]


_PILLAR_RE = re.compile(r"\[(P\d+)\]")


def _section_head(lines: list[str], idx: int) -> str:
    """图所在节的标题行（找不到则空串）。"""
    for j in range(idx, -1, -1):
        if _SECTION_H.match(lines[j]):
            return lines[j]
    return ""


def _same_pillar_sections(pillar: str, skip: Path) -> str:
    """其它章里挂同一个支柱锚的节全文——按支柱把 5↔6 接起来。

    第三次栽在证据窗上：第 6 章的实施例图画的是第 5 章定义的构件（配氨总管、
    节流环、闭锁阀），只把第 6.n 节喂给复核方，它当然判「图上出现正文没有的名称」。
    实施例图与技术方案节本就同属一个支柱——`支柱贯通闸` 已经保证 5.n 与 6.n 同序，
    这里直接用同一个锚把两边接上，图文一致才判得准。
    """
    out = []
    for p in _drafts():
        if p == skip:
            continue
        lines = p.read_text(encoding="utf-8").split("\n")
        keep, hit = [], False
        for ln in lines:
            if _SECTION_H.match(ln):
                hit = ("[%s]" % pillar) in ln
            if hit and ln.strip() and not ln.strip().startswith("[IMAGE"):
                keep.append(ln.strip())
        if keep:
            out.append("\n".join(keep))
    return "\n".join(out)


def _lead_in(lines: list[str], idx: int) -> str:
    """图标记前最近的一段正文里，含「如下图/如图/见下图」的那一句；找不到就取该段末句。"""
    for back in range(idx - 1, -1, -1):
        t = lines[back].strip()
        if not t:
            continue                    # 空行不消耗额度：隔了几行空白的引出句照样要递给复核者
        if t.startswith("#"):
            return ""                   # 回溯不跨标题
        if t.startswith(("|", "[", ">")):
            continue
        sents = [x for x in re.split(r"(?<=[。！？])", t) if x.strip()]
        for x in reversed(sents):
            if re.search(r"如下图|如图|见下图|下图为", x):
                return x.strip()
        return sents[-1].strip() if sents else ""
    return ""


def collect() -> list[dict]:
    figs = []
    for p in _drafts():
        lines = p.read_text(encoding="utf-8").split("\n")
        for i, raw in enumerate(lines):
            m = ASSET_RE.search(raw)
            if not m:
                continue
            rel = m.group(1).strip()
            ctx = _context(lines, i)
            pm = _PILLAR_RE.search(_section_head(lines, i))
            if pm:
                extra = _same_pillar_sections(pm.group(1), p)
                if extra:
                    ctx = (ctx + "\n\n" + extra)[:24000]
            figs.append({"章": p.name, "资产": rel, "图名": m.group(2).strip(),
                         "路径": DATA_ROOT / rel, "正文": ctx, "引出句": _lead_in(lines, i)})
    return figs


def _load() -> dict:
    f = DATA_ROOT / RECORD
    if not f.is_file():
        return {"_说明": "配图复核记录：每张图一条，由独立上下文逐条判定，"
                        "sha256 变化即失效。生成命令 check_figure_review.py --run",
                "复核": {}}
    return json.loads(f.read_text(encoding="utf-8"))


def _save(rec: dict) -> None:
    f = DATA_ROOT / RECORD
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")


def review_one(fig: dict) -> dict:
    qs = "\n".join("Q%d. %s" % (i + 1, q[1]) for i, q in enumerate(QUESTIONS))
    prompt = PROMPT_HEAD.format(n=len(QUESTIONS), cap=fig["图名"], ctx=fig["正文"], qs=qs,
                                lead=fig.get("引出句") or "（未给出）")
    # `-i` 是变长参数，会把紧随其后的提示词也吃成图片路径 → 无提示词、转去读 stdin、
    # 空输入直接退出。必须用 `--` 把图片列表与提示词分开。
    r = subprocess.run(_codex_cmd() + ["exec", "-m", "gpt-5.5", "--skip-git-repo-check",
                                       "-i", str(fig["路径"]), "--", prompt],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=600)
    out = r.stdout
    rc = getattr(r, "returncode", 0) or 0
    if rc != 0:
        # 调用本身失败（未登录、断网、模型名失效）要照实报，别让下面的格式解析
        # 把它说成「第 1 问未按格式作答」
        return {"结论": "复核失败", "原因": codex_fail_reason(rc, getattr(r, "stderr", "") or ""),
                "原文": (getattr(r, "stderr", "") or "")[-600:]}
    per, why = {}, []
    for i, (key, _) in enumerate(QUESTIONS, 1):
        # 答案后面必须是分隔符或行尾。宽松匹配会把「是非不明」读成「是」、
        # 把「放行不了」读成「放行」——闸门的放行结论不能建立在前缀巧合上。
        ms = re.findall(r"^\W*Q%d\s*[:：]\s*\**(是|否|不适用)\**\s*(?:[—\-–:：，,。；;]+\s*(.*))?$" % i,
                        out, flags=re.M)
        if len({a for a, _ in ms}) > 1:
            return {"结论": "复核失败", "原因": "第 %d 问给了相互矛盾的多个答案" % i, "原文": out[-600:]}
        m = re.search(r"^\W*Q%d\s*[:：]\s*\**(是|否|不适用)\**\s*(?:[—\-–:：，,。；;]+\s*(.*))?$" % i,
                      out, flags=re.M)
        if not m:
            return {"结论": "复核失败", "原因": "第 %d 问未按格式作答" % i, "原文": out[-600:]}
        per[key] = m.group(1)
        why.append("Q%d %s：%s" % (i, key, (m.group(2) or "").strip()[:120]))
    m = re.search(r"^\W*结论\s*[:：]\s*\**(放行|重画)\**\s*[。.]?\s*$", out, flags=re.M)
    if not m:
        return {"结论": "复核失败", "原因": "未给出结论行", "原文": out[-600:]}
    concl = m.group(1)
    if any(v == "否" for v in per.values()) and concl == "放行":
        concl = "重画"  # 自相矛盾一律从严
    return {"逐条": per, "结论": concl, "依据": why}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="配图复核闸")
    ap.add_argument("--run", action="store_true", help="对缺记录或记录失效的图起独立复核")
    ap.add_argument("--force", action="store_true", help="配合 --run：全部重核")
    ap.add_argument("--only", default="", help="配合 --run：只核文件名含该串的图（改了闸就别重烧全部）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    figs = collect()
    if not figs:
        if a.json:
            print(json.dumps({"图数": 0, "不通过": []}, ensure_ascii=False))
        else:
            print("⚠️  草稿里没有 [IMAGE_ASSET:] 成图，跳过配图复核闸")
        return 0
    rec = _load()
    book = rec.setdefault("复核", {})

    if a.run:
        for f in figs:
            key = Path(f["资产"]).name
            if not f["路径"].is_file() or (a.only and a.only not in key):
                continue
            h = _sha(f["路径"])
            old = book.get(key)
            # 上次调用本身没跑成（断网、额度用尽、格式没对上）不是复核结论：不重跑的话，
            # 这条失败记录会被当成有效记录反复打印，--run 永远不再调用——实测额度恢复后
            # 连跑五次都只是在复读上一次的「out of credits」。
            if old and old.get("sha256") == h and not a.force \
                    and old.get("引用摘要") in (None, _ref_digest(f)) \
                    and old.get("结论") != "复核失败":
                continue
            print("· 独立复核 %s …" % key, flush=True, file=sys.stderr if a.json else sys.stdout)
            got = review_one(f)
            got.update({"图名": f["图名"], "sha256": h, "引用摘要": _ref_digest(f), "复核方式": "codex gpt-5.5 独立上下文",
                        "时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
            book[key] = got
        _save(rec)

    bad = []
    for f in figs:
        key = Path(f["资产"]).name
        if not f["路径"].is_file():
            bad.append((key, "资产文件不存在"))
            continue
        r = book.get(key)
        if not r:
            bad.append((key, "无复核记录——加 --run 起一次独立复核"))
            continue
        if r.get("sha256") != _sha(f["路径"]):
            bad.append((key, "图已重画，旧记录失效——须重核"))
            continue
        # 旧记录没有「引用摘要」字段——不作废（历史项目不该因加字段集体翻红）；有则必须对得上
        if r.get("引用摘要") not in (None, _ref_digest(f)):
            bad.append((key, "图名或引出句在复核之后改过，「引出句一致」的结论失效——须重核"))
            continue
        if r.get("结论") != "放行":
            miss = [k for k, v in (r.get("逐条") or {}).items() if v == "否"]
            bad.append((key, "%s（%s）" % (r.get("结论"),
                                          "、".join(miss) or r.get("原因", "见记录"))))

    if a.json:
        print(json.dumps({"图数": len(figs), "不通过": [{"图": k, "问题": v} for k, v in bad]},
                         ensure_ascii=False, indent=1))
    elif bad:
        print("❌ 配图复核闸未通过：%d/%d 张图有问题" % (len(bad), len(figs)))
        for k, v in bad:
            print("  · %s：%s" % (k, v))
            # 打出**答「否」的那几条**的理由。此前这里按 `"：否" in line` 筛，而依据行的
            # 格式是「Qn 键：理由」、并不含是/否二字，筛不中，只剩写死的 Q2/Q3 被打出来
            # ——判重画的真因（比如「次序一致」）恰恰看不到，只能盲改提示词重画。
            r = book.get(k) or {}
            failed = {key for key, val in (r.get("逐条") or {}).items() if val == "否"}
            for line in r.get("依据") or []:
                m = re.match(r"Q\d+\s+([^：:]+)[：:]", line)
                if m and m.group(1).strip() in failed:
                    print("      ✗ %s" % line)
            if r.get("结论") == "复核失败" and r.get("原文"):
                print("      原文尾部：%s" % r["原文"][-200:].replace("\n", " "))
    else:
        print("✅ 配图复核闸通过：%d 张图均有独立上下文的逐条复核记录且结论为放行" % len(figs))
        # 判据加了新问，旧记录不作废（否则历史项目全部要重烧一遍），但要让人知道有这回事
        keys = {k for k, _ in QUESTIONS}
        stale = [Path(f["资产"]).name for f in figs
                 if keys - set((book.get(Path(f["资产"]).name) or {}).get("逐条") or {})]
        if stale:
            print("   ℹ️  其中 %d 张的记录早于新增判据（%s）——要补核就 --run --force" % (
                len(stale), "、".join(sorted(keys - set((book.get(stale[0]) or {}).get("逐条") or {})))))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
