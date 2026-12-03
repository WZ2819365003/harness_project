# 通用投标 Harness · 重构设计 v2（吸收 Codex 审查）

> v2 相对 v1 的变化：修正脚本盘点错误、把"强制点"从 doctor 挪到"受认可交付物的生成与发布"、约束改为原子模型、合规闸按约束类型分判据、明确路径 A 先止血；并把用户强调的三块（大纲显式响应 / 两遍生成图表位置 / 路由与 asset）写详。
> 保命点：git tag `harness-pre-refactor-20260827`。
> 触发重构的两处真实纰漏（同源）：①进度没照技术规范书（自编26周 vs 规范书8阶段）②规范书禁 AI 平台但方案加了 agent 未被拦。根因＝约束没在写作前提取、流水线没强制校验。

---

## 一、现状盘点（修正版）

### 1.1 脚本实况：**53 个文件**（50 Python + 2 JS + 1 Shell），按真实职责分组
| 阶段归属 | 脚本 | 校正说明（Codex 核实） |
|---|---|---|
| S0 输入归档/约束提取 | preprocess、preprocess_inputs、init_from_inputs、extract_requirements、build_compliance_matrix、parse_template、extract_template_format、extract_docx_text | **职责各异不可混**：extract_requirements 只读招标文件需求表；build_compliance_matrix 只生成"待核对"骨架；parse_template 解析框架结构；extract_template_format 抽格式；preprocess_inputs 只做归档分类 |
| S1 路由 | project_route | 仅"服务研究类/软件平台类"二分，缺混合 |
| S2 大纲/深化 | check_outline_coverage（结构闸）、check_refined_outline、build_writing_tasks | 覆盖闸只做子串命中、不查禁止项/进度/技术栈 |
| S3 撰写落盘/深度闸 | assemble_subsections（子节回填，**属S3不属装配**）、check_substance、check_effective_thickness、check_draft_scope、check_bid_maturity、**check_domain_scope（跨域真截硬闸·独立）**、**check_refined_draft_coverage（深化大纲→正文覆盖·独立）**、leak_words、check_heading_numbering | check_domain_scope / check_refined_draft_coverage **不能并进通用深度闸** |
| S3 配图/表格/公式 | gen_image、check_figure_coverage、check_visual_anchors、insert_screenshots、check_table_headers、formula.js、check_formula_sanity | 配图两通道（codex image2 / 真截） |
| S3 点对点 | build_point_to_point、insert_point_to_point | **默认必写**（非可选），除非招标不要求 |
| S4 渲染/装配 | generate_docx.js、**assemble_into_framework（章级DOCX灌整本）**、**assemble_tech_sections（区间锚点替换/追加）**、**fill_template（Markdown直填模板·另一条渲染路径）**、docx_to_md、docx_replace、check_assembly | 三条装配路径**语义不同、不可只换 mode 合一** |
| S5 验收/对标 | verify_bid、compare_with_reference、audit_materials | verify_bid 只循环 `CFG.章节` 的分章、**不核整本** |
| 基础/回流/钩子/其他 | load_config、_paths、harness_doctor、harness_start、snapshot_prompts、fetch_reference、retrieve_format_reference、slice_reference_to_md、hook_draft_scope、hook_font_check、hook_reference_ready、hook_skill_match、backup.sh | 钩子只覆盖 `草稿/*.md` 且"异常不阻断" |

### 1.2 阶段模型：区分「6 主阶段」与「横切/回流能力」
主阶段（业务顺序）：**标书理解 → 大纲生成 → 逐块撰写 → 拼装出件 → 终极审查 →（交付验收）**。
横切/回流能力（不占主阶段编号）：AI生图、原文精修、docx→md 回流、材料审计、领域要素建档、点对点应答（S3 内的必选子流程）。
> v1 把它们和主阶段混编成 1–9，造成"6 阶段"名不副实——v2 明确切开。

