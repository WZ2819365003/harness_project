#!/usr/bin/env python3
"""检查草稿是否存在"一口气泛写"与样板占位风险。

这个脚本只读不改文件，适合在写作者输出后、审查者评审前运行。
它不是内容质量终审，主要拦截结构性问题并提示颗粒度风险：
- 草稿仍残留"样板待确认"等占位文本；
- 系统详细功能设计中的功能模块没有继续拆到子功能。
- 提示二级/子功能是否疑似只列名、未按"总述 + 子功能逐段展开"写厚。
- 项目实施、运维售后等服务方案类小节是否缺少 H4 分层，培训计划是否缺少成套结构。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Issue:
    level: str
    code: str
    message: str


# V3 将写作厚度和段落节奏作为提示；占位、串味、标题错层等仍由机械闸处理。
QUALITY_SIGNALS = {
    "function_module_not_deepened", "visuals_stacked_no_rhythm",
    "service_subsection_lacks_h4", "service_h4_too_thin", "training_plan_not_structured",
    "implementation_phase_lacks_time", "outline_artifact_in_body", "bidder_term_in_body",
    "meta_scaffold_in_body", "image_prompt_too_thin",
}


def grade_issues(issues: list[Issue]) -> list[Issue]:
    return [Issue("WARN", i.code, i.message) if i.code in QUALITY_SIGNALS else i for i in issues]


# 每类问题配"往哪改"的方向，给写作者 agent 迭代指路（hook 拦截时一并回传）。
FIX_HINTS: dict[str, str] = {
    "pending_sample_placeholder": "把“样板待确认”占位替换为正式正文；样板锁风格确认后再铺开全章。",
    "function_module_not_deepened": "该功能模块拆到 ##### 子功能，每个子功能单独成段写：业务场景/操作对象/关键字段/处理规则或接口/异常权限/输出留痕。",
    "function_module_lacks_table_or_image": "内容成稿阶段先用 [TABLE: …] 承载字段、规则、指标或计划；图片增强阶段再补 [IMAGE: …] 解释流程、界面或架构。",
    "multi_child_function_not_expanded": "标题含多个子项，按“总述 + 每个子功能单独自然段展开”重写，自然段≥3。",
    "function_subsection_too_thin": "写到实现级颗粒度（场景/字段/规则/异常/输出），中文正文≥260字，别停在“支持某某功能”。",
    "function_subsection_single_para": "子功能挤成单个大段＝空洞头号形态（中山二期教训）。按“定位段（是什么/在业务链路的定位）→机制段（怎么干：监测采集哪些指标、什么规则/接口/算法、如何校验闭环）→收束段（写本节**特有**的异常/权限限制、输出留痕或形成的能力，须含本节新增信息；禁止各子功能复制同一套通用权限留痕/预期价值尾段——那是另一种机械化）”拆成≥2个自然段，别单大段密堆。",
    "function_subsection_lacks_operational_detail": "按评委阅读路径补齐：这块是什么、准备怎么干（监测/采集哪些指标，采用什么规则/接口/算法，如何校验/闭环）、最终能形成什么能力或验收输出。",
    "table_may_replace_narrative": "表格只作字段/规则辅助，正文须有≥2段叙述，不能用表替代正文。",
    "adjacent_visuals_no_prose": "两个图表之间补一句引出句或一段正文，改成“段→图→段→图→段→表”，不要图表连排糊在一起；插图别插在句子中间，插到自然段末尾。",
    "visuals_stacked_no_rhythm": "把单个大段按语义拆成 2~4 个自然段（定位/机制/异常收束），图插第 1 段后、表插第 2 段后、收束段殿后，形成“段→图→段→表→段”节奏；禁止“一大段+表+图”堆在一起。",
    "service_subsection_lacks_h4": "先判断是否含多个独立要素；有多个时按职责/流程/对象/控制点分层。三级只有一个要素不深化，直接在本级写透，不凭篇幅增设同名子标题。",
    "service_h4_too_thin": "把实际独立要素写到实现级（职责/流程/对象/控制点/交付物/留痕）；只有一个要素时并回三级标题，不为凑两个四级标题补造内容。",
    "service_subsection_lacks_visual_structure": "内容成稿阶段补组织/计划/矩阵/SLA/考核/台账等 [TABLE]，图片增强阶段补流程/体系/甘特等 [IMAGE]，每个图表前加引出句。",
    "service_subsection_lacks_execution_detail": "补职责分工/操作流程/交付物/质量控制点/留痕台账/验收口径等执行落地表述，别停在原则性描述。",
    "training_plan_not_structured": "内容成稿阶段先把培训计划拆成 目标/对象/内容/形式/实施/保障/考核 七个 #### 小节，并配≥3张内容表；图片增强阶段再配≥1张体系或路径图。",
    "image_prompt_too_thin": "[IMAGE] 提示词要详细且自包含（生图模型只收到提示词、无上下文）：开头点明“什么系统的什么图”，再写主体/构图布局/关键内容(指标/节点/对象)/配色/全中文标注，正文 ≥35 中文字。",
    "image_live_not_dark": "实况图(界面/大屏)改成深色科技数据大屏风格（深蓝近黑底、青蓝辉光描边、橙黄高亮、3D等距图标、顶部KPI指标卡、16:9宽屏），严禁“浅色/白底”通用 SaaS 风。",
    "implementation_phase_lacks_time": "实施进度每个阶段要标注时间排期（起止时间或自合同生效起算的日历天+历时），在阶段描述正文里内联写出，如“第一阶段……（第 1—15 日，历时 15 天）”；内容成稿阶段同步配总体进度排期表（阶段｜起止｜历时｜交付物）。",
    "outline_artifact_in_body": "投标正文删除大纲对齐用的标记：删「- 需求落点：…」整行、删标题里的「（6分）/（评分8分…）」——这些是给评委看的应试痕迹，绝不能进成品。",
    "bidder_term_in_body": "技术标正文自称统一用「我方」，删除「投标人」字眼（如「待投标人提供」→「待我方提供」）；「投标人」是招标文件/评审口气，进了投标正文读作第三人称、属应试痕迹。〔…〕占位批注内的填写提示语不在此限。",
    "meta_scaffold_in_body": "删除正文里的「预研究/预结果」等写作指导元词——这是「怎么写」的思想（真去做研究、给真实结果），不是标书用语；写进正文＝把写作脚手架暴露给评委（同「投标人/应试痕迹」）。改写为实质研究表述：把研究对象的真实内容（技术路线/市场格局/商业模式/产业化路径/评价结论）直接写出来，甲方内部数值才标「（实际以甲方提供资料为准）」。",
    "heading_level_mismatch": "标题层级按编号位数定：5.1→## 二级、5.1.1→### 三级、5.3.1.1→#### 四级；子代理若把 5.1.1 写成 ## 会塌层，合成时按编号位数归一。",
    "single_child_heading": "三级标题只有一个四级要素时，将该内容并回三级；保留正文和图表，删除冗余子标题，同步大纲及主响应位置，不补造第二个子标题。若唯一子标题下还有真实子项，相应提升其层级；招标指定固定层级时记录依据。",
    "image_prompt_missing_spec": "[IMAGE] 提示词结尾加通用出图要求：16:9 横版输出、要素简洁文字少、布局工整逻辑清晰、图中不加标题（标题只在 caption）。",
    "text_stage_has_visual_marker": "内容成稿阶段允许正文与 [TABLE]，但不插 [IMAGE]/[IMAGE_ASSET]；图片等正文稳定后再做增强。",
    "new_content_too_many_h4": "单次只深写一个 #### 模块，拆成多次输出、逐块过审再合并；一口气写多个模块易颗粒度变粗。",
    "new_content_too_many_h5": "单次深写的 ##### 子功能过多，拆成多次输出、逐块过审再合并，保证每块写到实现级颗粒度。",
    "content_leak": "串味黑名单词属既往项目专名/概念，删改回本项目语境；若该词在本项目确属合法（如恰为本项目城市），从 config/串味黑名单.md 词表小节移除该词后重跑。",
    "prose_enumeration": "减量法：可枚举清单（对象/字段/参数/功能项）进 [TABLE]，正文只留'为什么这么设计、怎么运转、有什么用'的论证；同类项超过 3 个就该进表，别在正文里'支持A、B、C、D…'。",
    "overcommit_staffing": "删除AB角/B角/备岗/互备/全员驻场等加人表述。人员变更统一写：关键人员保持稳定，未经采购方书面同意不更换；确需更换的，经采购方同意后于10个工作日内补充资格能力不低于原人员的接替人员并完成交接；临时缺位由项目经理调配组内人员承接。驻场照招标原文写（见 assets/contracts/成本边界原则.md）。",
    "overcommit_formula": "删除公式，改为业务规则的文字描述（如'按可调能力占比分配，分配值不超过资源可调上限'），注明'具体参数于需求调研阶段与采购方确认'。仅当招标明确要求给出计算方法时，在 config 设 \"允许公式\": true。",
    "overcommit_percent": "招标原文没有的高标准指标（如回归通过率100%、需求覆盖率100%）不自设，改写为'达到测试计划约定标准''无致命、严重缺陷遗留'。",
    "unfilled_placeholder": "〔待投标人提供…〕等留白须在交付前填实或删除。",
    "duplicate_image_asset": "同一张真实截图全章只允许用一次：第二个图位换其他对口截图，或改原创深色大屏提示词占位 [IMAGE: 实况图。…]；一图两插到 docx 后是必拦事故（装配闸【重复配图】ERROR）。",
    "repeated_para_opening": "段落开头句式求变：论点句/机制句/场景句交替起笔，别连续多段同一前缀（'在××上，''本模块''本系统'）；结构随内容变，复杂用总分、单一自然铺陈、算法按问题-方法-实现-效果。",
}


def format_issue(issue: Issue, with_hint: bool = True) -> str:
    """渲染一条问题为“标记 [code] 信息 → 怎么改”。"""
    mark = "❌" if issue.level == "ERROR" else "⚠️"
    line = f"{mark} [{issue.code}] {issue.message}"
    hint = FIX_HINTS.get(issue.code)
    if with_hint and hint:
        line += f"\n    ↳ 怎么改：{hint}"
    return line


H2_RE = re.compile(r"^##\s+(.+)")
H3_RE = re.compile(r"^###\s+(.+)")
H4_RE = re.compile(r"^####\s+(.+)")
H5_RE = re.compile(r"^#####\s+(.+)")
TABLE_RE = re.compile(r"^\[TABLE:")
IMAGE_RE = re.compile(r"^\[IMAGE:")
# 真实素材直插标记：[IMAGE_ASSET: 素材库/xxx.png | 图名]。算作"已满足图"，但不套 AI 提示词那套校验。
IMAGE_ASSET_RE = re.compile(r"^\[IMAGE_ASSET:")
ANY_IMAGE_RE = re.compile(r"^\[IMAGE(_ASSET)?:")
# 解析 [IMAGE: <类型>。<提示词>]，用于提示词质量闸（详细·自包含·按类型风格）
IMAGE_PROMPT_RE = re.compile(r"^\[IMAGE:\s*([^。\]]+)。\s*(.+?)\s*\]\s*$")
IMG_PROMPT_MIN_CJK = 35
# 实施进度：阶段描述必须标注时间排期（反复踩坑点）
PHASE_RE = re.compile(r"第[一二三四五六七八九十]+阶段")
TIME_RE = re.compile(r"(第\s*)?\d+\s*[—\-–~至到]\s*\d+\s*[日天周月]|\d+\s*个?(自然|工作)?[日天周月年]|20\d\d\s*[年./-]")
PENDING_RE = re.compile(r"(样板待确认|待确认样板|确认\s*\d+(?:\.\d+)*\s*样板颗粒度后)")
DETAIL_OBJECT_RE =re.compile(r"(企业|户号|用户|客户|设备|场站|电站|储能|光伏|逆变器|PCS|BMS|电表|计量|终端|负荷|台账|模型|产品编码|合同|工单|角色)")
DETAIL_METHOD_RE = re.compile(r"(采集|监测|计算|校验|解析|下发|调度|预测|告警|阈值|权限|接口|协议|算法|版本|闭环|留痕|审核|核验|对账|结算|同步|上送|下钻|联动|规则|清洗)")
DETAIL_OUTPUT_RE = re.compile(r"(输出|验收|报表|档案|记录|日志|曲线|清单|结果|看板|报告|追溯|台账)")
SERVICE_H2_RE = re.compile(r"(项目实施方案|实施方案|系统运维|运维及售后|售后服务|保障服务|质量保障|进度保障|安全保障|质保保障|培训保障)")
# 功能设计区识别：机制层不绑死某个固定章节名/层级。凡标题命中下列词的小节
# （无论 ## / ### / ####），其下层即按"功能模块·子功能"做深度闸；区到下一个同级或更高级标题止。
# 负向后顾排除"非功能设计"——"系统非功能设计"是标准的非功能需求章（性能/可靠/安全），
# 语义与"功能设计"相反，却含"功能设计"子串；不排除会把其 #### 误判为待拆子功能的功能模块。
FUNC_DESIGN_RE = re.compile(r"(系统详细功能设计|详细功能设计|(?<!非)功能设计|功能模块|平台功能|系统功能)")
TRAINING_TITLE_RE = re.compile(r"(培训计划|培训方案|培训服务)")
TRAINING_REQUIRED_RE = (
    re.compile(r"(总体目标|培训目标)"),
    re.compile(r"(对象|角色)"),
    re.compile(r"(内容体系|内容模块|培训内容)"),
    re.compile(r"(形式|方法)"),
    re.compile(r"(实施计划|实施路径|培训计划)"),
    re.compile(r"(保障体系|培训保障|教材|师资|环境)"),
    re.compile(r"(考核|效果跟踪|满意度|复训)"),
)


def _next_heading_index(lines: list[str], start: int, patterns: tuple[re.Pattern[str], ...]) -> int:
    for j in range(start + 1, len(lines)):
        if any(pattern.match(lines[j]) for pattern in patterns):
            return j
    return len(lines)


def _heading_level(line: str) -> tuple[int, str] | tuple[None, None]:
    m = re.match(r"^(#{2,6})\s+(.+)", line)
    if m:
        return len(m.group(1)), m.group(2).strip()
    return None, None


def _design_regions(lines: list[str]) -> list[tuple[int, int]]:
    """功能设计区的 (start, end) 行范围。区由命中 FUNC_DESIGN_RE 的标题（## / ### / ####）开启，
    到下一个同级或更高级标题止——与具体章节名、所在层级解耦（泛用性）。"""
    regions: list[tuple[int, int]] = []
    open_level: int | None = None
    start: int | None = None
    for i, line in enumerate(lines):
        lvl, title = _heading_level(line)
        if lvl is None:
            continue
        if open_level is not None and lvl <= open_level:
            regions.append((start, i))  # type: ignore[arg-type]
            open_level, start = None, None
        if open_level is None and lvl <= 4 and FUNC_DESIGN_RE.search(title):
            open_level, start = lvl, i
    if open_level is not None:
        regions.append((start, len(lines)))  # type: ignore[arg-type]
    return regions


def _headings_in_regions(lines: list[str], heading_re: re.Pattern[str],
                         end_patterns: tuple[re.Pattern[str], ...]) -> list[tuple[str, int, int]]:
    out: list[tuple[str, int, int]] = []
    for rs, re_end in _design_regions(lines):
        for i in range(rs, re_end):
            m = heading_re.match(lines[i])
            if m:
                end = min(_next_heading_index(lines, i, end_patterns), re_end)
                out.append((m.group(1).strip(), i, end))
    return out


def _blocks(lines: list[str]) -> list[tuple[str, int, int]]:
    """功能设计区内的 H4 模块块 (title, start, end)。"""
    return _headings_in_regions(lines, H4_RE, (H2_RE, H3_RE, H4_RE))


def _blocks_by(lines: list[str], match_title) -> list[tuple[str, int, int]]:
    """标题命中 match_title 的 H2/H3 小节块 (title, start, end)。

    供需要"只在某类小节内检查"的规则使用——全文扫描会把其他章节里
    对该主题的顺带引用误判成本章内容（实测：建议章的"建议在第一阶段启动"
    被实施进度闸当成阶段定义）。
    """
    out: list[tuple[str, int, int]] = []
    for i, line in enumerate(lines):
        m = H2_RE.match(line) or H3_RE.match(line)
        if m and match_title(m.group(1).strip()):
            out.append((m.group(1).strip(), i, _next_heading_index(lines, i, (H2_RE, H3_RE))))
    return out


def _service_h3_blocks(lines: list[str]) -> list[tuple[str, int, int]]:
    """Return H3 blocks inside implementation / O&M service sections."""
    in_service = False
    starts: list[tuple[str, int]] = []
    for i, line in enumerate(lines):
        h2 = H2_RE.match(line)
        if h2:
            in_service = bool(SERVICE_H2_RE.search(h2.group(1)))
            continue
        if in_service:
            m = H3_RE.match(line)
            if m:
                starts.append((m.group(1).strip(), i))
    out: list[tuple[str, int, int]] = []
    for title, start in starts:
        end = _next_heading_index(lines, start, (H2_RE, H3_RE))
        out.append((title, start, end))
    return out


def _h5_blocks_inside_design(lines: list[str]) -> list[tuple[str, int, int]]:
    """功能设计区内的 H5 子功能块 (title, start, end)。"""
    return _headings_in_regions(lines, H5_RE, (H2_RE, H3_RE, H4_RE, H5_RE))


def _narrative_stats(body: list[str]) -> tuple[int, int]:
    paras = [
        line.strip()
        for line in body
        if line.strip()
        and not line.startswith("|")
        and not TABLE_RE.match(line)
        and not ANY_IMAGE_RE.match(line)
    ]
    cjk_chars = len(re.findall(r"[\u4e00-\u9fff]", "".join(paras)))
    return len(paras), cjk_chars


def _operational_detail_categories(body: list[str]) -> set[str]:
    narrative = "\n".join(
        line.strip()
        for line in body
        if line.strip()
        and not line.startswith("|")
        and not TABLE_RE.match(line)
        and not ANY_IMAGE_RE.match(line)
    )
    table_text = "\n".join(line.strip() for line in body if line.strip() and not ANY_IMAGE_RE.match(line))
    categories: set[str] = set()
    if DETAIL_OBJECT_RE.search(table_text):
        categories.add("对象/字段")
    if DETAIL_METHOD_RE.search(table_text):
        categories.add("规则/接口/算法")
    if DETAIL_OUTPUT_RE.search(narrative):
        categories.add("输出/价值")
    return categories


def _h4_titles(body: list[str]) -> list[str]:
    titles = []
    for line in body:
        m = H4_RE.match(line)
        if m:
            titles.append(m.group(1).strip())
    return titles


def _h4_subblocks(body: list[str]) -> list[tuple[str, list[str]]]:
    """把一段 H3 正文按其下的 #### 四级标题切成 (标题, 该H4正文) 列表。"""
    starts = [(i, m.group(1).strip()) for i, line in enumerate(body) if (m := H4_RE.match(line))]
    out: list[tuple[str, list[str]]] = []
    for k, (idx, title) in enumerate(starts):
        end = starts[k + 1][0] if k + 1 < len(starts) else len(body)
        out.append((title, body[idx + 1:end]))
    return out


