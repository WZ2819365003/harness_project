# SCI 写作 Harness · 设计稿

> 日期 2026-09-22 ｜ 设计/验收/统筹 fable 5.1 ｜ 审查与建议 Codex ｜ 执行 opus5
> 状态：**v4 · 已定为实施基线**（五轮 Codex 审查，第 5 轮总评「可进入实施」；裁决见 `docs/codex审查/`）。下一步：`docs/superpowers/plans/` 实施计划，按 §十四 MVP 切片交 opus 执行
> 家族规矩：参照 `../通用专利Harness`、`../数据挖掘harness`、`../通用模块/{写作模块,公式模块}`（阶段表单一真源、闸协议退出码真值表、`skills/<中文>/SKILL.md`、`projects/YYYYMMDD_名`、`.current_project` + 环境变量覆盖）。只复用纯函数、`Finding` 协议与任务编排思想；**不继承**未标定的 `technical_report` 阈值、有已知可读性缺陷的图原语、以及家族复核脚本里的向后兼容放行逻辑。

---

## 一、目标、交付级别与放行规则

**目标只有一个：把一个已完成的研究项目（代码、数据、结果表、中文技术报告）变成一篇可投 IEEE Transactions 类 SCI 期刊的英文论文，并能承接返修。**

### 1.1 两级交付 = 两个独立状态

「可供审阅」与「允许投稿」是两个独立状态，由 `--target review|submission` 区分。每个闸与 runner 输出统一结果结构（schema `gate_result`）：

```json
{"target": "review|submission", "execution_status": "ok|error",
 "publication_eligible": true, "findings": [Finding], "gaps": [Gap]}
```

**退出码由 `lib/core/protocol.exit_code(result, target)` 唯一实现**，runner 与钩子都调它，不各自解释：

| 情况 | `execution_status` | review | submission |
|---|---|---:|---:|
| 检查执行失败、输出不合法、必需输入缺失 | `error` | 2 | 2 |
| 输入可读，但存在悬空引用等**完整性错误** | `ok` | 2 | 2 |
| **研究缺口**尚未闭合（已登记的 `pending` 证据、缺泛化验证、基线不足） | `ok` | 1 | 2 |
| 仅普通提示 | `ok` | 1 | 1 |
| 全部满足 | `ok` | 0 | 0 |

复核 verdict 接入同一映射：`needs_fix` → 阻断（不是提示）；`insufficient_evidence{reason=missing_inputs}` → `error` 2；`insufficient_evidence{reason=insufficient_research_evidence}` → 研究缺口；`call_failed` → 始终阻断。

`publication_eligible` 按**当前依赖闭包**汇总：一个闸通过不等于全稿合格；未执行、失效或待核的必要检查不能被其他通过记录覆盖。它的含义是「满足已配置的投稿要求」，不是录用保证。

| 级别 | 放行 | 内容 |
|---|---|---|
| **审阅稿** | S0–S7 以 `review` 跑通 | `输出/审阅稿/paper_REVIEW_ONLY.pdf`（首页水印 NOT FOR SUBMISSION）+ 源码 + 图表 + `输出/证据缺口清单.md`（由 runner 落盘的 `台账/gaps.json` 生成，**不是放行真源**）+ 验收报告（标题如实写「审阅稿｜未满足投稿条件」） |
| **投稿包** | `build_submission.py` 在 staging 重新计算资格（§3.6 发布顺序） | `输出/submission/<stage>/`：白名单文件集，受限环境重编译通过，原子发布 |
| **返修包** | `check_response` 过 + 回流阶段重过 | `revision/R<n>/`（§4.2） |

每个缺口 `Gap {gap_id, blocked_claims[], closing_condition, owner, status}`；允许删除或收缩主张来闭合，但必须重新准入。投稿时只检查投稿实际引用的依赖闭包内的 `pending`。

**不做**（v1 明确不做）：Word 出件；自动文献检索（用户给候选，Harness 只做核验与定位）；重跑训练（保留 `evidence/predictions/` 接口以便从归档预测复算指标）；中文期刊；自动定理证明（理论主张由判断项 + 作者确认）。

## 二、三方分工（用户定）

> **构建期与运行期分工不同（用户 2026-09-24 澄清）**：下表「三方分工」只适用于**建造 harness 本身**（fable 设计验收、Codex 审查建议、opus 执行）。**harness 运行（写一篇论文）时**：只有**画图**交给 Codex（`draw_figures`）；其余一切——起草、证据登记、前置/节级/终审/图复核等所有判断——交给**驱动 harness 的模型**完成，harness 不指定基础模型。运行期复核的做法：`review_judgment`/`review_figures` 导出证据包与提示词到 `台账/reviews/pending/`，由驱动模型在**不带写作上下文的新会话（子代理）**里按 schema 作答，再 `--ingest` 回收；记录写 `reviewer.kind = "agent"`，不记录也不要求特定模型。


| 角色 | 模型 | 做什么 | 不做什么 |
|---|---|---|---|
| 设计 / 验收 / 统筹 | **fable 5.1** | 写规格、阶段表、契约、schema、任务卡、验收判据；审定断言表与主张表；研究准入裁决；裁决 Codex 意见；验收报告 | 不亲自写正文、不亲自画图 |
| 审查 / 建议 / 画图 | **Codex**（`codex exec`） | ① 设计期多轮审查；② 准入前置复核、节级复核、冻结终审（§5.3）；③ **画图**：按 `figure_spec.json` 写出图脚本（matplotlib / TikZ），产出期刊风格图并自报清单；④ 图的冷启动复核 | 不写正文；不改证据台账（只读副本）；不用 image_gen 产出任何论文图 |
| 执行 | **opus5** | 实现 `lib/`、按任务卡逐节写正文、跑闸、编译、修 Codex 报的问题 | 不自拟契约、不绕闸、不手敲数字、不自填「人工已核验」、不扩大断言授权 |

**Codex 画图为什么是「写脚本」而不是「生图」**：论文图要可复现、数据可溯源、文字精确、字号可控。脚本满足四条，生成式位图一条不满足。这是本 Harness 的证据控制要求，不是「IEEE 不接受位图」——真实照片、时频图按图型允许栅格（§七）。

### 2.1 Codex 调用机制（`lib/review_core/codex_call.py`，唯一入口）

```bash
env CODEX_HOME=~/.codex codex exec --skip-git-repo-check \
  -s <read-only|workspace-write> -C <工作目录> \
  -m gpt-6-astra -c 'model_reasoning_effort="high"' \
  --json --output-schema <schema.json> -o <结果.json> \
  [-i 图1.png -i 图2.png] -- "<PROMPT>" < /dev/null
```

