# SCI 写作 Harness

本模块面向已经取得实验结果、准备撰写英文研究论文的作者。作者提供数据、指标计算口径、方法参数、文献与研究主张，框架把这些材料编成证据台账，并检查论文中的数字、引文和图表能否追溯到相应记录。当前可交付带水印的审阅 PDF、可编辑 Word 稿及证据缺口清单。

模块版本为 **0.2.0**。阶段表采用 v2，启用 S0 至 S6 的九个阶段，包含 S1_5 和 S2_5。S7 投稿包装配和 S8 返修尚未启用。版本标识、运行入口和阶段状态分别见 [VERSION](VERSION)、[package.json](package.json) 与[阶段表](assets/contracts/阶段表.json)。

## 第一章　安装与首次运行

### 1.1 取得代码和依赖

以下命令适用于 macOS、Linux 的 Bash 或 Zsh。在已有仓库副本中，从仓库根目录执行 `cd SCI写作Harness` 即可。示例通过 uv 准备 Python 3.12 和模块依赖。首次运行需要网络访问 Python 发行包。使用 npm 命令别名时才需要 Node.js。

```bash
git clone https://github.com/WZ2819365003/harness_project.git
cd harness_project/SCI写作Harness
# 如尚未安装 uv，可在可用的 Python 环境中执行 python3 -m pip install uv
uv --version
uv run --python 3.12 --with-requirements requirements.txt python examples/verify.py
```

最后一条命令在 `projects/` 创建一个新合成项目，打印实际路径。预期 S0、S1 的审阅状态均为 `PASS`，四行数据的平均绝对百分比误差（MAPE）相差 **−6.3333 个百分点**。演练还会尝试在投稿目标上直接运行 S1，验证它返回退出码 2 及 `upstream_not_passed`。这条演练可重复执行，每次使用独立目录。[演练脚本](examples/verify.py)与[合成样本的逐行计算](lib/tests/fixtures/synthetic/EXPECTED.md)给出了全部输入和期望值。

| 用途 | 运行前准备 |
|---|---|
| 初始化、台账、文献离线核验、本地规则检查 | Python 3.12 与 `requirements.txt` 中的依赖。也可使用已安装这些依赖的 Python 虚拟环境直接运行脚本。 |
| 检索与身份核验 | 联网模式配置 `config/paper.json.contact_email`。已有缓存可用 `verify_bib.py --offline` 复核。 |
| 模型作图或选用 Codex 复核 | 安装并登录 Codex CLI，确认账户可调用所需模型。默认复核采用导出、作答、回收流程。 |
| PDF 编译与检查 | Tectonic 与 Poppler（含 `pdftotext`、`pdftoppm`、`pdffonts`）。首编需取得锁定的 TeX bundle，缓存可用于后续编译。 |
| Word 导出与版式对照 | Pandoc 用于转换，版式渲染使用 Microsoft Word 或 LibreOffice。历史验收配置记录了 Tectonic 0.17、Pandoc 3.11 等工具。 |

可在 macOS 上通过 `brew install uv tectonic poppler pandoc` 安装命令行工具。依赖清单中的版本范围用于安装，锁定说明中的历史测试版本用于排查差异。[Python 依赖](requirements.txt) · [编译资源与工具链记录](requirements.lock.md)

### 1.2 新建项目并定位工作区

在模块目录中定义 `sci`，后文的脚本调用沿用此函数。项目名示例为“方法对照实验”。同日同名项目已存在时，直接使用原目录即可继续工作。

```bash
sci() {
  uv run --python 3.12 --with-requirements requirements.txt python "lib/scripts/$1.py" "${@:2}"
}
sci harness_start --new 方法对照实验 --journal TII --no-switch
export SCI_PROJECT="projects/$(date +%Y%m%d)_方法对照实验"
sci harness_run status
```

