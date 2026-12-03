# SCI 写作 Harness · MVP 实施计划（切片 1）

> 日期 2026-09-22 ｜ 规划与验收 fable 5.1 ｜ 执行 opus5（每个任务一个冷启动子代理）｜ 实施后审查 Codex
> **Spec：** `docs/superpowers/specs/2026-09-22-SCI写作Harness-design.md`（v4，实施基线）。本计划只覆盖 spec §十四 的 MVP 切片；spec 与本计划冲突时以 spec 为准并在本计划记录。
> 执行者须知：本计划就是任务卡的单一真源；**不得自行增删阶段、放松闸、改契约**。每个任务的交付固定四件：代码 + 测试 + 契约/schema 更新 + skill 文档更新，缺一不算完成。不使用 superpowers 流程。

## 0. 目标

跑通「小证据集导入 → 数值宏生成 → 段落断言绑定检查 → 两目标放行判定」四件事，并用验证项目（地市负荷预测）的真实素材证明：**能产生正确的研究缺口并拒绝投稿资格**；用合成夹具证明数值正向分支能通过。MVP 结束时项目整体 `publication_eligible=false`（未实现的必要检查保持待核）。

不做：Codex 调用、图表、文献联网、编译出件、签署发布、钩子。

## 1. 环境（必须写进 `README.md` 与 `requirements.lock.md`）

| 件 | 版本/来源 | 用途 | MVP 是否用到 |
|---|---|---|---|
| macOS + zsh | Darwin 25.6 | 宿主 | 是 |
| `uv` | 0.9.25（`~/.local/bin/uv`） | Python 环境；一律 `uv run --python 3.12 --with-requirements requirements.txt python …` | 是 |
| Python | 3.12（uv 管理，系统 3.9 不用） | 全部脚本 | 是 |
| `requirements.txt` | `jsonschema>=4.23`, `pytest>=8` （MVP）；`pandas>=2.2`, `numpy>=2.0`, `matplotlib>=3.8`, `pypdf`, `pdfplumber`, `requests`, `bibtexparser`, `pylatexenc`, `sympy`（后续切片，先写进去） | | 部分 |
| poppler | `/opt/homebrew/bin/pdftotext` 等（已装） | 后续 pdf_kit | 否 |
| tectonic | `brew install tectonic`（版本以 `tectonic --version` 实测写入 lock） | LaTeX 编译 | 否（S6 切片） |
| `sandbox-exec` | `/usr/bin/sandbox-exec`（macOS 自带） | 受限重编译 | 否 |
| Codex CLI | 0.155.1，`gpt-6-astra`，`CODEX_HOME=~/.codex` | 独立复核、画图 | 否 |
| LibreOffice | `/opt/homebrew/bin/soffice` | 后续可选 | 否 |
| Node | v24（nvm） | 后续可选 | 否 |

`requirements.lock.md` 记录上表实测版本与日期；`README.md` 有「环境」一节照抄此表并写明一条命令跑测试：

```bash
uv run --python 3.12 --with-requirements requirements.txt python -m pytest lib/tests -q
```

## 2. 全局约束

1. 家族规矩：顶层 `README.md / VERSION / package.json / requirements.txt / requirements.lock.md / .current_project / .gitignore` + `skills/ lib/ assets/ docs/ projects/ logs/`；根目录不散放文件。`package.json` 只放中文脚本名（`新建项目 / 状态 / 阶段 / 测试`），不引入 node 依赖。
2. `projects/` 与 `案例/` 入 `.gitignore`；`lib/tests/fixtures/` 入库。
3. 所有 `check_*.py`：**只读**；入口 `main()` 外包 `try/except → 打印 error 结果 → sys.exit(2)`；退出码只经 `protocol.exit_code()`。所有 `build_*.py` 与 runner 才写产物。
4. 路径只经 `lib/core/paths.py`；脚本不得自拼 `projects/...`。
5. 每个闸一正一反测试 + `test_gate_protocol.py`（坏输入 → 2）。测试用固定夹具，不依赖网络、不依赖 `.current_project`（用 `SCI_PROJECT` 指向 tmp 目录）。
6. 数值一律 `decimal.Decimal`，不用 float 比较。
7. 中文文档、英文代码标识符；脚本 `--help` 用中文。
8. 每个任务完成后子代理**回传**：改了哪些文件、`pytest` 输出最后 10 行、未完成项与原因。不自评「完成」。

## 3. 契约（实施前已定，执行者照写）

### 3.1 `lib/core/protocol.py`

```python
Severity = Literal["block", "warn", "gap"]
@dataclass class Finding: file: str; line: int; rule: str; severity: Severity; message: str; extra: dict = {}
@dataclass class Gap: gap_id: str; blocked_claims: list[str]; closing_condition: str; owner: str; status: Literal["open","closed"]
@dataclass class GateResult:
    target: Literal["review","submission"]; execution_status: Literal["ok","error"]
    publication_eligible: bool; findings: list[Finding]; gaps: list[Gap]
    def to_json(self) -> dict
def exit_code(result: GateResult, target: str) -> int
```

`exit_code` 真值表（spec §1.1）：`execution_status=="error"` → 2；任一 `block` → 2；任一 `gap`（或 `gaps` 非空）→ review 1 / submission 2；任一 `warn` → 1；否则 0。`publication_eligible` = 无 block、无 gap、无 error。**这是唯一实现**，`test_protocol.py` 逐行断言真值表。

CLI 约定（所有 `check_*` / `build_*`）：`--target review|submission`（缺省 review）、`--json`（输出完整 `GateResult` JSON 到 stdout）、缺省人类可读：每条 `文件:行: [rule] severity message`，末行 `RESULT target=… status=… eligible=… block=N gap=N warn=N`。

### 3.2 `lib/core/paths.py`

`HARNESS_ROOT = Path(__file__).resolve().parents[2]`。`DATA_ROOT`：环境变量 `SCI_PROJECT`（绝对路径或相对 `HARNESS_ROOT`）优先，否则读 `.current_project`；不存在/指向不存在目录/不是项目（缺 `config/`）→ `ProjectPointerError`（硬报错，不回落）。`P = project_paths()` 返回 dict：`config, inputs, evidence, evidence_data, outline, paper, sections, build, ledger_dir(台账), output(输出)`。

### 3.3 `assets/contracts/阶段表.json` 与 `lib/core/state.py`

```json
{"version": 1,
 "rebuildable_indexes": ["build/claim_locations.json"],
 "stages": [
  {"id":"S0","name":"立项","enabled":true,"depends":[],"products":["config/paper.json","config/claims.json","inputs/登记表.json"],"gates":["check_scoping.py"]},
  {"id":"S1","name":"证据导入与核验","enabled":true,"depends":["S0"],"products":["evidence/ledger_spec.json","evidence/ledger.json","evidence/data/*","config/method_facts.json","paper/evidence.tex"],"gates":["check_ledger.py"]},
  {"id":"S2","name":"文献与定位","enabled":false,"depends":["S1"],"products":["paper/refs.bib","bib/verification.json"],"gates":[]},
  {"id":"S2_5","name":"研究准入","enabled":true,"depends":["S1","S2"],"soft_depends":["S2"],"products":["config/claims.lock.json"],"gates":["check_research_readiness.py"]},
  {"id":"S3","name":"大纲与断言","enabled":true,"depends":["S2_5"],"products":["outline/outline.md","outline/assertions.json","outline/assertions.lock.json"],"gates":["check_outline.py"]},
  {"id":"S4","name":"分析图表","enabled":false,"depends":["S3"],"products":["figures/out/*"],"gates":[]},
  {"id":"S5","name":"逐节撰写","enabled":true,"depends":["S3","S4"],"soft_depends":["S4"],"products":["paper/sections/*.tex"],"gates":["check_numbers.py"]},
  {"id":"S6","name":"拼装与编译","enabled":false,"depends":["S5"],"products":["build/paper.pdf"],"gates":[]},
  {"id":"S7","name":"终审与交付","enabled":false,"depends":["S6"],"products":["输出/验收报告.md"],"gates":[]},
  {"id":"S8","name":"返修","enabled":false,"depends":["S7"],"products":["revision/*"],"gates":[]}
 ]}
```

