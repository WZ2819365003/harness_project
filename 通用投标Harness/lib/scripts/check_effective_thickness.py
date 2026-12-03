#!/usr/bin/env python3
"""
有效厚度闸（深圳VPP教训：字数闸只管"够不够"、不管"是否自然/有料"）。

不再只看总字数，而是核"有效厚度"构成 + 三类水文信号：
  【厚度构成】表格数 / 图数 / 验收口径(≤≥/指标/SLA/口径/达标) / 交付物(报告/手册/清单/记录) /
             流程与阶段(阶段/流程/步骤/闭环/第X日) —— 这些才是"像成熟标书"的实质。
  【水文信号·建议级】
    ① 长段密度：单段 > 长段阈值(默认400字)且其所在 ### 小节无 #### 分层 —— 层次不足/水段。
    ② 连续无图无表：连续 ≥N 个实质段(默认4)之间无 [TABLE]/[IMAGE] —— 图文节奏差。
    ③ 同类段重复度：段落两两相似度高(默认 Jaccard≥0.6) —— 同类论述重复灌水。

只提示、不阻断（有效厚度是"质"的建议，不是硬门禁）。恒返回 0。

用法：python3 lib/scripts/check_effective_thickness.py [草稿/*.md ...]
      不传参则扫描活动项目 草稿/*.md。
"""
from __future__ import annotations
import re
import sys
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT
import figure_plan  # noqa: E402  单一图谱读写零件（兼容 list/object 两形）

DRAFTS = DATA_ROOT / "草稿"

LONG_PARA = 400          # 长段阈值(中文字)
DRY_RUN_STREAK = 4       # 连续无图无表实质段阈值
SIM_THRESHOLD = 0.6      # 段落相似度阈值
# 颗粒度基线（标5 认可版实测：叶子小节均值 3.1段/464字）。健康下限＝每叶子小节 ≥2段 且 ≥300字。
MIN_LEAF_PARAS = 2       # 叶子小节正文段下限
MIN_LEAF_ZH = 300        # 叶子小节中文字下限
STRICT_AVG_PARAS = 2.0   # --strict：平均段/叶子小节 低于此判不达标
STRICT_AVG_ZH = 300      # --strict：平均字/叶子小节 低于此判不达标
# 成品级建议线（优中选优实测：综合能源 3.5段/506字、关键技术二期 4.2段/504字）——把"达标(≥2段/300字)"
# 与"到成品级"分开：达标之上、低于此线时给 ◎ 建议(不阻断)，治"平庸但达标"的松弛（R1 审计）。
EXCELLENT_AVG_PARAS = 3.0
EXCELLENT_AVG_ZH = 450
# 研究/预研究"专题"结构深度下限（标5服务方案每专题~10子节；预研究主体专题<此即结构性偏薄）。
MIN_SUB_PER_TOPIC = 5    # 标题含"专题"的 ## 节，其直辖 ### 子节数下限；包5认可稿专题四为5个
# 预研究专题应含的关键小节（缺则不像"解课题"，只像"报方法"）
PRERESEARCH_KEY_SECTIONS = ("成果应用", "示意结果", "预结果", "预期成果", "验收")
# 视觉密度下限（表+图/千字）。标定：认可稿 包5=2.35、包3=1.87；包1=1.31 偏低。低于此仅建议补表图、不阻断。
# 优先用【数据驱动基准】assets/图表密度基准.json（build_figure_baseline 从成品抽、按路由）；缺则回落此写死值。
VIS_DENSITY_FLOOR = 1.5


def _route_volume_baseline():
    """返回 (路由, 成品字数中位, 成品图数中位)——对成品总量达成比用（catch"密度够但整体偏短"）。"""
    route = None
    try:
        import project_route as _pr
        route = _pr.solution_route(_pr.load_project_config(DATA_ROOT))
    except Exception:
        pass
    try:
        bl = json.loads((Path(__file__).resolve().parents[2] / "assets" / "图表密度基准.json")
                        .read_text(encoding="utf-8")).get("路由基准", {})
        if route and route in bl:
            return route, bl[route].get("中文字数_中位"), bl[route].get("图数_中位")
    except (OSError, ValueError):
        pass
    return route, None, None


