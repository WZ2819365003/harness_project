#!/usr/bin/env python3
"""配图缺口盘点：遍历技术标草稿，逐个子功能(#####)报告配了什么图表、还缺什么。

用途：图片增强阶段(第二阶段)自查“图文并茂到没到位”。产出三样——
  ① 每个子功能的配图现状（真截/实况占位/非实况-流程/表）；
  ② 缺口清单（**只认无图无表**——有图或有表即不算缺口）；
  ③ 汇总（图/表总数、实况类占比，仅供参考）。
判断口径（信息化平台标通用，只作建议、不作强制）：
  · **有界面可看**的子功能（驾驶舱/看板/监视/展示/大屏/预警/统计/查询/界面…）→ 宜配图（实况图或示意图皆可）；
  · **讲原理/流程/结构**的子功能（分析/评估/预测/调度/算法/架构/采集/流转/闭环…）→ 宜配图（流程图或示意图）。
  · **实况图不作强制**：某子功能配实况图还是流程/示意图、乃至只配表，按内容自然决定（有的有、有的没有），不硬性要求实况图、也不卡实况占比。
实况图双轨：素材库有对口真实截图用 [IMAGE_ASSET]；无对口真截用原创深色大屏提示词 [IMAGE: 实况图…]。
  · 真实产品截图不受城市名串味限制——投标人即平台厂商时，其真实截图（哪怕带他地部署城市名/示例数据）
    是证明真实能力的首选素材；串味防火墙只约束正文业务文字，不约束展示投标人自有平台的实景截图。

用法：
  python3 lib/scripts/check_figure_coverage.py 草稿/技术标_5.5-5.9.md
  python3 lib/scripts/check_figure_coverage.py 草稿/技术标_5.5-5.9.md --section 5.6   # 只盘某章节
"""
from __future__ import annotations
import re
import sys
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import figure_plan  # noqa: E402  配图图谱的 planned 声明（每功能子项预声明 图数/类型/表数）


def _norm_unit(s: str) -> str:
    """子功能名归一：去编号/空白/标点，供 planned 声明与草稿小节标题匹配。"""
    s = re.sub(r"^#+\s*", "", s.strip())
    s = re.sub(r"^\d+(?:[.．]\d+)*[、.．。\)）\s]*", "", s)
    return re.sub(r"[\s、，,。.：:（）()\-—·/]+", "", s)


def _body_positions(body: str) -> list[str]:
    """按出现顺序返回 body 里视觉件序列：'F'=图（IMAGE/IMAGE_ASSET）、'T'=表（TABLE）。用于 position 契约。"""
    seq = []
    for line in body.splitlines():
        s = line.strip()
        if re.match(r"\[IMAGE", s):
            seq.append("F")
        elif re.match(r"\[TABLE", s, re.I):
            seq.append("T")
    return seq


def check_planned(subs, plan_by_unit: dict, modules=None, asset_types=None) -> list:
    """按 planned 声明核每功能子项【图数/图类型/表数/位置】是否达标，并【双向】核声明的单元是否都在正文。
    声明单元先按叶子小节匹配；叶子里找不到时再按上一级（模块）整块匹配——功能子项落在 #### 层的
    框架（导语段 + 若干 ##### 叶子）由模块整块计图表。返回违规串列表。"""
    if not plan_by_unit:
        return []
    TYPE_ALIAS = {"实况图": "live", "非实况图": "diag", "流程图": "diag", "架构图": "diag", "示意图": "diag"}
    viol = []
    seen_units = set()
    leaf_units = {_norm_unit(t) for _m, t, _b in subs}
    candidates = [(t, b) for _m, t, b in subs]
    candidates += [(t, b) for t, b in (modules or []) if _norm_unit(t) not in leaf_units]
    for title, body in candidates:
        decl = plan_by_unit.get(_norm_unit(title))
        if not decl or _norm_unit(title) in seen_units:
            continue
        seen_units.add(_norm_unit(title))
        a, li, d, tb = classify(body)
        got_fig = a + li + d
        need = int(decl.get("min_figures", 1) or 0)
        if got_fig < need:
            viol.append(f"{title}：图 {got_fig}<声明 {need}")
        want_types = decl.get("types") or []
        if want_types:
            have = set()
            if li:
                have.add("live")
            if d:
                have.add("diag")
            for ref in re.findall(r"\[IMAGE_ASSET:\s*([^|\]]+)", body):
                kind = (asset_types or {}).get(str(Path(ref.strip())), "非实况图")
                have.add(TYPE_ALIAS.get(kind, "diag"))
            miss_t = [t for t in want_types if TYPE_ALIAS.get(t, "diag") not in have]
            if miss_t:
                viol.append(f"{title}：缺声明图类型 {miss_t}")
        need_tb = int(decl.get("min_tables", 0) or 0)   # P2-2：表数
        if tb < need_tb:
            viol.append(f"{title}：表 {tb}<声明 {need_tb}")
        pos = str(decl.get("position", "")).strip()      # P2-2：位置契约（声明含表时须图在表前，不图表连排）
        if pos and ("图" in pos and "表" in pos):
            seq = _body_positions(body)
            if "F" in seq and "T" in seq and seq.index("T") < seq.index("F"):
                viol.append(f"{title}：位置不符声明（表出现在图之前，应段→图→段→表）")
    # 双向：声明了却在正文找不到该单元（漏写整块）→ 违规（P2-2）
    for norm_unit, decl in plan_by_unit.items():
        if norm_unit not in seen_units:
            viol.append(f"{decl.get('unit', norm_unit)}：声明了配图但正文无此功能子项小节（漏写）")
    return viol


