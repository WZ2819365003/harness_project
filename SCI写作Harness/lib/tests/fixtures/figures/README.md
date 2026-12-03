# SYNTHETIC 图表夹具（切片 2 · 2C）

> **SYNTHETIC —— 数字全部由 `evidence/data/synthetic_mape.csv`（同 `fixtures/synthetic/`）手算派生，不是任何真实测量。**

一个最小项目，只为跑通 S3 规格闸与 S4（出图 → 控制器复现 → 机械闸 → 附图复核）。
**pdf / png 不入库**：测试时用 `figure_kit.charts` 在 tmp 副本里现画。

```
config/paper.json                        TII / regular_paper / initial（画像 3.5 / 7.16 in，IEEEtran → Times）
evidence/ledger.json                     手写台账：check_figure_spec 只读 key / status（verified×2、pending×1、quarantined×1）
evidence/data/synthetic_mape.csv         原始合成数据（day, actual, pred_baseline, pred_current）
evidence/data/synthetic_ape_daily.csv    派生：逐日 APE(%) = |actual − pred| / actual × 100（宽表）
evidence/data/synthetic_ape_long.csv     派生：同上的长表（day, model, ape）
figures/figure_spec.json                 两张合法图（见下）
codex_script/make_figures.py             模拟 Codex 按任务书写出的出图脚本（测试预放进 figures/work/src/）
```

| 图 | kind | 数据 / 变换 | 系列 |
|---|---|---|---|
| `fig_ablation` | bar | `synthetic_ape_long.csv`；`aggregate: mean(ape) by model`，`sort: ape desc` | `Baseline`（baseline，`ape \| model == baseline`，8.75）、`Current`（proposed，`ape \| model == current`，2.41666675） |
| `fig_trend` | line | `synthetic_ape_daily.csv`；无变换 | `Baseline`（baseline，`ape_baseline`：10, 5, 10, 10）、`Current`（proposed，`ape_current`：4, 2, 2, 1.666667） |

派生值手算：day 1–4 的 APE_baseline = 10/100、10/200、15/150、12/120 → 10.0、5.0、10.0、10.0（%）；
APE_current = 4/100、4/200、3/150、2/120 → 4.0、2.0、2.0、1.666667（%，四舍五入到 6 位小数）。

测试做的变异（都在 tmp 副本上）：4.0 in 宽、6 pt 字、栅格化坐标轴 / 图例 / 色条、描边特效文字、照片 300 / 150 dpi、
热力图、覆盖无理由 / 未声明、系列列对调、多画系列、裸画线、误差带与规格口径不符、产物 / 数据 / 脚本 / 规格事后改动、
复现不一致、证据副本被改、重画预算用尽、复核 pass / needs_fix / rc2 / 项不符 / 调用期间输入变化。
