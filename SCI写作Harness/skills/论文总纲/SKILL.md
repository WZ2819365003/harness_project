---
name: 论文总纲
description: SCI 英文论文写作的总入口与流程路由。当用户要「写 SCI 论文 / 投 IEEE Transactions / 把技术报告变成论文 / 做投稿包 / 处理审稿意见返修」，或者说「开始一篇新论文」「不确定下一步该做哪个阶段」「这个数字能不能写进正文」「为什么闸不让我过」时触发。给出九阶段端到端流程、两级交付（审阅稿 / 投稿包）的放行规则与五条红线，并按当前阶段路由到 立项→证据台账→文献检索与知识库→文献核验→研究准入→大纲与图表规划→图表生产→逐节撰写→拼装编译→终审与交付（及支路 返修回复）。
---

# 论文总纲（流程路由 + 红线）

把一个**已完成的研究项目**（代码、数据、结果表、中文技术报告）变成一篇可投 IEEE Transactions 类
SCI 期刊的英文论文，并承接返修。本 harness 把「怎么做到」做成机器可强制的阶段、闸与证据台账。

> **⓪ Skill 优先（铁律）**：接到任何论文相关任务，**动手前先对照 `skills/` 目录找有没有对应 skill**——
> 有就先通读该 SKILL.md 再干，没有才自由发挥。哪怕任务看着简单（「改一句实验结论」「换个数字」），
> 也要先查。判断口径：任务名或交付物能对上任何 skill 的 description，就必须先读它。

## 产出形态

LaTeX（IEEEtran）单篇论文 + 图表 + 参考文献 + 投稿必交件。编译用 **tectonic**。
**不做**：Word 出件、自动文献检索（W10-B 起有手动运行的 `search_literature.py`，由驱动模型写检索式、筛选、记笔记；runner 不自动联网）、重跑训练、中文期刊、自动定理证明。

## 两级交付 = 两个独立状态

「可供审阅」与「允许投稿」是两个状态，由 `--target review|submission` 区分。
**退出码由 `lib/core/protocol.exit_code()` 唯一实现**，runner 与钩子都调它，谁都不许自己解释：

| 情况 | review | submission |
|---|---:|---:|
| 执行失败 / 输出不合法 / 必需输入缺失（`execution_status=error`） | 2 | 2 |
| 完整性错误（悬空引用等，`block`） | 2 | 2 |
| **研究缺口**未闭合（`pending` 证据、缺泛化验证、基线不足，`gap`） | **1** | **2** |
| 仅普通提示（`warn`） | 1 | 1 |
| 全部满足 | 0 | 0 |

`publication_eligible` = 无 block、无 gap、无 error，按**当前依赖闭包**汇总：
一个闸通过不等于全稿合格；未执行、失效或待核的必要检查**不能**被其他通过记录覆盖。
它的含义是「满足已配置的投稿要求」，**不是录用保证**。

**两个独立状态**（切片 2 起，`台账/stages.json` v2）：每个阶段有 `review` 与 `submission`
两个槽，`run X --target T` 只写 `X[T]`；硬上游必须在**同一个槽** PASS，否则
`upstream_not_passed`（review 的 PASS 不算 submission 的 PASS；切片 1 的
`upstream_target_mismatch` 已废止，submission 探针也不再把 review 的 PASS 冲掉、不用复位）。
`harness_run.py status` 两列并排显示，另列按必要闭包算的 `publication_eligible[槽]`。

闭包怎么汇总（runner 实现）：每个槽跑完都写 `summary{target, block, gap, warn, eligible,
gap_ids, warn_rules}`（`eligible` = 那次结论本身无 error/block/gap）。跑 X 时，同槽闭包里
任何上游 `summary.gap > 0` → X 记 gap `upstream_gap:<上游>`；同槽闭包里有上游是 `--force`
跑出来的（或 X 本次就是 `--force`）→ gap `forced_upstream:<阶段>`（**--force 只能诊断，结论
不可发表**）。资格 = X 与必要闭包里每个阶段同槽都「PASS、未失效、未强制、summary.eligible」——
**review 下带缺口也能 PASS，PASS ≠ eligible**。

指纹 = 闭包产物 + 本阶段 `rule_inputs`（阶段表、闸引用的契约/schema、`{profile}` 期刊画像）
+ 直接上游同槽结论摘要：共享文件一变两槽都 STALE，纯槽内结论变化只在本槽往下传。
旧项目的 v1 `stages.json` 读到就硬报错，跑 `lib/scripts/migrate_stages.py` 迁移。

带缺口出审阅稿是正常结局（首页水印 NOT FOR SUBMISSION + `输出/证据缺口清单.<槽>.md`，
S2.5 起每次 `run` 后由 runner 按 `台账/gaps.<槽>.json` 重写；手跑 `build_gap_report.py --target <槽>`）。
**出不了投稿包不是失败，是诚实。**