### 1.3 契约/资产
契约：`assets/contracts/块级要素契约.md`、`图像资产契约.md`。资产：`大纲范例/服务类/`、`examples/`（海南/国网/天津）、`领域知识/`、`领域注册表.md`、`presets/`、`标书素材/`。

---

## 二、根因（Codex 已用代码证据确认）
1. **流水线未强制**：`preprocess` 各步失败只告警不中断；钩子只管 `草稿/*.md` 且"异常不阻断"；Stop 的 `verify_bid` 接了 `|| true`；事故项目已实际自建旁路装配脚本绕过。→ "机制全在、事故照出"。
2. **约束提取只盯招标文件、漏技术规范书**：进度/禁止项/技术栈/业务应用表/交付物/安全合规均在规范书，而现有抽取器不读它。
3. **无"约束→大纲节点→正文证据"可审计挂接**：现有闸靠标题/关键词子串命中。
4. **路由二分不足**：半软半科无对应 route 与 asset。

---

## 二·五、落地进展（本轮已完成，北极星＝理顺不重造）
- **S0 止血**（commit d60ce43）：`extract_constraints` 双源提进度/禁止项/技术栈/硬指标 → `项目约束.json`；`check_compliance` 合规闸 + `--request` 需求撞禁止项；接进 `verify_bid`。
- **S1 路由**（cf3e19f）：`project_route` 加 `HYBRID_ROUTE` 半软半科 + `route_profile`；`大纲范例/半软半科/` doctrine。
- **S2 大纲显式响应**（cf3e19f）：业务应用表**并入既有** `extract_requirements`（表头认 功能项/功能子项/功能说明 + 读技术规范书）→ 同一份 `需求清单.md`，由**既有** `check_outline_coverage.module_names` + `verify_bid 必备功能清单` 接管；回收了一度重造的平行栈（`extract_app_table`/`check_app_functions` 等）。`check_outline_coverage` 仅留真新增的"进度节存在性" + 约束 JSON 损坏硬阻断。**这是"理顺=扩既有件"的范式正例。**
- **验收入口理顺**（a5a03c5、b785088）：`verify_bid` 从机器串 5 闸 → **13 闸**，把孤儿闸（`check_figure_coverage`/`check_domain_scope`/`check_heading_numbering`/`check_table_headers`/`check_visual_anchors`/`check_assembly`）按既有 subprocess 模式接进终审（过程期警告、`--final` 阻断，均带存在性守卫）。治"闸建了只在 skill 散文里口头调、验收漏跑"。
- **规矩固化**：根 `CLAUDE.md` 立"理顺不重造 + 遇问题先查老版 + 扩既有>并单一源>新建 + 动手前自检三问"。

**编排硬骨头进展（Codex 整体复审后·harness_run 严谨化）**：
- ✅ P1-3 分阶段指纹（9e9e908）：每阶段声明 depends，stale 只比 depends+products，改草稿不误伤 s0/s1/s2。
- ✅ P1-4a 派生聚合集合（7d40a31）：`aggregated_in_verify()` 扫 verify_bid.py 源码派生，手工集合不再漂移。
- ✅ P1-2 交付边界（22590a7）：`harness_run.py release`——上游全 PASS+未 force+整本已装配、重跑终审才发布，写不可冒充的 release/发布清单.json；交付只走 release（skill 已接）。
- ✅ P2-4 阶段归属修正：audit_materials→s5、fill_template→s4、insert_point_to_point→s3。
- ✅ P1-6/7/8 合规闸去写死+语料聚合+肯定谓词/单位共现；P1-5 子功能结构化直连；深化大纲综合三方+索引逻辑链样例。

