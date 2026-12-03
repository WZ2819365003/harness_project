#!/usr/bin/env python3
"""大纲覆盖 + 深度核对（硬·客观，唯一对"大纲"的硬闸）。

只判**漏没漏 / 够不够深 / 是否三源对齐**，不判结构该长什么样（结构是 AI 软判断）：
  - 覆盖·框架章节：项目配置里应生成的技术标章节必须在大纲中保留，不能用评分表替换框架。
  - 覆盖·需求模块：需求清单里每个模块在大纲是否有落点。
  - 覆盖·评分点：每个评分子项（评分项）及配置中的评分项标题在大纲是否显式成节/成点。
  - 深度·最小标题：大纲是否深到"模块"这一最小标题层（模块是否各自成标题，
    而不是被一句话/一个大标题收掉）——标书结构=系统→n模块→功能，模块即最小规划单元。

数据源全部来自预处理产物（config/需求清单.md、config/项目配置.json），不读招标原文。
泛用：不写死项目词，按通用结构与配置工作。

用法：
  python3 lib/scripts/check_outline_coverage.py                 # 核对 config/大纲.md
  python3 lib/scripts/check_outline_coverage.py --outline path   # 指定大纲
  python3 lib/scripts/check_outline_coverage.py --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT as ROOT  # noqa: E402
from bid_contract import sections
from project_route import point_to_point_required

CONFIG = ROOT / "config"
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮"
FUNC_DESIGN_KW = ("功能设计", "功能要求", "详细功能", "技术要求")


def _norm(s: str) -> str:
    """归一化标题：去 markdown #、bullet、各级编号、空白、标点，留核心字。"""
    s = re.sub(r"^#+\s*", "", s.strip())
    s = re.sub(r"^[-*]\s*", "", s)                                  # bullet
    s = re.sub(r"^\d+(?:[.．]\d+)*[、.．。\)）\s]*", "", s)            # 7 / 7.3 / 7.3.1
    s = re.sub(r"^[一二三四五六七八九十]+[、.．。\)）\s]+", "", s)       # 一、二．
    s = re.sub(r"^[（(][^）)]*[）)]\s*", "", s)                       # 前缀括注
    return re.sub(r"[\s、，,。.：:；;（）()\-—·/]+", "", s)


MODULE_PREFIX_RE = re.compile(r"^模块\s*[·•・\-\s]+")


def module_names(req_md: Path) -> list[str]:
    """需求清单.md 的 `## ` 标题 → 待覆盖模块名列表。
    约定优先：只要存在 `## 模块·<名称>` 前缀标题，就只认它们（其余 `## ` 视为杂项，
    不再被误判为待覆盖模块——见 assets/templates/需求清单.template.md 机器约定）；
    全无前缀时退回旧行为（所有 `## ` 标题都算模块，兼容存量清单）。"""
    if not req_md.exists():
        return []
    prefixed, plain = [], []
    for line in req_md.read_text(encoding="utf-8").splitlines():
        if line.startswith("## ") and not line.startswith("###"):
            raw = line[3:].strip()
            nm = MODULE_PREFIX_RE.sub("", raw)
            if not nm:
                continue
            (prefixed if MODULE_PREFIX_RE.match(raw) else plain).append(nm)
    return prefixed if prefixed else plain


def _unique(items: list[str]) -> list[str]:
    seen = set()
    out = []
    for item in items:
        if item and item not in seen:
            out.append(item)
            seen.add(item)
    return out


def _technical_chapters(cfg: dict) -> list[dict]:
    start = int(cfg.get("技术标起始章号", 1))
    chapters = []
    for key in sorted(cfg.get("章节", {}), key=lambda k: int(re.sub(r"\D", "", str(k)) or 0)):
        ch = cfg["章节"][key]
        if int(ch.get("章号", 0)) >= start:
            chapters.append(ch)
    return chapters


def framework_chapter_names(cfg: dict) -> list[str]:
    """项目配置中的技术标章标题。用于保证大纲是在框架内排，而不是被评分表替换。"""
    return _unique([str(ch.get("标题", "")).strip() for ch in _technical_chapters(cfg)])


