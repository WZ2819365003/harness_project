#!/usr/bin/env python3
"""材料审计：把「招标要求」与「投标响应」摆到一起，做 5 维硬核对。

审计对象全部是 md/文本层材料（招标文件、技术规范书/用户需求书、config/需求清单、
config/大纲、草稿技术标与点对点应答），**不改任何内容**，只产出 `输出/审计报告.md` + 退出码。

5 维（与 skills/材料审计 对应）：
  1. 废标项：招标文件里"否决投标/废标/初步评审/资格"条款逐条摊开，供人工确认是否规避/满足。
  2. 响应完整性：需求清单模块 + 规范书要求句 → 是否在技术标或点对点里有落点（有要求无响应=漏项）。
  3. 关键技术参数：工期/质保/性能/交付数量等"数字+单位"硬参数 → 是否在响应里出现（缺=未响应）。
  4. 大纲/评分表覆盖：config 评分项标题/评分子项 → 是否在大纲与技术标标题里显式点题。
  5. 功能偏离：响应里是否出现"偏离/不满足/部分满足"未加解释；每个需求模块是否都被响应到。

机制层通用、行业无关：只读 config 与 inputs，不含任何行业词。

用法：python3 lib/scripts/audit_materials.py [--min-fatal 0]
"""
from __future__ import annotations
import re
import sys
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # 活动项目根

CONFIG = DATA_ROOT / "config"
INPUTS = DATA_ROOT / "inputs"
DRAFTS = DATA_ROOT / "草稿"
OUT = DATA_ROOT / "输出"


# ---------- 文本抽取 ----------
def read_docx(p: Path) -> str:
    try:
        import docx
    except ImportError:
        return ""
    try:
        d = docx.Document(str(p))
        parts = [para.text for para in d.paragraphs]
        for t in d.tables:
            for row in t.rows:
                parts.append("\t".join(c.text for c in row.cells))
        return "\n".join(parts)
    except Exception:
        return ""


def read_any(p: Path) -> str:
    if p.suffix.lower() == ".docx":
        return read_docx(p)
    if p.suffix.lower() in (".md", ".txt"):
        try:
            return p.read_text(encoding="utf-8")
        except Exception:
            return ""
    return ""  # pdf/doc 需先转文本，跳过


def gather(folder: Path) -> str:
    if not folder.exists():
        return ""
    return "\n".join(read_any(p) for p in sorted(folder.iterdir()) if p.is_file())


def lines_of(text: str) -> list[str]:
    return [l.strip() for l in text.splitlines() if l.strip()]


# ---------- 载入材料 ----------
def load():
    tender = gather(INPUTS / "招标文件")
    spec = gather(INPUTS / "技术规范书")
    reqlist = read_any(CONFIG / "需求清单.md")
    outline = read_any(CONFIG / "大纲.md")
    cfg = {}
    cf = CONFIG / "项目配置.json"
    if cf.exists():
        try:
            cfg = json.loads(cf.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}
    # 响应语料 = 全部草稿（技术标 + 点对点 + 其他）
    resp = ""
    if DRAFTS.exists():
        resp = "\n".join(read_any(p) for p in sorted(DRAFTS.glob("*.md")))
    return tender, spec, reqlist, outline, cfg, resp


# ---------- 5 维审计 ----------
FATAL_KW = ["否决投标", "否决其投标", "废标", "作废", "无效投标", "不予受理",
            "初步评审", "资格性审查", "实质性响应", "实质性要求", "不得低于", "不得高于",
            "视为放弃", "取消中标", "投标无效"]

# "数字+单位" 硬技术参数（工期/质保/性能/交付/安全）——刻意排除商务噪声：
# 万元/元/报价%/GB\T标准号 属商务或引用标准，不在技术响应审计范围。
PARAM_RE = re.compile(
    r"(?:[≤≥<>]=?\s*)?\d+(?:\.\d+)?\s*"
    r"(?:日历天|工作日|个月|个工作日|人月|周|小时|分钟|毫秒|ms|"
    r"Mbps|MW|kW|kV|kVA|IP\d{2}|S级)"
)
# 可用率/时延/丢包等带比较号的性能句（≥99.97%、≤500ms、≤0.5%）
PERF_RE = re.compile(r"[≤≥<>]=?\s*\d+(?:\.\d+)?\s*(?:%|ms|毫秒|秒|Mbps|M(?![a-zA-Z]))")
SEC_RE = re.compile(r"等保[^，。；\s]{0,4}级")


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s)