`soft_depends`：MVP 里未实施的上游（`enabled:false`）不阻断下游进入，但记 `warn` `upstream_not_implemented`。状态文件 `台账/stages.json`：`{stage_id: {status, fingerprint, target, updated_at, forced: {reason}|null}}`。

`fingerprint(stage)` = sha256 over 排序后的 `(相对路径, 文件 sha256)`，覆盖：本阶段 `products` + 所有 `depends`（递归闭包）的 `products`，**排除** `rebuildable_indexes`；缺失文件记 `MISSING`。`status()`：对每个 PASS 阶段重算指纹，不一致 → 该阶段 STALE，并把其**下游闭包**（含 `enabled:false` 节点）全部标 STALE（若原为 PASS）。`run(stage, target)`：硬上游（`depends` − `soft_depends`）必须 PASS；依次跑 `gates`（子进程，`--target --json`，`SCI_PROJECT` 透传），取最坏码；0/1 → PASS（1 记 warn 列表），2 → FAIL；成功后写指纹。`--force --reason "…"` 允许越过上游未 PASS，记 `forced`。`enabled:false` 的阶段 `run` → 打印「未实施」退 2。

### 3.4 证据台账

**输入** `evidence/ledger_spec.json`（人/opus 声明，schema `ledger_spec`）：

```jsonc
{"entries": [
 {"key": "t1.city_monthly.baseline", "kind": "numeric", "value_kind": "value", "unit": "分",
  "source": {"path": "data/six_items.csv", "selector": {"row": {"序": "5"}, "col": "基线得分"}},
  "metric_id": "city_monthly_score", "experiment_id": "E_baseline", "better": "higher",
  "allowed_views": ["decimal_3"], "precision": 3,
  "verification_records": [{"who": "fable", "when": "2026-09-22", "scope": "source", "material_sha256": "<sha of six_items.csv>", "note": "平台返回值，非独立评估"}]},
 {"key": "t1.city_monthly.delta", "kind": "numeric", "value_kind": "value", "unit": "分",
  "metric_id": "city_monthly_score", "experiment_id": "E_final", "baseline_id": "E_baseline", "better": "higher",
  "derived_from": ["t1.city_monthly.final", "t1.city_monthly.baseline"],
  "expression": {"fn": "diff", "args": {"a": "key:t1.city_monthly.final", "b": "key:t1.city_monthly.baseline"}},
  "allowed_views": ["decimal_3"], "precision": 3},
 {"key": "t1.abl.T1-02.platform_delta", "kind": "numeric", "status": "quarantined", "quarantine_reason": "部分离线对照不可复现（CSV mechanism_note 09-13 复核）", "...": "..."}
]}
```

**输出** `evidence/ledger.json`（schema `ledger`）：每条补 `raw_value`（Decimal 字符串）、`original_repr`、`source.sha256`、`status`、`computed_by`、`verification_records`（含 `build_ledger` 自动写入的 `computation` 记录）。

**表达式注册表** `lib/evidence_kit/metrics.py`（纯函数，Decimal）：`diff(a,b)=a-b`；`rel_change(a,b)=(a-b)/b`（value_kind 必须为 `ratio`）；`pp_diff(a,b)` 两个 `ratio|percent` 之差 → `percentage_point`；`ratio_to_percent(a)` 显示用不入台账；`mape(file, actual_col, pred_col)`（逐行 |a−p|/|a| 均值，返回 `ratio`）；`mean(file, col)`。参数 `key:<key>` 引用台账键，否则字面值/列名。**类型规则**（表达层）：`pp_diff` 只能吃 `ratio|percent`；`percent` 不能由 `diff` 得到；`value_kind` 与 `fn` 不匹配 → block `value_kind_mismatch`。

**状态规则**：声明 `status: quarantined` 的按声明；否则 `verified` 当且仅当 `verification_records` 覆盖 `{source, computation}`；派生条目的 `computation` 由 `build_ledger` 自动记录，`source` 从上游继承；**传播序** `quarantined > pending > verified`（派生状态 = 上游与自身中最差者）。

**精度规则**：来源层比较 `original_repr` 逐字符；计算层用 `Decimal` 按 `precision`（或上游最大 precision）量化后比较，**不用显示舍入**（`0.10004` vs `0.10049` 判不一致）；表达层校验 `allowed_views` 与 `value_kind` 相容（`percent_N` 只允许 `ratio|percent`；`decimal_N` 任意；`int` 只允许 `count`）。

`check_ledger.py`：来源层（文件存在、sha 一致、selector 唯一命中、`original_repr` 一致）→ 计算层（重算每个派生条目）→ 表达层（视图/类型/`better` 存在于有 `baseline_id` 的条目/传播状态正确）。任一 → `block`。`ledger.json` 缺或与 spec 键集不一致 → block `ledger_out_of_date`。

### 3.5 `build_evidence_tex.py` → `paper/evidence.tex`

```tex
\makeatletter
\newcommand{\EV}[2][default]{\@ifundefined{EV@#2@#1}{\PackageError{evidence}{Unknown evidence key/view #2/#1}{}}{\csname EV@#2@#1\endcsname}}
\newcommand{\EVd}[1]{\EV[delta]{#1}}
\expandafter\def\csname EV@t1.city_monthly.baseline@decimal_3\endcsname{18.724}
\expandafter\def\csname EV@t1.city_monthly.baseline@default\endcsname{18.724}
\expandafter\def\csname EV@t1.city_monthly.delta@delta\endcsname{+0.392~分}
\makeatother
```

规则：每个键生成 `default`（= `allowed_views[0]`）与每个允许视图；`decimal_N` 按 `ROUND_HALF_EVEN` 量化；`percent_N` = ratio×100 加 `\%`；带 `baseline_id` 的条目另生成 `delta` 视图（带符号 + `~单位`）。`quarantined` 条目**不生成**任何宏（引用即编译错）。`pending` 条目生成宏但在 `evidence.tex` 顶部注释列出。

### 3.6 大纲、断言与授权源

`outline/outline.md` 格式（markdown）：

```markdown
# Introduction            <!-- section: intro -->
<!-- P: intro.p1 -->
段落要点… [C1]
<!-- P: intro.p4 -->
贡献条目… [C1] [C2]
<!-- A: a_intro_1 | claim=C1 | metric=city_monthly_score | exp=E_final | baseline=E_baseline | keys=t1.city_monthly.delta | relation=difference -->
```

`build_assertions.py` 解析 → `outline/assertions.json`：`{"paragraphs": [{"paragraph_id","section","claims":[…],"assertions":[{assertion_id, claim_id, metric_id, experiment_id, baseline_id, evidence_keys[], relation}]}]}`。合法性（`check_outline.py`，MVP 最小）：`assertion_id` 唯一；`claim_id` 存在于 `claims.json`；`evidence_keys` 存在于台账且非 quarantined；有 `evidence_keys` 的断言 `metric_id/experiment_id` 非空且非 `*`；键的 `metric_id/experiment_id/baseline_id` 与断言一致。`build_assertions.py --freeze` 写 `outline/assertions.lock.json`：`{"sha256": …, "frozen_at": …, "assertions": <副本>}`。**授权源 = lock 文件**。

`build_writing_tasks.py`：按 section 生成 `台账/writing_tasks/<section>.md`（模板 `assets/contracts/任务卡模板.md`）：段落列表、每段的断言（键、`raw_value`、单位、`better`、方向词）、主张表切片、输出规则（只回传 `.tex`，段首 `% @P <paragraph_id>`，断言处 `% @A <assertion_id>`，数字只用 `\EV`，不新增断言）。

