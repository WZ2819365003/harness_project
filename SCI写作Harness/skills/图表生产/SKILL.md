---
name: 图表生产
description: S4 分析图表阶段：按 figures/figure_spec.json 让 Codex 写出图脚本、控制器复现校验后出 PDF+PNG600 期刊图（数据图 + 示意图），过机械闸 check_figure_style 与附图独立复核（运行期由驱动模型看图作答）。当用户说「画图」「出论文图」「画框架图 / 流程示意图」「图表规格怎么写」「draw_figures 怎么用」「check_figure_style 报 width_mismatch / font_too_small / plot_data_mismatch / raster_object_forbidden / schematic_text_mismatch / schematic_text_hidden / layout_lint_failed / layout_allow_without_reason」「LINT 行怎么看」「版式 lint」「标签被线穿过 / 图例压线 / 脚注出画幅 / 文字重叠 / 刻度标签挤在一起」「分批画图 / --batch / --only」「Codex 自检 / SELFCHECK 行 / draw_selfcheck_missing」「lint 不过为什么没同步」「layout_allow 谁能写」「图复核没过」「figure_review_missing」「图复核分级 block / minor」「figure_polish_pending」「结论与问题分级不一致」「重画一张图」「图的颜色/线型/纹理怎么定」「去掉上右框 / axes_frame」「示意图里的数字怎么和正文同源（{MF:} / {EV:} 占位）」「灰度打印能不能分清」「图表风格契约」「用 Codex 画图不要 Python / 图像模型出图 / image_gen / figure_mode / image_model」「figure_image_model / figure_raster_low_dpi / image_model_code_found / image_model_png_invalid / image_selfcheck_failed / image_attempts_exhausted」「图像模型重画为什么还是一样 / selfcheck_history / image_attempt_budget」「带问题出件 / 直接出件 / 图出一次就行 / 单次出图不要重试 / 挑最好的一版放进稿件 / figure_ship_policy / ship_with_issues / --accept-best / --accept-attempt / --import-attempts / figure_known_issues / ship_policy_strict / 图问题清单」时触发。也用于 S3 的 check_figure_spec 报错（含图数不够：figure_count_below_min / figure_count_below_target，「论文要几张图」「图不够 8 张」）、manifest 是什么、重画预算用完了怎么办。
---

# 图表生产（S3 规格闸 + S4）

**图是证据的另一种载体，不是插画。** 每张图画什么、从哪份数据来、怎么筛选排序聚合、哪几个系列、
允许下什么结论，都先写进 `figures/figure_spec.json`（S3 产物），再让 Codex 按规格写脚本出图；
控制器**自己重跑脚本复现**、按规格**重算应该画出的数据**，与图里实际画的数据逐系列比摘要。
Codex 自报的一律不采信。

**示意图（`kind: schematic`，契约 1.1）也一样**：面板、节点、边、图元的文字逐字写在规格 `schematic` 里，
数字写 `{MF:<fact_id>}`（方法事实表）/ `{EV:<键>[@视图]}`（台账允许视图）占位——控制器出任务书时替换进
**工作区**规格（原规格不改）；Codex 只用 `figure_kit.schematic` 原语拼图；闸按 gid 逐个核图里的字与规格
（`schematic_text_mismatch` / `schematic_text_hidden`）。图像模型生成的插图只能放 `figures/style_reference/*.png`
作**构图参考**（任务书附上，禁止嵌入或描摹）。

## 什么时候用 / 不用

| 用 | 不用 |
|---|---|
| S3 写好断言后要定图的规格（先过 `check_figure_spec.py`） | 只想改图题措辞（图题在正文 `.tex`，S5 管） |
| 方法框架 / 数据流 / 时间轴这类示意图（`kind: schematic`，原语拼图） | 脚本模式下用图像模型直接出图（位图、不可复现——只能当版式参考）；要图像模型出图，把项目切到**图像模型模式**（下节），由控制器写提示词、闸与复核按位图口径判 |
| S4：出图、重画、看图闸为什么红 | 表格（`tables/`，不走本流程） |
| 换期刊（栏宽 / 字体随画像变）后重画 | 手工用别的软件画好的图想塞进来——必须走规格 + 脚本，否则没有 manifest，闸过不了 |

## 流程（一张图从无到有）

1. **写规格**（fable / 主代理）：`figures/figure_spec.json`，字段见 `references/风格契约摘要.md` §规格；
   `data[].columns` 第一项是 x 列；系列按**角色**（proposed / baseline / variant1 / variant2 / contrast /
   highlight / neutral）取色，不写色值。示意图写 `schematic{panels, nodes, edges, glyphs}`，数字用占位。
   跑 `check_figure_spec.py` 与 `build_figure_spec_md.py`（出 `figures/spec.md` 给人看）。
   **图数下限（W8-A）**：一篇 SCI 论文至少规划 **8** 张图、目标 **10** 张（期刊画像 `figure_count_min` /
   `figure_count_target`，缺省 8 / 10；示意图、数据图都算）。不到 8 张 → `figure_count_below_min`（gap：review 1 /
   submission 2，进缺口清单）；8–9 张 → `figure_count_below_target`（warn）。规划时就按 10 张排：方法框架 / 数据流
   示意图、主结果、对照 / 消融、误差分布或逐日曲线、敏感性、案例或失败样本……每张都要有自己的 `question` 与
   `allowed_conclusion`，不许为凑数拆图或重复画同一组数。
