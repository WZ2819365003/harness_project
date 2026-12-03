#!/usr/bin/env python3
"""写后闸：每次落盘后跑，专查那些"不通读到那一段根本发现不了"的问题。

三档：
  --stage text    第一阶段内容成稿（正文 + 表格，禁图）
  --stage visual  第二阶段图表增强
  --stage final   成稿全量（正文判据 + 图表判据，但**不查"第一阶段禁图"**）
                  ——成稿本就带图，用 text 档跑成稿必然误报，验收走这一档

text 六类判据
  cn_number_misuse      量值用了中文数字（二乘二 / 百分之五），应写成 2×2 / 5%
  feature_listing       功能罗列体（"支持A、支持B、支持C"——标书腔）
  banned_words          绝对化用语 / 标书腔 / 应试元话语（读 assets/禁用语.md + config/黑名单.md）
  colloquial_register   口语表达（读 assets/口语清单.md）——交底书要书面语、报告体
  ch5_not_reproducible  第 5 章小点的「处理」判据不满足。**按 config 的「专利类型」分支**：
                        方法/工艺/系统类 → 步骤序列 / 流程 / 公式 三选一；
                        装置/结构/材料类 → 另可由装配与配合关系满足
                        （装置类的核心是构件关系，不是时序流程）
  ch5_no_difference     第 5 章小点缺「区别于现有技术」论述（硬拦）
  element_label_style   第 5 章小点用了「解决的问题：」这类字段标签（范例是连续行文）
  ch5_element_missing   行文里读不出某个必备要素（问题/输入/输出）
  formula_index_undefined 公式的求和/极值指标变量没交代（代理师读不出求和范围）
  raw_symbol_notation   正文/表格里残留 P_pv_meas、c_i^om 这类裸符号（该套行内公式）
  heading_level_wrong   标题层级错位（章/节/小点的井号数不对）
  template_prefix       连续 3 段开头雷同（机械化平铺的征兆）
  ch6_no_table          第 6 章无数据表
  ch6_pillar_no_table   第 6 章某个支柱那一节没有数据表（全章有一张不够）
  ch7_item_thin         第 7 章效果条目缺机制或对比，只有断言
  ch7_pillar_mismatch   第 7 章效果条目数与支柱数对不上
  ch7_no_items          第 7 章写了正文却没有任何「一是/二是」条目（零条目不再免检）
  outline_label_residue 行首残留大纲标签（收束段：/总述段：/正文：…）
  item_style_off_exemplar 条目以「目标（1）：」「效果一：」起头，偏离实例体例
  anchor_not_on_item    第 3/4/7 章的锚只挂在普通段落上、本章无合法落点
  image_in_text_stage   第一阶段插了图（两阶段不可倒）
  unresolved_data_ref   正文残留数据引用占位 `{{键}}`（任一阶段都查；源稿解析没跑或键未定义）

行间公式 `[FORMULA:]` **不参与 visual 阶段判据**——它是第一阶段就该写进正文的内容
（范例的公式都嵌在论述里，由"其目标函数为："这类句子引出，不走"如下图所示"的图注体例）。

visual 四类判据
  figure_without_prompt [FIGURE: 名] 落位标记还没改写成带提示词的 [IMAGE:]（出图盘点会是 0 张）
  adjacent_visuals_no_prose  图表连排、之间无正文过渡
  visual_no_lead_in          图表前没有"如下图/下表所示"引出句
  wrong_paradigm_by_chapter  1–5 章用了界面范式（该用白底黑线附图范式）
  prompt_too_short           生图提示词 < 35 字（出图必空洞）
  interface_layout_duplicated 同一份稿里两张界面图共用同一版面骨架（出图像一个模子印的）
  interface_chrome_undeclared 界面图没声明外框（导航形态／主区结构）——不声明模型就补默认驾驶舱
  interface_chrome_duplicated 两张界面图的外框三要素有 2 项以上相同（换原型不换外框，仍然雷同）
  figure_table_values_unlocked 界面图声明了表格/列表却没锁死行值——模型必然自造数字，且伪造在图内，别的闸看不见
  effect_should_be_chart      讲效果的图用了界面范式（效果说明该用数据分析图）
  wrong_paradigm_by_type      工艺/装置类的第 6 章画成软件截图（实况应是产线、工位、样机实景）
  lead_in_without_visual      写了「如下图/表所示」却没有对应标记（静默漏图，装配对账查不出）
  prompt_placeholder_label    提示词把「输出物」这类元描述当成图上文字（模型会原样画上去）
  prompt_vague_geometry       数值图只给「明显更高/依次增大」这类性质约束，没给「值→位置」映射
                              （**只管附图与界面图**；实景图该让模型发挥，只写要素不写死位置）
  prompt_decision_bypassed    流程图声明了判断框，却又声明主链各框依次直连——判断框成了旁挂，
                              主链绕过它。模型会照做，画出「不经判断也能走完全程」的错流程
  svg_asset_forbidden         禁止 SVG 文件、内嵌 SVG 与 SVG 转位图资产
  programmatic_patent_figure_forbidden  第 1–5 章禁止程序制图替代 Image 2 正式附图
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import HARNESS_ROOT, DATA_ROOT  # noqa: E402
import outline as outline_mod  # noqa: E402

CHAPTER_RE = outline_mod.CHAPTER_RE
SECTION_RE = outline_mod.SECTION_RE
SUBPOINT_RE = outline_mod.SUBPOINT_RE
IMAGE_RE = re.compile(r"\[(IMAGE|IMAGE_ASSET|FIGURE)\s*[:：]\s*([^\]]*)\]")
TABLE_RE = re.compile(r"\[TABLE\s*[:：]?\s*([^\]]*)\]")
FORMULA_MARK_RE = re.compile(r"\[FORMULA\s*[:：]\s*(.+)\]")
ANY_VISUAL_RE = re.compile(r"\[(IMAGE|IMAGE_ASSET|FIGURE|TABLE)\b")

# 收紧：原先兜底的裸"所示"会让"如上所示""由此可见…所示"之类蒙混过关
LEAD_IN_RE = re.compile(r"(如下[图表]所示|如[图表]\s*\d*\s*所示|下[图表]为|见下[图表])[。：:，,]?\s*$")
DIFFERENCE_RE = re.compile(r"(区别于|相比现有技术|不同于现有技术|与现有技术相比)")

# 🔥 字段标签写法：范例的小点是连续行文，没有任何「解决的问题：」「输入：」标签。
# 标签是本框架早期自造的，会诱导填空式凑字、段间失去论证关系、九个小点像模板套印。
ELEMENT_LABEL_RE = re.compile(
    r"^\s*(?:\*\*)?\s*(解决的问题|要解决的问题|输入|输出|处理|区别|技术效果)\s*(?:\*\*)?\s*[：:]")
# 要素改按"行文里有没有那件事"判，不看标签
# 要素改按"行文里有没有那件事"判，不看标签。判据要认得**范例那样的自然行文**，
# 而不是逼作者用固定句式——闸的作用是发现"这件事没写"，不是规定用哪个词写。
PROBLEM_RE = re.compile(
    r"(难以|无法|未能|未给出|没有刻画|不足以|存在明显|被高估|必然|缺乏|"
    r"对应缺陷\s*D\d|是缺陷\s*D\d|解决[^。；]{0,24}问题|"
    r"现有[^。；]{0,30}(?:只|仅|未|不|按|把|将))")
INPUT_RE = re.compile(
    r"(按\s*\d+\s*(?:s|min|分钟|秒|h|小时)?\s*周期|采集周期|上送|上报的|接口字段|"
    r"数据来源|档案中|配置的|下发的|所依据的(?:实时量|数据|输入)|取自|输入为|"
    r"输入(?:来自|取自|包括)|节输出的|节产生的)")
OUTPUT_RE = re.compile(
    r"((?:折算|分解|分层|分配|换算|求解|回流|计算|评估)结果(?:为|是)|输出为|结果为|"
    r"输出的?是|(?:步骤|小点|环节|调度器)(?:最终)?输出[^。；]{0,4}(?:每|逐|各|两项|三组)|"
    r"作为[^。；]{0,20}(?:基础|依据|输入)|供[^。；]{0,20}(?:调用|使用|消费|直接调用)|"
    r"得到[^。；]{0,16}(?:结果|序列|集合|向量|设定值|台账))")

# 「处理」三选一
STEP_RE = re.compile(r"(①|②|③|第[一二三四五]步|步骤[一二三四五1-5])")
# 两步序列（先…再…）也是合法流程，不必非有"最后"——原判据把它漏掉了
FLOW_RE = re.compile(r"(→|先.{1,30}再.{1,30}|依次(经过|完成|执行|为)|随后|继而)")
# 装置/结构类专利的「处理」要素形态不同：核心是构件的装配与配合关系，不是时序流程。
# 用方法类的三选一去卡装置类，会把"偏心轮经转轴装入座体侧壁、轮缘与齿条啮合"
# 这种完全合格的结构描述判为不可复现（跨领域夹具实测发现）。
STRUCT_RE = re.compile(
    r"(装配|配合|啮合|铰接|嵌入|套装|固连|固定于|连接于|贴合|抵靠|压紧|限位|"
    r"过盈|间隙配合|公差|同轴|垂直于|平行于)"
)
# 按 config 的专利类型选判据；未声明按方法类
METHOD_TYPES = ("方法", "工艺", "流程", "系统")
FORMULA_RE = re.compile(r"[A-Za-zΑ-Ωα-ω][A-Za-zΑ-Ωα-ω0-9_(),·\s]*=\s*[^\s。，]{2,}")
# 区间写法有两种，两种都要认：
#   电类习惯把单位提到区间外——`0.008~0.018`、`5~15 kW`；
#   化工习惯把单位贴在两端——`60℃~80℃`、`1 mm~3 mm`、`5 mol/L~6 mol/L`。
# 原正则只认前者，后者的数字与波浪号之间隔着单位因而匹配不上，
# 结果是一篇参数写得满满当当的工艺稿被整章判为「无参数取值范围」（实测 5 处）。
PARAM_RE = re.compile(
    r"(取值范围|取值为|∈|范围为|周期为?\s*\d|字段|接口|"
    r"\d+\s*(?:[^\d\s~∼\-，。；]{1,6}\s*)?[~∼-]\s*\d)")

# 界面范式词——出现在 1–5 章的生图提示词里即报红
INTERFACE_WORDS = ("深色", "大屏", "驾驶舱", "看板", "指标卡", "KPI", "辉光", "科技风")

SVG_ASSET_RE = re.compile(
    r"(?:\[IMAGE_ASSET\s*[:：][^\]]*\.svg(?:[.?#\s|]|\])|<svg\b)", re.I
)
PROGRAMMATIC_PATENT_FIGURE_RE = re.compile(
    r"(?:使用|采用|通过|由)?\s*(?:SVG生成|SVG转|Matplotlib|Graphviz|Mermaid|HTML/CSS|"
    r"程序制图|程序绘图|脚本制图|脚本绘图)", re.I
)

# 界面图的版面骨架词：同一份稿里两张界面图若骨架高度重合，出来就是"一个模子印的"。
# 这是实测踩过的坑——生图范式原先只给一个句式模板，照着填两遍必然雷同。
LAYOUT_TOKENS = ("顶部", "标题栏", "导航页签", "指标卡", "中央主区", "主体",
                 "左侧", "右侧", "底部", "表格区", "筛选", "时间范围", "左右两栏")
LAYOUT_DUP_RATIO = 0.75   # 骨架词重合比例超过此值即判雷同

LIST_VERB_RE = re.compile(r"(支持|提供|实现|具备|涵盖|包括)")

# 数字写法：范例一律用阿拉伯数字（40秒/5%/0.008~0.018/47625个/35℃），
# 中文数字只用于语义性计数（"三个阶段"）。"二乘二格点""百分之五"是自造的别扭写法。
CN_NUM_MISUSE = [
    (re.compile(r"[一二三四五六七八九]乘[一二三四五六七八九]"), "维度/尺寸的乘积应写成 2×2 这类阿拉伯数字形式"),
    (re.compile(r"百分之[一二三四五六七八九十百零]+"), "百分比应写成 5% 这类形式"),
    (re.compile(r"[两二三四五六七八九十]+千米乘"), "空间分辨率应写成 3km×3km 这类形式"),
    # 🔥 通用判据：中文数字 + 计量单位。原先只列了几个固定短语，
    # 「二米温度」「十米风速」「十五分钟累计降水」「百米两层」这类全部漏网
    # （实测在光伏稿里漏掉 3 处，其中「十米风速」是气象要素的标准名，
    #   写成中文数字后代理师无法与 10m 高度层对应）。
    #
    # 两处易错，都踩过：
    #   ① 不能在单位后加「非中文」的 lookahead——中文正文里单位后面本就跟中文
    #      （「十米风速」的 米 后面是 风），加了等于永不命中。
    #   ② 数词必须以**纯数字字**结尾（零一二三四五六七八九十百），否则裸写的
    #      单位会被自己吃掉：「千瓦」会被拆成数词「千」+ 单位「瓦」而误报。
    #      写成 `一千瓦` 时则由「一」+「千瓦」正确命中。
    #   ③ 也不能在数词前加「非中文」的 lookbehind——中文正文里数词前面
    #      本就是中文（「保留十米」的 十 前面是 留），加了同样等于永不命中。
    (re.compile(r"[零一二三四五六七八九十百千万]{0,3}"
                r"[零一二三四五六七八九十百]"
                r"(?=千瓦时|兆瓦时|千瓦|兆瓦|千伏|千米|千克|摄氏度|"
                r"厘米|毫米|公里|分钟|小时|米|秒|瓦|伏|安|帕|升|吨|克)"
                # ④「十分钟级」「百兆瓦级」「毫秒级」是定性**尺度标签**不是量值，
                #   夹在「小时级、分钟级」中间写成「10min 级」反而不伦不类。
                r"(?!\S{0,3}级)"),
     "量值应写成阿拉伯数字加单位符号（10m / 15min / 35℃ / 480kW），中文数字只用于语义性计数"),
]
SENT_SPLIT_RE = re.compile(r"[。！？；\n]")
MIN_PROMPT_CHARS = 35
PREFIX_LEN = 5
PREFIX_RUN = 3


def load_banned_words(path: Path | None = None) -> dict[str, str]:
    """解析 assets/禁用语.md → {词: 分组名}。"""
    p = path or (HARNESS_ROOT / "assets" / "禁用语.md")
    out: dict[str, str] = {}
    group = "未分组"
    if not p.exists():
        return out
    for line in p.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("##"):
            group = s.lstrip("#").strip()
            continue
        if s.startswith("#") or s.startswith(">"):
            continue
        out[s] = group
    return out


def load_project_blacklist() -> list[str]:
    p = DATA_ROOT / "config" / "黑名单.md"
    if not p.exists():
        return []
    words = []
    for line in p.read_text(encoding="utf-8").splitlines():
        s = line.strip().lstrip("-").strip()
        if s and not s.startswith("#") and not s.startswith(">"):
            words.append(s)
    return words


def _blocks(text: str):
    """切成 (章号, 小点标题或None, 起始行号, [行]) 的块序列。"""
    lines = text.splitlines()
    cur_ch: int | None = None
    cur_sub: str | None = None
    start = 0
    buf: list[str] = []
    for i, raw in enumerate(lines):
        s = raw.strip()
        m_ch = CHAPTER_RE.match(s)
        m_sec = SECTION_RE.match(s)
        m_sub = SUBPOINT_RE.match(s)
        if m_ch or m_sec or m_sub:
            if buf:
                yield cur_ch, cur_sub, start, buf
            buf = []
            start = i + 1
            if m_ch:
                cur_ch, cur_sub = int(m_ch.group(1)), None
            elif m_sec:
                cur_ch, cur_sub = int(m_sec.group(1)), None
            else:
                cur_sub = s
            continue
        buf.append(raw)
    if buf:
        yield cur_ch, cur_sub, start, buf


def _finding(code, level, line, msg):
    return {"code": code, "level": level, "line": line, "msg": msg}


# 禁用语的**技术术语豁免**：清单里的词是按宣传口吻收录的（"唯一的选择"），
# 但其中若干个字同时是本领域的固定术语构件——「唯一标识」「唯一性」是数据结构
# 的基本概念，算法类专利几乎必然用到。按裸词匹配会把它们一并判红，逼着撰写者
# 把准确术语换成不准确的近义词，这是判据在帮倒忙。
# 豁免只认**紧跟其后**的构词，不认前文语境——「唯一的解决方案」照旧报红。
# 技术术语豁免：某些禁用词是**别的正常词的前缀**，子串匹配会误伤。
# 「唯一标识」不是绝对化用语，「图例中标注」里的「中标」也不是投标串味。
TERM_EXEMPT = {
    "唯一": ("标识", "性", "确定", "解", "索引", "键", "编号"),
    "中标": ("注", "记", "示"),      # 图例中标注 / 表中标记 / 框中标示
    "投标": ("准",),                  # 投标准…（罕见，留口）
    # 口语词同样会撞上更长的正常词：「按其实际可调方向」「由其实测状态决定」里的
    # 「其实」并不是口语连词。与「图例中标注」撞「中标」是同一类误报。
    "其实": ("际", "测", "施", "现", "质", "名", "例", "物", "体", "验"),
    "一堆": ("栈",),
}


def _exempt(word: str, s: str, pos: int) -> bool:
    tails = TERM_EXEMPT.get(word)
    return bool(tails) and s[pos + len(word):].startswith(tails)


def _check_banned(text: str) -> list[dict]:
    out = []
    banned = load_banned_words()
    blacklist = load_project_blacklist()
    for i, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if s.startswith(">") or s.startswith("#"):
            continue
        for w, group in banned.items():
            hits = [m.start() for m in re.finditer(re.escape(w), s)]
            if hits and all(_exempt(w, s, p) for p in hits):
                continue
            if w in s:
                out.append(
                    _finding("banned_words", "ERROR", i, f"命中禁用语「{w}」（{group}）")
                )
        for w in blacklist:
            hits = [m.start() for m in re.finditer(re.escape(w), s)]
            if hits and all(_exempt(w, s, p) for p in hits):
                continue      # 全部出现处都是更长正常词的一部分（图例中标注）
            if hits:
                out.append(
                    _finding("banned_words", "ERROR", i, f"命中项目黑名单「{w}」（串味）")
                )
    return out


def load_colloquial(path: Path | None = None) -> list[tuple[str, str, str, bool]]:
    """解析 assets/口语清单.md → [(匹配式, 改法, 分组名, 是否正则)]。

    行格式 `词` 或 `词 → 改法`；`re:` 开头按正则匹配。
    """
    p = path or (HARNESS_ROOT / "assets" / "口语清单.md")
    out: list[tuple[str, str, str, bool]] = []
    group = "未分组"
    if not p.exists():
        return out
    for line in p.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("##"):
            group = s.lstrip("#").strip()
            continue
        if s.startswith("#") or s.startswith(">") or s.startswith("**"):
            continue
        word, _, fix = s.partition("→")
        word = word.strip()
        fix = fix.strip()
        if not word:
            continue
        is_re = word.startswith("re:")
        out.append((word[3:].strip() if is_re else word, fix, group, is_re))
    return out


def _check_colloquial(text: str) -> list[dict]:
    """查语体：交底书要书面语、报告体，口语表达在这里是缺陷不是风格。

    **为什么必须单列一道闸**：「不出现口语」这条此前只写在
    `assets/contracts/块级要素契约.md` 的一行里——也就是只对读过契约并且愿意照做的
    执行者有效。实测踩过：一份装置类交底书的第 3 章背景技术里积了 21 处口语
    （主体扛不住、不是泄爆件不够用、被这条传力路径限死了、搬到野外就完全是另一回事、
    量程必须按预估峰值往上放），而当时的十二道闸全绿——`banned_words` 只做精确词表
    匹配，词表里一个口语词都没有，因而查不出。

    这道闸管**语体**不管**语气**：写得直接、具体、有判断是合格的书面语，
    口语化的评价词与句式不是。判据只收有明确书面对应词的表达，见 assets/口语清单.md。
    """
    out = []
    items = load_colloquial()
    if not items:
        return out
    for i, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if s.startswith((">", "#")):
            continue
        for word, fix, group, is_re in items:
            if is_re:
                hit = re.search(word, s)
                if not hit:
                    continue
            else:
                pos = [m.start() for m in re.finditer(re.escape(word), s)]
                # 全部出现处都是更长正常词的一部分（其实际 / 其实测）时不报
                if not pos or all(_exempt(word, s, q) for q in pos):
                    continue
                hit = None
            shown = hit.group(0) if is_re else word
            tail = f"，改写成「{fix}」" if fix else ""
            out.append(_finding(
                "colloquial_register", "ERROR", i,
                f"口语表达「{shown}」（{group}）——交底书是给代理师的输入，"
                f"口语段落要么被整段重写、要么原样进入申请文件{tail}"))
    return out


def _check_number_style(text: str) -> list[dict]:
    """数字写法规范：中文数字只用于语义性计数，量值一律阿拉伯数字。"""
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not s or s.startswith((">", "#")):
            continue
        for pat, hint in CN_NUM_MISUSE:
            m = pat.search(s)
            if m:
                out.append(_finding(
                    "cn_number_misuse", "ERROR", i,
                    f"「{m.group(0)}」用了中文数字表述量值——{hint}"))
                break
    return out


def _check_feature_listing(text: str) -> list[dict]:
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not s or s.startswith(("#", ">", "|", "[")):
            continue
        for sent in SENT_SPLIT_RE.split(s):
            if len(LIST_VERB_RE.findall(sent)) >= 3:
                out.append(
                    _finding(
                        "feature_listing", "ERROR", i,
                        "功能罗列体（一句里 3 次以上「支持/提供/实现」）——"
                        "清单进表格，正文写实现机制",
                    )
                )
                break
            if sent.count("、") >= 4 and LIST_VERB_RE.search(sent):
                out.append(
                    _finding(
                        "feature_listing", "ERROR", i,
                        "顿号罗列 ≥4 项且带罗列动词——改为 [TABLE: …] 承载",
                    )
                )
                break
    return out


def _check_ch5_blocks(text: str, cfg: dict | None = None) -> list[dict]:
    ptype = (cfg or {}).get("专利类型") or "方法"
    is_method = any(k in str(ptype) for k in METHOD_TYPES)
    out = []
    for ch, sub, start, buf in _blocks(text):
        if ch != 5 or sub is None:
            continue
        body = "\n".join(buf)
        # 只跳过"标题下什么都还没写"的骨架态；薄而空泛的块必须被判，
        # 否则「通过先进算法实现精准处理」这类泛写会从阈值下面溜过去。
        if len(re.sub(r"\s", "", body)) < 20:
            continue
        has_step = bool(STEP_RE.search(body))
        has_flow = bool(FLOW_RE.search(body))
        # 行间公式标记优先——范例有 62 个行间公式，公式是算法类专利的主力载体；
        # 退而认正文里的等号式（有些方法用文字描述计算过程也成立）
        has_formula = bool(FORMULA_MARK_RE.search(body)) or bool(FORMULA_RE.search(body))
        has_struct = bool(STRUCT_RE.search(body))
        ok = (has_step or has_flow or has_formula) if is_method else (
            has_step or has_flow or has_formula or has_struct
        )
        if not ok:
            hint = (
                "无步骤序列 / 无流程 / 无公式" if is_method
                else "无步骤序列 / 无流程 / 无公式 / 无装配配合关系"
            )
            out.append(
                _finding(
                    "ch5_not_reproducible", "ERROR", start,
                    f"{sub[:40]}：「处理」判据全不满足（{hint}）"
                    "——代理师据此写不出权利要求",
                )
            )
        elif not PARAM_RE.search(body):
            out.append(
                _finding(
                    "ch5_not_reproducible", "ERROR", start,
                    f"{sub[:40]}：有处理过程但无参数取值范围或接口字段定义",
                )
            )
        if not DIFFERENCE_RE.search(body):
            out.append(
                _finding(
                    "ch5_no_difference", "ERROR", start,
                    f"{sub[:40]}：缺「区别于现有技术」论述（硬拦项）",
                )
            )
        labels = [ln.strip()[:14] for ln in buf if ELEMENT_LABEL_RE.match(ln.strip())]
        if labels:
            out.append(_finding(
                "element_label_style", "ERROR", start,
                f"{sub[:40]}：用了字段标签写法（{'、'.join(labels[:3])}）——"
                "范例的小点是连续行文，五要素要化进叙述里。"
                "骨架：问题句 →「为此，本方法…」+ 机制 → 引表/引式 → 参数与约束补充"))
        else:
            # 没有标签时才查"行文里有没有那件事"——有标签的块先改形式再谈内容
            # 「输入/输出」是数据流概念，只对方法类查。装置/结构类的对应要素
            # 是构件与配合关系，已由 ch5_not_reproducible 的 STRUCT_RE 覆盖，
            # 拿数据流判据去卡结构件会把合格的机械描述判成缺要素（跨领域夹具实测）。
            # 三要素命中 2 项即放行、缺的那项只告警：关键词判据靠「难以/取自/结果为」这类
            # 词面认要素，过闸的办法只有往正文里补句子，是稿子越写越厚的推手之一。
            checks = [("解决的问题", PROBLEM_RE)]
            if is_method:
                checks += [("输入", INPUT_RE), ("输出", OUTPUT_RE)]
            missing = [name for name, rex in checks if not rex.search(body)]
            level = "ERROR" if len(missing) * 3 > len(checks) and len(checks) > 1 else "WARN"
            for name in missing:
                out.append(_finding(
                    "ch5_element_missing", level, start,
                    f"{sub[:40]}：行文里读不出「{name}」这一要素"))
    return out


def _check_template_prefix(text: str) -> list[dict]:
    """连续若干个自然段开头雷同 = 机械化平铺。

    空行是段落分隔符，**不能**当作 run 的中断——段落之间本来就隔着空行。
    只有结构行（标题/表格/标记/列表）才中断。
    """
    out = []
    paras: list[tuple[int, str]] = []  # (行号, 段首前缀)，None 表示结构中断
    for i, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not s:
            continue
        if s.startswith(("#", ">", "|", "[", "-", "*")):
            paras.append((i, ""))  # 结构行：中断标记
            continue
        paras.append((i, s[:PREFIX_LEN]))

    run: list[tuple[int, str]] = []
    for i, prefix in paras:
        if not prefix:
            run = []
            continue
        if run and run[-1][1] == prefix:
            run.append((i, prefix))
        else:
            run = [(i, prefix)]
        if len(run) == PREFIX_RUN:
            out.append(
                _finding(
                    "template_prefix", "ERROR", run[0][0],
                    f"连续 {PREFIX_RUN} 段以「{prefix}」开头——机械化平铺，"
                    "段落开头要有变化",
                )
            )
            run = []
    return out


def _ch6_tables_per_pillar(text: str, cfg: dict) -> list[dict]:
    """第 6 章**每个支柱**都要有数据表，不是全章有一张就行。

    原判据只看全章有无表：6.1 放一张、6.2/6.3 空写也能过（codex 审计复现）。
    """
    out = []
    pillar_ids = [p["id"] for p in (cfg.get("支柱") or [])]
    if not pillar_ids:
        return out
    lines = text.splitlines()
    cur_pid, cur_line, has_tbl = None, 0, False

    def close():
        if cur_pid and not has_tbl:
            out.append(_finding(
                "ch6_pillar_no_table", "ERROR", cur_line,
                f"第 6 章 {cur_pid} 那一节没有数据表——每个支柱的实施都要有自己的规模数字"))

    for i, raw in enumerate(lines, 1):
        s = raw.strip()
        m = SECTION_RE.match(s)
        if m:
            close()
            if int(m.group(1)) == 6:
                anchors = outline_mod.ANCHOR_RE.findall(s)
                cur_pid = next((a.split("-")[0] for a in anchors
                                if a.split("-")[0] in pillar_ids), None)
            else:
                cur_pid = None
            cur_line, has_tbl = i, False
            continue
        if CHAPTER_RE.match(s):
            close(); cur_pid, has_tbl = None, False; continue
        if cur_pid and s.startswith("[TABLE"):
            has_tbl = True
    close()
    return out


def _ch7_item_quality(text: str) -> list[dict]:
    """第 7 章每条效果须含「机制」与「对比」，只有断言不算。"""
    out = []
    o = outline_mod.parse(text)
    if 7 not in o["章"]:
        return out
    for line in o["章"][7]:
        s = line.strip()
        if not re.match(r"^[一二三四五六]是", s):
            continue
        # 只跳过"标题下还没写"的骨架态。护栏定在 60 会把空泛条目放过去——
        # 空泛的效果条目本来就短，这正是要拦的形态
        if len(re.sub(r"\s", "", s)) < 20:
            continue
        has_mech = bool(re.search(r"(通过|采用|依据|借助|基于)", s))
        has_cmp = bool(re.search(r"(相比|相较|对比|优于|区别于|较传统|较现有)", s))
        if not (has_mech and has_cmp):
            miss = "机制（通过/采用…）" if not has_mech else "对比（相比传统做法…）"
            out.append(_finding(
                "ch7_item_thin", "ERROR", 0,
                f"第 7 章条目「{s[:18]}…」缺{miss}——只有断言不算效果"))
    return out


_F_GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "eta": "η", "theta": "θ",
    "lambda": "λ", "mu": "μ", "nu": "ν", "pi": "π", "rho": "ρ", "sigma": "σ",
    "tau": "τ", "phi": "φ", "psi": "ψ", "omega": "ω", "kappa": "κ",
    "Delta": "Δ", "Sigma": "Σ", "Omega": "Ω", "epsilon": "ε",
}
_F_OPS = ("min|max|log|ln|exp|sin|cos|tan|arg|lim|sup|inf|det|dim|mod|frac|sum|prod|int|sqrt"
          "|cdot|times|div|le|leq|ge|geq|ne|neq|approx|in|prec|succ|preceq|succeq|mathbf|mathrm"
          "|text|left|right|ldots|cdots|quad|to|rightarrow|forall|exists|pm|bigcup|mid|setminus")
_FORMULA_LINE_RE = re.compile(r"^\[FORMULA\s*[:：]\s*(.+)\]\s*$")


def _formula_operator_indices(latex: str) -> set[str]:
    r"""取 \sum / \prod / \int / \min 这类算子**下标里**的指标与集合符号。

    只查这一类是刻意的：整条公式的全部符号做检查噪声极大（下标里的整词
    slack/leave 会被拆成单字母，正文写 `Td,i` 而记号归一成 `Tdi` 又对不上），
    实测 40 条公式能报出 38 条，等于没用。算子下标里的指标变量则是
    **必然需要当场交代**的一类——`\sum_{m \prec i}` 里的 m 与 i 若不解释，
    代理师无从知道求和范围。

    **带下标的按完整记号抽**：`\min_{u_j \in G_j}` 的真实符号是 u_j 与 G_j，
    正文会写成「uj」「Gj」；只抽孤立字母 u、G 会把已经解释过的写法判成未解释。
    """
    s = latex
    for k, v in _F_GREEK.items():
        s = s.replace("\\" + k, v)
    out: set[str] = set()
    for m in re.finditer(r"\\(?:sum|prod|int|min|max|arg\\?max|arg\\?min)_\{([^}]*)\}", s):
        body = re.sub(r"\\(?:" + _F_OPS + r")\b", " ", m.group(1))
        body = body.replace("^", " ").replace("'", " ")
        # 先吃掉「基符+下标」的完整记号（u_j → uj、S_{k} → Sk）
        for mm in re.finditer(r"([A-Za-zα-ωΑ-Ω])_\{?([A-Za-z0-9,]+)\}?", body):
            out.add(mm.group(1) + re.sub(r"[,\s]", "", mm.group(2)))
        rest = re.sub(r"[A-Za-zα-ωΑ-Ω]_\{?[A-Za-z0-9,]+\}?", " ", body)
        out |= set(re.findall(r"(?<![A-Za-z])([A-Za-z])(?![A-Za-z])", rest))
    return out


def _check_formula_legend(text: str) -> list[dict]:
    r"""公式里的指标变量必须在紧随其后的解释段里出现。

    实测暴露的写法：`e_k = D_k - \sum_{i \in S_k^{\'}} \Delta P_i` 之后直接
    接下一段论述，i 与 S_k 从未交代，代理师读不出求和范围。
    """
    out = []
    lines = text.splitlines()
    for i, raw in enumerate(lines):
        m = _FORMULA_LINE_RE.match(raw.strip())
        if not m:
            continue
        idx = _formula_operator_indices(m.group(1))
        if not idx:
            continue
        win = "".join(x for x in lines[i + 1:i + 6] if x.strip())[:400]
        # 正文里的符号可能写成行内公式 `$S_k$`，把它压平成 `Sk` 一并匹配，
        # 否则「已解释」的符号会被误判成未解释（实测：给正文变量套上 $…$ 之后
        # 这条闸立刻误报了 4 处）。
        # 🔥 压平前先把 LaTeX 希腊命令换成字符，与指标提取侧口径一致：
        # 提取侧对 `\sum_{\tau \in \Omega_i}` 得到的指标是 `Ωi`，而正文写
        # `$\Omega_i$` 压平只得到 `Omegai`，两边对不上。此时作者若改写成裸的
        # `Ω_i` 去迁就本闸，又会被 `raw_symbol_notation` 拦下——两道闸互相打架，
        # 希腊字母指标无解。压平前统一换字符即可解开。
        flat = win
        for _k, _v in _F_GREEK.items():
            flat = flat.replace("\\" + _k, _v)
        win += re.sub(r"[\\${}_^]", "", flat)
        miss = [v for v in sorted(idx)
                if not re.search(r"(?<![A-Za-z])" + re.escape(v) + r"(?![A-Za-z])", win)]
        if miss:
            out.append(_finding(
                "formula_index_undefined", "ERROR", i + 1,
                f"公式的求和/极值指标 {'、'.join(miss)} 未在紧随其后的解释里交代——"
                f"代理师无从知道求和范围，请补一句「其中 …」"))
    return out


# 裸符号记号：`P_pv_meas`、`c_i^om`、`x̂_net(t)`、`dθ_out/dt`、`F^{-1}` 这类
# LaTeX/下划线写法留在正文或表格里。它们既不是中文也不是排好版的数学对象，
# 在 Word 里就是一串带下划线的英文，代理师无法与行间公式里的同一符号对应。
#
# 🔥 判据形态换过一次。旧版按"基符 + 至少一层下标"的**结构**匹配，
# 结果七类漏网（用户在第五份稿子里一次抓出四种）：
#   dθ_out/dt   前面紧挨拉丁字母 d，被 lookbehind 挡掉
#   F^{-1}      只有上标没有下标，旧式要求必须有下标
#   x̂_net(t)   基符带组合重音，字符类不含 U+0300–U+036F
#   q'_τ(t)     基符带撇号、下标是希腊字母，两处都不在字符类里
#   Ṗ_pv        同上（点重音）
#   W̄          只有重音、无上下标
#   8640^{-1}   数字开头
# 现改为**扫描数学元字符本身**（下标线 / 上标号 / 组合重音 / 撇号 / 花括号），
# 再向两侧吃掉相邻的记号字符。只要正文里出现这些元字符就报——
# 它们在中文行文里没有别的合法用途。
_MATHY = r"A-Za-z0-9α-ωΑ-ΩθΘ̀-ͯ'′^_{}\\/·"
RAW_SYMBOL_RE = re.compile(
    r"[" + _MATHY + r"]*"
    r"(?:[_^]|[̀-ͯ]|′|'(?=[A-Za-z0-9_^])|\\[A-Za-z]+)"
    r"[" + _MATHY + r"]*"
)
# 允许留白的：文件路径、编程标识符、纯数字比值、常见英文缩写
RAW_SYMBOL_ALLOW_RE = re.compile(
    r"^(?:[\d.]+/[\d.]+|\d+(?:\.\d+)?%?|[A-Za-z]+/[A-Za-z]+|"      # 3/4、15%、kW/MWh
    r"MW·h/℃|kW·h|W/m²|Wh/m²|m³/kWh|g/kWh|元/\S+|\S*_text\S*|\S*_asset\S*)$"
)


def _check_raw_symbols(text: str) -> list[dict]:
    r"""正文与表格里不得残留裸符号记号。

    实测：五份稿子里共 142 处。行内公式转换是"尽力而为"的，
    必须配一道"检查是否做干净"的闸，否则漏网的那些会一路过完全部闸门——
    用户在成稿里一眼看到 `P_pv_meas`、`dθ_out/dt`，闸却全绿。
    """
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if s.startswith(("[FORMULA", "[IMAGE", "[TABLE", "#", ">")):
            continue
        # 已套行内公式的片段、各类标记、图片路径不参与判定
        s = re.sub(r"\$[^$]*\$|\[[^\]]*\]|素材库/\S+", "", s)
        for m in RAW_SYMBOL_RE.finditer(s):
            tok = m.group(0).strip("·/")
            if len(tok) < 2 or RAW_SYMBOL_ALLOW_RE.match(tok):
                continue
            out.append(_finding(
                "raw_symbol_notation", "ERROR", i,
                f"正文里残留裸符号记号「{tok}」——Word 里会渲染成带下划线的英文或"
                f"孤立重音，与行间公式里的同一符号对不上。改写成行内公式 `$……$`"))
    return out


def _check_heading_levels(text: str) -> list[dict]:
    """标题层级错位。

    框架约定：`## N.章名` / `### N.M 节名` / `#### （n）小点名`。
    写成 `# N.章名` + `## N.M 节名` 时，outline 解析器会把 `## 5.1` 当成"第 5 章"，
    章标题被最后一个 5.x 覆盖成「1 xxx」；渲染器同样把节渲成章，Word 大纲级别随之错乱。
    两道大纲闸只看章号与锚，验不出这一类错——实测是装配对账以「缺章」的形式
    间接暴露的，报错信息还容易被误读成误报。
    """
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if re.match(r"^#\s+\d\s*[.．、]", s):
            out.append(_finding("heading_level_wrong", "ERROR", i,
                                f"「{s[:26]}」章标题须用 `## N.章名`（两个井号），现在是一个"))
        elif re.match(r"^##\s+\d\.\d+\s", s):
            out.append(_finding("heading_level_wrong", "ERROR", i,
                                f"「{s[:26]}」节标题须用 `### N.M 节名`（三个井号），现在是两个"))
        elif re.match(r"^###\s*[（(]\d+[)）]", s):
            out.append(_finding("heading_level_wrong", "ERROR", i,
                                f"「{s[:26]}」小点标题须用 `#### （n）名`（四个井号），现在是三个"))
    return out


def _check_chapter_level(text: str, cfg: dict | None) -> list[dict]:
    out = []
    o = outline_mod.parse(text)
    if 6 in o["章"] and not o["表按章"].get(6):
        out.append(
            _finding("ch6_no_table", "ERROR", 0,
                     "第 6 章实施例没有任何 [TABLE: …]——实施例的说服力全在规模与数字")
        )
    elif cfg:
        out += _ch6_tables_per_pillar(text, cfg)
    out += _ch7_item_quality(text)
    if 7 in o["章"] and cfg:
        n_pillars = len(cfg.get("支柱") or [])
        items = 0
        for line in o["章"][7]:
            if re.match(r"^[-\s]*[一二三四五六]是", line.strip()):
                items += 1
        if items and items != n_pillars:
            out.append(
                _finding("ch7_pillar_mismatch", "ERROR", 0,
                         f"第 7 章效果条目 {items} 条 ≠ 支柱数 {n_pillars}——"
                         "效果必须逐条对应支柱")
            )
    return out


def _check_text_stage_images(text: str) -> list[dict]:
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        if IMAGE_RE.search(raw):
            out.append(
                _finding("image_in_text_stage", "ERROR", i,
                         "第一阶段禁止插图（两阶段不可倒）——先把正文写透，过闸后再配图")
            )
    return out


def _check_interface_layout_duplication(text: str) -> list[dict]:
    """同一份稿里的多张界面图不得共用同一版面骨架。"""
    out = []
    shots = []   # (行号, 图名, 骨架词集合)
    for i, raw in enumerate(text.splitlines(), 1):
        m = IMAGE_RE.match(raw.strip())
        if not m or m.group(1) != "IMAGE":
            continue
        payload = m.group(2)
        prompt = payload.split("|")[0]
        cap = payload.rsplit("|", 1)[-1].strip() if "|" in payload else ""
        if not _is_interface_prompt(prompt):
            continue
        skel = {k for k in LAYOUT_TOKENS if k in prompt}
        if skel:
            shots.append((i, cap, skel))

    for a in range(len(shots)):
        for b in range(a + 1, len(shots)):
            la, ca, sa = shots[a]
            lb, cb, sb = shots[b]
            inter = sa & sb
            ratio = len(inter) / max(1, min(len(sa), len(sb)))
            if ratio >= LAYOUT_DUP_RATIO and len(inter) >= 4:
                out.append(_finding(
                    "interface_layout_duplicated", "ERROR", lb,
                    f"界面图「{cb}」与「{ca}」的版面骨架重合 {len(inter)} 项"
                    f"（{'/'.join(sorted(inter))}），出图会是同一个模子——"
                    f"改用 assets/presets/生图范式.md 里的另一种版面原型"
                    f"（A总览 / B时序分析 / C对比诊断 / D明细清单）"))

    out += _check_interface_chrome(shots_chrome(text))
    out += _check_figure_values_unlocked(text)
    out += _check_effect_uses_chart(text)
    return out


# 页面外框三要素。换原型只换了主区内容、外框还是同一套时，出图仍然像一个模子——
# 实测：两张图分别用了 A 总览与 C 对比诊断，骨架词重合率没超阈值，
# 但都是「左侧深色导航 + 顶部指标卡行 + 下方表格」，用户一眼看出同质化。
_NEG = "无|不设|没有|不含|取消|去掉|不要"
# 否定式必须参与判定：提示词写「**无**左侧导航栏」时，只做子串匹配会命中"左侧导航栏"
# 判成"有左导航"。反过来，只要见到否定就一律判"无"也不对——同一句里常是
# 「无左侧导航栏，顶部为一行横向页签栏」，导航是有的，只是换了形态。
# 正确口径：**肯定匹配须排除被否定修饰的那一次出现**，再按左/顶/无依次落位。
def _hit(prompt: str, pat: str) -> bool:
    for m in re.finditer(pat, prompt):
        pre = prompt[max(0, m.start() - 8):m.start()]
        if re.search("(?:" + _NEG + ")(?:任何)?[^，。；]{0,6}$", pre):
            continue          # 这一次出现被否定了，不算
        return True
    return False


_NAV_LEFT = (r"左侧为?深色竖向导航", r"左侧为?深色导航", r"左侧导航栏", r"左侧竖向导航")
_NAV_TOP = (r"顶部为?一?行?横向页签", r"顶部为?页签栏", r"顶部导航页签",
            r"顶部为?平台标题栏", r"横向页签栏")
_NAV_NONE = (r"(?:" + _NEG + r")(?:任何)?[^，。；]{0,6}导航", r"弹窗", r"抽屉", r"对话框", r"全屏详情")
_KPI_POS = (r"指标卡", r"数据卡片", r"数据卡")
_KPI_NEG = (r"(?:" + _NEG + r")(?:任何)?[^，。；]{0,6}(?:指标卡|数据卡片|数据卡)",)
_CHROME_MAIN = (
    ("时间线为主", (r"纵向时间线", r"时间线", r"时间轴", r"事件流", r"流水页")),
    ("左右两栏对照", (r"左右两栏", r"两栏对照", r"左卡", r"对照卡片")),
    ("表单为主", (r"表单", r"输入框", r"下拉框", r"配置项", r"参数项")),
    ("表格为主", (r"多列数据表格", r"明细表格", r"数据表格", r"明细页", r"至少 ?8 ?行", r"分页控件")),
    ("时序大图", (r"时序图", r"大幅时序", r"曲线", r"折线")),
)


# 🔥 判「这是不是一张界面图」只能看**类型标记**，不能看提示词里有没有「界面」二字。
# 实测踩过：装置类稿的实景提示词几乎都要写一句免责——「画面中不出现软件界面、
# 人物面孔与厂名品牌」——这句里的「界面」被关键词匹配吃掉，三张实景图全被判成
# 界面图，接着报「没声明导航形态与主区结构」。**否定式提及被当成了肯定式声明。**
# 类型标记是权威：`[IMAGE: 实景。…]` 就是实景图，提示词里写什么都不改变这一点。
def _is_interface_prompt(prompt: str) -> bool:
    head = prompt.lstrip()
    if head.startswith("实景") or head.startswith("附图"):
        return False
    return any(w in prompt for w in ("界面", "驾驶舱", "看板", "页截图"))


def _chrome_of(prompt: str) -> tuple[str, str, str]:
    if any(_hit(prompt, x) for x in _NAV_LEFT):
        nav = "左侧竖导航"
    elif any(_hit(prompt, x) for x in _NAV_TOP):
        nav = "顶部横导航"
    elif any(re.search(x, prompt) for x in _NAV_NONE):
        nav = "无导航"
    else:
        nav = "未声明导航"
    kpi = ("有指标卡" if any(_hit(prompt, x) for x in _KPI_POS)
           else "无指标卡" if any(re.search(x, prompt) for x in _KPI_NEG)
           else "未声明指标卡")
    main = next((n for n, pats in _CHROME_MAIN if any(_hit(prompt, x) for x in pats)),
                "未声明主区")
    return nav, kpi, main


def shots_chrome(text: str) -> list[tuple[int, str, tuple[str, str, str]]]:
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        m = IMAGE_RE.match(raw.strip())
        if not m or m.group(1) != "IMAGE":
            continue
        payload = m.group(2)
        prompt = payload.split("|")[0]
        if not _is_interface_prompt(prompt):
            continue
        cap = payload.rsplit("|", 1)[-1].strip() if "|" in payload else ""
        out.append((i, cap, _chrome_of(prompt)))
    return out


# 效果类图名/提示词的标志词：说"好在哪"的图不该做成界面截图
EFFECT_WORDS = ("效果", "对照", "对比", "改善", "降幅", "提升", "诊断")


def _check_effect_uses_chart(text: str) -> list[dict]:
    """效果说明必须用数据分析图，不用界面图。

    效果是数据结论，套一层产品页面外壳只会让读者去看导航栏和指标卡，
    真正的对比反而被挤在中间（实测：效果对照被画成"诊断页"，
    页签、面包屑、指标卡占掉大半版面）。
    """
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        m = IMAGE_RE.match(raw.strip())
        if not m or m.group(1) != "IMAGE":
            continue
        payload = m.group(2)
        prompt = payload.split("|")[0]
        cap = payload.rsplit("|", 1)[-1].strip() if "|" in payload else ""
        if not _is_interface_prompt(prompt):
            continue
        if any(w in cap for w in EFFECT_WORDS):
            out.append(_finding(
                "effect_should_be_chart", "ERROR", i,
                f"图「{cap}」在讲效果，却用了界面范式——效果说明改用"
                f"数据分析图范式（白底纯图表、无导航无面包屑无指标卡，"
                f"见 assets/presets/生图范式.md 范式三）"))
    return out


# 提示词里声明了"有一张表/一个列表"的说法
_ROWS_DECLARED = (r"表格", r"明细表", r"结果表", r"列表", r"表头为", r"表头是",
                  r"每行显示", r"逐行", r"多列数据表")
# 把每一行的值写死的说法
_VALUES_LOCKED = (r"锁定为", r"逐行数值", r"数值依次", r"依次为", r"数值如下",
                  r"取值依次", r"不得出现上述之外", r"不得自行编造")


def _check_figure_values_unlocked(text: str) -> list[dict]:
    """界面图提示词声明了表格或列表，却没把每一行的值写死。

    **为什么这是必须拦的**：实测同一批图里，凡在提示词中锁死的数值（指标卡、
    柱状图柱顶）全部正确，凡只说了"一张四维对账结果表"而没给行值的，模型一律
    自造——生成的表里写着 1248 与 1236，而正文写的是 186 与 185。

    这类错误任何一道现有闸都看不见：`figure_only_value` 查的是提示词里的数字，
    而伪造发生在图像内部；装配对账查的是文字，不读图。图一旦进了交底书，
    代理师会拿它去圈权利要求的特征范围——图上的数字是会进保护范围的。

    唯一能机械判定的入口就在提示词：声明了行结构就必须给出行值。
    """
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        m = IMAGE_RE.match(raw.strip())
        if not m or m.group(1) != "IMAGE":
            continue
        payload = m.group(2)
        prompt = payload.split("|")[0]
        cap = payload.rsplit("|", 1)[-1].strip() if "|" in payload else ""
        if not prompt.lstrip().startswith("界面"):
            continue
        if not any(re.search(x, prompt) for x in _ROWS_DECLARED):
            continue
        if any(re.search(x, prompt) for x in _VALUES_LOCKED):
            continue
        out.append(_finding(
            "figure_table_values_unlocked", "ERROR", i,
            f"界面图「{cap}」的提示词声明了表格或列表，却没把每一行的值写死——"
            f"实测模型此时一律自造数字，且伪造发生在图像内部，任何一道闸都查不出来。"
            f"照正文已写定的数据补一句「逐行数值锁定为 …」，并加上"
            f"「图中不得出现上述之外的任何数字」"))
    return out


# 生图模型稳定写错的字。左边是正字，右边是它实际写出来的那个。
# 实测同一批 11 张图里，凡出现「阈值」的 3 张全部写成「阀值」——不是偶发乱码，
# 是稳定偏置，因此只能在提示词里点名，出图后再核一遍。
# 左边是正字，右边是它实际写出来的那个，第三项是图上应当改用的替代词。
# 实测：点名（"必须写作阈值，不得写成阀值"）只对界面图有效，两张线条流程图重画后
# 仍然写成「阀值」——点名是概率上的帮助，不是解法。**只有换词才可靠**。
_TYPO_PRONE = {"阈值": ("阀值", "限值 / 门限"),
               "箝位": ("钳位", "限位"),
               "耦合": ("藕合", "关联"),
               # 实测：提示词写「下截断至零／上截断至核减上限」，image_gen 连续多次
               # 都画成「下载断／上载断」，追加点名也拦不住，只能换词。
               "截断": ("载断", "限幅 / 取下限 / 取上限")}

# 元描述占位词：提示词里写「标注该环节的输出物」，模型会把「输出物」三个字
# 原样画到图上——它不知道那是让你去填的占位，只当成要写的标签文字。
# 实测一张全链路图的四条引线全写着「输出物」，图上因而没有任何信息。
# 这与括号子标签是同一类失效：**提示词里凡是"由你来定"的地方都必须当场定死**。
_PLACEHOLDER_WORDS = ("输出物", "相应内容", "对应内容", "相关参数", "对应参数",
                      "相应参数", "对应名称", "相应名称", "该环节的输出")

# 只给性质、不给位置的措辞。数值图里出现这些词而不给「值→位置」映射，
# 模型会把不同数值画在同一高度、把合格区画到门限线的错误一侧（实测栽过三次）。
_VAGUE_GEOM = ("明显短得多", "明显更高", "明显更长", "依次增大", "依次减小",
               "长度依次", "高度依次", "围出一个区域", "围出一个矩形")
# 已经给了位置映射的说法
_GEOM_ANCHORED = (r"位于纵轴", r"位于横轴", r"约[一二三四五六七八九]成高", r"分之一处",
                  r"刻度依次为", r"顶端刻度", r"合格区在", r"上方.{0,6}下方", r"以上.{0,4}以左",
                  r"成正比")


def _check_prompt_vague_geometry(text: str) -> list[dict]:
    """数值图只给性质约束、不给「值→位置」映射。

    **只管附图与界面图，不管实景图**。实景图画的是现场形态，没有数值要定位，
    「三块面型的起伏依次增大」在实景图里是一句正常的场景描述而不是含糊约束；
    把附图那套坐标写法套到实景图上，只会把画面写僵——实景图恰恰是该让模型
    自己发挥的地方，提示词只写要素（画面主体、正在发生的动作、物料形态与颜色、
    环境光线），不写死位置与比例。
    """
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        m = IMAGE_RE.match(raw.strip())
        if not m or m.group(1) != "IMAGE":
            continue
        payload = m.group(2)
        prompt = payload.split("|")[0]
        if prompt.lstrip().startswith("实景"):
            continue
        cap = payload.rsplit("|", 1)[-1].strip() if "|" in payload else ""
        hit = [w for w in _VAGUE_GEOM if w in prompt]
        if not hit:
            continue
        if any(re.search(x, prompt) for x in _GEOM_ANCHORED):
            continue
        out.append(_finding(
            "prompt_vague_geometry", "ERROR", i,
            f"图「{cap}」的提示词用「{hit[0]}」这类性质约束描述位置或长短，却没给"
            f"「值→位置」的映射——实测模型会把不同数值的点画在同一高度、"
            f"把合格区画到门限线的错误一侧。给纵轴顶端刻度并逐点写"
            f"「该值位于纵轴约几成高处」，判据类图再直接点名合格区在门限线的哪一侧"))
    return out



_DECISION_WORDS = ("菱形", "判断框", "判定框")
# 「主链各框依次直连」的声明——有这句，判断框就没法串进主链
_CHAIN_LINKED = (r"相邻框[^。；]{0,20}箭头", r"依次[^。；]{0,30}箭头连接",
                 r"各框[^。；]{0,20}依次[^。；]{0,10}连接", r"逐个[^。；]{0,20}箭头连接")
# 明写判断框串在主链上的写法——有其一即放行
_DECISION_INLINE = (r"主链[^。；]{0,12}(经|过|穿过|进入)[^。；]{0,12}(菱形|判断框|判定框)",
                    r"(菱形|判断框|判定框)[^。；]{0,12}串(在|入)[^。；]{0,8}主链",
                    r"主链[^。；]{0,10}(在此|于此|在该处)[^。；]{0,6}断开",
                    r"第[一二三四五六七八九十\d]+个?框[^。；]{0,20}箭头[^。；]{0,10}(先)?"
                    r"(进入|接入|指向)[^。；]{0,6}(菱形|判断框|判定框)")


def _check_prompt_decision_bypassed(text: str) -> list[dict]:
    """判断框旁挂：主链声明了各框依次直连，判断框却挂在主链之外。

    这是**提示词写出来的错**，不是模型画歪的——交付稿里栽过一次：提示词写
    「横向五个框，相邻框用向右细箭头连接。第二个框下方一个菱形判断框……
    否分支向右回主链」，模型完全照做，于是第二框有一条箭头直连第三框、
    判断框挂在下面，两条分支最后汇到同一个入口。**照图执行可以整个跳过判断**，
    与正文「跨时段请求必须分摊」的流程不符。按硬伤清单属「连线绕过某个框」。

    静态可查，因而拦在出图之前——省的是一整轮生成的钱与时间。
    修法只有一条：**主链在判断框处断开**，写成「第二个框的箭头进入菱形，
    菱形的是分支接 X 框后汇入第三框，否分支直接汇入第三框」。
    """
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        m = IMAGE_RE.match(raw.strip())
        if not m or m.group(1) != "IMAGE":
            continue
        payload = m.group(2)
        prompt = payload.split("|")[0]
        if prompt.lstrip().startswith("实景"):
            continue
        cap = payload.rsplit("|", 1)[-1].strip() if "|" in payload else ""
        hit = next((w for w in _DECISION_WORDS if w in prompt), None)
        if not hit:
            continue
        if not any(re.search(x, prompt) for x in _CHAIN_LINKED):
            continue
        if any(re.search(x, prompt) for x in _DECISION_INLINE):
            continue
        out.append(_finding(
            "prompt_decision_bypassed", "ERROR", i,
            f"图「{cap}」的提示词既声明主链各框依次用箭头直连，又把{hit}挂在主链之外——"
            f"判断框会被主链绕过，画出「不经判断也能走完全程」的流程，"
            f"与正文不符（属硬伤「连线绕过某个框」）。改法：主链在判断框处断开，写成"
            f"「第 N 个框的箭头进入{hit}，是分支接 X 框后汇入第 N+1 框，否分支直接汇入第 N+1 框」"))
    return out


def _check_prompt_placeholder_label(text: str) -> list[dict]:
    """提示词把元描述当成图上要写的文字。"""
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        m = IMAGE_RE.match(raw.strip())
        if not m or m.group(1) != "IMAGE":
            continue
        payload = m.group(2)
        prompt = payload.split("|")[0]
        cap = payload.rsplit("|", 1)[-1].strip() if "|" in payload else ""
        hit = [w for w in _PLACEHOLDER_WORDS if w in prompt]
        if hit:
            out.append(_finding(
                "prompt_placeholder_label", "ERROR", i,
                f"图「{cap}」的提示词里出现占位词「{hit[0]}」——那是写给你自己看的元描述，"
                f"生图模型会把这几个字原样画到图上（实测一张全链路图的四条引线全写着"
                f"「输出物」，图上因而没有任何信息）。把每处占位替换为该处真正要写的名称"))
    return out


# 括号补充会被模型当成分组标题，再自造一层子标签填进去
_PAREN_RE = re.compile(r"[（(][^（()）]*[、，,][^（()）]*[）)]")
_SUBLABEL_GUARD = (r"不得添加任何括号", r"不得添加括号", r"不得再添加子标签",
                   r"不得添加.{0,6}子标签", r"只写上面给定的文字", r"不得出现任何其它名称")


def _check_prompt_typo_and_sublabel(text: str) -> list[dict]:
    """两类出图后必然踩、而只能在提示词里预防的坑。

    ① **高危错字**：模型对个别词有稳定的写错偏置，「阈值→阀值」实测命中率 100%。
       图里一个错字，代理师就得退回重画，而写后闸只读文字不读图——
       唯一的机械入口就是"提示词里有没有点名"。

    ② **括号补充被再展开一层**：提示词写 `模块名（要点1、要点2、要点3）`，
       模型不把要点词当内容，而当成分组标题，再自造一层子标签填进去。
       实测 `四段滞后建模（取样、输送、前处理、分析）` 出图成了
       「快速响应段/传输段/混合段/稳态段」，四个段名全错；`成因归属` 被展开成
       「模型/光谱/工艺/采样/其他」，凭空多一个"其他"类。
       这是**图生特征**——图上多出来的实体名会进权利要求的保护范围。
    """
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        m = IMAGE_RE.match(raw.strip())
        if not m or m.group(1) != "IMAGE":
            continue
        payload = m.group(2)
        prompt = payload.split("|")[0]
        cap = payload.rsplit("|", 1)[-1].strip() if "|" in payload else ""
        hit = [w for w in _TYPO_PRONE if w in prompt]
        if hit:
            w = hit[0]
            wrong, alt = _TYPO_PRONE[w]
            out.append(_finding(
                "prompt_typo_prone_word", "ERROR", i,
                f"图「{cap}」的提示词让模型在图上写「{w}」——实测它会稳定写成「{wrong}」"
                f"（同批出现该词的 3 张全中），且在提示词里点名正字也拦不住线条流程图。"
                f"把图上的这个词换成「{alt}」（正文与图注照旧写「{w}」，只换图里的字，"
                f"语义不变而无同音易混字）"))
        if (not prompt.lstrip().startswith("实景")
                and _PAREN_RE.search(prompt)
                and not any(re.search(x, prompt) for x in _SUBLABEL_GUARD)):
            out.append(_finding(
                "prompt_sublabel_unguarded", "ERROR", i,
                f"图「{cap}」的提示词用括号列了要点词，却没禁止模型再展开一层——"
                f"实测模型把括号里的词当成分组标题、另造一层子标签填进去，"
                f"造出的名字与正文毫无关系（四段名全错、成因归属凭空多出\"其他\"类）。"
                f"这是图生特征，会污染权利要求的特征范围。把要点词提升为并列同级框，"
                f"并补一句「每个框内只写上面给定的文字，不得添加任何括号补充说明或子标签」"))
    return out


# 第 6 章的"实况"长什么样，取决于这套方案的实施发生在哪里。
# 软件类发生在屏幕上，实况就是界面；工艺与装置类发生在物理世界里，
# 实况就是产线、工位、样机、装配体。范式原先一律把第 6 章定成界面范式，
# 那是按软件类定的——一条回收产线的实施例配四张软件截图，
# 代理师看到的是一套管理系统而不是一条产线。
SCENE_TYPES = ("工艺", "流程", "装置", "结构", "材料", "产品")


def _check_ch6_paradigm_by_type(text: str, cfg: dict | None) -> list[dict]:
    """工艺与装置类的第 6 章实况图不得以软件界面为主体。"""
    ptype = (cfg or {}).get("专利类型") or ""
    if not any(k in ptype for k in SCENE_TYPES):
        return []
    out, iface, scene = [], [], 0
    for i, raw in enumerate(text.splitlines(), 1):
        m = IMAGE_RE.match(raw.strip())
        if not m or m.group(1) != "IMAGE":
            continue
        payload = m.group(2)
        prompt = payload.split("|")[0].lstrip()
        cap = payload.rsplit("|", 1)[-1].strip() if "|" in payload else ""
        if prompt.startswith("界面"):
            iface.append((i, cap))
        elif prompt.startswith("实景"):
            scene += 1
    # 允许配一张记录或监控界面作辅证，但不得成为主体
    if len(iface) > 1 or (iface and scene == 0):
        i, cap = iface[-1]
        out.append(_finding(
            "wrong_paradigm_by_type", "ERROR", i,
            f"专利类型为「{ptype}」，第 6 章的实况应是产线、工位、样机、装配体这类"
            f"**实景**，而本稿有 {len(iface)} 张界面图、{scene} 张实景图——"
            f"界面图「{cap}」使实施例看起来像一套管理系统而不是一条产线。"
            f"把主体改为 `[IMAGE: 实景。…]`（范式四，见 assets/presets/生图范式.md），"
            f"确有配套记录界面时最多保留 1 张作辅证"))
    return out


def _check_interface_chrome(shots) -> list[dict]:
    """两张界面图的页面外框三要素（导航形态 / 有无指标卡行 / 主区结构）
    必须至少有 2 项不同，否则换了原型也还是同一个模子。

    外框必须**逐项写进提示词**。实测：第二张图没声明导航形态，出图时模型
    自作主张补了一条与第一张相同的左侧深色导航，两张图外框撞了 3 项——
    没声明不等于没有，只等于"由模型替你选"，而它总是选同一套驾驶舱外框。
    """
    out = []
    for ln, cap, f in shots:
        undecl = [n for n, v in zip(("导航形态", "主区结构"), (f[0], f[2]))
                  if v.startswith("未声明")]
        if undecl:
            out.append(_finding(
                "interface_chrome_undeclared", "ERROR", ln,
                f"界面图「{cap}」没在提示词里声明{'、'.join(undecl)}——"
                f"不声明模型就会补成默认的驾驶舱外框，几张图必然雷同。"
                f"照 assets/presets/生图范式.md 的「外框三要素」逐项写死"))
    for a in range(len(shots)):
        for b in range(a + 1, len(shots)):
            la, ca, fa = shots[a]
            lb, cb, fb = shots[b]
            if any(v.startswith("未声明") for v in fa + fb):
                continue          # 先补声明，再谈重合
            same = [x for x, y in zip(fa, fb) if x == y]
            if len(same) >= 2:
                out.append(_finding(
                    "interface_chrome_duplicated", "ERROR", lb,
                    f"界面图「{cb}」与「{ca}」的页面外框有 {len(same)} 项相同"
                    f"（{'、'.join(same)}）——换版面原型只换主区内容不够，"
                    f"导航形态／指标卡行／主区结构三项里至少要有 2 项不同。"
                    f"实施例不该全是驾驶舱：配置页、事件流水页、单对象详情抽屉"
                    f"同样是佐证工程落地的界面"))
    return out


# 引出句写了「如下图所示」，后面却没有图——`visual_no_lead_in` 的反向。
# 两个方向都要查：有图无引出句读起来突兀，**有引出句无图则是静默漏图**，
# 后者更危险——正文承诺了一张图，读者翻不到，而装配对账只对账已有的标记，
# 盘点数与占位数一致，一路到出件都不会有人发现。
# 实测就是这么栽的：批量插图时行号在插入过程中偏移，最后一张的插入点落到
# 文件末尾之外被静默丢弃，全套闸照样全绿。
LEAD_IN_FIG_RE = re.compile(r"(如下图所示|下图为|见下图)[。：:，,]?\s*$")
LEAD_IN_TAB_RE = re.compile(r"(如下表所示|下表为|见下表)[。：:，,]?\s*$")


def _check_lead_in_without_visual(text: str) -> list[dict]:
    """引出句之后若干行内没有对应的图/表标记。"""
    out = []
    lines = text.splitlines()
    for i, raw in enumerate(lines):
        s = raw.strip()
        for rx, kind, mark in ((LEAD_IN_FIG_RE, "图", IMAGE_RE),
                               (LEAD_IN_TAB_RE, "表", TABLE_RE)):
            if not rx.search(s):
                continue
            # 引出句与标记之间只允许空行，最多向后看 3 行
            nxt = [x.strip() for x in lines[i + 1:i + 4] if x.strip()]
            if nxt and mark.search(nxt[0]):
                continue
            out.append(_finding(
                "lead_in_without_visual", "ERROR", i + 1,
                f"正文写了「{kind}如下所示」，其后却没有对应的 {kind} 标记——"
                f"这是静默漏{kind}：正文承诺了一张{kind}，读者翻不到，"
                f"而装配对账只对账已有的标记，盘点数与占位数一致，一路到出件都发现不了。"
                f"补上标记，或删掉这句引出句"))
    return out


def _check_visual_stage(text: str, cfg: dict | None = None) -> list[dict]:
    out = _check_interface_layout_duplication(text)
    out += _check_ch6_paradigm_by_type(text, cfg)
    out += _check_prompt_typo_and_sublabel(text)
    out += _check_lead_in_without_visual(text)
    out += _check_prompt_placeholder_label(text)
    out += _check_prompt_vague_geometry(text)
    out += _check_prompt_decision_bypassed(text)
    lines = text.splitlines()
    cur_ch: int | None = None
    last_visual_line = -10
    in_table = False

    for i, raw in enumerate(lines, 1):
        s = raw.strip()
        m_ch = CHAPTER_RE.match(s)
        m_sec = SECTION_RE.match(s)
        if m_ch:
            cur_ch = int(m_ch.group(1))
        elif m_sec:
            cur_ch = int(m_sec.group(1))

        if s.startswith("|"):
            in_table = True
            continue
        if in_table and not s:
            in_table = False
            continue

        m_vis = ANY_VISUAL_RE.search(s)
        if not m_vis:
            continue

        # ① 图表连排：上一个图表标记与本行之间没有正文段
        if last_visual_line > 0:
            between = [
                x.strip() for x in lines[last_visual_line:i - 1]
            ]
            prose = [
                x for x in between
                if x and not x.startswith(("|", "[", "#", ">"))
            ]
            if not prose:
                out.append(
                    _finding("adjacent_visuals_no_prose", "ERROR", i,
                             "图表连排、之间无正文过渡——健康节奏是"
                             "段→引出句+表→段→引出句+图→收束段")
                )
        last_visual_line = i

        # ② 引出句
        lead = ""
        for back in range(i - 2, max(-1, i - 6), -1):
            t = lines[back].strip()
            if t and not t.startswith(("|", "[", "#", ">")):
                lead = t
                break
        if not LEAD_IN_RE.search(lead):
            out.append(
                _finding("visual_no_lead_in", "ERROR", i,
                         "图表前没有引出句——表前写「……如下表所示。」，图前写「……如下图所示。」")
            )

        # ③④ 生图提示词范式与长度
        m_img = IMAGE_RE.search(s)
        if m_img and m_img.group(1) == "IMAGE":
            payload = m_img.group(2)
            prompt = payload.split("|")[0].strip()
            body = re.sub(r"^[^。．.]*[。．.]", "", prompt).strip() or prompt
            if len(re.sub(r"\s", "", body)) < MIN_PROMPT_CHARS:
                out.append(
                    _finding("prompt_too_short", "ERROR", i,
                             f"生图提示词不足 {MIN_PROMPT_CHARS} 字，出图必空洞")
                )
            if cur_ch is not None and cur_ch <= 5:
                hit = [w for w in INTERFACE_WORDS if w in prompt]
                if hit:
                    out.append(
                        _finding("wrong_paradigm_by_chapter", "ERROR", i,
                                 f"第 {cur_ch} 章用了界面范式词 {hit}——"
                                 "1–5 章须用白底黑线附图范式（正式附图候选）")
                    )
    return out


def _check_forbidden_figure_sources(text: str) -> list[dict]:
    """正式附图只接受 Image 2 位图，SVG 与程序制图在草稿层直接阻断。"""
    out: list[dict] = []
    cur_ch: int | None = None
    for i, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        m_ch = CHAPTER_RE.match(s)
        m_sec = SECTION_RE.match(s)
        if m_ch:
            cur_ch = int(m_ch.group(1))
        elif m_sec:
            cur_ch = int(m_sec.group(1))
        if SVG_ASSET_RE.search(s):
            out.append(_finding(
                "svg_asset_forbidden", "ERROR", i,
                "禁止 SVG、内嵌 SVG 与 SVG 转位图；请用 Image 2 直接生成 PNG/JPEG"
            ))
        if cur_ch is not None and cur_ch <= 5 and s.startswith("[IMAGE:"):
            if PROGRAMMATIC_PATENT_FIGURE_RE.search(s):
                out.append(_finding(
                    "programmatic_patent_figure_forbidden", "ERROR", i,
                    "第 1–5 章正式附图禁止程序制图替代，请用 Image 2 逐张生成并核验"
                ))
    return out


def _check_structure_parsable(text: str) -> list[dict]:
    """稿子必须能被解析出章节结构，否则本闸的大半判据根本没跑过。

    **这是一道元判据，防的是"闸看着通过其实什么都没查"**。绝大多数判据
    （第 5 章五要素、区别论述、可复现性、第 6 章配表、第 7 章条目数）都挂在
    `_blocks()` 切出的块上。稿子若没有 markdown 标题层级，`_blocks()` 切不出
    任何块，这些判据一条都不执行，而本闸照样打印 ✅。

    实测踩过：整整一章 3.7 万字符的技术方案用纯文本行写标题，写后闸连报三轮
    全绿，直到终审按锚查贯通才暴露——那时才发现第 5 章从未被检查过。
    判据"有没有查"必须自己先被查一遍。
    """
    body = "\n".join(ln for ln in text.splitlines()
                     if not ln.strip().startswith(">"))
    if not body.strip():
        return []
    if any(CHAPTER_RE.match(ln.strip()) or SECTION_RE.match(ln.strip())
           or SUBPOINT_RE.match(ln.strip()) for ln in body.splitlines()):
        return []
    # 看得出是正文（有成段文字）却一个标题都解析不出来，才报——
    # 发明名称这类单行短稿本来就没有下级标题，不该被拦
    if len(body) < 400:
        return []
    return [_finding(
        "structure_unparsed", "ERROR", 1,
        "整份稿子解析不出任何章/节/小点标题——本闸的第 5 章五要素、区别论述、"
        "可复现性、第 6 章配表、第 7 章条目数等判据全部挂在标题切出的块上，"
        "解析不出块就等于这些判据一条都没跑。标题须写成 `## 5.技术方案`、"
        "`### 5.1 …… [P1]`、`#### （1）…… [P1-1]` 的 markdown 层级并带锚")]


# ---------- 大纲 → 草稿的体例泄漏 ----------
# 大纲模板用「- 收束段：…」「- 目标（1）：… [P1]」这类**标签**排版，方便人看计划；
# 撰写时若把标签原样带进草稿，Word 里就会出现「收束段：通过本发明的实施……」这种
# 写作脚手架，而且「目标（1）：」不是条目体例——贯通闸只认条目行，终审会报
# "支柱未落点"，报错指向支柱而真因是体例，很难对上号。实测踩过：第 4/7 章整章
# 带着标签过了写后闸，直到终审才被拦，且第 7 章因为一条「一是」都没有，
# 条目质量判据对空集全部放行。所以在写后闸当场按真因报。
OUTLINE_LABEL_RE = re.compile(
    r"^(?:[-*]\s+)?(名称|领域段|形势段|收束段|总述段|路线段|引入段|载体段|正文)\s*[:：]")
ITEM_LABEL_RE = re.compile(
    r"^(?:[-*]\s+)?(目标|缺陷|效果)\s*[（(]?\s*[0-9一二三四五六七八九十]+\s*[)）]?\s*[:：]")
_ANCHOR_IN_LINE_RE = re.compile(r"\[(?:P|D)\d+(?:-\d+)?\]")


def _check_outline_leak(text: str, cfg: dict | None = None) -> list[dict]:
    out: list[dict] = []
    cur_ch: int | None = None
    ch7_prose = 0
    ch7_items = 0
    loose: list[tuple[int, int, str]] = []      # (行号, 章, 锚) —— 挂在普通段落上的锚
    # 与贯通闸同口径：锚在标题行或条目行上才算落点。段落里重复一次锚是合法写法
    # （历史认可稿里「### 4.1 … [P1]」下的段落会再提一次），只有该锚在本章
    # **没有任何合法落点**时，段落上的那个锚才是问题。
    landed = {(ch, a) for a, rec in outline_mod.parse(text)["锚"].items()
              for ch in rec["落点章"]}
    for i, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        m_ch = CHAPTER_RE.match(s)
        m_sec = SECTION_RE.match(s)
        if m_ch:
            cur_ch = int(m_ch.group(1))
            continue
        if m_sec:
            cur_ch = int(m_sec.group(1))
            continue
        if not s or s.startswith(("#", "|", "[", ">")):
            continue
        if cur_ch == 7:                 # 先计数：下面几条判据命中后会 continue
            if re.match(r"^[一二三四五六七八九十]是", s):
                ch7_items += 1
            ch7_prose += len(re.sub(r"\s", "", s))
        m = OUTLINE_LABEL_RE.match(s)
        if m:
            out.append(_finding(
                "outline_label_residue", "ERROR", i,
                f"行首残留大纲标签「{m.group(1)}：」——那是大纲排版用的脚手架，"
                "不是正文。删掉标签，直接写句子"))
            continue
        m = ITEM_LABEL_RE.match(s)
        if m:
            want = "「一是/二是/三是」" if m.group(1) == "效果" else "「（1）（2）（3）」"
            out.append(_finding(
                "item_style_off_exemplar", "ERROR", i,
                f"条目以「{m.group(1)}…：」起头——实例体例是直接以{want}起头"
                "（见 assets/examples/）。贯通闸只认条目行，带着这个前缀终审会报"
                "「支柱未落点」"))
            continue
        if cur_ch in (3, 4, 7) and not outline_mod.ITEM_RE.match(s):
            for a in _ANCHOR_IN_LINE_RE.findall(s):
                loose.append((i, cur_ch, a.strip("[]").split("-")[0]))
    for i, ch, a in loose:
        if (ch, a) not in landed:
            out.append(_finding(
                "anchor_not_on_item", "ERROR", i,
                f"第 {ch} 章的锚 [{a}] 只挂在普通段落上、本章没有合法落点——锚须挂在"
                "标题行或条目行（第 3/4 章以「（n）」起头、第 7 章以「一是」起头），"
                "否则贯通闸不算落点、终审报「支柱未落点」"))
    # 零条目豁免只该保护"标题下还没写"的骨架态；写了几百字却一条「一是」都没有，
    # 说明体例整章跑偏——条目质量判据对空集全放行，正是要在这里堵的洞
    if ch7_prose >= 200 and ch7_items == 0:
        out.append(_finding(
            "ch7_no_items", "ERROR", 0,
            "第 7 章已有正文却没有任何「一是/二是/三是」条目——效果须逐支柱成条，"
            "条目质量与支柱对应两道判据都挂在条目上，零条目等于整章免检"))
    return out


# 占位没写提示词就去"出图"：[FIGURE: 图名] 是大纲期的落位标记，第二阶段要改写成
# [IMAGE: 类型。提示词 | 图名]。visual 档是出图的前置闸，若对它放行，gen_image 盘点
# 会显示 0 张而闸是绿的——实测踩过：11 张图全是 [FIGURE:]，visual 档全绿。
_MARK_ANYWHERE_RE = re.compile(r"\[(?:IMAGE|IMAGE_ASSET|FIGURE|TABLE|FORMULA)\s*[:：][^\]]*\]")


def _check_figure_without_prompt(text: str) -> list[dict]:
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        s0 = raw.strip()
        # 标记必须独占一行。前后粘着正文的标记，渲染器与盘点器都按行首匹配、收不走它：
        # 图表静默丢失，而本闸此前同样只看行首，于是一路全绿。
        bare = re.sub(r"^[-*]\s+", "", s0)
        # 公式体里本来就有方括号（\\left[ … \\right]、\\mathbb{1}[…]），不能拿「第一个 ] 之后还有字」
        # 判粘连——回放历史认可稿时这条误伤了 64 处。整行以 [FORMULA 起、以 ] 收就是独占行。
        whole_formula = bare.startswith("[FORMULA") and bare.endswith("]")
        if not whole_formula and not s0.startswith(("|", ">", "`")):
            for mm in _MARK_ANYWHERE_RE.finditer(bare):
                if bare[:mm.start()].strip() or bare[mm.end():].strip():
                    out.append(_finding(
                        "marker_not_own_line", "ERROR", i,
                        f"标记 {mm.group(0)[:20]}… 没有独占一行（前后粘着正文）——"
                        "渲染与盘点都按整行识别标记，粘连的标记会被静默漏掉。把它单独放一行"))
                    break
        m = IMAGE_RE.match(bare)
        if m and m.group(1) == "FIGURE":
            out.append(_finding(
                "figure_without_prompt", "ERROR", i,
                f"「{m.group(2).strip()[:24]}」还是 [FIGURE:] 落位标记、没有生图提示词——"
                "第二阶段须改写为 [IMAGE: 附图|界面。提示词 | 图名]"
                "（范式见 assets/presets/生图范式.md），否则出图盘点为 0 张"))
    return out


# ---------- 红线 1：检索产出不进正文 ----------
# 方法论写明「背景技术直接叙述缺陷，不引专利号、不列参考文献」，此前没有任何一条判据守它。
_CITATION_RES = [
    (re.compile(r"(?<![A-Za-z])(?:CN|US|EP|WO|JP|KR|ZL)\s?\d{6,}(?:\.\d)?\s?[A-Z]?\d?(?![A-Za-z])"), "专利/公开号"),
    (re.compile(r"(?:公开号|公告号|申请号|专利号)\s*[:：为]?\s*[A-Z]{0,2}\d{6,}"), "专利/公开号"),
    (re.compile(r"^\s*(?:参考文献|References)\s*[:：]?\s*$"), "参考文献列表"),
    (re.compile(r"^\s*\[\d{1,2}\]\s+\S.{8,}(?:\[J\]|\[P\]|\[C\]|\[D\]|\d{4})"), "文献条目"),
]


def _check_prior_art_citation(text: str) -> list[dict]:
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        s0 = raw.strip()
        if s0.startswith("[FORMULA"):
            continue
        for rx, kind in _CITATION_RES:
            m = rx.search(_INLINE_MATH_STRIP.sub("", s0))
            if m:
                out.append(_finding(
                    "prior_art_citation", "ERROR", i,
                    f"正文出现{kind}「{m.group(0).strip()[:24]}」——检索结果是内部底稿（config/检索结果/），"
                    "不进正文：背景技术直接叙述该类做法的缺陷，不点名专利、不列参考文献"))
                break
    return out


_INLINE_MATH_STRIP = re.compile(r"\$[^$]*\$")


# ---------- 悬空的「式中」 ----------
# 「式中……」是对上一个公式的符号交代。公式被删掉而「式中」留着，读者面对的是一段指向
# 不存在公式的说明；而符号健全性闸看见「式中」句里有定义，反而认为符号都交代过了。
def _check_dangling_legend(text: str) -> list[dict]:
    out = []
    lines = text.splitlines()
    for i, raw in enumerate(lines, 1):
        if not raw.strip().startswith("式中"):
            continue
        # 一个公式后面跟两三段「式中……」「其中……」是认可稿的常见写法（分两段交代符号），
        # 往回跳过这些续段，落脚点必须是公式。回放时第一版误伤过 13 处。
        prev = ""
        for back in range(i - 2, -1, -1):
            t = lines[back].strip()
            if not t or t.startswith(("式中", "其中")):
                continue
            prev = t
            break
        if not prev.startswith("[FORMULA"):
            out.append(_finding(
                "legend_without_formula", "ERROR", i,
                "「式中……」前面紧挨着的不是 [FORMULA:] 公式——公式被删了或挪走了，"
                "这段符号说明悬空。把公式补回来，或把这段改成不依赖公式的叙述"))
    return out


# ---------- 顺序、重复、重名 ----------
_CN_ORD = "一二三四五六七八九十"


def _check_order_and_duplicates(text: str, cfg: dict | None = None) -> list[dict]:
    out = []
    lines = text.splitlines()
    # ① 小节号物理顺序：6.2 不许排在 6.1 前面。贯通闸按支柱集合判「5↔6 同序」，看不见物理先后
    last: dict[int, tuple[int, int]] = {}
    for i, raw in enumerate(lines, 1):
        m = SECTION_RE.match(raw.strip())
        if m:
            ch, sub = int(m.group(1)), int(m.group(2))
            if ch in last and sub <= last[ch][0]:
                out.append(_finding(
                    "section_out_of_order", "ERROR", i,
                    f"小节 {ch}.{sub} 排在 {ch}.{last[ch][0]}（L{last[ch][1]}）之后——节号须递增，"
                    "整节挪动后记得连同顺序一起核"))
            last[ch] = (sub, i)
    # ② 条目序号递增；第 7 章「一是/二是」的锚须与 config 支柱顺序一致
    cur_ch = None
    seq_paren: dict[int, int] = {}
    seq_shi = 0
    pillar_ids = [p["id"] for p in ((cfg or {}).get("支柱") or [])]
    for i, raw in enumerate(lines, 1):
        s0 = raw.strip()
        m_ch, m_sec = CHAPTER_RE.match(s0), SECTION_RE.match(s0)
        if m_ch or m_sec:
            cur_ch = int((m_ch or m_sec).group(1))
            if m_ch:
                seq_paren[cur_ch] = 0
            continue
        if cur_ch in (3, 4) and not s0.startswith("#"):
            m = re.match(r"^[（(](\d{1,2})[)）]", s0)
            if m:
                n = int(m.group(1))
                if n != seq_paren.get(cur_ch, 0) + 1:
                    out.append(_finding(
                        "item_out_of_order", "ERROR", i,
                        f"第 {cur_ch} 章条目（{n}）的上一条是（{seq_paren.get(cur_ch, 0)}）——序号须从 1 起逐条递增"))
                seq_paren[cur_ch] = n
        if cur_ch == 7:
            m = re.match(r"^([%s])是" % _CN_ORD, s0)
            if m:
                n = _CN_ORD.index(m.group(1)) + 1
                if n != seq_shi + 1:
                    out.append(_finding(
                        "item_out_of_order", "ERROR", i,
                        f"第 7 章「{m.group(1)}是」的上一条是第 {seq_shi} 条——须按一是、二是、三是依次排"))
                seq_shi = n
                first = next((a.strip("[]").split("-")[0] for a in _ANCHOR_IN_LINE_RE.findall(s0)
                              if a.startswith("[P")), None)
                if first and pillar_ids and n <= len(pillar_ids) and first != pillar_ids[n - 1]:
                    out.append(_finding(
                        "item_pillar_order", "ERROR", i,
                        f"「{m.group(1)}是」挂的是 [{first}]，而第 {n} 个支柱是 {pillar_ids[n - 1]}——"
                        "效果条目须与支柱同序，缺陷→目的→方案→实施例→效果这条链的顺序不能在最后一环错开"))
    # ③ 整段重复（≥80 字一字不差）与图表重名
    seen_para: dict[str, int] = {}
    names: dict[str, tuple[str, int]] = {}
    for i, raw in enumerate(lines, 1):
        s0 = raw.strip()
        m_t = TABLE_RE.match(s0) if s0.startswith("[TABLE") else None
        m_i = IMAGE_RE.match(s0)
        if m_t or m_i:
            kind = "表" if m_t else "图"
            name = (m_t.group(1) if m_t else m_i.group(2).split("|")[-1]).strip()
            if name:
                if name in names:
                    out.append(_finding(
                        "visual_name_duplicate", "ERROR", i,
                        f"{kind}名「{name[:24]}」与 L{names[name][1]} 的{names[name][0]}重名——"
                        "图表名全稿唯一，重名多半是整块复制留下的"))
                names.setdefault(name, (kind, i))
                if (kind == "表" and name.endswith("图")) or (kind == "图" and name.endswith("表")):
                    out.append(_finding(
                        "visual_name_kind_mismatch", "ERROR", i,
                        f"这是一张{kind}，名字却以「{name[-1]}」结尾（{name[:24]}）——Word 里会出现"
                        f"「{kind}N …{name[-1]}」"))
            continue
        if not s0 or s0.startswith(("#", "|", "[", ">")):
            continue
        key = re.sub(r"\s", "", s0)
        if len(key) >= 80:
            if key in seen_para:
                out.append(_finding(
                    "paragraph_duplicate", "ERROR", i,
                    f"本段与 L{seen_para[key]} 一字不差（{len(key)} 字）——整块复制没改，"
                    "同一支柱的小点之间不许互相充数"))
            seen_para.setdefault(key, i)
    return out


# ---------- 数据引用占位残留 ----------
# 启用算例模型的项目，写作子代理只写 `{{键}}`，由 resolve_data_refs.py 把 草稿/源/ 解析成 草稿/。
# 成稿里还剩 `{{`，要么是解析没跑，要么是键没定义——两种情况数字都不存在，渲染出去就是一串花括号。
# 任一阶段都是硬伤，不分 text/visual/final。
DATA_REF_RE = re.compile(r"\{\{")


def _check_unresolved_data_ref(text: str) -> list[dict]:
    out: list[dict] = []
    for i, raw in enumerate(text.splitlines(), 1):
        if DATA_REF_RE.search(raw):
            frag = raw.strip()
            out.append(_finding(
                "unresolved_data_ref", "ERROR", i,
                f"残留数据引用占位（{frag[:40]}）——先跑 `resolve_data_refs.py --write` 把 草稿/源/ 解析到 草稿/；"
                "解析后仍残留说明键未定义，跑 `resolve_data_refs.py --check` 看缺哪个键"))
    return out


def _check_length(text: str) -> list[dict]:
    """篇幅告警（WARN，不计入退出码）：小点/节/章超预算、单小点公式过多、正文复述表格。

    只告警不阻断：写作阶段若硬拦，子代理最先砍掉的是「区别于」与符号定义。
    全文汉字与表数的硬上限在终审（verify_patent / acceptance_check）。"""
    import measure_scale as ms
    out = [_finding(f["code"], "WARN", 0, f["msg"]) for f in ms.ceiling_findings(text)
           if f["code"] not in ("doc_overlong", "table_overbudget")]
    hits = ms.table_restatements(text)
    if hits:
        n = sum(len(ms._CJK.findall(s)) for _, s in hits)
        out.append(_finding("prose_repeats_table", "WARN", hits[0][0],
                            f"{len(hits)} 句（约 {n} 字）过半数值与本节表格重复——数值留在表里，"
                            f"正文只写表无法表达的判断与结论；首句：{hits[0][1][:40]}"))
    return out


def check(text: str, stage: str = "text", cfg: dict | None = None) -> list[dict]:
    out: list[dict] = []
    out += _check_length(text)
    out += _check_structure_parsable(text)
    out += _check_banned(text)
    out += _check_colloquial(text)
    out += _check_feature_listing(text)
    out += _check_number_style(text)
    out += _check_ch5_blocks(text, cfg)
    out += _check_template_prefix(text)
    out += _check_chapter_level(text, cfg)
    out += _check_heading_levels(text)
    out += _check_raw_symbols(text)
    out += _check_formula_legend(text)
    out += _check_forbidden_figure_sources(text)
    out += _check_outline_leak(text, cfg)
    out += _check_prior_art_citation(text)
    out += _check_dangling_legend(text)
    out += _check_order_and_duplicates(text, cfg)
    out += _check_unresolved_data_ref(text)
    if stage == "text":
        out += _check_text_stage_images(text)
    elif stage == "visual":
        out += _check_visual_stage(text, cfg)
        out += _check_figure_without_prompt(text)
    else:                       # final：成稿全量，两阶段顺序判据不适用
        out += _check_visual_stage(text, cfg)
        out += _check_figure_without_prompt(text)
    return sorted(out, key=lambda f: (f["line"], f["code"]))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="写后闸")
    ap.add_argument("draft", nargs="*",
                    help="草稿路径；缺省 = 活动项目的全部章草稿（草稿/01_…07_）。"
                         "相对路径在当前目录找不到时，按活动项目根再找一次")
    ap.add_argument("--stage", choices=("text", "visual", "final"), default="text")
    a = ap.parse_args(argv)

    # 本闸按**项目**读黑名单与配置，而草稿路径是命令行给的——两者可以指向不同项目
    # 而毫无征兆。实测踩过：某次调用漏了 PATENT_PROJECT，闸回落到全局指针，
    # 拿另一个项目的黑名单判本项目的稿子，报出一堆本项目根本没有的串味词。
    # 把活动项目印在抬头，这类错配一眼可见。
    try:
        from _paths import project_name

        print(f"· 活动项目：{project_name()}")
    except Exception:
        pass

    cfg = None
    try:
        import load_config

        cfg = load_config.load_project_config()
    except Exception:
        pass

    # 缺省查活动项目全部章草稿。此前文档里教的是 `草稿/0*.md`：从 harness 根跑匹配不到
    # 任何文件，进项目目录跑又会把 00_大纲.md 卷进来——两种跑法都不对，所以给个不用路径的正门。
    drafts = list(a.draft)
    try:
        from _paths import DATA_ROOT
    except Exception:
        DATA_ROOT = None
    if not drafts and DATA_ROOT is not None:
        drafts = [str(x) for x in sorted((DATA_ROOT / "草稿").glob("0[1-9]_*.md"))]
        if not drafts:
            print(f"❌ 活动项目 {DATA_ROOT.name} 的 草稿/ 下没有章草稿（NN_*.md）")
            return 1

    total = 0
    checked = 0
    hinted = False
    for d in drafts:
        p = Path(d)
        if not p.exists() and DATA_ROOT is not None and (DATA_ROOT / d).exists():
            p = DATA_ROOT / d
        if not p.exists():
            print(f"❌ 找不到草稿: {p}")
            return 1
        # `草稿/0*.md` 这个顺手的通配会把 00_大纲.md 一并带进来。大纲是计划不是章节，
        # 拿章节判据去判它必然报出几十条假红，把真问题淹掉。跳过并说明。
        if p.name == "00_大纲.md":
            print(f"· 跳过 {p.name}（大纲是计划不是章节，不过写后闸）")
            continue
        checked += 1
        findings = check(p.read_text(encoding="utf-8"), stage=a.stage, cfg=cfg)
        if a.stage == "text" and any(x["code"] == "image_in_text_stage" for x in findings) \
                and "[IMAGE_ASSET:" in p.read_text(encoding="utf-8"):
            # 成稿用 text 档跑，会满屏「第一阶段禁止插图」，把人指向「去删图」这个错误修法
            print(f"\n· {p.name} 已含成图——这是成稿，请改用 --stage final（text 档只用于第一阶段纯正文）")
            findings = [x for x in findings if x["code"] != "image_in_text_stage"]
            hinted = True
        warns = [x for x in findings if x["level"] == "WARN"]
        findings = [x for x in findings if x["level"] != "WARN"]
        if findings:
            print(f"\n❌ {p.name}（{a.stage} 阶段，{len(findings)} 项）")
            for f in findings:
                print(f"  [{f['code']}] L{f['line']}: {f['msg']}")
            total += len(findings)
        else:
            print(f"✅ {p.name}（{a.stage} 阶段）通过")
        for f in warns:
            print(f"  ⚠️ [{f['code']}] L{f['line']}: {f['msg']}")
    if hinted and not total:
        print("❌ 成稿不能以 text 档的通过为准——重跑 --stage final")
        return 1
    if not checked:
        # 一份都没查就报成功，等于把正文改个名就能免检
        print("❌ 没有任何章草稿被检查——写后闸不能对空集放行")
        return 1
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