LIVE_KW = re.compile(r"驾驶舱|看板|监视|监控|展示|大屏|数字孪生|预警|告警|运行统计|历史数据|查询|列表|精细化|界面|联动")
DIAGRAM_KW = re.compile(r"分析|评估|预测|调度|优化|适配|复盘|老化|均衡|一致性|寿命|架构|平台|采集|转发|存储|边缘|续传|流转|流程|机制|折旧|巡检|维修|退役|审批|计算|统计")


def classify(body: str) -> tuple[int, int, int, int]:
    asset = len(re.findall(r"\[IMAGE_ASSET:", body))
    live = len(re.findall(r"\[IMAGE:\s*实况图", body))
    # 示意/流程类：非实况图 / 流程图 / 架构图 / 示意图 均计入（作者用哪种标签都算图）
    diag = len(re.findall(r"\[IMAGE:\s*(?:非实况图|流程图|架构图|示意图)", body))
    tbl = len(re.findall(r"\[TABLE:", body))
    return asset, live, diag, tbl


def parse_subsections(lines: list[str], section: str | None,
                      module_prefix: str = "#### ", leaf_prefix: str = "##### "):
    """产出 [(module_title, sub_title, body_lines)]，只覆盖 --section 指定的 ## 章内（缺省全覆盖）。
    默认 #### 为模块、##### 为盘点叶子；层级更浅的项目可传 ("### ", "#### ") 降级盘点。"""
    out, in_scope = [], section is None
    module = None
    cur_title, cur_body = None, []
    deeper = leaf_prefix + "#"  # 叶子层再往下的标题并入正文，不再切块

    def flush():
        if cur_title is not None:
            out.append((module, cur_title, "\n".join(cur_body)))

    for ln in lines:
        s = ln.strip()
        if s.startswith("## ") and not s.startswith("### "):
            if section is not None:
                in_scope = s[3:].strip().startswith(section)
        if not in_scope:
            continue
        if s.startswith(module_prefix) and not s.startswith(module_prefix + "#"):
            flush(); cur_title, cur_body = None, []
            module = s[len(module_prefix):].strip()
        elif s.startswith(leaf_prefix) and not s.startswith(deeper):
            flush(); cur_title, cur_body = s[len(leaf_prefix):].strip(), []
        elif cur_title is not None:
            cur_body.append(ln)
    flush()
    return out


def parse_modules(lines: list[str], section: str | None, module_prefix: str = "#### "):
    """产出 [(module_title, body)]：模块标题到下一个同级或更浅标题之间的全部内容（含导语段与各叶子）。"""
    level = len(module_prefix.strip())
    out, in_scope = [], section is None
    cur_title, cur_body = None, []
    for ln in lines:
        s = ln.strip()
        if s.startswith("## ") and not s.startswith("### ") and section is not None:
            in_scope = s[3:].strip().startswith(section)
        m = re.match(r"^(#+)\s", s)
        if m and len(m.group(1)) <= level:
            if cur_title is not None:
                out.append((cur_title, "\n".join(cur_body)))
            cur_title, cur_body = None, []
            if in_scope and len(m.group(1)) == level:
                cur_title = s[len(module_prefix):].strip()
            continue
        if cur_title is not None:
            cur_body.append(ln)
    if cur_title is not None:
        out.append((cur_title, "\n".join(cur_body)))
    return out


