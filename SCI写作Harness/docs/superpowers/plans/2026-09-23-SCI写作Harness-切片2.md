# SCI 写作 Harness · 切片 2 实施计划：审阅稿 PDF 全链路

> 日期 2026-09-23 ｜ 规划与验收 fable 5.1 ｜ 执行 opus5（每任务一个冷启动子代理）｜ 设计与实施审查 Codex
> **Spec：** `docs/superpowers/specs/2026-09-22-SCI写作Harness-design.md`（v4）；**切片 1 记录：** `2026-09-22-SCI写作Harness-MVP.md` §7–§16、`docs/验收_v0.1.md`。spec 与本计划冲突时以 spec 为准并在本计划记录。
> 执行者须知同切片 1 §2：任务卡就是单一真源；不增删阶段、不放松闸、不改契约；交付四件（代码 + 测试 + 契约/schema 更新 + skill 文档）；`check_*` 只读；退出码只经 `protocol.exit_code`；路径只经 `paths.py`；反例先红后绿；新测试文件带任务前缀（`test_2b_*.py`）。

## 0. 目标

真实项目 `projects/20260922_城市负荷预测/` 从当前的 S5 PASS 走到**审阅稿 PDF**：`输出/审阅稿/paper_REVIEW_ONLY.pdf`（IEEEtran 双栏、首页水印、含 ≥2 张由 Codex 写脚本画出的期刊风格图、含经身份核验的参考文献、正文数字全部走 `\EV`），并附 `输出/证据缺口清单.md`。同时把切片 1 登记的 4 条设计漂移修掉，把 S2.5 的 `not_implemented:preflight_review` 换成真实的 Codex 前置复核。

**不做**（切片 3）：投稿包（S7 白名单装配、staging/manifest/确认记录、受限重编译、匿名三视图）、返修（S8）、英文文风闸、近似复用闸、范文切片、`review_judgment --phase final` 的 S7 门禁（机制本切片实现，门禁接线切片 3）。

## 1. 环境增量（写进 README 环境表与 `requirements.lock.md`）

| 件 | 用途 | 已装 |
|---|---|---|
| tectonic 0.17.0 | S6 编译 | 是 |
| poppler（`pdfinfo/pdffonts/pdfimages/pdftoppm/pdftotext`） | pdf_kit | 是 |
| Python 包新增：`matplotlib>=3.8`、`pandas>=2.2`、`numpy>=2.0`、`pdfplumber`、`pypdf`、`pillow`、`requests`、`bibtexparser` | figure_kit / pdf_kit / verify_bib | `requirements.txt` 已声明，`pillow` 需补 |
| Codex CLI 0.155.1 | 2B/2C/2E 的真实调用 | 是（`CODEX_BIN` 可覆盖为假脚本） |
| 网络 | `verify_bib.py` 走 Crossref/DataCite | 有；`--offline` 只读缓存 |

## 2. 任务总览与并行约束

```
2A 漂移修复（单独先做，改 state/阶段表/schema，别人依赖它）
   ├─ 2B Codex 调用核心 + review_judgment（S2.5 preflight）
   ├─ 2C 图表生产 S4（figure_kit / pdf_kit 基础 / check_figure_style / Codex 画图）
   ├─ 2D 编译 S6（模板 / compile / check_compile·limits·assembly·layout / 审阅稿）
   └─ 2E 文献 S2（verify_bib / check_bib / positioning）
2F 集成冒烟 + Codex 实施审查 + 验收 v0.2（fable 主导，opus 跑）
```

**文件所有权（并行期硬约束）**：

| 任务 | 只能改 |
|---|---|
| 2B | `lib/review_core/**`、`lib/scripts/review_judgment.py`、`lib/scripts/check_research_readiness.py`（只改 preflight 那一条）、`assets/contracts/审查判断项.json`（fable 先建骨架，2B 填）、`assets/schemas/{review_result,review_packet_manifest}.schema.json`（fable 建，2B 只报差异）、`lib/tests/test_2b_*.py`、`lib/tests/fixtures/fake_codex/**`、`skills/研究准入/SKILL.md`（追加 preflight 节） |
| 2C | `lib/figure_kit/**`、`lib/pdf_kit/{figure_probe.py,grayscale.py}`、`lib/scripts/{check_figure_style,build_figure_spec_md,draw_figures,review_figures}.py`、`assets/contracts/图表风格契约.md`、`lib/tests/test_2c_*.py`、`lib/tests/fixtures/figures/**`、`skills/图表生产/**` |
| 2D | `lib/pdf_kit/{compile_log.py,layout.py,pages.py}`、`lib/scripts/{build_main_tex,compile_paper,check_compile,check_limits,check_assembly,check_layout,check_anonymization,build_review_pdf}.py`、`assets/templates/ieeetran/**`、`lib/tests/test_2d_*.py`、`lib/tests/fixtures/tex/**`、`skills/拼装编译/**` |
| 2E | `lib/tex_kit/bib.py`、`lib/scripts/{verify_bib,check_bib}.py`、`assets/schemas/bib_verification.schema.json`（fable 建）、`lib/tests/test_2e_*.py`、`lib/tests/fixtures/bib/**`、`skills/文献核验/**` |
| 共享（禁改，回传里提） | `lib/core/*`、`assets/contracts/阶段表.json`、`assets/schemas/*`（除各自被指定的）、`README.md`、`VERSION`、`requirements*.md`、计划、设计稿、`lib/tests/conftest.py`（只能追加各自前缀夹具函数）、`projects/**`（2F 才动） |

`lib/pdf_kit/__init__.py` 与 `common.py`（子进程调 poppler 的薄封装：`run_pdfinfo/run_pdffonts/run_pdfimages/run_pdftoppm/run_pdftotext`）由 **2A 顺手建好**，2C/2D 只加各自文件。

## 3. 契约

### 3A. 漂移修复（任务 2A）

**A1 按 target 分别记状态**（spec §1.1「两个独立状态」）。`台账/stages.json` v2：

```json
{"S1": {"review": {"status": "PASS", "fingerprint": "…", "updated_at": "…", "forced": null, "summary": {…}},
        "submission": {"status": "PENDING", "fingerprint": null, "updated_at": null, "forced": null, "summary": null}}}
```

- `run(X, T)` 只写 `X[T]`；硬上游必须在**同一 T** 下 PASS（否则 `upstream_not_passed` block）；`upstream_target_mismatch` 规则**废止**（被同 target 要求取代）；`upstream_gap` 只汇总同 T 的上游 `summary`。
- STALE 按 slot 计算：`X[T].fingerprint` ≠ 当前 → `X[T]` STALE 及其下游同 T 闭包。
- `status` 表两列（review / submission）；`gaps.json` 改为 `台账/gaps.<target>.json`。
- `harness_start` 写 v2；`state.py` 读到 v1 → 硬报错「请重建项目或运行 `migrate_stages.py`」（提供 `lib/scripts/migrate_stages.py`：v1 → v2，把旧记录放进 `review` 槽）。
- `stages.schema.json` 升 v2（fable 改）；README 删掉「submission 探针会把阶段判 FAIL」一节，改写为两列语义。

**A2 缺口清单生成器** `build_gap_report.py`（S2.5 起每次 `run` 后由 runner 调用，也可手跑）→ `输出/证据缺口清单.md`：按 `gap_id` 分组；列出现阶段（按阶段表顺序）；`closing_condition`/`owner` 取最早阶段；末尾附 `not_implemented:*` 段。三处闸的 `owner` 文案统一：`pending:*` → `研究团队（证据核验）`，`scope:*` → `研究团队（补泛化评估）`，`not_implemented:*` → `未实施（切片 N）`，`upstream_gap:*` 不单列（由分组体现）。

**A3 ledger_spec 声明侧/产物侧片段拆分**（fable 改 schema，2A 改 `PENDING_SCHEMA_EXTENSIONS` 与测试）：`$defs.declared_verification_record`（`not required inherited_from`）供 `ledger_spec`；`$defs.verification_record` 供 `ledger`。`build_ledger` 在 schema 层就拒绝声明侧 `inherited_from`（`test_2a_*` 一正一反）。

**A4 C2 独立证据键**：真实项目 `ledger_spec` 加 `t1.abl.T1-01.platform_delta`（`+0.34`，`value_kind: value`，单位 `分`，`metric_id: total_score`，`experiment_id: E_T1_01`，`baseline_id: E_T1_01_pre`，`better: higher`，只有 `source` 记录 → `pending`）；`claims.json` 的 C2 改引它；`experiments.json`（新，schema 由 fable 建）登记 `E_T1_01` 的 `forecast_origin`/`information_set`/`purpose=evaluation`/`evaluation_pool_id`；`check_experiment_protocol.py` 最小版（`available_at ≤ forecast_origin`；`selection` 池不得标 `independent_test`）。这条在 2F 落到真实项目，2A 只做脚本与夹具。

**A5 `pdf_kit/common.py`**（poppler 薄封装 + `PdfInfo` dataclass + 未装报错）。

### 3B. Codex 调用核心（任务 2B）

`lib/review_core/codex_call.py`：

```python
def call(kind: Literal["review","draw","dialog"], prompt: str, *, cwd: Path, schema: Path | None,
         images: list[Path] = (), sandbox: Literal["read-only","workspace-write"], model=None,
         effort="high", timeout=900, resume: str | None = None) -> CallResult
```

