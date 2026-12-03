#!/usr/bin/env python3
"""S5 合规闸：拿 config/项目约束.json 核对成稿（md 或最终 DOCX），按约束类型分判据出违规。

为什么要它（重构路径A·止血）：约束提取(extract_constraints)把硬约束建成事实源后，必须有闸在
交付前扫成稿——否则约束提了没人核，等于没提。本闸直接对最终交付物判：
  · forbidden(禁止项)  —— 禁止对象是否被正文/标题/图名以【肯定关系】使用（AI/南网云/物联网…）；
                          否定句、点对点摘招标原文不计违规。这是能抓"加了 agent"的关键判据。
  · schedule(进度)     —— 成稿进度是否覆盖规范书全部阶段的时间锚点（阶段数/起止年份）。
  · tech_stack(required)—— 强制栈是否以肯定关系出现（采用/部署/基于…）。
  · metric(硬指标)     —— 指标是否被响应（出现指标关键量）。
命中 forbidden 违规 → 阻断（exit 2）；其余缺失 → 警告。

用法：
  python3 lib/scripts/check_compliance.py                       # 核当前项目 草稿/*.md + 输出/*.docx
  python3 lib/scripts/check_compliance.py --target 路径.md      # 指定成稿
  python3 lib/scripts/check_compliance.py --final               # 终稿门禁：警告也升为阻断
"""
from __future__ import annotations
import argparse
import json
import re
import sys
import zipfile
from pathlib import Path

import sys as _s
_s.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa

# 禁止对象【不写死】：具体禁止词来自招标+规范书抽出的 config/项目约束.json，机制不认识任何某标专有词。
# 下表仅是【通用语言别名】（跨行业缩写常识，如 AI=人工智能），只用于扩展探测词、绝不作"能否自动核"的闸。
# 接新标不改此表——换成禁"区块链/区域云/某中台"，靠对象串本身即可自动核，无须在此登记。
GENERIC_ALIAS = {
    "人工智能": ["AI", "智能体", "agent", "Agent", "大模型", "机器学习", "深度学习"],
    "物联网": ["IoT"],
}
# 前导动词 / 尾缀范畴词（通用，剥掉取核心对象串）——使"使用区块链"→"区块链"、"南网云交互"→"南网云"。
_OBJ_LEAD = re.compile(r"^(使用|采用|接入|引入|涉及|对接|集成|调用|建设|包含|新增|部署|依赖|基于|构建|进行|开展|通过|以)+")
_OBJ_TAIL = re.compile(r"(交互|对接|接入|集成|部署|调用|使用|平台|功能|服务|系统|技术|模块|能力|方式|机制)+$")
# 泛词：剥到只剩这些高频词就【过剥了】，回退用更完整的对象串（防"业务系统"→"业务"误伤"业务流程"）。
_GENERIC = {"业务", "信息", "数据", "系统", "管理", "平台", "服务", "功能", "技术", "项目",
            "内容", "接口", "应用", "网络", "安全", "运行", "模块", "能力", "方案"}


def object_core(obj: str | None) -> str:
    """禁止对象串 → 核心对象（剥前导动词+尾缀范畴词）。'人工智能平台'→'人工智能'、
    '使用区块链'→'区块链'、'南网云交互'→'南网云'。但剥到泛词/≤2字则回退不剥（防过剥误伤）。"""
    if not obj:
        return ""
    s = obj.strip("：: 的（）()")
    s2 = _OBJ_LEAD.sub("", s) or s
    core = _OBJ_TAIL.sub("", s2) or s2
    core = core.strip()
    if len(core) <= 2 or core in _GENERIC:   # 过剥 → 回退到剥尾缀前（保留实体原文）
        return s2.strip()
    return core


def detection_terms(obj: str | None) -> list[str]:
    """禁止对象 → 正文探测词 = 对象核心串本身 + 通用别名扩展。
    任何对象都可自动核（不再靠写死白名单决定能不能核）；换标只换约束、机制不动。"""
    core = object_core(obj)
    if not core:
        return []
    terms = {core}
    if obj:
        terms.add(obj.strip())
    for concept, aliases in GENERIC_ALIAS.items():
        if concept in core or core in concept:
            terms.add(concept)
            terms.update(aliases)
    return [t for t in terms if len(t) >= 2 or t == "AI"]
