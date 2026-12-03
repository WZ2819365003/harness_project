---
name: 拼装编译
description: S6「拼装与编译」：由 IEEEtran 模板生成 main.tex、用 tectonic 在干净临时目录编译、过五道只读闸（编译/篇幅/拼装/版面/匿名），PASS 后出带首页水印的审阅稿。当用户要「生成 main.tex」「编译论文/出 PDF」「tectonic 报错」「check_compile / check_limits / check_assembly / check_layout / check_anonymization 报错怎么办」「审阅稿在哪」「水印没了/水印看不见」「PDF 是不是最新的」「图太小/字号不够」「图在引用前面」「锁定 tectonic bundle」「匿名作者块 / --anonymous / Anonymous (trial draft)」「审阅稿 README 的状态摘要怎么读」「图问题清单 / 带问题出件的图写在哪」时触发。给出命令序列、产物、每道闸的规则与退出码、常见坑（旧 PDF 假绿、bundle 锁定、水印可见性）。
---

# 拼装编译（S6）

S6 把 `paper/sections/*.tex`、`paper/evidence.tex`、`paper/refs.bib` 与 `figures/out/*` 拼成
IEEEtran 双栏稿件并编译。**判定只在五道只读闸里**；构建器（`build_main_tex` / `compile_paper` /
`build_review_pdf`）只写产物。审阅稿永远带首页水印 **NOT FOR SUBMISSION**，永远「未满足投稿条件」。

## 一轮命令

```bash
export SCI_PROJECT=projects/<项目名>        # 长流程先把项目钉死
R="uv run --python 3.12 --with-requirements requirements.txt python"

# 0. 前提：config/paper.json 有 sections[]（章节顺序唯一真源）；最好有 config/authorship.json
# 1. 生成 main.tex（review = 首页水印；final = 无水印）
#    匿名项目（paper.json.anonymous:true 或 submission_mode:"double_blind"）自动出匿名作者块，不用加 --anonymous
$R lib/scripts/build_main_tex.py --mode review
# 2. 在 build/tmp_<ts>/ 干净目录编译（首编联网拉包；之后可 --only-cached 禁网）
$R lib/scripts/compile_paper.py
# 3. 跑 S6（五闸 → 先落 台账/gaps.review.json → PASS 后自动 build_review_pdf）
$R lib/scripts/harness_run.py run S6 --target review
# 单跑某道闸：
$R lib/scripts/check_compile.py --target review
```

改了任何一节、图、bib、`evidence.tex` 或模板 → **重跑 2**（模板或 `paper.json`/`authorship.json` 变了先重跑 1），
否则 `check_compile` 报 `compile_inputs_stale`、`check_assembly` 报 `main_tex_stale`。

## 产物

| 文件 | 谁写 | 说明 |
|---|---|---|
| `paper/main.tex` | `build_main_tex.py` | 模板 `assets/templates/ieeetran/main.tex.tmpl`（`string.Template`）；文件头 `% harness-mode: review|final`；**确定性输出**，请勿手改 |
| `build/paper.pdf` | `compile_paper.py` | 只在 tectonic `rc == 0` 时写；编译失败时旧 PDF 已被删 |
| `build/main.log` / `main.blg` / `compile_console.log` | `compile_paper.py` | 成败都留，排错看这里 |
| `build/compile_record.json` | `compile_paper.py` | `{rc, mode, when, elapsed_s, tectonic_version, bundle{url, source, digest, lock_digest, only_cached}, command, inputs[{scope, path, sha256}], log_sha, pdf_sha, pages}` |
| `build/deps.json` | `compile_paper.py` | 解析出的依赖（`\input/\include/\includegraphics/\bibliography` + 模板 + `evidence.tex` + `refs.bib`）+ tectonic `--makefile-rules` 报告的实际读取文件（`engine_files`、`engine_only`） |
| `输出/审阅稿/paper_REVIEW_ONLY.pdf` + `README.md` | `build_review_pdf.py`（S6 后置构建器） | README 绑定 `pdf_sha`、`mode=review`、`台账/gaps.review.json` 的 sha256 与去重缺口数 |
| `输出/证据缺口清单.review.md` | `build_review_pdf.py` → `core.gap_report` | 与 `build_gap_report.py --target review` 同一函数 |
| `输出/审阅稿/图问题清单.md`（`输出/可编辑稿/` 一份相同的） | `build_figure_issue_report.py`（W12，S6 后置构建器，排在 `export_docx.py` 之后） | 按论文图号逐图写状态、出图方式、采用的尝试、自检行、复核意见、正确参照与改正路径；全部通过也写。见下「图问题清单」节 |