- 命令按 spec §2.1（`codex exec --skip-git-repo-check -s … -C … -m … -c model_reasoning_effort=… --json --output-schema … -o … [-i …] -- "<PROMPT>"`，`stdin=DEVNULL`，`CODEX_HOME` 透传，`CODEX_BIN` 覆盖）。`--json` 事件流写 `台账/codex/<id>.events.jsonl`；session id 从事件流取；`tokens used` 记账。
- `CallResult{outcome: ok|call_failed, rc, session_id, result_path, elapsed, tokens, reason}`；`call_failed` 的判定：rc≠0、超时（杀进程组）、`-o` 文件缺失、schema 不合。重试 ≤2（只对 `call_failed`）。
- 台账 `台账/codex_calls.jsonl` 每次一行。
- **测试不依赖真 Codex**：`lib/tests/fixtures/fake_codex/codex`（shell 脚本：按环境变量 `FAKE_CODEX_MODE=pass|needs_fix|garbage|timeout|rc2|no_output` 产出对应行为）；`CODEX_BIN` 指向它。

`lib/review_core/packet.py`：按 `assets/contracts/审查判断项.json` 的 `required_inputs` 生成 `review_packet_manifest`（文件相对路径、sha256、字节数、`文件:行` 前缀版本落 `台账/reviews/packets/<id>/`），缺任一 → `insufficient_evidence{missing_inputs}`；指纹 = manifest 内容 + 判据版本。

`lib/review_core/verdict.py`：校验 `review_result.schema.json`；语义校验（`pass` + issues → `needs_fix`；`items[].item_id` ⊆ 请求项；`evidence_seen` ⊇ manifest）；记录 `台账/reviews/<phase>_<id>.json`{fingerprint, verdict, items, issues, session_id, when}；`is_valid(record)` = 指纹与判据版本仍一致。

`审查判断项.json`（fable 建骨架，2B 填）：J1–J10，每项 `item_id, name, phases[], required_inputs[]（相对项目根的 glob 或逻辑名：claims, ledger, method_facts, experiments, sections, figure_spec, bib_verification, positioning, contracts, profile）, prompt_zh（判断指引）, version`。

`review_judgment.py`：
- `--phase preflight --run`：对 J1/J8/J3 中未有有效 `pass` 记录的项，各起一次 `codex_call(kind="review")`（提示词 = 固定头 + 判断指引 + 证据包路径清单；结构化输出）；`--check`（**闸模式，只读**）：三项都有有效记录且 `pass` → 0；有 `needs_fix` → block `preflight_needs_fix`；无记录/失效 → gap `preflight_missing:<J>`（review 1 / submission 2）；`call_failed` 记录 → block `preflight_call_failed`。
- `--phase section --section experiments --run|--check`：本节适用项一次调用、多 item 结论；`--check` 同上（规则名 `section_needs_fix` / `section_review_missing:<sec>`）。
- `--phase final --run`：四组各一次（覆盖表 spec §5.3）；`--check` 校验 `required_item_ids ⊆ covered`（`final_coverage_incomplete` block）——S7 门禁接线留切片 3，本切片只做机制与测试。
- `check_research_readiness.py`：把固定缺口 `not_implemented:preflight_review` 换成调用 `review_judgment --phase preflight --check` 的结果（复用其函数，不起子进程）。
- schema（fable 建）：`review_result`（spec §2.1）、`review_packet_manifest`、`review_record`。

### 3C. 图表生产 S4（任务 2C）

- `assets/schemas/figure_spec.schema.json`（spec §七 字段；`kind` 条件必填；`style_overrides[]{key, value, reason}`）、`figure_manifest.schema.json`（每图：`file, kind, spec_sha, data_files[{path,sha256}], script_sha, style_version, outputs[{path,sha256,width_in,height_in}]`）。
- `lib/figure_kit/sci_style.py`：`apply(profile: dict, overrides=()) -> StyleInfo`——字体族随画像（`IEEEtran` → serif Times 回退链 `Times New Roman → Nimbus Roman → STIX Two Text → DejaVu Serif`，找不到告警）、`font.size 8`、`axes.linewidth 0.75`、四边框、`xtick.direction in`、网格关、`legend.frameon False`、`pdf.fonttype 42`、`savefig.dpi 600`；**角色色板**（Okabe-Ito）：`ROLE_COLORS = {proposed, baseline, variant1, variant2, contrast, highlight, neutral}` + 线型/标记双编码表；`column_width(profile, "single|double")`；`STYLE_VERSION`。禁止调用方直接改 `rcParams`（`charts.save` 时比对 rcParams 快照，发现越权改动 → 抛错）。
- `lib/figure_kit/charts.py`：`line(ax, df, x, series: dict[role, col], ...)`, `grouped_bar(ax, df, categories, series: dict[role, col], edge=True, hatch=None, annotate=False)`, `heatmap(ax, df, kind="sequential|diverging|cyclic")`, `panels(nrows, ncols, width="single|double", labels="(a)")`, `error_band(ax, x, mean, lo, hi, role)`；全部吃 DataFrame，不含项目数字。
- `lib/figure_kit/save.py`：`save(fig, out_dir, name, spec_row, data_files) -> manifest entry`（pdf + png600，实测尺寸写回，`bbox_inches=None`——尺寸以 figsize 为准，越界裁切靠 `tight_layout`）。
- `lib/pdf_kit/figure_probe.py`：`page_box_in(pdf)`, `fonts(pdf)`（pdffonts 解析：名、嵌入、类型）、`text_font_sizes(pdf)`（pdfplumber chars → 字号列表）、`raster_objects(pdf)`（pdfimages -list）、`legend_and_series_count`（可选，从 manifest 取）；`lib/pdf_kit/grayscale.py`：pdftoppm 渲染 → PIL 灰度 → 对 manifest 声明的系列色计算 ΔL*（CIE L*）。
- `check_figure_style.py`（只读；规则名）：`figure_missing`(block) `manifest_missing`(block) `manifest_mismatch`(block：输出 sha/尺寸与盘上不符) `width_mismatch`(block：页框宽与画像列宽差 > 0.05 in) `font_not_embedded`(block) `font_family_mismatch`(block) `font_too_small`(block：< 7 pt) `raster_in_text_layer`(block：数据图/示意图含栅格) `raster_dpi_low`(block：照片类 < 300) `style_version_mismatch`(block：同稿不一致) `grayscale_low_contrast`(warn：ΔL* < 15 且无双编码) `series_without_label`(block) `override_without_reason`(block) `figure_not_in_spec`(block) `spec_without_figure`(block)。
- `build_figure_spec_md.py`（json → md）。
- `draw_figures.py`：`--taskbook`：为 `figure_spec.json` 中缺产物或 `--redraw <name>` 的图生成 `figures/work/任务书.md`（固定头：只能写 `figures/src/make_figures.py`，风格只走 `sci_style.apply(profile)` + `charts.*` + `save.save`，禁止直改 rcParams，数据只从 `evidence/data/` 只读副本读，产物到 `figures/out/`，完成后自报 manifest）+ 逐图规格行 + 契约全文 + `figure_kit` API 摘要；把 `evidence/data/` 复制为只读到 `figures/work/evidence/`；`--go`：`codex_call(kind="draw", sandbox="workspace-write", cwd=figures/work)`；跑完哈希核对 `evidence/data` 未变，把 `work/src` 与 `work/out` 同步回 `figures/src`、`figures/out`；`--dry-run` 只出任务书。
- `review_figures.py --run|--check`：每图一次冷启动 `codex_call(kind="review", images=[png])`，提示词只给图 + 规格行 + 判据（无进度信息）；结果 `verdict`、`recommended_action ∈ {keep, redraw}`；记录按图 sha 失效；`--check` 闸：缺记录 → gap `figure_review_missing:<name>`；`needs_fix` → block `figure_review_needs_fix`。重画预算 4 次（`台账/figures/redraw_count.json`）。
- `assets/contracts/图表风格契约.md`：spec §七 三层表 + `docs/参考/figures4papers_借鉴说明.md` §二 逐条落成条款（语义配色角色、柱图黑边+纹理、y 轴收紧须注明、图例不遮数据、每轴 ≤4 线、误差带口径、柱顶标值条件、多面板一致、pdf.fonttype 42）+ 末尾署名引用行。
- `skills/图表生产/`：`SKILL.md`（何时用/不用、流程、命令、产物与闸、常见坑）+ `references/{风格契约摘要, 图原语API, 常见版式, 逐步教程}.md`。
- 夹具 `lib/tests/fixtures/figures/`：一份合法 `figure_spec.json`（2 图：`fig_ablation` grouped_bar 来自 `synthetic_mape.csv` 派生的一张小表；`fig_trend` line）；由 `charts` 实际画出的合法 pdf/png（测试时生成，不入库）；变异：4.0 in 宽、6 pt 字、栅格文字层、缺 manifest、override 无理由。
- 阶段表：S4 `enabled: true`，`gates: ["check_figure_style.py", "review_figures.py --check"]`（阶段表 gates 支持带参数的条目，2A 顺手支持）。

### 3D. 编译 S6（任务 2D）