REMOVE = re.compile(r"改为|不再|删除|替换|去除|清除|避免|不含|不使用|不采用|去掉|移除|改成|去[^，。；]{0,8}要素|去[^，。；]{0,8}提法")
# 否定+接入类动词模式：词前出现"不…接入/涉及/采用…"即视为否定该禁止对象（比固定字窗更准，
# 容纳"不主动接入任何外部人工智能""不得通过外部服务方式接入人工智能"这类长否定，而
# "采用人工智能…且不改变业务流程"因'不'在词后、不匹配、仍判违规）。
NEG_ACCESS = re.compile(r"[不未无勿][^，。；、]{0,18}?(接入|涉及|采用|使用|调用|集成|部署|交互|对接|引入|新增|建设|包含|依赖|基于|构建)")


def _norm_nl(text: str) -> str:
    """跨行归一化：把段内换行并成一行（不动标题/标记行），捕获跨行拆分的违规。"""
    return re.sub(r"\n(?![#\[|>])", "", text)


def load_constraints() -> dict:
    f = DATA_ROOT / "config" / "项目约束.json"
    if not f.exists():
        return {}
    return json.loads(f.read_text(encoding="utf-8"))


def read_target_text(target: Path) -> tuple[str, list[str]]:
    """返回 (全文, 行列表)。docx 抽段落文本，md 直读。"""
    if target.suffix == ".docx":
        try:
            with zipfile.ZipFile(target) as z:
                xml = z.read("word/document.xml").decode("utf-8", "ignore")
            txt = re.sub(r"<[^>]+>", "", re.sub(r"</w:p>", "\n", xml))
            lines = [l.strip() for l in txt.split("\n")]
            return "\n".join(lines), lines
        except Exception:
            return "", []
    t = target.read_text(encoding="utf-8")
    return t, t.split("\n")


def forbidden_object(value: str) -> str | None:
    """从禁止项 value 里取禁止对象串（不涉及/不接入/禁止 后面的名词短语）。"""
    m = re.search(r"(不涉及|不接入|不得|禁止|不允许|严禁|不进行|无需)(.+)", value)
    return m.group(2).strip("：: 的") if m else None


def _forbidden_objs(cons: list) -> list[str]:
    """所有禁止约束的对象串（原子化后每条一个对象）。优先用 subject，回落从 value 解析。"""
    objs, seen = [], set()
    for c in cons:
        if c.get("modality") == "forbidden":
            obj = (c.get("subject") or "").strip() or forbidden_object(c.get("value", ""))
            if obj and obj not in seen:
                seen.add(obj)
                objs.append(obj)
    return objs


def _clause(s2: str, start: int, end: int) -> str:
    left = max(s2.rfind(ch, 0, start) for ch in "。；，、：")
    cands = [r for r in (s2.find(ch, end) for ch in "。；，、：") if r != -1]
    right = min(cands) if cands else len(s2)
    return s2[left + 1:right]


def _clause_before(s2: str, start: int) -> str:
    """词所在子句里、词之前的那段文本（否定动词模式只在词前找）。"""
    left = max(s2.rfind(ch, 0, start) for ch in "。；，、：")
    return s2[left + 1:start]


# 命中词紧前即否定（"不更换项目经理""不擅自变更功能范围"）——禁止对象自带动作时 NEG_ACCESS 的动词表覆盖不到。
NEG_DIRECT = re.compile(r"(?:不得|不会|不予|严禁|禁止|绝不|不|未|勿|无)(?:擅自|随意|私自|任意)?$")


def _quote_clauses(cons: list) -> list[str]:
    """禁止约束的招标原句（按。；切分、≥12字）——成稿逐字摘录招标原文（点对点"招标要求"）不算违规。"""
    out = set()
    for c in cons:
        if c.get("modality") == "forbidden":
            for s in re.split(r"[。；\n]", c.get("quote") or ""):
                s = re.sub(r"^\s*\d+[.、．]\s*", "", s).strip()
                if len(s) >= 12:
                    out.add(s)
    return list(out)


