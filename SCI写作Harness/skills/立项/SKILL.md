---
name: 立项
description: S0 立项阶段：新建论文项目、定目标期刊/稿件类型/投稿阶段、起草候选主张表、登记输入素材，并跑 check_scoping 放行。当用户说「开始写一篇新论文」「投 TII / 这篇投哪个期刊」「建个论文项目」「把技术报告的素材导进来」「候选主张怎么写」「check_scoping 不让我过」「harness_start 怎么用」「阶段状态怎么看」时触发。也用于 SCI_PROJECT 与 .current_project 指针怎么切、项目目录长什么样。
---

# 立项（S0）

**这一阶段定的是「这篇论文要主张什么、投给谁、用哪些素材」，不产生任何正文。**
`config/claims.json` 在这里只是**候选**——主张站不站得住要等证据核验完、文献定位做完，
由 S2.5 研究准入闸判（见 `skills/研究准入/SKILL.md`）。

## 什么时候用

- 要开一篇新论文（第一件事就是 `harness_start.py --new`）
- 期刊/稿件类型/投稿阶段变了（换刊 = 换画像 = S0 重跑 = 下游全部 STALE）
- 要把技术报告、结果表、代码的素材登记进 `inputs/登记表.json`
- `check_scoping` 报了 `missing_journal_profile` / `invalid_claims_schema` / `invalid_inputs_registry`

## 流程

1. **建项目**。一个项目独占 `projects/YYYYMMDD_<名>/`。
2. **钉死项目指针**。`.current_project` 是全框架共享的**单一可变指针**，另一个会话新建或切换
   项目会当场把它改掉。长流程一律：
   ```bash
   export SCI_PROJECT=projects/20260922_城市负荷预测
   ```
   并发时建项目要加 `--no-switch`。
3. **填 `config/paper.json`**：`journal` / `article_type` / `stage` 三件必须对得上
   `assets/journals/<journal>/<article_type>/<stage>.json`；题目候选可以先空着。
4. **起草候选主张 `config/claims.json`**。每条至少要有：
   `claim_id`、`claim_type`（method / empirical_finding / theory / resource）、`statement`、
   `supporting_evidence`（证据键，**这会儿可以先空或先写占位键**）、
   `required_verification_scopes`（只陈述已观察样本 → `["source","computation"]`；
   陈述真实预测场景或未见数据的性能 → 另加 `"generalization"`）。
5. **登记输入 `inputs/登记表.json`**：每件素材写清 `path` / `source` / `purpose`。
   来源与用途缺一，这份材料日后就说不清能不能进正文。
6. **跑闸**。

## 必跑命令

```bash
# 建项目（并发时加 --no-switch）
uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/harness_start.py \
    --new 城市负荷预测 --journal TII --article-type regular_paper --stage initial

export SCI_PROJECT=projects/20260922_城市负荷预测

# 看全局状态（10 个阶段 + 失效传播）
uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/harness_run.py status

# 跑 S0（runner 会调 check_scoping，并把状态与指纹落盘）
uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/harness_run.py \
    run S0 --target review

# 只想看闸怎么说、不改状态：
uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/check_scoping.py --target review
```

## 产物与闸

| 产物 | 谁写 |
|---|---|
| `config/paper.json`、`config/claims.json`、`inputs/登记表.json` | 人 / opus（`harness_start.py` 先铺骨架） |
| `台账/stages.json` | **runner**（`check_*` 只读） |

`check_scoping` 的四条规则与退出码（退出码一律经 `protocol.exit_code()`）：

| rule | severity | review | submission | 怎么修 |
|---|---|---:|---:|---|
| `missing_journal_profile` | block | 2 | 2 | 补 `paper.json` 的 `journal/article_type/stage`，或在 `assets/journals/<j>/<t>/<s>.json` 建画像 |
| `invalid_claims_schema` | block | 2 | 2 | 照 `assets/schemas/claims.schema.json` 改；报错信息里的路径就是出问题的字段 |
| `invalid_inputs_registry` | block | 2 | 2 | 给该件补 `path` / `source` / `purpose` |
| `profile_uncalibrated` | warn | 1 | 1 | 照期刊官网校准画像（页数、字数、匿名要求），把 `calibrated` 置 true |
| 必需输入缺失 / JSON 非法 | error | 2 | 2 | 文件不存在或语法错，先修文件 |

**S0 跑出 1 是当前的正常结局**：`assets/journals/TII/regular_paper/initial.json` 还是
`calibrated:false`（页数、字数都是占位），所以恒有一条 `profile_uncalibrated` warn。
warn 不影响 `publication_eligible`。

## 常见坑

- **立项闸不查证据外键。** 候选主张指着一个不存在的证据键，S0 照样放行——台账是 S1 的产物，
  这会儿无从查起。那条悬空引用到 S2.5 才被 `dangling_evidence_key` 拦住（两目标都 2）。
  看到「S0 过了」不等于主张没问题。
- **换期刊 = 改 `paper.json` = S0 的产物变了 = 下游闭包全 STALE。** 这是设计使然：
  版面、页数、匿名要求全跟着画像走。别手改 `台账/stages.json` 把状态改回 PASS。
- **`.current_project` 会被别的会话改掉。** 长流程用 `SCI_PROJECT`；指针坏了脚本**硬报错**
  （`ProjectPointerError` → 2），不会回落到 harness 根——回落只会让你新建一个空壳项目，
  而真正的问题是指针里有个错字。
- **`required_verification_scopes` 不是装饰。** 写了 `generalization` 却没有对应核验记录，
  S2.5 会记一条 `scope:<主张>:<键>` 缺口；`submission` 直接 2。措辞收缩到已观察样本是合法的闭合方式。
- **别用 `python3` 直接跑。** 系统 Python 没有 `jsonschema`，一律 `uv run --python 3.12 --with-requirements requirements.txt python …`。
