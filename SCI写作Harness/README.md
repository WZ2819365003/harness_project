# SCI 写作 Harness

把一个已完成的研究项目（代码、数据、结果表、中文技术报告）变成一篇可投 IEEE Transactions 类 SCI 期刊的英文论文（LaTeX / IEEEtran，tectonic 编译），并承接返修。

**状态：v0.1.0 已验收（MVP 切片 1）；v0.2.0 切片 2「审阅稿 PDF 全链路」2A–2E 已验收、2F 集成冒烟已跑通（待 fable 验收 v0.2）。**
阶段表 v2：S0–S6 `enabled:true`，S7/S8 `enabled:false`。真实项目 `projects/20260922_城市负荷预测/` 已出
`输出/审阅稿/paper_REVIEW_ONLY.pdf`（首页水印 NOT FOR SUBMISSION）。2F 期间 Codex 工作区额度用尽，
两张分析图是**占位图**（`draw_figures --placeholder`，计划 §13），preflight / 节级 / 图复核记为缺记录缺口。

验收句仍是 **`publication_eligible=false`**：pending 证据、未人工确认的文献定位、缺记录的独立复核、未实施的必要检查
（期刊范围、对照公平）都是缺口，未执行的必要检查不会被其他通过记录覆盖。**这不是失败，是「还不许投稿」。**

**不做**（切片 3）：投稿包（S7 白名单装配、受限重编译、匿名三视图）、返修（S8）、英文文风闸、近似复用闸、终审门禁接线、钩子。

## 两件事先记住

1. **两级交付 = 两个独立状态**：`--target review`（可供审阅）与 `--target submission`（允许投稿）。退出码由 `lib/core/protocol.exit_code()` **唯一实现**，runner 与钩子都调它，不各自解释。
2. **证据台账是事实防火墙**：正文里每个结果类数字只能以 `\EV{键}` 宏出现；规范值只存一份，视图受控；`quarantined` 条目不生成宏，`pending` 条目在 `submission` 目标下阻断。

## 环境（实测版本见 `requirements.lock.md`）

| 件 | 版本/来源 | 用途 | 切片 2 是否用到 |
|---|---|---|---|
| macOS + zsh | Darwin 25.6 | 宿主 | 是 |
| `uv` | 0.9.25（`~/.local/bin/uv`） | Python 环境；一律 `uv run --python 3.12 --with-requirements requirements.txt python …` | 是 |
| Python | 3.12（uv 管理，系统 3.9 不用） | 全部脚本 | 是 |
| `requirements.txt` | `jsonschema`、`pytest`、`pandas`、`numpy`、`matplotlib`、`pypdf`、`pdfplumber`、`pillow`、`requests`、`bibtexparser>=2.0`（`pylatexenc`、`sympy` 声明未用；实测版本见 lock） | | 是 |
| `python-docx` | 1.2.0（`requirements.txt`，W2 加） | Word 导出：按样式参数文件生成 `reference.docx`、IEEE 双栏后处理、读回 docx（书签/公式/图）、`check_docx` / `word_diff` | 是（S6 后置构建器） |
| pandoc | 3.11（Homebrew，`/opt/homebrew/bin/pandoc`） | flat.tex → Markdown 中间稿 → Word（`export_docx.py` / `render_docx.py`：公式转 Word 原生 OMML；md 方言 `markdown-smart`） | 是（S6 后置构建器） |
| poppler | `pdftotext 26.04.0` 等（`/opt/homebrew/bin/`） | `pdf_kit`（字体、字号、栅格、水印、版面） | 是 |
| tectonic | 0.17.0（bundle v33 锁定在 lock） | S6 编译 | 是 |
| `sandbox-exec` | `/usr/bin/sandbox-exec`（macOS 自带） | 受限重编译 | 否 |
| Codex CLI | 0.155.1，`gpt-6-astra`，`CODEX_HOME=~/.codex`（只经 `review_core.call()`；测试用 `CODEX_BIN` 假脚本） | **运行期只画图**（`draw_figures`）；复核缺省交驱动模型（`roles.reviewer = agent`），`reviewer: codex` 仅显式选择 | 是（额度用尽时走占位图） |
| Microsoft Word / LibreOffice | `/Applications/Microsoft Word.app`（AppleScript）；`/opt/homebrew/bin/soffice` | `compare_layout`：docx → PDF 渲染（真 Word 优先，60 s 不返回回退 LibreOffice） | 是（`word_compare: true` 时的 S6 后置构建器） |
| Node | v24（nvm） | 后续可选 | 否 |

