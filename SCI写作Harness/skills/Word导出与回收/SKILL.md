---
name: Word导出与回收
description: Word = Markdown 正文 + 带 Word 参数的样式文件 + 渲染脚本。S6 每次编译通过自动重出 `输出/可编辑稿/paper_editable.docx` 与可编辑中间稿 `paper.md`（后置构建器 export_docx，内含 check_docx；word_compare 开时再跑 compare_layout 与 LaTeX PDF 比几何与页数）；缺省 IEEE 双栏（版心实测自编译 PDF），`--layout single` 单栏；公式为 Word 原生编号公式、每段一个书签；人在 Word/md 里改完用 word_diff 出改动报告再手工改回 .tex——**不自动写回 LaTeX**。当用户要「转 Word」「导出 docx / md」「只改 md 重出 Word」「换个期刊的 Word 版式 / 写一份样式文件」「改 Word 字号栏距题注」「render_docx 怎么用」「Word 里改完怎么回收」「word_diff / check_docx / compare_layout 报错」「docx_stale / docx_not_two_column / docx_geometry_mismatch / docx_equation_number_misaligned / md_edited_preserved / builder_failed export_docx」「为什么不能自动写回」时触发。
---

# Word 导出与回收：Markdown + 样式参数 + 脚本 = Word

合作者、导师常常只肯在 Word 里改稿。这个模块给一份**方便改**的 Word 稿（和一份人可读可改的 Markdown 中间稿），再把改动**对照**回来；
真源始终是 `paper/sections/*.tex` + 证据台账 + 方法事实表。

```
paper/main.tex ──flatten──▶ build/docx/flat.tex ──to_markdown.lua──▶ paper.md ─┐
                                                                                ├─ render_docx.py ─▶ paper_editable.docx ─▶ check_docx
                                assets/word_styles/<期刊>.json（全部版式数值）──┘      （由样式文件现生成 reference.docx → pandoc → 双栏后处理）
```

- **正文**：`paper.md`（pandoc Markdown，约定写法见下）——`build/docx/paper.md` 与发布件 `输出/可编辑稿/paper.md`。
- **样式参数文件**：`assets/word_styles/ieee_transactions.json`（IEEE 双栏；TII 期刊画像的 `word_style` 指向它）、
  `single_column.json`（单栏）。**字号、行距、段前段后、题注、三线表线粗、单元格边距、参考文献标签栏、首字下沉、断字、页码……
  所有数值都在这里**；`ieee_layout.py` / `make_reference_docx.py` 只读参数（测试钉住：改一个参数 → docx 跟着变）。
- **脚本**：`lib/scripts/render_docx.py --md … --style … --out …`。**不依赖 LaTeX**：任给一份符合约定的 md 就能出 Word。

## 什么时候发生

- **自动**（长效机制）：S6 PASS 后的后置构建器 `build_review_pdf.py → export_docx.py → compare_layout.py`。每次编译通过都重出 Word
  与 md；`export_docx` 内跑 `check_docx`，不合格退 2 → runner 记 `builder_failed`、**S6 FAIL**；`compare_layout` 只在
  `config/paper.json.word_compare: true` 时跑（真实项目开着），超出容差只是 `builder_warned`（退 1，不阻断）。
- **手动**：想换版式、想从一份自己改过的 md 出 Word、想单独看版式对比时。

## 命令

```bash
export SCI_PROJECT=projects/<项目名>
R="uv run --python 3.12 --with-requirements requirements.txt python"

# 0. 前提：编过（compile_paper 把 BibTeX 的 main.bbl 复制到 build/main.bbl，参考文献编号只认它）
$R lib/scripts/build_main_tex.py --mode review && $R lib/scripts/compile_paper.py
# 1. 导出（S6 会自动做；package.json：导出Word）：flatten → paper.md → render_docx → check_docx
$R lib/scripts/export_docx.py                      # 缺省 --layout ieee（样式 = 期刊画像的 word_style）；--layout single 另存单栏
$R lib/scripts/check_docx.py                       # 只读闸，0 = 忠实导出（export 内已跑过同一套）
# 2. 版式对比（真 Word 优先，60 s 不返回或被拒 → 回退 LibreOffice）；word_compare 没开时手动加 --always
$R lib/scripts/compare_layout.py --always          # → build/docx/layout_compare.json + layout_compare_p<N>.png
# 3. 只凭 md + 样式出 Word（不经 LaTeX；在副本上）
$R lib/scripts/render_docx.py --md 输出/可编辑稿/paper_我的修改.md --out /tmp/x.docx \
    [--style assets/word_styles/ieee_transactions.json] [--geometry build/docx/layout_geometry.json | --pdf build/paper.pdf]
# 4. Word 里改完出报告（package.json：Word改动报告）
$R lib/scripts/word_diff.py --edited 输出/可编辑稿/paper_editable_改.docx
# 手工修过 build/docx/flat.tex（绕开一个 flatten 不认的命令）时：
$R lib/scripts/export_docx.py --from-flat          # 记录标 from_flat；残留命令照样被 check_docx 拦
```

