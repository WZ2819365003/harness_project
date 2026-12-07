#!/usr/bin/env python3
"""S0 约束建档：从【招标文件 + 技术规范书】双源提取硬约束成原子模型 config/项目约束.json。

为什么要它（重构路径A·止血）：两次真实纰漏（进度自编26周 vs 规范书8阶段；规范书禁AI平台却加了agent）
同源——招标硬约束没在写作前被提取、流水线没强制校验。现有 extract_requirements 只读招标文件的
需求表，规范书里的进度/禁止项/技术栈/硬指标全漏。本脚本把这四类高风险约束原样抽出、带原文quote
与来源，作为大纲(S2)与合规闸(S5)的机器可读事实源。

约束原子模型（每条）：
  { id, category[多标签], modality(must/forbidden/required),
    subject, value, time_range?, quote(原文), source{file,section},
    response_policy(structured_match/forbidden_behavior/required_presence/manual_evidence),
    confidence(high/low), status(confirmed/需人工) }

四类：
  ① 进度(schedule)      —— 规范书"时间进度要求"表：阶段/起止/内容
  ② 禁止项(forbidden)   —— 规范书全文"不涉及/不接入/不得/禁止 X"（①②无规范书时回退招标文件）
  ③ 技术栈(tech_stack)  —— 技术路线/架构段的强制栈(达梦/SpringCloud/B~S/管理信息大区/数据供给服务中心等)
  ④ 硬指标(metric)      —— 技术差异表/性能条款的量化指标(带比较符/单位)
  （业务应用表 功能项/功能子项 由 extract_requirements.py 并入 需求清单.md，不在此重复抽）

产出：config/项目约束.json。低置信项标 status=需人工；有低置信项时退出码=2（S0 门：未清零不得进入大纲）。

用法：
  python3 lib/scripts/extract_constraints.py                    # 抽当前项目 inputs/ 下招标+规范书
  python3 lib/scripts/extract_constraints.py --print-only       # 只打印不写
"""
from __future__ import annotations
import argparse
import json
import re
import sys
from pathlib import Path

import sys as _s
_s.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa

try:
    import docx  # python-docx
except Exception:
    docx = None

# ---------- 输入定位 ----------
def find_inputs() -> tuple[list[Path], list[Path]]:
    """返回 (招标文件docx列表, 技术规范书docx列表)。规范书按文件名含"规范"识别。"""
    roots = [DATA_ROOT / "inputs", DATA_ROOT / "输入", DATA_ROOT / "inputs" / "招标文件"]
    all_docx: list[Path] = []
    for r in roots:
        if r.exists():
            all_docx += list(r.rglob("*.docx"))
    # 响应框架/参考标书是应答格式与写法样本，不是招标约束源；inputs/ 归档副本与 输入/ 原件同名只取一份。
    excluded_names = {p.name for p in all_docx if {"标书模板", "参考标书"} & set(p.parts)}
    by_name: dict[str, Path] = {}
    for p in sorted(all_docx):
        if p.name.startswith("~$") or re.search(r"框架|模板", p.name) \
                or p.name in excluded_names:
            continue
        by_name.setdefault(p.name, p)
    all_docx = list(by_name.values())
    spec = [p for p in all_docx if re.search(r"规范|技术要求", p.name)]
    tender = [p for p in all_docx if p not in spec]
    return tender, spec


# ---------- docx 顺序解析（段落与表格保序） ----------
def iter_blocks(path: Path):
    """按文档顺序产出 ('p', 文本) 与 ('t', 二维表)。"""
    from docx.document import Document as _Doc
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    d = docx.Document(str(path))
    parent = d.element.body
    for child in parent.iterchildren():
        if child.tag.endswith("}p"):
            yield "p", Paragraph(child, d).text.strip()
        elif child.tag.endswith("}tbl"):
            tb = Table(child, d)
            yield "t", [[c.text.strip() for c in row.cells] for row in tb.rows]


# ---------- 约束条目 ----------
def mk(cid, category, modality, value, quote, source, policy, conf="high",
       subject="", time_range=None):
    return {
        "id": cid, "category": category if isinstance(category, list) else [category],
        "modality": modality, "subject": subject, "value": value,
        "time_range": time_range, "quote": quote[:300], "source": source,
        "response_policy": policy, "confidence": conf,
        "status": "confirmed" if conf == "high" else "需人工",
    }