def contains(corpus: str, token: str) -> bool:
    return norm(token) in norm(corpus)


def audit_1_fatal(tender: str):
    hits = []
    for l in lines_of(tender):
        if any(k in l for k in FATAL_KW) and len(l) < 200:
            hits.append(l[:120])
    # 去重、限量
    seen, uniq = set(), []
    for h in hits:
        k = norm(h)[:40]
        if k in seen:
            continue
        seen.add(k)
        uniq.append(h)
    return uniq


def audit_2_completeness(reqlist: str, resp: str):
    """精确核对：需求清单模块是否都在响应里有落点。模块名是人工整理的规范短语，
    匹配可靠，missing 记 ❌。规范书整句的模糊抽取噪声太大，不做 ❌，交给点对点逐条兜底。"""
    missing = []
    for m in re.findall(r"^##\s*模块[·:：]\s*(.+)$", reqlist, re.M):
        name = m.strip()
        if name and not contains(resp, name):
            missing.append(("模块", name))
    return missing


def audit_3_params(tender: str, spec: str, resp: str):
    src = tender + "\n" + spec
    params = set()
    for l in lines_of(src):
        for m in PARAM_RE.findall(l):
            params.add(m.strip())
        for m in PERF_RE.findall(l):
            params.add(m.strip())
        for m in SEC_RE.findall(l):
            params.add(m.strip())
    hard = sorted(params)
    missing = [p for p in hard if not contains(resp, p)]
    return hard, missing


def _all_scoring_titles(cfg: dict) -> set[str]:
    """仅评分项标题（投标人自定节标题）的核心词集合，用于区分 ❌ 与 ⚠。"""
    out = set()
    for ch in (cfg.get("章节") or {}).values():
        for t in (ch.get("评分项标题") or []):
            core = re.split(r"[（(：:]", t)[0].strip()
            if core:
                out.add(core)
    return out


def audit_4_scoring(cfg: dict, outline: str, resp: str):
    miss_outline, miss_resp = [], []
    for ch in (cfg.get("章节") or {}).values():
        for t in (ch.get("评分项标题") or []) + (ch.get("评分子项") or []):
            core = re.split(r"[（(：:]", t)[0].strip()
            if not core:
                continue
            if not contains(outline, core):
                miss_outline.append(core)
            if not contains(resp, core):
                miss_resp.append(core)
    return sorted(set(miss_outline)), sorted(set(miss_resp))


def audit_5_deviation(reqlist: str, resp: str):
    devi = []
    for l in lines_of(resp):
        if re.search(r"不满足|部分满足|不响应|存在偏离|负偏离|无法满足", l):
            devi.append(l[:120])
    # 每个模块是否被响应到（与 check2 呼应，但这里判"响应文本里出现且未标偏离"）
    unresp = []
    for m in re.findall(r"^##\s*模块[·:：]\s*(.+)$", reqlist, re.M):
        name = m.strip()
        if name and not contains(resp, name):
            unresp.append(name)
    return devi, unresp


def bar(title):
    return f"\n## {title}\n"