- `assets/templates/ieeetran/main.tex.j2`（无 jinja 依赖：用 `string.Template` 的 `$var` 占位）：`\documentclass[journal]{IEEEtran}`；`\usepackage{amsmath,amssymb,graphicx,cite,booktabs,xcolor}`；审阅模式加 `\usepackage[firstpage]{draftwatermark}`（tectonic 可拉）+ `\SetWatermarkText{NOT FOR SUBMISSION}`；`\input{evidence.tex}`；标题/作者块按 `config/authorship.json` 生成署名视图（切片 2 只做署名；匿名视图切片 3）；`$sections`（按 `config/paper.json.sections[]` 顺序 `\input{sections/<name>}`）；`\bibliographystyle{IEEEtran}` + `\bibliography{refs}`（`IEEEtran.bst` 由 tectonic 拉）。
- `build_main_tex.py --mode review|final`（产物 `paper/main.tex`）。
- `compile_paper.py`：`tectonic -X compile paper/main.tex --outdir build/ --keep-logs --keep-intermediates`（第一次联网）；产物 `build/paper.pdf`、`build/main.log`、`build/compile_meta.json`（tectonic 版本、耗时、页数）。
- `lib/pdf_kit/compile_log.py`：解析 `main.log`：undefined references/citations（`LaTeX Warning: Reference … undefined`、`Citation … undefined`）、multiply defined、缺文件（`! LaTeX Error: File … not found`）、`Overfull \hbox` 计数与最大 pt、`! ` 错误。
- `check_compile.py`：`compile_error`(block) `undefined_reference`(block) `undefined_citation`(block) `multiply_defined`(block) `missing_file`(block) `overfull_hbox`(warn：> 阈值 `profile.overfull_pt_threshold` 默认 5 pt，条数 > 10 → block) `pdf_missing`(block)。
- `check_limits.py`：`page_limit_exceeded`(block，画像已核定；未核定 → warn `profile_uncalibrated`) `abstract_too_long`(block/warn 同) `index_terms_count`(block/warn 同)；摘要词数从 `sections/abstract.tex` 去命令后数。
- `check_assembly.py`：`section_missing`(block：`paper.json.sections` 里的文件不存在) `figure_file_missing`(block：`\includegraphics` 目标不存在) `figure_not_planned`(block：目标不在 `figure_spec`/manifest) `planned_figure_unused`(warn) `placeholder_left`(block：`TODO|TBD|XXX|\?\?`) `watermark_missing`(block，review 模式) `evidence_tex_stale`(block：`paper/evidence.tex` sha ≠ S1 产物)。
- `lib/pdf_kit/layout.py` + `check_layout.py`：用 pdfplumber 逐页提取文本；图题 `Fig. N.` 所在页 vs 正文首次 `Fig.~N`/`Fig. N` 引用页 → `float_premature`(warn：图页 < 引用页) `float_too_far`(warn：图页 > 引用页 + 1)；`\includegraphics[width=…]` 解析插入宽度 → `effective_font_size = 源字号 × 插入宽 / 源宽`（源字号取 manifest/figure_probe），< 7 pt → `effective_font_too_small`(block)。
- `check_anonymization.py`（最小）：`paper.json.anonymous=true` 时 PDF 文本与元数据不含 `authorship.json` 作者名/单位 → `anonymization_leak`(block)；`false` 时跳过。
- `build_review_pdf.py`：S6 PASS 后由 runner 调用：复制 `build/paper.pdf` → `输出/审阅稿/paper_REVIEW_ONLY.pdf`，并调 `build_gap_report.py`；`输出/审阅稿/README.md` 写明「未满足投稿条件」与缺口数。
- 夹具 `lib/tests/fixtures/tex/`：最小可编译工程（2 节、1 图、2 条 bib）；变异：删 bib 条目、引用未定义 label、放 `TODO`、图在引用前两页。测试里 tectonic 真跑一次（首跑联网拉包，CI 若离线则 skip 并说明）。
- 阶段表：S6 `enabled: true`，`gates: ["check_compile.py","check_limits.py","check_assembly.py","check_layout.py","check_anonymization.py"]`，`products: ["paper/main.tex","build/paper.pdf","build/main.log"]`，`POST_PASS_BUILDERS["S6"] = ["build_review_pdf.py"]`。

### 3E. 文献 S2（任务 2E）

- `assets/schemas/bib_verification.schema.json`（fable 建）：`{entries: {key: {identity: {status: verified|unverified|conflict, method: crossref|datacite|manual, matched: {title_score, authors_score, year_match, container_match}, doi, source_url, checked_at, material_sha256?, verified_by?{person,time,note}}, claims_supported: [{claim_text, location: {page|section|quote}, verified_by}]}}}`。
- `lib/tex_kit/bib.py`：`bibtexparser` 读写；必填字段表（article: author,title,journal,year,volume?,pages?；inproceedings: author,title,booktitle,year；techreport/misc: title,institution|howpublished,year,url|note）；`\cite{}` 键收集（复用 `tex_kit.parse`）。
- `verify_bib.py`：对每条：有 DOI → `GET https://api.crossref.org/works/<doi>`（失败再试 DataCite `https://api.datacite.org/dois/<doi>`）；无 DOI → `GET https://api.crossref.org/works?query.bibliographic=<title>&rows=3`，取 title 相似度（`difflib` ≥ 0.9）+ 首作者姓 + 年份一致 → 回填 DOI 与 `identity.status=verified`；否则 `unverified`（转人工）。结果写 `bib/verification.json`，原始响应缓存 `bib/cache/<sha>.json`；`--offline` 只读缓存；User-Agent 带邮箱（`config/paper.json.contact_email`）。**不改 `refs.bib` 的条目内容**（只回填 `doi` 字段，且在 verification 里记录）。
- `check_bib.py`（只读）：`bib_parse_error`(error) `key_duplicate`(block) `required_field_missing`(block) `cite_key_unknown`(block：`\cite` 键不在 bib) `identity_unverified`(review gap `bib:<key>` / submission block) `identity_conflict`(block) `manual_record_incomplete`(block：人工记录缺人/时/材料) `positioning_claim_unsupported`(block：`config/positioning.md` 里 `[bib:key]` 标记的论断无 `claims_supported`) `unused_entry`(warn)。
- `config/positioning.md` 格式：表格「最接近工作 | 数据 | 方法 | 指标 | 与我们的区别 | 依据 `[bib:key p.X §Y]`」；`check_bib` 解析 `[bib:key …]`。
- 阶段表：S2 `enabled: true`，`gates: ["check_bib.py"]`，`products: ["paper/refs.bib","bib/verification.json","config/positioning.md"]`；S2_5 的 `soft_depends` 去掉 S2（变硬依赖）。
- 夹具 `lib/tests/fixtures/bib/`：3 条（1 条真 DOI 的经典论文——用 Hyndman & Koehler 2006 `10.1016/j.ijforecast.2006.03.001`；1 条会议论文无 DOI；1 条标准）+ 缓存的 Crossref 响应 JSON（测试离线）；变异：重复键、缺字段、`\cite` 未知键、身份冲突（缓存里题名不符）。
- 真实项目：opus 把 `07_参考文献.md` 21 条转成 `refs.bib`（**不得编造 DOI**；DOI 只能由 `verify_bib` 回填），跑 `verify_bib`（联网），未命中的留 `unverified`。

### 3F. 集成冒烟、审查与验收

1. 真实项目升级到 stages v2（`migrate_stages.py`），A4 的 C2 键与 `experiments.json` 落地。
2. S2：21 条文献核验；`positioning.md` 写 3 行（Hong & Fan 2016 综述、Montero-Manso & Hyndman 2021 全局模型、Bergmeir & Benítez 2012 时序 CV），每行带 `[bib:key]`。
3. S2.5：`review_judgment --phase preflight --run`（真 Codex，J1/J8/J3）；J8 输入 `method_facts.json` 里登记的两条理论主张（「对数空间损失梯度有界」「c*=μ−3σ²/2」）——预期 Codex 至少对前者判 `needs_fix`（切片 1 素材勘察已指出它不成立）→ 主张表按裁决收缩后再过。
4. S4：`figure_spec.json` 两张图——`fig_t1_ablation`（`feature_ablation_t1.csv` 的 `platform_delta_points` 分组柱，按 `verdict` 着色角色，黑边+纹理）、`fig_scoring_curve`（`scoring_curve.csv` 的非对称评分曲线，单栏线图）；`draw_figures --go`（真 Codex）→ `check_figure_style` → `review_figures --run`。
5. S5：实验节补引两图（先引后现）；`section` 复核一次（真 Codex）。
6. S6：`build_main_tex --mode review` → `compile_paper` → 五闸 → `build_review_pdf` → `输出/审阅稿/paper_REVIEW_ONLY.pdf` + `证据缺口清单.md`。
7. 全量 `pytest`；Codex 实施审查（同切片 1 的三段式：指定变异 + 自由探针 + 问题清单）→ 修复轮 → 复审至「可验收」；`docs/验收_v0.2.md`。

## 4. 验收判据（fable 验；对应 spec §十）

| # | 用例 |
|---|---|
| 5 | bib 无核验记录 → review 1（gap）/ submission 2；身份冲突 → 2；定位论断无支持性 → 2；重复键 → 2 |
| 6 | 图 4.0 in → 2；有效字号 6 pt → 2；热力图数据层栅格 → 0；数据图文字栅格 → 2；照片 300 dpi → 0；override 无理由 → 2 |
| 7 | 图题页 < 引用页 → 1；> 引用页 + 1 → 1；`\ref` 未定义 → 2（compile）|
| 8 | 删 bib 条目 → undefined citation → 2 |
| 10 | `CODEX_BIN=fake rc2` → `call_failed`，2；重试 2 次后停；`garbage` → schema 不合 → `call_failed` |
| 11 | fake `needs_fix` 埋点 → preflight `--check` 2 并定位；`pass` → 0；缺 `required_inputs` → `insufficient_evidence{missing_inputs}` → 2 |
| 14 | 复核记录存在、稿件改一字 → 失效；判据版本升级 → 失效 |
| 23（机制） | `--phase final` 四组缺一组 → `final_coverage_incomplete` |
| A1 | review 全链 PASS 后，`run S5 --target submission` → `upstream_not_passed`（S3 在 submission 槽非 PASS），**不再需要复位** |
| A2 | `证据缺口清单.md` 按 `gap_id` 去重、列出现阶段 |
| A3 | 声明侧 `inherited_from` 在 `build_ledger` 就被 schema 拒绝 |
| 端到端 | 真实项目产出 `paper_REVIEW_ONLY.pdf`（双栏、水印、≥2 图、参考文献可见）；`publication_eligible=false` 且缺口清单非空 |