### 3.7 `check_numbers.py`（对 `paper/sections/*.tex`）

解析（`lib/tex_kit/parse.py`）：去注释（保留 `% @P`/`% @A` 标记）；识别 `\EV[view]{key}`、`\EVd{key}`、`\cite{}`、`\ref{}`、`\label{}`、`\eqref{}`、`\section*?{}`、`\begin{tabular}{…}`、`\includegraphics[…]{}` 的参数为**豁免区**（D6 附：豁免集合扩展登记 `\citet`/`\citep`（含 `*` 与可选参数）、`\autoref`、`\pageref`、`\subsection`、`\subsubsection`）；其余文本（含数学模式）中的数字 token（正则 `(?<![A-Za-z_\\])[-+]?\d+(?:[.,]\d+)?%?`）→ `block naked_number`。

绑定：`% @P id` 必须在 lock 里存在（否则 `block unknown_paragraph`）；`% @A id` 必须属于该段（否则 `block assertion_not_in_paragraph`）；段内 `\EV` 的键 ⊆ 该段所有断言 `evidence_keys` 之并（否则 `block key_not_authorized`）；被引键在台账里 `quarantined` → `block quarantined_key`；键的 `metric_id/experiment_id/baseline_id` ≠ 所属断言 → `block assertion_mismatch`；`.tex` 中任何形如 `% @keys …`、`% allowed …` 的注释**一律忽略并记 `warn ignored_inline_authorization`**（授权只认 lock）。零个 `.tex` → `block no_sections`。`assertions.lock.json` 缺 → error。`pending` 键 → `gap`（`gap_id = pending:<key>`）。

### 3.8 `check_research_readiness.py`（最小）

输入 `config/claims.json`、`evidence/ledger.json`。对每条主张：`supporting_evidence` 为空 → block `claim_without_evidence`；键不存在 → block `dangling_evidence_key`（完整性错误，两目标都 2）；键 `quarantined` → block `quarantined_evidence`；键 `pending` → gap `pending:<key>`；`required_verification_scopes` ⊄ 该键各 verification_records 的 scope 集 → gap `scope:<claim>:<key>`。另外固定输出三条 `gap`（`status: open, owner: "未实施"`）：`not_implemented:journal_scope`、`not_implemented:baseline_fairness`、`not_implemented:preflight_review`——这是 MVP 的「待核」标记，保证 `publication_eligible=false`。冻结：runner 在 S2_5 PASS 时调 `build_claim_lock.py` 写 `config/claims.lock.json`（sha256 + 时间）；`check_research_readiness` 若发现 lock 存在且与当前 `claims.json` 哈希不一致 → block `claims_changed_after_freeze`（runner 的 STALE 也会触发，双保险）。

### 3.9 `check_scoping.py`

`config/paper.json` 有 `journal/article_type/stage` 且 `assets/journals/<journal>/<article_type>/<stage>.json` 存在（否则 block）；`claims.json` 过 schema（候选，**不查证据键**）；`inputs/登记表.json` 每件有 `path/source/purpose`（否则 block）。`assets/journals/TII/regular_paper/initial.json` 先放最小字段 + `"calibrated": false`。

### 3.10 `harness_start.py` / `harness_run.py`

`harness_start.py --new <名> --journal TII [--article-type regular_paper] [--stage initial] [--no-switch]`：建 `projects/YYYYMMDD_<名>/{inputs,config,evidence/data,outline,paper/sections,build,台账,输出}`，写最小 `config/paper.json`、空 `claims.json`（`{"claims": []}`）、`inputs/登记表.json`（`{"items": []}`）、`台账/stages.json`（全 PENDING）；除非 `--no-switch`，写 `.current_project`。
`harness_run.py status` 表格（阶段/状态/指纹前 8 位/更新时间）；`harness_run.py run <S> --target review|submission [--force --reason …]`；退出码 = 最坏闸码。

## 4. 夹具（`lib/tests/fixtures/`）

### 4.1 `synthetic/`（明确标记 SYNTHETIC，不混入真实项目）

`data/synthetic_mape.csv`：
```
day,actual,pred_baseline,pred_current
1,100,110,104
2,200,190,196
3,150,165,153
4,120,108,118
```
`ledger_spec.json`：`syn.mape.baseline`（fn `mape`，ratio，precision 4，`better: lower`，verification source 记录由 `who: test`）；`syn.mape.current`（同）；`syn.mape.delta`（`diff` current−baseline → 负数 = 改善）；`syn.mape.pp`（`pp_diff`，percentage_point）；`syn.rows`（`count`，4）。预期：`mape_baseline = mean(0.10, 0.05, 0.10, 0.10) = 0.0875`；`mape_current = mean(0.04, 0.02, 0.02, 0.0166…) → 0.0242`（precision 4，`ROUND_HALF_EVEN`，实施时以 Decimal 实算为准并写进测试常量）；全部 `verified`。
`claims.json`：`C_syn`（method，`required_verification_scopes: ["source","computation"]`，evidence `syn.mape.delta`）。
`outline.md` + `assertions.json` + lock：一段 `exp.p1` 带断言 `a1`（metric `mape`, exp `E_cur`, baseline `E_base`, keys `syn.mape.delta, syn.mape.current, syn.mape.baseline`, relation `comparison`）。
`sections/experiments.tex` 合法片段：
```tex
% @P exp.p1
% @A a1
The current model reduces MAPE from \EV{syn.mape.baseline} to \EV{syn.mape.current} (\EVd{syn.mape.delta}), a change of \EV[view=percent_1]{syn.mape.pp}~percentage points.
```
变异版本由测试在 tmp 目录生成：裸数字（把 `\EV{syn.mape.current}` 换成 `0.0242`）、未授权键（加 `\EV{syn.rows}`）、扩大注释（加 `% @keys syn.rows` 再用 `\EV{syn.rows}`）、`percent` 与 `pp` 错型（spec 里把 `syn.mape.pp` 的 fn 改成 `diff`）、方向错（`better` 改 `higher` 后 delta 视图方向词）、未声明视图（`\EV[view=percent_9]`）、混合上游状态（把 `syn.mape.baseline` 的 source 记录删掉 → pending → delta 仍 pending）。

### 4.2 `real_t1/`（真实素材的小切片，只读复制）

`data/six_items.csv`（原样复制）、`data/feature_ablation_t1.csv`（只保留表头 + T1-* 行）。`ledger_spec.json`：`t1.city_monthly.baseline`、`t1.city_monthly.final`（各只有 `source` 记录 → `pending`）、`t1.city_monthly.delta`（diff → 继承 pending；期望 `0.392`）、`t1.abl.T1-02.platform_delta`（quarantined）、`t1.abl.T1-20.offline_delta`（quarantined）。`claims.json`：`C1`（evidence `t1.city_monthly.delta`，scopes `source,computation`）→ gap；`C_bad_q`（evidence `t1.abl.T1-02.platform_delta`）→ block；`C_bad_dangling`（evidence `t1.nope`）→ block（2a 用）。测试按需裁剪主张集。

### 4.3 `dag/`：完整 10 阶段的 `台账/stages.json` 全 PASS + 产物文件，用于状态传播单元测试（不跑闸）。

## 5. 任务

