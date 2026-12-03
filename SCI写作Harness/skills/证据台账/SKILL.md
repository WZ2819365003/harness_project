---
name: 证据台账
description: 论文里每一个结果类数字的唯一来源与三层核验。当用户要「把结果表/CSV 导入证据台账」「算一个差值/百分点/MAPE 写进论文」「生成 \EV 宏 / evidence.tex」「check_ledger 报错了怎么办」「这个数字能不能写进正文」「某条证据为什么还是 pending / 被隔离了」「台账过期 ledger_out_of_date」时触发。给出 ledger_spec 的写法、表达式注册表、exact_value/raw_value 两值口径、状态传播规则、三层核验的每条 rule 与修法，以及 S1 阶段的完整命令序列。
---

# 证据台账（事实防火墙）

正文里每一个**结果类数字**只能以证据键宏出现：`\EV[decimal_3]{键}`、`\EVd{键}`。
手敲数字会被 `check_numbers` 拦下；引用被隔离的键会在 LaTeX 编译期炸。

台账是 S1「证据导入与核验」的产物，闸是 `check_ledger.py` 与 `check_experiment_protocol.py`（都**只读**）。

## 一轮命令（S1）

```bash
export SCI_PROJECT=projects/<项目名>        # 长流程先把项目钉死，别靠 .current_project
R="uv run --python 3.12 --with-requirements requirements.txt python"

# 1. 人/opus 写声明：evidence/ledger_spec.json（schema: assets/schemas/ledger_spec.schema.json）
# 2. 算台账
$R lib/scripts/build_ledger.py
# 3. 核验（闸；0 通过 / 1 提示 / 2 阻断）
$R lib/scripts/check_ledger.py --target review
# 4. 生成宏
$R lib/scripts/build_evidence_tex.py
# 5. 实验登记（config/experiments.json，schema: assets/schemas/experiments.schema.json）过实验协议闸
$R lib/scripts/check_experiment_protocol.py --target review
```

产物：`evidence/ledger.json`（规范值单一真源）、`paper/evidence.tex`（宏）、`config/experiments.json`（实验登记）。
闸：`check_ledger.py`、`check_experiment_protocol.py`。**改了 `ledger_spec.json` 必须重跑 `build_ledger.py`**，
否则 `check_ledger` 报 `ledger_out_of_date`。

声明侧核验记录**不许写 `inherited_from`**（切片 2 §3A-A3）：继承的 source 记录只由 `build_ledger`
按实际依赖推出；`ledger_spec.json` 里出现它，`build_ledger` 在 schema 层就判 error 2、一字不写。

## 实验协议闸 `check_experiment_protocol`（设计稿 §3.2「实验登记」）

每项实验/评估在 `config/experiments.json` 登记 `forecast_origin`、`information_set[{source, available_at}]`、
`purpose: selection|evaluation`、`evaluation_pool_id`、`independent_test`、`baseline_id`，
以及（W6）`record_kind: forecast | non_forecast_outcome`（缺省 `forecast`）。

| rule | severity | 判什么 | 修法 |
|---|---|---|---|
| `experiments_missing` | block | 没有 `config/experiments.json` | 登记本项目的实验 |
| `experiment_schema_invalid` | block | 不过 schema / `experiment_id` 重复 / 日期读不出来 | 按 schema 改；日期写 ISO（`YYYY-MM-DD[THH:MM]`） |
| `information_after_origin` | block | `forecast` 记录的信息集里有 `available_at > forecast_origin`（泄漏） | 删掉那条信息；真用了起点之后的信息（如竞赛最终提交用了测试月观测），就登记为 `record_kind: non_forecast_outcome` 并写 `why_not_forecast`——**不许**把 `forecast_origin` 改成信息截止日 |
| `pool_origin_mismatch` | block | 同一 `evaluation_pool_id` 的实验 `forecast_origin` 不全相同（不论 `record_kind`；W6） | 起点写真实预测起点；真是另一个起点上的评估就另开一个评估池 |
| `pool_tainted_by_selection` | block | 某评估池被 `purpose=selection` 的实验用过，别的实验还在这个池上标 `independent_test=true`（按池追踪，换 ID 也追得到） | 如实标 `independent_test=false`；独立测试另开一个没参与选型的池 |
| `baseline_fk_missing` | block | `baseline_id` 非空却没登记 | 登记基线实验或置 null |
| `ledger_experiment_unknown` | block | 台账条目的 `experiment_id/baseline_id` 没登记 | 在 `experiments.json` 登记它 |
| `experiment_schema_invalid`（W6 情形） | block | `record_kind: non_forecast_outcome` 却没写 `why_not_forecast`，或不足 20 个非空白字符 | 写清为什么它不是起点上的预测（用了哪些起点之后的信息） |