2. **出任务书**：`draw_figures.py --dry-run` 看任务书；`--taskbook` 同时准备只读工作区；`--only a,b,c` 只出这几张的
   （与「缺产物 + `--redraw`」取交集，只收窄不扩大）。stderr 同时打出 `--go` 会怎么分批。
3. **画**（契约 1.2 §十一）：`draw_figures.py --go [--batch N]`——目标按规格顺序切批（缺省每批 **3** 张），**每批一次** Codex 调用，
   各自准备工作区、写任务书子集、复现、同步，**失败只丢这一批**（上一批一张没同步 → 下一批从已同步的 `figures/src/` 重起，
   没过关的改动不带进去）；闸结果汇总全部批次（finding 的 `extra.batch`，message「第 k/K 批（…）：」）。每批里：Codex 在
   `figures/work/` 只写 `src/make_figures.py` 与 `out/`；控制器核三次摘要 → **核自检行** → 在干净临时目录重跑脚本 → 产物逐字节
   一致才同步到 `figures/src`、`figures/out`，由控制器写 `figures/figure_manifest.json`、灰度预览 `figures/out/_gray/`。
   **版式 lint**：`save()` 出图后自动跑 `figure_kit.lint`（出画幅 / 文字重叠 / 图例压数据 / 线穿文字 / 刻度标签重叠），
   结果记 manifest `layout` 并打到 stdout：`LINT <rule> | <artists> | <图名>: <message>`，每图末行
   `LINT-SUMMARY <图名> | findings=<n> | allowed=<m>`。**复现 manifest 里有未放行 finding 的图不同步**（`layout_lint_failed`，
   同批其他图照常同步）。
   **交图前自检**（任务书固定「自检」节）：脚本跑通后 Codex 逐图 (a) 打开 `out/<name>.png` 按刊载宽度看（TII 单栏 3.5 in /
   双栏 7.16 in，不放大找像素毛病）；(b) 读 `LINT` 行修到 `findings=0`；(c) 最终消息逐图写一行
   `SELFCHECK <图名> | viewed=yes | findings=<n>`（可接 `| allowed=<m> | 看到了什么、改了什么`）。缺行 / `viewed` 不是 yes →
   `draw_selfcheck_missing`，按调用失败处理，整批不同步。控制器不采信自报：lint 以复现为准。
   **放行只有规格作者能写**：确有理由的个例由 fable / 主代理在规格写 `layout_allow[]{rule, text_contains, reason}`
   （→ `LINT-ALLOWED`）；Codex 拿到的规格是只读副本，不能加放行，改不到零就照实报、那张图不同步。
4. **机械闸**：`check_figure_style.py`（只读）。
5. **附图复核**（W5：运行期画图仍交 Codex，**复核交驱动模型**）：`review_figures.py --run` 每图导出一个待作答包
   （`台账/reviews/pending/figure_<name>_<指纹>/`：图的 PNG 副本 + 规格行 + 契约 §十二 判据，不给进度、其他图、前次结论）→
   驱动模型开**不带写作上下文的新会话**，让它**打开 PNG 看图**作答写 `result.json` → `review_figures.py --ingest <record_id>` → `--check`。
   （`roles.reviewer = "codex"` 才走历史的每图一次冷启动 Codex。）
   **复核分级**（W9-2）：每条问题标 `severity`——`block`（读者会读错 / 读不出：数据 / 系列 / 量纲错、结论看不出、截断、遮挡数据、
   刊载尺寸下看不清）或 `minor`（美观、间距、连字符代负号、留白）；按刊载尺寸看，不放大找像素毛病；错开的刻度标签、数据区外的图例、
   允许集合内的字体、轻微留白、与规格建议不同但结论相同的版式**不算问题**。结论必须与分级一致（`--ingest` 校验，不一致退 2、不写记录）：

   | 问题 | verdict | recommended_action | `--check` |
   |---|---|---|---|
   | 有 `block` | `needs_fix` | `redraw` | block `figure_review_needs_fix` → 第 6 步重画 |
   | 只有 `minor` | `pass` | `polish` | warn `figure_polish_pending:<name>`（列出打磨条目，**不阻断**） |
   | 没有问题 | `pass` | `keep` | 干净 |

   **正确的图正常就是 `pass` + 打磨意见**：polish 不单独触发重画；打磨条目（`figure_kit.review.polish_items(root, name)`）等这张图
   因别的原因重画时进任务书的「#### 打磨清单（上一版 pass 的 minor 意见；顺手处理）」段。W9-2 之前的旧记录没有 severity：照样读，
   缺 severity 按 block 算（needs_fix 仍 block）。**与 lint 的分工**（契约 §十二）：lint 零（或规格放行）是交图前提；复核者看放行后的图，
   参考线轻微穿过但仍可读的标签判 minor，遮住数据或不可读判 block。
