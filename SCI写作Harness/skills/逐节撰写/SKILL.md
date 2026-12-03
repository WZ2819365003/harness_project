---
name: 逐节撰写
description: 大纲→断言表→任务卡→子代理写节→数值闸的一整条 S3/S5 流程（含 S3 图表规划：至少 8 张图、目标 10 张，figure_count_below_min / figure_count_below_target）。当用户要「把大纲变成断言表」「论文要几张图 / 图不够 8 张」「冻结断言表 / 授权源」「生成写作任务卡」「派子代理写实验节 / 引言」「check_numbers 报错了怎么办」「正文里这个数字能不能直接写」「公式里的 2、1/2 算不算裸数字」「超参 / 窗口长度怎么写进正文」「\MF 是什么」「naked_number / key_not_authorized / unknown_paragraph / assertion_mismatch / direction_word_mismatch / unknown_fact_key / method_facts_tex_stale / non_forecast_in_claim_paragraph 是什么意思」「竞赛结果（非预测记录）怎么写进正文」「主张落点索引 claim_locations.json」「文风闸 / check_style / 摘要太长 / 限定语太多 / 英式拼写 / 贡献条目写成免责 / 引用太少太旧 / 相关工作逐条罗列」「abstract_too_long / hedge_density_high / spelling_mixed / contribution_not_claim / refs_too_few / refs_recent_share_low / related_work_listy 是什么意思」「投稿范例写作画像 exemplar_profile / build_exemplar_profile」时触发。给出断言绑定规则、任务卡三件料、三审顺序、必跑命令、每条 rule 的退出码与修法。
---

# 逐节撰写（S3 大纲与断言 → S5 写节）

正文里每一个结果类数字只能是 `\EV` / `\EVd` 宏，而「这一段能用哪些键」由**授权源**
`outline/assertions.lock.json` 决定；参数类数字（超参、窗口长度、裁剪界……）只能是 `\MF{fact_id}`
（`config/method_facts.json` → `paper/method_facts.tex`）；数学环境里只放行允许列表内的常数与结构常数。
写作子代理只拿任务卡，不碰项目其他文件。

**主代理不亲自写正文**：拆节 → 备料（任务卡）→ 派子代理 → 收审（三审）→ 落盘 → 跑闸。
主代理自己下笔，任务卡里的口径就没人替你把关了——那正是数字与主张开始漂的地方。

## 一轮命令

```bash
export SCI_PROJECT=projects/<项目名>        # 长流程先把项目钉死，别靠 .current_project
R="uv run --python 3.12 --with-requirements requirements.txt python"

# —— S3 大纲与断言 ——
# 1. 人/opus 写 outline/outline.md（格式见下一节）
$R lib/scripts/build_assertions.py                  # → outline/assertions.json
$R lib/scripts/check_outline.py --target review     # 闸：0 通过 / 1 缺口或提示 / 2 阻断
# 2. fable 审定 assertions.json（可直接改这份文件：补授权键、加说明）
$R lib/scripts/build_assertions.py --freeze         # → outline/assertions.lock.json（**授权源**）

# —— S5 逐节撰写 ——
$R lib/scripts/build_method_facts_tex.py            # config/method_facts.json → paper/method_facts.tex（\MF 宏；事实表一改就重跑）
$R lib/scripts/build_writing_tasks.py               # → 台账/writing_tasks/<section>.md
# 3. 每节派一个子代理，只发任务卡；收回 .tex 片段，三审后由主代理落盘到 paper/sections/<section>.tex
$R lib/scripts/check_numbers.py --target review     # 闸
$R lib/scripts/check_style.py --target review       # 文风闸（W10-A，只读，全部 warn；对照投稿范例画像）
$R lib/scripts/build_claim_index.py                 # → build/claim_locations.json（可重建索引）
```

`--freeze` **不重新解析大纲**：它冻的是审定后的 `assertions.json`。改了大纲要先重跑
`build_assertions.py`（不带 `--freeze`）再重新审定、重新冻结。