def check_forbidden(cons: list, lines: list[str]) -> list[tuple]:
    """返回 [(禁止对象, 命中词, 行号, 行文)]。约束驱动（每条 forbidden 按对象串+通用别名派生探测词，
    不靠写死白名单），否定/去除子句、逐字摘录招标原句不计；跨行拆分兜底。"""
    auto: dict[str, list] = {}
    for obj in _forbidden_objs(cons):
        terms = detection_terms(obj)
        if terms:
            auto[object_core(obj)] = terms
    quotes = _quote_clauses(cons)
    lines = ["" if any(q in ln for q in quotes) else ln for ln in lines]
    text = "\n".join(lines)
    norm = _norm_nl(text)
    hits = []
    for key, terms in auto.items():
        pat = re.compile("|".join(re.escape(t) for t in terms))
        found = False
        for i, line in enumerate(lines, 1):
            s2 = line.replace("AI生图", "").replace("AI图片", "")
            for m in pat.finditer(s2):
                # 豁免：①词前"否定+接入类动词"(不…接入…AI)②子句含去除/元讨论词。
                # "采用AI…且不改变业务流程"因'不'在词后、不构成"不…接入AI"，仍判违规。
                before = _clause_before(s2, m.start())
                if NEG_ACCESS.search(before) or NEG_DIRECT.search(before) \
                        or REMOVE.search(_clause(s2, m.start(), m.end())):
                    continue
                hits.append((key, m.group(0), i, line.strip()[:70]))
                found = True
                break
            if found:
                break
        if not found:  # 跨行兜底
            n2 = norm.replace("AI生图", "").replace("AI图片", "")
            for m in pat.finditer(n2):
                before = _clause_before(n2, m.start())
                if NEG_ACCESS.search(before) or NEG_DIRECT.search(before) \
                        or REMOVE.search(_clause(n2, m.start(), m.end())):
                    continue
                hits.append((key, m.group(0) + "(跨行)", 0, _clause(n2, m.start(), m.end())[:70]))
                break
    return hits


def manual_forbidden(cons: list) -> list[tuple]:
    """无法派生有效探测词的禁止项（对象太短/空）→ 需人工核。返回 [(对象, 原文)]。
    对象驱动后绝大多数可自动核，此列表通常为空。"""
    out, seen = [], set()
    for c in cons:
        if c.get("modality") == "forbidden":
            obj = (c.get("subject") or "").strip() or forbidden_object(c.get("value", ""))
            if obj and not detection_terms(obj) and obj not in seen:
                seen.add(obj)
                out.append((obj, c.get("quote", c.get("value", ""))))
    return out


def request_conflict(cons: list, request: str) -> list[tuple]:
    """用户新需求 vs 禁止项：返回 [(禁止对象, 规范书原文)]。对象串+通用别名命中即冲突。"""
    quote_by_obj = {}
    for c in cons:
        if c.get("modality") == "forbidden":
            obj = (c.get("subject") or "").strip() or forbidden_object(c.get("value", ""))
            if obj:
                quote_by_obj.setdefault(object_core(obj), c.get("quote", c.get("value", "")))
    out = []
    for obj in _forbidden_objs(cons):
        core = object_core(obj)
        if any(t in request for t in detection_terms(obj)):
            out.append((core, quote_by_obj.get(core, "")))
    # 去重（多个原对象归到同一核心时只报一次）
    seen, uniq = set(), []
    for core, q in out:
        if core not in seen:
            seen.add(core); uniq.append((core, q))
    return uniq


def check_schedule(cons: list, text: str) -> list[str]:
    """结构匹配：阶段数 + 各阶段起止端点 + 内容锚点，不只比年份（堵'26周蒙个年份就过'）。"""
    sched = [c for c in cons if "schedule" in c.get("category", [])]
    if not sched:
        return []
    n_stage = len(sched)
    endpoints, anchors = set(), set()
    for c in sched:
        for d in (c.get("time_range") or []):
            if d and d != "合同签订日":
                endpoints.add(d)
        anchors.update(c.get("anchors", []))
    ep_hit = [d for d in endpoints if d in text]
    an_hit = [a for a in anchors if a in text]
    draft_stages = len(set(re.findall(r"阶段[一二三四五六七八九十]|第[一二三四五六七八九十]阶段|第\s*\d+\s*阶段|阶段\s*\d+", text)))
    warns = []
    if endpoints and len(ep_hit) < max(2, len(endpoints) * 0.6):
        warns.append(f"进度未照规范书排期：规范书阶段起止端点 {len(endpoints)} 个，成稿仅覆盖 {len(ep_hit)} 个（应含各阶段起止日期）")
    if draft_stages < n_stage:  # 含成稿完全没有阶段结构(0)的情形
        warns.append(f"进度阶段数不符：规范书 {n_stage} 阶段，成稿仅见 {draft_stages} 个阶段结构")
    if anchors and len(an_hit) < len(anchors) * 0.6:
        miss = [a for a in anchors if a not in text][:6]
        warns.append(f"进度内容锚点缺失：{miss}（各阶段模块/里程碑未充分对应）")
    return warns