- PROMPT 显式作参数（`--` 之后）；**stdin 必须关**（实测不关会挂到超时）；图片用 `-i` 真实附加，路径出现在提示词里不算「看过图」。`resume` 子命令同样需要 `--skip-git-repo-check`（实测）。
- 三类调用：**审查**（`read-only`，`-C` 项目根）、**画图**（`workspace-write`，`-C figures/work/`，`evidence/` 为只读副本，跑完哈希核对证据未被改）、**设计对话**（`read-only`，`resume <session id>`）。复核**一律新会话**。
- 结果 schema `review_result`：`verdict ∈ {pass, needs_fix, insufficient_evidence}`，`insufficient_evidence.reason ∈ {missing_inputs, insufficient_research_evidence}`；`call_failed` 由调用器生成（rc≠0、超时、schema 不合、负返回码），与学术否决严格分开；`recommended_action`（图复核用 `redraw`）；`items[]{item_id, verdict, issues[]}`；`evidence_seen[]` 必须覆盖 `review_packet_manifest`。本地语义校验：`pass` 且 `issues` 非空 → 从严记 `needs_fix`。
- `call_failed` 最多重试 2 次；`needs_fix` 只能在修改相关输入后复核；缓存只复用输入与判据版本均相同的有效 `pass`；预算按 token 与次数记账，耗尽保留待核状态，不自动放行。
- 台账 `台账/codex_calls.jsonl`：调用类型、输入指纹、session id、模型、耗时、退出码、结果文件、token。超时清理子进程。
- `.codex/hooks.json` 与 `.claude/settings.json` 同构，钩子只提前报警，放行依据是 runner 与交付前复校。

## 三、核心概念

### 3.1 主张表

`config/claims.json` **只含声明内容**，S2.5 后冻结（内容哈希）；落点索引由 runner 调 `build_claim_index.py` 写到 `build/claim_locations.json`；所有 `check_*` 只读。每条：

```text
claim_id, claim_type: method|empirical_finding|theory|resource
statement, closest_work[] (bib 键 + 原文定位), substantive_difference
supporting_evidence[]            证据键（§3.2）
allowed_carriers[]               由 claim_type 派生：method→表/图/算法；theory→推导/证明；empirical_finding→表/图；resource→资源说明
required_verification_scopes[]   由主张适用范围派生：只陈述已观察样本 → {source, computation}；
                                 陈述真实预测场景/未见数据的性能 → 另需 {generalization}
scope_and_limitations[]
```

**贡献贯通闸按「论证功能覆盖」判，不绑章节名**：每条主张须同时有 ① 主张句（Introduction 贡献条目与 Conclusion 回收）、② 支撑证据（载体 ∈ `allowed_carriers`，且证据的核验范围 ⊇ `required_verification_scopes`）、③ 边界说明（Discussion / Limitations / Conclusion 任一）。允许多主张共享证据、一主张跨多节。`[C1]` 锚存在只算机械覆盖，「证据是否支持这句话」是判断项。回顾性发现的表述必须收缩到已观察样本。2–4 条是建议不阻断。结论不得引入未验证的新主张。

### 3.2 证据台账（事实防火墙）

正文里每一个**结果类数字**只能以证据键宏出现：

```tex
\EV[decimal_3]{city.final.score_ratio}          % 0.956
\EV[percent_1]{city.final.score_ratio}          % 95.6\%   （可选参数直接是视图名；实施期修订）
\EVd{city.monthly.improvement}                  % 数值 + 单位；方向词另生成
```

宏定义由 `build_evidence_tex.py` 生成到 `paper/evidence.tex`。**规范值只存一份**，`allowed_views[]` 受控（单位/精度/排版），先算后舍，不允许自定义乘数；未声明视图、非法类型转换、未知键 → 2。`ratio→percent` 是显示转换；两个比例之差是**派生量**（`percentage_point`），有独立依赖表达式。方向：`raw_delta = current − baseline`，指标带 `better: higher|lower`，`improvement = raw_delta × direction`；「改善/恶化」词由 `better` 与比较关系生成，宏只输出数值。

`evidence/ledger.json` 每条：

```text
key, kind: numeric|derivation|algorithm|resource
status: verified|pending|quarantined, quarantine_reason
source: {path, sha256, selector(行键/列名), original_repr}
experiment_id, baseline_id, dataset_id, split_id, metric_id          (numeric)
raw_value, unit, value_kind: value|ratio|percent|percentage_point|count, allowed_views[], precision
aggregation, derived_from[], expression
verification_records[]: {who, when, scope, material_sha256, note}
```

**核验范围与晋级条件（按 kind）**：

| kind | 可有的 scope | `verified` 最低条件 |
|---|---|---|
| numeric | source / computation / generalization | source + computation；「平台返回过此分数」只算 source；`generalization` 只能由未参与选型的评估记录给出 |
| derivation | derivation_checked | `preflight` 判断项 `pass` + 作者确认记录 |
| algorithm | implementation_located | 实现路径 + sha256 + 与 `method_facts` 一致 |
| resource | resource_located | 稳定位置 + 指纹 + 许可说明 |

**派生不洗上游**：派生值状态 = min(自身计算核验, 上游各条状态)；上游 `pending` 则派生仍 `pending`。`quarantined` 不得被 `\EV` 引用；`pending` 可引，`submission` 目标下阻断。禁止用占位数值或空计算记录把非数值证据伪装成数值证据（schema 按 kind 条件必填）。

三层核验（`check_ledger.py`）：来源层（稳定行键与列、内容哈希）→ 计算层（单位换算、差值、相对提升、加权汇总、指标聚合顺序重算）→ 表达层（宏键存在、视图合法、精度规则、方向词与 `better` 一致、百分比/百分点分型）。**精度规则分三档，不混用**：来源值按 `original_repr` 与来源精度逐字符核对；派生值按十进制规则（`decimal`，按上游精度定位数）或声明的计算误差界比较，**不用显示精度**——实际结果 `0.10004` 与错误台账值 `0.10049` 都显示为 `0.100`，仍判计算不一致；显示舍入只在表达层最后校验。不用全局相对容差。

**断言授权源** `outline/assertions.json`（S3 由 fable 审定后冻结哈希）：

```text
paragraph_id
assertions[]: {assertion_id, claim_id, metric_id, experiment_id, baseline_id,
               evidence_keys[], relation: value|difference|comparison|trend}
```