## 5. 节奏

- D1：2A（1 个 opus）。fable 同时建 schema 骨架（review_result / review_packet_manifest / review_record / figure_spec / figure_manifest / bib_verification / experiments / stages v2）与 `审查判断项.json` 骨架。
- D2–D4：2B / 2C / 2D / 2E 四个 opus 并行（各自所有权）。
- D5：2F 集成（1 个 opus，fable 亲跑真 Codex 调用）+ Codex 实施审查 + 修复轮。
- D6：验收 v0.2。

## 6. Codex 设计审查第 1 轮裁决与修订（fable，2026-09-23；**覆盖前文对应条款**）

裁决见 `docs/codex审查/切片2_设计_裁决.md`。以下按任务归并，执行者以本节为准。

### 6A（2A 追加）
1. **资格闭包**：`publication_eligible(X, T)` = X 在 T 槽 PASS 且未失效且未强制，且必要闭包（硬依赖递归；S4 启用后为 S5 硬依赖）内每个阶段同样满足且其 `summary.eligible=true`。`--force` 只允许诊断：强制过的阶段 `forced≠null` → `eligible=false`，下游记 gap `forced_upstream:<S>`。缺口双来源口径（gap finding ∪ Gap 对象）保留。
2. **指纹输入扩展**：阶段表每阶段新增 `rule_inputs[]`（相对 harness 根：`assets/contracts/阶段表.json`、本阶段闸引用的契约/判断项/schema 文件、`config/paper.json` 指向的画像文件）；指纹 = 闭包产物摘要 + `rule_inputs` 摘要 + 直接上游同槽 `summary` 摘要。任一共享文件变化 → 两槽同时重评；纯槽内结果变化只按槽传播。上游同槽由 PASS 变为 FAIL/STALE → 下游同槽 STALE。
3. **迁移**：`migrate_stages.py` 按 v1 记录的 `target` 入对应槽，另一槽 PENDING，记录 `migrated_from_v1: true`；v1 记录无 `summary` 的置 STALE。
4. **阶段表增量（2A 交付，单一真源）**：
   - S1：`products` += `config/experiments.json`；`gates` += `check_experiment_protocol.py`
   - S2：启用；`gates: [check_bib.py]`；`products` 如 3E；S2_5 硬依赖 S1、S2
   - S3：`products` += `figures/figure_spec.json`；`gates` += `check_figure_spec.py`（schema + `data.file` 存在于 `evidence/data/` + `evidence_keys` 存在于台账且非 quarantined）
   - S4：启用；`products: [figures/src/make_figures.py, figures/out/*, figures/figure_manifest.json]`；`gates: [["check_figure_style.py"], ["review_figures.py","--check"]]`（**闸条目为 argv 数组**，2A 改 runner 支持）
   - S5：`depends` += S4（硬）；`gates` += `["review_judgment.py","--phase","section","--check"]`、`["check_citations.py"]`
   - S6：启用；`gates` 五个；`post_pass_builders: ["build_review_pdf.py"]`；`POST_PASS_BUILDERS` 从 `state.py` 移入阶段表字段 `post_pass_builders`
   - 每阶段 `rule_inputs[]` 按上条填
5. **实验协议闸**：跨实验按 `evaluation_pool_id` 追踪——任一实验以 `purpose=selection` 使用过的池，其余实验 `independent_test=true` → block `pool_tainted_by_selection`；`baseline_id` 必须在 `experiments` 内或为 null；`available_at ≤ forecast_origin` 逐条。
6. **缺口报告**：`build_gap_report.py --target T` → `输出/证据缺口清单.<T>.md`；runner 顺序改为「持久化本次 gaps.<T>.json → 后置构建器」；报告把 `upstream_gap:<S>` 展开为 S 的源缺口并在「出现阶段」列合并；未重验（STALE/PENDING）的阶段在报告头标「未重验」。
7. **并发与原子性**：`state.py` 对 `台账/stages.json`、`gaps.*.json`、`figures/redraw_count.json` 的读改写全部在 `fcntl.flock(台账/.lock)` 内完成并原子替换；`codex_calls.jsonl` 在同一锁内追加。
8. **公共 API 冻结（2A 交付，2B–2E 只实现不改签名）**：`lib/review_core/__init__.py` 定义 `call()`/`CallResult`/`FailureKind` 签名与 `FAKE_CODEX` 路径约定（2B 实现）；`lib/figure_kit/manifest.py` 定义 manifest entry 字段（schema 已建）；`lib/pdf_kit/common.py`。

### 6B（2B 追加/覆盖）
9. `codex_call`：每次 attempt 独立 `台账/codex/<call_id>/attempt_<n>/{result.json,events.jsonl,stderr.txt}`；`subprocess.Popen(start_new_session=True)`，超时 → `SIGTERM` 进程组 → 5 s → `SIGKILL` → `wait()` 回收后才允许重试；失败分类 `FailureKind ∈ {timeout, rc_nonzero, no_output, schema_invalid, event_stream_truncated, auth_or_quota, image_missing, lock_busy}`；review 类禁止 `resume`；解析 JSONL 事件取终态（`turn.completed`/`turn.failed`/`error`）与 usage；`config/paper.json.codex_budget{max_calls, max_tokens}` 超出 → 拒绝新调用并保留待核。
10. fake_codex 模式扩到：`negative_rc`（自杀 -15）、`stale_output`（写旧结果不写新）、`child_process`（fork 子孙进程后退出）、`bad_events`（截断 JSONL）、`missing_image`（`-i` 文件不存在时应由调用器先拦）、`lock_busy`（打印 already has an active writer 并退 1）。
11. 结论聚合：请求项集合必须**恰好**全部返回一次，缺/多/重 → `schema_invalid` 失败；顶层 verdict = 各 item 与 issues 的最严者；任一有效 `needs_fix`（任一组）→ block；`insufficient_evidence{missing_inputs}` → error 2；`{insufficient_research_evidence}` → review gap / submission block；`--run` 对输入指纹未变且已有 `needs_fix` 记录的项**拒绝重跑**（只重试 `call_failed`）。
12. 记录指纹：`sha256(canonical_json({phase, section, item_ids, files:[(path, sha)], schema_sha, criteria_version, profile_sha, contract_sha}))`；排除包 id、时间、输出；`--check` 只读重算；调用返回时若指纹已变 → 记录 `superseded` 不生效。

### 6C（2C 追加/覆盖）
13. 工作区固定：`figures/work/{evidence/data/, src/, out/}`；任务书里的路径以工作区为根；调用前后对三处做摘要（原件 `evidence/data`、副本调用前、副本调用后），副本被改 → 失败不同步；`evidence/data` 副本 `chmod a-w`。
14. **复现校验**：控制器在干净工作区自己重跑 `src/make_figures.py`，产物 sha 必须与 Codex 产出一致（或至少 PDF 文本层与 PNG 尺寸一致——以 sha 为准，不一致即失败）；manifest 由控制器从复现运行生成，不采信 Codex 自报。
15. 栅格策略表：`heatmap/spectrogram/photo` 允许栅格对象；`line/bar/scatter/multi-panel/schematic` 零栅格（`raster_object_forbidden` block）；任何图文字层必须可提取（`pdffonts` 非空且 pdfplumber chars 非空），否则 `text_not_extractable` block；字体允许集合按画像（IEEEtran：Times New Roman / Nimbus Roman / STIX Two Text / TeX Gyre Termes）+ 数学字体豁免（STIX/CM/DejaVu Math）。
16. manifest 记 artist 级实际值：`save()` 遍历 `Line2D/Rectangle/Text` 记 color/linewidth/fontsize/hatch/marker；`series[]` 带 color/linestyle/marker/hatch；`n_points`、`sorted_by`、`missing_policy`；`check_figure_style` 用 manifest + 产物双向核；转换 DSL：`filter: "<col> == <v>"`、`sort: "<col> asc|desc"`、`aggregate: "mean(<col>) by <col>"`，检查器复算 `n_points`。
17. `style_version` 必须等于 `图表风格契约.md` 头部 `version`。
18. 灰度用 manifest 实际色计算 CIE L*；预览图另存 `figures/out/_gray/<name>.png` 供目视。