### D1 · 骨架、契约、schema、夹具、映射表（opus）
- [ ] 顶层文件 + 目录；`.gitignore`；`package.json` 中文脚本；`README.md`（含 §1 环境表与测试命令）；`requirements.txt`；`requirements.lock.md`（实测版本）；`VERSION`（0.1.0，写变更）
- [ ] `assets/contracts/{阶段表.json, 闸协议.md(逐字复制 ../数据挖掘harness 的), 任务卡模板.md}`；`assets/journals/TII/regular_paper/initial.json`
- [ ] `assets/schemas/{$defs, gate_result, ledger_spec, ledger, claims, method_facts, assertions, gaps}.schema.json`（Draft 2020-12）
- [ ] `lib/core/{__init__, protocol.py, paths.py}` + `lib/tests/test_protocol.py`（真值表逐行）、`test_paths.py`（env 优先、坏指针报错）
- [ ] 夹具 §4.1–4.3 全部落盘（合成 CSV、spec、claims、outline、assertions、tex）
- [ ] `docs/superpowers/plans/2026-09-22-用例映射表.md`：§十 用例 2a/2b/3/4/9/13/18/21/22/25/20 → 入口脚本 → 输入夹具 → 预期退出码与 rule
- [ ] `skills/论文总纲/SKILL.md`（路由 + 铁律 + 目录地图 + 一轮命令）
- 验收（fable）：`pytest` 绿；schema 能校验夹具；映射表每行可追溯

### D2 · 台账、派生计算、状态传播、宏（opus，依赖 D1）
- [ ] `lib/evidence_kit/{metrics.py, ledger.py}`；`build_ledger.py`；`check_ledger.py`；`build_evidence_tex.py`
- [ ] 测试：合成正向全 verified；`0.10004 vs 0.10049` 计算层不一致；`pp_diff` 错型；`percent_9` 未声明视图；混合上游 → 派生 pending（用例 22）；quarantined 不生成宏；sha 变更 → 来源层 block；`test_gate_protocol` 加 `check_ledger`
- [ ] `skills/证据台账/SKILL.md`
- 验收：用例 4、22 通过；真实切片 delta=0.392 且 pending

### D3 · 断言、任务卡、`check_numbers`（opus，依赖 D2）
- [ ] `lib/tex_kit/parse.py`；`build_assertions.py`（含 `--freeze`）；`check_outline.py`（最小）；`build_writing_tasks.py`；`check_numbers.py`
- [ ] 测试：合法片段 0；裸数字/未授权键/扩大注释/错段/quarantined 键 → 2；pending 键 → review 1 / submission 2；零 `.tex` → 2；lock 缺 → error 2；用例 3、13、21
- [ ] `skills/逐节撰写/SKILL.md`（断言绑定规则 + 任务卡用法）
- 验收：用例 3、13、21 通过

### D4 · runner、目标映射、状态持久化与失效传播（opus，依赖 D1；可与 D2/D3 并行）
- [ ] `lib/core/state.py`；`harness_start.py`；`harness_run.py`；`check_scoping.py`；`check_research_readiness.py`；`build_claim_lock.py`
- [ ] 测试：用例 1、2a、2b、9（最小 DAG 节点 + `dag/` 夹具完整传播）、18（claims 冻结子项）、25（assertions 冻结子项）；`enabled:false` 阶段 run → 2；`--force --reason` 留痕
- [ ] `skills/立项/SKILL.md`、`skills/研究准入/SKILL.md`
- 验收：用例 1、2a、2b、9、18、25 通过

### D5 · 正反用例、切片冒烟、Codex 审查（opus 跑，fable 验，Codex 审）
- [ ] 建真实验证项目 `projects/20260922_城市负荷预测/`（`harness_start`），导入 §4.2 素材，跑 S0→S1→S2_5（review：1 + gaps 非空；submission：2）→S3→S5（合成片段改用真实键的最小实验段）
- [ ] `pytest` 全绿；用例映射表逐行勾选并附实际输出
- [ ] `docs/验收_v0.1.md`（fable 写）；Codex 对实现做一次审查（`codex exec` read-only，输出入 `docs/codex审查/实施_第1轮_*.md`）
- 验收：MVP 项目 `publication_eligible=false` 且缺口内容正确；合成夹具正向分支通过

## 6. 不做（本切片）
Codex 调用器、图表、文献、编译、签署、钩子、英文文风闸、近似复用闸、匿名与元数据。

## 7. D1 验收与计划修订（fable，2026-09-22）

**D1 验收：通过。** 复验 `pytest` 112 绿；`闸协议.md` 与家族版 diff 为空；`阶段表.json` 与 §3.3 一致；`protocol.py` 的 `publication_eligible` 为派生字段（不接受自报），符合 §1.1。

D1 报的 6 处矛盾逐条裁决，**以下修订覆盖前文对应条款**（D2–D4 照此执行）：

| # | 矛盾 | 裁决 |
|---|---|---|
| 1 | `\EV[view=…]` 与宏定义不符 | **改语法**：可选参数直接是视图名，`\EV[decimal_3]{key}`、`\EV[percent_1]{key}`；无参 = `default`。设计稿 §3.2 同步改。 |
| 2 | 合法片段用了未授权的 `syn.mape.pp` | 采纳 D1 处理（补进 a1 授权键）。 |
| 3 | `percent_N` 与 `percentage_point` 相冲 | `percentage_point` 只允许 `decimal_N` 视图（宏输出如 `-6.33`，正文自己写「percentage points」）；`percent_N` 只允许 `ratio|percent`。 |
| 4 | 比较型断言的 `experiment_id` 判法 | **集合成员规则**：对断言 A 与被引键 K：`K.metric_id == A.metric_id`；若 K 有 `baseline_id`（差值/派生键）则须 `K.experiment_id == A.experiment_id ∧ K.baseline_id == A.baseline_id`；否则 `K.experiment_id ∈ {A.experiment_id, A.baseline_id}`。不满足 → `assertion_mismatch`。 |
| 5 | `pp_diff` 标度与「先算后舍」 | 台账每条存两值：`exact_value`（未量化的 Decimal 字符串；来源条目 = `original_repr` 归一化，计算条目 = 全精度结果）与 `raw_value`（按 `precision` `ROUND_HALF_EVEN` 量化）。**派生计算与 `check_ledger` 重算一律用上游 `exact_value`**；`pp_diff` 的 `exact_value` = `(a−b)×100`。合成夹具期望 `-6.3333`（precision 4）成立。宏视图从 `exact_value` 再量化。 |
| 6 | 无 `count` 函数 | 注册表加 `nrows(file)` → `count`；`syn.rows` 的 spec 由 D2 改为 `expression: {"fn":"nrows","args":{"file":"data/synthetic_mape.csv"}}`（去掉 selector 直读与手写 computation 记录）。 |

schema 扩展（`read_options.comment_prefix`、numeric 第三形态「文件计算」、`claims_lock`、冻结摘要 = 文件字节 sha256）：**全部采纳**。

**规则名定稿**（映射表里的「(提议)」按此回填；D2/D3/D4 只能用这些名字，新增须在本表登记）：