6. **不过就重画**：`draw_figures.py --go --redraw <name>`；每图重画预算 **4 次**（`figures/redraw_count.json`），用尽转人工。
   **重画不盲画**（W8-C）：任务书里该图规格行之后自动带「#### 复核意见（上一版；必须逐条解决，不解决的要在回复里说明理由）」——
   `台账/reviews/figure_<name>.json` 若是**有效**的 needs_fix 记录（过 schema、`status: valid`、`outcome: ok`；结论口径同
   `--check`，pass 却带 block 或未分级（W9-2 之前的旧记录）的问题也算；只带 minor 的 pass 不算），就逐条照录 `kind` / `message`（改法在 message 里），附记录 id、复核方标签、剩余重画预算；
   `--go` 的 `figures/work/draw_record.json` 记 `review_feedback{图名: record_id}`（W9-3 另记 `polish_feedback` 与每批的 `batches[]`）。
   **先看 `--dry-run --redraw <name>` 的任务书里有没有这一段**。W9-3（Fable 裁定）：记录 `invalidated` 但**只因该图规格行改了**
   （复核之后 PNG / PDF / manifest 条目 / 判据 / 画像 / 契约都没变，按 `台账/reviews/packets/<record_id>/manifest.json` 的指纹前像逐项比）
   → 复核方看到的就是现在这张图，意见照列在「#### 复核意见（记录因规格改动失效，图未变，意见仍适用）」下；图变过、判据 / 契约
   变过（例如升 1.2）、`superseded`、调用失败的不列——这时想带着意见重画，先 `review_figures.py --run` 重新复核再 `--redraw`。
7. 装进论文后由 S6 `check_layout` 复核插入后的有效字号；最终 PDF 按实际刊载尺寸目视（含灰度预览）。

## 图像模型模式（W11；用户 2026-09-28「用 codex 画图，不要用 python 画了」）

**开关**：`config/paper.json` 写 `"figure_mode": "image_model"`（缺省 `"script"` = 上面的脚本流程；S0 `check_scoping` 校验取值，
写错 → `invalid_figure_mode`）。契约 §十七「图像模型模式」，**不升版**（仍 1.2：新条款只约束 `render: image_model` 的条目；契约
文本变了，全部图复核记录照常失效）。代价写在前面：**位图、文字不可提取、连线与曲线可能画错**——所以一切能核的都写死在提示词里，
由复核逐字 / 逐边 / 逐值核。

### 默认流程：出一次 → 自检与复核问题写进图问题清单 → 出件（W12-b）

用户 2026-09-29：「图出一次就行，把问题反馈到 md 一起出就行」。`config/paper.json` 写 `"figure_mode": "image_model"` 与
`"figure_ship_policy": "ship_with_issues"`，然后：

1. **出一次**：`draw_figures.py --go [--batch N]`——每张**还没有产物**的图只生成一次（Codex 用 `image_gen` 出图、最终消息逐图写
   `SELFCHECK` 行），**没有自动重试、不做 N 选 1**，出了什么就用什么：
   - 自检过了 → 照常同步；
   - 自检没过（`text_verbatim=no` / `values=bad` / 边数不符）或缺合格的自检行、但交的 PNG 合格 → **自动带问题接受**：装进 `figures/out/`，
     manifest `accepted_with_issues: true` / `accepted_attempt` / `accepted_score`（与 `--accept-best` 同一套字段），
     `figures/accepted_with_issues.json` 记 `choice: auto`、理由「单次出图（ship_with_issues）：自检问题写入图问题清单」；
     `image_selfcheck_failed` / `draw_selfcheck_missing` 降为缺口 `figure_known_issues:<图名>`（`--go` 退 1）；
   - PNG 没交 / 不合格 / 带绘图程序标记 → 不装（`targets_not_drawn` / `image_model_png_invalid` / `image_model_code_found` 照报，退 2），
     清单里是「缺图」；下一次 `--go` 只补画这些**完全没有产物**的图。
2. **复核照做**：`review_figures.py --run` → 新会话看图作答 → `--ingest`（包里带 `expected_data.md` / `schematic_spec.md`，见下面第 5 条）；
   接受图的 needs_fix 只记缺口 `figure_known_issues:<图名>`，不 block。
3. **自检与复核问题写进图问题清单**：`check_figure_style` / `review_figures --check` 对接受图都只记缺口；S6 PASS 后
   `build_figure_issue_report.py` 把每张图的自检行原文、未过项、控制器判定、复核意见（block / minor 原文）与正确参照写进
   `输出/审阅稿/图问题清单.md`（`输出/可编辑稿/` 一份相同的）。