模板要点：`\documentclass[journal]{IEEEtran}`；`\usepackage[T1]{fontenc}`（XeTeX 下 IEEEtran 的 Times 只有 T1 形态，
缺它正文退成 Latin Modern）；`amsmath,amssymb,graphicx,cite,booktabs,xcolor`；`\graphicspath{{../figures/out/}}`；
`\input{evidence.tex}`；作者块从 `config/authorship.json`（缺则退 `paper.json.authors[]`，再缺用占位，均 warn）；
`sections[]` 里的 `abstract` 进 `abstract` 环境，其余按序 `\input{sections/<name>}`；`paper.json.index_terms[]` 进 `IEEEkeywords`；
`\bibliographystyle{IEEEtran}` + `\bibliography{refs}`。

### 匿名作者块（`--anonymous`，2G）

| 条件 | 作者块 |
|---|---|
| `paper.json.anonymous: true` 或 `submission_mode: "double_blind"`（**配置是真源**，自动生效） | 匿名视图：作者行 `Anonymous (trial draft)`（`trial_mode: true` 的试用稿）或 `Anonymous`；**无** `\thanks` 脚注、**无**简介；`authorship.json` 的姓名/单位/邮箱一个字都不进 `main.tex` |
| 手动 `build_main_tex.py --anonymous` | 同上（强制匿名视图） |
| 其余 | 署名视图（`authorship.json` → `paper.json.authors[]` → 占位） |

**要匿名就改配置，别只加开关**：`check_assembly` 重渲染 `main.tex` 时不带 `--anonymous`，署名项目手动加
`--anonymous` 出的 `main.tex` 会被判 `main_tex_stale`。匿名项目按匿名视图重建、重编译后 `check_anonymization` 应为 0。

## 五道闸（只读）与退出码

退出码只经 `protocol.exit_code`：0 通过 / 1 提示或 review 缺口 / 2 阻断或执行错误。坏输入（坏指针、缺 `paper.json`、坏 JSON）一律 2。

### `check_compile.py`（先核记录，再看日志）

| rule | 级别 | 修法 |
|---|---|---|
| `compile_record_missing` | block | 跑 `compile_paper.py` |
| `compile_inputs_stale` | block | 编译后输入变了（extra 列 changed/added/removed）→ 重编 |
| `pdf_missing` | block | 编译失败或没编 → 看 `build/main.log` |
| `pdf_sha_mismatch` / `log_sha_mismatch` / `log_missing` | block | PDF/日志被换过 → 重编 |
| `compile_error` | block | `rc≠0` 或日志有 `! …` |
| `missing_file` | block | `\includegraphics`/`\input` 目标不在 |
| `undefined_reference` / `undefined_citation` / `multiply_defined` | block | 定位到源码里的 `\ref`/`\cite`/`\label` 行；删了 bib 条目就是 `undefined_citation` |
| `missing_character` | block | 字体里没有这个字形，PDF 静默丢字（常见：台账 `unit` 写成「分」、中文单位名）→ 英文稿只用英文 |
| `overfull_hbox` | block（任一 > 画像 `overfull_pt_threshold`，缺省 5 pt）/ warn（其余汇总一条） | 改写句子或断行 |
| `bundle_unlocked` | warn | `requirements.lock.md` 没记 bundle URL，用了退回值 → 把 URL 与摘要写进 lock |
| `bundle_digest_mismatch` | block | lock 摘要 ≠ 缓存摘要：包集合变了 |

