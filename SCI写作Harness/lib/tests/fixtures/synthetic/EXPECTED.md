# SYNTHETIC 夹具的期望值（`decimal.Decimal` 实算）

> 算法：`getcontext().prec = 50`，逐行 `|actual − pred| / |actual|` 求和后除以行数；
> 量化 `Decimal("0.0001")`（precision 4），舍入 **ROUND_HALF_EVEN**。
> **先算后舍**：派生量一律从上游的**未量化原值**算起，只在最后量化一次。

## 数据

```
day,actual,pred_baseline,pred_current
1,100,110,104
2,200,190,196
3,150,165,153
4,120,108,118
```

逐行绝对百分比误差：

| day | baseline | current |
|---:|---|---|
| 1 | 10/100 = 0.1 | 4/100 = 0.04 |
| 2 | 10/200 = 0.05 | 4/200 = 0.02 |
| 3 | 15/150 = 0.1 | 3/150 = 0.02 |
| 4 | 12/120 = 0.1 | 2/120 = 0.016666666666666666666666666666666666666666666666667 |

## 四个期望值（precision 4，ROUND_HALF_EVEN）

| 键 | 未量化原值 | **期望值（q4）** | value_kind |
|---|---|---|---|
| `syn.mape.baseline` | `0.0875` | **`0.0875`** | ratio |
| `syn.mape.current` | `0.024166666666666666666666666666666666666666666666667` | **`0.0242`** | ratio |
| `syn.mape.delta` = `diff(current, baseline)` | `-0.063333333333333333333333333333333333333333333333333` | **`-0.0633`** | ratio |
| `syn.mape.pp` = `pp_diff(current, baseline)` | `-6.3333333333333333333333333333333333333333333333333` | **`-6.3333`** | percentage_point |

`syn.rows` = `4`（count，precision 0）——`nrows(file)` 数的是**数据行数**（不含表头，
也不含被 `read_options.comment_prefix` 跳过的说明行），不是 `day` 列的最后一个值。

## 视图

| 宏 | 期望渲染 |
|---|---|
| `\EV{syn.mape.baseline}`（default = `decimal_4`） | `0.0875` |
| `\EV[percent_1]{syn.mape.baseline}` | `8.8\%` |
| `\EV{syn.mape.current}` | `0.0242` |
| `\EV[percent_1]{syn.mape.current}` | `2.4\%` |
| `\EVd{syn.mape.delta}`（delta 视图，带符号 + `~单位`） | `-0.0633`（unit 为空串，故无 `~单位` 后缀） |
| `\EV[decimal_2]{syn.mape.pp}` | `-6.33` |
| `\EV[int]{syn.rows}` | `4` |

## 两个必须钉死的口径（D2 实现时按这里来）

1. **`pp_diff` 的标度**：两个 `ratio` 相减后 **×100**，结果 `value_kind = percentage_point`。
   依据：设计稿 §九把「TII 的 8.14% vs 8.26 pp」列为派生计算反例——pp 是**以点为单位**的量。
   若 D2 决定 `pp_diff` 不乘 100（结果 `-0.0633`），本表与 `ledger_spec.json` 的 `allowed_views`
   要同步改，且 `\EV[decimal_2]` 会渲染成 `-0.06`，正文「percentage points」的说法就不对了。
2. **先算后舍**：`pp` 从**未量化**的 `current`/`baseline` 算起 → `-6.3333`。
   若先把上游量化到 4 位再算（`0.0242 − 0.0875`）→ `-6.3300`，**与本表不符**。
   `delta` 两种算法同为 `-0.0633`，区分不出来；**`pp` 是区分这两种实现的唯一一条**，
   所以它同时是「先算后舍」的回归用例。

## 精度反例（用例 4 的一条）

台账写 `0.10049`、实算 `0.10004`：两者显示精度 3 位都是 `0.100`，
但计算层按 `Decimal` 比较 → **判不一致**。显示舍入只在表达层最后校验，不参与计算层比较。