def _route_density_baseline():
    """返回 (路由, 成品视觉密度中位, 建议下限)。下限=成品中位×0.7；无基准/无路由则回落写死值。"""
    route = median = None
    try:
        import project_route as _pr
        route = _pr.solution_route(_pr.load_project_config(DATA_ROOT))
    except Exception:
        route = None
    try:
        bl = json.loads((Path(__file__).resolve().parents[2] / "assets" / "图表密度基准.json")
                        .read_text(encoding="utf-8")).get("路由基准", {})
        if route and route in bl:
            median = bl[route].get("视觉密度_每千字_中位")
    except (OSError, ValueError):
        pass
    floor = round(median * 0.7, 2) if median else VIS_DENSITY_FLOOR
    return route, median, floor
# 非实况图（解释技术方案的图：架构/示意/流程）密度下限（张/千字）。经验值：实况图(界面/看板)是展示、
# 不承担解释职责，方案讲不清多因解释性配图太少。低于此仅建议补非实况图、不阻断。
EXPLAIN_FIG_FLOOR = 0.6
# 实况图名/文件的判别词（这些是界面截图类，不计入解释密度）
LIVE_FIG_RE = re.compile(r"界面|看板|大屏|驾驶舱|监控|可视化界面|配置界面|展示界面")
VIS_DENSITY_MIN_CJK = 3000  # 仅对成规模章节体检密度，短章不判

ACCEPT_RE = re.compile(r"[≤≥]|不(?:低于|超过|少于|大于)|达标|指标|SLA|口径|响应时[间限]|可用率|准确率|完整率|偏差")
DELIVER_RE = re.compile(r"报告|手册|清单|记录|台账|方案书|说明书|凭据|证明材料|交付物")
PROCESS_RE = re.compile(r"阶段|流程|步骤|闭环|工序|里程碑|第[\d一二三四五六七八九十]+(?:日|天|阶段|步)")
# 核心方案章：叶子小节的厚度硬判只对"核心技术/服务方案"内容生效（两路由通用），
# 支撑性章节（进度/组织/质量/承诺/团队/设备/实例/指标响应/概况理解/留空占位）保持简洁、不硬判。
# 软件平台类核心＝详细方案/设计方案/功能模块；服务研究类核心＝服务方案/专题。
CORE_SECTION_RE = re.compile(r"详细方案|服务方案|技术方案|设计方案|解决方案|功能模块|平台功能|系统功能|功能建设|平台建设|系统建设|专题")
# 支撑章（即便挂在"技术方案"等核心祖先下也不硬判）——Codex审计反例：`##技术方案>###进度计划>薄叶`被误判核心。
# 祖先链任一命中支撑词即排除出硬判（这些章应保持简洁）。
SUPPORT_SECTION_RE = re.compile(r"进度|计划管控|组织实施|职责|质量管理|质量保证|服务承诺|承诺|团队|人员|设备支撑|实例|技术支持|售后|培训|指标响应|性能指标|可行性|对工作的理解|项目概况|项目特点")
CORE_THIN_RATIO = 0.65   # 核心方案章薄叶占比 > 此即判不达标（防"少数超厚叶拉高均值"蒙混）。
# 标定：认可稿薄叶占比 包3=45%、包5=35%，故阈值取0.65安全高于认可稿；均值(≥2段/≥300字)仍是主判据，此为防蒙混的belt。


def cjk(s: str) -> int:
    return len(re.findall(r"[一-鿿]", s))