### `check_limits.py`（按期刊画像）

| rule | 级别 |
|---|---|
| `profile_uncalibrated` | review warn / submission block |
| `page_limit_exceeded`、`abstract_too_long`、`index_terms_count` | 画像已核定 block；未核定 warn |
| `abstract_missing` | warn（缺节由 check_assembly 阻断） |
| `pdf_missing` | block |

摘要词数：`paper/sections/abstract.tex` 去注释、去命令后数；`\EV` 与 `$…$` 各算一词。画像里限值为 `null` 的项不判。

### `check_assembly.py`

| rule | 级别 | 判什么 |
|---|---|---|
| `sections_unconfigured` / `section_missing` | block | `paper.json.sections[]` 缺 / 列的文件不在 |
| `main_tex_stale` | block | `main.tex` ≠ 按当前配置与模板重渲染的结果 |
| `figure_manifest_missing` | block | 没有 `figures/figure_manifest.json`（S4 产物） |
| `figure_file_missing` / `figure_not_planned` | block | 插图找不到 / 不在 manifest 的 `outputs[].path` |
| `planned_figure_unused` | warn | manifest 里的图没被插入 |
| `placeholder_left` | block | 去注释后还有 `TODO|TBD|XXX|??` |
| `watermark_missing` | block | review：首页 `pdftotext -raw` 去空白含 `NOTFORSUBMISSION` **且** 50 dpi 渲染图中部 45° 斜带「水印灰」比例够，两路都过才算有 |
| `watermark_present` | block | final 模式首页还有水印文字 |
| `evidence_tex_stale` | block | `paper/evidence.tex` ≠ 台账按 S1 同一规则重渲染 |
| `authorship_missing` | warn | 没有 `config/authorship.json` |

### `check_layout.py`

| rule | 级别 | 判什么 |
|---|---|---|
| `layout_unsupported` | review warn + gap `layout_unverified:<图>`（不可发表）/ submission block | 插入写法不在声明子集 |
| `effective_font_too_small` | block | manifest `base_font_pt` × 插入宽 / 源宽 < 画像 `min_font_pt`（缺省 7） |
| `layout_manifest_missing` | warn | 插图不在 manifest，有效字号没算 |
| `float_premature` / `float_too_far` / `float_unreferenced` | warn | 题注页 < 首次引用页 / > 引用页 + 1 / 没被引用 |

**声明子集**：`width=<n>in|cm|mm|pt`、`width=<f>\columnwidth|\linewidth|\textwidth`（`\linewidth` 在 `figure*` 里是通栏宽）、
不写可选参数（原尺寸）、可加 `keepaspectratio`。其余（`scale=`、`height=`、`angle=`、`trim=`、`\resizebox`、`\scalebox`、
`minipage`、子图包）一律 `layout_unsupported`。**图该多大就按多大画**（2C 的 `figure_kit` 按栏宽出图），别在 TeX 里缩放。
题注作用域：PDF 行首 `Fig. N.` 且字号小于正文（IEEEtran 题注 8 pt）；正文作用域：其余行里的 `Fig. N`。

### `check_anonymization.py`（最小）

`paper.json.anonymous: true` 或 `submission_mode: "double_blind"` 时，PDF 文字层与元数据不得含 `authorship.json` 里的
作者名/单位/邮箱 → 否则 `anonymization_leak`(block)；没有任何作者信息 → `anonymization_unverifiable`(block)。
2G 起 `build_main_tex` 在匿名项目里自动出匿名作者块：重建 `main.tex` 并重编译后本闸应为 0；仍拿署名 PDF 过闸的匿名项目照旧阻断。
探针是子串比对（大小写不敏感、空白与 `~` 归一），正文里恰好出现与作者名相同的字样也算泄露。非匿名 → 0 条。

