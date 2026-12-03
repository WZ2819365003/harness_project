#!/usr/bin/env python3
"""按方案路由检查大纲深化产物；未接入大纲深化的路由直接放行。"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa: E402
from check_outline_coverage import single_child_warnings
from project_route import (  # noqa: E402
    load_project_config,
    outline_refinement_profile,
    requires_outline_refinement,
)

LEADING_ID_RE = re.compile(r"^(?:#{1,6}|[-*])\s*(\d+(?:\.\d+)+)(?=\s|[、.．\-:：])")
UNIT_RE = re.compile(r"^#{4,5}\s+(\d+(?:\.\d+)+)\s+(.+?)\s*$", re.M)
ANY_HEADING_RE = re.compile(r"^(#{2,5})\s+(\d+(?:\.\d+)+)\s+(.+?)\s*$", re.M)
FORBIDDEN = ("预研究", "预结果")
REQUIRED_LABELS = {
    "方法": ("方法与技术", "技术原理", "实施步骤"),
    "素材": ("项目素材", "素材依据", "素材落点"),
    "应用": ("结合实际", "项目应用", "属地应用"),
    "结果": ("结果呈现", "数据与图表", "成果呈现"),
    "判断路径": ("分析判断与路径", "结果解读与路径", "分析结论与路径"),
}
PATH_HINT_RE = re.compile(r"(?:inputs|config|assets|参考语料|素材库)/|素材编号|政策编号|案例编号|P\d+-[A-Z]\d+")

# —— 预结果/应用单元（worked example）识别 —— 标定自认可稿包3专题一 2.2.5.x：
# 服务研究类"标书=预研究"的干货载体＝在"成果应用/实效/画像/结论"标题下，把方法应用到
# 真实/示意对象，给出完整闭环（结果呈现＋分析判断与路径）的结论；不是一句"展示××"的残桩。
# 判据用标题（本身或祖先含成果应用类词）而非字段——因认可稿的结果单元也带"方法与技术"字段。
RESULT_HEADING = re.compile(r"成果应用|应用成效|应用及实效|实效|成效|示意结果|评价结果|评价画像|画像|决策实效|管理实效|结合.{0,10}成果")
# 标题明示是"××方法/技术/模型/算法/构建/设计…"＝方法单元，即便字面含"画像/成效"也不按结果核算
# （如"客户画像构建方法"是方法而非成果结论）；避免 RESULT_HEADING 宽正则误吞方法单元。
METHOD_TITLE_TAIL = re.compile(r"(?:方法|技术|模型|算法|构建|搭建|设计|建模|流程|机制|方案|策略)$")
# 尾部括号补注（如"（AI辅助）""（示意）"）会把 $ 锚点顶开，先剥掉再判方法尾词。
_TRAILING_QUALIFIER = re.compile(r"[（(【〔\[][^）)】〕\]]*[）)】〕\]]\s*$")


def _title_core(title: str) -> str:
    """剥掉标题尾部的括号补注（可多层），得到用于判定方法尾词的主干。"""
    t = title.strip()
    while True:
        n = _TRAILING_QUALIFIER.sub("", t).strip()
        if n == t:
            return t
        t = n
# “专题衔接”“专题组织”等是总体路线的普通表述，不能触发每专题成果配额闸。
# 只有正式编号式专题（专题一、专题二……或专题1、专题2……）才是独立研究专题。
TOPIC_HEADING = re.compile(r"专题\s*[一二三四五六七八九十百零〇0-9]+(?:\s*[：:]|\s|$)")
# 应用单元轻闭环字段：结果呈现 + 分析判断与路径（不强制"方法与技术"——认可稿的结果单元是"应用出结论"）
RESULT_PRESENT_LABELS = ("结果呈现", "成果呈现", "数据与图表", "结果与评分")
RESULT_PATH_LABELS = ("分析判断与路径", "结果解读与路径", "分析结论与路径", "判断与路径", "初步判断", "管理行动")
# 示意红线软标（缺则告警不阻断；正文级示意红线由 check_draft_scope/厚度闸把关）
RESULT_REDLINE = ("以甲方提供资料为准", "实际以甲方", "待甲方", "甲方资料", "示意", "事实边界")
# 专题内 方法单元∶预结果单元 告警上限（标定：包3专题三=4∶1为认可稿下限，留余量取5；超过仅告警不阻断）
MAX_METHOD_PER_RESULT = 5

# —— 逻辑链防空泛（B 闸）——服务研究类的方法应用/预结果单元宜带"逻辑链 A→B→C＋关键词"。
# 缺字段＝告警（新规范，认可稿深化大纲尚无此字段，不硬判）；写了却是空链＝硬拦。
LOGIC_LABEL = ("逻辑链", "工程链", "推导链")
ARROW_RE = re.compile(r"→|->|⟶|—>|➜|➔|＞")
LOGIC_MIN_ARROWS = 2
# 通用词（只由这些词＋标点＋数据/信息构成节点＝空链）
GENERIC_NODE = (
    "采集", "收集", "处理", "预处理", "清洗", "标注", "分析", "研判", "输出", "结果", "汇总",
    "形成", "建立", "构建", "完善", "健全", "加强", "强化", "提升", "优化", "整理", "梳理",
    "数据", "信息", "环节", "流程", "步骤", "内容", "工作",
)


def _logic_line(body: str) -> str | None:
    """取单元里逻辑链行的链体：按首个冒号切掉'逻辑链＋关键词：'标签，再去掉尾部'关键词：…'列表。"""
    for line in body.splitlines():
        if any(lab in line for lab in LOGIC_LABEL):
            parts = re.split(r"[：:]", line, maxsplit=1)          # 切掉标签（标签本身可能含"关键词"）
            chain = parts[1] if len(parts) > 1 else line
            chain = re.split(r"关键词\s*[：:]", chain, maxsplit=1)[0]  # 去掉尾部真正的关键词列表
            return chain.strip()
    return None


def _logic_keywords(body: str) -> list[str] | None:
    """取逻辑链行里 '关键词：a、b、c' 的关键词列表；无'关键词'子段返回 None。"""
    for line in body.splitlines():
        if any(lab in line for lab in LOGIC_LABEL) and re.search(r"关键词\s*[：:]", line):
            tail = re.split(r"关键词\s*[：:]", line, maxsplit=1)[1]
            kws = [k.strip() for k in re.split(r"[、，,;；/\s]+", tail) if k.strip()]
            return kws
    return None


def _is_empty_chain(chain: str) -> bool:
    """空链＝拆箭头后，含具体名词(去掉通用词后仍≥2汉字)的节点少于2个。"""
    nodes = [n for n in ARROW_RE.split(chain) if n.strip()]
    concrete = 0
    for n in nodes:
        stripped = n
        for g in GENERIC_NODE:
            stripped = stripped.replace(g, "")
        stripped = re.sub(r"[^一-鿿]", "", stripped)  # 只留汉字
        if len(stripped) >= 2:
            concrete += 1
    return concrete < 2


@dataclass(frozen=True)
class CheckResult:
    passed: bool
    errors: tuple[str, ...]
    warnings: tuple[str, ...]
    unit_count: int
    result_count: int = 0


def _outline_ids(text: str) -> set[str]:
    ids: set[str] = set()
    for line in text.splitlines():
        m = LEADING_ID_RE.match(line.strip())
        if m:
            ids.add(m.group(1))
    return ids


def _units(text: str) -> list[tuple[str, str, str]]:
    matches = list(UNIT_RE.finditer(text))
    return [
        (m.group(1), m.group(2).strip(), text[m.end():(matches[i + 1].start() if i + 1 < len(matches) else len(text))])
        for i, m in enumerate(matches)
    ]


def check(project_root: Path, refined_path: Path | None = None) -> CheckResult:
    cfg = load_project_config(project_root)
    if not requires_outline_refinement(cfg):
        return CheckResult(True, (), (), 0)

    profile = outline_refinement_profile(cfg)

    base = project_root / "config" / "大纲.md"
    refined = refined_path or project_root / "config" / "深化大纲.md"
    if not base.exists():
        return CheckResult(False, (f"缺少三级结构大纲：{base}",), (), 0)
    if not refined.exists():
        return CheckResult(False, (f"{profile}路由缺少深化大纲：{refined}",), (), 0)

    base_text = base.read_text(encoding="utf-8")
    text = refined.read_text(encoding="utf-8")
    errors: list[str] = []
    warnings: list[str] = []
    for word in FORBIDDEN:
        if word in text:
            errors.append(f"深化大纲出现写作脚手架字样“{word}”，须改为自然研究语言")

    missing = sorted(_outline_ids(base_text) - _outline_ids(text))
    if missing:
        errors.append("深化大纲丢失原三级大纲编号：" + "、".join(missing[:20]))

    headings = [(m.group(2), m.group(3).strip()) for m in ANY_HEADING_RE.finditer(text)]
    for unit_id, title in headings:
        if "创新点" in title or "关键难点" in title:
            descendant_titles = [child_title for child, child_title in headings if child.startswith(unit_id + ".")]
            # 目录兼容占位（如“2.8 项目创新点—2.8.1 与2.1.2合并处理”）不构成实质拆分；
            # 认可稿保留这类编号只为呼应原框架，正文不重复展开，不能因此误报。
            substantive_descendants = [
                child_title
                for child_title in descendant_titles
                if not re.search(r"合并处理|不重复展开|见\s*\d+(?:\.\d+)+", child_title)
            ]
            if substantive_descendants:
                errors.append(f"{unit_id} {title} 应采用总述加自然段列举，不得继续拆分编号标题")
        if len(unit_id.split(".")) >= 4 and re.search(r"[:：].*(?:—.*){2,}", title):
            errors.append(f"{unit_id} {title} 把评价因素串写进标题，正文提要须移入正文，标题只保留稳定对象或方法名称")

    # 各"专题"（标题含"专题"的节）—— 结果配额闸按专题分组核算
    topics = [(uid, t) for uid, t in headings if TOPIC_HEADING.search(t)]
    head_title = dict(headings)

    def _topic_of(uid: str) -> str | None:
        best = None
        for tid, _ in topics:
            if uid == tid or uid.startswith(tid + "."):
                if best is None or len(tid) > len(best):
                    best = tid
        return best

    def _is_application(uid: str, title: str) -> bool:
        """预结果/应用单元＝本身或祖先标题含"成果应用/实效/画像/结论"等，把方法应用到对象读出结论。"""
        if RESULT_HEADING.search(title) and not METHOD_TITLE_TAIL.search(_title_core(title)):
            return True
        parts = uid.split(".")
        for k in range(len(parts) - 1, 1, -1):
            anc = ".".join(parts[:k])
            anc_title = head_title.get(anc, "")
            if anc in head_title and RESULT_HEADING.search(anc_title) and not METHOD_TITLE_TAIL.search(_title_core(anc_title)):
                return True
        return False

    all_unit_ids = [uid for uid, _, _ in _units(text)]

    def _has_child(uid: str) -> bool:
        return any(o != uid and o.startswith(uid + ".") for o in all_unit_ids)

    topic_methods: dict[str, int] = {}   # 完整方法单元
    topic_results: dict[str, int] = {}   # 完整预结果/应用单元
    complete_units = 0
    result_units = 0
    seen = 0
    logic_missing = 0   # 缺逻辑链字段的方法/预结果单元数（告警级）
    for unit_id, title, body in _units(text):
        if _has_child(unit_id):
            continue  # 容器节（有更深编号子标题）交子单元核算，父节不作叶子单元判
        tid = _topic_of(unit_id)
        present = {key: any(label in body for label in labels) for key, labels in REQUIRED_LABELS.items()}
        is_app = _is_application(unit_id, title)
        # 只对"方法单元"与"成果应用单元"执行闭环契约；纯背景/理解/团队/进度单元跳过。
        if not present["方法"] and not is_app:
            continue
        seen += 1
        # —— 逻辑链防空泛（B 闸）：缺字段告警、写了空链硬拦 ——
        lc = _logic_line(body)
        if lc is None:
            logic_missing += 1
        else:
            arrows = len(ARROW_RE.findall(lc))
            if arrows < LOGIC_MIN_ARROWS:
                warnings.append(f"{unit_id} {title} 逻辑链箭头不足（<{LOGIC_MIN_ARROWS}）：{lc[:40]}")
            elif _is_empty_chain(lc):
                errors.append(
                    f"{unit_id} {title} 疑似空链（只有采集/处理/输出等通用词、无真对象或技术词）：{lc[:50]}"
                    "——逻辑链须带真对象/真技术词，否则该单元空泛"
                )
            # 走到这里说明本单元带了逻辑链字段（lc 非空）——契约要求同时列 ≥3 个领域关键词。
            kws = _logic_keywords(body)
            if kws is None:
                warnings.append(f"{unit_id} {title} 逻辑链缺“关键词：…”子段：契约要求≥3个领域关键词")
            elif len(kws) < 3:
                warnings.append(f"{unit_id} {title} 逻辑链关键词不足3个（现{len(kws)}个）：契约要求≥3个领域关键词")
        if is_app:
            # 应用单元轻闭环：结果呈现 + 分析判断与路径（把方法应用到对象、读出结论）
            missing = []
            if not any(x in body for x in RESULT_PRESENT_LABELS):
                missing.append("结果呈现")
            if not any(x in body for x in RESULT_PATH_LABELS):
                missing.append("分析判断与路径")
            if missing:
                errors.append(
                    f"{unit_id} {title} 预结果单元闭环缺少：{'、'.join(missing)}"
                    "（须给 worked 结果，不能只写一句“展示××”）"
                )
            else:
                result_units += 1
                if tid:
                    topic_results[tid] = topic_results.get(tid, 0) + 1
                if not any(x in body for x in RESULT_REDLINE):
                    warnings.append(
                        f"{unit_id} {title} 预结果单元宜标注示意/事实边界（如“实际以甲方提供资料为准”）"
                    )
            continue
        # 方法单元：完整方法应用闭环（可为 #### 三级标题叶子，或 ##### 四级；不强制拆到四级——
        # 强制四级会逼出"一个三级标题只挂一个四级标题"的无意义单子结构，见下方单子标题检查）
        absent = [key for key, ok in present.items() if not ok]
        if absent:
            errors.append(f"{unit_id} {title} 方法应用闭环缺少：{'、'.join(absent)}")
        elif not PATH_HINT_RE.search(body):
            errors.append(f"{unit_id} {title} 素材未具体到路径或可识别编号")
        else:
            complete_units += 1
            if tid:
                topic_methods[tid] = topic_methods.get(tid, 0) + 1

    if seen == 0:
        errors.append("未发现方法应用型四/五级单元；至少一个关键技术单元须规划方法、素材、项目应用、结果和路径")
    elif complete_units == 0:
        errors.append("没有完整通过的方法应用型单元")

    if logic_missing:
        warnings.append(
            f"{logic_missing} 个方法/预结果单元缺“逻辑链＋关键词”字段（新规范·防空泛）；"
            "建议补 A→B→C 具体机理链，样例见 assets/大纲范例/逻辑链版深化大纲样例.md"
        )

    # 通用标题规则与软件类共用同一实现，不再只在研究路由执行。
    warnings.extend(single_child_warnings(text))

    # —— 结果配额闸（B）：服务研究类每个"专题"都要把课题解出结果来，而非只报方法 ——
    # 标定自认可稿：包3每专题"成果应用"节下有多个完整应用单元（≈4∶5、8∶?、5∶?）；
    # 包1-Codex"成果应用"节是一句"展示XX"的残桩（12∶0）——正是要抓的"方法多结果无"。
    for tid, ttitle in topics:
        m = topic_methods.get(tid, 0)
        r = topic_results.get(tid, 0)
        if m == 0:
            continue  # 纯理解/实施型专题不强制结果单元
        if r == 0:
            errors.append(
                f"{tid} {ttitle} 缺完整预结果单元：本专题规划了{m}个方法单元，但“成果应用/实效”节要么缺失、"
                "要么只是一句“展示××”的残桩；须把成果应用拆成 worked 单元（对真实/示意对象给结果呈现＋分析判断与路径），"
                "像认可稿包3那样把课题解出结果"
            )
        elif m > MAX_METHOD_PER_RESULT * r:
            warnings.append(
                f"{tid} {ttitle} 方法单元{m}∶预结果单元{r} 超{MAX_METHOD_PER_RESULT}:1——"
                "方法拆解偏密、结果偏少；建议压缩方法层级或增补成果应用单元，把篇幅让给结果与解读"
            )
    deep_count = len(re.findall(r"^#{4,5}\s+\d+(?:\.\d+){3,}\s+", text, re.M))
    if deep_count < 3:
        warnings.append(f"四级编号单元仅{deep_count}个，深化颗粒度可能不足")
    return CheckResult(not errors, tuple(errors), tuple(warnings), complete_units, result_units)


def main() -> int:
    ap = argparse.ArgumentParser(description="按项目路由检查 config/深化大纲.md")
    ap.add_argument("--project-root", default=str(DATA_ROOT))
    ap.add_argument("--outline")
    args = ap.parse_args()
    result = check(Path(args.project_root), Path(args.outline) if args.outline else None)
    print("深化大纲检查")
    print(f"方法应用闭环单元：{result.unit_count} | 预结果(worked example)单元：{result.result_count}")
    for msg in result.errors:
        print(f"❌ {msg}")
    for msg in result.warnings:
        print(f"⚠️ {msg}")
    if result.passed:
        print("✅ 深化大纲可作为写作任务真源")
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