# 服务方案 H4 子块"写厚"阈值：每个四级标题正文中文≥SERVICE_H4_DEEP_CJK 且至少 1 自然段，
# 长服务 H3（≥500字）须有 ≥SERVICE_H4_MIN_DEEP 个写厚的 H4，否则视为"只加标题不写内容"。
SERVICE_H4_DEEP_CJK = 100
SERVICE_H4_MIN_DEEP = 2
# 服务方案应有的执行落地词，全缺=偏空泛。
SERVICE_EXEC_RE = re.compile(r"(职责|流程|交付|控制点|留痕|台账|里程碑|验收|工单|巡检|响应|SLA)")


def check_new_content_scope(text: str, max_h4: int = 1, max_h5: int = 3,
                            level: str = "WARN") -> list[Issue]:
    """对“本次新增文本”（Write/Edit/MultiEdit 的 delta）检查单次深写范围：
    一口气写多个功能模块容易颗粒度变粗。默认 WARN（建议拆分、不硬阻断）；
    逐块子代理流程可传 level='ERROR' 严卡。阈值可配（hook 读环境变量）。"""
    lines = text.splitlines()
    h4 = sum(1 for ln in lines if H4_RE.match(ln))
    h5 = sum(1 for ln in lines if H5_RE.match(ln))
    issues: list[Issue] = []
    if h4 > max_h4:
        issues.append(Issue(level, "new_content_too_many_h4",
                            f"本次新增包含 {h4} 个四级模块（####），建议每次只深写 1 个。"))
    if h5 > max_h5:
        issues.append(Issue(level, "new_content_too_many_h5",
                            f"本次新增包含 {h5} 个五级子功能（#####），建议每次 ≤ {max_h5} 个。"))
    return issues