def score_item_names(cfg: dict) -> list[tuple[str, bool]]:
    """评分子项 → [(评分项名, 是否功能设计章)]。"""
    out = []
    for ch in _technical_chapters(cfg):
        for item in ch.get("评分子项", []):
            s = item.strip().lstrip(CIRCLED).strip()
            name = re.split(r"[（(：:]", s, 1)[0].strip()
            if name:
                out.append((name, any(k in name for k in FUNC_DESIGN_KW)))
    return out


def score_title_names(cfg: dict) -> list[str]:
    """配置中的评分项标题/章内落点标题。通常来自框架小节或人工评分映射。"""
    names = []
    for ch in _technical_chapters(cfg):
        for title in ch.get("评分项标题", []):
            title = str(title).strip()
            if title:
                names.append(title)
    return _unique(names)


def outline_headings(outline_md: Path) -> list[str]:
    heads = []
    for line in outline_md.read_text(encoding="utf-8").splitlines():
        if re.match(r"^#{1,6}\s+\S", line):
            heads.append(line)
        elif re.match(r"^\s*[-*]\s+\S", line):  # 大纲常用 bullet 列子节
            heads.append(line)
    return heads


def _covered(name: str, norm_heads: list[str]) -> bool:
    n = _norm(name)
    return any(n and n in h for h in norm_heads)


class ConstraintsError(RuntimeError):
    """项目约束.json 存在但不可读/非法——须硬阻断，不能当作『不存在』静默跳过。"""


def load_constraints() -> list[dict]:
    """S0 产物 config/项目约束.json（extract_constraints）。
    文件【不存在】→ 返回空（存量项目兼容，闸静默跳过）；
    文件【存在但损坏/非法/结构错】→ 抛 ConstraintsError（否则会静默 PASS、约束核查被绕过，
    正是『机制建了却静默失效』的坑，Codex 复审 P2-4）。"""
    f = CONFIG / "项目约束.json"
    if not f.exists():
        return []
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise ConstraintsError(f"config/项目约束.json 不可读或非法 JSON：{e}") from e
    cons = data.get("constraints")
    if not isinstance(cons, list):
        raise ConstraintsError("config/项目约束.json 缺 constraints 数组或类型错误")
    return cons


def constraint_coverage(cons: list[dict], norm_heads: list[str]) -> dict:
    """大纲显式响应招标硬约束里【既有闸未覆盖】的部分——进度节存在性：
       有进度约束却无排期节 → error（进度须照技术规范书排期、不能漏排）。
    （业务应用表功能项/功能子项已并入 需求清单.md，由既有 module_names 覆盖闸接管，不在此重复。）"""
    has_sched = any("schedule" in c.get("category", []) for c in cons)
    # 进度节判据须命中【排期语义】：光含"进度"会被"进度保障措施/进度控制/进度款"蒙混（P2-3）。
    SCHED_KW = ("进度计划", "实施计划", "实施进度", "进度安排", "工期安排", "工期计划",
                "里程碑计划", "里程碑安排", "项目实施计划", "进度表", "总体进度")
    sched_head = any(k in h for h in norm_heads for k in SCHED_KW)
    return {"schedule_required": has_sched, "schedule_section_present": sched_head}


# 标准投标常缺章节 checklist（行业无关）：这些章节评标办法常单列、写作时却易漏。
# 每项 = (显示名, [命中同义词])；大纲任一标题含任一同义词即算覆盖。
# 默认 WARN（勾一下，因必需性随标而变——有的标折进服务保障）；
# 若 config/项目配置.json 的 "必备章节" 列了某项显示名 → 缺失升 ERROR（该标确需）。
STD_SECTIONS: list[tuple[str, tuple[str, ...]]] = [
    ("点对点应答", ("点对点", "逐条应答", "逐条响应", "条款应答", "条款响应", "规范书应答", "规范书响应")),
    ("质量保证", ("质量保证", "质量管理", "质量控制", "质量体系", "质保措施")),
    ("项目组织与人员", ("项目组织", "组织架构", "人员配置", "项目团队", "人员组织", "项目班子", "岗位职责")),
    ("应急预案", ("应急", "应急预案", "应急响应")),
    ("培训方案", ("培训",)),
    ("售后与质保服务", ("售后", "质保服务", "运维服务", "技术支持服务")),
]