def parse_units(lines: list[str], section: str | None):
    """先按 ####/##### 盘点；全文没有 ##### 时降级按 ###/####（泛用性：
    有的框架层级浅、功能小节只到 #### 一层，不应报"未找到子功能"）。"""
    subs = parse_subsections(lines, section)
    if subs:
        return subs, "#####"
    subs = parse_subsections(lines, section, module_prefix="### ", leaf_prefix="#### ")
    return subs, "####"


def leaf_scope(lines: list[str], leaf_level: str) -> dict:
    """(模块, 叶子标题) → 是否算"子功能"缺口口径。
    有 ##### 时叶子就是功能子项，全算；降级按 #### 盘点时，叶子可能只是实施/培训/运维等支撑章的
    机制要点——沿用厚度闸的核心/支撑判据（单一真源 check_effective_thickness），只盘核心方案章内的叶子。"""
    if leaf_level == "#####":
        return {}
    from check_effective_thickness import CORE_SECTION_RE, SUPPORT_SECTION_RE
    scope, chapter, module = {}, "", ""
    for ln in lines:
        s = ln.strip()
        if s.startswith("## ") and not s.startswith("### "):
            chapter, module = s[3:].strip(), ""
        elif s.startswith("### ") and not s.startswith("#### "):
            module = s[4:].strip()
        elif s.startswith("#### ") and not s.startswith("##### "):
            chain = [chapter, module, s[5:].strip()]
            core = any(CORE_SECTION_RE.search(x) for x in chain)
            support = any(SUPPORT_SECTION_RE.search(x) for x in chain)
            scope[(module, s[5:].strip())] = core and not support
    return scope


def exemptions(cfg_path: Path) -> dict:
    """项目配置『配图豁免』：{小节标题: 理由}——书面豁免须写理由，空理由不算豁免。"""
    import json
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8")).get("配图豁免", {}) or {}
    except (OSError, ValueError):
        return {}
    return {_norm_unit(k): v for k, v in raw.items() if str(v).strip()}


P2P_HEAD = re.compile(r"^##\s+.*(点对点|逐条应答)")