有结果数字的断言相关标识不得为空或通配；不同对照/指标拆成不同断言；纯衔接段可无断言但不免数字检查。`.tex` 只带 `paragraph_id / assertion_id` 注释；`check_numbers.py` 从授权源解析允许范围，拒绝不存在、错配或擅自扩大的声明。同值换键若键未授权即拦；两个键都授权的语义错配交独立复核（承认机械边界）。

**合法数字分型**（不塞进结果台账）：实验参数与配置 → `config/method_facts.json`；文献背景统计 → 带 `\cite` 且在 `bib/verification.json.claims_supported` 登记；作者元数据（基金号等）→ `config/authorship.json`；数学常数与式号 → 允许列表（上下文规则：`10^{-3}` 在 `learning rate` 附近算参数，须来自事实表）。不属任何一类的裸数字 → 2 并定位。

**实验登记** `config/experiments.json`：每项实验/评估 `forecast_origin`、`information_set[{source, available_at}]`、`purpose: selection|evaluation`、`evaluation_pool_id`、对照版本。`check_experiment_protocol.py`：`available_at ≤ forecast_origin`；任一 `evaluation_pool_id` 曾用于 `selection` 的评估不得标 `independent_test`（换实验 ID 也追得到）。

**方法事实表 + 符号表**：`method_facts.json`（步骤、超参、数据划分、损失与优化目标、实现路径、公式假设与适用条件）、`symbols.json`（符号、含义、单位、首现节）。理论主张走判断项 J8（S2.5 `preflight` + S7 `final`）+ `check_formula_numeric.py`（sympy/数值抽样，可表达处）；**不承诺自动证明**。

### 3.3 文献防火墙

`paper/refs.bib`（投稿用）与 `bib/verification.json`（核验记录）分离。身份核验：

| 类型 | 核验路径 |
|---|---|
| 有 DOI | 按注册机构选渠道（Crossref / DataCite / …），**核对题名、作者、出版物、年份**，不只看 DOI 可解析 |
| 会议论文 | 会议名、年份、页码/文章号、出版社或会议官网记录 |
| 标准（IEC/IEEE/GB） | 发布机构、标准号、版本/年份、题名、官方目录地址 |
| 报告 / 手册 / 预印本 | 机构、报告号或版本、日期、稳定链接；无公开链接则保存合法取得材料的指纹 |
| 确认记录 | `{person, time, material_sha256, note, by_agent}`；确认人可以是人或 agent（用户 2026-09-23 决定：idea 与实验由作者本人完成时，agent 起草初稿与文献确认均可），`by_agent` 如实记录来源，计入 AI 使用披露；不设门禁 |

**未解决的身份冲突保持 `unverified`，阻断投稿包**；真实不同出版版本用 `related_versions[]` 显式关联。**引用支持性**：`positioning.md` 与正文每条「[x] 做了 A、缺 B」论断须在 `claims_supported[]` 登记原文定位（页/节/句）。Crossref 未命中 ≠ 不存在，转人工路径。离线时未核验条目走 §1.1 同一映射（review 1 / submission 2），不由脚本自行解释。

### 3.4 期刊画像

`assets/journals/<期刊>/<article_type>/<stage>.json`（stage ∈ `initial|revision|final`）：模板类与选项、列宽、页数上限与计数范围（附录是否计入）、摘要词数、Index Terms 数与格式、参考文献样式、**匿名规则**、图内嵌/单图上传要求、彩图（在线/印刷）、OA、超页费**分别记录**、ORCID/EDICS 等系统字段、必交件清单、AI 披露要求、`source_url`、`verified_on`、`calibrated`。先做 TII、TIM、TPD（按案例与官方指南）、TSG、TPWRS；未核定字段 `calibrated:false` → `submission` 阻断、`review` 提示。已知官方要点：TIM 初投稿图表内嵌不单交、要 ORCID 与两个 EDICS；在线彩图免费 ≠ 印刷彩色/OA/超页免费；生成正文属需披露的 AI 使用。

### 3.5 范文切片与复用来源

`extract_exemplars.py` 先识别部件（题名、稿号占位符、脚注、正文各节、附录、简介）再切片，保留**原文**与**审定切片**双版本；审定切片标注段落功能与「可学 / 不可继承的缺陷」（如 TII 的 8.14% vs 8.26 pp、抽取噪声、稿号占位符）。任务卡只内联审定切片作颗粒度与语气标尺。

`config/reuse_sources.json` 登记每个来源的**关系与允许复用范围**（内部技术报告：允许复用事实与结构、须在复用声明列出；范文：**永远不可复用**）。`check_near_duplicate.py`：与已登记来源重叠 → 1 + 判断项 J10「复用与引注」；与未登记来源或范文重叠 → 2。跨语言比较用固定语料版本，不用临时翻译。案例 zip 与切片均不入库。

### 3.6 投稿元数据、确认记录与发布顺序

`config/authorship.json`：作者顺序、姓名规范、单位映射、邮箱、ORCID、通讯作者、**作者本人确认**的会员级别、基金与项目号、简介与照片资产（按阶段决定是否输出）、复用声明、**AI 使用记录**（系统、涉及节、生成范围）、匿名模式。

从它按画像生成**三个预期视图**：署名稿、匿名稿、系统表单；`check_metadata_consistency.py` 各自对照，不要求匿名稿与作者表字段相等。

**发布顺序固定（两相检查）**：① `build_submission.py --stage` 在 `build/staging/<stage>/` 生成待发布内容；② `check_submission --phase pre_sign`：内容、依赖闭包（受限重编译）、必交件、元数据三视图、披露——**不查确认记录**；③ 最终 PDF 逐页目视，记录绑定 PDF sha256；④ 生成 `submission_manifest.json`（内容摘要，**排除**确认记录与运行日志）；⑤ 作者确认 `approval_record` 绑定该摘要与披露版本；⑥ `check_submission --phase release`：确认绑定有效 + staging 摘要与 manifest 一致；⑦ 原子发布到 `输出/submission/<stage>/`。任一步内容变化 → 回到 ①。模拟确认只允许在测试项目。

## 四、端到端流程

阶段表单一真源 `assets/contracts/阶段表.json`（runner 与钩子共同 import），显式 DAG。状态 `PENDING|PASS|FAIL|SKIPPED|STALE`；产物指纹 = sha256(depends + products)；**改动产物 → 所属阶段及其下游依赖闭包 STALE 并阻断**（不是祖先）。指纹排除范围是**显式的可重建索引白名单**（`阶段表.json.rebuildable_indexes`，初始只有 `build/claim_locations.json`）；`build/paper.pdf`、`build/deps.json`、`build/staging/**` 仍按所属阶段或发布摘要参与变更检测。状态转换由 `test_state_machine.py` 固定。