## 图表规划：至少 8 张图、目标 10 张（S3，与大纲同时定）

> 设计稿 §八 的 skill `大纲与图表规划` 还没建（`切片3_待办.md` 第 2 条），图表规划的硬规矩暂记在这里；
> 规格怎么写、怎么画见 `skills/图表生产/SKILL.md`。

用户要求（2026-09-27）：**本 harness 写的 SCI 论文至少规划 8 张图，目标 10 张**。S3 的 `check_figure_spec`
数 `figures/figure_spec.json` 的规格行（全部 `kind`，示意图也算），对期刊画像的 `figure_count_min` /
`figure_count_target`（缺省 8 / 10）：

| rule | severity | 什么意思 | 怎么修 |
|---|---|---|---|
| `figure_count_below_min` | gap（review 1 / submission 2；进缺口清单） | 规格行数 < 下限（缺省 8） | 写大纲时就按 10 张排图，补规格行后重跑 S3 |
| `figure_count_below_target` | warn | 下限 ≤ 行数 < 目标（缺省 10） | 能补就补到 10 张 |

排图的口子（按论文需要取舍，每张都要有独立的 `question` 与 `allowed_conclusion`）：方法框架 / 数据流示意图、
数据与任务设定、主结果对照、消融、误差分布或逐日 / 逐时曲线、敏感性或参数扫描、分组或分场景结果、案例或失败样本、
计算代价。**不许为凑数拆图或把同一组数画两遍**——复核会判「结论不可见 / 重复」。大纲里每张图挂在引用它的段落上，
图题与正文的结论句要对得上断言。某期刊版面确实容不下 → 改**该期刊的画像**（写明依据），不在项目里绕开。

## 正文里的数字：四类，各有各的来路（`check_numbers`）

| 类 | 写法 | 真源 | 豁免/放行条件 |
|---|---|---|---|
| 结果类（得分、误差、差值……） | `\EV{键}` / `\EV[视图]{键}` / `\EVd{键}` | `evidence/ledger.json`（`paper/evidence.tex`） | 段落断言授权（见下一节） |
| 参数类（超参、窗口、裁剪界、步长、行业数……） | `\MF{fact_id}` | `config/method_facts.json`（`paper/method_facts.tex`） | 键在事实表里且 `value` 是数值 |
| 数学常数 | 直接写在数学环境里 | `assets/contracts/数学常数允许列表.json` 的 `numbers` | **只在数学环境里**：数值（按绝对值、Decimal 相等）在列表里 |
| 结构常数 | 直接写在数学环境里 | 同上契约的 `structural_rules` | 上下标整数（`x^{2}`、`\sigma^{2}`、`r_{k}`）、`\frac{整数}{整数}`（`\tfrac{3}{2}`）、`\tag{…}` 式号 |

**数学环境允许列表规则**（2G）：数学环境 = `$…$`、`$$…$$`、`\(…\)`、`\[…\]` 与契约
`math_environments` 列的环境（`equation`/`align`/`gather`/`multline`/`eqnarray` 及带 `*` 的）。允许列表当前是
`0 1 2 3 4 10 100 0.5 1.5 1e-3`（以契约为准，别背）。数学环境**之外**的数字一律照旧 `naked_number`——
「两个版本」「三条限定」这类要写成英文单词，不写阿拉伯数字。数学环境里不在列表、也不是结构常数的数字（如
`|z| \le 1.2`、`\frac{3}{7.5}`）仍 `naked_number`：参数走 `\MF`，结果走 `\EV`。没配对的 `$`、跨空行未闭合的 `$`
不算数学环境。上下文规则（`10^{-3}` 靠近 learning rate 时算参数）本版未实施：列表内的数在任何数学环境都放行，
所以别拿 `1e-3` 当学习率直接写——参数一律 `\MF`。

