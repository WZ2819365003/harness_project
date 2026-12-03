---
name: 研究准入
description: S2.5 研究准入阶段：在一字正文未写之前判主张站不站得住，输出结构化研究缺口并冻结主张表。当用户说「这些主张能写吗」「能不能投了」「为什么 submission 过不了但 review 过了」「gaps.json 是什么」「pending 的证据能不能用」「隔离条目能不能写进论文」「主张表冻结了还能改吗」「claims_changed_after_freeze」「dangling_evidence_key」「publication_eligible 为什么是 false」时触发。也用于缺口怎么闭合、两级交付怎么分，以及 preflight 复核（`preflight_missing:J1`、`review_pending:preflight:J1`、`preflight_needs_fix`、J1/J3/J8 前置复核怎么导出、作答、回收）。
---

# 研究准入（S2.5）

**这一闸不是文字检查，是研究本身的检查。** 主张只有在证据核验完（S1）、文献定位做完（S2）
之后才知道站不站得住。此时**一字正文未写**：发现「核心证据是隔离条目」「基线不公平」
「与最接近工作无实质区别」，改的是**主张表**，不是几千词正文。

放在 S1 之后、S3 之前，就是为了让这种发现只花掉一次改主张的成本。

## 什么时候用

- S1 的证据台账跑通了，准备写大纲之前（**必经**）
- 用户问「能不能投稿了」「为什么 `publication_eligible` 是 false」
- 闸报了 `dangling_evidence_key` / `quarantined_evidence` / `claim_without_evidence` /
  `claims_changed_after_freeze`，或缺口清单里有 `pending:…` / `scope:…`
- 改过 `config/claims.json` 之后（改主张 = **必须重新准入**）
- 缺口里有 `preflight_missing:<J>`，或闸报 `preflight_needs_fix` / `preflight_call_failed` / `preflight_missing_inputs`

## 两级交付在这一闸分岔

| 情况 | review | submission |
|---|---:|---:|
| 执行失败 / 必需输入缺失（`error`） | 2 | 2 |
| **完整性错误**：证据键悬空、引用隔离条目、主张没有证据（`block`） | 2 | 2 |
| **研究缺口**：证据只到 `pending`、核验范围不够（`gap`） | **1** | **2** |
| 全部满足 | 0 | 0 |

**带缺口出审阅稿是正常结局；出不了投稿包不是失败，是诚实。**
完整性错误和研究缺口是两回事：前者是「引用指着空气」，两个目标都得拦；
后者是「这件事还没核完」，审阅可以继续、投稿不行。

## 流程

1. 确认 S1 已 PASS（台账三层核验过了），`evidence/ledger.json` 在。
2. 跑闸看缺口。
3. **逐条裁决缺口**（这是 fable 的判断项，不是脚本能替的）。每个缺口的闭合方式只有三种：
   - **补核验**：把证据从 `pending` 做到 `verified`（补 `computation` / `generalization` 记录），重跑 S1 与 S2.5；
   - **换证据**：改用已核验的键；
   - **收缩或删除主张**：把措辞缩到已观察样本（`required_verification_scopes` 去掉 `generalization`），
     或干脆删掉这条主张。**收缩是合法的闭合方式，不是认输。**
4. S2.5 PASS 后 runner 自动调 `build_claim_lock.py` 冻结主张表
   （`config/claims.lock.json` = `claims.json` 的**文件字节 sha256** + 时间）。
5. 缺口由 **runner** 按槽落盘到 `台账/gaps.<review|submission>.json`（`check_*` 只读），
   随后（S2.5 起每次 `run`）重写 `输出/证据缺口清单.<槽>.md`：按 `gap_id` 去重、列出现阶段、
   `upstream_gap` 展开成源缺口、未重验阶段标出、`not_implemented:*` 单列。
   **放行只看闸的 `gate_result` 与闭包资格**，缺口台账与清单都不是放行真源。

## 必跑命令

```bash
export SCI_PROJECT=projects/20260922_城市负荷预测

# 跑 S2.5（runner 会落盘 台账/gaps.review.json 与 输出/证据缺口清单.review.md、在 PASS 时冻结主张表）
uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/harness_run.py \
    run S2_5 --target review

# 同一份输入按投稿口径再判一次（写 submission 槽，不动 review 槽）：缺口会从 1 变成 2
# 注意：submission 槽要求 S1/S2 也在 submission 槽 PASS，否则 upstream_not_passed
uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/harness_run.py \
    run S2_5 --target submission

# 手动重出缺口清单
uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/build_gap_report.py --target review

# 只看闸怎么说、不改状态：
uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/check_research_readiness.py \
    --target review --json

# 手动冻结（一般不用；runner 在 S2.5 PASS 时自动调）
uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/build_claim_lock.py
```