| 脚本 | rule（severity） |
|---|---|
| `check_ledger` | `ledger_out_of_date`(block) `source_missing`(block) `source_sha_mismatch`(block) `selector_no_match`(block) `selector_ambiguous`(block) `original_repr_mismatch`(block) `computation_mismatch`(block) `value_kind_mismatch`(block) `view_not_allowed`(block) `missing_better`(block) `status_propagation_error`(block) `verification_scope_incomplete`(warn) |
| `check_numbers` | `no_sections`(block) `naked_number`(block) `unknown_paragraph`(block) `assertion_not_in_paragraph`(block) `key_not_authorized`(block) `unknown_key`(block) `quarantined_key`(block) `assertion_mismatch`(block) `view_not_allowed`(block) `direction_word_mismatch`(block，正文方向词与台账 `better`×符号不符；D2 回传后登记，D3 实现) `ignored_inline_authorization`(warn) `pending_key`(gap) |
| `check_outline` | `duplicate_assertion_id`(block) `unknown_claim`(block) `unknown_key`(block) `quarantined_key`(block) `wildcard_binding`(block) `assertion_mismatch`(block) |
| `check_research_readiness` | `claim_without_evidence`(block) `dangling_evidence_key`(block) `quarantined_evidence`(block) `claims_changed_after_freeze`(block) `pending_evidence`(gap) `scope_incomplete`(gap) `not_implemented:journal_scope`/`not_implemented:baseline_fairness`/`not_implemented:preflight_review`(gap) |
| `check_scoping` | `missing_journal_profile`(block) `invalid_claims_schema`(block) `invalid_inputs_registry`(block) `profile_uncalibrated`(warn) |
| runner | `upstream_not_implemented`(warn) `stage_not_enabled`(block) `upstream_not_passed`(block) |
| `check_figure_spec`（W8-A 补登记，2026-09-27；其余 5 条 block 规则见 `assets/contracts/图表风格契约.md` §十四） | `figure_count_below_min`(gap：规格行数 < 画像 `figure_count_min`，缺省 8；另出同名 `Gap` 条目) `figure_count_below_target`(warn：< 画像 `figure_count_target`，缺省 10) |
| `review_figures`（W9-2 补登记，2026-09-27；其余规则与增改行见 `assets/contracts/图表风格契约.md` §十四，W9-3 已并入契约 1.2） | `figure_polish_pending:<name>`(warn：有效复核记录 `pass` + `polish`，只有 minor 问题；列出打磨条目) `review_result_invalid`(error 2，`--ingest`：作答不过 `figure_review_result.schema.json`——问题必须带 `severity`——或结论与分级不一致) |
| `check_figure_style`（W9-1 补登记，2026-09-27；其余规则与增改行见 `assets/contracts/图表风格契约.md` §十四、§十六，W9-3 已并入契约 1.2） | `layout_lint_failed`(block：manifest `layout` 有未放行的版式 lint finding——`text_outside_canvas` / `text_overlap` / `legend_over_data` / `text_over_line` / `ticklabel_overlap`，每条一行；或非占位条目缺 `layout` 记录、规则不全、放行依据不在当前规格 `layout_allow`；检查器不重跑 lint) `layout_allow_without_reason`(block：规格 `layout_allow[]` 理由去空白 < 5 字) |
| `draw_figures`（W9-3 补登记，2026-09-27；控制器，不是闸；其余规则见该脚本头注释与契约 §十四） | `draw_selfcheck_missing`(block：Codex 最终消息里本批某张目标图缺 `SELFCHECK <图名> …` 自检行、`viewed` 不是 yes 或 `findings` 不是整数 → 按调用失败处理，整批不同步) `layout_lint_failed`(block：复现 manifest 里该图有未放行的版式 lint 发现 / 缺 `layout` / 规则不全 → 该图不同步，同批其他图照常；与 S4 同名同口径) `only_unknown_figure`(block：`--only` 的图不在规格里) |
| `check_style`（W10-A 补登记，2026-09-27；S5 文风闸，只读，**全部 warn**：review 1 / submission 1；阈值取写作画像 `assets/journals/<J>/<type>/exemplar_profile.json` 的 `thresholds`，缺省见 `lib/style_kit/measure.py`；阶段表登记由 W10-B 统一做） | `abstract_too_long`(warn：摘要词数 > `abstract_words_max`，缺省 250) `hedge_density_high`(warn：摘要 + 正文含限定语的句数 / 千词 > `hedge_per_1000_words_max`，缺省 3.0；清单取画像 `method.hedge_patterns`) `spelling_mixed`(warn：美 / 英变体混用，或体系 ≠ `spelling_system`，缺省 US) `contribution_not_claim`(warn：引言贡献条目最后一个分句是否定 / 免责，免责占比 > `contribution_disclaimer_share_max`（缺省 0），逐条) `refs_too_few`(warn：参考文献数 < `refs_min`，缺省 30) `refs_recent_share_low`(warn：近 `recent_window_years` 年占比 < `refs_recent_share_min`，缺省 0.30) `related_work_listy`(warn：文献段引用 ≥ `related_work_listy_min_cites`（缺省 3）且无比较 / 综合词，逐段)；执行错误（既无 `build/docx/flat.tex` 也无 `paper/sections/*.tex`、画像坏）→ 2 |
| `build_exemplar_profile`（W10-A 补登记，2026-09-27；构建器，不是闸：投稿范例 PDF → 写作画像，只存统计量） | `exemplar_extraction_incomplete`(warn：某篇范例没认出摘要 / 参考文献等，画像照写、人读版可核) |
| `check_kb`（W10-B 补登记，2026-09-27；S1_5 知识库闸，只读、不联网；从 `bib/kb/` 重算，不信任 `bib/kb_index.json`） | `kb_note_missing`(gap：`paper/refs.bib` 某条在知识库里没有笔记（按键或 DOI 找），缺口 `kb_note_missing:<key>`，review 1 / submission 2) `kb_note_incomplete`(gap：笔记缺固定七标题之一或前六节有空的，同一缺口 id) `kb_provenance_missing`(block：meta.json 缺/坏/不过 `kb_meta.schema.json`、缺 source_url/retrieved_on、登记文件缺失或 sha256 不符、目录里有未登记的取回文件) `kb_fulltext_without_license`(block：存了 fulltext.txt 但 `fulltext_allowed` 非 true，或依据不成立——open_license 却非开放许可、user_supplied 却无说明) `kb_quote_too_long`(block：可引句 > 15 词，英文按词、汉字按字) `kb_quote_malformed`(block：可引句行不是 `- "<原句>" (<定位>)`) `bib_recent_share_low`(warn：refs.bib ∪ 知识库其余条目近 5 年占比 < 画像 `thresholds.bib_recent_share_min`→`refs_recent_share_min`，缺省 0.3) `candidates_untriaged`(warn：候选无 triage 或 pending) `queries_invalid`/`candidates_invalid`(block：不过 schema) |
| `search_literature`（W10-B 补登记；工具，不是闸，只在手动运行时联网） | `source_unavailable`(warn：某源某检索式重试后仍失败，或 s2 无 `S2_API_KEY`) `mailto_missing`(warn) `queries_missing`/`queries_invalid`/`source_unknown`/`candidates_invalid`(error 2，一字不写) |
| `build_kb_index` / `kb_cache`（W10-B 补登记；构建器/工具） | `build_kb_index` 无规则（只汇总，确定性，S1_5 `pre_gate_builders`）；`kb_cache`：`kb_cache_refused`/`kb_entry_missing`/`kb_cache_usage`(error 2：没有 DOI、来源/许可有问题、缓存里没有、项目里已有同键目录) |
| `check_outline`（W10-B 补登记） | `gap_statement_missing`(gap：大纲有引言/相关工作节却没有标成空白陈述的段——段 id 末截 `gap` 或段内 `<!-- @GAP -->`；只有实验节的局部大纲不适用) |
| `check_scoping`（W11 补登记，2026-09-28） | `invalid_figure_mode`(block：`config/paper.json` 写了 `figure_mode` 但不是 `script` / `image_model`；缺省 script，契约「图像模型模式」节 §十七) |
| `check_figure_style`（W11 补登记，2026-09-28；契约 §十四、§十七，契约不升版仍 1.2） | `figure_image_model`(gap：manifest 条目 `render: image_model`——`figure_mode: image_model` 下 Codex image_gen 出的位图；只核产物 sha、栏宽、有效分辨率与规格 / 数据 / 提示词绑定，跳过矢量 / 字体 / 文字层 / 实测绘图数据 / lint；缺口 `figure_image_model:<name>`：位图出图，数值与文字由复核核对，投稿前需矢量或 600 dpi 线稿；review 1 / submission 2) `figure_raster_low_dpi`(warn：图像模型图有效分辨率 = PNG 像素宽 / PDF 页框宽 < 300 dpi) |
| `draw_figures`（W11 补登记，2026-09-28；控制器，不是闸；图像模型模式逐图判） | `image_model_code_found`(block：工作区出现新的代码文件 → 整批不同步；PNG 带绘图程序 Software 标记如 Matplotlib → 该图不同步) `image_model_png_invalid`(block：`out/<name>.png` 解不了码、不是 PNG 或长边 < 1024 px → 该图不同步) `image_selfcheck_failed`(block：自检行报 `text_verbatim=no` / `values=bad` / 示意图边数与规格不符 → 该图不同步；缺行仍是 `draw_selfcheck_missing`，图像模型模式下只拒该图) `image_model_kind_unsupported`(block：图像模型模式下 `kind: photo` 不画) |
| `draw_figures`（W11-b 补登记，2026-09-28；控制器，不是闸；图像模型模式） | `image_attempts_exhausted:<name>`(block：该图的图像尝试次数——`figures/selfcheck_history.json` 里该图的条目数，每次 Codex 真起过的画图调用计 1 次、同步了的也算、额度失败不算——已达 `config/paper.json.image_attempt_budget`（缺省 4）→ 该图不画、其余目标照画，message 附历史摘要；与脚本模式的 `redraw_budget_exhausted` 分开计) |
| `check_scoping`（W12 补登记，2026-09-29） | `invalid_figure_ship_policy`(block：`config/paper.json` 写了 `figure_ship_policy` 但不是 `strict` / `ship_with_issues`；缺省 strict) |
| `draw_figures`（W12 补登记，2026-09-29；控制器，不是闸；带问题出件，不调 Codex） | `ship_policy_strict`(block：`figure_ship_policy` 是 strict 时用了 `--accept-best` / `--accept-attempt`) `accept_best_needs_image_model`(block：`figure_mode` 不是 image_model 时用了 `--accept-best`) `accept_best_no_attempt`(block：要接受的图在 `figures/attempts/<name>/` 下没有与自检史对得上的存档 PNG，该图不装、其余照装) `accept_attempt_invalid`(block：`--accept-attempt 图名=k --reason …` 写错——格式、图不在规格或不在这次目标里、没有第 k 次存档、缺理由或去空白后不足 5 字、没配 `--accept-best`——什么都不改) `attempt_import_invalid`(block：`--import-attempts` 的 TSV 某行不合格——列不够、图不在规格、序号不是正整数或超出该图历史条数、文件不在或不是合格 PNG、该次已有不同的存档（不覆盖）——该行不导、其余照导) |
| `check_figure_style` / `review_figures`（W12 补登记，2026-09-29；不改风格契约） | `figure_known_issues`(check_figure_style：manifest 条目 `accepted_with_issues: true`——`draw_figures --accept-best` 带已知问题接受的图——`figure_ship_policy: ship_with_issues` 下 gap，缺口 `figure_known_issues:<name>`，review 1 / submission 2；strict 下 block) `figure_known_issues:<name>`(review_figures --check：ship_with_issues 下接受图的有效 needs_fix 记录改记这个 gap，不 block；缺记录仍 `figure_review_missing:<name>`；strict 下不变) |
| `build_figure_issue_report`（W12 补登记，2026-09-29；S6 出件构建器，排在 `export_docx` 之后） | 无规则（写 `输出/审阅稿/图问题清单.md` 与 `输出/可编辑稿/图问题清单.md`，退 0；规格 / manifest 坏 → 执行错误 2） |
| `bib_confirm` / `check_bib`（W10-B 补登记） | `bib_confirm`：`kb_support_unknown`(error 2：确认文件「知识库: <key> <定位>」指向的笔记或可引句不存在，一字不写)；`check_bib`：`kb_support_unbacked`(block：`claims_supported[].support_from_kb` 指向的笔记没了、那一句没了或 `quote_sha256` 不符；与确认文件不一致仍报 `manual_record_unbacked`) |
| `check_kb` / `check_bib` / `bib_confirm`（W10-D 补登记，2026-09-27；`support_from_kb.quote` 必填、可引句逐字核） | `check_kb`：`kb_quote_mismatch`(block：笔记「可引句」在存档 `abstract.txt`/`fulltext.txt` 里找不到——逐字，只放宽空白；存了全文对摘要 ∪ 全文核，只存摘要的只核定位为 `abstract`/`摘要` 的句子；无存档原文可核的不报)；`check_bib`：`kb_quote_mismatch`(block：`support_from_kb` 缺 `quote` 或 `quote_sha256`、`quote` 与 `quote_sha256` 不符、`quote` > 15 词；schema 的缺字段并进这一条)；`bib_confirm --backfill-quotes`：`kb_quote_unfilled`(warn：按 `quote_sha256` 在笔记里找不回原句的旧记录，原样留着) |