4. **出件**：审阅稿 PDF、Word 稿与图问题清单一起交付——不是投稿路径（位图 + 已知问题，清单头部写明不得投稿的原因）。

再跑 `--go` **不会**重画已同步或已接受的图（哪怕复核 needs_fix；`--only` 也只收窄不扩大）；要重画某一张，只有显式
`--go --redraw <图名>`（计重画预算与图像尝试预算；这一次的结果同样照单出件，没过就带问题接受这一次）。

**可选工具（不是默认流程）**：`strict`（缺省策略）下没过的图不出件、下一次 `--go` 自动带着上次的问题重试（下面第 7 条，W11-b）；
做过重试、存档里有多版的项目，可以改成 ship_with_issues 后用 `--accept-best` / `--accept-attempt` 从存档里挑一版（下节「带问题出件」）。

### 出图、闸与复核的细则（两种出件策略共用）

1. **提示词由控制器写**（`figure_kit.image_model.prompt_for`；`--dry-run` 看任务书，`--taskbook` 另写只读的 `figures/work/prompts/<图名>.md`）：
   示意图 = 面板 / 节点逐字 + 编号边「恰好 N 条」+ 中性说明框（沿用 `build_style_reference_prompts.py` 的写法，占位已替换）；
   数据图 = `plot_data.expected_series` 的**全部数据点**成表 + 角色色 / 线型 / 标记 / 纹理 + 坐标轴 + 图例 + 规格 `emphasis`；
   共同 IEEE 风格段；宽 = 栏宽，高 = `emphasis` 里「高约 X–Y in」的中值（没写则单栏 4:3、双栏 3:2）。照片（`kind: photo`）不画
   （`image_model_kind_unsupported`）。
2. **画**：`draw_figures.py --go [--batch N] [--only …] [--redraw …]`——分批、重画预算（每图 4 次，只管 `--redraw`）、额度失败不计次都与脚本模式相同；另有每图的图像尝试预算（第 7 条）。
   目标：strict 下 = 没有通过产物的图（带问题接受的也算没通过）；ship_with_issues 下 = 完全没有产物的图（上面的默认流程）。两者都可加 `--redraw`。
   任务书固定规则：只用 Codex 内置 `image_gen`，每张一次；**禁止写或运行任何绘图代码**（Python / matplotlib / PIL / SVG / TikZ /
   HTML，也不用 imagegen 的 CLI 回退）；结果原样复制成 `out/<图名>.png`。最终消息逐图一行：
   `SELFCHECK <图名> | viewed=yes | text_verbatim=<yes/no> | edges=<n>/<N> | values=<ok/bad>`（示意图 `values=n/a`、数据图 `edges=n/a`）。
3. **控制器逐图判**（一张不过不连累同批其他图）：缺行 / 格式不对 → `draw_selfcheck_missing`；自报 `text_verbatim=no` / `values=bad` /
   边数不符 → `image_selfcheck_failed`（strict 下 block、不同步；ship_with_issues 下 PNG 合格就降为缺口并自动带问题接受）；没交 → `targets_not_drawn`；不是 PNG 或长边 < 1024 px → `image_model_png_invalid`；PNG 带
   Matplotlib 等 Software 标记 → `image_model_code_found`（工作区出现代码文件则**整批**不同步）。过了的：PNG 原样复制到 `figures/out/`，
   按栏宽**原样**包成单页 PDF（不重采样、无损），提示词存 `figures/src/image_prompts/<图名>.md`，manifest `render: image_model` +
   `image_model{png_sha256, pdf_sha256, prompt_sha256, codex_call_id, effective_dpi, reproducible: false, …}`；**没有复现运行**。
4. **机械闸**：`check_figure_style` 对位图跳过矢量 / 字体 / 实测数据 / lint，只核产物 sha、栏宽（`width_mismatch`）、有效分辨率
   （< 300 dpi → warn `figure_raster_low_dpi`）、规格 / 数据 / 提示词绑定（改了 → `manifest_mismatch` / `plot_data_mismatch` /
   `schematic_text_mismatch`）；每图 gap `figure_image_model:<name>`（review 1 / submission 2：位图出图，数值与文字由复核核对，
   投稿前需矢量或 600 dpi 线稿）。
5. **复核**：`review_figures --run` 的包另带 `expected_data.md`（期望数据表）与 `schematic_spec.md`（节点 / 边清单），也内嵌进 prompt；
   **任何文字与规格不逐字一致、任何箭头与边清单不符、任何数值与数据表不符 → block**。两份文件的摘要进指纹：数据或事实一变，记录失效。
6. **切换模式**：另一模式画的图不算已有产物，`--go` 不用 `--redraw`、不耗重画预算就会按当前模式重画（`--placeholder` 不受影响：
   只补缺产物的图，不拿占位图覆盖另一模式的真图）；想退回矢量图，把 `figure_mode` 改回 `script` 再 `--go`。