## 产物与闸

| 产物 | 谁写 |
|---|---|
| `config/claims.lock.json`（冻结件，S2.5 的产物） | `build_claim_lock.py`（runner 调） |
| `台账/gaps.<review\|submission>.json` | **runner** |
| `输出/证据缺口清单.<review\|submission>.md` | **runner**（S2.5 起每次 run 后）/ `build_gap_report.py` |
| `台账/stages.json`（v2，两槽） | **runner** |

`check_research_readiness` 的规则与退出码：

| rule | severity | review | submission | 怎么闭合 |
|---|---|---:|---:|---|
| `claim_without_evidence` | block | 2 | 2 | 给主张配证据键，或删掉这条主张 |
| `dangling_evidence_key` | block | 2 | 2 | 键写错了就改对；台账里没有就先在 S1 登记 |
| `quarantined_evidence` | block | 2 | 2 | 解除隔离（补可复现的核验）或收缩主张——**隔离条目不得支撑任何主张** |
| `claims_changed_after_freeze` | block | 2 | 2 | 冻结后改了主张表 → 重新准入（改完重跑 S2.5），别绕过 runner 往下写 |
| `claim_uses_non_forecast`（W6；S1 的 `check_ledger` 同样查） | block | 2 | 2 | 主张的证据键挂在非预测记录上（`config/experiments.json` 里 `record_kind=non_forecast_outcome` 的实验是键的 `experiment_id` / `baseline_id`，或经 `derived_from` 传递）：竞赛结果这类读数用了起点之后的信息，只能报告、不能支撑主张 → 换成起点上的预测记录的键，或收缩主张 |
| `pending_evidence`（缺口 `pending:<键>`，owner `研究团队（证据核验）`） | gap | 1 | 2 | 补核验记录 / 换键 / 收缩主张 |
| `scope_incomplete`（缺口 `scope:<主张>:<键>`；owner 按缺的 scope 定：缺 `generalization` → `研究团队（补泛化评估）`，缺 `computation` 等 → `研究团队（证据核验）`，两类都缺两个都写） | gap | 1 | 2 | 补对应 scope 的**有效**核验记录，或把措辞收缩到已观察样本 |
| `upstream_gap:<阶段>`（runner） | gap | 1 | 2 | 闭合那个上游阶段（同槽）的缺口后重跑它；缺口按依赖闭包往下游汇总（清单里不单列，并进源缺口的「出现阶段」） |
| `upstream_not_passed`（runner） | block | 2 | 2 | 硬上游在**同一槽**没 PASS：先以同一 `--target` 跑上游（切片 1 的 `upstream_target_mismatch` 已废止） |
| `forced_upstream:<阶段>`（runner） | gap | 1 | 2 | 该阶段是 `--force` 跑出来的（只能诊断）：让它的上游同槽 PASS 后去掉 `--force` 重跑 |
| `not_implemented:journal_scope`<br>`not_implemented:baseline_fairness` | gap | 1 | 2 | **未实施**，恒挂两条；owner `未实施（切片 3）` |
| `preflight_missing:<J>`（J1 / J3 / J8） | gap | 1 | 2 | 该项没有**有效**的前置复核记录（没作答回收过，或输入/判据变了已失效）：`review_judgment.py --phase preflight --run` 导出证据包 → 新会话作答 → `--ingest`（见下「preflight 复核」） |
| `preflight_needs_fix` | block | 2 | 2 | 独立复核判 needs_fix（定位到 `文件:行`）：按结论改输入或**收缩主张**，再 `--run`（输入不变不许重抽） |
| `preflight_call_failed` | block | 2 | 2 | 仅显式 codex 后端：调用失败（超时 / 额度 / 锁 / 输出不合格…），不是学术结论：排除原因后 `--run` 重试 |
| `preflight_missing_inputs` | block（error） | 2 | 2 | 证据包缺 preflight 必需输入（J1：method_facts / experiments / claims；J3：claims / positioning / bib_verification；J8：method_facts / symbols / claims）：先补文件 |
| `preflight_insufficient_research:<J>` | gap | 1 | 2 | 复核人判研究证据不足：补证据或收缩主张后重新复核 |
| `review_budget_exhausted` | gap | 1 | 2 | 仅显式 codex 后端：Codex 预算用完，未复核项保留待核（缺省 agent 后端不花 Codex 额度） |

### 那两条固定缺口不是 bug

期刊范围、对照公平是设计稿给 S2.5 定的**必要检查**，还没实现（切片 3）。
不把它们记成缺口，`publication_eligible` 就会在这两项**从没被检查过**的情况下变成 true。
设计稿 §1.1 的原话：未执行、失效或待核的必要检查**不能被其他通过记录覆盖**。
第三项 preflight 复核切片 2 已接入（下节）：没有有效复核记录时照样是缺口（`preflight_missing:<J>`）。