### 6D（2D 追加/覆盖）
19. 编译在 `build/tmp_<ts>/` 干净目录进行（复制 `paper/**`、`figures/out/**`、模板）；tectonic 产 `main.pdf` → 复制为 `build/paper.pdf`；先删旧 `build/paper.pdf`/`main.log`；写 `build/compile_record.json{rc, tectonic_version, bundle, inputs:[(path,sha)], log_sha, pdf_sha, mode, when}`；`deps.json` 由解析 `\input/\include/\includegraphics/\bibliography` + 模板 + `evidence.tex` + `refs.bib` 生成；`check_compile` 先核 `compile_record` 的 inputs 摘要 == 当前，`pdf_sha` == 盘上，`rc == 0`，再看日志。
20. TeX 子集声明：`width=<n>(in|cm|mm|pt)`、`width=<f>\columnwidth|\linewidth|\textwidth`；其余（`scale=`、`\resizebox`、子图包）→ `layout_unsupported`（review warn / submission block）；题注 `^Fig\. \d+\.` 只在 caption 行；正文引用 `Fig\.~?\d+`；插入宽由子集解析，源宽由 manifest。
21. `overfull_hbox`：任一 > `profile.overfull_pt_threshold`（默认 5 pt）→ block；否则 warn。`profile_uncalibrated`：review warn / submission block（**正式覆盖**切片 1 §8-1 的单目标表述）。
22. 水印：`\AddToHookNext{shipout/foreground}{\put(...){\rotatebox{45}{\textcolor{gray!40}{NOT FOR SUBMISSION}}}}`（无新增包；`xcolor` 已在模板）；`check_assembly` 用 `pdftotext -f 1 -l 1` 验首页含 `NOT FOR SUBMISSION`（review 模式）/ 不含（final 模式）。
23. 可复现：`requirements.lock.md` 记 tectonic bundle URL 与摘要（`tectonic -X bundle …` 或首编日志）；夹具编译测试**必须通过**（本机已联网拉过包；离线则该测试失败并在验收记「未完成」，不 skip）。
24. 审阅稿绑定：`输出/审阅稿/README.md` 写 `pdf_sha`、`mode=review`、`gaps.review.json` sha；`build_review_pdf` 只接受 `compile_record.mode == review`。

### 6E（2E 追加/覆盖）
25. 自动核定条件：唯一候选且 `title_score ≥ 0.95` ∧ 首作者姓一致 ∧ 年份一致 ∧ 出版物类型一致（journal/proceedings/book）；多候选或 0.9–0.95 → `unverified` + `candidates[]` 转人工；已有 DOI → 取回元数据逐字段比对，不一致 → `conflict`；HTTP 故障 → `network_error`（保留上次状态，闸记 warn `bib_network_error`）；**不覆盖**已有 DOI。
26. 身份记录绑定 `entry_digest`（规范化 title/author/year/container/doi）+ `response_sha256` + `matcher_version`；`check_bib` 重算 `entry_digest` 不符 → `identity_record_stale`(block)。
27. 人工确认只经 `bib_confirm.py --key K --by <person> --material <file>`；`person ∉ {opus, codex, agent, ai, bot}`；写入带 `material_sha256`；`claims_supported` 绑定 `claim_digest`（论断文本）+ `location` + `material_sha256`。
28. `identity_conflict`：review gap / submission block（与设计稿 §3.3 一致）。
29. 正文引用支持性移到 S5 新闸 `check_citations.py`：`\cite` 键存在；正文中带 `[bib:key …]` 标记的定位论断有对应 `claims_supported`；S2 指纹不包含正文。

### 6F（并行契约）
30. 顺序：2A 完成并验收（含公共 API 冻结、阶段表增量、fake_codex 骨架）后再启动 2B–2E；2C 用 2A 冻结的 `review_core` 存根 + fake 开发，2B 落地后在 2F 换真实调用；共享文件修改一律在 2A 或 2F 由 fable 集成。

## 7. Codex 设计审查第 2 轮裁决与修订（fable，2026-09-23；覆盖 §3/§6 对应条款）

裁决见 `docs/codex审查/切片2_设计_第2轮_裁决.md`。schema 六处已落盘（以磁盘 schema 为准）。

### 7A（2A，已追加给执行者）
1. `eligible(X,T)` = 本次 GateResult 无 error/block/gap ∧ X[T] PASS 且未失效未强制 ∧ 必要闭包每阶段同槽同样成立且 `summary.eligible=true`。
2. 审查记录是所属阶段的产物：S2_5 `products` += `台账/reviews/preflight_*.json`；S4 += `台账/reviews/figure_*.json`；S5 += `台账/reviews/section_*.json`（空 glob 不算缺失）。
3. `stages.v2.schema.json`：PASS ⇒ `fingerprint`/`summary` 非 null 且 `summary.target` == 槽名（已落盘）。

### 7B（2B）
4. 每次 attempt 独立工作目录 `台账/codex/<call_id>/attempt_<n>/work/`；同一 session id 串行（`台账/.lock` 内检查活动调用登记）；`-i` 图片在调用前用 PIL 打开验证可解码，否则 `image_missing`。
5. `review_result` 项级 `reason`：任一 item `insufficient_evidence{missing_inputs}` → 整体 error 2；只有 `insufficient_research_evidence` 的 → 缺口。`review_record.status`：调用返回时指纹已变 → `superseded`；事后判据/输入变化 → `invalidated`（由 `--check` 标记，不删除）。
6. `审查判断项.json` 改为 `required_inputs_by_phase`（已落盘）；`review_core.packet` 按 phase 取输入；J10 缺 `near_duplicate_report` → `missing_inputs`。

### 7C（2C）
7. **预期绘图数据**：`draw_figures`/`check_figure_style` 的控制器侧按 `figure_spec` 的 `data + transform + series` 用 pandas 计算每个系列的 `(x, y)`，写入 manifest `plot_data[]`（`expected_sha256`）；`figure_kit.save()` 从实际 artist 提取 `(x, y)`（`Line2D.get_xydata()` / `Rectangle` 高度）写 `actual_sha256`；不等 → `plot_data_mismatch`(block)。删除 §6C-14 的「或至少……」，复现以 sha 为准，固定 `SOURCE_DATE_EPOCH=0`、`metadata={"CreationDate": None}`。
8. 文字层要求按 kind：`photo` 允许无文字层（`text_objects=0` 合法）；其余 kind 必须 `pdffonts` 非空且 chars 非空；`heatmap/spectrogram` 允许栅格但仍要求文字层可提取。
9. `figure_manifest` 的 `artists[]`、`layers`、`series[].{linestyle,marker,hatch}`（可 null）已入 schema，`save()` 必填。

### 7D（2D）
10. `layout_unsupported`：review warn **但** `eligible=false`（记为 gap `layout_unverified:<fig>`）；submission block。
11. 编译强制 `--bundle <requirements.lock.md 锁定的 URL>`（tectonic `-X compile --bundle`），`compile_record` 记 bundle URL 与摘要。
12. 水印可见性：`check_assembly` 除 pdftotext 文本外，用 `pdftoppm -f 1 -l 1 -r 50` 渲染首页，PIL 检查页面中部 45° 带状区域灰度像素比例 > 阈值（`assets/contracts/图表风格契约.md` 记阈值来源），两者都过才算可见。

### 7E（2E）
13. 自动核定增加 `container_identity_match`：规范化（小写、去标点、常见缩写展开表）后的期刊/会议名相等；不等 → `unverified` + 候选。
14. 人工确认：只承认用户放置的 `bib/confirmations/<key>.txt`（人手写：姓名、日期、依据材料文件名），`bib_confirm.py --key K` 读取它、计算材料摘要写入 `verified_by`；文件不存在 → 拒绝；agent 不得生成该文件（写进 skill 红线与 `.gitignore` 例外）。
15. 必查论断登记：`config/positioning.md` 每一行都必须有 `claims_supported`；`check_citations.py` 另用启发式（句含 `\cite` 且含比较性词：outperform|superior|unlike|lacks|fails|cannot|first|only|novel|better than|worse than）找出未带 `[bib:key]` 的句子 → warn `unregistered_comparative_claim` 交 J9；带标记的必须有支持记录，否则 block。

### 7F
16. §6F-30 不变；2A 完成后 fable 验收再放 2B–2E。

### 7G（第 3 轮两条阻断，fable 2026-09-23）
17. **只读职责**：`review_judgment --check`、`review_figures --check`、`check_figure_style` 一律只返回计算所得状态（`valid/superseded/invalidated` 与原因）；持久化 `review_record.status` 由 runner 在 `台账/.lock` 内完成（`state.py` 的 `run()` 在跑闸前调用 `review_core.verdict.refresh_records(project)` 重算并落盘，然后再跑闸）；`figure_manifest.json` 只由 `figure_kit.save()` 与 `draw_figures`（控制器侧复现运行）写入，`check_figure_style` 在内存里重算 `plot_data` 预期并比对，**不修写被检文件**。
18. **未登记比较论断**：`check_citations.py` 对启发式发现且无 `[bib:key]` 的句子产生 gap `citation_support_unreviewed:<section>:<行>`（review 可继续但 `eligible=false`；submission block）；`审查判断项.json` 的 J9 `phases` 加 `section`（本切片 S5 的 section 复核即可闭合该缺口：J9 `pass` 且记录有效 → 缺口视为已复核，`check_citations` 读取有效 section 记录判定）；确认属于必查论断且缺支持记录的仍 block。

### 7H（第 4 轮一条阻断，fable 2026-09-23）
19. **J9 输入去循环**：新增构建器 `build_citation_candidates.py`（S5 写作后、复核前由 runner 调用，也可手跑）→ `台账/citation_candidates.json`：只含正文候选论断（section、行号、句子摘要 `claim_digest`、涉及的 `\cite` 键、是否带 `[bib:key]` 标记），**不含**任何缺口状态、J9 结论或时间戳。J9 section 阶段的 `required_inputs_by_phase.section` 用 `citation_candidates`（不用 `citation_report`）。`check_citations.py` 的闸结果（含 `citation_support_unreviewed:*` 缺口）由 runner 落盘到 `台账/gaps.<target>.json`，**不进入** J9 的指纹前像；`check_citations` 判定「已复核」只看有效 J9 section 记录是否覆盖了该候选的 `claim_digest`。