7. **重试（可选工具：strict 下的缺省；ship_with_issues 下只在显式 `--redraw` 时）——没过的图带着上一次的问题重画（W11-b）**：每批之后，控制器把逐图结果**追加**进 `figures/selfcheck_history.json`（`{图名: [{when,
   call_id, prompt_sha256, synced, fields{viewed, text_verbatim, edges, values}, note, problems[], …}]}`；项目锁、只追加；
   schema `selfcheck_history.schema.json`；不放 `figures/work/`——工作区按批重置、`draw_record.json` 每次 `--go` 重写；W11-b 之前的
   `draw_record.json` 在下次 `--go` 开工前按 call_id 去重导入）。strict 下没同步的图没有当前产物，下一次 `--go` **不用 `--redraw`** 就重画
（ship_with_issues 下没过的图已被带问题接受、算已有产物，只有 `--redraw` 才重画），重画时：
   - 任务书在该图提示词之后加「#### 上一次生成未通过（Codex 自检）——本次必须避免」段：当时的自检行、字段（未过的标出）、Codex 说明**原文**、
     控制器判定、图像尝试预算，并要求提示词其余部分逐字不变；
   - 交给 image_gen 的提示词末尾追加一段 `PREVIOUS ATTEMPT FAILED ON: text_verbatim=no, values=bad. … "<说明原文>" …`（正文一字不动），
     所以提示词 sha 会变——`draw_record.json` 每批记 `prompt_sha256` / `base_prompt_sha256` / `retry_of`，历史条目也记；
   - 只看**最近一条**：最近一次同步了的图不带这段。
   每次尝试（同步了的也算；**额度失败不算**）计入该图的**图像尝试预算** `config/paper.json` 的 `"image_attempt_budget"`（缺省 4，正整数，
   写错 → 执行错误 2）；用尽 → block `image_attempts_exhausted:<图名>`（附历史摘要），该图不画、其余照画——转人工看历史里反复出现的问题
   （改规格 / `emphasis` 让提示词好画，或调高预算）。这个预算与脚本模式的重画计数（`redraw_count.json`，只管 `--redraw`）分开计。

## 带问题出件（W12；用户 2026-09-29「直接出件吧，把图有问题的地方写入同文件夹的一个 md」）

图像模型重试不收敛（精确位置、比例、曲线、多连线）又要先出一版审阅稿时，用这条路径——**不是投稿路径**，问题照实写进清单。
W12-b 起默认用法是上节「出一次 → 自检与复核问题写进图问题清单 → 出件」：ship_with_issues 下 `--go` 单次出图、自检没过的自动带问题接受，
不需要本节的挑图步骤；下面的存档是自动的，`--accept-best` / `--accept-attempt` / `--import-attempts` 是**做过重试的项目**的可选工具。

1. **尝试存档**（自动）：图像模型模式每批之后，控制器把每张目标图交的 `work/out/<图名>.png`（**同步与否**）复制到
   `figures/attempts/<图名>/attempt_<k>.png`（k = 该图在 `figures/selfcheck_history.json` 里第 k 条），提示词原文存旁边的
   `attempt_<k>.prompt.md`，历史条目记 `attempt_png` / `attempt_sha256`。没交图不存。
   W12 之前的原图（在 `$CODEX_HOME/generated_images`）一次性导入：`draw_figures.py --import-attempts <tsv>`，每行
   `图名<TAB>png 路径<TAB>尝试序号`（首行表头可有，`#` 行跳过，相对路径相对 TSV 所在目录；序号必须是历史里已有的那一条；
   不合格的行 block `attempt_import_invalid`，其余照导；已有不同的存档不覆盖）。
2. **出件策略**：`config/paper.json` 写 `"figure_ship_policy": "ship_with_issues"`（缺省 `strict`；S0 `check_scoping` 校验，写错 →
   `invalid_figure_ship_policy`）。
3. **挑图**：`draw_figures.py --accept-best [--only a,b]`（不调 Codex、不写自检史、不计任何预算）。strict 下 → block `ship_policy_strict`；
   脚本模式 → block `accept_best_needs_image_model`。对象 = 没通过的图：没有同步过的图像模型图、有同步图但有效复核记录为 needs_fix、
   已带问题接受过的（可重选）。在有存档且 sha 对得上的尝试里按分数挑：`text_verbatim=yes` +1、`values ∈ {ok, n/a}` +1、
   `edges=k/N` 加 k/N（`n/a` 记 1），**同分取较晚的一次**；一张存档都没有 → block `accept_best_no_attempt`（这张不装）。
   装进 `figures/out/`（PNG 原样、PDF 按栏宽包），manifest 条目 `render: image_model` + `accepted_with_issues: true` + `accepted_attempt` +
   `accepted_score`；挑中的正是已同步的那张 → 沿用原条目只加三个键（`accepted_*` 不进复核指纹，复核记录不失效）。
   决定写进 `figures/accepted_with_issues.json`（时间、策略、每图 `attempt` / `choice: auto|manual` / `score` / `reason` /
   `auto_attempt` / 候选分数）。