## 一条命令跑测试

```bash
uv run --python 3.12 --with-requirements requirements.txt python -m pytest lib/tests -q
```

## 一轮命令（切片 2：S0 → S6 审阅稿）

`$U` 只是省字；**每条命令都必须是 `uv run --python 3.12 --with-requirements requirements.txt python …`**，
系统 python 里没有 `jsonschema`。每个阶段的细节先读对应 skill（`skills/<阶段>/SKILL.md`）。

```bash
U="uv run --python 3.12 --with-requirements requirements.txt python"

# 0) 建项目并钉死（并发时 --no-switch；长流程一律 SCI_PROJECT，不靠 .current_project）
$U lib/scripts/harness_start.py --new 城市负荷预测 --journal TII [--no-switch]
export SCI_PROJECT=projects/20260922_城市负荷预测
#    切片 1 的旧项目先迁移：$U lib/scripts/migrate_stages.py（v1 → v2，迁完各阶段 STALE，逐个重跑）
#    手写：config/paper.json（sections[] / index_terms[] / contact_email / codex_budget / anonymous）、
#    config/{claims,method_facts,experiments,symbols,authorship}.json、inputs/登记表.json、evidence/ledger_spec.json

# 1) S0 立项 + S1 证据台账（参数类数字登记在 config/method_facts.json，正文用 \MF{fact_id}）
$U lib/scripts/build_ledger.py && $U lib/scripts/build_evidence_tex.py && $U lib/scripts/build_method_facts_tex.py
$U lib/scripts/harness_run.py run S0 --target review     # 画像未校准 → warn → 1
$U lib/scripts/harness_run.py run S1 --target review

# 2) S2 文献（联网；DOI 只能由 verify_bib 回填，不得编造；bib/confirmations/*.txt 人或 agent 均可起草）
$U lib/scripts/verify_bib.py                             # → bib/verification.json、bib/cache/
$U lib/scripts/bib_confirm.py --key <key> [--claims-only] # 人写好确认文件之后
#    agent 起草的确认：姓名写 agent（或加 --by-agent），记录带 by_agent，计入 AI 使用披露，不设门禁
$U lib/scripts/harness_run.py run S2 --target review     # 定位论断没人确认 → positioning_claim_unsupported → 2

# 3) S2.5 研究准入 + 前置复核（J1/J3/J8）：--run 只导出证据包（不调模型）→ 驱动模型在不带写作上下文的新会话里
#    按 台账/reviews/pending/<id>/prompt.md 作答写 result.json → --ingest 回收（skills/独立复核）
$U lib/scripts/review_judgment.py --phase preflight --run
$U lib/scripts/review_judgment.py --ingest <record_id>
$U lib/scripts/harness_run.py run S2_5 --target review   # S2 未 PASS 时只能 --force --reason "…"（只诊断，下游 forced_upstream）

# 4) S3 大纲 → 断言 → 冻结 + 图规格
$U lib/scripts/build_assertions.py && $U lib/scripts/build_assertions.py --freeze
$U lib/scripts/harness_run.py run S3 --target review     # 含 check_figure_spec

# 5) S4 图（Codex 写脚本 → 控制器复现 → 机械闸 → 附图复核；无额度时 --placeholder 出同尺寸占位图）
$U lib/scripts/draw_figures.py --go                      # 或 --placeholder（记 figure_placeholder:<name> 缺口）
$U lib/scripts/review_figures.py --run                   # 导出每图待作答包；新会话看 PNG 作答后 --ingest <record_id>
$U lib/scripts/harness_run.py run S4 --target review

# 6) S5 逐节撰写（数字只用 \EV / \EVd；两图先引后现）+ 节级复核（导出 → 新会话作答 → --ingest）
$U lib/scripts/build_writing_tasks.py
$U lib/scripts/review_judgment.py --phase section --run [--section experiments]
$U lib/scripts/harness_run.py run S5 --target review     # runner 先建 台账/citation_candidates.json 再跑三道闸

# 7) S6 编译 → 审阅稿 + Word 稿（PASS 后 runner 依次调 build_review_pdf → 输出/审阅稿/ + 证据缺口清单.review.md；
#    export_docx → 输出/可编辑稿/paper_editable.docx + paper.md（内含 check_docx，不合格 S6 FAIL）；
#    compare_layout（config/paper.json.word_compare: true 时；真 Word 渲染比页数与栏几何，超差只警告））
$U lib/scripts/build_main_tex.py --mode review && $U lib/scripts/compile_paper.py   # paper.json.anonymous:true → 匿名作者块
$U lib/scripts/harness_run.py run S6 --target review
$U lib/scripts/harness_run.py run S6 --target submission # 预期 upstream_not_passed（submission 槽没从 S0 跑起）

# 8) 看状态（两列；STALE 是每次算出来的）
$U lib/scripts/harness_run.py status

# 9) Word = Markdown + 样式参数 + 脚本（S6 已自动出；手动：先 compile_paper 生成 build/main.bbl）→ 在副本上改 → 改动报告（不写回 LaTeX）
#    --layout ieee（缺省：样式 = 期刊画像的 word_style，版心实测自 build/paper.pdf）| single（single_column.json → paper_editable_single.docx）
$U lib/scripts/export_docx.py --layout ieee && $U lib/scripts/check_docx.py && $U lib/scripts/compare_layout.py --always
$U lib/scripts/render_docx.py --md <改过的 paper.md 副本> --out <x.docx> [--style assets/word_styles/<期刊>.json]   # 不经 LaTeX
$U lib/scripts/word_diff.py --edited <改过的.docx>
```