## md 的约定写法（`export_docx` 生成的就是这样；手写照抄）

| 写法 | 含义 |
|---|---|
| YAML 头 `title:` / `author:` | 题目 / 作者（ieee：通栏单栏节） |
| `::: abstract` … `:::`、`::: index-terms` … `:::` | 摘要 / Index Terms 段；「***Abstract***—」标签由样式文件 `abstract.label` / `separator` 加回 |
| `[]{#P_<段 id>}` 放段首 | 段落书签（`word_diff` 靠它对齐段落）——**别删** |
| `# I. Introduction {#sec:intro}`、`## A. Setup`、`### 1) Details` | 节标题；**编号是文字，自己写**（ieee 的 Heading 3 行内） |
| `$$ 公式 $$ {#eq:3}` | 带号陈列公式（式号 = 3，紧跟公式，中间最多一个空格或换行） |
| `$$\begin{align} a &= b \tag{4} \\ c &= d \tag{5} \end{align}$$` | 多行，每行各自的号（单行式也可以用 `\tag{n}`） |
| `$$ 公式 $$`（不带标记） | 不编号的陈列式 |
| `![Fig. 1. 题注](../../figures/out/x.png){#fig:x width="3.15in"}` | 图（路径相对 md；宽度以 `image.column_width_in` = 3.5 in 为一栏折算到实际栏宽） |
| `::: wide` … `:::` | 跨栏图表（ieee：切出单栏节） |
| 表格 + 下一行 `: TABLE I. 题注 {#tab:x}` | 表（ieee：表题在上、三线表） |
| `[Short]{.dropcap}-term …` | 首字下沉（样式 `drop_cap`） |
| `# References {#harness-references}` + 编号列表 `1.  作者, “题目,” …` | 参考文献（每条 → 「[n] 正文」悬挂缩进） |
| 正文里的 `[n]`、`(3)`、`Section [III](#sec:method)` | 引用编号、式号引用、节引用都是**纯文字**（加删图表公式不会自动重编号） |

md 按 pandoc 的 `markdown-smart` 读写：弯引号、破折号、省略号、不断行空格（LaTeX 的 `~`）都是 Unicode 字符原样写，不做 `--`→– 替换。
数字仍是**已渲染的文字**：`\EV` / `\MF` 的值在 md 里就是数，改了它等于改了证据——回收时照 word_diff 的 ⚠ 规矩走台账。

## 样式参数文件（怎么为新期刊写一份）

1. 复制 `assets/word_styles/ieee_transactions.json` 为 `<期刊>.json`，改 `style_id`、`name`；
2. 按期刊模板改数值（键名与家族 `通用模块/写作模块` 的 `doc_config.json` 对齐；单位：长度 twips、字号 half-points、`*_in` 英寸、`*_pt` 磅）：

| 节 | 管什么 |
|---|---|
| `layout` | `ieee`（pandoc 后跑双栏后处理）/ `single`（只用 reference.docx） |
| `page`（`size`、`margin`） | 纸张、左右页边距、页脚距（ieee 的上下边距与页眉距由 `geometry` 的基线反推） |
| `columns`（`count`、`gap_in`、`front_matter_full_width`） | 栏数、栏间距、题目区是否通栏 |
| `geometry`（`source`、`fixed`） | `measure_from_pdf`：有编译 PDF 就实测版心，实测值覆盖几何类字段（页面、边距、栏距、正文字号/行距/缩进、题目/作者/摘要字号与位置、页码字号）；`fixed`：一律用本文件。`fixed` 只放别处写不了的纵向基线 |
| `fonts.body` | 四个字体槽 |
| `body`、`title`、`author`、`abstract`、`index_terms`、`headings.{1,2,3}`、`caption.{figure,table}`、`image`、`table`、`equation`、`references`、`footnote` | 段落属性：`size`、`bold`/`italic`/`small_caps`、`line`+`lineRule`、`before`/`after`、`align`、`firstLine`/`left`/`hanging`、`keep_next`/`keep_lines`、`hyphenate`；可写表达式 `"1.25*line"`、`"indent"`、`"0.6*abstract_line"`、`"body"`（按生效值现算）；`word_styles` 写这些参数落到哪些 Word 样式 |
| `table`（`style: three_line`、`rules`、`cell_padding`、`cell_margin`）、`references`（`label: right_aligned`、`label_sep_pt`）、`equation`（`mode: native_numbered`、`split_wide`）、`drop_cap`、`hyphenation`、`header.page_number`、`hyperlink`、`compat_mode` | 各自的版式规则 |