# ---------- ① 进度 ----------
DATE_ONE = r"(?:合同签订日?|20\d\d\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日|20\d\d[-./]\d{1,2}[-./]\d{1,2}|20\d\d\s*年\s*\d{1,2}\s*月|20\d\d)"
DATE_RE = re.compile(DATE_ONE)
STAGE_RE = re.compile(r"(\d\.\d|阶段[一二三四五六七八九十]|第[一二三四五六七八九十]阶段)")
# 阶段内容锚点词（用于合规闸比对"成稿是否真按这些阶段写"）
ANCHOR_WORDS = ["主网侧", "配网侧", "仿真引擎", "全景规划展示", "全景展示", "出厂测试",
                "第三方测试", "入网安评", "部署集成", "初验", "试运行", "验收"]
def _anchors(text):
    return [w for w in ANCHOR_WORDS if w in text]

# 合同签订后N个月 / 终期验收YYYY年M月 —— 科技项目规范书常见里程碑表
MILESTONE_RE = re.compile(
    r"(合同签订后\s*\d+\s*个?月(?:内)?)|(20\d\d\s*年\s*\d{1,2}\s*月)"
)

def extract_schedule(blocks, fname):
    out = []
    for kind, blk in blocks:
        if kind != "t":
            continue
        flat = " ".join(c for r in blk for c in r)
        if "进度" not in flat and "阶段" not in flat and not DATE_RE.search(flat)                 and not MILESTONE_RE.search(flat):
            continue
        # 按阶段分组：遇 "5.x/阶段X" 起新阶段，聚合其后内容行，直到下一个阶段
        phases, cur = [], None
        for r in blk:
            cell = " ".join(c for c in r if c).strip()
            if not cell:
                continue
            m = STAGE_RE.search(cell)
            if m and (DATE_RE.search(cell) or "阶段" in cell):
                if cur:
                    phases.append(cur)
                cur = {"stage": m.group(1), "text": cell}
            elif cur:
                cur["text"] += " " + cell
        if cur:
            phases.append(cur)
        # 回退：无 5.x/阶段X 编号时，按「阶段名称 + 合同签订后N个月/终期验收日期」行抽取
        if not phases:
            header = [c.strip() for c in blk[0]] if blk else []
            # 找列：阶段名称 / 完成时间 / 主要内容
            def _col(names):
                for i, h in enumerate(header):
                    if any(n in h for n in names):
                        return i
                return None
            i_name = _col(["阶段名称", "阶段", "节点"])
            i_time = _col(["完成时间", "时间", "期限", "节点时间"])
            i_body = _col(["主要内容", "交付", "工作内容", "内容"])
            if i_name is not None and i_time is not None:
                for r in blk[1:]:
                    if len(r) <= max(i_name, i_time):
                        continue
                    name, timing = r[i_name].strip(), r[i_time].strip()
                    if not name or not timing:
                        continue
                    if not (MILESTONE_RE.search(timing) or DATE_RE.search(timing) or "验收" in name):
                        continue
                    body = r[i_body].strip() if (i_body is not None and i_body < len(r)) else ""
                    text = f"{name} {timing}" + (f" {body}" if body else "")
                    phases.append({"stage": name, "text": text})
        for i, ph in enumerate(phases, len(out) + 1):
            dates = DATE_RE.findall(ph["text"])
            miles = [m.group(0) for m in MILESTONE_RE.finditer(ph["text"])]
            rng = miles or ([dates[0], dates[-1]] if len(dates) >= 2 else (dates or None))
            out.append({
                **mk(f"SCHED-{fname}-{i}", "schedule", "must",
                     value=(ph["stage"] + " " + ph["text"])[:180], quote=ph["text"][:300],
                     source={"file": fname, "section": "时间进度要求"},
                     policy="structured_match", time_range=rng),
                "stage": ph["stage"], "anchors": _anchors(ph["text"]),
            })
    return out