_METRIC_UNIT = r"(个|条|种|秒|min|s|小时|h|%|次|GW|MW|MWh|kV|节点|并发|分钟|台|万|亿|路|项|人|天|年|月)"
_METRIC_PAIR = re.compile(r"([≥≤<>＜＞])=?\s*(\d[\d.]*)\s*" + _METRIC_UNIT + r"?")


# 方向词：上界(≤类)要求正文别说"超过N"，下界(≥类)要求别说"少于N"（P1-7 方向校验）。
_DIR_UP = re.compile(r"超过|大于|多于|高于|超出|以上|不少于|不低于|不小于|至少|≥|>")     # 表"更大/达到"
_DIR_DOWN = re.compile(r"少于|低于|小于|不足|不到|以下|不超过|不高于|不大于|最多|≤|<")   # 表"更小/不超"


def check_metrics(cons: list, text: str) -> list[str]:
    """硬指标核验：指标数值【与单位邻近共现】+【方向一致】才算响应——
    堵"别处随便一个 3000 就算过"，也堵"响应时间超过3秒"冒充"≤3秒"（P1-7）。"""
    warns = []
    for c in cons:
        if "metric" not in c.get("category", []):
            continue
        miss = []
        seen = set()
        for m in _METRIC_PAIR.finditer(c.get("value", "")):
            comp, num, unit = m.group(1), m.group(2), m.group(3)
            if num in seen:
                continue
            seen.add(num)
            # 约束方向：匹配到的比较符（≤/<=上界，≥/>=下界）
            is_upper = comp in ("≤", "<", "＜")
            is_lower = comp in ("≥", ">", "＞")
            # 正文里 num(+unit) 的出现位置
            pat = re.escape(num) + (r"[^0-9]{0,3}?" + re.escape(unit) if unit else "")
            dm = re.search(pat, text)
            if not dm:
                miss.append(num + (unit or "")); continue
            ctx = text[max(0, dm.start() - 10):dm.start()]   # 数值前 10 字判方向
            if is_upper and _DIR_UP.search(ctx) and not _DIR_DOWN.search(ctx):
                miss.append(num + (unit or "") + "(方向反:上界却写超过)")
            elif is_lower and _DIR_DOWN.search(ctx) and not _DIR_UP.search(ctx):
                miss.append(num + (unit or "") + "(方向反:下界却写少于)")
        if miss:
            warns.append(f"硬指标未见响应：{c.get('value', '')[:46]}（{miss} 未共现/方向不符）")
    return warns


# 肯定采用谓词 / 排除性表述——required 须"肯定谓词+对象"，且所在句无排除词才算真响应（P1-7 修）。
_ADOPT = re.compile(r"采用|基于|部署|使用|选用|搭建|构建|采纳|引入|集成|依托|应用|运用|配置")
_EXCLUDE = re.compile(r"备选|可选|不纳入|暂不|不采用|不使用|不用|排除|放弃|去除|仅作|不实施|不在.{0,6}范围|除外|非必")


def _sentence_of(text: str, pos: int) -> str:
    left = max((text.rfind(ch, 0, pos) for ch in "。；\n"), default=-1)
    cands = [r for r in (text.find(ch, pos) for ch in "。；\n") if r != -1]
    right = min(cands) if cands else len(text)
    return text[left + 1:right]


def _positively_present(term: str, text: str) -> bool:
    """term 须在【肯定采用谓词】语境出现、且所在整句无排除性表述，才算真响应。
    '不采用达梦'/'达梦仅作备选，不纳入范围' 都不算（P1-7）。"""
    for m in re.finditer(re.escape(term), text):
        sent = _sentence_of(text, m.start())
        if _EXCLUDE.search(sent):
            continue                       # 整句含"备选/不纳入/不采用…" → 非响应
        left = max((text.rfind(ch, 0, m.start()) for ch in "。；，、\n"), default=-1)
        before = text[left + 1:m.start()]
        after = sent[sent.find(term) + len(term):] if term in sent else ""
        if re.search(r"[不未无勿非]|禁止|严禁|无需", before):
            continue                       # 词前直接否定
        if _ADOPT.search(before) or _ADOPT.search(after):
            return True                    # 肯定采用谓词在词前或词后（采用达梦/达梦…部署）
    return False