**非预测记录（W6）**：竞赛结果这类「用了预测起点之后才有的信息」的读数登记为
`record_kind: "non_forecast_outcome"` + `why_not_forecast`。协议闸对它不报 `information_after_origin`
（日期与信息集结构照旧校验，起点后的条目照实登记），但 `forecast_origin` 必须是真实起点（同池一致）。
代价是它的键**不能支撑主张、只能报告**：

| rule | 闸 | severity | 判什么 | 修法 |
|---|---|---|---|---|
| `claim_uses_non_forecast` | `check_ledger`（S1）、`check_research_readiness`（S2.5） | block | `config/claims.json` 的 `supporting_evidence` 里有非预测证据键：键的 `experiment_id` / `baseline_id` 是非预测记录，或经 `derived_from` 派生自这种键 | 主张改用起点上的预测记录的键，或收缩主张 |
| `non_forecast_in_claim_paragraph` | `check_outline`（S3）、`check_numbers`（S5） | block | 非预测证据键挂在 `relation` 不是 `outcome` 的断言上，或所在段带主张锚 | 单独一段报告（大纲里不写 `[C…]`），断言写 `relation=outcome`，重新冻结 |

平台测试月被用来选过参（例：按平台读数扫描混合权重 w），那它就是 selection 池：
**同池上的任何读数都不是独立测试**，`generalization` 核验范围不能从这里来。

## 一条声明长什么样

```jsonc
{"entries": [
  // ① 来源层单值：selector 定位到一格，逐字符核对 original_repr
  {"key": "t1.city_monthly.baseline", "kind": "numeric", "value_kind": "value", "unit": "分",
   "metric_id": "city_monthly_score", "experiment_id": "E_baseline", "better": "higher",
   "source": {"path": "data/six_items.csv",
              "selector": {"row": {"序": "5"}, "col": "基线得分"},
              "read_options": {"comment_prefix": "#"}},
   "allowed_views": ["decimal_3"], "precision": 3,
   "verification_records": [{"who": "fable", "when": "2026-09-22", "scope": "source",
                             "material_sha256": "<CSV 的 sha256>", "note": "平台返回值，非独立评估"}]},

  // ② 文件计算：source 给文件，expression 给算法（mape / mean / nrows）
  {"key": "syn.mape.current", "kind": "numeric", "value_kind": "ratio", "precision": 4,
   "allowed_views": ["decimal_4", "percent_1"], "metric_id": "mape", "experiment_id": "E_cur",
   "better": "lower",
   "source": {"path": "data/synthetic_mape.csv"},
   "expression": {"fn": "mape", "args": {"file": "data/synthetic_mape.csv",
                                          "actual_col": "actual", "pred_col": "pred_current"}}},

  // ③ 键派生：上游是台账键，状态按传播序继承
  {"key": "t1.city_monthly.delta", "kind": "numeric", "value_kind": "value", "unit": "分",
   "metric_id": "city_monthly_score", "experiment_id": "E_final", "baseline_id": "E_baseline",
   "better": "higher", "allowed_views": ["decimal_3"], "precision": 3,
   "derived_from": ["t1.city_monthly.final", "t1.city_monthly.baseline"],
   "expression": {"fn": "diff", "args": {"a": "key:t1.city_monthly.final",
                                          "b": "key:t1.city_monthly.baseline"}}}
]}
```