3. 期刊画像 `assets/journals/<J>/<type>/<stage>.json` 写 `"word_style": "assets/word_styles/<期刊>.json"`（相对 harness 根）；
4. 先 `render_docx.py --md <一份手写 md> --style <新样式> --out x.docx` 看效果（自检四条同 check_docx），再在项目里 `export_docx`。

**改样式只改文件，不改代码。** 改了样式文件，已导出的 Word 在 `check_docx` 里就是 `docx_stale`（样式文件在导出输入摘要里），重导即可。
`assets/templates/word/reference.docx` 是 `single_column.json` 的生成物（`lib/docx_kit/make_reference_docx.py --style …` 可重生成），
渲染时一律按当次样式现生成，不读它。

## 只改 md 重出 Word

1. **复制一份** `输出/可编辑稿/paper.md`（例如 `paper_我的修改.md`，放同一目录，图片相对路径才不变）——发布件会被下次导出覆盖；
   若你直接改了发布件，下次导出会先另存为 `paper.edited-<时间>.md` 再覆盖（warn `md_edited_preserved`）。
2. 改文字、公式、表；保留段首 `[]{#P_…}` 与 `{#eq:n}` 标记。
3. `render_docx.py --md paper_我的修改.md --out paper_我的修改.docx --geometry build/docx/layout_geometry.json`
   （给实测几何 = 与导出件同一版心；不给 = 样式文件的固定几何）。
4. 要回收进论文：对这份 docx 跑 `word_diff.py --edited …`，照报告手工改 `.tex`（下节）。**md 不是真源**，S6 下次会从 `.tex` 重出。

## 产物

| 路径 | 是什么 |
|---|---|
| `输出/可编辑稿/paper_editable.docx` | Word 稿（缺省 IEEE 双栏）：公式 OMML（原生带编号陈列式）；图 600 dpi PNG + 题注；表可编辑；引用 `[n]`；参考文献悬挂缩进；每个 `% @P` 段首书签 `P_<段 id>` |
| `输出/可编辑稿/paper.md` | 可编辑 Markdown 中间稿（图片路径相对它自己） |
| `输出/可编辑稿/paper_editable_single.docx` | `--layout single`：单栏直排（Letter、1 in 边距、Times 10 pt、1.15 行距、式号写在公式末尾） |
| `输出/可编辑稿/README.md` | 导出时间、样式文件、来源 PDF / docx / md 的 sha256、统计、使用说明、已知损失 |
| `build/docx/flat.tex`、`build/docx/paper.md` | 展平单文件；由它转出的 md（Word 由这份 md 渲染） |
| `build/docx/layout_geometry.json` | ieee 版用的版心（实测自 `build/paper.pdf`，或样式文件的固定几何，`measured` 标明） |
| `build/docx/paper_editable.orig.docx` | 最近一次导出的原件——`word_diff` 的对照基线，别改 |
| `build/docx/export_record.json` | 版式、样式文件（路径 + sha）、输入摘要、两条 pandoc 命令、md 与 docx 摘要、每段书签与渲染值、统计、版式后处理报告 |
| `build/docx/layout_compare.json`、`layout_compare_p<N>.png`、`layout_compare_render.pdf` | `compare_layout`：渲染器、页数、栏几何误差、上下界、逐页栏数、并排图（左 LaTeX 右 Word） |
| `台账/word_diff/<时间>.md` | 改动报告：每段原文 / 改后 / 差异高亮，⚠ 新数字，书签丢失的段单列 |

## 闸 `check_docx`（全部 block；export 内也跑）

| rule | 修法 |
|---|---|
| `docx_missing` | 没导出过 / 导出记录没了 → `export_docx.py` |
| `docx_stale` | 源（`.tex`、台账、方法事实表、`.bbl`、图、**样式参数文件**、Lua 过滤器、渲染代码）在导出后变了，或 docx 被人改过 → 重导；改稿在副本上改 |
| `docx_unresolved_command` | docx 里残留 `\命令` 或 `??` → 看 `build/docx/flat.tex` / `paper.md`：未定义的 `\ref`、没转成公式的数学、手工留下的命令 |
| `docx_citation_unresolved` | 残留 `[@key]` / `[?]` / 裸文献键 |
| `docx_figure_count` | docx 图数 ≠ `figures/figure_manifest.json` |
| `docx_equation_count` | Word 陈列公式数 < 源里的陈列公式环境数 |
| `docx_value_missing` | 正文引用的台账值在 docx 对应段落里找不到 |
| `docx_bookmark_missing` | 某个 `% @P` 段没有书签 |
| `docx_not_two_column` | （ieee）摘要所在节不是双栏 |
| `docx_geometry_mismatch` | （ieee）纸张、左右边距、栏宽、栏间距与**期望几何**差 > 0.03 in：期望几何以样式文件为准——`fixed` 用样式文件的固定几何，`measure_from_pdf` 用导出时实测的 `layout_geometry.json` |
| `docx_equation_number_misaligned` | （ieee）陈列公式不是 Word 原生带编号陈列公式（`m:eqArr`，带号行 `#` + `(n)`），或式号序列与源不一致 |