def std_section_coverage(cfg: dict, norm_heads: list[str]) -> dict:
    """标准常缺章节存在性。返回 {缺失WARN名单, 缺失且config必备的ERROR名单}。"""
    required = set(cfg.get("必备章节", []) or [])
    miss_warn, miss_err = [], []
    for name, kws in STD_SECTIONS:
        if name == "点对点应答":
            if not point_to_point_required(cfg):
                continue
            required.add(name)
        covered = any(k in h for h in norm_heads for k in kws)
        if covered:
            continue
        (miss_err if name in required else miss_warn).append(name)
    return {"std_missing_warn": miss_warn, "std_missing_error": miss_err}


def single_child_warnings(text: str) -> list[str]:
    """通用标题检查，复用既有sections解析；三级只有一个要素应直接在本级写。"""
    nodes, lines = sections(text), text.splitlines()
    warnings = []
    for i, parent in enumerate(nodes):
        raw = lines[parent.line - 1]
        match = re.match(r"^#{1,6}\s+(\d+(?:\.\d+)+)\s+", raw)
        depth = len(match[1].split(".")) if match else parent.level
        if depth < 3:
            continue
        children = []
        for child in nodes[i + 1:]:
            if child.level <= parent.level:
                break
            if child.level == parent.level + 1:
                children.append(child)
        if len(children) == 1:
            warnings.append(f"{parent.title} 单子标题：其下只有一个下级标题 {children[0].title}，"
                            "无意义嵌套；只有一个要素不深化，内容直接写在本级，不补造第二个要素。")
    return warnings