**写入责任**：`check_*` 只读、只返回 `gate_result`；产物由 `build_*`、`figure_kit.save()`、runner 落盘（`台账/gaps.json`、`build/claim_locations.json`、`台账/reviews/*`、`figure_manifest.json`）。

| # | 阶段 | 产物 | 闸 | 主责 |
|---|---|---|---|---|
| S0 | 立项 | `config/paper.json`（题目候选、目标期刊/类型/阶段、投稿模式）、`config/claims.json`（候选）、`config/authorship.json`、`config/reuse_sources.json`、`inputs/登记表.json` | `check_scoping`：画像存在；候选主张结构合法（不查外键）；输入登记每件有来源与用途 | fable 定、opus 建 |
| S1 | 证据导入与核验 | `evidence/ledger.json`、`evidence/data/*.csv`、`config/method_facts.json`、`config/symbols.json`、`config/experiments.json`、`tables/*.tex`、`paper/evidence.tex` | `check_ledger`（三层）、`check_experiment_protocol` | opus |
| S2 | 文献与定位 | `paper/refs.bib`、`bib/verification.json`、`config/positioning.md` | `check_bib`（身份 + 支持性） | opus（`verify_bib.py` 联网取材，`check_bib.py` 只读验收） |
| **S2.5** | **研究准入** | 冻结 `claims.json`（哈希）；runner 写 `台账/gaps.json`、`台账/reviews/preflight_*.json` | `review_judgment --phase preflight`（J1/J8/J3 未解决项）→ `check_research_readiness`：期刊范围；每条主张 ≥1 证据，载体合法且核验范围 ⊇ `required_verification_scopes`；对照公平（同数据、同信息集、同指标口径）；理论主张有 preflight 记录。缺口按 §1.1 分目标处理 | **fable 裁决** |
| S3 | 大纲、断言与图表规划 | `outline/outline.md`（段落级，带 `[C]`/`[E]` 锚）、`outline/assertions.json`（fable 审定后冻结）、`figures/figure_spec.json`（真源）+ 生成的 `figures/spec.md` | `check_outline`：三功能覆盖；IEEE 骨架；断言表合法；每条主张证据有允许载体承载；`figure_spec` 按图型条件必填 | fable 审、opus 起草 |
| S4 | 分析图表 | `figures/src/make_figures.py`、`figures/src/diagrams.tex`、`figures/out/*`、`figures/figure_manifest.json`（`figure_kit.save()` 写） | `check_figure_style`（产物级、按图层，只读比对 manifest）；`review_figures`（Codex 冷启动附图） | **Codex 画**，opus 接线 |
| S5 | 逐节撰写 | `paper/sections/*.tex`；runner 写 `build/claim_locations.json` | `check_numbers`、`check_refs`（源码层）、`check_english_style`（三级）、`check_near_duplicate`；`review_judgment --phase section` | opus 写，Codex 审，fable 裁 |
| S6 | 拼装与编译 | `paper/main.tex`、`build/paper.pdf`、`build/compile.log`、`build/deps.json` | `check_compile`、`check_limits`（按画像）、`check_assembly`、`check_layout`（版面层）、`check_anonymization`、`check_metadata_consistency` | opus |
| S7 | 终审与交付 | `台账/reviews/final_*.json`、`输出/验收报告.md`、`输出/审阅稿/`、`build/staging/`、`输出/submission/<stage>/` | 稿件冻结 → `review_judgment --phase final`（四组，覆盖表 §5.3）→ `acceptance_check` → §3.6 七步发布顺序（`build_submission` 重算资格 → `check_submission --phase pre_sign` → 目视 → manifest → 确认 → `--phase release` → 原子发布） | fable 验收 |
| S8 | 返修 | `revision/R<n>/…` | `check_response`；按 DAG 回流 S1–S7 | opus 写，Codex 审 |

**两条不可倒的顺序**：① 先台账后正文（S1 → S5）；② 先图规格后画图、先分析图后写实验节（S3 → S4 → S5 的 Experiments）；方法节不必等图。

### 4.1 研究准入闸为什么放在 S2.5

主张只有在证据核验完、文献定位做完之后才知道站不站得住。此时一字正文未写，发现「核心证据是隔离条目」「基线不公平」「与最接近工作无实质区别」，改的是主张表不是几千词正文。输出是结构化缺口：`review` 带缺口继续，`submission` 阻断。

### 4.2 返修子流程

`revision/R<n>/{decision/, comments.json, baseline_manifest.json, response.tex, clean.pdf, marked.pdf, change_manifest.json}`。每条意见：轮次、来源（编辑/AE/审稿人 n）、稳定 ID、原文、拆分后的子要求、决定 `changed|clarified|rebutted|needs_evidence`、回复、实际修改、证据键、稿件定位。允许 `rebutted`（不改但给理由）；`needs_evidence` 未解决 → 阻断返修包。`check_response`：覆盖率 100%；「已修改」定位在冻结修订稿中真实存在；页/节/图号指向同一版本；引述的修订文字确实出现；回复中的新数字过 `check_numbers`；图表替换必须进 `change_manifest`（latexdiff 不显示同名图内容变化）；clean / marked / response 三件一致。回复信体例沿用 TII 返修信的「Author response / Author action」组织。

## 五、质量闸体系

### 5.1 协议

逐字复制家族 `闸协议.md`：0 通过 / 1 提示 / 2 阻断或执行错误；未捕获异常归一为 2；只有 0 和 1 是有效读数；`test_gate_protocol.py` 断言每个 `check_*.py` 对坏输入返 2。两级目标分表见 §1.1，映射函数唯一。家族复核脚本以 1 表示失败，经 `lib/core/legacy_adapter.py` 映射为 2；超时、负返回码、未知码一律 2。

### 5.2 闸清单与分级