# 机械化信号软闸（WARN，纯结构信号、行业无关）：
#   · 正文罗列：一句话里"支持/提供/实现…A、B、C、D"式清单（顿号/分号≥3），按减量法应进表格；
#   · 开头雷同：多个自然段用同一前缀起笔（如"本模块"×12、"在分析维度上"×6——均为成品项目实测漏网病例）。
ENUM_VERB_RE = re.compile(r"(支持|提供|实现|具备|涵盖|包括|覆盖|完成)")
ENUM_MARK_RE = re.compile(r"[①②③④⑤⑥⑦⑧⑨]")          # 论证式序号：每项是论据不是对象
ENUM_SCOPE_RE = re.compile(r"(口径|范围|依据|边界|不含|仅限)")  # 口径/范围边界声明
OPEN_PATTERN_RE = re.compile(r"^在[^，,。]{1,8}(上|方面|中)[，,]")
PARA_PREFIX_LEN = 3
PARA_PREFIX_MIN = 5     # 同前缀开头 ≥5 段判雷同
# 公式变量定义的固定学术约定（"式中…为…"），是规范写法非雷同病，豁免开头雷同判定
FORMULA_DEF_PREFIXES = ("式中", "其中", "式内", "上式", "上式中")
# 须同时命中定义结构才豁免（Codex审计：否则普通"其中一个问题…"也被豁免）
FORMULA_DEF_MARKER = re.compile(r"[为＝=]|表示|记为|定义为|分别为|单位|量纲")
OPEN_PATTERN_MIN = 4    # "在××上/方面，"开头 ≥4 段判雷同
ENUM_MARKS_MIN = 3      # 句内顿号/分号 ≥3 判罗列