**编排硬骨头·续（P2 修复）**：
- ✅ P2-1（77570b9）：route_profile 去假路径（写法样板/* 不存在）→ 全指向真实 asset；建 软件类/半软半科 _索引.md（补齐②索引两路由）；加 verify_profile_assets()+CLI（route_profile 有真消费+drift 自检）。澄清软件类不写深化大纲是设计。
- ✅ P2-2（564fe9d）：figure_plan 执行 min_tables/position + planned 双向核（声明了正文缺的单元也报）——补③图文并茂。

- ✅ P2-3（3ff1b7b）：孤儿自检扩到全组件（57 脚本，挂阶段/聚合/钩子/被import/被skill调用才归位），坐实"所有组件起作用"。
- ✅ P1-4b（0de8960）：verify_bid/check_assembly 缺 python-docx 改判基础设施 FAIL（exit3），不再 fail-open。
- ✅ ③成品图表密度数据库（f671fe4）：build_figure_baseline 从真成品抽按路由密度基准，密度闸对标回归。

**待办（剩余·工程债）**：P1-1 steps 全内容校验（产物契约已兜"缺产物=FAIL"，防造假产物的内容校验更深、暂缓）；弃用件 insert_point_to_point（故意兜底保留）、`_norm` 散落（判据不同不强并）——均非必清。

**已完成（本轮续）**：①机器编排入口 `harness_run.py`（3f060b8+e7d8101）——STAGE_MAP 单一真源 + 门禁清单（内容指纹 stale 门控）+ 产物契约（缺产物=step 未做→FAIL）+ 孤儿自检（test 守 orphan==[]）+ 缺闸=基础设施FAIL + force留痕；已接入 skill 投标总纲各阶段（run s0~s5）与终极审查（run s5 --final），把"闸靠散文口头调、可绕过"变成机器门控。④配图图谱前移（55acc4d）——扩既有 `配图图谱.json` 为两形兼容（bare list=生成登记表 / `{planned,images}`），新增 `figure_plan.py` 单一读写零件、下游 gen_image/check_effective_thickness 改走它；`check_figure_coverage` 消费 planned 段（每功能子项 min_figures/types 可闸，--strict 阻断）。planned 由 S2 深化时**按需作者声明**（非盲目每子功能自动塞图，守"不要卡得太死"），闸只强制已声明项。

---

## 三、目标（用户四点）
① 写出实质内容、图表位置合理；② 最大化继承现有件、别漏可合并；③ 按 harness 工程标准（_paths/load_config 三层配置/钩子/lib_tests 回归/反例测试/doctrine 沉淀）；④ 深解析招标文件＋技术规范书＋投标框架。

---

## 四、重构设计（吸收 Codex）

### 4.1 阶段主脊（唯一模型，产物即契约文件）
```
S0 输入归档与约束建档   inputs/(招标文件+技术规范书+框架) → config/项目约束.json + 提取覆盖报告
S1 路由与资产选择        项目约束 + 显式配置 → route profile（软件/科技服务/半软半科）→ 选 asset 集
S2 框架大纲 + 按路由深化  框架结构 × 约束响应 → config/大纲.md →（按 profile 可选）深化大纲.md + 配图图谱.json(planned)
S3 撰写                  pass1 文本+表格(料级) → pass2 配图(消费图谱) + 点对点(默认必写) → 草稿
S4 渲染与装配            草稿 → generate_docx(→临时目录) → 装配 → 交付候选
S5 交付验收与发布        交付候选 → 合规闸+深度闸+对标 → release/（唯一合格交付）
```

### 4.2 强制机制：放在「受认可交付物的生成与发布」，不靠 doctor（Codex 核心纠正）
**原则**：人仍能手工造 DOCX，但**该 DOCX 不能成为合格交付件**——这才是本环境里可实现的"技术上不可绕过"。
- **唯一编排入口** `harness run <s0|s2|...> / harness render / harness release`；每阶段写**带哈希的 gate manifest**（`{stage,input_hashes,output_hashes,gate_result,checker_version,unresolved_manual}`）。
- `harness render` 内部先跑 S0/S2/S3 闸；**裸 `generate_docx` 只能输出到临时目录**，不能进正式候选。
- `harness release` **重读最终 DOCX**，核对上游哈希、约束响应、图/表/标题/装配完整性，通过才复制进唯一 `release/`。
- 钩子作为辅助：**去掉 Stop 的 `|| true`**；Claude Code 在 `UserPromptSubmit` 查新需求 vs 禁止项冲突、在 `PreToolUse` 覆盖 Write/Edit **和 Bash** 对受保护目录（release/、输出候选）的直接写入给阻断；PostToolUse 只作发现、不作唯一强制。
- 交付审批/CI 只接受**带有效 gate manifest 的 release 产物**。

### 4.3 S0 约束建档：双源提取 + 原子模型 + 反例测试（对应目标④）
**约束原子模型**（一条一对象，类别多标签，禁止无原文 quote）：
```json
{ "id":"SPEC-5.1", "category":["schedule","deliverable"], "modality":"must",
  "subject":"项目实施","predicate":"完成阶段一","value":"主网侧储能优化配置模块开发",
  "time_range":["合同签订日","2026-06-30"],"scope":"项目全周期","severity":"contractual",
  "response_policy":"structured_match",
  "source":{"file":"技术规范书.docx","section":"时间进度要求/5.1","quote":"…","source_hash":"…"},
  "status":"confirmed" }
```
**类别**（可多标签）：功能/进度/禁止边界/技术栈/性能指标/评分/交付验收/安全合规/数据与接口/服务保障/资格证明/合同IP。
**抽取工程**：①OOXML 顺序解析、保段落与表格交错位置；②处理合并表头/跨页续表/文本框/页眉脚注；③规则抽数字/日期/比较符/否定词/表格层级；④LLM 只做候选分类+隐含约束识别+原子化、**必带 quote**；⑤**第二遍反向审计**：逐段找"未被任何约束引用的强制/禁止/时限句"；⑥低置信/源间冲突/作用域不明→人工确认，未清零 S0 不通过。
**反例测试（拿事故规范书标定）**：八阶段、AI/物联网/南网云边界、SpringCloud、达梦、管理信息大区III区、数据供给服务中心、外网禁拷、测试报告与软著/专利数量——**必须全被抽到**，否则 S0 抽取器不合格。

### 4.4 【详·目标①之大纲显式响应】S2 覆盖闸
- **大纲 = 框架结构 × 约束响应**：框架给章节骨架（评分项/采购内容），约束给"必须被响应的点"。深化大纲每节点 front-matter 显式挂 `响应:[约束id…]`。
- **覆盖闸判据**（升级 check_outline_coverage）：
  - 每条 `modality=must` 约束**至少一个节点声明响应**，否则阻断（进度/业务应用表功能项这种再也漏不掉）。
  - 每条 `modality=forbidden` 约束**没有任何节点/正文违反**（见 4.7 禁止行为判据）。
  - **"仅挂 ID 不算响应"**：S3 正文覆盖闸（复用 check_refined_draft_coverage）再核该节点正文是否真写了对应内容。
- **深化按 route profile**（不无条件要求 `深化大纲.md`，纠正 v1）：软件类→块型1施工图（平台功能模块料级）；科技服务类→worked 单元（方法→应用→数据图表结果→判断路径）；半软半科→按块类型分别用两者。

### 4.5 【详·目标①之实质内容 + 图表位置】S3 两遍生成
- **pass0（在 S2 出）配图图谱 `config/配图图谱.json(planned)`**：每个 worked 单元/功能子项**预声明**——需要几张图（类型：实况/非实况/流程/架构/示意）、几张表、及**在段落序列中的位置**（段→图→段→表，遵循"图表不连排、图前有引出句、图不在句中"）。图表数量/位置**在大纲阶段就定死、可闸**。
- **pass1 文本+表格**：按块级要素契约料级写正文，表格直接落 `[TABLE:]`，图只留 `[IMAGE: 类型。占位 | 名]`（类型+位置来自图谱）。
- **pass2 配图**：按图谱填提示词 → codex image2 生成 → 回填 `[IMAGE_ASSET:]`（禁 SVG/matplotlib，实况图商业化无 logo）。
- **图表位置闸**（归并 check_figure_coverage/check_visual_anchors/adjacent_visuals，都吃图谱）：
  - **密度分类**：实况图（界面/看板，不担解释职责）与非实况图（架构/示意/流程，解释技术方案）**分别计密度**——解释性配图/千字有下限。
  - **连排**：段→图→段→表，图表之间须有正文过渡（标题/公式/列表不算）。
  - **图号逐章重置** `图<章>-<序>`；表头一行率闸保留。

### 4.6 【详·目标②之路由与 asset】S1 三类路由 + asset 映射
- `project_route` 增第三类 **半软半科**（软件平台 + 科技服务混合，本标即此）。判据：既有软件平台强信号（平台/系统/模块/开发）**又有**研究/算法/仿真/规划强信号 → 半软半科。
- **route profile 决定四件事**：①深化策略（块型1 / worked 单元 / 混合）②asset 资源集 ③通用块写法来源 ④深度闸阈值（用同类认可稿标定，不跨类照搬）。
- **asset 目录（新建/补齐）**：
  ```
  assets/大纲范例/{服务类, 软件类, 半软半科}/       # 大纲深化范例
  assets/写法样板/{服务类, 软件类, 半软半科}/       # 块级写法样板（借写法不借内容）
  assets/examples/                                # 通用块(进度/质量/组织)样例，各类共用
  ```
- **半软半科的实质**：一个标里**三种写法并存、由"路由 profile × 块类型"双重决定**——软件功能块用块型1（平台功能模块，如本标详细方案的功能子项）、科技研究块用 worked 单元（如含算法/仿真的分析）、通用块（进度/质量/组织）用 `examples/` 样例＋规范书硬约束（进度照规范书排期）。这样内容才实质、不空心。

### 4.7 S5 合规闸：按约束类型分判据（Codex 纠正统一关键词匹配）
- `structured_match`（进度/数量/指标/日期/单位）：把正文表格解析成结构、逐字段比阶段数/起止/内容，不用关键词命中代替。
- `forbidden_behavior`（禁止项）：检测"接入/部署/调用/上传至 X"的**行为关系**，区分否定、引用原文（点对点摘招标原文**不计违规**）、整改说明；不只扫禁词，且**查正文+标题+图中文字/alt+config关键词+最终DOCX**。
- `required_presence`（技术栈/部署区/数据接口）：要求出现"采用/部署于/统一接入"的肯定关系，非仅出现名词。
- `manual_evidence`（可行性/创新性/资格材料）：给证据位置+人工签核，**不得自动 PASS**。
- 约束状态：`未映射/已映射未写/有响应待核/自动通过/人工通过/冲突/不适用`；**"待核对"不得放行**；语义模型只用于召回候选证据、不单独作否决。

---

## 五、迁移映射（修正版·逐文件登记，别漏别误合并）
> 登记表字段：当前入口 / 输入 / 输出 / 是否写盘 / 调用者 / 阶段 / 替代实现 / 回归测试 / 淘汰条件。下表为去向摘要，实施时补全字段。

| 现有件 | 去向（v2 修正） |
|---|---|
| extract_requirements + build_compliance_matrix | 并入 **S0**，扩为双源提取 + 原子约束（保留骨架生成为一个视图）|
| parse_template / extract_template_format / preprocess_inputs / init_from_inputs / extract_docx_text / preprocess | **S0 各自保留**（框架解析/格式/归档分类，职责不同不合并）|
| project_route | **S1** 增半软半科 |
| check_outline_coverage + check_refined_outline | **S2** 升级为"约束显式响应"覆盖闸 |
| **check_refined_draft_coverage** | **S3 独立正文覆盖闸**（不并）|
| build_writing_tasks + 逐块撰写 + 块级要素契约 | **S3**，喂深化大纲；两遍生成契约化 |
| assemble_subsections | **S3 写作回填**（非装配，纠正 v1）|
| gen_image + 图像资产契约 + check_figure_coverage + check_visual_anchors + insert_screenshots + check_table_headers | **S3 配图/表格**，图谱前移 S2 |
| formula.js + check_formula_sanity | **S3** 公式路径 |
| **check_domain_scope** | **S3 跨域真截硬闸**（独立，不并入深度闸）|
| check_substance/effective_thickness/draft_scope/bid_maturity/leak_words/heading_numbering | **S3/S5 深度闸**，去重解析但**保各判据** |
| build_point_to_point + insert_point_to_point | **S3 默认必写子流程** |
| generate_docx | **S4**，输出改临时目录 |
| assemble_into_framework / assemble_tech_sections | **S4 两个 CLI 保留**，共享 `docx_transfer` OOXML 工具库；**不合一** |
| fill_template | **S4 独立"MD直填模板"路径**，先做成品等价性测试再决定去留 |
| 事故项目 `assemble_technical_into_shell.py`(zyf) | 登记为**装配适配器**（zyf 模板模式），并入 S4 工具库 |
| docx_to_md + docx_replace + 原文精修 | **回流闭环**，接 S4/S5 |
| verify_bid + compare_with_reference + audit_materials | **S5**，verify 扩为**核整本+分章** |
| fetch/retrieve/slice_reference + 领域要素建档 + 领域注册表 | **S0/S1 输入侧**，参考策略前置 |
| load_config/_paths/harness_start/snapshot_prompts | **基础层** |
| harness_doctor | 降级为"预检辅助"；**强制改由 harness run/render/release + gate manifest 承担** |
| hook_draft_scope/font_check/reference_ready/skill_match | 钩子**扩覆盖面**（Bash写盘、受保护目录），作辅助非唯一强制 |
| backup.sh | 保留，登记为运维脚本 |

**原则：一件不删，先登记去向；删除仅在"替代实现＋回归测试＋真实项目回放＋最终DOCX对账"全绿后。**

---

## 六、落地顺序（路径 A 止血 → 路径 B 分段）
1. **冻结** S1–S4，不动路由和装配。
2. 建**最小 `项目约束.json`**，首批只覆盖最高风险：进度、禁止项、技术栈/部署、硬指标。
3. 大纲生成前加 **S0 必检**：未确认约束不得开始大纲。
4. `generate_docx`/装配之后、发布之前加**最终合规闸**（直接扫最终 DOCX）。
5. 加**用户需求冲突检查**：收到"加 agent"等新需求，对照禁止项立即冲突提示。
6. **事故项目回放测试**：旧 26 周稿必须 fail、旧 agent 稿必须进冲突/阻断、修订八阶段稿应通过——作为止血达标判据。
7. 稳定后再依次改路由/深化/写作任务/装配器，**每次只替换一段主脊、保留旧路径做差异对比**。
8. 最后才移除旧入口，淘汰条件＝回归测试＋真实项目回放＋最终 DOCX 对账全绿。

---

## 七、最可能翻车（Codex 三条，实施时死守）
1. **别把"doctor 升级一下"当成"不可绕过"**——强制必须落在 release 层"合格交付件"上，否则机制全在、事故照出。
2. **别把 S0 抽取结果当完整真相**——抽不全则下游稳定给错误绿灯，比人工不确定更危险；靠"第二遍反向审计＋反例测试＋低置信转人工"兜底。
3. **别把不同装配路径硬揉成一个 mode 就删旧脚本**——标题编号/图片关系/模板保留/成品源稿分叉的回归风险高（仓库有"整本装配陈旧、丢图静默"前科）；先逐模式成品对账。
