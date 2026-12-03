# real_t1 夹具（计划 §4.2）——**真实素材的小切片，只读复制**

素材来自验证项目「地市负荷预测」：`../../南网AI智能大赛/初赛技术报告_v2/data/`。
这里的数字**是真的**，和合成夹具严格分开：合成夹具证明正向分支能过，这份证明
「能产生正确的研究缺口并拒绝投稿资格」。

## 素材

| 文件 | 来源 | sha256 |
|---|---|---|
| `evidence/data/six_items.csv` | `six_items.csv` 原样复制（含开头两行 `#` 说明） | `6013c1c4c11ba6c76025dbb7631cf17131e1cbdbdcedae449c5e9452bb356a20` |
| `evidence/data/feature_ablation_t1.csv` | `feature_ablation.csv` 的表头 + 19 条 `T1-*` 行 | `041f638e9e56d2c5a4e2c804506649e09c598f26f5e3487f09f6d8cc20376ee8` |

`six_items.csv` 开头有 `#` 说明行，所以两条来源层条目在 `source.read_options.comment_prefix` 里
声明了 `"#"`；不声明就会把注释当表头。

## 实验登记（切片 2 · 2A，`config/experiments.json`）

| 实验 | 用途 / 评估池 | 说明 |
|---|---|---|
| `E_baseline` / `E_final` | evaluation / `platform_test_2026_02` | six_items 序 5 的基线 / 最终得分；预测起点 2026-01-31（训练区间止于 2026-01-31，测试月 2026-02） |
| `E_T1_01` / `E_T1_01_pre` | evaluation / `platform_test_2026_02` | T1-01 春节 baseline 相位修复的平台提交与其前一版（C2 的证据） |
| `E_T1_04_w_sweep` | **selection** / `platform_test_2026_02` | 按平台读数扫描混合权重 w（T1-04）→ **平台测试月是选型池**，同池实验一律 `independent_test=false` |
| `E_abl_T1_02` / `E_abl_T1_20` | evaluation 平台 / selection 离线折 | 两条隔离键的实验（登记它们，`ledger_experiment_unknown` 才不报） |

反例由测试在 tmp 里变异生成：把 `E_final.independent_test` 改成 true → `pool_tainted_by_selection`。

## 台账条目与期望（原 5 条 + 切片 2 的 C2 独立证据键）

| 键 | 取自 | `original_repr` | 期望状态 |
|---|---|---|---|
| `t1.city_monthly.baseline` | six_items 序=5 / 基线得分 | `18.724` | **pending**（只有 source 记录：「平台返回过此分数」只算 source） |
| `t1.city_monthly.final` | six_items 序=5 / 最终得分 | `19.116` | **pending**（同上） |
| `t1.city_monthly.delta` | `diff(final, baseline)` | — | **pending**（算得对 `0.392`，但按传播序继承上游最差状态） |
| `t1.abl.T1-01.platform_delta` | ablation id=T1-01 / platform_delta_points（`metric_id: total_score`，`E_T1_01` vs `E_T1_01_pre`，`better: higher`，单位「分」，precision 2） | `+0.34` | **pending**（只有 source 记录：平台读数） |
| `t1.abl.T1-02.platform_delta` | ablation id=T1-02 / platform_delta_points | `+0.223` | **quarantined** |
| `t1.abl.T1-20.offline_delta` | ablation id=T1-20 / offline_delta_points | `-0.176` | **quarantined** |

`0.392` 是**评分差**（`value_kind: value`，单位「分」），**不是百分点**——设计稿 §九点名的坑。
`original_repr` `'+0.223'` 带正号，来源层逐字符核对，不做规范化。

## 主张 3 条（测试按需裁剪）

| claim_id | 证据 | 期望 |
|---|---|---|
| `C1` | `t1.city_monthly.delta`（pending） | **gap** `pending:t1.city_monthly.delta` → review 1 / submission 2（用例 2b） |
| `C2` | `t1.abl.T1-01.platform_delta`（pending；切片 2 §3A-A4 给的独立证据键） | **gap** `pending:t1.abl.T1-01.platform_delta` + `scope:C2:…`（缺 computation） |
| `C_bad_q` | `t1.abl.T1-02.platform_delta`（quarantined） | **block** `quarantined_evidence` → 两目标都 2 |
| `C_bad_dangling` | `t1.nope`（不存在） | `check_scoping` 仍 **0**（不查外键）；S2.5 **block** `dangling_evidence_key` → 两目标都 2（用例 2a） |

另外 `check_research_readiness` 固定输出三条待核 gap（`not_implemented:journal_scope`、
`not_implemented:baseline_fairness`、`not_implemented:preflight_review`），
保证 MVP 项目整体 `publication_eligible=false`。

## 注意

- 本夹具**没有** `outline/`、`paper/sections/`：D5 的切片冒烟才把真实键写进最小实验段。
- 复制进来的两份 CSV 是**只读**素材，任何测试都不得改动它们（sha256 是来源层核验的锚）。