def _narrative_paras(lines: list[str]) -> list[tuple[int, str]]:
    """(行号, 正文段)：跳过标题/表格/图表标记/引用/bullet，剥段首加粗标记。"""
    out = []
    for i, line in enumerate(lines, 1):
        s = line.strip()
        if not s or s.startswith(("#", "|", "[", ">", "-", "*", "注：")):
            continue
        out.append((i, s.lstrip("*").strip()))
    return out


def check_mechanical_signals(text: str) -> list[Issue]:
    issues: list[Issue] = []
    paras = _narrative_paras(text.splitlines())

    # ① 正文罗列（每处一句样本，聚合成一条 WARN）
    enum_hits: list[tuple[int, str]] = []
    for lineno, para in paras:
        for sent in re.split(r"[。！？]", para):
            if sent.count("、") + sent.count("；") < ENUM_MARKS_MIN:
                continue
            # 动词须在第一个顿号之前（动词引出清单才算罗列；清单在前的总结句不算）
            head = sent.split("、", 1)[0]
            if not ENUM_VERB_RE.search(head):
                continue
            # 论证式列举豁免：本规则针对的是"对象/字段/功能项"清单，不是论证。
            # 两类不算罗列——① 带 ①②③ 序号的依据/理由陈述（每项是一条论据，不是一个对象）；
            # ② 口径/范围边界声明（"涵盖X不含Y"本身是结论，且其明细紧随其后进表）。
            # 依据：用户示范材料的投资估算章正是这两种写法，且是其可审性的来源。
            if len(ENUM_MARK_RE.findall(sent)) >= 2:
                continue
            if ENUM_SCOPE_RE.search(head):
                continue
            enum_hits.append((lineno, sent.strip()))
    if enum_hits:
        sample = "；".join(f"第{n}行「{s[:22]}…」" for n, s in enum_hits[:5])
        issues.append(Issue(
            "WARN", "prose_enumeration",
            f"正文罗列 {len(enum_hits)} 处（'支持A、B、C…'式清单应进表格）：{sample}",
        ))

    # ② 段落开头雷同（长段才计，短过渡句不算）
    long_paras = [(n, p) for n, p in paras if len(re.findall(r"[一-鿿]", p)) >= 40]
    prefix_count: dict[str, int] = {}
    pattern_count = 0
    for _, p in long_paras:
        if p.startswith(FORMULA_DEF_PREFIXES) and FORMULA_DEF_MARKER.search(p[:40]):
            continue  # 公式定义句"式中…为…（单位）"是规范约定，不计入雷同；普通"其中…"不豁免
        prefix = p[:PARA_PREFIX_LEN]
        if prefix:
            prefix_count[prefix] = prefix_count.get(prefix, 0) + 1
        if OPEN_PATTERN_RE.match(p):
            pattern_count += 1
    repeated = [(pre, c) for pre, c in prefix_count.items() if c >= PARA_PREFIX_MIN]
    if repeated:
        shown = "、".join(f"「{pre}…」×{c}" for pre, c in sorted(repeated, key=lambda kv: -kv[1])[:3])
        issues.append(Issue(
            "WARN", "repeated_para_opening",
            f"多个自然段以同一前缀开头：{shown}（开头句式应随内容变化）",
        ))
    if pattern_count >= OPEN_PATTERN_MIN:
        issues.append(Issue(
            "WARN", "repeated_para_opening",
            f"{pattern_count} 段以「在××上/方面，」句式开头（尤禁的模板句式，改为论点句/机制句起笔）",
        ))
    return issues


def check_leak_words(text: str, words: list[str]) -> list[Issue]:
    """串味硬闸（md 层）：黑名单词一旦出现即 ERROR——正文与图片提示词都算。
    词表来源见 leak_words.load_leak_words（json 词表 → 回落 串味黑名单.md）。"""
    issues: list[Issue] = []
    if not words:
        return issues
    lines = text.splitlines()
    for w in words:
        hits = [i for i, line in enumerate(lines, 1) if w in line]
        if hits:
            head = "、".join(str(h) for h in hits[:5])
            issues.append(Issue(
                "ERROR", "content_leak",
                f"串味黑名单词「{w}」出现 {len(hits)} 处（行 {head}{'…' if len(hits) > 5 else ''}）",
            ))
    return issues


# 聊天腔/口语 → 书面替换（高精度词表：只收明确口语，避免误伤正常书面词）。
# 值＝建议的书面替换；`原文精修` skill 直接据此在 docx 原地替换（保格式、不回炉）。
COLLOQUIAL: dict[str, str] = {
    "说到底": "归根结底", "说白了": "即", "归根到底": "归根结底",
    "难的是": "难点在于", "麻烦的是": "问题在于",
    "值不值得": "是否值得", "好不好": "是否得当", "对不对": "是否恰当",
    "缺什么": "缺少哪些", "缺啥": "缺少哪些", "有啥": "有哪些", "干啥": "做什么",
    "根子": "根源", "一堆": "一系列", "一大堆": "大量", "一下子": "短时间内",
    "搞定": "完成", "搞清楚": "厘清", "搞好": "做好", "弄清": "厘清",
    "咱们": "我方", "咱": "我方",
    "到头来": "最终", "排个计划": "制定计划", "最划算": "最经济",
    "落不落得下": "能否落地", "落得下": "能够落地",
    "省得": "以免", "比如说": "例如", "打个比方": "举例而言",
    "拍脑袋": "凭经验臆断", "接地气": "贴合实际",
    "说来说去": "综上", "反正": "总之", "干脆": "直接",
    "花不少": "耗费较多", "费劲": "困难", "吃力": "困难",
    "一步到位": "一次到位", "水到渠成": "自然实现",
    # 比喻/拟人型口语（技术标正文里稳定属口语，写后钩子＋原文精修同表清理）：
    "打架": "不一致", "摆出来": "罗列呈现", "掩盖过去": "掩盖",
    "扛不住": "无法承受", "顶不住": "难以支撑",
    "拎出来": "单列", "抠出来": "提取", "掰开": "拆解",
}