## 审阅稿（`build_review_pdf.py`）

S6 PASS 后 runner 自动调（命令只带 `--json`）；只接受 `compile_record.mode == review`（否则 `not_review_build`），
`build/paper.pdf` 的 sha 必须等于记录（否则 `pdf_sha_mismatch`），然后复制、出缺口清单、写 README。

README（`输出/审阅稿/README.md`，生成物，**请勿手改**）= 绑定表（`pdf_sha`、`mode`、页数、编译时间、bundle、
`gaps.review.json` 的 sha256、去重缺口数）+ **状态摘要**（由缺口 id、`台账/stages.json` 与复核记录只读归类，不是放行真源）：

| 摘要行 | 来源 | 何时出现 |
|---|---|---|
| 占位图 N 张 | 缺口 `figure_placeholder:*` | 用了 `draw_figures --placeholder` |
| 复核缺有效记录（preflight / 节级 / 图复核） | 缺口 `preflight_missing:*` / `section_review_missing:*` / `figure_review_missing:*` | 没跑过或记录失效 |
| 图复核已通过 N 张（2I） | `台账/reviews/figure_*.json` 按 2C 口径重算指纹仍相符、结论 pass | 有有效 pass 图记录 |
| 复核调用失败、未复核（2I） | preflight / section `--check` 的 `*_call_failed`（阻断不是缺口，缺口 id 里看不到） | 例：额度用尽 `auth_or_quota` |
| 复核判研究证据不足（2I） | `*_insufficient_research:*`；注明哪些是复核方原报 `missing_inputs`、经控制器核实证据包完整后改判（计划 §17-1） | 复核人认为研究记录不够 |
| pending 证据 N 个键 / 文献身份待人工确认 N 条 | 缺口 `pending:*` / `bib:*` | — |
| **试用稿：文献确认为 agent 代写（trial_mode）** | `paper.json.trial_mode: true` + `bib/verification.json` 里带 `trial: true` 的身份 / 论断记录条数 | 试用稿项目；这一行同时写明作者块匿名、trial 项目不得出投稿包 |
| review 槽未 PASS 的已启用阶段 | `台账/stages.json`（不列 S6 自己：runner 调构建器时 S6 的 PASS 还没落盘） | — |
| `--force` 越过上游的槽与理由 | `stages.json` 各槽的 `forced.reason` | 例：S3 以「J3 前置复核调用因 Codex 额度用尽失败（call_failed）；试用稿」越过 S2_5 |

注意 `--force` 只越过**同槽未 PASS 的上游**：阶段自己的闸阻断（如 S2_5 的 `preflight_call_failed`）`--force` 越不过去，
那一阶段照旧 FAIL，强制记在下一阶段（下游记 `forced_upstream:<那一阶段>`）。README 的理由要写在真正带 `--force` 的那一槽。

## 图问题清单（`build_figure_issue_report.py`，W12）

S6 PASS 后 runner 依次跑 `build_review_pdf` → `export_docx` → **`build_figure_issue_report`** → `compare_layout`；也可手跑
（`$R lib/scripts/build_figure_issue_report.py`）。只读 `figures/`、`台账/reviews/`、`paper/`、`evidence/`，不调模型，退 0。
写 `输出/审阅稿/图问题清单.md` 并原样复制到 `输出/可编辑稿/图问题清单.md`，与审阅稿 PDF、Word 稿一起交付：

- **一、总体说明**：出图方式（图像模型位图 / 脚本矢量 / 占位 / 缺图各几张）、`figure_ship_policy`、哪些图带已知问题（或「无已知问题」）、
  不得投稿的原因（带已知问题、位图需矢量或 600 dpi、有效 dpi < 300、占位、缺图、缺复核）、「以正文与正确参照为准」。