4. **人工指定**：自检字段分不出两次都 `values=bad` 的好坏（例：消融横条第 1 次长条对、只丢末位 0，第 2 次 T1-08 画到约 −1.67——
   自动同分取较晚会挑坏的那张）→ `--accept-best --accept-attempt fig_t1_ablation=1 --reason "长条正确，只丢末位 0"`（可重复；每个配一条
   `--reason`，或只给一条共用；理由去空白后至少 5 个字）。覆盖自动选择，记 `choice: manual` 与理由，图问题清单写明用了哪一次、为什么。
   写错（格式不是 `图名=k`、图不在规格 / 不在这次目标里、没有第 k 次存档、没理由或太短、不配 `--accept-best`）→ block
   `accept_attempt_invalid`，**什么都不改**。
5. **闸**（**不改风格契约**：改契约会让全部图复核记录失效）：`check_figure_style` 对接受图记缺口 `figure_known_issues:<图名>`
   （review 1 / submission 2），不因自检未过而 block；strict 下同一条是 block。`review_figures --check`：ship_with_issues 下接受图的有效
   needs_fix 记录改记缺口 `figure_known_issues:<图名>`；缺记录照旧 `figure_review_missing:<图名>`——**复核照做**（清单要用复核意见）。
   strict 下行为不变。
6. **清单**：S6 PASS 后 `build_figure_issue_report.py` 写 `输出/审阅稿/图问题清单.md`（`输出/可编辑稿/` 一份相同的），见 skill「拼装编译」。
7. **继续改**：ship_with_issues 下（W12-b）接受图算已有产物，`draw_figures --go` 不重画它，要重画用 `--go --redraw <图名>`（受重画预算与
   `image_attempt_budget` 管，上一次的问题照样写进提示词；这一次的结果照单出件）；strict 下接受图不算已有产物，`--go` 不用 `--redraw` 就接着重试。
   `--placeholder` 不会拿占位图覆盖它。

```bash
$PY lib/scripts/draw_figures.py --go                                            # 默认（W12-b）：每张图出一次，没过的自动带问题接受
$PY lib/scripts/draw_figures.py --go --redraw fig_x                             # 只有显式点名才重画
$PY lib/scripts/draw_figures.py --import-attempts attempts.tsv                 # 一次性：W12 之前的原图进存档
$PY lib/scripts/draw_figures.py --accept-best                                   # ship_with_issues：没通过的图挑最好的一版
$PY lib/scripts/draw_figures.py --accept-best --accept-attempt fig_w_response=1 --reason "横轴间距错，但三个标值都对"
$PY lib/scripts/review_figures.py --run                                          # 接受图照样复核
```

## 必跑命令

```bash
export SCI_PROJECT=projects/<项目名>
PY="uv run --python 3.12 --with-requirements requirements.txt python"

$PY lib/scripts/check_figure_spec.py --target review          # S3：规格闸
$PY lib/scripts/build_figure_spec_md.py                        # 规格 → figures/spec.md（只读版）
$PY lib/scripts/draw_figures.py --dry-run                      # 只出任务书（stderr 打出 --go 的分批）
$PY lib/scripts/draw_figures.py --dry-run --only fig_a,fig_b   # 只看这几张的任务书
$PY lib/scripts/draw_figures.py --go                           # 分批（缺省 3 张一批）：Codex 画 + 自检行 + 复现 + 同步
$PY lib/scripts/draw_figures.py --go --batch 2 --only fig_a,fig_b,fig_c   # 只画这三张，两张一批
$PY lib/scripts/check_figure_style.py --target review          # S4 机械闸
$PY lib/scripts/review_figures.py --run                        # 导出每图的待作答包（不调模型）
$PY lib/scripts/review_figures.py --ingest <record_id>         # 新会话看图作答后回收
$PY lib/scripts/review_figures.py --check --target review      # S4 复核闸
$PY lib/scripts/harness_run.py run S4 --target review          # 走 runner（两道闸 + 状态落盘）
$PY lib/scripts/draw_figures.py --go --redraw fig_x            # 重画（计预算）
```

## 产物与闸

| 产物 | 谁写 |
|---|---|
| `figures/src/make_figures.py`、`figures/out/<name>.{pdf,png}` | Codex 写、控制器复现一致后同步 |
| `figures/figure_manifest.json` | **只**由 `figure_kit.save()`（复现运行里）与 `draw_figures` 写 |
| `台账/reviews/figure_<name>.json` | `review_figures --ingest`（agent，缺省）/ `--run`（显式 codex 后端） |

闸规则全表见 `references/风格契约摘要.md` §闸；契约全文 `assets/contracts/图表风格契约.md`（`version` 即 `style_version`）。
退出码：block / 执行错误 → 2；缺复核记录（`figure_review_missing:<name>`）、图数低于下限（S3 `figure_count_below_min`）
review 1 / submission 2；只有 warn（含 `figure_count_below_target`、复核 pass 带打磨意见的 `figure_polish_pending:<name>`）→ 1。