新项目的 `config/paper.json` 指定期刊、稿件类型及阶段，`config/claims.json` 保存候选主张，`inputs/登记表.json` 登记来源及用途。`台账/stages.json` 保存审阅和投稿两个目标的阶段状态。`--no-switch` 保留其他会话的活动项目指针，当前终端通过 `SCI_PROJECT` 指定目标。跨日期恢复时请使用建项命令实际打印的目录。

### 1.3 从原始数值到正文宏

下面的操作供刚建好的空项目使用，会填入公开的四行合成材料。已有研究项目应使用自己的登记表、数据和计算规格。CSV 包含实际值、基线预测、候选预测，规格文件为两个模型分别指定 MAPE，随后从未舍入的结果计算百分点差。

```bash
sample=lib/tests/fixtures/synthetic
cp "$sample/config/claims.json" "$sample/config/experiments.json" "$SCI_PROJECT/config/"
cp "$sample/inputs/登记表.json" "$SCI_PROJECT/inputs/"
cp "$sample/evidence/ledger_spec.json" "$SCI_PROJECT/evidence/"
cp "$sample/evidence/data/synthetic_mape.csv" "$SCI_PROJECT/evidence/data/"
printf '%s\n' '{"version":1,"facts":[]}' > "$SCI_PROJECT/config/method_facts.json"
printf '%s\n' '{"version":1,"symbols":[]}' > "$SCI_PROJECT/config/symbols.json"
sci harness_run run S0 --target review
sci build_ledger
sci build_evidence_tex
sci build_method_facts_tex
sci harness_run run S1 --target review
sci harness_run status
```

S0 在公开期刊模板上给出 `profile_uncalibrated`，相应阶段记录为 `PASS`，命令退出码为 1。S1 在此示例中返回 0。`evidence/ledger.json` 给出基线 MAPE 比例 `0.0875`、候选比例 `0.0242` 以及百分点差 `-6.3333`。`paper/evidence.tex` 定义了相应宏，例如正文可用 `\EV{syn.mape.current}` 引用候选值。在正式项目中，方法参数写入 `config/method_facts.json`，由 `\MF{fact_id}` 引用。

## 第二章　阶段推进与产物

### 2.1 阶段依赖与状态

每次 `sci harness_run run 阶段编号 --target review` 只更新指定目标。下图实线表示已启用阶段的直接依赖，虚线表示预留环节。输入、规则或已通过阶段的产物改变时，后续的同目标记录可能显示 `STALE`。从最早失效的阶段开始重建产物并复验，可恢复有效记录。

```mermaid
flowchart TD
  A["S0 立项"] --> B["S1 证据导入与核验"]
  B --> C["S1_5 文献检索与知识库"]
  B --> D["S2 文献与定位"]
  C --> D
  B --> E["S2_5 研究准入"]
  D --> E
  E --> F["S3 大纲与断言"]
  F --> G["S4 分析图表"]
  F --> H["S5 逐节撰写"]
  G --> H
  H --> I["S6 拼装与编译"]
  I -.-> J["S7 终审与交付（预留）"]
  J -.-> K["S8 返修（预留）"]
```