**退出码**：`0` 全过；`1` 有提示或（review 下）有研究缺口；`2` 阻断——执行错误、完整性错误，
或 submission 下的研究缺口。一律经 `lib/core/protocol.exit_code()`，runner 不自己解释。

顶层 `package.json` 里有中文别名：`新建项目 / 状态 / 阶段 / 测试 / 导出Word / Word改动报告`。

## 去哪找

| 我要… | 看这里 |
|---|---|
| 从哪开始、流程路由与红线 | `skills/论文总纲/SKILL.md` |
| 设计稿（单一真源，v4 实施基线） | `docs/superpowers/specs/2026-09-22-SCI写作Harness-design.md` |
| 图形设计原则的外部参考（署名引用，不复制） | `docs/参考/figures4papers_借鉴说明.md` |
| MVP 实施计划（切片 1 任务卡真源） | `docs/superpowers/plans/2026-09-22-SCI写作Harness-MVP.md` |
| 切片 2 实施计划（§6–§13 裁决与 2F 任务卡、占位图模式） | `docs/superpowers/plans/2026-09-23-SCI写作Harness-切片2.md` |
| 用例—入口—输入—预期 映射表 | `docs/superpowers/plans/2026-09-22-用例映射表.md` |
| 闸退出码真值表 | `assets/contracts/闸协议.md` + 设计稿 §1.1（两目标分表） |
| 阶段 DAG（单一真源） | `assets/contracts/阶段表.json` |
| 任务卡模板（逐节撰写的冷启动包） | `assets/contracts/任务卡模板.md` |
| JSON schema（Draft 2020-12） | `assets/schemas/*.schema.json` |
| 期刊画像 | `assets/journals/<期刊>/<article_type>/<stage>.json` |
| 共用代码（路径、协议、阶段机） | `lib/core/paths.py`、`lib/core/protocol.py`、`lib/core/state.py` |
| 闸与构建器 | `lib/scripts/check_*.py`（只读）、`lib/scripts/build_*.py`（写产物）、`lib/scripts/harness_{start,run}.py` |
| 测试夹具（合成 / 真实切片 / DAG / 图 / 编译 / 文献 / 假 Codex） | `lib/tests/fixtures/{synthetic,real_t1,dag,figures,tex,bib,fake_codex}/` |
| 独立复核（运行期：导出待作答证据包 → 驱动模型新会话作答 → `--ingest`）、证据包、复核记录；显式 Codex 后端 | `skills/独立复核/SKILL.md`、`lib/review_core/`（`台账/reviews/pending/<record_id>/`；`codex_call.schema_for_cli()` 的宽 schema 即待作答包里的 `result.schema.json`） |
| 图工具箱（风格、原语、预期绘图数据、占位图） | `lib/figure_kit/` |
| Word = Markdown + 样式参数 + 脚本（S6 自动导出、`render_docx`、`check_docx`、`compare_layout`、`word_diff`；怎么为新期刊写样式文件；为什么不自动写回） | `skills/Word导出与回收/SKILL.md`、`assets/word_styles/*.json`、`lib/docx_kit/`、`输出/可编辑稿/` |
| 设计期 Codex 五轮审查与裁决 | `docs/codex审查/` |
| 三篇范文（TII / TIM / TPD，不入库） | `案例/*.zip` |
| 验证素材（地市负荷预测） | `../../南网AI智能大赛/初赛技术报告_v2/` |