def check_colloquial(text: str) -> list[Issue]:
    """去口语化软闸（WARN，正文与提示词都查）：命中聊天腔/口语词即提示，并给书面替换建议。
    与 `原文精修` skill 同一词表——检测出的 (口语→书面) 可直接用于 docx 原地替换。"""
    issues: list[Issue] = []
    lines = text.splitlines()
    for bad, good in COLLOQUIAL.items():
        hits = [i for i, line in enumerate(lines, 1)
                if bad in line and not line.lstrip().startswith(("#", "|", ">"))]
        if hits:
            head = "、".join(str(h) for h in hits[:5])
            issues.append(Issue(
                "WARN", "colloquial",
                f"口语/聊天腔「{bad}」出现 {len(hits)} 处（行 {head}{'…' if len(hits) > 5 else ''}）"
                f"，建议改书面「{good}」",
            ))
    # 引号内"口水对仗"（示例标段/6 教训：词表抓不到句式级口语，靠引号+模式抓）：
    #   X得Y（配得准/看得清/落得实）、X不X（够不够/准不准/在不在）三字对仗，或 casual 俗语。
    #   这类"顺口对仗"在研究/服务类正文里是口语，应改书面陈述。WARN。
    # 中文标书用弯引号“ ”（U+201C/U+201D）居多，也可能用直引号"或「」；三者都要能抓到。
    QUOTE_RE = re.compile(r'[“”"「」『』]([^“”"「」『』\n]{2,40})[“”"「」『』]')
    DEDA_RE = re.compile(r'[一-鿿]得[一-鿿]')          # X得Y
    XBUX_RE = re.compile(r'([一-鿿])不\1')              # 够不够/准不准
    CASUAL_IDIOM = ("两张皮", "各算各的", "打架", "一刀切", "从零造", "从零写",
                    "用在刀刃上", "刀刃上", "见缝插针", "一竿子", "水到渠成", "拍脑袋")
    q_hits = []
    for i, line in enumerate(lines, 1):
        if line.lstrip().startswith(("#", "|", ">")):
            continue
        for m in QUOTE_RE.finditer(line):
            q = m.group(1)
            if DEDA_RE.search(q) or XBUX_RE.search(q) or any(k in q for k in CASUAL_IDIOM):
                q_hits.append((i, q))
    if q_hits:
        sample = "；".join(f'「{q}」' for _, q in q_hits[:5])
        head = "、".join(str(i) for i, _ in q_hits[:5])
        issues.append(Issue(
            "WARN", "colloquial_pair",
            f"引号内口水对仗/俗语 {len(q_hits)} 处（行 {head}{'…' if len(q_hits) > 5 else ''}）："
            f"{sample}——'X得Y/X不X'顺口对仗与俗语在研究/服务类正文里是口语，改为书面陈述"
            f"（如把\"配得准、调得动、算得清\"改成\"配置精准、调控有效、效益可核\"）。",
        ))
    # 引号内"排比问句/反问式"口语（包1教训：把三维/四环节等技术含义用一串顺口反问代替书面陈述，
    #   如"方向是否正确、过程是否受控、投入是否有效"、"为何立项、如何建设、经营效果如何"）。
    #   单个疑问词多为合法研究问句（认可稿常见），≥2个顺口排比才判口语；正式的"何种/何处"不计入。WARN。
    QMARK_RE = re.compile(r'是否|是不是|为何|为什么|怎么|怎样|如何|有没有|能不能|可不可|好不好')
    r_hits = []
    for i, line in enumerate(lines, 1):
        if line.lstrip().startswith(("#", "|", ">")):
            continue
        for m in QUOTE_RE.finditer(line):
            if len(QMARK_RE.findall(m.group(1))) >= 2:
                r_hits.append((i, m.group(1)))
    if r_hits:
        sample = "；".join(f'「{q}」' for _, q in r_hits[:5])
        head = "、".join(str(i) for i, _ in r_hits[:5])
        issues.append(Issue(
            "WARN", "colloquial_rhetoric",
            f"引号内排比问句/反问式口语 {len(r_hits)} 处（行 {head}{'…' if len(r_hits) > 5 else ''}）："
            f"{sample}——把技术含义用一串\"是否/为何/如何\"反问代替书面陈述，属口语；"
            f"改名词化书面陈述（如\"方向是否正确、过程是否受控、投入是否有效\"→"
            f"\"投资方向的正确性、建设过程的受控性、资金投入的有效性\"）。",
        ))
    return issues