| 阶段 | 作者输入与执行动作 | 产物与通过条件 |
|---|---|---|
| S0 立项 | 写明目标期刊、稿件类型、阶段、候选主张和输入材料来源，运行 S0。 | `check_scoping` 校验期刊画像存在、主张结构合法及登记字段完整。未校准画像产生提示。 |
| S1 证据导入 | 将数据、计算规格、实验协议、方法事实和符号写入项目，运行 `build_ledger`、`build_evidence_tex` 和 `build_method_facts_tex`。 | 形成证据台账和两份 TeX 宏。`check_ledger` 核对来源指纹、计算值、核验范围及宏，`check_experiment_protocol` 检查评估数据划分和可用信息。 |
| S1_5 文献检索 | 在 `bib/queries.json` 登记查询，运行 `search_literature`。作者筛选候选，并在 `bib/kb/<key>/` 存放元数据、笔记和可用的摘要。 | `bib/candidates.json` 保留检索结果，运行阶段时自动重建 `bib/kb_index.json`。`check_kb` 核对检索结构、引文键和存档原文。 |
| S2 文献与定位 | 整理 `paper/refs.bib` 和 `config/positioning.md`。运行 `verify_bib` 核对题名、作者、年份等，再用 `bib_confirm` 登记具体论断的来源和定位。 | `bib/verification.json` 记录条目身份，`bib/confirmations/` 保存支持性记录。`check_bib` 检查文献身份、冲突与定位论断。 |
| S2_5 研究准入 | 整合主张、证据、方法事实与文献定位。运行 `review_judgment --phase preflight --run`，独立作答后回收。 | `check_research_readiness` 复核证据键、核验范围和前置审查记录。阶段通过后生成 `config/claims.lock.json`；未闭合事项进入缺口清单。 |
| S3 大纲与断言 | 在 `outline/outline.md` 标记节、段、断言与证据键。运行 `build_assertions`，审定后运行 `build_assertions --freeze`。同时填写 `figures/figure_spec.json`。 | `outline/assertions.lock.json` 约束正文可用的证据键。`check_outline` 校验冻结内容，`check_figure_spec` 检查图表的数据、单位、比较对象和允许结论。 |
| S4 分析图表 | 根据图表规格运行 `draw_figures --dry-run` 查看任务，再用 `--go` 出图。脚本模式由控制器重跑绘图程序。运行 `review_figures --run` 导出复核包并回收作答。 | `figures/out/`、`figure_manifest.json`（位于 `figures/`）及逐图复核记录。`check_figure_style` 检查样式、数据或模式特有约束，`review_figures --check` 核对结论。占位图保留待替换缺口。 |
| S5 逐节撰写 | 运行 `build_writing_tasks`，按 `台账/writing_tasks/` 的段落任务卡撰写 `paper/sections/*.tex`，再完成 `review_judgment --phase section` 的独立复核。 | `check_numbers`、`check_style`、节级复核和 `check_citations` 分别检查数值绑定、文风、内容及引文。通过后建立 `build/claim_locations.json`，可查主张的正文位置。 |
| S6 拼装与编译 | 确认 `paper.json.sections` 给出的节顺序，备齐作者配置、图表、文献。先运行 `build_main_tex --mode review`，再运行 `compile_paper` 和 S6。 | 主文件和编译记录分别位于 `paper/main.tex`、`build/`。五项检查覆盖编译、篇幅、拼装、水印和版式、匿名信息。通过审阅目标后生成 `输出/审阅稿/paper_REVIEW_ONLY.pdf`、`输出/可编辑稿/paper_editable.docx`、Markdown 中间稿及缺口说明。 |
| S7、S8 | 阶段表预留终审、投稿包装配和返修。 | 当前 runner 会报告 `stage_not_enabled`。 |

### 2.2 判读结果与恢复

| 命令退出码 | `review` 审阅目标 | `submission` 投稿目标 |
|---|---|---|
| 0 | 本次检查满足 | 本次检查满足 |
| 1 | 存在普通提示或尚可随审阅稿披露的研究缺口，阶段可记 `PASS` | 存在普通提示 |
| 2 | 必需输入缺失、执行错误、结构或完整性问题，阶段阻断 | 除左列情形外，未闭合研究缺口也会阻断 |

运行 `sci harness_run status --json` 可读取两个目标的进度和 `publication_eligible`。从 S2_5 开始，`输出/证据缺口清单.review.md` 汇总审阅目标的缺口。遇到 `upstream_not_passed` 时按依赖图补做同目标阶段；遇到 `product_missing` 时检查该阶段所需的构建命令。`--force --reason` 用于诊断，越过依赖的原因和缺口会保留在记录中。

### 2.3 单独验证 PDF 和 Word 工具链