def jaccard(a: str, b: str) -> float:
    sa = set(re.findall(r"[一-鿿]{2}", a))  # 2-gram 字对
    sb = set(re.findall(r"[一-鿿]{2}", b))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def analyze(md: Path):
    lines = md.read_text(encoding="utf-8").split("\n")
    tables = sum(1 for l in lines if l.strip().startswith("[TABLE"))
    imgs = sum(1 for l in lines if re.match(r"\[IMAGE", l.strip()))
    # 非实况图（解释技术方案的图）计数：实况图=界面/看板类不计。类型优先取自配图图谱，否则从标记/图名判别。
    plan_types = {}
    plan_f = md.parent.parent / "config" / "配图图谱.json"
    for e in figure_plan.images(plan_f):   # 兼容 list/object 两形
        plan_types[str(e.get("file", "")).split("/")[-1]] = e.get("type", "")
    def _is_live(line: str) -> bool:
        s = line.strip()
        m = re.match(r"\[IMAGE:\s*(实况图|非实况图|流程图|架构图|示意图)。", s)
        if m:
            return m.group(1) == "实况图"
        ma = re.match(r"\[IMAGE_ASSET:\s*([^|\]]+)", s)
        if ma:
            t = plan_types.get(ma.group(1).strip().split("/")[-1])
            if t:
                return t == "实况图"
        return bool(LIVE_FIG_RE.search(s))   # 兜底：按图名/文件名判别
    imgs_live = sum(1 for l in lines if re.match(r"\[IMAGE", l.strip()) and _is_live(l))
    imgs_explain = imgs - imgs_live
    text = "\n".join(lines)
    total_cjk = cjk(text)
    accept = len(ACCEPT_RE.findall(text))
    deliver = len(DELIVER_RE.findall(text))
    proc = len(PROCESS_RE.findall(text))

    # 实质段（非标题/标记/表格行/空行）+ 逐叶子小节 段数/字数（颗粒度）
    # 结构深度：section 计入 ## 二级（否则纯 ## 章会 0 叶子空过）；叶子＝其后无更深标题
    paras = []
    cur_sec = None
    long_no_layer = []
    streak = 0
    max_streak = 0
    # 顺序记录每个 ##/###/#### 节：depth/标题/实质段数/中文字
    sec_seq = []   # [ [depth, title, para, cjk], ... ]
    for i, l in enumerate(lines):
        s = l.strip()
        m = re.match(r"^(#{2,6})\s+(.*)", s)   # 解析到五级(#####/四级编号)：内容常落在最深层，只解析到####会把薄的四级聚合进父级而漏判
        if m:
            depth = len(m.group(1))
            cur_sec = m.group(2)
            sec_seq.append([depth, m.group(2), 0, 0])
            streak = 0
            continue
        # 跳过标记/表/图/引用与"真列表项"（-/* 后接空格或行尾）；**加粗**开头是段落、不跳过。
        is_bullet = bool(re.match(r"^[-*](\s|$)", s))
        if not s or s.startswith(("[", "|", ">")) or is_bullet:
            if s.startswith(("[TABLE", "[IMAGE")):
                streak = 0
            continue
        # 实质正文段
        c = cjk(s)
        if c >= 40:
            paras.append((i + 1, s, cur_sec))
            streak += 1
            max_streak = max(max_streak, streak)
            if sec_seq:
                sec_seq[-1][2] += 1
                sec_seq[-1][3] += c
            if c > LONG_PARA:
                long_no_layer.append((i + 1, cur_sec or "", c))
    # 叶子小节＝其后第一个标题不比它更深（即自身无子标题）；仅对叶子判"薄"，跳过结构性父节
    leaves = []
    for idx, (depth, title, para, cc) in enumerate(sec_seq):
        is_leaf = (idx + 1 >= len(sec_seq)) or (sec_seq[idx + 1][0] <= depth)
        if not is_leaf:
            continue
        # 祖先链：向前逐一取每个更浅深度最近的标题，判断该叶子是否落在"核心方案章"内
        chain, need = [title], depth - 1
        for j in range(idx - 1, -1, -1):
            d = sec_seq[j][0]
            if d <= need:
                chain.append(sec_seq[j][1]); need = d - 1
                if need < 2:
                    break
        has_core = any(CORE_SECTION_RE.search(x or "") for x in chain)
        has_support = any(SUPPORT_SECTION_RE.search(x or "") for x in chain)
        is_core = has_core and not has_support   # 核心方案祖先 且 无支撑章祖先
        leaves.append((title, para, cc, is_core))
    # 专题结构：每个 ## 二级节其下直辖 ### 子节数（判"专题够不够深"）
    topics = []   # [(title, n_sub)]
    for idx, (depth, title, para, cc) in enumerate(sec_seq):
        if depth == 2:
            n_sub = 0
            for j in range(idx + 1, len(sec_seq)):
                if sec_seq[j][0] <= 2:
                    break
                if sec_seq[j][0] == 3:
                    n_sub += 1
            topics.append((title, n_sub))
    # 薄小节：叶子小节 正文段 < MIN_LEAF_PARAS 或 中文 < MIN_LEAF_ZH（方法被压成一段/骨感）
    thin_leaves = [(t, p, cc) for (t, p, cc, _) in leaves
                   if p < MIN_LEAF_PARAS or cc < MIN_LEAF_ZH]
    n_leaf = len(leaves)
    avg_para = sum(p for _, p, _, _ in leaves) / n_leaf if n_leaf else 0.0
    avg_zh = sum(cc for _, _, cc, _ in leaves) / n_leaf if n_leaf else 0.0
    single_para_leaves = [t for (t, p, _, _) in leaves if p <= 1]  # 兼容旧字段
    # 核心方案叶子（两路由通用的厚度硬判对象；支撑/理解/留空章不计入硬判）
    core_leaves = [(t, p, cc) for (t, p, cc, isc) in leaves if isc]
    n_core = len(core_leaves)
    core_avg_para = sum(p for _, p, _ in core_leaves) / n_core if n_core else 0.0
    core_avg_zh = sum(cc for _, _, cc in core_leaves) / n_core if n_core else 0.0
    core_thin = [(t, p, cc) for (t, p, cc) in core_leaves if p < MIN_LEAF_PARAS or cc < MIN_LEAF_ZH]

    # 重复度：相邻及全局抽样两两比较（控制规模，只比同章内）
    dup = []
    for a in range(len(paras)):
        for b in range(a + 1, min(a + 8, len(paras))):
            sim = jaccard(paras[a][1], paras[b][1])
            if sim >= SIM_THRESHOLD:
                dup.append((paras[a][0], paras[b][0], round(sim, 2)))

    return dict(cjk=total_cjk, tables=tables, imgs=imgs, imgs_explain=imgs_explain, accept=accept,
               deliver=deliver, proc=proc, paras=len(paras),
               long_no_layer=long_no_layer, max_streak=max_streak, dup=dup,
               single_para_leaves=single_para_leaves,
               n_leaf=n_leaf, avg_para=avg_para, avg_zh=avg_zh,
               thin_leaves=thin_leaves, topics=topics,
               n_core=n_core, core_avg_para=core_avg_para, core_avg_zh=core_avg_zh,
               core_thin=core_thin)