## 8. 2A 验收与裁决（fable，2026-09-23）

**2A 验收：通过。** 复验 740 绿；A1（分槽：submission 探针不冲掉 review、`upstream_not_passed` 同槽要求）、A2（缺口清单按 gap_id 去重、出现阶段列、最早阶段责任）、A3（声明侧 `inherited_from` 在 schema 层被 `build_ledger` 拒）均有实测。

| # | 裁决 |
|---|---|
| 1 README / 2 gaps.schema / 7 manifest 建议 | fable 已改（README 两槽语义；`gaps.<target>`；manifest `kind` 枚举对齐、`overrides_applied.items{key,value,reason}`） |
| 3 用例映射表 | 2F 更新（2b-3、20-4、D6 表第 1 行、schema 引用） |
| 4 规则登记 | runner `forced_upstream`(gap)；`upstream_target_mismatch` **废止**；`check_experiment_protocol`：`experiments_missing` `experiment_schema_invalid`(含 id 重复/日期不可读) `information_after_origin` `pool_tainted_by_selection`(含 selection 实验自标 independent) `baseline_fk_missing` `ledger_experiment_unknown`（均 block） |
| 5 阶段表确认 | `check_figure_spec.py` **归 2C**；S5 的 `review_judgment --phase section --check` 不带 `--section`（`--check` 遍历全部应审写作单元，§6A-4 为准，§3B 的 `--section` 只在 `--run` 时可选）；S6 products 含 `compile_record.json`/`deps.json` 采纳；S4 `rule_inputs` 的 `图表风格契约.md` 由 2C 交付；`not_implemented` 切片号采纳（preflight_review 切片 2；journal_scope / baseline_fairness 切片 3） |
| 6 `call()` 无 `resume` | fable 已加 `resume: str | None = None`，仅 `dialog` 允许，`review`/`draw` 传入 → ValueError |
| 8 scope 缺口 owner 文案 | 改为按缺的 scope 定：缺 `computation` → `研究团队（证据核验）`，缺 `generalization` → `研究团队（补泛化评估）`；**归 2B**（同时改 `check_research_readiness`） |
| 9 迁移后一律 STALE | 接受：迁移只保留记录与来源标记，阶段需逐个重跑 |
| 10 dag 夹具去 rule_inputs 算指纹 | 接受 |

2B–2E 现在可以并行启动（§6F-30）。所有权表（§2）补充：`check_figure_spec.py` → 2C；`build_citation_candidates.py` → 2E（与 `check_citations.py` 同属）；`review_core/verdict.refresh_records` 实现 → 2B。

## 9. 2E 验收与裁决（fable，2026-09-23）

**2E 验收：通过（待全量绿后复核）。** 2E 自测 163 绿；验收 5 四子项实测一致（5-2 身份冲突按 §6E-28：review 1 / submission 2，**计划 §4 的「→ 2」改为「review 1 / submission 2」**）；十处「先红后绿」反例。全量 16 红全部来自 2B 进行中的 `check_research_readiness` 改动，2B 已被告知。

| # | 裁决 |
|---|---|
| 1 S2 指纹漏输入 | fable 已把 `bib/cache/*`、`bib/confirmations/*`、`bib/materials/*` 加进 S2 products |
| 2 候选清单接线 | 阶段表新增字段 `pre_gate_builders`（S5 = `build_citation_candidates.py`），S5 products += `台账/citation_candidates.json`；**2F 在 `state.run()` 实现顺序 refresh_records → pre_gate_builders → gates** |
| 3 规则挪位 | `cite_key_unknown`、`unused_entry` 归 `check_citations`（S5），§3E 表以此为准 |
| 4 新规则登记 | `check_bib`：`identity_record_unbacked` `manual_record_unbacked` `positioning_empty` `bib_verification_invalid` `bib_missing` `positioning_missing`；`bib_confirm`：`confirmation_missing` `confirmation_invalid` `confirmer_is_agent` `material_missing` `bib_key_unknown` |
| 5 `bib_confirm --claims-only` | 采纳：`claims_supported` 只能来自人手写的确认文件里的「论断/定位/原文」块 |
| 6 与 2B 的约定 | 已转发 2B（J9 `target_ids` 含 `claim:<digest>`；失效保留 `target_ids`） |
| 7 `contact_email` | 2F 在真实项目 `config/paper.json` 加 |
| 8 bibtexparser | `requirements.txt` 改 `bibtexparser>=2.0`，lock 由 2F 实测回填 |
| 9 schema note | `identity.note` 已加（可选） |
| 10 a1_chain 桩 | 2F 把 `check_bib`/`check_citations` 换回真闸 |

## 10. 2D 验收与裁决（fable，2026-09-23）

**2D 验收：通过（待全量绿后复核）。** 2D 自测 149 绿，夹具工程真跑 tectonic 0.45 s，验收 7/8 四子项一致，十处「先红后绿」变异；水印文字层 + 像素双验（review 可见 / final 不得有 / 白字判缺）。全量 18 红：2B 进行中的 readiness + 阶段表新增 S5 产物 `台账/citation_candidates.json` 尚未由 runner 的 `pre_gate_builders` 生成（2F 接线）。

| # | 裁决 |
|---|---|
| 1 bundle 锁 | fable 已写进 `requirements.lock.md`（URL + 摘要） |
| 2 水印阈值来源 | 归 2C 的 `图表风格契约.md` 加「水印判定」节：50 dpi、灰度 185–225、斜带比例 ≥ 0.15 且比对照带高 ≥ 0.15；实测有水印差 0.30–0.32、无 −0.01～0.01（fable 已转 2C） |
| 3 偏离认定 | 采纳：模板加 `\usepackage[T1]{fontenc}`（XeTeX 下否则退成 Latin Modern）；水印文字层用 `pdftotext -raw`；水印 56 pt 粗体无衬线 `gray!40` |
| 4 新规则登记 | `check_compile`：`log_missing` `log_sha_mismatch` `bundle_digest_mismatch` `missing_character`(block) `bundle_unlocked`(warn)；`check_limits`：`abstract_missing`(warn)；`check_assembly`：`sections_unconfigured` `main_tex_stale` `watermark_present`(block) `authorship_missing`(warn)；`check_layout`：`layout_manifest_missing` `float_unreferenced`(warn)；`check_anonymization`：`anonymization_unverifiable`(block)，`submission_mode: double_blind` 视同匿名；构建器：`compile_failed` `not_review_build` `anonymous_view_not_implemented` |
| 5 2F 前提 | 真实项目 `paper.json` 加 `sections[]`、`index_terms[]`、`contact_email`；建 `config/authorship.json`；`refs.bib` 至少被 `\cite` 一次；台账 `unit` 改英文（`points`），否则 `missing_character` 阻断；需要 2C 的 manifest |
| 6 后置构建器 target | 2F 在 `state.run()` 把 `--target` 透传给 `pre_gate_builders`/`post_pass_builders` |
| 未完成 | 编译模式与 target 耦合、`figure*`/`\linewidth` 真编译覆盖、字形实测字号、PDF 逐字节复现（`SOURCE_DATE_EPOCH`）→ 切片 3 登记 |

## 11. 2B 验收与裁决（fable，2026-09-23）

**2B 验收：通过（待全量绿后复核）。** 2B 自测 118 绿；假 Codex 16 种故障形态（含进程组清理、孙进程回收、`auth_or_quota` 不重试、锁竞争）；用例 10/11/14/23 全部实测；2E 的 J9 约定已接上。14 条既有测试因夹具缺 preflight 输入而红，2B 给的补丁 fable 已应用（口径：缺**记录** → gap `preflight_missing:<J>`；缺**输入文件** → error 2）。

| # | 裁决 |
|---|---|
| 1 补丁 | 已应用；`preflight_review` 固定缺口废止，改为 `preflight_missing:J1/J3/J8`（owner `opus（运行独立复核）`） |
| 2 两条 `product_missing` | 阶段表 S5 新产物 `台账/citation_candidates.json` 需 runner `pre_gate_builders` 接线 → 2F |
| 3 `symbols.json` | fable 已加进 S1 products；真实项目 2F 补 `config/symbols.json`、`experiments.json`、`positioning.md`、`bib/verification.json`、`codex_budget` |
| 4 `--output-schema` 严格性 | 2F 真调用验证；若 Codex 拒收 `allOf/if/then`，用去条件的「宽 schema」交给 `--output-schema`，本地再用完整 schema 校验（写进 `codex_call` 的 `schema_for_cli()`） |
| 5 record 无 `section` 字段 | 接受：编进 `record_id` + `fingerprint_inputs.section` |
| 6 `figure_*` 记录刷新 | 2C 提供 `figure_kit.review_fingerprint(record, root)`；2F 让 `refresh_records` 调它 |
| 7 2C 处理 `BudgetExhausted`/`CodexUnavailable` | 已转 2C |
| 8 契约 `_说明` | fable 已改（映射真源 `packet.LOGICAL_INPUTS`） |
| 9 自定口径 | 全部采纳（不重试类、预算计数、`turn.failed` 归 truncated、多记录取最严、`superseded` 终态、`evidence_seen` 全覆盖、`--section` 只配 `--run`） |
| 10 孤儿 sleep | 采纳；假 Codex 缺省睡 8 s |