已随仓库提供一篇小型合成排版样稿。以下命令在临时副本中运行编译器，检查审阅水印、生成可编辑文件并读回 Word 结构。此示例可在开展正式研究前确认本机具备出稿工具。它仅验证排版环节，项目的 S0 至 S5 状态由各阶段单独积累。样稿只有一页，版式检查可能报告未识别到双栏，退出码 1 表示提示。

```bash
(
  export SCI_PROJECT="$(mktemp -d)/排版样稿"
  cp -R lib/tests/fixtures/tex "$SCI_PROJECT"
  sci build_main_tex --mode review
  sci compile_paper
  sci check_compile
  sci check_assembly
  sci export_docx
  sci check_docx || test "$?" -eq 1
  ls "$SCI_PROJECT/build/paper.pdf" "$SCI_PROJECT/输出/可编辑稿/paper_editable.docx"
)
```

## 第三章　使用 AI 与人工判断

**写作、作图和复核使用不同材料。** 作者或写作模型从冻结的主张、节任务卡、证据键生成段落。绘图任务使用图规格及对应数据。默认复核流程由脚本导出证据包，复核者在独立会话中阅读包内文件，返回结构化结论。主会话在回收时校验格式、证据覆盖和指纹。材料更新后应重新导出待审包。

可在具备前置材料的项目中执行 `sci review_judgment --phase preflight --run`。打开 `台账/reviews/pending/<记录ID>/prompt.md`，将该任务与其附件交给独立会话。填写同目录 `result.json` 后运行以下命令，将占位符替换为实际目录名。缺少输入时应先补充材料，再导出相应任务。

```bash
record_id='替换为实际记录ID'
sci review_judgment --ingest "$record_id"
sci review_judgment --phase preflight --check
sci harness_run run S2_5 --target review
```

可交给写作模型的任务示例为“读取本项目 `台账/writing_tasks/experiments.md`。依照每段冻结断言起草实验节，保留段落和断言标记。结果数字引用任务卡列出的 `\EV`，参数引用方法事实宏。若证据不足，请指出缺少哪项比较或测量。”作为复核者，则以待审包内 `prompt.md`、证据文件及 `result.schema.json` 为输入，逐项给出结论和证据位置。

`config/paper.json` 中的 `roles.reviewer` 默认为 `agent`，可显式设为 `codex` 使用 Codex CLI。`draw_figures --go` 会启动 Codex 模型任务；可先用 `--dry-run` 检查数据与任务书。`codex_budget.max_calls`、`codex_budget.max_tokens` 控制项目调用预算，调用记录位于 `台账/codex_calls.jsonl`。图像生成模式 `figure_mode=image_model` 另需支持图像生成的 Codex 会话，位图中的文字、箭头及数值需逐项复核。

## 第四章　适用范围与验证

本模块以 IEEEtran 为排版基础。公开的 TII 普通论文初投稿画像标记为 `calibrated:false`，篇幅、摘要、匿名规则和正式投稿条件需由作者按当前投稿指南校准。画像中的图数取值是可配置的规划默认值。S6 在投稿目标会阻断未校准画像。期刊范围匹配、基线比较公平性等尚未实施的必要检查会作为缺口记录；正式署名、可发表性及最终提交由作者确认。

公开示例使用合成数据，读者可从安装到 S1 核查一项数值的完整来历。真实研究还需准备自身数据、主张依据、文献笔记、定位记录、图表及人工复核结果。各项配置字段与输出协议见 [JSON Schema](assets/schemas)，命令参数可通过 `sci 脚本名 --help` 查看，分阶段操作说明位于[模块技能目录](skills)。

回归测试从模块目录运行。全套覆盖状态失效、异常退出、证据核验、离线文献、模型调用替身，以及真实编译和格式转换，完整版需要第一章所列的外部工具。

```bash
uv run --python 3.12 --with-requirements requirements.txt python -m pytest lib/tests -q
```

反馈时请附上阶段编号、目标、退出码与可公开的最小复现材料。[仓库问题反馈](https://github.com/WZ2819365003/harness_project/issues)