def main() -> int:
    argv = sys.argv[1:]
    strict = "--strict" in argv
    preresearch = "--preresearch" in argv   # 预研究类：加查专题结构深度+关键小节
    args = [Path(a) for a in argv if not a.startswith("--")]
    if not args:
        args = sorted(DRAFTS.glob("*.md")) if DRAFTS.exists() else []
    if not args:
        print("无草稿可核。", file=sys.stderr)
        return 0

    print("=" * 60)
    print(f"有效厚度核对（{'STRICT·颗粒度不达标则非0退出' if strict else '建议级·不阻断'}）")
    print("=" * 60)
    fail = False
    for md in args:
        if not md.exists():
            continue
        r = analyze(md)
        # 厚度构成密度（每千字）
        k = max(r["cjk"] / 1000, 0.001)
        print(f"\n▪ {md.name}  中文{r['cjk']}字 / 表{r['tables']} / 图{r['imgs']}")
        print(f"   厚度构成：验收口径{r['accept']} 交付物{r['deliver']} 流程阶段{r['proc']}"
              f"（每千字 验收{r['accept']/k:.1f}/交付{r['deliver']/k:.1f}）")
        # 视觉密度（表+图/千字）——建议级：对标成品基准回归，低于下限提示补表图，不阻断（认可稿不判不合格）
        if r["cjk"] >= VIS_DENSITY_MIN_CJK:
            vis = r["tables"] + r["imgs"]
            dens = vis / k
            _route, _median, _floor = _route_density_baseline()
            dflag = "⚠️" if dens < _floor else "✅"
            base = (f"成品基准[{_route}]={_median}/千字，下限{_floor}" if _median
                    else f"认可稿 包3=1.87 包5=2.35；下限{_floor}")
            print(f"   {dflag} 视觉密度：表{r['tables']}+图{r['imgs']}={vis}个 / {dens:.2f}每千字"
                  f"（{base}，偏低宜补表/图承载结果与流程）")
            # 非实况图（解释技术方案的图）密度——单列：实况图是展示、不承担解释职责
            ex = r.get("imgs_explain", r["imgs"])
            edens = ex / k
            eflag = "⚠️" if edens < EXPLAIN_FIG_FLOOR else "✅"
            print(f"   {eflag} 解释性配图密度：非实况图{ex}张（实况图{r['imgs']-ex}张不计）/ {edens:.2f}每千字"
                  f"（下限{EXPLAIN_FIG_FLOOR}，偏低说明技术方案缺解释性架构/示意/流程图，宜补非实况图）")
            # 对成品【总量】达成比（catch"密度够但整体偏短"——密度是每千字、这里比绝对量）
            vroute, vcjk, vimg = _route_volume_baseline()
            if vcjk:
                r_cjk = r["cjk"] / vcjk * 100
                r_img = (r["imgs"] / vimg * 100) if vimg else 0
                vflag = "⚠️" if (r_cjk < 70 or r_img < 70) else "✅"
                print(f"   {vflag} 对成品总量达成比[{vroute}]：字数{r['cjk']}/{vcjk}={r_cjk:.0f}% 图{r['imgs']}/{vimg}={r_img:.0f}%"
                      f"（<70%＝整体偏短/图偏少，密度达标也需加厚到成品量级）")
        # 颗粒度聚合视图（一眼看出系统性偏薄）
        thin = r["thin_leaves"]
        ratio = len(thin) / r["n_leaf"] * 100 if r["n_leaf"] else 0
        under = (r["n_leaf"] >= 5 and (r["avg_para"] < STRICT_AVG_PARAS or r["avg_zh"] < STRICT_AVG_ZH))
        # 厚度硬判（两路由通用·节级归类）：只对"核心方案章"叶子硬判（软件类详细方案/设计方案/功能模块、
        # 服务类服务方案/专题），支撑章（进度/组织/质量/承诺/团队/设备/实例/指标响应/概况理解）与留空章不硬判。
        # 修复前 core_service 只认服务类"服务方案"文件，软件类技术标空洞也过闸（广东电科院标 84/84 薄却退0）。
        core_ratio = len(r["core_thin"]) / r["n_core"] if r["n_core"] else 0.0
        # 门槛降到≥3（少量核心叶也判）；均值低 或 薄叶占比>40% 任一即不达标（防超厚叶拉均值蒙混）。
        core_under = (r["n_core"] >= 3 and (r["core_avg_para"] < STRICT_AVG_PARAS
                      or r["core_avg_zh"] < STRICT_AVG_ZH or core_ratio > CORE_THIN_RATIO))
        flag = "❌" if (strict and core_under) else ("⚠️" if under else "✅")
        print(f"   {flag} 颗粒度（全叶子）：叶子{r['n_leaf']}个 | 均值 {r['avg_para']:.1f}段/{r['avg_zh']:.0f}字 | "
              f"薄{len(thin)}个({ratio:.0f}%) | 基线 ≥{MIN_LEAF_PARAS}段·≥{MIN_LEAF_ZH}字（标5实测3.1段/464字）")
        if r["n_core"]:
            cflag = "❌" if (strict and core_under) else "✅"
            print(f"   {cflag} 核心方案章硬判：核心叶子{r['n_core']}个 | 均值 {r['core_avg_para']:.1f}段/{r['core_avg_zh']:.0f}字 | "
                  f"薄{len(r['core_thin'])}个（核心方案章＝详细/设计/功能模块/服务方案/专题；下限 ≥{MIN_LEAF_PARAS}段·≥{MIN_LEAF_ZH}字）")
            for t, p, cc in r["core_thin"][:10]:
                print(f"        · {p}段/{cc}字  {t[:26]}")
            # 成品级建议线（R1）：确已过下限、但未到成品级 → ◎ 提示（不阻断），把"达标"和"到成品"分开
            floor_met = (r["core_avg_para"] >= MIN_LEAF_PARAS and r["core_avg_zh"] >= MIN_LEAF_ZH
                         and not r["core_thin"])
            if floor_met and (r["core_avg_para"] < EXCELLENT_AVG_PARAS or r["core_avg_zh"] < EXCELLENT_AVG_ZH):
                print(f"   ◎ 成品级建议：核心均值 {r['core_avg_para']:.1f}段/{r['core_avg_zh']:.0f}字 已过下限，但离成品级"
                      f"（实测综合能源3.5段/506字、关键技术二期4.2段/504字）尚有距离——建议核心叶子加厚到 "
                      f"≥{EXCELLENT_AVG_PARAS}段·≥{EXCELLENT_AVG_ZH}字更稳拿分（达标≠到成品）。")
        # 结构深度闸（研究/预研究专题）：标题含"专题"的 ## 节须有足够 ### 子节，否则"少而厚"式偏薄
        shallow_topics = [(t, n) for (t, n) in r.get("topics", []) if "专题" in t and n < MIN_SUB_PER_TOPIC]
        struct_bad = False
        if r.get("topics"):
            research_topics = [(t, n) for (t, n) in r["topics"] if "专题" in t]
            if research_topics:
                sflag = "❌" if (preresearch and shallow_topics) else ("⚠️" if shallow_topics else "✅")
                print(f"   {sflag} 专题结构深度：研究专题{len(research_topics)}个 | "
                      f"子节数 {[n for _, n in research_topics]} | 下限每专题≥{MIN_SUB_PER_TOPIC}子节（标5约10）")
                for t, n in shallow_topics:
                    print(f"        · 偏薄专题（{n}子节<{MIN_SUB_PER_TOPIC}）：{t[:30]}——应补 背景/难点/模型详解(参数表)/示意结果与解读/预期成果验收 等子节")
                if preresearch and shallow_topics:
                    struct_bad = True
        # 预研究关键小节闸：预研究类的服务方案须出现"示意结果/预结果/预期成果/验收"，否则只报方法未解课题
        key_missing = False
        if preresearch and "服务方案" in md.name:
            txt = md.read_text(encoding="utf-8")
            if not any(k in txt for k in PRERESEARCH_KEY_SECTIONS):
                print("   ❌ 预研究缺关键小节：全文未见 示意结果/预结果/预期成果/验收——预研究须真给worked预结果，不能只报方法")
                key_missing = True
        if r["cjk"] > 1500 and r["tables"] == 0:
            print("   ⚠️ 实质章无表格——可枚举内容(字段/参数/口径/阶段)应进表")
        for ln, h3, c in r["long_no_layer"][:5]:
            print(f"   ⚠️ 长段无分层：第{ln}行「{(h3 or '')[:18]}」段{c}字>{LONG_PARA}，建议拆####或配图表")
        if r["max_streak"] >= DRY_RUN_STREAK:
            print(f"   ⚠️ 连续无图无表实质段达 {r['max_streak']} 段（阈值{DRY_RUN_STREAK}）——图文节奏偏枯")
        if thin:
            print(f"   ⚠️ 薄小节 {len(thin)} 个（叶子小节 <{MIN_LEAF_PARAS}段 或 <{MIN_LEAF_ZH}字，方法被压成一段/骨感，"
                  f"应拆成 定位段→机制段→规则/异常段 多段、方法与结果各自成节）：")
            for t, p, cc in thin[:10]:
                print(f"        · {p}段/{cc}字  {t[:26]}")
        for a, b, sim in r["dup"][:4]:
            print(f"   ⚠️ 疑似同类重复：第{a}行 与 第{b}行 相似度{sim}")
        if (strict and core_under) or struct_bad or key_missing:
            fail = True
    print("\n（颗粒度基线源自标5 认可版；--strict 用于研究/服务类撰写后的硬检查点，"
          "均值达标即放行，不追求单纯字数）")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
