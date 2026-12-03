# SYNTHETIC 夹具（计划 §4.1）

> **SYNTHETIC —— 这里每一个数字都是手工编的，不是任何真实测量。**
> 不得混入真实项目的台账、主张表或正文。所有 label 与 note 都带「合成 / SYNTHETIC」字样，
> 就是为了在任何人误把它当真实素材时当场看见。

用途：跑通**数值正向分支**——证据台账三层核验、派生计算、宏生成、段落断言绑定，
以及由测试在 tmp 目录做的**定点变异**（原件不改）。

## 目录（就是一个最小项目）

```
config/paper.json          TII / regular_paper / initial
config/claims.json         C_syn（method，scopes = source + computation，证据 syn.mape.delta）
config/experiments.json    【切片 2 · 2A】E_base / E_cur：同一 evaluation 池 syn_eval_4days，purpose=evaluation；
                           预测起点 2026-01-01，信息集 2025-12-31；E_cur 的 baseline_id=E_base（check_experiment_protocol 0）
inputs/登记表.json          一件：合成 CSV
evidence/ledger_spec.json  5 条：baseline / current / delta / pp / rows
evidence/data/synthetic_mape.csv
outline/outline.md         一节 experiments，一段 exp.p1，一条断言 a1
outline/assertions.json
outline/assertions.lock.json   **授权源**（sha256 按 assertions.json 的文件字节实算）
paper/sections/experiments.tex 合法片段（期望 check_numbers 两目标都 0）
EXPECTED.md                期望值（Decimal 实算）
```

## 台账 5 条

| 键 | kind / value_kind | 怎么来 | 期望状态 |
|---|---|---|---|
| `syn.mape.baseline` | numeric / ratio | `mape(file, actual, pred_baseline)` | verified |
| `syn.mape.current`  | numeric / ratio | `mape(file, actual, pred_current)` | verified |
| `syn.mape.delta`    | numeric / ratio | `diff(current, baseline)`，`better: lower` → 负数＝改善 | verified |
| `syn.mape.pp`       | numeric / percentage_point | `pp_diff(current, baseline)` | verified |
| `syn.rows`          | numeric / count | `nrows(file)`（计划 §7-6：注册表已补 `nrows`） | verified |

材料指纹：`evidence/data/synthetic_mape.csv` sha256 = `218997666e2f34741ef5f0e5847fb3c7814dbb505efc7c9d438f28212be45115`
授权源指纹：`outline/assertions.json` sha256 = `cbf7f8339aea0f57490514f8d94ce0972fdf6e1664f76e51eed85fda994cd3eb`（即 `assertions.lock.json.sha256`）

`syn.rows` 只在测试里当**未授权键**用（它不在 a1 的 `evidence_keys` 里）。

## 测试要做的变异（都在 tmp 目录做，**不改这里的原件**）

| 变异 | 怎么改 | 期望 |
|---|---|---|
| 裸数字 | 把 `\EV{syn.mape.current}` 换成 `0.0242` | `block naked_number` → 2 |
| 未授权键 | 片段里加 `\EV{syn.rows}` | `block key_not_authorized` → 2 |
| 扩大注释 | 加 `% @keys syn.rows` 再用 `\EV{syn.rows}` | `warn ignored_inline_authorization` + `block key_not_authorized` → 2（用例 21） |
| `pp` 错型 | 把 `syn.mape.pp` 的 `fn` 改成 `diff` | `block value_kind_mismatch` → 2（用例 4） |
| 方向错 | 把 `better` 改成 `higher` 后看 delta 视图的方向词 | `block` 方向词与 `better` 不一致 → 2（用例 4） |
| 未声明视图 | `\EV[percent_9]{syn.mape.current}` | `block` 未声明视图 → 2（用例 4） |
| 混合上游状态 | 删掉 `syn.mape.baseline` 的 `source` 记录 → 它变 pending | `syn.mape.delta` 仍 pending → review 1 / submission 2（用例 22） |
| 精度反例 | 台账值写 `0.10049`、实算 `0.10004` | 计算层判不一致 → 2（显示都是 0.100，不能用显示精度） |

## 两处「夹具与计划不一致」的处理（请 fable 裁决）

1. **`\EV` 的视图写法**。计划 §3.5 的宏定义是 `\newcommand{\EV}[2][default]{… EV@#2@#1 …}`，
   所以可选参数**就是视图名**：`\EV[decimal_4]{键}`。但计划 §4.1 的示例片段与设计稿 §3.2 写的是
   `\EV[view=percent_1]{键}`，那会展开成 `EV@键@view=percent_1`（未定义）。
   本夹具按 §3.5 写成 `\EV[decimal_2]{syn.mape.pp}`。若裁决取另一种，改这一行即可。
2. **`syn.mape.pp` 的授权**。计划 §4.1 给 a1 的 `evidence_keys` 只有 delta/current/baseline，
   但同节给的「合法片段」用了 `syn.mape.pp`。本夹具把 `syn.mape.pp` 补进 a1 的授权键，
   否则这段「合法片段」会被 `key_not_authorized` 拦，正向分支根本跑不出 0。
3. **比较型断言的 experiment_id 判法**。`syn.mape.baseline` 的 `experiment_id` 是 `E_base`，
   而 a1 的 `experiment_id` 是 `E_cur`、`baseline_id` 是 `E_base`。
   `check_numbers` 的 `assertion_mismatch` 应按**集合成员**判
   （键的 `experiment_id` ∈ {断言的 `experiment_id`, `baseline_id`}），不是逐字相等，
   否则任何「A 相对 B」的比较句都无法授权 B 这一端的键。
4. **`syn.rows` 的来源**（计划 §7-6 已裁决，D2 已落实）。注册表补了 `nrows(file) → count`，
   本条从「来源层单值 + 手写 computation 记录」改成**文件计算**条目
   （`source` 只给文件、`expression` 给 `nrows`，`computation` 记录由 `build_ledger` 自动写）。
   值仍是 `4`。⚠ `assets/schemas/$defs.schema.json` 的 `expression.fn` 枚举**还没有** `nrows`
   （D2 不得改 schema），所以 `test_schemas.py` 里这条夹具的校验暂挂 `xfail(strict=True)`，
   待 fable 补进枚举后删标记。