def check_draft(text: str, stage: str = "visual") -> list[Issue]:
    issues: list[Issue] = []
    lines = text.splitlines()
    visual_stage = stage != "text"

    # 与S2共用既有标题树判据；正文写后也提示，避免只改大纲却在成稿中复发。
    # 保留原WARN强度，合并由原文精修处理，检查器不静默改稿。
    from check_outline_coverage import single_child_warnings
    issues.extend(Issue("WARN", "single_child_heading", message)
                  for message in single_child_warnings(text))

    # 应试痕迹闸（两阶段，ERROR）：大纲对齐评分项用的标记绝不能漏进投标正文——
    # 「需求落点」「模块·」行、标题里的「（6分）/（评分8分…）」都是给评委看的应试痕迹。
    # 注意"分"必须是分值收尾（后接 ）／，／、／权重）才算，避免误伤「（15分钟-24小时）」「（0.5分钟）」等。
    _ARTIFACT = re.compile(r"需求落点|模块·|（评分\s*\d+\s*分|（\s*\d+\s*分\s*[）,，、]|（\s*\d+\s*分\s*权重")
    for i, line in enumerate(lines, 1):
        s = line.strip()
        if not s or s.startswith(("|", "[")):
            continue
        if _ARTIFACT.search(s):
            issues.append(Issue("ERROR", "outline_artifact_in_body",
                                f"第 {i} 行含应试痕迹（评分标记/需求落点/模块·），投标正文须删除：{s[:44]}"))

    # 自称口气闸（两阶段，ERROR）：技术标正文自称一律用"我方"，禁止出现"投标人"——
    # 那是招标文件/评审口气，进了投标正文读作第三人称、属应试痕迹。放行〔…〕留白批注里的
    # "待投标人提供"（那是给填写者的占位提示、非正文自称），故剥掉〔…〕span 后再查。
    _PLACEHOLDER = re.compile(r"〔[^〕]*〕")
    for i, line in enumerate(lines, 1):
        s = line.strip()
        if not s or s.startswith(("|", "[")):
            continue
        s_wo = _PLACEHOLDER.sub("", s)
        if "投标人" in s_wo:
            issues.append(Issue("ERROR", "bidder_term_in_body",
                                f"第 {i} 行技术标正文出现“投标人”，须改为“我方”：{s_wo.strip()[:44]}"))

    # 指导元词禁入正文闸（两阶段，ERROR）：'预研究/预结果'是"怎么写"的写作指导思想，
    # 不是标书用语；写进正文＝把脚手架暴露给评委（同投标人/应试痕迹）。标题/表/图/〔…〕不算。
    for i, line in enumerate(lines, 1):
        s = line.strip()
        if not s or s.startswith(("|", "[", "#", ">")):
            continue
        s_wo = _PLACEHOLDER.sub("", s)
        for w in ("预研究", "预结果"):
            if w in s_wo:
                issues.append(Issue("ERROR", "meta_scaffold_in_body",
                                    f"第 {i} 行正文出现写作指导元词“{w}”（应改写为实质研究表述）：{s_wo.strip()[:40]}"))
                break

    # 标题层级连续性闸（两阶段，ERROR）：带数字编号的标题，其 # 级数须等于编号位数
    # （5.1→## 二级、5.1.1→### 三级、5.3.1.1→#### 四级）；否则大纲层级塌陷/跳级。
    for i, line in enumerate(lines, 1):
        m = re.match(r"^(#{1,6})\s+(\d+(?:\.\d+)*)\s", line)
        if m:
            want = m.group(2).count(".") + 1
            got = len(m.group(1))
            if got != want:
                issues.append(Issue("ERROR", "heading_level_mismatch",
                                    f"第 {i} 行标题层级错位：编号 {m.group(2)} 应为 {'#'*want}（{want}级），实为 {'#'*got}：{line.strip()[:40]}"))

    # 裸标题跳级闸（两阶段，ERROR）：无数字编号的 markdown 标题（编号靠渲染派生），
    # 若某标题比上一个标题深 ≥2 级（如 ## 直接跳到 ####、中间缺 ###），渲染时编号会
    # 从 1.1 蹦到 1.1.1.1，出现逻辑断层。上面那闸只管"带数字编号"的标题，裸标题此处补。
    # 只拦"变深跳级"（+2 及以上）；变浅（收束回上级）合法，不拦。首个标题作基线。
    _prev_depth = 0
    for i, line in enumerate(lines, 1):
        hm = re.match(r"^(#{1,6})\s+(.+)", line)
        if not hm:
            continue
        depth = len(hm.group(1))
        # 已带数字编号的标题由上一闸负责，这里只看裸标题，避免重复报
        if re.match(r"^#{1,6}\s+\d+(?:\.\d+)*\s", line):
            _prev_depth = depth
            continue
        if _prev_depth and depth > _prev_depth + 1:
            issues.append(Issue("ERROR", "heading_level_skip",
                                f"第 {i} 行标题从 {_prev_depth} 级直接跳到 {depth} 级（缺中间 {_prev_depth+1} 级），"
                                f"渲染编号会从 {'.'.join(['1']*_prev_depth)} 蹦到 {'.'.join(['1']*depth)}：{hm.group(2)[:32]}"))
        _prev_depth = depth

    # 真截查重（第二阶段，ERROR）：同一张 [IMAGE_ASSET] 素材全稿只允许引用一次——
    # 补图子代理把同一截图配给两个子功能是"重复插入"事故的 md 层根因（二期实测 8 组×2）。
    if visual_stage:
        asset_lines: dict[str, list[int]] = {}
        for i, line in enumerate(lines, 1):
            m = re.match(r"\[IMAGE_ASSET:\s*([^|\]]+)", line.strip())
            if m:
                asset_lines.setdefault(m.group(1).strip(), []).append(i)
        for asset, where in asset_lines.items():
            if len(where) >= 2:
                issues.append(Issue(
                    "ERROR", "duplicate_image_asset",
                    f"真实截图被引用 {len(where)} 次（行 {'、'.join(map(str, where))}）：{asset}",
                ))

    # 图表连排闸（第二阶段）：相邻两个视觉件（[IMAGE]/[IMAGE_ASSET]/[TABLE]）之间必须有"实质正文段"过渡，
    # 即“图表糊在一起”应改成“段→图→段→图→段→表”。**不算过渡的**：表体 | 行、空行、注 行、
    # 标题(#)、行间公式[FORMULA]、图表标记本身、纯引出句(如"如下图所示。"这类<12字的短句)。
    # 修复(Codex审计)：原来把标题/公式误当正文过渡，且不要求实质段。
    if visual_stage:
        vmark = [i for i, l in enumerate(lines) if l.strip().startswith(("[IMAGE", "[TABLE"))]
        # 不算过渡的：图表标记本身、表体|行、注行、**标题(#)、行间公式[FORMULA]、引用(>)、列表项**。
        # 一句正文（含引出句）即算过渡；只有"图后紧接表/图、之间只有标题或公式"才判连排。
        # 修复(Codex审计)：原来把标题/公式误当正文过渡，导致"图→公式→表"被放过。
        _list_re = re.compile(r"^(?:[-+*•·]\s|\d+[.、)]|[（(]\d+[）)]|[一二三四五六七八九十]+[、.])")
        def _counts_as_prose(s):
            s = s.strip()
            if not s or s.startswith(("[IMAGE", "[TABLE", "[FORMULA", "|", "注：", "注:", "#", ">")):
                return False
            if _list_re.match(s):   # 有序/无序/中文编号列表项不算正文过渡（Codex审计：漏排列表）
                return False
            return True
        for a, b in zip(vmark, vmark[1:]):
            if not any(_counts_as_prose(l) for l in lines[a + 1:b]):
                issues.append(Issue("WARN", "adjacent_visuals_no_prose",
                                    f"第 {a + 1}、{b + 1} 行图表连排、之间无正文过渡（标题/公式不算过渡；应“段→图→段→图→段→表”，每个图表前有一句引出句）。"))

    for i, line in enumerate(lines, start=1):
        if PENDING_RE.search(line):
            issues.append(Issue("ERROR", "pending_sample_placeholder", f"第 {i} 行仍有样板待确认占位：{line.strip()}"))
        if not visual_stage and ANY_IMAGE_RE.match(line.strip()):
            issues.append(Issue("WARN", "text_stage_has_visual_marker", f"第 {i} 行内容成稿阶段出现图片标记：{line.strip()[:40]}…"))
        m = IMAGE_PROMPT_RE.match(line.strip())
        if visual_stage and m:
            typ, body = m.group(1).strip(), m.group(2).strip()
            cjk = len(re.findall(r"[一-鿿]", body))
            if cjk < IMG_PROMPT_MIN_CJK:
                issues.append(Issue("ERROR", "image_prompt_too_thin",
                                    f"第 {i} 行 [IMAGE] 提示词过简（{cjk}字），需详细自包含：{body[:24]}…"))
            if "实况图" in typ and "非实况图" not in typ and ("浅色" in body or "白底" in body):
                # 实况图不作强制、其风格也只作建议（不阻断）：写实况图时深色数据大屏更像真实平台，
                # 但不硬拦——有的实况图未必深色，交作者判断。
                issues.append(Issue("WARN", "image_live_not_dark",
                                    f"第 {i} 行 实况图提示词用了浅色/白底（建议深色数据大屏更像真实平台）：{body[:24]}…"))
            if "16:9" not in body and "16：9" not in body:
                issues.append(Issue("WARN", "image_prompt_missing_spec",
                                    f"第 {i} 行 [IMAGE] 提示词缺通用出图要求（16:9/要素简洁/布局工整/不加标题）：{body[:20]}…"))

    # 实施进度：阶段**定义行**须标注时间排期
    #
    # 两层收窄，都是实测误报逼出来的（2026-07-30 售前方案第七章）：
    #   ① 只在"实施/进度/计划/里程碑/工期"相关小节内检查。原先全文扫，
    #      建议章、风险章里任何一句"建议在第一阶段即启动"都会被当成阶段定义。
    #   ② 只认**行首**的阶段定义（可带 markdown 标记/加粗），不认句中引用。
    #      "第二项是……因此建议在第一阶段即启动" 这类跨阶段引用是正常写法，
    #      它不需要标时间——时间标在真正定义该阶段的那一行。
    SCHED_HEAD_RE = re.compile(r"(实施|进度|计划|里程碑|工期|排期)")
    PHASE_DEF_RE = re.compile(r"^[#>*\s\-]*(\*\*)?第[一二三四五六七八九十]+阶段")
    timeless = []
    for title, start, end in _blocks_by(lines, lambda t: bool(SCHED_HEAD_RE.search(t))):
        for line in lines[start + 1:end]:
            s = line.lstrip()
            if s.startswith(("|", "[", "图", "表")):
                continue
            if PHASE_DEF_RE.match(s) and not TIME_RE.search(line):
                timeless.append(line.strip()[:22])
    if len(timeless) >= 2:
        issues.append(Issue("ERROR", "implementation_phase_lacks_time",
                            f"实施进度有 {len(timeless)} 个阶段未标注时间排期：{'；'.join(timeless[:3])}…"))

    for title, start, end in _blocks(lines):
        body = lines[start + 1:end]
        has_child = any(H5_RE.match(line) for line in body)
        if not has_child:
            issues.append(Issue("ERROR", "function_module_not_deepened", f"系统详细功能设计模块未拆到子功能：{title}"))
            continue

        has_table_or_image = any(TABLE_RE.match(line) or ANY_IMAGE_RE.match(line) for line in body)
        if visual_stage and not has_table_or_image:
            issues.append(Issue("WARN", "function_module_lacks_table_or_image", f"系统详细功能设计模块缺少图表承载：{title}"))

    for title, start, end in _h5_blocks_inside_design(lines):
        body = lines[start + 1:end]
        para_count, cjk_chars = _narrative_stats(body)
        has_table = any(TABLE_RE.match(line) for line in body)
        multi_child_title = any(mark in title for mark in ("与", "、", "及", "和"))
        detail_categories = _operational_detail_categories(body)

        if multi_child_title and para_count < 3:
            issues.append(
                Issue(
                    "WARN",
                    "multi_child_function_not_expanded",
                    f"疑似多子功能小节未按“总述 + 子功能逐段展开”写厚：{title}（自然段 {para_count}）",
                )
            )
        if cjk_chars < 260:
            issues.append(
                Issue(
                    "WARN",
                    "function_subsection_too_thin",
                    f"子功能正文偏薄，可能停留在表面：{title}（中文约 {cjk_chars} 字）",
                )
            )
        if cjk_chars >= 60 and len(detail_categories) < 2:
            issues.append(
                Issue(
                    "WARN",
                    "function_subsection_lacks_operational_detail",
                    f"子功能缺少评委可感知的实操细节：{title}（已覆盖：{('、'.join(sorted(detail_categories)) or '无')}）",
                )
            )
        if has_table and para_count < 2:
            issues.append(
                Issue(
                    "WARN",
                    "table_may_replace_narrative",
                    f"子功能含表格但正文展开不足，注意不要用表格替代叙述：{title}",
                )
            )
        # 单大段闸（中山二期教训·内容阶段补位）：单主题子功能内容不小却挤成 1 个自然段＝空洞头号
        # 形态（“单大段+表+图堆叠”）。健康形态是"定位段→机制段→异常/收束段"多段。无表时也拦，
        # 补上 visuals_stacked_no_rhythm（图片阶段才拦）与 table_may_replace_narrative（须有表）的第一遍空档。
        elif para_count < 2 and cjk_chars >= 200 and not multi_child_title:
            issues.append(
                Issue(
                    "WARN",
                    "function_subsection_single_para",
                    f"子功能挤成单个大段（{cjk_chars}字/{para_count}段）：{title}",
                )
            )
        # 图片阶段硬闸：单大段 + 图/表堆叠 = 无节奏（健康形态是 段→图→段→表→收束段）。
        # 实质段=非表格/非图片/非“……如下图|表所示。”引出句、且≥40汉字的行——引出句不算段，
        # 否则“大段+两条引出句”会被误判为 3 段而漏拦。内容阶段同信号已有 WARN 覆盖。
        # 段末带引出句的长段只剥掉末句再计字，剩余≥40汉字仍算实质段（整段剔除会把正常节奏误拦）。
        has_image = any(ANY_IMAGE_RE.match(line) for line in body)

        def _strip_lead(line: str) -> str:
            s = line.strip()
            if re.search(r"如下[图表]所示[。：:]?$", s):
                s = re.sub(r"[^。！？；]*如下[图表]所示[。：:]?$", "", s)
            return s

        substantive = [
            line for line in body
            if line.strip()
            and not line.startswith("|")
            and not TABLE_RE.match(line)
            and not ANY_IMAGE_RE.match(line)
            and len(re.findall(r"[一-鿿]", _strip_lead(line))) >= 40
        ]
        if visual_stage and cjk_chars >= 300 and len(substantive) <= 1 and (has_table or has_image):
            issues.append(
                Issue(
                    "ERROR",
                    "visuals_stacked_no_rhythm",
                    f"子功能为单大段且图表堆叠在段后，缺少“段→图→段→表→收束段”节奏：{title}（实质段 {len(substantive)}）",
                )
            )
        # 实况图不作强制：子功能配实况图还是流程/示意图、乃至只配表，按内容自然决定，
        # 不再对"复杂可视功能"硬性要求实况图（有的有、有的没有）。

    for title, start, end in _service_h3_blocks(lines):
        body = lines[start + 1:end]
        para_count, cjk_chars = _narrative_stats(body)
        h4_titles = _h4_titles(body)
        table_count = sum(1 for line in body if TABLE_RE.match(line))
        image_count = sum(1 for line in body if ANY_IMAGE_RE.match(line))

        if cjk_chars >= 500 and not h4_titles:
            issues.append(
                Issue(
                    "ERROR",
                    "service_subsection_lacks_h4",
                    f"服务方案类长节需判断是否有多个独立要素；仅一个要素无需深化：{title}（中文约 {cjk_chars} 字，自然段 {para_count}）",
                )
            )

        # 有四级标题还不够——逐个 H4 校验是否真写厚，防"只加标题、内容仍空"。
        if cjk_chars >= 500 and h4_titles and not TRAINING_TITLE_RE.search(title):
            deep, thin = [], []
            for h4_title, h4_body in _h4_subblocks(body):
                p, c = _narrative_stats(h4_body)
                (deep if c >= SERVICE_H4_DEEP_CJK and p >= 1 else thin).append(f"{h4_title}({c}字)")
            if len(deep) < SERVICE_H4_MIN_DEEP:
                issues.append(
                    Issue(
                        "ERROR",
                        "service_h4_too_thin",
                        f"服务方案小节有四级标题但内容空泛——只有 {len(deep)} 个四级标题写厚"
                        f"（需≥{SERVICE_H4_MIN_DEEP}，每个正文中文≥{SERVICE_H4_DEEP_CJK}字）；偏薄的："
                        f"{'、'.join(thin) or '无'}：{title}",
                    )
                )
            if not SERVICE_EXEC_RE.search("".join(body)):
                issues.append(
                    Issue(
                        "WARN",
                        "service_subsection_lacks_execution_detail",
                        f"服务方案小节缺少职责/流程/交付物/控制点/留痕/验收等执行落地表述，偏空泛：{title}",
                    )
                )

        if visual_stage and cjk_chars >= 500 and table_count + image_count == 0:
            issues.append(
                Issue(
                    "WARN",
                    "service_subsection_lacks_visual_structure",
                    f"服务方案类小节缺少表格/图示承载组织、流程、计划或指标：{title}",
                )
            )

        if TRAINING_TITLE_RE.search(title):
            missing = [
                pattern.pattern
                for pattern in TRAINING_REQUIRED_RE
                if not any(pattern.search(h) for h in h4_titles)
            ]
            if len(h4_titles) < 5 or missing or (visual_stage and (table_count < 3 or image_count < 1)):
                detail = []
                if len(h4_titles) < 5:
                    detail.append(f"H4 小节仅 {len(h4_titles)} 个")
                if visual_stage and table_count < 3:
                    detail.append(f"表格仅 {table_count} 张")
                if visual_stage and image_count < 1:
                    detail.append("缺少培训体系/路径图")
                if missing:
                    detail.append("缺少结构要素：" + "、".join(missing))
                issues.append(
                    Issue(
                        "ERROR",
                        "training_plan_not_structured",
                        "培训计划未按成品级多节方案展开：" + "；".join(detail),
                    )
                )

    issues.extend(check_mechanical_signals(text))
    issues.extend(check_forbidden_terms(text))
    return grade_issues(issues)