**并行约束（D2 与 D4 同时进行）**：两者都不得改 `README.md`、`VERSION`、`requirements.lock.md`、用例映射表、`protocol.py`、`paths.py`、schema（需要改 schema 的在回传里提，由 fable 改）；`conftest.py` 只能追加各自前缀的夹具函数（`d2_*`/`d4_*`）；D4 的 `check_research_readiness` 测试用手写的 `ledger.json` 夹具（过 `ledger.schema.json`），不依赖 D2 的 `build_ledger`。

## 8. D2 / D4 验收与裁决（fable，2026-09-22）

**D2 验收：通过。** 复验 202 绿（D1+D2 文件）；schema 已补（`$defs.expression.fn` 加 `nrows`；`ledger.schema` 加 `exact_value`；`original_repr` 只在有 `selector` 时必填）；xfail 标记已删；`direction_word_mismatch` 登记为 `check_numbers` 规则（D3 实现）。
**D4 验收：通过。** 复验 331 绿；real_t1 以 review 跑到 S2_5 产出 4 条缺口且 submission 退 2，符合 §0 目标。

D4 七点裁决：

| # | 裁决 |
|---|---|
| 1 `calibrated:false` → S0 退 1 | **维持**：`profile_uncalibrated` 是 warn（设计稿 §3.4「review 提示」）。映射表 2a-1 / 20-2 的预期改为 **1/1**；画像核定后自然回到 0 |
| 2 新规则 | 登记：runner `gate_missing`(block) `gate_output_invalid`(block)；`build_claim_lock` `claims_already_frozen`(warn) |
| 3 一名两级 | **改名**：`--force` 时记 `upstream_forced`(warn)，`upstream_not_passed` 只做 block（fable 已改 `state.py` 与测试） |
| 4 缺口双计 | fable 改 `protocol.format_human`：`gap=len(gaps)`，另显示 `gapfind=count("gap")`。**约定**：研究缺口以 `Gap` 条目为唯一计数；同一缺口可以另出一条 `severity=gap` 的 Finding 用于定位（可选） |
| 5 缺口按阶段 | **维持** `extra.stage` 打标 + runner 按阶段合并（不整份覆盖）；不改 schema |
| 6 stages schema | fable 已加 `assets/schemas/stages.schema.json`；D5 加一条测试：`harness_start` 与 `run` 之后的 `stages.json` 过 schema |
| 7 产物缺失可 PASS | 登记新规则 runner `product_missing`(block)：**非 glob** 的声明产物在闸全过后仍不存在 → 阶段 FAIL。D5 实现，并让真实项目冒烟先跑 `build_evidence_tex.py` 与写最小 `config/method_facts.json`（`{"facts": []}` 过 schema）再 run S1 |

并行事故（D2 覆盖 `test_gate_protocol.py`）：已核对文件含 `GATES` 与 `D4_GATES` 两段、331 绿；教训登记：**同一文件禁止两个并行任务各自新建**，D3 起新测试文件一律带任务前缀（`test_d3_*.py`）。