`compare_layout`（S6 后置，`word_compare` 开时）：`layout_page_count`（页数差 > 1）、`layout_geometry`（栏几何 > 0.03 in）、
`layout_columns` / `layout_vertical` / `layout_font_size` / `layout_renderer_fallback` / `layout_render_failed`——**全是 warn**（退 1，不阻断 S6）。

## IEEE 双栏版式做了什么（`lib/docx_kit/ieee_layout.py`，数值全取样式文件）

分节（题目 + 作者通栏单栏节 → 连续分节符 → 双栏，摘要在左栏；`::: wide` 切单栏节）；页面与页眉页码；自动断字（居中标题/表题不断字）；
正文固定行距两端对齐首行缩进（公式/列表后的续段不缩进）；摘要 / Index Terms；Heading 1 居中小型大写、Heading 2 斜体、Heading 3 行内；
首字下沉；**Word 原生带编号陈列公式**（`m:oMathPara > m:eqArr`，带号行 `#(n)`，放不下一栏的单行式在顶层「, + \qquad」处断行，
式号挂最后一行——Word 不会自动折行原生编号公式）；图宽 = 栏宽 × md 里的倍数；表题「TABLE I」换行 + 小型大写标题、三线表；
参考文献 `\t[n]\t正文` 标签右对齐、悬挂缩进；**`P_*` 书签不删不挪**。

真实项目（`20260922_城市负荷预测`，真 Word 16.110 渲染）：页数 5 = 5；栏几何误差 ≤ 0.03 in（W3 验收 0.0006 in；W5 起经 md 中间稿，
与「flat.tex 直转」逐块文字、样式、书签相同）。

## Word / md 里改完怎么回收

1. `word_diff.py --edited <改过的.docx>` → `台账/word_diff/<时间>.md`（按「接受全部修订」后的文字比；公式文字以 `⟦…⟧` 出现）。改的是 md：先 `render_docx.py` 出 docx 再比。
2. 照报告**手工**改 `paper/sections/*.tex`，S5 → S6 重跑（S6 会自动重出 Word 与 md）。
3. 报告里 **⚠ 新数字**：不能直接敲进 `.tex`——结果类先登记 `evidence/ledger_spec.json` → `build_ledger` → `build_evidence_tex`，正文写 `\EV{键}`；
   参数类先登记 `config/method_facts.json` → `build_method_facts_tex`，正文写 `\MF{fact_id}`。
4. 书签丢失的段（删了段首、整段剪切粘贴）对不上，报告只列原文，靠人对照。

## 为什么不自动写回 LaTeX

- **防火墙**：正文里的结果数字只能是 `\EV` 宏、参数只能是 `\MF` 宏。Word / md 里的数字只是文字；自动写回就是把手敲数字塞进 `.tex`。
- **结构不对应**：编号是导出时写死的文字、宏已展开、浮动体就地放，机械合并会悄悄改坏宏、标签与式号。人照报告改，改动才可审。

## 已知转换损失

两种版式共有：节/图/表/式号与 `[n]` 是写死的文字；参考文献是纯文字（不是引文域），小型大写、URL 断行不保留；`\EV` / `\MF` 是渲染后的数字。
**IEEE 双栏版**：逐行断行、断字、分页不一致（两套排版引擎）；浮动体就地放置（`figure*` 的单栏节放原位，前面的双栏文字会被平衡分栏）；
公式字体 Cambria Math，长式断成两行，`log b` 显示为 `logb`；LibreOffice 打开时原生编号 `#` 可能不认（以 Word 为准）；作者脚注带编号。
**单栏版**：单栏直排；式号是公式末尾的 `(n)` 文字。

## 红线

- Word 稿与 md **不是**真源、**不能**投稿；投稿包只认 LaTeX（S7）。
- 不写回 `.tex`；⚠ 数字先进台账。`check_docx` 只读，`word_diff` 只写 `台账/word_diff/`。
- 样式数值只进样式参数文件，不进代码。