# 违禁术语（用户/领域口径指定的错词→正词）。命中即 WARN 提示替换。
FORBIDDEN_TERMS = {
    "项目管理委员会": "项目领导小组",   # 南网口径（2026-08 广东标用户指定）
}

# ── 成本边界闸（assets/contracts/成本边界原则.md）────────────────────────────
# 招标文件是底线也是上限：没出处又会被验收考核、或要多投入人员/时间/费用的承诺不写。
# 招标原文语料取自 S0 既有产物（点对点应答清单/项目约束/需求清单），不另起抽取链。
OVERCOMMIT_STAFF_RE = re.compile(r"AB角|A角|B角|备岗|互备|全员驻场")
COMMIT_NUM_RE = re.compile(
    r"(?:不超过|不少于|不低于|不高于|≤|≥|<|>|至少|每)?\s*\d+(?:\.\d+)?\s*"
    r"(?:%|个工作日|工作日|小时|分钟|秒|天|日|周|个月|月|年|人|名|次|项|套|份)")


def load_tender_corpus(config_dir: Path) -> str:
    """招标原文语料：点对点应答清单（规范书原文）+ 项目约束 + 需求清单，均为 S0 既有产物。"""
    parts = []
    for name in ("点对点应答清单.json", "项目约束.json", "需求清单.json", "需求清单.md"):
        f = config_dir / name
        if f.is_file():
            parts.append(f.read_text(encoding="utf-8"))
    return re.sub(r"\s+", "", "".join(parts))