**`\MF{fact_id}`**（方法事实宏，2G）：
- 键 = `config/method_facts.json` 的 `fact_id`，宏值 = 该事实的 `value` 原样（只输出数，单位由正文写）。
  一个事实只能是**一个数**：像 `z clipped to [-1.20, 1.20]` 这种描述性 `value` 不生成宏——拆成原子事实（`t1.target.clip = 1.20`）另登记。
- `\MF{}` 的参数是豁免区；数学环境与正文里都能用（`$|\delta| \le \MF{t1.baseline.sf_window_days}$`），表格体里也能用。
- 事实表一改就重跑 `build_method_facts_tex.py`；`paper/method_facts.tex` 是确定性生成物，别手改。
- **`\MF` 不进题注**（计划 §16 f-4 登记）：`\caption{…}` 里不写 `\MF{}`。题注只写不带数的描述，要给参数就放进
  正文或表格体（参照方法节 Table I：题注是文字，数值在表格体里用 `\MF`）。
- 只有有依据的事实才进事实表：`source.path` 写原稿位置；原稿没写的参数不编——在正文如实写「not recorded」，记研究缺口。

## 大纲格式（`outline/outline.md`）

```markdown
# Experiments            <!-- section: experiments -->

<!-- P: exp.p1 -->
段落要点（这句会进任务卡）。主张锚写成 [C_syn]
<!-- A: a1 | claim=C_syn | metric=mape | exp=E_cur | baseline=E_base | keys=syn.mape.delta,syn.mape.current | relation=comparison | note=可选说明 -->
```

字段映射：`claim`→`claim_id`、`metric`→`metric_id`、`exp`→`experiment_id`、
`baseline`→`baseline_id`、`keys`→`evidence_keys`（逗号分隔）、`relation`
（`value|difference|comparison|trend|outcome`，**必填**）、`note`。
没给的字段不写进 JSON；有证据键的断言必须有 `metric`/`exp`，且不得写成 `*`。

`relation=outcome`（W6）专给**非预测记录**（`config/experiments.json` 里 `record_kind=non_forecast_outcome`，
如用了测试月观测的竞赛最终提交）的键：只报告、不比较。非预测证据键只能挂在 outcome 断言上，
且所在段**不写主张锚** `[C…]`——否则 `check_outline` / `check_numbers` 报 `non_forecast_in_claim_paragraph`：

```markdown
<!-- P: exp.outcome -->
竞赛结果（单独一段，只报告不比较）：最终提交的得分 \EV；同句写明它用了起点之后的信息。
<!-- A: a3 | claim=C1 | metric=city_monthly_score | exp=E_final | keys=t1.city_monthly.final | relation=outcome -->
```

## 断言绑定规则（`.tex` 与授权源怎么对上）

1. **段首** `% @P <paragraph_id>`：id 必须在授权源里 → 否则 `unknown_paragraph`。
2. **落点** `% @A <assertion_id>`：必须属于该段 → 否则 `assertion_not_in_paragraph`。
3. **键的范围**：段内 `\EV` 的键 ⊆ 该段**所有**断言 `evidence_keys` 之并 → 否则 `key_not_authorized`。
4. **键与断言的口径**（集合成员规则，计划 §7-4）：对断言 A 与它授权的键 K——
   - `K.metric_id == A.metric_id`；
   - K 有 `baseline_id`（差值键）→ `K.experiment_id == A.experiment_id` 且 `K.baseline_id == A.baseline_id`；
   - K 没有 `baseline_id`（水平值键）→ `K.experiment_id ∈ {A.experiment_id, A.baseline_id}`。

   第三条是「A 相对 B」这类比较句的命根：基线那一端的键 `experiment_id` 就是 `A.baseline_id`，
   按逐字相等判会把所有比较句拦掉。不满足 → `assertion_mismatch`。