| 闸 | 阻断 | 提示 | 交语义复核 |
|---|---|---|---|
| 贡献贯通 | 主张缺主张句/证据/边界任一；证据键不存在或 quarantined；载体不在 `allowed_carriers`；核验范围不满足 `required_verification_scopes`（`submission`） | 主张 >4 条；核验范围不满足（`review`，记缺口） | 证据是否支持主张 |
| 数值 | 裸数字无归属；`\EV` 键不存在或视图未声明；断言 id 不在授权源；用键不在该断言 `evidence_keys`；`.tex` 注释与授权源不一致；键的指标/实验与断言不符；派生值与重算不符；百分比/百分点错型；方向词与 `better` 不一致 | 显示精度不统一 | 数字解释是否合理 |
| 公式 | 符号未定义或含义冲突；式号引用未定义 | 式后标点缺失 | 公式假设、闭式最优、梯度性质等（J8） |
| 文献 | 身份核验缺或冲突未解（`submission`）；键不存在/重复；定位论断无支持性登记 | 身份冲突未解（`review`） | 引用句是否忠实（J9） |
| 图表 | 见 §七 阻断列 | 灰度 ΔL* < 15 且无线型/标记/纹理/直接标签区分（内部经验阈值） | 图的结论句是否被图支持（J6） |
| 引用体例 | `\ref`/`\cite`/`\label` 未定义；正文引用作用域内 `Fig.`/`Figure`、`Table`/`TABLE` 混用（题注作用域另计）；式引用无括号 | 源码层图先现后引 | — |
| 版面 | 插入后有效字号 < 下限；匿名泄露 | **提前出现**（浮动体页 < 首次引用页；同页页顶浮动允许）；**距离过远**（浮动体页 > 引用页 + 1） | — |
| 英文文风 | 占位符；确认的单位错误（`KVA`、缺空格）；摘要含引用或超画像词数；缩略词在其展开域（摘要/正文各一）内未定义 | 句 >45 词；`novel` >2；hedging 密度；美英混拼；重复展开；第一人称；时态（建议） | `respectively` 配对；显著性无检验；因果超出实验；「最优/实时/鲁棒」无验证（J5） |
| 近似复用 | 与未登记来源或范文重叠超阈值 | 与已登记来源重叠 | 复用与引注是否注明（J10） |
| 编译 | undefined/multiply defined/缺图/overfull>阈值 | — | — |
| 元数据 | 三视图各自对照不一致；AI 披露缺；确认记录失效（`submission`） | — | — |

补充判据：百分比/百分点、有效数字、连字符与负号、变量斜体与单位正体、公式作为句子成分的标点、表题在上图题在下、表号罗马数字、摘要与正文术语一致。规则例外走 `config/style_exceptions.json`（每条带理由）。

### 5.3 独立复核（Codex）三级安排与终审覆盖表

判断项 **十项**（`assets/contracts/审查判断项.json`，各有 `item_id`、`required_inputs[]`、适用阶段、判据版本）：

| item_id | 判断项 | 终审主责组 |
|---|---|---|
| J1 | 方法可复现 | ① 方法与理论 |
| J8 | 公式与理论主张 | ① |
| J2 | 结论被数据支撑（含定性结论、适用范围、机制解释） | ② 结果与解释 |
| J7 | 统计口径正确 | ② |
| J5 | 无过度主张 | ② |
| J3 | 与相关工作差别实质 | ③ 定位与引用 |
| J9 | 引用忠实 | ③ |
| J10 | 复用与引注（输入含 `reuse_sources.json` + 重叠报告） | ③ |
| J4 | 符号与术语一致 | ④ 全稿一致性 |
| J6 | 图文一致 | ④ |

| 阶段 | 范围 | 调用 |
|---|---|---|
| S2.5 `preflight` | J1/J8/J3 中未解决的高风险项（输入：方法事实、推导、实验协议、证据） | 只审未解决项 |
| S5 `section` | 本写作单元适用项 | 每单元一次，返回多个 `item_id` 结论 |
| S7 `final` | 全稿十项 | 稿件冻结后四组各一次新会话；控制器校验 `required_item_ids ⊆ 有效记录覆盖的 item_ids`；其他组发现的问题同样阻断，不被主责组 `pass` 抵消 |

控制器先按 `required_inputs` 生成 `review_packet_manifest`（相关节全文带 `文件:行`、台账条目、方法事实、实验协议、表图与图题、主张表、引用原文、契约与画像、判据版本），验完整性再算指纹；缺材料 → `insufficient_evidence{missing_inputs}`。包过大显式拆分并记录覆盖，禁止截断后判通过。任一输入或判据版本变动 → 记录失效。不继承家族脚本的三条兼容逻辑（同摘要既有失败跳过、旧记录缺摘要放行、新增判据未核仍有效）。

## 六、逐节撰写：任务卡与三审

主代理（opus 会话）不亲自写，只编排：拆节 → 备料 → 派子代理 → 收审 → 落盘。任务卡冷启动、自包含（`assets/contracts/任务卡模板.md`）：主张表、**授权源里本段的断言**（键+值+单位+方向）、图表规格与结论句、符号表切片、大纲切片、`论文体契约.md` 全文、画像、审定范文切片、输出格式（只回传 `.tex` 片段并带 `paragraph_id/assertion_id` 注释；不落盘、不改台账、不新增断言；只用 `\EV` 引数）。

三审顺序不能反：**要素审**（对契约核有无：主张锚、`\EV` 引用、图表引用、缩略词定义）→ **写法审**（对范文判够不够格）→ **Codex 节级复核**。

论文体契约硬规矩：① Introduction 末段 = 贡献条目 + 结构句（三篇范文一致）；② 每个实验小节首句是结论句，后接现象/对照/机制/边界；③ 摘要与正文各自是缩略词展开域；④ 方法节现在时、已执行过程过去时（建议级）；⑤ 每图每表先引后现（版面层核）。

## 七、图表生产（Codex 画图）

**真源 `figures/figure_spec.json`**（schema 按图型条件必填，允许 `not_applicable`），`spec.md` 由它生成供人读。字段：文件名 / 图型（line/bar/heatmap/scatter/multi-panel/schematic/photo/spectrogram）/ 要回答的问题与允许结论 / 数据键、字段、单位、来源 / 对照版本、数据划分、信息条件 / 筛选、聚合、排序、归一化 / 误差条含义与重复单位 / 单双栏与允许缩放范围 / 系列名称、顺序、术语、符号 / 强调对象 / 子图划分 / `style_overrides`（规范化覆盖接口，每项带理由）。示意图另给节点、边、分支条件、输入输出、边界。

**风格契约**（`图表风格契约.md`，三层：图型 / 图层 / 视觉编码）：