def drop_point_to_point(lines: list[str]) -> list[str]:
    """点对点应答节（## …点对点…）里的 #### 是招标条款分组小标题，不是功能子项，不盘配图。"""
    out, skip = [], False
    for ln in lines:
        if ln.startswith("## ") or ln.startswith("# "):
            skip = bool(P2P_HEAD.match(ln))
        if not skip:
            out.append(ln)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("draft", help="技术标草稿 md 路径")
    ap.add_argument("--section", help="只盘某章节前缀（如 5.6）")
    ap.add_argument("--strict", action="store_true",
                    help="闸模式：存在缺口即退出码 1（图片增强收口时用，缺口须补齐或书面豁免）")
    ap.add_argument("--min-images", type=int, default=0,
                    help="整稿图数下限（含真截/实况占位/示意流程；对标成品量级，如 40）；不达标 strict 下退出码 1")
    args = ap.parse_args()

    p = Path(args.draft)
    if not p.exists():
        print(f"❌ 草稿不存在: {p}", file=sys.stderr)
        return 1
    subs, leaf_level = parse_units(drop_point_to_point(p.read_text(encoding="utf-8").splitlines()), args.section)
    if not subs:
        print("（未找到子功能小节：##### 与 #### 两级均无）")
        return 0
    # planned 声明（config/配图图谱.json 的 planned 段，可空）——按功能子项名归一建索引
    plan_path = figure_plan.figure_plan_path(p.parent.parent)
    plan_by_unit = {_norm_unit(d.get("unit", "")): d
                    for d in figure_plan.planned(plan_path)
                    if d.get("unit") and
                    (not d.get("source_draft") or Path(str(d["source_draft"])).name == p.name)}
    asset_types = {str(Path(str(d["file"]))): str(d.get("type", ""))
                   for d in figure_plan.images(plan_path) if d.get("file")}
    if leaf_level == "####":
        print("（全文无 ##### 子功能，已降级按 #### 小节盘点）")

    all_lines = drop_point_to_point(p.read_text(encoding="utf-8").splitlines())
    scope = leaf_scope(all_lines, leaf_level)
    exempt = exemptions(p.parent.parent / "config" / "项目配置.json")
    tot = {"asset": 0, "live": 0, "diag": 0, "tbl": 0}
    gaps, skipped = [], []
    last_mod = None
    for module, title, body in subs:
        if module != last_mod:
            print(f"\n【{module}】")
            last_mod = module
        a, li, d, tb = classify(body)
        tot["asset"] += a; tot["live"] += li; tot["diag"] += d; tot["tbl"] += tb
        tags = []
        if a: tags.append(f"真截×{a}")
        if li: tags.append(f"实况占位×{li}")
        if d: tags.append(f"示意/流程×{d}")
        if tb: tags.append(f"表×{tb}")
        status = "、".join(tags) if tags else "—— 无图无表"
        # 缺口只认"无图无表"；配实况图还是流程/示意图不作强制（有的有、有的没有，按内容自然决定）。
        want_live = bool(LIVE_KW.search(title))
        want_diag = bool(DIAGRAM_KW.search(title))
        advice = ""
        if a + li + d == 0 and tb == 0 and scope.get((module, title), True) is False:
            advice = "（支撑章机制要点，不按子功能盘缺口）"
        elif a + li + d == 0 and tb == 0 and (_norm_unit(title) in exempt or _norm_unit(module or "") in exempt):
            # 豁免可落在叶子本身，或其上级模块（该模块总表/总图统一承载各机制要点）
            advice = f"（书面豁免：{exempt.get(_norm_unit(title)) or exempt.get(_norm_unit(module or ''))}）"
            skipped.append((title, exempt.get(_norm_unit(title)) or exempt.get(_norm_unit(module or ''))))
        elif a + li + d == 0 and tb == 0:
            if want_live:
                advice = "← 建议配图（有界面可看，可选实况图或示意图）"
            elif want_diag:
                advice = "← 建议配图（讲原理/流程，可选流程图或示意图）"
            else:
                advice = "← 建议补 1 图"
            gaps.append((title, advice))
        print(f"  {title[:26]:26s} | {status}  {advice}")

    imgs = tot["asset"] + tot["live"] + tot["diag"]
    live_total = tot["asset"] + tot["live"]
    # 全文图量（含 ##/### 散文小节里的架构/流程/甘特等章节级图）——图量下限按全文口径核，
    # 避免章节级图对下限"隐形"；缺口（无图无表）仍按子功能口径盘（上方 gaps）。
    full = p.read_text(encoding="utf-8")
    doc_asset, doc_live, doc_diag, _ = classify(full)
    doc_imgs = doc_asset + doc_live + doc_diag
    print("\n" + "=" * 60)
    extra = doc_imgs - imgs
    tail = f"（另有章节级图 {extra} 张，全文图 {doc_imgs}）" if extra > 0 else ""
    print(f"汇总：图 {imgs}（真截{tot['asset']} + 实况占位{tot['live']} + 示意/流程{tot['diag']}）｜ 表 {tot['tbl']}｜ 视觉件 {imgs + tot['tbl']}{tail}")
    print(f"实况类（真截+实况占位）：{live_total}  占图 {round(100*live_total/imgs) if imgs else 0}%")
    if gaps:
        print(f"\n缺口清单（{len(gaps)} 项）：")
        for title, advice in gaps:
            print(f"  · {title}  {advice}")
    else:
        print("\n✓ 每个子功能均有图或表，无明显缺口。")

    if skipped:
        print(f"\n配图豁免（需人工确认）（{len(skipped)} 项，来自项目配置『配图豁免』）：")
        for title, why in skipped:
            print(f"  ◇ {title} —— 理由：{why}")

    module_prefix = "#### " if leaf_level == "#####" else "### "
    modules = parse_modules(p.read_text(encoding="utf-8").splitlines(), args.section, module_prefix)
    plan_viol = check_planned(subs, plan_by_unit, modules, asset_types=asset_types)
    if plan_by_unit:
        if plan_viol:
            print(f"\n配图预声明未达标（{len(plan_viol)} 项，图谱 planned 声明 vs 草稿实况）：")
            for v in plan_viol:
                print(f"  · {v}")
        else:
            print(f"\n✓ 配图预声明全部达标（核 {len(plan_by_unit)} 个功能子项）。")

    failed = False
    if args.min_images and doc_imgs < args.min_images:
        print(f"\n❌ 全文图数 {doc_imgs} < 下限 {args.min_images}（对标成品量级/评委预期），继续补图。")
        failed = True
    if args.strict and gaps:
        print(f"\n❌ strict 闸：存在 {len(gaps)} 项缺口，补齐或逐项书面豁免后方可出件。")
        failed = True
    if args.strict and plan_viol:
        print(f"\n❌ strict 闸：配图预声明 {len(plan_viol)} 项未达标（数量/类型按图谱 planned 补齐）。")
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