5. **视图**：`\EV[<视图>]{键}` 的视图名必须在该键的**有效视图集合**里 → 否则 `view_not_allowed`。
   有效集合 = `default`（= `allowed_views[0]`）+ 全部 `allowed_views` +（键有 `baseline_id` 时）`delta`，
   由 `evidence_kit.ledger.allowed_view_names()` 单一给出，生成器与检查器共用。
   `\EVd{键}` 与 `\EV[delta]{键}` **完全等价**（宏定义就是 `\newcommand{\EVd}[1]{\EV[delta]{#1}}`）；
   两种写法判决必须一致。无 `baseline_id` 的键两种写法都阻断——那个宏根本不存在。
6. **授权只认 lock**：`.tex` 里的 `% @keys …`、`% allowed …`、`% @authorize …` 一律无效
   （记 `warn ignored_inline_authorization`）；改 `outline/assertions.json` 也不算数——
   授权源是 `assertions.lock.json`。

## 任务卡（`台账/writing_tasks/<section>.md`）

模板 `assets/contracts/任务卡模板.md`，由 `build_writing_tasks.py` 填。**三件料**，缺一张卡就不成立：

| 料 | 来自 | 子代理用它干什么 |
|---|---|---|
| ① 段落与断言切片 | **授权源** `outline/assertions.lock.json` | 知道写哪几段、每段挂哪条断言、能用哪些键 |
| ② 主张表切片 | 冻结的 `config/claims.lock.json`（没冻结退回 `claims.json` 并在卡上写明） | 知道这一节要贯通哪条主张、边界在哪、不许扩大到哪 |
| ③ 证据值与方向 | `evidence/ledger.json` | 每个键的 `raw_value`、单位、`value_kind`、`allowed_views`、`better` 与方向词口径 |

卡上还有：输出格式硬规矩（只回传 `.tex`、段首 `% @P`、落点 `% @A`、数字只用 `\EV`、
不新增断言、不写授权注释）、期刊画像、本切片未实施的槽位（写明「未实施」，**不留空**）。

**发卡即发全部**：子代理只读这张卡，卡上没有的东西它找不到，找补出来的数字一定过不了闸。

## 三审（顺序不能反）

1. **要素审**（对契约核有无）：每段有 `% @P`？每条断言有 `% @A`？所有结果数字都是 `\EV`？
   缩略词在本域首次出现时展开了？——这一层用 `check_numbers.py` 兜底，但人先过一遍更省事。
2. **写法审**（对范文判够不够格）：实验小节首句是不是结论句？后面是否接现象/对照/机制/边界？
   有没有「最优/实时/鲁棒」这类无验证的措辞？
3. **节级独立复核**（J1/J2/J5/J7/J9，一节一次；运行期由驱动模型作答，W5）：
   `review_judgment.py --phase section --run --section <节>` 只把证据包导出到 `台账/reviews/pending/<record_id>/`（不调任何模型）→
   驱动模型开一个**不带写作上下文的新会话（子代理）**，交 `prompt.md`，让它对照包内证据逐项作答写 `result.json`（每条问题带
   `文件:行`）→ `review_judgment.py --ingest <record_id>` 回收。**不能在写这一节的会话里自己答**。见 `skills/独立复核/SKILL.md`。
   S5 闸 `review_judgment --phase section --check` 只读：缺有效记录记 gap `section_review_missing:<节>`（review 可带缺口继续），
   `needs_fix` 阻断。

审完才落盘：先落盘再审，等于把没审的东西喂给指纹与下游阶段。

## 产物与闸

| 脚本 | 产物 | 性质 |
|---|---|---|
| `build_assertions.py` | `outline/assertions.json` / `--freeze` → `outline/assertions.lock.json` | 写 |
| `check_outline.py` | — | **只读**闸（S3） |
| `build_writing_tasks.py` | `台账/writing_tasks/<section>.md` | 写 |
| `check_numbers.py` | — | **只读**闸（S5） |
| `check_style.py` | — | **只读**闸（S5 文风，全部 warn；阶段表登记由 W10-B 统一做） |
| `build_claim_index.py` | `build/claim_locations.json` | 写（可重建索引，重建不触发 STALE） |