## 常见坑

- **`figure_count_below_min` / `figure_count_below_target`（S3）**：规格行数（全部 `kind`）低于画像下限 8 / 目标 10。
  补规格行（新图要有独立的问题与允许结论、数据来自 `evidence/data/`），不要拆一张图凑数；某期刊版面确实容不下
  就改**该期刊的画像**（`figure_count_min` / `figure_count_target`，写明依据），不在项目里绕开。画像一改 S3 两槽 STALE。
- **`plot_data_mismatch`**：图里画的数和规格算出来的不一样——系列列写反、脚本自己又筛了一遍、换了排序。
  脚本一律用 `plot_data.load_transformed(规格行, EVID)` 取数、`plot_data.spec_series(规格行)` 取系列。
- **`series_without_label`**：用了裸 `ax.plot` / `ax.bar`（没有系列绑定），或关了图例又没直接标签。
- **`RcParamsTampered`（脚本直接崩）**：`apply()` 之后改了 `rcParams`。要改风格写进规格 `style_overrides`（白名单 + 理由）。
- **`--ingest` 退 2 `review_result_invalid`「结论与问题分级不一致」**（W9-2）：有 block 却判 pass、只有 minor 却判 needs_fix、
  只有 minor 却写 `keep`（应 `polish`）、没有问题却写 `polish`、问题没标 `severity`。改 `result.json` 再 `--ingest`（待作答目录保留）。
  **别为了过闸把 block 降成 minor**——判据写明了哪些算 block。
- **`figure_polish_pending:<name>`（warn）**：复核通过、带打磨意见；不必为它单独重画，下次重画这张图时意见会进任务书。
- **`reproduce_mismatch`**：脚本不可复现（随机数、时间戳、绝对路径），或 Codex 跑完脚本又手改了产物、`out/` 里有旧文件。
- **`draw_selfcheck_missing`**（W9-3，`draw_figures --go`）：Codex 最终消息里本批某张目标图缺 `SELFCHECK <图名> | viewed=yes | findings=<n>`
  行（或 viewed 不是 yes、findings 写成 `<n>` 之类）——整批不同步；看 `台账/codex/<call_id>/attempt_*/result.json`（`-o` 最终消息）
  与 `figures/work/draw_record.json` 的 `batches[].selfcheck.problems`，重跑该批（`--go --only <这批的图>`）。
- **`layout_lint_failed` 出现在 `draw_figures --go` 里**（W9-3）：复现产物有未放行的版式 lint 发现，**这张图没同步**（同批其他图已同步）；
  message 列出 `LINT` 行与 Codex 自检行报的 findings——按 LINT 行改，`--go --redraw <name>`（或 `--only`）。确属刻意的个例，
  由规格作者在 `layout_allow` 写理由（改规格 → S3 重跑），不是让 Codex 去绕。
- **分批中途有一批失败**：只丢这一批（`draw_record.json` 的 `batches[k].synced` 为空），其余批次照常；下一批自动从已同步脚本重起。
  补画：`--go --only <失败那批的图> [--redraw …]`。
- **`width_mismatch`**：没用 `charts.panels(width=规格行["width"])`，自己 `plt.figure(figsize=…)`。
- **`font_too_small`**：给某个文字对象单独设了 < 7 pt 的字号；数学上下标下限 4.9 pt。
- **栅格**：折线 / 柱 / 散点 / 多子图 / 示意图一律零栅格；只有热力图 / 时频图的数据层、照片允许栅格；
  文字永远要可提取（`set_rasterized` 会把文字一起栅格化）。
- **改了规格、数据、脚本任一** → manifest 对不上（`manifest_mismatch`）、复核记录失效——重画、重新复核。
- **y 轴不从 0 起**：柱图用 `ylim="tight"` 必须给 `ylim_note`（写进 y 轴标签）。
- **`schematic_text_mismatch`**：示意图里的字和规格对不上——节点文字改写 / 漏画 / 画两次、自己加了不带 gid 的
  `ax.text`、图元文字（刻度、说明、表格）不在规格该图元里、带标签的边 id 没写成 `"<from>-><to>"`、文字出画幅；
  或者**方法事实表 / 台账改了**（manifest 记的占位值过期）——重画。用 `S.node_from_spec` / `S.spec_edge` / `S.spec_glyph` 取字。
- **`schematic_text_hidden`**：示意图文字用了白色、半透明或墨色 / 注释灰 / 角色色以外的颜色。
- **`layout_lint_failed`**（W9-1）：manifest `layout.findings[]` 里每条未放行的版式问题一行（与画图时 stdout 的 `LINT` 行同文）——
  挪文字（`xytext` 偏移 / 换 `ha`、`va`）、图例移出数据区（`loc` 换角、`bbox_to_anchor` 放轴外、多子图 `charts.shared_legend`）、
  减刻度或旋转刻度标签、加高画布把脚注收进来（不缩字）、示意图拉开节点给边标签留位；然后 `--redraw`。也报：非占位条目**没有**
  `layout` 记录（W9 之前画的图、或绕过 `save()`）、记录的规则不全（旧 lint）、放行记录在当前规格 `layout_allow` 里找不到依据。
  检查器没有活图、不重跑 lint，只信控制器复现写的 manifest。