## 目录与规矩

- 顶层只放 `README.md / VERSION / package.json / requirements.txt / requirements.lock.md / .current_project / .gitignore` 与 `skills/ lib/ assets/ docs/ projects/ logs/`；根目录不散放文件。
- 路径只经 `lib/core/paths.py`；脚本不得自拼 `projects/...`。活动项目由 `.current_project` 指定，环境变量 `SCI_PROJECT` 优先；**指针坏掉硬报错，不回落**。
- `check_*.py` 只读、只返回 `gate_result`；产物只由 `build_*.py` 与 runner 落盘。
- 数值一律 `decimal.Decimal`，不用 float 比较。
- 中文文档、英文代码标识符；脚本 `--help` 用中文。

三方分工（用户定）：**fable 5.1** 设计 / 验收 / 统筹；**Codex** 审查、建议；**opus5** 执行——这是**造 harness** 的分工。
**harness 运行时**（写一篇论文）：只有**画图**交给 Codex；其余一切（含所有复核判断）交给驱动 harness 的模型，不指定基础模型
（`config/paper.json.roles = {"drawer": "codex", "reviewer": "agent"}` 为缺省）。

## review / submission 是两个独立状态槽（v0.2.0 起）

`台账/stages.json` v2 里每个阶段有 `review` 与 `submission` 两个槽；`run <S> --target T` 只写 T 槽，`status` 显示两列。
硬上游必须在**同一槽** PASS（否则 `upstream_not_passed`）：review 的 PASS 不算 submission 的 PASS，真要出投稿包就得从 S0 起一路以 `--target submission` 跑。
submission 探针不再冲掉 review 记录，**不需要复位**。`--force --reason` 只能诊断：强制过的阶段与其下游 `eligible=false`（gap `forced_upstream:<S>`）。
可发表资格 `publication_eligible` 按必要闭包汇总：本阶段本次无 error/block/gap，且闭包内每个阶段同槽 PASS、未失效、未强制且 `summary.eligible=true`。
指纹 = 闭包产物 + 规则输入（阶段表、判断项、schema、画像）+ 上游同槽摘要；共享文件变化两槽同时 STALE。
缺口按槽落盘 `台账/gaps.<target>.json`，清单 `build_gap_report.py --target T` → `输出/证据缺口清单.<T>.md`。