| 项 | 数据图 | 示意图 | 照片 / 时频图 |
|---|---|---|---|
| 尺寸 | 单栏 3.5 in / 双栏 7.16 in，高度由内容定 | 同左 | 同左 |
| 字体/字号 | 与正文同族（画像定，IEEEtran 为 Times）；**插入后有效字号** 8 pt，下限 7 pt | 同左 | 标注同左 |
| 图层 | 文字、坐标轴、线性标注**矢量**；数据层（热力图、密集散点）允许栅格 | 全矢量 | 栅格 ≥ 300 dpi；时频图按数据图核色标、单位、归一化、比较范围 |
| 线宽/轴 | 0.75–1.0 pt；四边框、刻度朝内、网格关为**主题默认**，允许有依据的图级覆盖 | 细线箭头、圆角矩形 | — |
| 色 | 灰度可分色板 + 线型/标记/纹理/直接标签双编码；热力图按顺序型/发散型/周期型分别检查 | 主色 + 强调色 + 灰阶 | 原样 |
| 内容 | 无图内标题与图号；`(a)(b)(c)` 全套统一；量及量纲明确（可为 `dimensionless` 或不适用）；每个需辨识系列有图例或直接标签；无内部代号与日期流水 | 节点文字逐字来自规格 | 真实设备与量程 |

灰度处置：同色阶且无其他区分编码 → 整改或人工说明；有足够区分编码 → 通过；阈值不证明可读，仍按实际尺寸灰度预览。`effective_font_size = 源字号 × 插入宽 / 源宽`，`bbox_inches="tight"` 会改尺寸，以产物实测为准。

**机械闸 `check_figure_style.py`**（只读）：`pdfinfo` 页框；`pdffonts` 嵌入与替代；文本几何得字号；`pdfimages -list` 按图层判栅格；系列可辨识性；对数轴合法；误差带口径；点数/排序/缺失与规格一致；与 `figure_manifest.json`（`figure_kit.save()` 写：数据、脚本、契约版本、环境、输出哈希）比对。**版面闸 `check_layout.py`**（S6）复测插入后有效字号与线宽。

**流程**：Codex 读规格 + 只读证据副本 → 写/改脚本（风格只走 `sci_style.apply(profile, overrides)`，禁止直改 rcParams） → 出图 → 自报清单 → 机械闸 → 第二个 Codex 冷启动附图复核（统一 `verdict`，`recommended_action=redraw`）→ 重画预算 4 次 → 装入论文后 `check_layout` → 最终 PDF 实际刊载尺寸目视。

**参考资料（只引用、不复制）**：Chen Liu, *figures4papers*, https://github.com/ChenLiu-1996/figures4papers （CC BY-NC 4.0）。借鉴其语义配色、柱图黑边+纹理、y 轴动态收紧、专用图例面板、每轴 ≤4 条线、png+pdf 双输出等设计原则；不采用其大画幅字号/线宽、去上右轴、超宽画布与调色板色值。逐条裁决见 `docs/参考/figures4papers_借鉴说明.md`。

## 八、目录结构与路径单一真源

```
SCI写作Harness/
  README.md  VERSION  package.json  .current_project  .gitignore  requirements.txt  requirements.lock.md
  .claude/settings.json   .codex/hooks.json
  skills/        论文总纲 / 立项 / 证据台账 / 文献核验 / 研究准入 / 大纲与图表规划 /
                 图表生产 / 逐节撰写 / 拼装编译 / 终审与交付 / 返修回复
  lib/
    core/        paths.py  state.py(DAG/指纹/STALE)  protocol.py(Finding/gate_result/exit_code)  store.py  legacy_adapter.py
    tex_kit/     一次解析：数字、\EV、cite/ref/label、节与段落、paragraph_id/assertion_id、浮动体、题注/正文作用域；bib 解析；Crossref/DataCite 客户端
    pdf_kit/     页框、字体、文本几何、栅格对象、浮动体页位、元数据、灰度预览（compile/limits/layout/anonymization 共用）
    review_core/ codex_call.py  packet.py(manifest/指纹)  verdict.py(schema 校验/语义校验/重试/缓存)
    figure_kit/  sci_style.py  charts.py  save()（写 manifest）
    scripts/     harness_start.py  harness_run.py
                 check_scoping.py  build_ledger.py  check_ledger.py  check_experiment_protocol.py
                 build_evidence_tex.py  verify_bib.py  check_bib.py  review_judgment.py  check_research_readiness.py
                 check_outline.py  build_assertions.py  build_figure_spec_md.py  check_figure_style.py  review_figures.py
                 build_writing_tasks.py  build_claim_index.py  check_numbers.py  check_refs.py
                 check_english_style.py  check_formula_numeric.py  check_near_duplicate.py
                 compile_paper.py  check_compile.py  check_limits.py  check_assembly.py  check_layout.py
                 check_anonymization.py  check_metadata_consistency.py
                 acceptance_check.py  build_submission.py  check_submission.py
                 parse_reviews.py  build_response.py  check_response.py  extract_exemplars.py
    tests/       每闸一正一反 + 防绕过（§十）+ test_gate_protocol + test_state_machine + 固定响应解析测试 + 端到端冒烟
  assets/
    contracts/   阶段表.json  闸协议.md  论文体契约.md  图表风格契约.md  任务卡模板.md
                 英文文风规则.json  阈值基准.json  审查判断项.json
    schemas/     $defs 共用（来源、文件摘要、定位、Finding、确认记录）；gate_result / ledger / claims / experiments /
                 method_facts / symbols / assertions / bib_verification / figure_spec / figure_manifest / review_result /
                 review_packet_manifest / approval_record / authorship / submission_manifest / revision_comments / gaps
    journals/    <期刊>/<article_type>/<stage>.json
    exemplars/   <期刊>/raw/  <期刊>/curated/（不入库）
    templates/   IEEEtran main.tex 骨架、evidence.tex 宏、response.tex、cover_letter.md、latexdiff.pl
    methodology.md
  docs/          superpowers/{specs,plans}/  codex审查/  验收_v*.md
  projects/YYYYMMDD_名/
    inputs/  config/  evidence/{data,predictions,ledger.json}  bib/  outline/{outline.md,assertions.json}
    figures/{figure_spec.json,spec.md,src,work,out,figure_manifest.json}
    paper/{main.tex,sections,refs.bib,evidence.tex}  tables/  build/{staging,claim_locations.json,deps.json}
    台账/{gaps.json,reviews,codex_calls.jsonl}  输出/{审阅稿,submission,证据缺口清单.md,验收报告.md}  revision/R<n>/
  案例/          三个 zip（不入库）
  logs/
```

路径单一真源 `lib/core/paths.py`；脚本不得自拼路径。

## 九、验证项目：地市负荷预测

`projects/20260922_城市负荷预测/`，素材来自 `../../南网AI智能大赛`。