D3 补充交付：`lib/scripts/build_claim_index.py`（扫 `paper/sections/*.tex` 的 `% @P`，经 lock 里的断言→`claim_id`，写 `build/claim_locations.json`：`{claim_id: [{section, paragraph_id, file, line}]}`；由 runner 在 S5 PASS 后调用，D5 接线）；`check_outline` 规则加 `assertions_changed_after_freeze`(block)。

## 9. D3 验收与裁决（fable，2026-09-22）

**D3 验收：通过。** 复验 483 绿；合成合法片段 0；用例 21 实跑：`% @keys` 注释 → `ignored_inline_authorization`(warn) + `key_not_authorized`(block)，退 2。

| # | 裁决 |
|---|---|
| 1 `wildcard_binding` vs schema | **维持 D3 做法**：`check_outline` 对 `assertions.json` 不先做 schema 校验（结构由 `build_assertions` 落盘前把关；手改坏了则闸抛异常归一为 error 2，仍 fail-loud），`wildcard_binding` 保留在定稿表 |
| 2 映射表 4-3 / 4-6 | D5 回填（`test_d3_check_numbers.py::test_undeclared_view_blocks` / `::test_direction_word_agrees_with_better` / `::test_direction_word_mismatch_blocks`） |
| 3 任务卡模板 | 维持 7 列；`pending` 用表下提示行 |
| 4 夹具修复（`outline.md` 补 pp 与 note） | 采纳；错的一方确是 `outline.md` |
| 5 `--freeze` 不重新解析大纲 | **采纳为口径**：冻的是审定后的磁盘副本；写进 `skills/逐节撰写` 与 `研究准入`（已在 SKILL 里） |

新规则登记：`build_assertions` `assertions_already_frozen`(warn)；`build_writing_tasks` `claims_not_frozen`(warn)。

**D5 任务清单（在 §5 D5 基础上补充）**：
1. runner 接线：S5 PASS 后调 `build_claim_index.py`；实现 `product_missing`(block)（§8-7，非 glob 产物缺失 → 阶段 FAIL）；`stages.json` 过 `stages.schema.json` 的测试。
2. 真实项目 `projects/20260922_城市负荷预测/`：`harness_start --new`；导入 `real_t1` 素材（`six_items.csv`、`feature_ablation_t1.csv`、`ledger_spec.json`、`claims.json` 只留 C1 与一条真实的 C2 候选、`inputs/登记表.json` 指向南网原始路径）；写最小 `config/method_facts.json`；`build_ledger` → `build_evidence_tex` → run S0（预期 1：`profile_uncalibrated`）→ S1（0）→ S2_5 review（1，`gaps.json` 含 `pending:t1.city_monthly.delta` + 3 条 `not_implemented`）→ S2_5 submission（2）→ 写最小 `outline/outline.md`（一段实验段，断言引 `t1.city_monthly.delta/final/baseline`）→ `build_assertions --freeze` → run S3（预期 review 1：pending 键 gap）→ 写一段真实 `paper/sections/experiments.tex`（只用 `\EV`）→ run S5 review（1）/ submission（2）→ `build/claim_locations.json` 存在 → `status` 表格原样贴回。
3. 合成项目同样走 S0→S1→S2_5→S3→S5，全部 review 0/1（只有 `profile_uncalibrated` 的 1 与 3 条 `not_implemented` 缺口）。
4. 用例映射表：逐行勾选 `- [x]` 并在行尾附实际 rule 与退出码；未覆盖的行写明原因。
5. README「一轮命令」按实际脚本更新；`VERSION` 0.1.0 变更记录补全；`package.json` 中文脚本名指向真实入口。
6. 回传：两个项目的 `status` 表、真实项目 `gaps.json`、`pytest` 尾 10 行、映射表未勾选行清单。

## 10. D5 验收与裁决（fable，2026-09-22）

**D5 验收：通过。** 复验 501 绿 + 2 skip（skip 已由 fable 删除：`test_paths.py` 两条依赖本机指针的用例，等价覆盖在 `test_d5_pointer.py`）；真实项目 S0→S5 退出码逐步与预期一致，`gaps.json` 含 `pending:t1.city_monthly.delta` 与 3 条 `not_implemented`，submission 在 S2_5/S5 退 2；合成项目 review 全 0/1；映射表 74 行全勾。

| # | 裁决 |
|---|---|
| 6-1 stages schema | 加可选 `stale_reason`（fable 已改）；`warnings` 保留为可选 |
| 6-2 后置构建器失败无规则 | 登记 runner `builder_failed`(block，rc==2 → 阶段 FAIL) 与 `builder_warned`(warn，rc==1，如 `claims_already_frozen`)；fable 改 `state.py` |
| 6-3 `gaps.json` 跨阶段重复 | 维持按阶段打标；`输出/证据缺口清单.md` 生成规则（切片 2）：按 `gap_id` 分组、列出出现阶段、`closing_condition`/`owner` 取**最早阶段**（S2_5 为研究缺口的权威来源）。`owner` 文案统一：`pending:*` → `研究团队（证据核验）`，`not_implemented:*` → `未实施` —— 切片 2 改三处闸 |
| 6-4 submission 探针复位 | 采纳，已写进 README；**设计漂移登记**：设计稿 §1.1 两个独立状态，MVP 只有单状态 + `target` 字段。切片 2：`stages.json` 每阶段记 `review`/`submission` 两个状态 |
| 6-5-1/2 任务卡预期措辞 | 任务卡错（漏算 S5 软上游 warn；「submission 起 2」只对有 pending 键的项目成立）。以 D5 实测为准 |
| 6-5-3 行号 | 以 D5 实测为准（`modeling.py:31-46`） |
| 6-5-4 skip | 已删两条 |
| 6-5-5 C2 暂引同一键 | **验收时接受为占位**；切片 2 必须给 C2 独立证据键（候选 `T1-01` 春节 baseline 相位修复 +0.34 总分，platform-only → pending） |

## 11. D6 · 修复轮（Codex 实施审查第 1 轮 13 条；opus）

裁决见 `docs/codex审查/实施_第1轮_裁决.md`（逐条对应）。**每条问题一条回归测试（先写反例确认它当前假绿，再修到红转绿）**，测试文件 `test_d6_*.py`。

| # | 文件 | 改法 | 新规则 |
|---|---|---|---|
| 1 | `lib/core/state.py`、`harness_run.py` | `stages.json` 每阶段写 `summary{target, block, gap, warn, eligible, gap_ids[], warn_rules[]}`；`run(X, T)`：闭包内上游 `summary.gap>0` → gap `upstream_gap:<S>`；T=submission 且上游 `summary.target!="submission"` → gap `upstream_target_mismatch:<S>`；`publication_eligible` 按闭包汇总 | `upstream_gap`(gap) `upstream_target_mismatch`(gap) |
| 2 | `lib/evidence_kit/ledger.py`、`check_ledger.py` | 以 spec 重建预期条目逐字段比对 ledger.json | `spec_ledger_mismatch`(block) |
| 3 | `ledger.py` | expression 解析出的 `key:` 依赖 == `derived_from`；传播/拓扑用解析依赖 | `dependency_mismatch`(block) |
| 4 | `check_ledger.py`（复用 `build_evidence_tex` 的渲染函数，抽到 `evidence_kit/tex.py`） | `paper/evidence.tex` 存在则逐宏比对 | `evidence_tex_mismatch`(block) |
| 5 | `check_outline.py` | lock 副本 vs 解析内容逐字段一致；语义校验对 lock 副本 | `lock_copy_mismatch`(block) |
| 6 | `ledger.py`、`build_ledger.py`、`check_ledger.py` | 来源路径限定 `evidence/data/` | `source_outside_data_dir`(block) |
| 7 | `check_ledger.py` | ledger.json 完整 schema 校验；numeric 必有双值 | `ledger_schema_invalid`(block) |
| 8 | `check_numbers.py` | 去注释后空正文或无 `% @P` | `empty_section`(block) |
| 9 | `lib/tex_kit/binding.py` | 结构缺失/类型错 → 抛异常（error 2） | — |
| 10 | `evidence_kit/ledger.py`（`valid_verification_records`）、`check_ledger.py`、`check_research_readiness.py` | 只认有效记录；无效记录 block；readiness 缺范围 → `scope_incomplete` gap（已有名） | `invalid_verification_record`(block) |
| 11 | `state.py` | 子进程输出严格过 `gate_result.schema.json` + target 一致；码 ∉{0,1,2} → 2 | `gate_output_invalid`(block，已登记) |
| 12 | `state.py` | 后置构建器与产物检查后无条件 `protocol.exit_code` 重算再取最坏 | — |
| 13 | `evidence_kit/ledger.py`（`allowed_view_names(entry)`）、`check_numbers.py`、`build_evidence_tex.py` | `delta`/`default` 进有效视图集合；两种写法等价测试 | — |
| 附 | `tex_kit/parse.py` 注释、计划 §3.7、映射表 | 登记豁免集合扩展；映射表 503、20-7 措辞 | — |