退出码一律经 `protocol.exit_code()`：`block` → 2/2；`gap` → review **1** / submission **2**；
`warn` → 1/1；执行错误（必需输入缺失/不合法）→ 2/2。

### `check_outline.py` 的每条 rule 与修法

| rule | severity | 什么意思 | 怎么修 |
|---|---|---|---|
| `duplicate_assertion_id` | block | 断言 id 重名 | 改一个——`% @A` 靠它定位 |
| `unknown_claim` | block | `claim_id` / 段落主张锚不在 `config/claims.json` 里 | 回 S2.5 修主张表，不要在大纲里现编 |
| `unknown_key` | block | 证据键不在 `evidence/ledger.json` 里 | 先把证据导进台账（S1） |
| `quarantined_key` | block | 引了被隔离的键 | 解除隔离要有理由与复核，不能靠改大纲绕过 |
| `wildcard_binding` | block | 有证据键却把 `metric`/`exp` 写空或写 `*` | 拆成不同断言，一条一个对照口径 |
| `assertion_mismatch` | block | 键与断言口径不符 | 按上面的集合成员规则改大纲或换键 |
| `assertions_changed_after_freeze` | block | 冻结后改了 `assertions.json` | 撤回改动，或重新审定 + `--freeze`（S3 及下游会 STALE） |
| `non_forecast_in_claim_paragraph` | block | 非预测证据键（W6）挂在 `relation` 不是 `outcome` 的断言上，或所在段带主张锚 | 单独一段报告：大纲里不写 `[C…]`，断言 `relation=outcome`，重新冻结 |
| `pending:<键>` | gap | 引的键还是 pending | 补核验记录后重跑 `build_ledger.py` |

### `check_numbers.py` 的每条 rule 与修法

| rule | severity | 什么意思 | 怎么修 |
|---|---|---|---|
| `no_sections` | block | `paper/sections/` 下零个 `.tex` | 先写正文——空输入不算通过 |
| `empty_section` | block | 某个 `.tex` 去注释后没有正文，或整篇没有一个 `% @P` 段首标记 | 文件在 ≠ 正文写了；没有段落绑定就没有授权范围（D6 裁决 8） |
| `naked_number` | block | 豁免区之外的手敲数字；数学环境里不在允许列表、也不是结构常数的数字同样算 | 结果换 `\EV`；参数登记进 `config/method_facts.json` 后写 `\MF{fact_id}`；正文里的计数写成英文单词 |
| `unknown_fact_key` | block | `\MF{键}` 的键不在 `config/method_facts.json` | 键逐字抄事实表；原稿有依据的参数先登记再用 |
| `fact_value_not_numeric` | block | `\MF{键}` 指向的事实 `value` 不是单个数 | 拆成原子事实（一条一个数）登记 |
| `method_facts_tex_stale` | block | 用了 `\MF`，而 `paper/method_facts.tex` 缺失或与事实表重渲染结果不符 | 重跑 `build_method_facts_tex.py` |
| `unknown_paragraph` | block | `% @P` 的段不在授权源里 | 段 id 逐字来自任务卡 §2 |
| `assertion_not_in_paragraph` | block | `% @A` 的断言不属于本段 | 断言 id 逐字来自任务卡 §3 |
| `key_not_authorized` | block | 用了本段断言没授权的键 | 只用任务卡 §3 列出的键；真要用就回 S3 改断言并重新冻结 |
| `unknown_key` | block | 键不在台账里 | 先进台账；宏不存在的话 LaTeX 也会炸 |
| `quarantined_key` | block | 引了被隔离的键 | 同上：隔离的证据不进正文 |
| `assertion_mismatch` | block | 键的指标/实验与断言不符 | 见集合成员规则 |
| `view_not_allowed` | block | 视图不在 `allowed_views` 里；或对无 `baseline_id` 的键用了 `\EVd` | 用任务卡 §3 的「允许视图」列 |
| `direction_word_mismatch` | block | 句里的方向词与台账 `better` × 差值符号冲突 | 按任务卡的「方向词口径」列写，不要自己推 |
| `non_forecast_in_claim_paragraph` | block | `\EV` 引了非预测证据键（W6），而本段带主张锚，或授权它的断言不全是 `relation: outcome`（只认 lock） | 只在无主张锚的 outcome 段里报告竞赛结果；要挪段就回 S3 改大纲并重新冻结 |
| `ignored_inline_authorization` | warn | `.tex` 里写了授权注释 | 删掉——它一个键都扩大不了 |
| `pending_key` | gap | 引的键还是 pending | 可进审阅稿；投稿前必须补核验记录 |