## 九阶段（`assets/contracts/阶段表.json` 是单一真源）

| # | 阶段 | 干什么 | 闸 | 主责 |
|---|---|---|---|---|
| S0 | 立项 | 定目标期刊/类型/阶段、候选主张、输入登记 | `check_scoping` | fable 定、opus 建 |
| S1 | 证据导入与核验 | 建证据台账、方法事实表、实验登记、生成 `\EV` 宏 | `check_ledger`（三层）、`check_experiment_protocol` | opus |
| S1_5 | 文献检索与知识库 | 检索式 → 跨源检索 → 筛选 → 纳入的建知识库笔记（来源、许可、≤ 15 词可引句）；refs.bib 每条都要有笔记（W10-B） | `check_kb`（闸前 `build_kb_index`） | 驱动模型检索、opus 建工具 |
| S2 | 文献与定位 | 参考文献身份核验 + 定位论断支持性（可引知识库可引句 `support_from_kb`） | `check_bib` | opus |
| **S2.5** | **研究准入** | 主张站不站得住，在**一字正文未写**之前判 | `check_research_readiness` | **fable 裁决** |
| S3 | 大纲、断言与图表规划 | 段落级大纲 + 断言表（审定后冻结）+ 图规格（**至少 8 张图、目标 10 张**，W8-A） | `check_outline`、`check_figure_spec`（含图数下限 `figure_count_below_min` gap / `figure_count_below_target` warn） | fable 审、opus 起草 |
| S4 | 分析图表 | 按规格写图脚本出图 | `check_figure_style` | **Codex 画**，opus 接线 |
| S5 | 逐节撰写 | 按任务卡逐节写 | `check_numbers` 等 | opus 写、Codex 审、fable 裁 |
| S6 | 拼装与编译 | 编译、页数、版面、匿名、元数据 | `check_compile` 等 | opus |
| S7 | 终审与交付 | 终审 + 七步发布顺序 | `acceptance_check` | fable 验收 |
| S8 | 返修 | 逐条回应 + 按 DAG 回流 | `check_response` | opus 写、Codex 审 |

**两条不可倒的顺序**：① 先台账后正文（S1 → S5）；② 先图规格后画图、先分析图后写实验节（S3 → S4 → S5 的 Experiments）。方法节不必等图。

**S2.5 为什么在这里**：主张只有在证据核验完、文献定位做完之后才知道站不站得住。
此时发现「核心证据是隔离条目」「基线不公平」「与最接近工作无实质区别」，改的是**主张表**，不是几千词正文。

> **现状（切片 2 · 2A 之后）**：`阶段表.json` v2 里 S2/S4/S6 已启用（S7/S8 仍 `enabled:false`）；
> 它们的闸脚本（`check_bib`、`check_figure_style`、`review_figures`、`check_compile` 等）由 2B–2E 交付，
> 未交付前 runner 报 `gate_missing`（不跳过）。闸条目可以是 argv 数组（如 `["review_figures.py","--check"]`），
> PASS 后置构建器写在阶段表的 `post_pass_builders` 里。

## 五条红线

1. **事实防火墙**：正文里每一个**结果类数字**只能以证据键宏出现——`\EV{键}` / `\EV[视图]{键}` / `\EVd{键}`。
   规范值只存一份，`allowed_views` 受控，**先算后舍**，不许自定义乘数。手敲结果数字 → `block naked_number`。
   其余数字各有归属：实验参数配置 → `config/method_facts.json`；文献背景统计 → 带 `\cite` 且在
   `bib/verification.json` 登记；作者元数据 → `config/authorship.json`；数学常数与式号 → 允许列表。
   **不属任何一类的裸数字一律 2 并定位。**

2. **授权源唯一**：段落能用哪些证据键，只看 `outline/assertions.lock.json`（fable 审定后冻结）。
   `.tex` 里只带 `% @P <paragraph_id>` 与 `% @A <assertion_id>` 两种注释；
   任何 `% @keys …` / `% allowed …` 之类的注释**一律忽略并记 warn**——**注释扩大不了授权范围**。

3. **派生不洗上游**：派生值状态 = min(自身计算核验, 上游各条状态)，传播序 `quarantined > pending > verified`。
   算得再对，上游 `pending` 就还是 `pending`。`quarantined` 条目**不生成宏**（引用即编译错）；
   `pending` 可引，但 `submission` 目标下阻断。
   **`ratio → percent` 是显示转换；两个比例之差是派生量（`percentage_point`），有独立表达式。**