def check(outline_md: Path) -> dict:
    cfg = json.loads((CONFIG / "项目配置.json").read_text(encoding="utf-8"))
    framework = framework_chapter_names(cfg)
    mods = module_names(CONFIG / "需求清单.md")
    items = score_item_names(cfg)
    score_titles = score_title_names(cfg)
    norm_heads = [_norm(h) for h in outline_headings(outline_md)]
    constraints_error = None
    try:
        cons_loaded = load_constraints()
    except ConstraintsError as e:
        cons_loaded, constraints_error = [], str(e)
    cc = constraint_coverage(cons_loaded, norm_heads)
    sc = std_section_coverage(cfg, norm_heads)

    miss_framework = [m for m in framework if not _covered(m, norm_heads)]
    miss_mod = [m for m in mods if not _covered(m, norm_heads)]
    miss_item = [n for n, _ in items if not _covered(n, norm_heads)]
    miss_score_title = [n for n in score_titles if not _covered(n, norm_heads)]
    func_items = [n for n, f in items if f]

    covered_mod = len(mods) - len(miss_mod)
    # 深度：功能设计章存在时，模块应各自成标题（覆盖率即深度达标率）。
    depth_ok = (not func_items) or (mods and not miss_mod)

    # 硬 ERROR：客观无歧义的缺口（模块未落点=深度不足；功能设计章缺需求源）。
    errors = []
    if miss_framework:
        errors.append(f"框架章节未落点（大纲必须在投标文件框架内排）：{'、'.join(miss_framework)}")
    if miss_mod:
        errors.append(f"需求模块未落点（深度不足，未深到最小标题）：{'、'.join(miss_mod)}")
    if func_items and not mods:
        errors.append("有功能设计章但需求清单为空——先跑 extract_requirements.py")
    if miss_item:
        errors.append(f"评分子项未显式落点（须让评委一眼看到对应关系）：{'、'.join(miss_item)}")
    if miss_score_title:
        errors.append(f"评分项标题未显式落点（章内小节/落点缺失）：{'、'.join(miss_score_title)}")
    if constraints_error:
        errors.append(f"约束事实源不可用（须先修复，勿静默跳过）：{constraints_error}")
    if cc["schedule_required"] and not cc["schedule_section_present"]:
        errors.append("有进度约束但大纲无排期节（进度计划/实施计划/…）——进度须照技术规范书排期，不能漏排")
    if sc["std_missing_error"]:
        errors.append(f"config 标记的必备章节缺失（大纲须含）：{'、'.join(sc['std_missing_error'])}")

    warnings = single_child_warnings(outline_md.read_text(encoding="utf-8"))
    if sc["std_missing_warn"]:
        warnings.append("标准常缺章节大纲未见（成品里多单列，确认是否折进他章或补上）："
                        + "、".join(sc["std_missing_warn"])
                        + "。如某项确需，把显示名加进 config/项目配置.json 的『必备章节』升为硬闸。")

    # 冻结要素→大纲主响应位置：与覆盖闸同一入口（单一真源），不另起一条覆盖链。
    # 判据函数仍是 bid_contract.validate_mapping（freeze_bid 冻结时用的同一个）。
    mapping_errors = []
    map_path = CONFIG / "要素大纲对照.json"
    if map_path.exists():
        from bid_contract import read_json as _read_json, validate_mapping
        mapping_errors = validate_mapping(_read_json(map_path), outline_md.read_text(encoding="utf-8"))
        if mapping_errors:
            errors.append("冻结要素主响应位置未唯一落到大纲标题：" + "；".join(mapping_errors[:8])
                          + (f" 等 {len(mapping_errors)} 项" if len(mapping_errors) > 8 else ""))

    return {
        "mapping_errors": mapping_errors,
        "framework_total": len(framework),
        "framework_covered": len(framework) - len(miss_framework),
        "framework_missing": miss_framework,
        "modules_total": len(mods),
        "modules_covered": covered_mod,
        "modules_missing": miss_mod,
        "items_total": len(items),
        "items_missing": miss_item,
        "score_titles_total": len(score_titles),
        "score_titles_covered": len(score_titles) - len(miss_score_title),
        "score_titles_missing": miss_score_title,
        "depth_ok": depth_ok,
        "schedule_required": cc["schedule_required"],
        "schedule_section_present": cc["schedule_section_present"],
        "std_missing_warn": sc["std_missing_warn"],
        "std_missing_error": sc["std_missing_error"],
        "errors": errors,
        "warnings": warnings,
        "passed": not errors,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="大纲覆盖+深度核对")
    ap.add_argument("--outline", default=str(CONFIG / "大纲.md"), help="大纲 md 路径")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    outline = Path(args.outline)
    if not outline.exists():
        print(f"❌ 大纲不存在：{outline}")
        return 2
    r = check(outline)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r["passed"] else 2

    print("大纲覆盖 + 深度核对")
    print("=" * 48)
    print(f"框架章节：覆盖 {r['framework_covered']}/{r['framework_total']}"
          + (f"，漏：{'、'.join(r['framework_missing'])}" if r["framework_missing"] else "  ✅"))
    print(f"需求模块：覆盖 {r['modules_covered']}/{r['modules_total']}"
          + (f"，漏：{'、'.join(r['modules_missing'])}" if r["modules_missing"] else "  ✅"))
    print(f"评分点：覆盖 {r['items_total'] - len(r['items_missing'])}/{r['items_total']}"
          + (f"，漏：{'、'.join(r['items_missing'])}" if r["items_missing"] else "  ✅"))
    print(f"评分项标题：覆盖 {r['score_titles_covered']}/{r['score_titles_total']}"
          + (f"，漏：{'、'.join(r['score_titles_missing'])}" if r["score_titles_missing"] else "  ✅"))
    print(f"深度（深到最小标题=模块）：{'✅ 达标' if r['depth_ok'] else '❌ 不足'}")
    if r.get("schedule_required"):
        print(f"进度节（照规范书排期）：{'✅ 有' if r['schedule_section_present'] else '❌ 缺'}")
    print("-" * 48)
    for w in r.get("warnings", []):
        print(f"⚠️  {w}")
    if r["passed"]:
        print("✅ PASS：需求模块覆盖与深度达标（评分点提醒见上，请确认）。"
              if r.get("warnings") else "✅ PASS：覆盖与深度均达标。")
        return 0
    for e in r["errors"]:
        print(f"❌ {e}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