授权源缺失（`outline/assertions.lock.json` 不在）→ `execution_status=error` → 两目标都 2。

## 文风闸（S5，W10-A：`check_style`，全部 warn）

数字闸管「每句话有出处」，文风闸管「读起来像不像一篇 IEEE Transactions 论文」。起因见
`docs/审阅/试用稿_SCI写法审视_2026-09-27.md`：试用稿形式像、内容薄——摘要一半是限定、贡献条目以「不可检查 / 不归因」收尾、
相关工作逐条罗列、20 篇引用无近三年文献、英式拼写。这些全是**写作层**能改的，交给这个闸提醒；研究层的缺口（留出评估、
文献基线、消融）它补不了，也不假装能补。

**对照物是写作画像** `assets/journals/<J>/<type>/exemplar_profile.json`：由合作教师已投稿的三篇 IEEE Trans. 论文
（`案例/`，不入库）经 `build_exemplar_profile.py` 抽出的**统计量**（摘要 / 引言 / 正文词数、贡献条目形态、路线图句、
文献段引用数与比较词、图表公式数、引用数与近五年占比、IEEE Trans. 占比、平均句长、限定句密度、拼写体系），
人读版 `docs/参考/投稿范例_写作画像.md`。画像里**没有一句范例原文**，来源只记 sha256；阈值在画像的 `thresholds`
（平铺的数，可人工改，`threshold_basis` 写依据）。没有画像 → harness 缺省阈值，消息里写明「harness 缺省」。

```bash
# 画像（换范例或换期刊时重跑；只存统计量）
$R lib/scripts/build_exemplar_profile.py --pdf <a.pdf> --label TII --pdf <b.pdf> --label TIM \
    --journal TII --article-type regular_paper [--hedge-patterns 清单.json]
# 闸（只读；--source auto：build/docx/flat.tex 不比 paper/sections、refs.bib 旧才用它，否则用 sections + refs.bib）
$R lib/scripts/check_style.py --target review [--profile <画像>] [--source auto|flat|sections]
```