# ---------- ② 禁止项 ----------
FORBID_RE = re.compile(r"(不涉及|不接入|不得|禁止|不允许|严禁|不进行|无需)([^。；\n，]{2,40})")
# 对象并列分隔符（顿号/斜杠/连词，【不含逗号】——逗号是子句界、常接转折"应/但"，不作对象并列）。
_OBJ_SPLIT = re.compile(r"[、；/／]|以及|和(?![谐作])|及(?!时)")
# 比较/数量约束前缀：'不得少于3人'的对象是"少于3人"，属数量约束、非禁止行为 → 不当禁止项抽。
_COMPARE_PREFIX = re.compile(r"^(少于|低于|小于|多于|大于|高于|超过|不超过|不少于|不低于|不高于|不足|至少|最多|最少|晚于|早于|迟于)")


# 并列对象共用的前导动作（'更换项目经理和核心技术人员'中后项省略了'更换'）——拆分后补回，免得留下裸名词。
_LEAD_ACT = re.compile(r"^((?:擅自|随意|私自|任意)?(?:更换|变更|引入|使用|采用|接入|涉及|调用|集成|部署|修改|调整|"
                       r"删除|新增|建设|包含|依赖|构建|泄露|披露|转让|转包|分包|外包|撤换|替换))")


def _atomize_objects(obj: str) -> list[str]:
    """把并列禁止对象串拆成单个对象（通用切分，不写死任何具体词）。
    例：'人工智能平台、物联网、南网云交互' → ['人工智能平台','物联网','南网云交互']；
    '更换项目经理和核心技术人员' → ['更换项目经理','更换核心技术人员']（后项补回共用动作）。
    剔除比较/数量约束（少于3人）——那不是禁止行为对象。"""
    parts = [p.strip("：: 的（）()") for p in _OBJ_SPLIT.split(obj)]
    parts = [p for p in parts if len(p) >= 2 and not _COMPARE_PREFIX.match(p)]
    lead = _LEAD_ACT.match(parts[0]) if parts else None
    if lead:
        parts = [parts[0]] + [p if _LEAD_ACT.match(p) else lead.group(1) + p for p in parts[1:]]
    return parts


def extract_forbidden(blocks, fname):
    out, n = [], 0
    for kind, blk in blocks:
        texts = [blk] if kind == "p" else [" ".join(r) for r in blk]
        for t in texts:
            for m in FORBID_RE.finditer(t):
                neg, whole = m.group(1), m.group(2).strip("：: 的")
                if not whole:
                    continue
                objs = _atomize_objects(whole)
                if not objs and not _COMPARE_PREFIX.match(whole):
                    objs = [whole]          # 单对象回退（但比较约束"少于3人"不回退→不当禁止项）
                for obj in objs:              # 每对象一条原子禁止约束（多对象句不再只抓第一个）
                    n += 1
                    out.append(mk(
                        f"FORBID-{fname}-{n}", "forbidden", "forbidden",
                        value=(neg + obj)[:80], quote=t, source={"file": fname, "section": ""},
                        policy="forbidden_behavior", subject=obj,
                    ))
    return out


# ---------- ③ 技术栈 ----------
STACK_TERMS = ["达梦", "SpringCloud", "Spring Cloud", "B/S", "MyBatis", "JPA",
               "管理信息大区", "数据供给服务中心", "南网云", "微服务", "HTML5", "Nodejs",
               "RESTful", "IPv6", "国产数据库", "数字身份", "密码服务", "量测中心"]
_NEG_WORDS = re.compile(r"不涉及|不接入|不得|禁止|不允许|严禁|不进行|无需|不采用|不使用")


_TURN = re.compile(r"(应|但|而|则|优先|采用|使用|选用|基于)")   # 转折/肯定谓词——否定作用域到此为止


def _negated_in_clause(t: str, term: str) -> bool:
    """term 之前、同一【否定作用域】内是否有否定词。作用域左界 = 最近的 。；\\n，逗号 或 转折/肯定谓词。
    使'不涉及A、B、南网云'中南网云仍判否定（顿号不断句），而'不得用MySQL，应采用达梦'中达梦
    因逗号+应截断、不被误判否定（P1-6 修）。"""
    for mt in re.finditer(re.escape(term), t):
        left = max((t.rfind(ch, 0, mt.start()) for ch in "。；\n，,"), default=-1)
        # 转折/肯定谓词也截断作用域（取更靠右的界）
        seg = t[left + 1:mt.start()]
        tm = list(_TURN.finditer(seg))
        window = seg[tm[-1].end():] if tm else seg
        if _NEG_WORDS.search(window):
            return True
    return False