## 12. 2F · 集成冒烟（fable 2026-09-23 定稿；opus 执行，真 Codex 调用由 fable 亲跑或在 fable 授权下由 opus 跑）

**前置（fable 已做）**：runner 接 `pre_gate_builders` 与 `--target` 透传（`state.py`）；S1 products += `symbols.json`；S2 products += bib 缓存/确认/材料；S5 products += `台账/citation_candidates.json`；2B 补丁已应用；全量 1325 绿。

### 12.1 真实项目升级与补齐（`projects/20260922_城市负荷预测/`）
1. `migrate_stages.py` → stages v2（迁移后各阶段 STALE，按下面顺序逐个重跑）。
2. `config/paper.json` 补：`sections: ["abstract","introduction","method","experiments","conclusion"]`（缺的节由 opus 按大纲写最小英文正文，**数字只用 `\EV`**）、`index_terms`（5 个）、`contact_email`（用户邮箱 user@example.com 只用于 Crossref User-Agent）、`codex_budget {max_calls: 40, max_tokens: 2000000}`、`anonymous: false`。
3. `config/authorship.json`（占位作者「Author A」等 + `ai_use` 记录：系统 Claude/Codex、涉及节、范围）、`config/symbols.json`（≥5 个符号：y, p, pe, coef, w）、`config/experiments.json`（2A 夹具的 E_baseline/E_final/E_T1_01/E_T1_01_pre 迁入）、`config/reuse_sources.json` 已有则核对。
4. 台账：`unit` 改英文（`分` → `points`；`pp` 保留）；C2 改引 `t1.abl.T1-01.platform_delta`；重跑 `build_ledger` → `build_evidence_tex` → `run S0`（1）→ `run S1`（0）。
5. `method_facts.json` 登记两条理论主张（「对数空间损失梯度有界」「c* = μ − 3σ²/2」）与其假设，供 J8 preflight。

### 12.2 S2 文献
6. 把 `07_参考文献.md` 21 条转成 `paper/refs.bib`（**不得编造 DOI**）；`config/positioning.md` 三行（Hong & Fan 2016；Montero-Manso & Hyndman 2021；Bergmeir & Benítez 2012）带 `[bib:key p.X §Y]`；`verify_bib.py`（联网，UA 带 contact_email）；未命中留 `unverified`；三条定位论断的 `claims_supported` 通过 `bib/confirmations/<key>.txt`（**由 fable 手写**，opus 不得生成）+ `bib_confirm.py --claims-only`。`run S2 --target review` 预期 1（有 unverified 缺口）。

### 12.3 S2.5 前置复核（真 Codex）
7. `review_judgment.py --phase preflight --run`（J1/J8/J3）；若 `--output-schema` 被拒 → 按 §11-4 用宽 schema；J8 预期对「梯度有界」判 `needs_fix` → fable 裁决后收缩主张（`claims.json` 措辞与 `method_facts` 改）→ 重跑；`run S2_5 --target review` 预期 1（研究缺口：pending 键、not_implemented ×2）。

### 12.4 S3/S4 图表（真 Codex 画）
8. `figures/figure_spec.json` 两图：`fig_t1_ablation`（bar；`evidence/data/feature_ablation_t1.csv` 的 `platform_delta_points` 按 `id` 排序，系列按 `verdict` 映射角色：有效→proposed、有害→contrast、其余→neutral；黑边+纹理；单栏）、`fig_scoring_curve`（line；`evidence/data/scoring_curve.csv`；单栏；标注非对称性）。数据文件复制到 `evidence/data/`（来源登记）。`run S3`（含 `check_figure_spec`）。
9. `draw_figures.py --taskbook` → 审阅任务书 → `--go`（真 Codex）→ 控制器复现 → `check_figure_style` → `review_figures.py --run`（真 Codex）→ `run S4 --target review`。重画预算 4。
10. `paper/sections/experiments.tex` 先引后现两图（`\includegraphics[width=\columnwidth]{...}`）；`review_judgment.py --phase section --run --section experiments`（真 Codex）；`run S5 --target review` 预期 1。

### 12.5 S6 编译与审阅稿
11. `build_main_tex.py --mode review` → `compile_paper.py` → `run S6 --target review`（五闸；`profile_uncalibrated` warn；`missing_character` 必须 0）→ 后置 `build_review_pdf.py` → `输出/审阅稿/paper_REVIEW_ONLY.pdf` + `证据缺口清单.review.md`。
12. `status` 两列表格贴回；`publication_eligible[review]` 预期不含 S2_5 及下游（缺口）；`run S6 --target submission` 预期 `upstream_not_passed`。

### 12.6 收尾
13. 用例映射表：切片 2 的用例（5/6/7/8/10/11/14/23/A1/A2/A3/端到端）逐行勾选并附实测；切片 1 旧口径行（2b-3、20-4、D6 表第 1 行、stages schema 引用）更新。
14. `test_2a_a1_chain.py` 的桩换回真闸；README「一轮命令」按切片 2 更新；`VERSION` 0.2.0 变更记录；`requirements.lock.md` 实测版本回填（bibtexparser 等）。
15. 回传：每步退出码、`status`、审阅稿 PDF 页数与首页水印、缺口清单、Codex 调用台账摘要（次数/token/失败分类）。

**2C 验收：通过。** 155 绿；验收 6 全部子项实测；复现/证据篡改/预算耗尽分支齐。裁决：重画计数器路径定为 `figures/redraw_count.json`（§3C 文字改）；规格约定「x = `data[i].columns[0]`、系列列可带 `<col> | <group col> == <value>` 行选择」写在契约 §八，schema 显式字段留切片 3；manifest 字段含义已写进 schema description；`refresh_records` 对 `phase=="figure"` 记录调 `figure_kit.review_fingerprint(record, root)`（**2F 接线**，2B 的 `verdict.py`）；每图一条当前记录 `台账/reviews/figure_<name>.json`；契约 version 维持 1.0；画像加 `figure_font_family`（fable 已加 TII=serif）；`_gray/` 进 S4 指纹可接受。

**2F 图表细节**：`fig_t1_ablation` 系列按 2C 建议 `platform_delta_points | verdict == 有效`（proposed）与 `verdict == 有害`（contrast），`grouped_bar(dodge=False)`；真 Codex 画图沙箱需能读 harness `lib/` 与跑 `uv`（任务书已写命令）。

**真 Codex 调用授权**：2F 的 opus 可以在 `codex_budget{max_calls: 40}` 内跑真 Codex（preflight 3、画图 ≤2+4 重画、图复核 2、section 1）；每次调用落台账；额度报错（`auth_or_quota`）时停下回传。

**S2 人工确认**：`bib/confirmations/*.txt` 只能由用户手写（fable 也是 agent，不代写）。用户未提供时 S2 会因 `positioning_claim_unsupported` FAIL；2F 用 `run S2_5 --target review --force --reason "S2 定位论断待用户手写确认"` 越过，下游记 `forced_upstream:S2_5`、资格 false——**如实写进审阅稿 README 与验收记录**。

## 13. 占位图模式（用户决定，fable 2026-09-23）

Codex 工作区额度用尽 → 切片 2 的真 Codex 步骤全部改为「缺记录缺口」，图表改为**占位图**：

1. `draw_figures.py --placeholder`（2F 实现，2C 文件授权改）：对 `figure_spec.json` 每张缺产物的图，用 `figure_kit` 生成同列宽的占位图（pdf + png600）：外框 + 图名 + kind + 任务书里该图的绘图提示词（自动换行、8 pt）；manifest 条目 `placeholder: true`、`placeholder_prompt`；`plot_data/artists` 按占位内容如实记录（不伪造数据）。
2. `check_figure_style`：`placeholder: true` 的条目 → gap `figure_placeholder:<name>`（review 1 / submission 2），跳过 plot_data/风格/栅格判定；其余条目照常。
3. `review_figures --check`：占位图 → 已有 `figure_review_missing:<name>` 缺口即可。
4. `review_judgment --phase preflight|section --check`：无记录 → 已有 `preflight_missing:<J>` / `section_review_missing:<sec>` 缺口，不调 Codex。
5. S6 编译照常（占位图是真实 PDF 文件）；审阅稿 README 与缺口清单如实列出「N 张图为占位、M 项复核缺记录」。
6. 额度恢复后：`draw_figures --go` 替换占位图（manifest 由控制器重生成，`placeholder` 消失）→ `review_figures --run` → `review_judgment --run` → 重跑 S4/S5/S6。

## 14. 2F 验收与裁决（fable，2026-09-23）

**2F 验收：通过（审阅稿级）。** fable 复验：1350 绿；审阅稿 3 页 IEEEtran 双栏、首页水印可见（像素比 0.41 vs 对照 0.11）、正文数字全部走 `\EV`、14 条文献可见；两图为占位（框内印提示词）；缺口清单 28 条研究缺口如实列出。副本探针：S6 submission → `upstream_not_passed`；改正文不重编 → `compile_inputs_stale`；篡改 PDF → `pdf_sha_mismatch`；`.tex` 行内授权 + 隔离键 → warn + 2 block；篡改占位图 → `manifest_mismatch`。Codex 额度用尽前的 8 次真调用（J1/J3/J8 preflight）已落台账并驱动主张收缩（J8 证伪「梯度有界」）。