def check_required(cons: list, text: str) -> list[str]:
    """强制技术栈须【肯定使用】才算响应——'不采用达梦'含'达梦'但不算响应（P1-8）。"""
    warns = []
    for c in cons:
        if c.get("modality") == "required" and "tech_stack" in c.get("category", []):
            term = c.get("value", "")
            if term and not _positively_present(term, text):
                tail = "（有出现但均在否定语境）" if term in text else ""
                warns.append(f"强制技术栈缺响应：{term}{tail}")
    return warns


# 业务应用表 功能项/功能子项 的成稿覆盖不在此判——已并入 需求清单.md，
# 由既有 check_outline_coverage(模块) 与 verify_bid 必备功能清单 接管，避免平行栈。


def main() -> int:
    ap = argparse.ArgumentParser(description="S5 合规闸：约束 vs 成稿")
    ap.add_argument("--target", help="指定成稿(md/docx)")
    ap.add_argument("--final", action="store_true", help="终稿门禁：警告升阻断")
    ap.add_argument("--request", help="需求冲突检查：把用户新需求文本对照禁止项，冲突即提示（写作前用）")
    a = ap.parse_args()

    data = load_constraints()
    if not data:
        print("❌ 未找到 config/项目约束.json——先跑 extract_constraints.py（S0 约束建档）", file=sys.stderr)
        return 3
    cons = data.get("constraints", [])

    # 需求冲突模式：用户要"加 agent" 这类，写作前先撞禁止项
    if a.request:
        conflicts = request_conflict(cons, a.request)
        if conflicts:
            print("⛔ 需求与招标禁止项冲突：")
            for o, quote in conflicts:
                print(f"  · 需求涉及「{o}」，但规范书要求：{quote[:80]}")
            print("  建议：改确定性/合规表述再执行（如 AI/智能体 → 确定性模型编排与计算服务）。")
            return 2
        print("✅ 需求未撞禁止项")
        return 0

    # 目标成稿
    if a.target:
        targets = [Path(a.target) if Path(a.target).is_absolute() else DATA_ROOT / a.target]
    else:
        targets = sorted((DATA_ROOT / "草稿").glob("*.md")) + sorted((DATA_ROOT / "输出").glob("*.docx"))
        targets = [t for t in targets if "rendered" not in str(t) and "修改" not in str(t)]
    if not targets:
        print("⚠ 未找到成稿（草稿/*.md 或 输出/*.docx）")
        return 0

    hard_hits, warns = [], []
    corpus_parts = []
    for t in targets:
        text, lines = read_target_text(t)
        if not text:
            continue
        corpus_parts.append(text)
        # 禁止项【逐文件】：一处肯定使用即违规，须定位到具体文件/行。
        for o, term, ln, s in check_forbidden(cons, lines):
            hard_hits.append(f"【禁止项违规】{t.name}:{ln} 规范书禁「{o}」，成稿以肯定关系出现「{term}」：{s}")
    # 进度/技术栈/硬指标【按全交付语料聚合核一次】：进度只写在进度章、指标只在某章是正常结构，
    # 逐文件核会让其余每章都误报缺（P1-7）。故合并所有成稿文本后统一核，不逐文件重复告警。
    corpus = "\n".join(corpus_parts)
    if corpus:
        warns += check_schedule(cons, corpus)
        warns += check_required(cons, corpus)
        warns += check_metrics(cons, corpus)

    manual = manual_forbidden(cons)  # 无法自动核验的禁止项 → 需人工清零

    print(f"合规闸：约束 {len(cons)} 条 | 核 {len(targets)} 份成稿 | 自动核禁止项对象 {len(_forbidden_objs(cons))} 个 | 需人工禁止项 {len(manual)}")
    if hard_hits:
        print("\n❌ 禁止项违规（必须修复）：")
        for h in hard_hits:
            print("  " + h)
    if manual:
        print(f"\n🖐 需人工核对的禁止项（{len(manual)} 条，终稿前须逐条确认成稿无违反）：")
        for obj, q in manual[:12]:
            print(f"  · 禁「{obj}」：{q[:70]}")
        if len(manual) > 12:
            print(f"  …另 {len(manual)-12} 条")
    if warns:
        print("\n⚠ 警告：")
        for w in warns:
            print("  " + w)
    if not hard_hits and not warns and not manual:
        print("✅ 未发现禁止项违规与进度/技术栈/指标缺失")

    # 禁止项违规恒阻断；--final 时警告与"需人工未清零"也升阻断
    if hard_hits or (a.final and (warns or manual)):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