def extract_stack(blocks, fname):
    out, seen = [], set()
    for kind, blk in blocks:
        texts = [blk] if kind == "p" else [" ".join(r) for r in blk]
        for t in texts:
            for term in STACK_TERMS:
                if term in t and term not in seen:
                    seen.add(term)
                    modality = "forbidden" if _negated_in_clause(t, term) else "required"
                    out.append(mk(
                        f"STACK-{fname}-{len(out)+1}", "tech_stack", modality,
                        value=term, quote=t, source={"file": fname, "section": "技术路线/架构"},
                        policy="required_presence" if modality == "required" else "forbidden_behavior",
                        subject=term,
                    ))
    return out


# ---------- ④ 硬指标 ----------
METRIC_RE = re.compile(r"([≥≤<>＜＞]=?\s*\d[\d.，,]*\s*(个|条|种|秒|s|小时|h|%|次|GW|MW|MWh|节点|并发)?)")
def extract_metrics(blocks, fname):
    out, n = [], 0
    for kind, blk in blocks:
        texts = [blk] if kind == "p" else [" ".join(r) for r in blk]
        for t in texts:
            if not METRIC_RE.search(t):
                continue
            # 只取像指标条款的（含"要求/不低于/不超过/≥/≤"或指标名词）
            if not re.search(r"要求|不低于|不超过|不小于|不大于|[≥≤<>]|指标|性能|响应|吞吐|节点|并发|可用", t):
                continue
            n += 1
            conf = "high" if re.search(r"[≥≤<>]", t) else "low"
            out.append(mk(
                f"METRIC-{fname}-{n}", "metric", "must",
                value=t[:140], quote=t, source={"file": fname, "section": "技术要求/差异表"},
                policy="structured_match", conf=conf,
            ))
    return out


# ---------- ⑤ 业务应用表（模块→功能项→功能子项 层级，详细方案须一字不差对应） ----------
# 业务应用表（功能项/功能子项）不在此抽——由 extract_requirements.py 并入既有 需求清单.md，
# 复用既有覆盖闸（check_outline_coverage.module_names + verify_bid 必备功能清单），避免平行栈。


def extract_from(path: Path, spec_scoped: bool = True):
    """spec_scoped=False 时跳过进度与禁止项（这两类只认规范书，见 main）。"""
    blocks = list(iter_blocks(path))
    fname = path.name
    items = []
    if spec_scoped:
        items += extract_schedule(blocks, fname)
        items += extract_forbidden(blocks, fname)
    items += extract_stack(blocks, fname)
    items += extract_metrics(blocks, fname)
    return items