- **二、一览**：图号、图名、内容、出图方式、状态、采用的尝试、有效 dpi。
- **三、逐图**：图号 = `paper/main.tex` 经 `\input` 展开（注释已去）后 `figure` / `figure*` 环境里 `\includegraphics{<图名>}` 的出现顺序
  （同一张图取第一次；正文没用到的列在最后、不编号）。每张：状态（通过 / 带已知问题 / 占位 / 未复核 / 缺图）、出图方式、采用的尝试
  （第 k 次、共 N 次；带问题接受的写自动评分或 `--accept-attempt` 的人工理由）、有效 dpi、Codex 自检行原文与未过项、复核意见
  （block 与 minor 原文）、正确参照（数据图：期望数据表，一张表多于 30 行只列前 30 行并注明来源 CSV；示意图：面板 / 节点逐字 / 编号边
  清单）、改正路径。
- **四、后续如何改正**：重画 / 改回脚本出图 / 复核的命令；出件记录（`figures/accepted_with_issues.json`、`selfcheck_history.json`、
  `figures/attempts/`）。

带问题出件的机制（`figure_ship_policy`、`draw_figures --accept-best`、`figure_known_issues:<图名>` 缺口）见 skill「图表生产」的
「带问题出件」节。

## 常见坑

1. **旧 PDF 假绿**：改了一节没重编，盘上的旧 PDF 和旧的干净日志都还在。所以 `compile_paper` 先删旧产物、编译失败不留 PDF；
   `check_compile` 先核 `compile_record.inputs` 与当前输入逐文件一致、`pdf_sha` 与盘上一致，再看日志。别手动往 `build/` 放 PDF。
2. **bundle 锁定**：`compile_paper` 一律 `--bundle <URL>`。URL 与摘要从 `requirements.lock.md` 读，格式（两行，反引号必需）：
   ```
   - bundle URL：`https://relay.fullyjustified.net/default_bundle_v33.tar`
   - bundle 摘要：`6ffe055852f8faf66c0acbe1a7fb27f87b869a90bad1204f3bf4d9683f597c7c`
   ```
   lock 没记时退回同一 URL 并记 `bundle_unlocked`(warn)。摘要取 tectonic 用户缓存
   （`tectonic -X show user-cache-dir` → `…/bundles/hashes/<URL 里 : → ,58, 、/ → ,47,>`）。首编联网拉包；之后
   `compile_paper.py --only-cached` 可禁网重编（受限重编译的前提）。
3. **水印**：模板用 `\AddToHookNext{shipout/foreground}` 只给第 1 页加 45° 的 56 pt 粗体无衬线 `gray!40` 字样，不引入新包。
   斜排文字在 `pdftotext` 默认模式下会被拆碎插进正文，所以文字层用 `-raw`（内容流顺序）去空白后比对；
   **文字在不等于看得见**（白字水印、被遮住），所以还要渲染首页、比斜带与垂直对照带的水印灰像素比例
   （阈值 斜带 ≥ 0.15 且 比对照带高 ≥ 0.15；实测有水印差值 0.30–0.32、无水印 ≈ 0.01，含正文占满首页的情形）。
4. **别手改 `main.tex` / `evidence.tex`**：两者都是确定性生成物，闸会逐字重渲染比对。
5. **tectonic 遇错即停**：缺图、未定义控制序列 → `rc≠0`、没有 PDF；未定义引用/文献**不**致命（PDF 照出，显示 `??`/`[?]`），
   靠 `check_compile` 拦。
6. **一条 `\cite` 都没有**：bibtex 产出空的 `thebibliography`，LaTeX 报 `Something's wrong--perhaps a missing \item`
   并停机。SCI 稿件不会没有引用；S5 还没写到引用时先别跑 S6。
7. **XeTeX 字体告警**：日志里 `Font shape TU/ptm/... undefined` 是 IEEEtran 在载入 `fontenc` 之前的探测，无害，闸不管。