def main() -> int:
    tender, spec, reqlist, outline, cfg, resp = load()
    if not resp:
        print("⚠ 未找到草稿响应材料（草稿/*.md），审计中止。")
        return 2
    if not (tender or spec):
        print("⚠ 未找到招标文件/技术规范书文本（inputs/…，pdf 需先转文本），部分维度将跳过。")

    R = ["# 材料审计报告", f"> 项目：{cfg.get('项目名称','（未命名）')}",
         "> 说明：本报告只做 md/文本层核对，不改内容；❌ 需整改，⚠ 需人工确认，✅ 通过。"]
    fatal_count = 0

    # 1 废标项
    R.append(bar("一、废标项审计（逐条摊开，人工确认已规避/满足）"))
    f1 = audit_1_fatal(tender)
    if f1:
        R.append(f"招标文件命中 {len(f1)} 条否决/废标/资格类条款，逐条核对投标文件是否满足：")
        R += [f"- ⚠ {h}" for h in f1[:40]]
    else:
        R.append("⚠ 未在招标文本中定位到废标类条款（可能招标为 pdf 未转文本），请人工翻阅评标办法/投标人须知。")

    # 2 响应完整性（精确：需求清单模块）
    R.append(bar("二、响应完整性审计（需求清单模块 → 响应落点；漏项=❌）"))
    f2 = audit_2_completeness(reqlist, resp)
    if f2:
        fatal_count += len(f2)
        R.append(f"❌ 发现 {len(f2)} 个需求模块未在技术标/点对点中检索到落点：")
        R += [f"- ❌ [{cat}] {name}" for cat, name in f2[:40]]
    else:
        R.append("✅ 需求清单全部模块均在响应材料中检索到落点。")

    # 3 关键技术参数（模糊匹配→⚠ 人工确认口径，不计阻断）
    R.append(bar("三、关键技术参数审计（工期/质保/性能/软硬件指标；⚠ 需人工确认口径）"))
    hard, m3 = audit_3_params(tender, spec, resp)
    R.append(f"共识别硬技术参数 {len(hard)} 个（已排除万元/报价%/GB-T标准号等商务与引用项）。")
    if m3:
        R.append(f"⚠ 其中 {len(m3)} 个未逐字命中响应材料，逐一确认是否已响应或仅口径不同（如'≤500ms'写成'500毫秒'）：")
        R += [f"- ⚠ {p}" for p in m3[:40]]
    else:
        R.append("✅ 已识别的硬技术参数均在响应材料中出现。")

    # 4 大纲/评分表覆盖
    R.append(bar("四、大纲与评分表覆盖审计"))
    miss_o, miss_r = audit_4_scoring(cfg, outline, resp)
    # 评分项标题=投标人自定节标题，未点题=❌；评分子项=评分表原话，评委可映射，未逐字命中=⚠。
    fatal_titles = [t for t in miss_r if t in (cfg_titles := _all_scoring_titles(cfg))]
    warn_items = [t for t in miss_r if t not in cfg_titles]
    if miss_o:
        R.append(f"⚠ 评分项/子项未显式出现在大纲标题的 {len(miss_o)} 个：" + "、".join(miss_o))
    if fatal_titles:
        fatal_count += len(fatal_titles)
        R.append(f"❌ 评分项标题未在技术标点题的 {len(fatal_titles)} 个：" + "、".join(fatal_titles))
    if warn_items:
        R.append(f"⚠ 评分表子项原话未逐字命中技术标（评委可按节标题映射，确认覆盖）{len(warn_items)} 个：" + "、".join(warn_items))
    if not miss_o and not miss_r:
        R.append("✅ 评分项标题与评分子项在大纲与技术标中均显式点题。")

    # 5 功能偏离
    R.append(bar("五、功能偏离审计（完全响应、无偏离）"))
    devi, unresp = audit_5_deviation(reqlist, resp)
    if devi:
        R.append(f"⚠ 响应文本中出现 {len(devi)} 处'偏离/不满足/部分满足'表述，确认是否有意且已说明：")
        R += [f"- ⚠ {d}" for d in devi[:20]]
    if unresp:
        fatal_count += len(unresp)
        R.append(f"❌ {len(unresp)} 个需求模块在响应文本中无落点：" + "、".join(unresp))
    if not devi and not unresp:
        R.append("✅ 未发现偏离表述，全部需求模块均被响应。")

    R.append(bar("汇总"))
    R.append(f"❌ 阻断项合计：{fatal_count}")
    R.append("（⚠ 项需人工判断，不计入阻断。废标项一律建议人工逐条复核。）")

    OUT.mkdir(exist_ok=True)
    report = OUT / "审计报告.md"
    report.write_text("\n".join(R), encoding="utf-8")
    print(f"📄 审计报告：{report}")
    print(f"❌ 阻断项 {fatal_count} | 废标条款 {len(f1)} | 参数缺失 {len(m3)} | 漏项 {len(f2)}")
    min_fatal = 0
    if "--min-fatal" in sys.argv:
        try:
            min_fatal = int(sys.argv[sys.argv.index("--min-fatal") + 1])
        except Exception:
            min_fatal = 0
    return 1 if fatal_count > min_fatal else 0


if __name__ == "__main__":
    sys.exit(main())