| rule | severity | 什么意思（阈值键；缺省） | 怎么修 |
|---|---|---|---|
| `abstract_too_long` | warn | 摘要词数 > `abstract_words_max`（缺省 250；TII 画像 235 = 范例最大 213 × 1.1） | 按 问题 → 空白 → 方法 → 验证 → 结果 重写，限定至多一句，细节放正文 |
| `hedge_density_high` | warn | 摘要 + 正文里含限定语（not recorded / cannot / is not / neither …，清单在画像 `method.hedge_patterns`）的句数 / 千词 > `hedge_per_1000_words_max`（缺省 3.0；TII 画像 2.7） | 限定集中到 Limitations 一段；正文陈述用肯定句；同一限定不在每段末尾重复 |
| `spelling_mixed` | warn | 美式 / 英式变体混用，或整体体系 ≠ `spelling_system`（缺省 US） | 统一成美式（organize、analyze、behavior、center、modeling）；消息列出要改的词 |
| `contribution_not_claim` | warn | 引言贡献条目的最后一个分句含否定 / 限定（is not available、neither is attributed …），免责占比 > `contribution_disclaimer_share_max`（缺省 0），逐条报 `文件:行` | 条目写主张：做了什么、得到什么；限定移到 Limitations |
| `refs_too_few` | warn | 参考文献数 < `refs_min`（缺省 30；TII 画像 27） | 走 W10-B 文献检索，补最接近工作与近五年同领域期刊文献；不许凑数 |
| `refs_recent_share_low` | warn | 近 `recent_window_years`（5）年文献占比 < `refs_recent_share_min`（缺省 0.30；TII 画像 0.28），参照年 = 检查当年 | 同上；W10-B `check_kb` 的 `bib_recent_share_low` 读同一个阈值 |
| `related_work_listy` | warn | 文献段（「相关工作」节 ∪ 引言里带引用的段）引了 ≥ `related_work_listy_min_cites` 篇（缺省 3；TII 画像 4）却没有一个比较 / 综合词（however、whereas、unlike、in contrast、compared with、limitation …），逐段报 | 按主题综合：这一类方法做到了什么、缺什么、本文差在哪里；「仅作背景、本文不用」的引用删掉 |

退出码：有任何一条 → 1（review 与 submission 都是 1，文风不阻断）；全过 → 0；没有正文（flat.tex 与
`paper/sections/*.tex` 都没有）、画像坏 JSON / 阈值类型不对 → 2。每条消息都写实测值、阈值和阈值出处。
这个闸由写作者自己跑、在节级复核之前改；**不要为了过闸删掉真实的限定**——限定写进 Limitations，不是删掉。

## 常见坑（都是真踩过的）

1. **行内授权无效**。`% @keys syn.rows` 加了也白加：授权只认 lock，注释只会换来一条 warn
   外加一条 `key_not_authorized`（用例 21）。
2. **数字必须走 `\EV` / `\MF`**。把参数或结果塞进 `$…$` 或 `equation` 里**不豁免**——数学环境只放行允许列表内的
   常数（`2`、`0.5`、`1.5`……）与结构常数（上下标整数、`\frac{整数}{整数}`、`\tag`），见上文「四类数字」。
   豁免区（参数不查）有 `\EV`/`\EVd`/`\MF`/`\cite`/`\ref`/`\eqref`/`\label`/`\section*?`/`\begin{tabular}{…}`/`\includegraphics[…]{}`。
   另已登记扩展（D6 附则）：`\citet`/`\citep`（含 `*` 与可选参数）、`\autoref`、`\pageref`、`\subsection`、`\subsubsection` —— 都是结构/引用参数，`fig:3`、`sec:2.1` 不是结果数字。
3. **方向词看 `better`，不看直觉**。`improvement = 差值 × direction`，`better: lower` 时
   `direction = -1`——负差值才是改善。宏只输出数值，方向词是人写的，所以它是错得最悄无声息的一处。
4. **视图名直接写**：`\EV[decimal_3]{键}`，**不要**写 `\EV[view=decimal_3]{键}`
   （后者会展开成未定义的宏名，闸会当成未声明视图拦下）。
5. **改工作副本不等于改授权源**。改完 `assertions.json` 必须 `--freeze`，否则
   `check_outline` 报 `assertions_changed_after_freeze`，而 `check_numbers` 照旧按旧 lock 判。
6. **`--freeze` 冻的是磁盘上那一份**。它不会替你重新解析大纲；反过来，重跑
   `build_assertions.py` 会覆盖审定结果——审定后的补充（比如补授权键）记得同步回 `outline.md`。
7. **段前区不免检**。第一个 `% @P` 之前的正文照样查裸数字与键授权（那里没有任何授权范围）。
8. **落点索引可以随便重建**。`build/claim_locations.json` 在 `阶段表.json` 的
   `rebuildable_indexes` 白名单里，重生成不会把刚 PASS 的阶段弄 STALE。