- **inputs**：`初赛技术报告_v2/0{1..7}_*.md`（事实底稿，非文风样板；登记进 `reuse_sources.json`）、`data/feature_ablation.csv`（只登记 T1 的 19 行）、`06_附录.md` 累计阶梯、`scores_final.csv`、`harness/lib/scoring.py`、`07_参考文献.md`（21 条，需身份核验）、`make_figures_v2.py` 及其 CSV。
- **实验登记**：每项平台评估的 `forecast_origin`、各信息源 `available_at`（区分竞赛允许的同期观测气象与真实预测时点可得）、`purpose`、`evaluation_pool_id`。反复用于调参的平台成绩不得改标 `independent_test`。
- **证据隔离**：`T1-02`、`T1-20` 先 `quarantined`；核心结论只挂 `verified`。地市月度 18.724 → 19.116 的差值 0.392 是评分差（`value_kind: value`），不是百分点。
- **候选主张**：C1 面向非对称评分的对数比目标与风险敏感后处理（method）；C2 春节语义对齐基线与分行业参考形状迁移（method）；C3 验证—测试一致性与机制化负结果（**empirical_finding，回顾性**）。C1/C2 的性能表述只陈述已观察的竞赛评估样本（`required_verification_scopes = {source, computation}`）；任何「真实预测场景」措辞需 `generalization` 记录，当前无 → 缺口。
- **理论主张**：「对数空间损失梯度有界」「c* = μ − 3σ²/2」进 `preflight`；不成立的不写；明确代理损失与官方评分的区别。
- **两种验收分开**：① 真实项目验收——确认存在缺口时能出审阅稿，且**确实出不了投稿包**；② 投稿流程验收——合成测试项目（明确标记的合成证据 + 测试环境内的模拟确认）验证通过与拒绝分支。
- **走到真实投稿包最少要补**（研究团队流水线外完成后导入）：① 定最终主张范围（`T1-02` 关键对照不可恢复则删对应量化断言）；② 一组公平比较（相关且有竞争力的基线、同划分、同信息集、同指标、明确选型过程）；③ 未参与选型的评估；④ 可核验实验产物（归档预测、评分实现、原始评估记录）；⑤ 闭合理论表述；⑥ 当前阶段画像、作者确认、披露、包验收。
- **目标期刊**：TII 画像（`regular_paper / initial`）。
- **测试资产**：TII 8.14% vs 8.26 pp → 派生计算反例；TIM 稿号占位符 → 占位符闸反例；TPD 附录 → 部件识别用例。

验证判据：`--target review` 下 S0–S7 跑通至审阅稿；`台账/gaps.json` 非空且内容正确；`--target submission` 在 S2.5 返 2；所有闸正反用例过；Codex 四类调用（设计对话、preflight、节级、图复核）各至少一次成功落台账；判断项十项在 `final` 均有有效记录。

## 十、验收判据（fable 验，实现前先定；实施计划须把 §1.1 退出码表、§3.2 晋级与传播规则、§5.3 必需输入与覆盖表转成测试预期）

基本用例：
1. `harness_start.py --new` 后 `status` 全 PENDING；`SCI_PROJECT` 优先于 `.current_project`；坏指针硬报错。
2a. 候选证据键**不存在** → `check_scoping` 0；S2.5 两目标均 2（完整性错误）。
2b. 证据键存在且为**已登记 `pending`** → S2.5 `review` 1 并由 runner 写 `gaps.json`；`submission` 2。
3. 裸数字 → `check_numbers` 2 定位到文件:行；用了本断言未授权的键 → 2；`.tex` 注释里的断言 id 不在授权源 → 2；键的 `metric_id` 与断言不符 → 2。
4. `percent` 与 `percentage_point` 互换 → 2；`better: lower` 的指标把负差值写成「恶化」→ 2；未声明视图 → 2。
5. `refs.bib` 加无核验记录条目 → `check_bib` 2；身份冲突未解 → review 1 / submission 2；定位论断无 `claims_supported` → 2。
6. 图改 4.0 in 或插入后有效字号 6 pt → 2；热力图数据层栅格 → 0；数据图文字栅格 → 2；照片 → 0。
7. 源码层图先现后引 → 1；版面层提前出现（跨页）→ 1；同页页顶浮动 → 0；距离过远 → 1；`\ref` 未定义 → 2；题注 `TABLE I` 与正文 `Table I` 共存 → 0。
8. 删一条 bib 造成 undefined citation → `check_compile` 2。
9. 改 `sections/*.tex` → S5–S7 STALE，S0–S4 不变；改 `ledger.json` → S1 及下游全 STALE；重生成 `build/claim_locations.json` 不触发 STALE。
10. `CODEX_BIN=/bin/false` → `call_failed`，rc≠0，不写 pass；重试 2 次后停。
11. 埋「结论与表数相反」→ `review_judgment` 判 `needs_fix` 并定位；改正后 `pass`；缺 `required_inputs` 任一 → `insufficient_evidence{missing_inputs}` → 2。
12. `acceptance_check` 标题在判断项未复核时写「机械项通过｜判断项待核（N 项）」；`review` 目标下写「审阅稿｜未满足投稿条件」。

防绕过用例：
13. 空输入 / 零个 `.tex` → 2，不假绿。
14. 复核记录存在但稿件改一个字符 → 失效；改台账而正文未改 → 失效；判据版本升级 → 全部失效。
15. 投稿包读取白名单外文件（staging、锁定缓存、工具链运行白名单之外）→ 受限环境重编译失败 → 2；读取获准缓存内的字体 → 0。
16. 返修换了同名图但正文没改 → `change_manifest` 缺该图 → 2。
17. 匿名模式下 PDF 元数据含作者名 → 2；署名稿视图与作者表不一致 → 2；匿名稿缺作者名 → 0。
18. 冻结的 `claims.json` 改一字 → S2.5 及下游 STALE；`approval_record` 绑定的 manifest 变了 → 确认失效 → `submission` 2。
19. 与范文重叠超阈值 → 2；与已登记内部报告重叠 → 1 + J10。
20. 端到端：验证项目至审阅稿；合成测试项目至投稿包；`pytest lib/tests -q` 全绿；解析器用固定响应测试，判断项用独立挑战集评估，不以「重试到通过」计成功。
21. **只改 `.tex` 注释扩大允许键集合 → 2**（授权源未变）。
22. **派生值计算正确但上游 `pending` → 派生仍 `pending`**，`submission` 2。
23. 终审四组中某组记录缺失/失效 → `required_item_ids` 未覆盖 → 阻断，不被其他组 `pass` 抵消。
24. 主张措辞涉及未见数据性能而无 `generalization` 记录 → review 缺口 / submission 2；收缩措辞后 → 0。
25. 冻结的 `assertions.json` 改一字 → S3 及下游 STALE。