def _cfg_flag(config_dir: Path, key: str) -> bool:
    try:
        return bool(json.loads((config_dir / "项目配置.json").read_text(encoding="utf-8")).get(key))
    except (OSError, ValueError):
        return False


def check_overcommit(text: str, corpus: str = "", allow_formula: bool = False) -> list[Issue]:
    out: list[Issue] = []
    placeholder = re.compile(r"〔[^〕]*〕")
    for i, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s:
            continue
        body = placeholder.sub("", s)
        m = OVERCOMMIT_STAFF_RE.search(body)
        if m and m.group(0) not in corpus:
            out.append(Issue("ERROR", "overcommit_staffing", f"第 {i} 行「{m.group(0)}」属招标未要求的加人承诺：{body[:44]}"))
        if s.startswith("[FORMULA") or "$" in body and re.search(r"\$[^$]*\\[a-zA-Z]", body):
            if not allow_formula:
                out.append(Issue("ERROR", "overcommit_formula", f"第 {i} 行含公式（会成为验收口径）：{s[:44]}"))
        if "100%" in body and "100%" not in corpus:
            out.append(Issue("WARN", "overcommit_percent", f"第 {i} 行「100%」招标原文无出处，确认是否自设高标准：{body[:44]}"))
        if re.search(r"〔[^〕]*待[^〕]*提供", s):
            out.append(Issue("WARN", "unfilled_placeholder", f"第 {i} 行有待填留白：{s[:44]}"))
    return out


def commitment_report(text: str, corpus: str) -> list[dict]:
    """超出招标要求的承诺清单：量化承诺（数字+单位）在招标原文语料里找不到的，逐条列出供人工复核。"""
    rows, heading, seen = [], "", set()
    for i, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if s.startswith("#"):
            heading = s.lstrip("#").strip()
            continue
        if not s or s.startswith(("[IMAGE", "[TABLE")):
            continue
        for m in COMMIT_NUM_RE.finditer(s):
            token = re.sub(r"\s+", "", m.group(0))
            core = re.sub(r"^(?:不超过|不少于|不低于|不高于|≤|≥|<|>|至少|每)", "", token)
            if core and core not in corpus and (heading, token) not in seen:
                seen.add((heading, token))
                kind = ("人员" if re.search(r"人|名$", core) else "时限" if re.search(r"小时|分钟|秒|天|日|周|月|年", core)
                        else "频次" if core.endswith("次") else "指标")
                rows.append({"line": i, "section": heading, "token": token, "kind": kind,
                             "context": s[max(0, m.start() - 20): m.end() + 20]})
    order = {"人员": 0, "频次": 1, "指标": 2, "时限": 3}   # 加人/加频次最直接推高成本，排前
    return sorted(rows, key=lambda r: (order[r["kind"]], r["line"]))


def check_forbidden_terms(text: str) -> list[Issue]:
    out: list[Issue] = []
    for bad, good in FORBIDDEN_TERMS.items():
        n = text.count(bad)
        if n:
            out.append(Issue("WARN", "forbidden_term",
                f"违禁术语「{bad}」出现 {n} 次，应改为「{good}」（领域口径/用户指定）。"))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="检查草稿是否存在样板占位或功能模块未深写")
    ap.add_argument("draft", help="草稿 md 路径")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument(
        "--stage",
        choices=("text", "visual"),
        default="visual",
        help="检查阶段：text=第一阶段内容成稿（正文+表格，不含图片）；visual=第二阶段图片增强，额外检查图片提示词与图表覆盖（默认）。",
    )
    ap.add_argument("--commitments", help="输出『超出招标要求的承诺清单』md 到该路径（人工复核用）")
    ap.add_argument("--blacklist", help="串味黑名单 md 路径（默认从草稿路径推断 <项目>/config/串味黑名单.md）")
    args = ap.parse_args()

    path = Path(args.draft)
    text = path.read_text(encoding="utf-8")
    issues = check_draft(text, stage=args.stage)
    # 串味硬闸：黑名单最佳努力加载（草稿在 <项目>/草稿/ 下时自动找到 config/），加载不到就跳过
    try:
        import leak_words
        if args.blacklist:
            words = leak_words.parse_blacklist_md(Path(args.blacklist).read_text(encoding="utf-8"))
        else:
            words = leak_words.load_leak_words(path.resolve().parent.parent / "config")
        issues = issues + check_leak_words(text, words)
    except Exception:
        pass
    cfg_dir = path.resolve().parent.parent / "config"
    corpus = load_tender_corpus(cfg_dir)
    issues = issues + check_overcommit(text, corpus, _cfg_flag(cfg_dir, "允许公式"))
    if args.commitments:
        rows = commitment_report(text, corpus)
        out = ["# 超出招标要求的承诺清单（人工复核）", "",
               f"> 来源：{path.name}；判据：量化承诺（数字+单位）在招标原文语料（点对点应答清单/项目约束/需求清单）中无出处。",
               "> 逐条判断：有出处→忽略；无出处且会被考核或增加投入→删除或改通用描述（见 assets/contracts/成本边界原则.md）。", "",
               "| 行 | 小节 | 承诺 | 类别 | 上下文 | 预计成本影响 |", "|---|---|---|---|---|---|"]
        out += [f"| {r['line']} | {r['section'][:20]} | {r['token']} | {r['kind']} | {r['context'].replace('|', '/')} | 待人工评估 |" for r in rows]
        Path(args.commitments).write_text("\n".join(out) + "\n", encoding="utf-8")
        print(f"承诺清单：{len(rows)} 条无出处量化承诺 → {args.commitments}")
    if args.json:
        print(json.dumps(
            [{**i.__dict__, "fix_hint": FIX_HINTS.get(i.code, "")} for i in issues],
            ensure_ascii=False, indent=2,
        ))
    else:
        if not issues:
            print("OK：未发现草稿范围/样板占位风险。")
        for issue in issues:
            print(format_issue(issue))
    return 2 if any(i.level == "ERROR" for i in issues) else 0


if __name__ == "__main__":
    sys.exit(main())