`source.path` 相对项目的 `evidence/`。参数里 `key:<键>` 引用台账键，否则是字面值或列名。

## 表达式注册表（`lib/evidence_kit/metrics.py`，纯函数，Decimal）

| fn | 参数 | 允许的上游 `value_kind` | 结果 `value_kind` |
|---|---|---|---|
| `diff` | `a`, `b` | 任意，但两端必须相同 | 与上游相同，且 ∈ `value`/`ratio`/`count` |
| `rel_change` | `a`, `b` | `value`/`ratio`/`percent`/`count` | `ratio` |
| `pp_diff` | `a`, `b` | `ratio`/`percent`（自动归一到 ratio 再 ×100） | `percentage_point` |
| `mape` | `file`, `actual_col`, `pred_col` | —（文件计算） | `ratio` |
| `mean` | `file`, `col` | —（文件计算） | `value`/`ratio` |
| `nrows` | `file` | —（文件计算） | `count` |
| `ratio_to_percent` | `a` | `ratio` | **显示转换，不入台账**（用 `percent_N` 视图） |

不匹配 → `block value_kind_mismatch`。**`percent` 不能由 `diff` 得到**；
**百分点是派生量**，只能由 `pp_diff` 得到。

## 两个值：`exact_value` 与 `raw_value`

| 字段 | 是什么 | 谁读它 |
|---|---|---|
| `exact_value` | 未量化的规范值（来源条目 = `original_repr` 归一化；计算条目 = 全精度结果） | **派生计算、`check_ledger` 重算、宏的视图量化** |
| `raw_value` | 按 `precision` `ROUND_HALF_EVEN` 量化后的值 | 给人看、任务卡里列出来 |

**先算后舍**：派生量一律从上游 `exact_value` 算起，只在最后量化一次。
合成夹具的 `pp` 就是这条的回归用例：先算后舍 `-6.3333`，先舍后算 `-6.3300`。

## 状态与传播

传播序 **`quarantined > pending > verified`**；**派生状态 = 上游与自身中最差者**。

- `quarantined`：声明里写 `status: quarantined` + `quarantine_reason`。**不生成任何宏**，引用即编译错。
- `verified`：`verification_records` 覆盖该 kind 的最低范围（numeric = `source` + `computation`）。
- 其余都是 `pending`：能进审阅稿，`--target submission` 下阻断。

`computation` 记录由 `build_ledger` 自动写（`who: build_ledger`）；派生条目的 `source`
从上游继承。**代理不得自己填「人工已核验」**。

## `check_ledger` 的每条 rule 与修法