## 十一、环境与依赖

- LaTeX：本机无 TeX。**装 tectonic**（`brew install tectonic`），锁定版本与 bundle（`requirements.lock.md`）；首次编译联网拉包；投稿包在**受限环境**重编译：`sandbox-exec` 配置分两类白名单——**稿件依赖**（只读：`build/staging/<stage>/` + 锁定的 tectonic 缓存副本）与**工具运行依赖**（只读：tectonic 二进制、其动态库、系统运行文件，清单固定在 `assets/contracts/toolchain_allowlist.json`）；**唯一可写**目录是独立临时输出目录；禁网（`--only-cached`）；越界读取即失败；实际依赖写 `build/deps.json` 与两类白名单核对。`latexdiff.pl` 随 `assets/templates/`（需本机 Perl）。
- Python 3.12（`uv run --with-requirements requirements.txt`）：pandas、matplotlib、numpy、pypdf、pdfplumber、requests、bibtexparser、pylatexenc、sympy、jsonschema。
- poppler（`pdfinfo`/`pdffonts`/`pdfimages`/`pdftotext`，已有）。
- Codex CLI 0.155.1（`gpt-6-astra`；审查类 `model_reasoning_effort=high`）。
- 离线策略见 §3.3，与 §1.1 同一套目标分表。

## 十二、风险与取舍

| 风险 | 对策 |
|---|---|
| 文风闸误报 | 三级分级；阈值按三篇案例实测标定并标 `calibrated`；`style_exceptions.json` 每条带理由 |
| 数值闸把参数当结果 | 分型事实表 + 上下文规则 + 断言授权 |
| 同值换键 | 授权源拦未授权键；剩余语义交独立复核（承认边界） |
| 授权被 `.tex` 注释扩大 | 授权源唯一，注释只带 id |
| 派生值洗白上游 | 状态传播规则（min） |
| 检查器写产物导致自触发失效 | 写入责任表（§四）；只有显式白名单内的可重建索引不参与指纹 |
| Codex 调用量 | 三级安排；缓存有效 pass；预算记账 |
| 同模型盲点（Codex 画图又审图） | 冷启动只减偏置；机械闸 + 最终 PDF 人眼目视为放行依据 |
| 中文素材翻译失真 | 台账带中英口径；`symbols.json`/`glossary.json` 单一真源；术语一致是判断项 |
| 验证项目缺基线 | 准入闸列缺口，止于审阅稿；投稿流程用合成项目验 |
| 伦理与披露 | AI 使用记录 + 披露段 + 绑定 manifest 的作者确认；匿名稿三视图对照 |

## 十三、审查结论

五轮 Codex 审查记录与逐条裁决在 `docs/codex审查/`；第 5 轮 12 项全部落实、阻断项 0，总评「可进入实施」。设计审查通过不替代实现验收：实现以 §十 与 §十四 为准。

## 十四、实施切片（MVP，3–5 天，Codex 第 3 轮 B6 建议）

**范围**：小证据集导入 → 数值宏生成 → 段落断言绑定检查 → 两目标放行判定。不做完整出件、图表、文献联网、Codex 调用、签署发布（后续切片）。

| 类型 | 最小内容 |
|---|---|
| 共用代码 | `lib/core/{protocol.py, paths.py, state.py(最小)}`；`tex_kit` 的 `\EV` 与 `paragraph_id/assertion_id` 解析 |
| 脚本 | `harness_start.py`、`harness_run.py`（最小 DAG）、最小 `check_scoping.py`、`build_ledger.py`、`check_ledger.py`、`build_evidence_tex.py`、`build_assertions.py`、`build_writing_tasks.py`、`check_numbers.py`、最小 `check_research_readiness.py`（只验证据条件与目标映射，其余准入条件标待核） |
| 契约 | `闸协议.md` + §1.1 目标真值表；最小 `阶段表.json`（S0/S1/S2.5/S3/S5）；任务卡断言绑定规则；证据晋级与派生状态传播规则 |
| schema | `$defs`；`gate_result`、`ledger`、`claims`、`method_facts`、`assertions`、`gaps` |

**素材**：`04_实施成果.md` 地市月度 18.724 → 19.116 与差值 0.392（`value`，非百分点）；`feature_ablation.csv` 的 `T1-02`、`T1-20` 作隔离反例；真实报告值按可得材料保持 `pending`/`quarantined`（差值算对不晋级原始成绩）；另建**明确标记的合成夹具**：`baseline/current` 两列 + 一个可复算的**低值优**指标（MAPE），覆盖负差值改善方向、`ratio→percent` 显示、百分点派生、混合上游状态；一段合法结果 `.tex` 片段 + 对应 `assertions.json` + 标识映射，供定点变异（裸数字 / 未授权键 / 扩大注释）；画像存在但候选主张证据键不存在的立项夹具；冻结基线（`claims.json`、`assertions.json` 原始摘要）夹具。不混入真实台账。

**验收边界**（避免第 5 天跑不起来）：
- 用例 2a 入口 `check_scoping.py`（已纳入清单）。
- 用例 3/21/13：先验合法片段通过，再逐项变异；空输入另建独立负例，「零个 `.tex` 返 2」不算正向通过。
- 用例 4：用合成 MAPE 夹具，不用真实素材。
- 用例 9：只验最小 DAG 已纳入节点（S0/S1/S2.5/S3/S5）的传播；完整 S6/S7 传播用不执行阶段任务的完整 DAG 单元夹具验算法。
- 用例 18/25：用冻结基线夹具，不引入签字。
- 用例 22：固定传播序 `quarantined > pending > verified`，含混合上游反例。
- 用例 20 切片冒烟：正向分支只断言证据/数值/绑定通过；MVP 项目整体仍 `publication_eligible=false`，未实现的必要检查保持待核。

**验收**：§十 的 2a、2b、3、4、9（相关子项）、13、18（主张冻结子项）、21、22、25，以及 20 的切片冒烟。D1 产出「用例—入口—输入—预期结果」映射表，测试文件与实现同步完成，D5 只跑与修。

**节奏**：D1 契约、schema、夹具、映射表、最小 DAG 与完整 DAG 边界；D2 台账、派生计算、状态传播、宏生成；D3 断言生成与冻结、任务卡、`check_numbers`；D4 runner、目标映射、状态持久化与失效传播；D5 正反用例与切片冒烟。