**有效核验记录**（D6 裁决 10）：一条 `verification_records` 只有在 `scope` 与条目 `kind` 相容、且 `material_sha256`（若写了）是 64 位十六进制并对得上台账里已登记的材料指纹时才算数。无效记录既不计入晋级，也不许被算进主张的 `required_verification_scopes` 覆盖——`check_ledger` 对它报 `invalid_verification_record`(block)，本闸直接当它不存在。

所以现阶段的正确结局是：`review` 带缺口继续（1），`submission` 一律 2，
项目整体 `publication_eligible=false`。**这是验收句，不是失败。**

## 常见坑

- **「算对了」不等于「能用」。** 派生值算得准准的，只要上游只有 `source` 记录没有
  `computation`，它就仍是 `pending`（传播序 `quarantined > pending > verified`，
  派生状态 = 上游与自身中最差者）。`t1.city_monthly.delta = 0.392` 算得对，照样是缺口。
- **改主张表之后必须重新准入。** 两道保险同时响：`check_research_readiness` 判
  `claims_changed_after_freeze`（block），runner 的指纹把 S2.5 及**下游闭包**标 STALE。
  别手改 `台账/stages.json`，也别手改 `claims.lock.json` 去「对上」哈希。
- **缺口清单不是放行凭据。** `台账/gaps.<槽>.json` 与 `输出/证据缺口清单.<槽>.md` 是给人看的；
  放行只认闸返回的 `gate_result` 与闭包资格。改它们不会让任何闸变绿。
- **`review` 过了不代表能投。** 两个目标是**两个独立状态**（`stages.json` 两个槽），
  不是同一个刻度的松紧档；review 下带缺口也能 PASS，但 `publication_eligible` 是 false。
- **本闸只读。** 冻结、缺口落盘都是 `build_*` 与 runner 干的活；看到 `check_*` 写文件就是 bug。

## preflight 复核（独立前置复核；运行期由驱动模型作答，W5）

S2.5 的第三项必要检查：在一字正文未写之前，让一个**没参与撰写**的上下文只看证据包，
判 J1（方法可复现）/ J3（与相关工作差别实质）/ J8（公式与理论主张）。每项一个待作答包、一个新会话。
**谁来判**：驱动 harness 的模型在**不带写作上下文的新会话（子代理）**里作答——harness 不调任何模型、不指定基础模型
（`roles.reviewer = "codex"` 才走历史的 Codex 后端）。细节（包结构、`--ingest` 校验、失效）见 `skills/独立复核/SKILL.md`。

```bash
export SCI_PROJECT=projects/20260922_城市负荷预测
# 1) 导出待作答包（不起任何子进程；已有「同输入同判据」的有效 pass 直接复用）
uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/review_judgment.py \
    --phase preflight --run
#    → 台账/reviews/pending/preflight_<J>_<时间>-<hex>/{prompt.md, packet_manifest.json, result.schema.json, README.md}
#    驱动模型：每包开一个新会话，交 prompt.md，让它把 JSON 写到同目录 result.json
# 2) 回收（校验 schema / 请求项 / evidence_seen / 指纹；通过才落记录）
uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/review_judgment.py \
    --ingest <record_id>
# 3) 只读看结论（本闸内部调的就是它，不起子进程）
uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/review_judgment.py \
    --phase preflight --check --target review
# 4) 重跑 S2.5（runner 先在锁内刷新复核记录状态，再跑闸）
uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/harness_run.py run S2_5 --target review
```

- **必需输入**（`assets/contracts/审查判断项.json` 的 `required_inputs_by_phase.preflight`）：
  J1 = `config/method_facts.json` + `config/experiments.json` + `config/claims.json`；
  J3 = `config/claims.json` + `config/positioning.md` + `bib/verification.json`；
  J8 = `config/method_facts.json` + `config/symbols.json` + `config/claims.json`。缺任一 → error 2，不调用。
- **needs_fix 怎么闭合**：理论主张站不住（如「对数空间损失梯度有界」只在额外假设下成立）→ 按复核意见
  **收缩主张表**（补假设、改为经验陈述或删掉），改完主张 = 输入变了，旧记录自动失效，再 `--run`。
  输入没变就想重跑 → `review_rerun_refused`：**不许重抽**，也挑不出历史 pass。
- 复核记录 `台账/reviews/preflight_<J>_<时间>-<hex>.json`（`reviewer.kind = agent`；旧的 Codex 记录照常有效）是 S2.5 的产物：
  `--ingest` 写了新记录，S2.5 就 STALE，要重跑。