- **`layout_allow_without_reason`**（W9-1）：规格 `layout_allow[]` 理由空白或去空白后 < 5 字；这种条目 lint 也不放行。
  允许清单只给确有理由的个例（如标签刻意写在参考线上），不是关规则的开关；改了它规格行摘要就变，图要重画。
- **示意图里的负数**：占位值里作负号的 `-` 由控制器统一换成减号 U+2212（`{MF:…}` 值 `-14` → 图里 `−14`；日期 `2023-01-22`、
  编号 `T1-02`、`t-1` 不动）——口径只有一处（`schematic_spec.format_value`，经 `resolve_tokens`），脚本**不要**自己再换或换回，
  否则 `schematic_text_mismatch`。W8-C 之前画的、占位值含负数的图，闸会报「占位替换值与出图时不同」——重画即可。
- **`SchematicError`（脚本直接崩）**：节点文字放不下（原语不缩字）、元素出画幅、同一 id 画两次、折线有斜段——调布局或回报规格文字太长。
- **`override_without_reason`（用了 `charts.direct_labels`）**：直接标签会在 manifest 记 `grayscale.direct_labels=true`，
  规格 `style_overrides` 必须声明它（值 + 理由）。
- **`figure_image_model:<name>`（gap，图像模型模式）**：不是错，是提醒——位图的数值与文字只能靠复核核；投稿前换矢量或 600 dpi 线稿。
- **`image_selfcheck_failed` / `image_model_png_invalid` / `image_model_code_found`（图像模型模式）**：只拒那张图；看
  `figures/selfcheck_history.json`（逐图、跨运行）或 `figures/work/draw_record.json` 的 `batches[].selfcheck` 与 `code_found`。
  没有当前产物的图直接 `--go`（带着上次的问题重画，计图像尝试预算）；已有旧产物的图才要 `--go --redraw <name>`（另计重画预算）。
  ship_with_issues 下 `image_selfcheck_failed` / `draw_selfcheck_missing` 是**缺口**（PNG 合格、已自动带问题接受，`draw_record.json` 的
  `accepted`）——不用处理，问题会进图问题清单；PNG 不合格的那几张才是 block（没产物，下次 `--go` 补画）。
- **ship_with_issues 下 `--go` 说「没有要画的」**：图出一次就行——已同步 / 已带问题接受的图不自动重画；确要重画用 `--redraw <图名>`。
- **`ship_policy_strict`**：`--accept-best` / `--accept-attempt` 只在 `figure_ship_policy: ship_with_issues` 下可用；strict 项目里
  已带问题接受的图，`check_figure_style` 报 block `figure_known_issues`（改回 ship_with_issues，或重画到通过）。
- **`--accept-best` 挑了更差的那张**：自检字段一样时自动取较晚的一次；看过图后用 `--accept-attempt 图名=k --reason "…"` 指定。
- **`accept_best_no_attempt`**：这张图没有存档（W12 之前生成的）→ 先 `--import-attempts` 把 `$CODEX_HOME/generated_images` 里的原图导进来。
- **`image_attempts_exhausted:<name>`（图像模型模式）**：这张图已试满 `image_attempt_budget` 次——别再盲目重跑；看 message 里的历史摘要，
  同一个问题反复出现多半是提示词 / 规格难画（边太多、数据点太密、标注太挤），改规格或换脚本模式；确要多试就调高预算。
- **轴框 / 网格**：由画像 `axes_frame` 定（TII = `open`：去上右框、刻度朝外、浅横网格；缺省 `box` 四边框）。单图要改走 `style_overrides`。

## 去哪看

| 想知道 | 看 |
|---|---|
| 风格三层表、角色色板、栅格策略、DSL、闸规则 | `references/风格契约摘要.md`（全文：`assets/contracts/图表风格契约.md`） |
| `sci_style / charts / schematic / plot_data / save` 的函数与参数 | `references/图原语API.md` |
| 消融柱、趋势线、误差带、热力图、多子图、堆叠横条、示意图的写法 | `references/常见版式.md` |
| 从零到 S4 PASS 的一遍完整操作 | `references/逐步教程.md` |

## 参考资料（只引用、不复制）

Chen Liu. *figures4papers: Python scripts for high-quality figures*. GitHub, https://github.com/ChenLiu-1996/figures4papers （CC BY-NC 4.0）. 本 harness 借鉴其图形设计原则，未复用其代码与文本。
逐条裁决见 `docs/参考/figures4papers_借鉴说明.md`；色板用 Okabe & Ito (2008) 公开色盲安全色。