约束同 §2；不得改 `protocol.py`/`paths.py`/schema/契约（`stages.schema.json` 的 `summary` 字段由 fable 已加）。完成后全量 `pytest` 并回传：改动文件、pytest 尾 10 行、13 条各自的「修前反例退出码 → 修后退出码」表。

## 12. D6 验收与规则登记（fable，2026-09-22）

**D6 验收：通过。** 复验 556 绿；fable 在真实项目副本上复现问题 8（空 `.tex` → `empty_section` 2）与问题 2（篡改台账算式 → `spec_ledger_mismatch` 2）均已拦住。

规则名定稿表补登记：

| 脚本 | rule（severity） |
|---|---|
| `check_ledger` | `spec_ledger_mismatch` `dependency_mismatch` `evidence_tex_mismatch` `source_outside_data_dir` `ledger_schema_invalid` `invalid_verification_record`（均 block）；**`verification_scope_incomplete` 废止**（被 `invalid_verification_record` 取代） |
| `check_outline` | `lock_copy_mismatch`(block) |
| `check_numbers` | `empty_section`(block) |
| runner | `upstream_gap`(gap) `upstream_target_mismatch`(gap) |

schema：`ledger.schema.json` 的 numeric 分支 `then.required` 改为 `["raw_value","exact_value"]`（fable 已改，`test_schemas.py::_minimal_ledger` 随之补 `exact_value`）；`stages.schema.json` 的 `warnings` 保留（与 `summary.warn_rules` 冗余，切片 2 二选一）。

## 13. D7 · 修复轮 2（Codex 实施审查第 2 轮 6 条；opus）

裁决见 `docs/codex审查/实施_第2轮_裁决.md`。同 §11 工作方式：**每条先写反例确认假绿，再修到绿**，测试文件 `test_d7_*.py`。

| # | 文件 | 改法 | 规则 |
|---|---|---|---|
| 1 | `lib/evidence_kit/tex.py`、`check_ledger.py` | 整文件确定性比对（预期渲染 vs 磁盘，只豁免 `% generated_at` 头行）；删掉解析回读路径 | `evidence_tex_mismatch`(已有) |
| 2 | `lib/evidence_kit/ledger.py` | 从 spec 重建预期核验记录集合与状态；ledger 记录集合必须相等（自动 `computation` 与 `inherited_from` source 记录按规则生成后参与比对） | `spec_ledger_mismatch`(已有) |
| 3 | `ledger.py`（`record_invalid_reason`） | 人工 scope 记录必须带 `material_sha256` 且命中登记材料；例外只有 `who: build_ledger` 的 computation 与带 `inherited_from` 的 source | `invalid_verification_record`(已有) |
| 4 | `lib/core/state.py`（`summarize()`、闭包汇总） | `gap = count("gap") + len(gaps)` 二者任一非零即有缺口；`gap_ids` 合并 finding.rule 与 gap_id | `upstream_gap`(已有) |
| 5 | `lib/tex_kit/binding.py` | 结构与类型完整检查，缺即 raise | — |
| 6 | `lib/scripts/check_numbers.py`（可放 `tex_kit/parse.py`） | 有效正文判定：剔除非产文命令后每段 ≥ 20 个字母 | `empty_section`(已有) |

约束同 §11。完成后：全量 `pytest`；两个冒烟项目重跑 S0→S5（review/submission）退出码应与 §10/§12 一致；回传 6 行「修前 → 修后」表。

## 14. D7 验收与裁决（fable，2026-09-22）

**D7 验收：通过。** 复验 599 绿；6 条边界变体各有「修前假绿 → 修后拦住」实测；两个冒烟项目退出码与 §10/§12 一致。

| # | 裁决 |
|---|---|
| schema `inherited_from` | fable 已加到 `$defs.verification_record`（可选数组） |
| `status` 的「N 条」 | 口径定为**缺口凭据条数**（gap finding + Gap 对象），显示改为「N 条凭据」；去重缺口数留切片 2（`gaps.json` 生成器一并做） |
| 验收 §四 S5 submission 括注 | 改为「gap=8～9，随探针顺序」 |
| `empty_section` 字母计数用 Unicode `isalpha` | 采纳（中文稿不误判） |
| 改动的 3 处既有测试/夹具 | 均为被裁决推翻的旧口径或输入长度，采纳 |

## 15. D8 · 修复轮 3（Codex 实施审查第 3 轮 2 条；opus）

裁决见 `docs/codex审查/实施_第3轮_裁决.md`。同 §11 工作方式，测试文件 `test_d8_*.py`。

| # | 文件 | 改法 | 规则 |
|---|---|---|---|
| 1 | `lib/evidence_kit/ledger.py`（`derive_verification`、`record_invalid_reason`、`verification_record_mismatches`）、`build_ledger.py` | 继承记录只由构建器按实际依赖 + 上游有效 source 记录生成；spec 含 `inherited_from` → `spec_ledger_mismatch`；ledger 继承记录与重推不符 / 指向不存在或无有效 source 的键 → `invalid_verification_record` | 已有 |
| 2 | `lib/tex_kit/parse.py`（`prose_letters` / `masked_body`） | 跨行花括号参数匹配；剔除控制序列名与不产正文命令的参数；反例：多行 `\label{`、五个 `\relax`、`\relax`+短句 | 已有 |

约束同 §11。完成后：全量 `pytest`；两个冒烟项目重跑 S0→S5；回传 2 行「修前 → 修后」表。

## 16. D8 验收与裁决（fable，2026-09-22）

**D8 验收：通过。** 复验 631 绿；两条各有主反例 + 变体的「修前假绿 → 修后拦住」；既有测试零改动；两个冒烟项目退出码与 §10/§12/§14 一致。

| # | 裁决 |
|---|---|
| schema | `$defs.verification_record.inherited_from` 文案改为 D8 口径；声明侧禁止 `inherited_from` 的 schema 收紧**未做**：`ledger.schema.json` 复用了 `ledger_spec` 的 `verification_records` 片段，直接加 `not required` 会把合法台账也判坏（fable 实测 224 红后回滚）。切片 2 拆分声明侧/产物侧两个片段后再收紧；现由 `check_ledger` 的 `spec_ledger_mismatch` 把守 |
| §3.7 集合 | 「不产正文命令」集合登记：`label ref eqref pageref autoref cite citep citet relax noindent newline \\ vspace hspace`（`tex_kit.parse.NON_PROSE_COMMANDS`）；与裸数字豁免集合 `EXEMPT_RES` 是两套口径；`\label{3.14}` 跨行仍报裸数字属偏严，不改 |
| 未闭合 `\label{` 吃到文末 → 该段 `empty_section` | 采纳（偏严不假绿） |