4. **写入责任分离**：`check_*.py` **只读**，只返回 `gate_result`；产物只由 `build_*.py`、`figure_kit.save()`
   与 runner 落盘。检查器写产物会自触发指纹失效。
   改产物 → 所属阶段及其**下游依赖闭包** STALE 并阻断（不是祖先）；
   唯一不参与指纹的是 `阶段表.json.rebuildable_indexes` 白名单（目前只有 `build/claim_locations.json`）。

5. **不自填人工核验**：正文代理不得自填「人工已核验」、不得改证据台账、不得新增断言、不得扩大授权、
   不得绕闸。核验记录 `{who, when, scope, material_sha256, note}` 由**人**或**独立复核**产生。
   「平台返回过此分数」只算 `source`，不算 `computation`；`generalization` 只能由**未参与选型**的评估给出。
   **文献确认不在此列**（用户 2026-09-23 决定：idea 与实验由作者本人完成时，agent 起草初稿与文献确认均可）：
   `bib/confirmations/<key>.txt` 人或 agent 均可写，「姓名」如实写实际确认人，agent 起草的记 `verified_by.by_agent: true`
   ——记录不是闸，计入 AI 使用披露；详见「文献核验」。

## 目录地图

| 我要… | 看这里 |
|---|---|
| 阶段 DAG（单一真源） | `assets/contracts/阶段表.json` |
| 退出码真值表 | `assets/contracts/闸协议.md` + 设计稿 §1.1（两目标分表） |
| 任务卡模板（逐节撰写的冷启动包） | `assets/contracts/任务卡模板.md` |
| JSON schema（Draft 2020-12） | `assets/schemas/*.schema.json` |
| 期刊画像 | `assets/journals/<期刊>/<article_type>/<stage>.json` |
| 路径与协议（唯一实现） | `lib/core/paths.py`、`lib/core/protocol.py` |
| 引擎脚本 | `lib/scripts/` |
| 回归测试与夹具 | `lib/tests/`、`lib/tests/fixtures/{synthetic,real_t1,dag}/` |
| 设计稿（v4 实施基线） | `docs/superpowers/specs/2026-09-22-SCI写作Harness-design.md` |
| MVP 实施计划 + 用例映射表 | `docs/superpowers/plans/` |
| 活动项目 | `projects/YYYYMMDD_<名>/`（指针 `.current_project`，环境变量 `SCI_PROJECT` 优先） |

**长流程先钉死项目**：`export SCI_PROJECT=projects/<项目名>`。
`.current_project` 是全框架共享的单一可变指针，另一个会话切项目会当场把它改掉。

## 一轮命令（MVP 范围；`enabled:false` 的阶段暂时跑不了）

```bash
# 新建与切换
uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/harness_start.py \
    --new 城市负荷预测 --journal TII --article-type regular_paper --stage initial
export SCI_PROJECT=projects/20260922_城市负荷预测

# 看状态
uv run … python lib/scripts/harness_run.py status

# S0 立项
uv run … python lib/scripts/check_scoping.py --target review

# S1 证据台账（先 build 后 check，再生成宏）
uv run … python lib/scripts/build_ledger.py
uv run … python lib/scripts/check_ledger.py --target review
uv run … python lib/scripts/build_evidence_tex.py

# S2.5 研究准入（两个目标都跑一遍，看清缺口代价）
uv run … python lib/scripts/check_research_readiness.py --target review
uv run … python lib/scripts/check_research_readiness.py --target submission

# S3 大纲与断言（审定后冻结；授权源 = lock）
uv run … python lib/scripts/build_assertions.py
uv run … python lib/scripts/check_outline.py --target review
uv run … python lib/scripts/build_assertions.py --freeze
uv run … python lib/scripts/check_figure_spec.py --target review   # 图规格：< 8 张记缺口，< 10 张提示

# S5 逐节撰写
uv run … python lib/scripts/build_writing_tasks.py
uv run … python lib/scripts/check_numbers.py --target review

# 按阶段跑（runner 取最坏闸码，写指纹与状态）
uv run … python lib/scripts/harness_run.py run S1 --target review
uv run … python lib/scripts/harness_run.py run S3 --target review --force --reason "…"
```

所有 `check_*` / `build_*` 都吃 `--target review|submission`（缺省 review）与 `--json`。
人类可读输出每行 `文件:行: [rule] severity message`，末行
`RESULT target=… status=… eligible=… block=N gap=N warn=N`。

## 回归测试

```bash
uv run --python 3.12 --with-requirements requirements.txt python -m pytest lib/tests -q
```

测试不依赖网络、不依赖 `.current_project`（用 `SCI_PROJECT` 指向 tmp 副本）；
夹具是回归基线，**测试只在 tmp 副本上做变异，原件只读**。