| # | 2F 发现 | 裁决 |
|---|---|---|
| 1 `--output-schema` 拒收 `allOf` | `schema_for_cli()` 采纳（宽 schema 交 CLI，本地全 schema 校验） |
| 2 画图沙箱 `uv` | 任务书改用控制器解释器，采纳；真 Codex 验证待额度 |
| 3 `judgment.run` 在 `auth_or_quota` 后仍起下一项 | 切片 3 修：遇 `auth_or_quota` 立即停 |
| 4 主张冻结后无重新准入路径 | 归档旧锁可接受；切片 3 加 `unfreeze_claims.py --reason`（留痕） |
| 5 `check_numbers` 无数学常数/式号允许列表 | **切片 3 优先项**（设计稿 §3.2）：方法节需要公式；实现 equation 环境内数字的上下文规则 + 符号表绑定 |
| 6 `E_T1_04` 选参信息集 | 裁决：`information_after_origin` 只对 `purpose=evaluation` 生效；`selection` 实验允许平台反馈但污染评估池。切片 3 改 `check_experiment_protocol` 后登记 E_T1_04 |
| 7 IEEEtran.bst 改题名大小写 | 切片 3：`entry_digest` 规范化时剥离花括号，使 `{Title}` 保护不致记录失效 |
| 8 闸前构建器打印标签 | 切片 3 顺手改 |
| 断言表冻结人 | 当前 `opus-2F（fable 审定待补）`：fable 审定通过（断言 a1–a4 与台账/主张一致），冻结人改为 fable 由切片 3 的 `--by` 重签 |

**未完成（等外部条件）**：Codex 额度 → 真图、图复核、节级复核、preflight 重审、切片 2 实施审查；用户 → `bib/confirmations/*.txt`；研究团队 → 4 个 pending 键的 computation 核验、J1 列出的数据版本/实现配置/μ、σ² 取值。

## 15. 2G · 试用稿拼装（用户 2026-09-23 决定；opus 执行；fable 验收）

**用户决定**：本稿为不署名、不投出的**试用稿**；取消「agent 不得代写文献确认」红线——实现为模式开关 `config/paper.json.trial_mode: true`（正式模式规则不变；trial 项目禁止出投稿包）。

任务：
1. **trial_mode**：`bib_confirm.py --trial`（仅 `trial_mode=true` 时可用；跳过代理名黑名单；记录 `verified_by.person="agent(trial)"`、`trial: true`——schema `verified_by` 加可选 `trial` 布尔，fable 已改）；`check_bib` 对 trial 记录记 warn `trial_confirmation`（不阻断）；`build_submission`（切片 3）须拒绝 trial 项目。为 3 行定位论断与 10 条 unverified 文献生成确认文件（内容据 refs.bib 与你能核对的公开元数据，材料写 `bib/materials/<key>_trial.txt` 内含核对说明）→ `run S2 --target review` 应 0/1。
2. **重新准入不强制**：S2 PASS 后 `run S2_5 --target review`（不带 `--force`；主张表已冻结，若需改主张先归档旧锁），下游 `forced_upstream` 消失。
3. **数学常数允许列表 + 方法事实宏**（切片 3 优先项提前）：`assets/contracts/数学常数允许列表.json`（`["0","1","2","3","4","10","100","0.5","1.5","1e-3"]` 等 + 式号/上下标数字规则）；`build_method_facts_tex.py` 从 `config/method_facts.json` 生成 `paper/method_facts.tex` 的 `\MF{key}` 宏（超参、窗口长度等）；`check_numbers`：数学环境（`equation/align/$…$/\[ \]`）内数字若在允许列表或为上下标/式号 → 放行，否则仍 `naked_number`；`\MF{}` 参数为豁免区且键必须存在（`unknown_fact_key` block）。测试 `test_2g_*.py` 正反。
4. **写足各节**（英文，IEEE 风格，只用 `\EV`/`\MF` 引数）：Abstract（≤200 词）、Introduction（问题—现状—缺口—贡献条目 3 条—结构句）、Related Work（引 ≥10 条 refs，含 positioning 三行）、Method（对数比目标、春节相对基线、分行业形状、风险敏感偏移 c* 的公式与 J8 收缩后的假设说明）、Experiments（数据与评分规则、主结果、消融叙述引占位图、局限）、Conclusion；断言表按段更新并重新冻结（`--by fable-2G-审定`）；`review_judgment --check` 缺记录照旧记缺口。
5. **匿名作者块**：`build_main_tex` 增 `--anonymous`：作者行 `Anonymous (trial draft)`、无脚注、无简介；`paper.json.anonymous=true`；`check_anonymization` 应 0。
6. 编译 → 审阅稿；`status` 两列；缺口清单；README 状态摘要写明「试用稿：文献确认为 agent 代写」。
7. 回传：每步退出码；PDF 页数；各节字数；Codex 调用 0；改动文件；bug 与绕开。

## 16. 2G 验收与裁决（fable，2026-09-23）

**2G 验收：通过（试用稿）。** 1410 绿；5 页匿名审阅稿，六节 3536 词，21 条文献，两张真图（Codex 画、按图复核意见重画一次；柱图黑边+斜纹+带符号数值行，曲线图 y 从 0 起、虚点线区分）；S0–S6 review 槽全 PASS 且无强制；`missing_character`/`effective_font_too_small`/`check_anonymization` 均 0。

| # | 裁决 |
|---|---|
| a 画图调用结果被当 JSON 解析 | 采纳修复（无 schema 不解析，只要求结果新鲜非空）；首次产物的回收走原有复现核验流程，可接受 |
| b 重画任务书不带复核意见 | 切片 3：任务书附上上一轮 `review_figures` 的 issues |
| c `NUMBER_RE` 把 GEFCom2014 抓成 014 | 切片 3：数字前为字母/数字则不起始匹配（改正则需同步测试） |
| d README 自相矛盾 | 采纳修复 |
| e S1 加 `method_facts.tex` 牵动夹具 | 采纳（指纹重算 + a1_chain 加一行） |
| f-1 允许列表未进 S5 rule_inputs | fable 已加 |
| f-2/3/4/5 | 登记：任务卡「未实施」措辞 2H 顺手改；bst 大小写见 §14-7；`\MF` 不进题注写进 skill；`build_submission` 拒绝 trial（切片 3） |
| 预算 | `codex_budget` 提到 60 次 / 600 万 token；2H 补跑图复核、preflight、六节 section 复核 |
| skill 文档未更新 | 2H：逐节撰写（`check_numbers` 数学环境规则、`\MF`）、拼装编译（`--anonymous`）、文献核验（`trial_confirmation`） |

## 17. 2H 验收与裁决（2026-09-23）

**2H 验收：部分完成。** 两张新图 Codex 复核均 `pass/keep`（无重画）；J8 第 2 轮 5 条、J3 第 2 轮 3 条意见已落到事实表/符号表/定位表/Related Work；J1 补了信息集、折协议、最终重训三条事实。第 4 次 preflight（J3）遇 `auth_or_quota` 停止；六节复核、S2_5–S6 重跑、审阅稿重建未做。1410 绿。

| # | 裁决 |
|---|---|
| 1 复核方把「项目无某研究记录」报成 `missing_inputs` | **`missing_inputs` 的判定权归控制器**：`packet.py` 已按 `required_inputs_by_phase` 核实证据包完整时，复核方返回的 `insufficient_evidence{missing_inputs}`（项级或顶层）一律降级为 `insufficient_research_evidence` → 研究缺口（review 1 / submission 2），记录里保留原始 `reason` 于 `reviewer_reason_raw`；只有控制器自己发现缺文件才是 error 2。实现在 `review_core/verdict.py` 聚合前一步，测试先红后绿 |
| 2 `judgment.run` 遇 `auth_or_quota` 不停 | 本轮一并修：同一次 `--run` 内任一调用 `auth_or_quota`/`BudgetExhausted` → 其余项不再发起，记 gap `review_budget_exhausted` |
| 3 STALE 后 `status` 仍显示旧缺口 | 显示问题，切片 3 |
| 4 b/b̃ 口径与「先裁剪后偏移」的正文措辞 | 2I 写进 method 节（据技术报告原文，标注「实现未核对」） |
| J3 `call_failed` | 试用稿：`run S2_5 --target review --force --reason "J3 前置复核调用因 Codex 额度用尽失败（call_failed）；试用稿"`；下游 `forced_upstream:S2_5`；README 状态摘要如实写 |
| 步骤 5（skill 文档） | 2I 做 |

## 18. 2I 验收与收尾登记（2026-09-23）

**2I 验收：通过（试用稿终版）。** 1433 绿；审阅稿 5 页、正文 3643 词、字体全嵌入；两图 Codex 复核通过；J1/J8 按 §17-1 改判为研究缺口；缺口去重 21 条。

更正 §17 的 J3 行：runner 的 `--force` 只越过**上游**未 PASS，越不过阶段自己的闸，所以 S2_5 保持 FAIL，强制记在 **S3**（`forced_upstream:S3`）。是否让 `--force` 能越过本阶段阻断，切片 3 再议（倾向不允许：阶段自身阻断只能修，不能强制）。

收尾登记（切片 3）：`review_record.reviewer_reason_raw` 已加进 schema，`verdict.py` 可改为写该字段而非 message 前缀；`test_2b_review_judgment.py::test_codex_reported_missing_inputs_is_error` 改名；任务卡模板 §5/§6 与 `build_writing_tasks.py:164-165` 的「未实施」措辞；`outline.md`/断言表 method.p3 的 outline_text 与新正文矛盾，需改后重新冻结；Codex 额度恢复后补跑 J3 preflight 与六节 section 复核。