def main() -> int:
    ap = argparse.ArgumentParser(description="S0 双源约束提取 → config/项目约束.json")
    ap.add_argument("--print-only", action="store_true")
    ap.add_argument("--src", nargs="*", help="指定 docx（默认自动找招标+规范书）")
    ap.add_argument("--overwrite-empty", action="store_true",
                    help="即使本次提取 0 条也覆盖已有约束档（默认保全不覆盖）")
    a = ap.parse_args()
    if docx is None:
        print("❌ 需要 python-docx：pip install python-docx", file=sys.stderr)
        return 3

    if a.src:
        srcs = [Path(s) if Path(s).is_absolute() else DATA_ROOT / s for s in a.src]
    else:
        tender, spec = find_inputs()
        srcs = spec + tender
        if not spec:
            print("⚠ 未找到技术规范书（文件名含'规范/技术要求'）——规范书常藏进度/禁止项/技术栈，务必确认 inputs/ 下有它")
    if not srcs:
        print("❌ inputs/ 下未找到任何 docx", file=sys.stderr)
        return 3

    # 进度与禁止项只从技术规范书抽：招标文件其余篇章的"不得"是采购程序/合同/评审纪律条款
    # （拆成对象后全是"撤销/资料/符号"这类泛词），带日期的表是前附表/评审表/样表而非实施排期，
    # 都会把正文大面积误判。无规范书时才回退抽招标文件。
    spec_names = {p.name for p in srcs if re.search(r"规范|技术要求", p.name)}
    all_items = []
    for p in srcs:
        if not p.exists():
            print(f"⚠ 跳过不存在：{p}")
            continue
        all_items += extract_from(p, spec_scoped=not spec_names or p.name in spec_names)

    # 人工复核仅对同一来源、同一原文的低置信结果生效，来源变化须重新确认。
    patch_path = DATA_ROOT / "config" / "项目约束.补录.json"
    patch = {}
    if patch_path.is_file():
        try:
            patch = json.loads(patch_path.read_text(encoding="utf-8"))
            reviews = {(r["id"], r["quote"]) for r in patch.get("confirmed", [])}
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            print(f"❌ 补录格式错误：{exc}", file=sys.stderr)
            return 2
        for item in all_items:
            if (item["id"], item["quote"]) in reviews and item["confidence"] == "low":
                item["status"] = "confirmed"
    # 汇总
    by_cat: dict[str, int] = {}
    low = [it for it in all_items if it["status"] != "confirmed"]
    for it in all_items:
        for c in it["category"]:
            by_cat[c] = by_cat.get(c, 0) + 1

    payload = {
        "version": 1,
        "extracted_from": [p.name for p in srcs if p.exists()],
        "summary": {"total": len(all_items), "by_category": by_cat, "需人工": len(low)},
        "constraints": all_items,
    }
    out_path = DATA_ROOT / "config" / "项目约束.json"
    print(f"约束提取：共 {len(all_items)} 条 | 分类 {by_cat} | 需人工 {len(low)}")
    for it in all_items[:0]:
        pass
    if a.print_only:
        print(json.dumps(payload, ensure_ascii=False, indent=1)[:2000])
    else:
        # 保全守卫（docx-only 限制之患）：本次提取 0 条、但已有非空约束档 → 不覆盖，保住人工/历史约束。
        # 规范书为 .md 或未随 inputs 归档时 extract 常得 0；若直接写空会清掉手工确认的进度/质保/等保约束，
        # 使大纲进度节闸失去事实源。要真正清空用 --overwrite-empty。
        existing = []
        if out_path.exists():
            try:
                existing = (json.loads(out_path.read_text(encoding="utf-8")) or {}).get("constraints", [])
            except Exception:
                existing = []
        if not all_items and existing and not getattr(a, "overwrite_empty", False):
            print(f"🛡 本次提取 0 条，但 {out_path.name} 已有 {len(existing)} 条约束——保全不覆盖"
                  f"（规范书多为 .md，extract 仅读 docx）。如确需清空用 --overwrite-empty。")
        else:
            # 合并项目级人工补录（config/项目约束.补录.json），避免重跑 S0 冲掉 schedule/metric 等确认项
            if patch:
                try:
                    extras = patch.get("constraints") or []
                    exist = {c.get("id") for c in all_items}
                    added = 0
                    for c in extras:
                        cid = c.get("id")
                        if cid and cid not in exist:
                            all_items.append(c)
                            exist.add(cid)
                            added += 1
                    if added:
                        by_cat = {}
                        for it in all_items:
                            for c in it.get("category", []):
                                by_cat[c] = by_cat.get(c, 0) + 1
                        payload["constraints"] = all_items
                        payload["summary"] = {"total": len(all_items), "by_category": by_cat, "需人工": len([it for it in all_items if it.get("status") == "需人工"])}
                        payload["merged_patch"] = patch_path.name
                        print(f"📎 已合并 {patch_path.name}：+{added} 条 → 合计 {len(all_items)}")
                except Exception as e:
                    print(f"⚠ 补录合并失败（忽略继续）：{e}")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"✅ 已写 {out_path}")
    # S0 门：有需人工的低置信项则非零退出（未清零不得进大纲）
    if low:
        print(f"⛔ 有 {len(low)} 条低置信约束待人工确认（进度/指标类），S0 未清零——确认后再进入大纲。")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
