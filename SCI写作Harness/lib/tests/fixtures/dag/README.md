# dag 夹具（计划 §4.3）——完整 11 阶段，**两槽**全 PASS（切片 2 起 v2；W10-B 起含 S1_5）

用来验**状态传播算法本身**：改一个产物 → 所属阶段及其**下游依赖闭包**（含 `enabled:false` 的
S2/S4/S6/S7/S8）全部 STALE，祖先不动；重生成 `build/claim_locations.json`（唯一的可重建索引）
**不**触发 STALE。**这份夹具不跑闸**——它只喂 `lib/core/state.py` 的指纹与传播逻辑。

## 切片 2 改动（2A）

- `台账/stages.json` 升 **v2**：`{"version": 2, "<S>": {"review": 槽, "submission": 槽}}`，两槽都 PASS，
  `summary.target` = 槽名。指纹按 v2 定义（闭包产物 + 规则输入 + 直接上游同槽结论），但**用去掉
  `rule_inputs` 的阶段表**算（`test_state.py::dag_table()`）：dag 只验产物与 DAG 传播，不该随
  `assets/schemas/*` 或契约的任何改动变红。重算脚本见 2A 回传（按同一口径写回即可）。
- 为 v2 阶段表新增的非 glob 产物补了占位文件：`config/experiments.json`、`config/positioning.md`、
  `figures/figure_spec.json`、`figures/src/make_figures.py`、`figures/figure_manifest.json`、
  `paper/main.tex`、`build/main.log`、`build/compile_record.json`、`build/deps.json`，以及三类审查记录
  `台账/reviews/{preflight_J1,figure_fig1,section_experiments}.json`。
- S2/S4/S6 已启用；「穿过 `enabled:false` 节点」的传播用例改看 S7/S8。

## W10-B 改动（S1_5 文献检索与知识库）

- 阶段表在 S1 与 S2 之间插入 **S1_5**（S2 `depends` += S1_5）：`台账/stages.json` 加 S1_5 两槽 PASS，
  S1_5 及其下游（S2–S8）的指纹按同一口径（`test_state.py::dag_table()`，去掉 `rule_inputs`）重算写回；S0/S1 不变。
- S1_5 的产物占位：`bib/queries.json`、`bib/candidates.json`（空候选）、`bib/kb/k1/{meta.json,abstract.txt,notes.md}`
  （glob `bib/kb/**`）、`bib/kb_index.json`（W10-B 起是第二个可重建索引，不进指纹）。
- 传播：改 `bib/kb/k1/notes.md` → S1_5 及下游；改 `evidence/ledger.json` → S1 及下游（含 S1_5）。

## 内容（切片 1 的原始说明，指纹一节已被上面取代）

- `台账/stages.json`：`阶段表.json` 里 10 个阶段全部 `status: PASS`，`target: review`，`forced: null`，
  `fingerprint: "TBD"`。
  **指纹是占位的**：`fingerprint(stage)` 的定义（sha256 over 排序后的 `(相对路径, 文件 sha256)`，
  覆盖本阶段 products + `depends` 递归闭包的 products，排除 `rebuildable_indexes`，缺失文件记 `MISSING`）
  要到 D4 才实现。D4 实现后用真指纹替掉这 10 个 `"TBD"`，**不要**反过来改算法去迁就占位值。
- 每个 `products` 条目都有文件命中，含四个 glob：
  `evidence/data/*` → `placeholder.csv`；`figures/out/*` → `placeholder.pdf`；
  `paper/sections/*.tex` → `experiments.tex`；`revision/*` → `R1/response.tex`。
- 占位文件内容无意义，只为让指纹有东西可哈希。

## 传播用例（用例 9）

| 改什么 | 期望 STALE 的阶段 | 期望不动 |
|---|---|---|
| `paper/sections/experiments.tex` | S5 及下游 S6/S7/S8 | S0–S4 |
| `evidence/ledger.json` | S1 及下游 S2/S2_5/S3/S4/S5/S6/S7/S8 | S0 |
| `config/claims.json` | S0 及全部下游 | — |
| `outline/assertions.lock.json`（冻结的断言表改一字） | S3 及下游（用例 25） | S0–S2_5 |
| 重生成 `build/claim_locations.json` | **无**（在 `rebuildable_indexes` 白名单里） | 全部 |

注意 `build/claim_locations.json` **不在**本夹具里：它是白名单内的可重建索引，
测试要验「重生成它不触发 STALE」时自行在 tmp 里创建/改写。