| rule | severity | 什么意思 | 怎么修 |
|---|---|---|---|
| `ledger_out_of_date` | block | `ledger.json` 缺失 / 键集与 spec 不一致 / 按另一份 spec 生成 | 重跑 `build_ledger.py` |
| `source_missing` | block | 来源文件不在 | 把材料放回 `evidence/data/`，或改 `source.path` |
| `source_sha_mismatch` | block | 来源文件变了 | 确认这次变更是有意的，再重跑 `build_ledger.py`（并重跑下游） |
| `selector_no_match` / `selector_ambiguous` | block | 行键命中 0 行 / 多行 | 行键必须**唯一命中**；补一列进 `selector.row` |
| `original_repr_mismatch` | block | 原文字面值变了 | 逐字符比较，`'+0.223'` 的加号也算内容；重跑 `build_ledger.py` |
| `computation_mismatch` | block | 重算对不上台账里的值 | **不要手改 `ledger.json`**，重跑 `build_ledger.py` |
| `value_kind_mismatch` | block | `value_kind` 与 `fn` 不匹配 | 见上面的注册表表格 |
| `view_not_allowed` | block | 视图与 `value_kind` 不相容 | `percent_N` 只给 `ratio`/`percent`；`int` 只给 `count`；`percentage_point` 只能 `decimal_N`；`delta` 自动生成，不声明 |
| `missing_better` | block | 有 `baseline_id` 却没有 `better` | 补 `better: higher|lower`——没有方向说不清「改善」 |
| `status_propagation_error` | block | 台账里的 `status` 与重算结果不符（多半是手改过） | 重跑 `build_ledger.py` |
| `invalid_verification_record` | block | 某条核验记录无效：scope 与 kind 不相容，或 `material_sha256` 不是 64 位十六进制 / 对不上任何已登记材料 | 修记录或重新核验（D6 裁决 10；原 `verification_scope_incomplete`(warn) 已被它取代——warn 压不住「另一个闸把这条记录算进主张覆盖」） |
| `ledger_schema_invalid` | block | `evidence/ledger.json` 不过 `ledger.schema.json`，或 numeric 条目缺 `exact_value`/`raw_value` | 重跑 `build_ledger.py`，别手改台账 |
| `spec_ledger_mismatch` | block | 台账与 `ledger_spec.json` 的声明逐字段对不上（声明真源是 spec） | 改 spec 再重跑 `build_ledger.py` |
| `dependency_mismatch` | block | `expression` 实际引用的键 ≠ `derived_from` | 两边对齐；传播与拓扑都按并集走 |
| `source_outside_data_dir` | block | `source.path` / `expression.args.file` 不在 `evidence/data/` 里 | 把材料移进 `evidence/data/`（只有它进 S1 指纹） |
| `evidence_tex_mismatch` | block | `paper/evidence.tex` 的宏正文与台账算出来的不一致（含少宏、多宏、隔离键有宏） | 重跑 `build_evidence_tex.py`，宏文件是生成物 |

`evidence/ledger_spec.json` 缺失 / 不是 JSON / 不过 schema → `execution_status=error` → 两目标都 2。

## 宏（`paper/evidence.tex`）

```tex
\EV{键}                  % default = allowed_views[0]
\EV[decimal_3]{键}       % 可选参数直接是视图名（不写 view=）
\EV[percent_1]{键}       % ratio ×100 加 \%
\EVd{键}                 % delta 视图：带符号 + ~单位（单位为空则不加）
```

`pending` 条目照常生成宏，但在文件顶部注释里逐条列出；`quarantined` 条目**一个宏都没有**。

## 常见坑（都是真踩过的）

1. **显示精度 ≠ 计算精度**。`0.10004` 与 `0.10049` 的 3 位显示都是 `0.100`，
   计算层按 `Decimal` 判不一致。显示舍入只在表达层最后校验，绝不参与计算层比较。
2. **派生不洗上游**。上游 `pending`，派生算得再对也还是 `pending`；上游被隔离，派生跟着隔离。
   想让 delta 晋级，得去给上游补核验记录，不是改 delta。
3. **平台返回值只算 `source`**。「平台返回过这个分数」不等于「我们独立复算过」——
   `computation` 只能由 `build_ledger` 按 `expression` 重算得到。所以真实项目的
   `t1.city_monthly.delta` 算得出 `0.392` 却仍是 `pending`，这是**正确结局**，不是 bug。
4. **百分点是派生量，不是显示单位**。两个比例之差要走 `pp_diff` 得到 `percentage_point`，
   不能把 `diff` 的结果标成百分点，也不能给它声明 `percent_N` 视图。
5. **真实 CSV 开头常有 `#` 说明行**。不在 `source.read_options.comment_prefix` 里声明，
   就会把注释当表头，整张表读成一列。
6. **不要手改 `evidence/ledger.json`**。它是产物；改了它 `check_ledger` 会从三个方向同时报。
   要改值就改 `ledger_spec.json` 再 `build_ledger.py`。
7. **隔离要写理由**。`quarantine_reason` 是给审稿人和未来的自己看的，写清楚「哪一折、哪一列、
   复核日期、复现不出什么」。
