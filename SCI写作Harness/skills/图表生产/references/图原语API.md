# figure_kit 图原语 API

出图脚本只用这五个模块：`sci_style`（风格）、`plot_data`（取数）、`charts`（数据图）、`schematic`（示意图，W7）、`save`（落盘）。
导入：`PYTHONPATH=<harness>/lib`，`from figure_kit import charts, plot_data, save, schematic, sci_style`。

## sci_style

| 名 | 说明 |
|---|---|
| `apply(profile, overrides=()) -> StyleInfo` | 每张图画之前调一次：`rcdefaults()` → 主题默认 → 覆盖（每项 `{key, value, reason}`，理由为空 / 键不在白名单 / 值越界 → `OverrideError`）→ 拍 rcParams 快照。`profile` 是期刊画像 dict |
| `StyleInfo` | `style_version`、`font_family`（回退链上实际选中的）、`base_font_pt`、`column_width_in` / `double_column_width_in`、`overrides_applied`、`warnings` |
| `column_width(profile, "single"|"double")` | 画像栏宽（英寸） |
| `role_style(role)` | `{color, linestyle, marker, hatch}` |
| `ROLE_COLORS / ROLE_LINESTYLES / ROLE_MARKERS / ROLE_HATCHES` | 角色编码表（只读） |
| `STYLE_VERSION` | = 契约头部 `version`（现为 **1.2**：W9-3 版式 lint 与复核分级并入契约）；不等时 `apply()` 抛 `StyleContractMismatch` |
| `assert_rc_untouched()` | `save()` 自动调；`apply()` 之后改过 rcParams → `RcParamsTampered` |
| `tint(role, amount=0.85)` | 角色色与白线性混合（sRGB）→ `#RRGGBB`；示意图节点填充、阴影窗用。`tint("proposed") == "#D9EAF3"` |
| `INK` / `PAPER` / `ANNOT_GRAY` / `PANEL_EDGE_GRAY` / `GRID_GRAY` | 墨色 `#000000` / 纸色 `#FFFFFF` / 注释灰 `#666666` / 面板框灰 `#BFBFBF` / open 网格灰 `#D9D9D9`——**色值只在这里**，脚本不写色值 |
| `SCHEMATIC_EDGE_PT` / `PANEL_EDGE_PT` / `PANEL_LABEL_PT` / `NODE_FONT_PT` / `ANNOT_FONT_PT` | 0.6 / 0.5 pt；示意图三级字号 10（粗体）/ 8 / 7 pt |
| 画像 `axes_frame` | `box`（缺省：四边框、刻度朝内、网格关）/ `open`（去上右框、刻度朝外、0.4 pt 浅横网格、网格在数据下；TII 用）；`StyleInfo.axes_frame` |
| 画像 `figure_font_cjk_fallback` | 字体名列表（缺省空）；非空 → `font.family = [族, *回退]`，并入检查器字体允许集合（`cjk_font_keys`） |

## plot_data

| 名 | 说明 |
|---|---|
| `load_transformed(row, EVID, index=0)` | 第 `index` 个数据文件按 `transform`（filter → aggregate → sort）处理后的 DataFrame——**唯一**的取数口子 |
| `spec_series(row) -> (角色→列, 角色→系列名)` | 直接喂 `charts.*` 的 `series=` 与 `names=` |
| `expected_series(row, EVID)` | 控制器 / 检查器用：每个系列应画出的 `(x, y)` 与摘要 |
| `select_series(df, colspec)` | 列 + 行选择器 → `(筛过并丢空值的 df, 列名)`（原语内部用） |

## charts

所有原语：`series` = `{角色: 列}`（列可写 `"<列> | <分组列> == <值>"`），`names` = `{角色: 系列名}`（= 规格系列名 = 图例文字）。
原语给每个数据图元设 gid（`series:<名>` / `band:<名>` / `matrix:<名>` / `ref:<名>`），save 靠它把图元绑定到规格系列。

| 原语 | 说明 |
|---|---|
| `panels(nrows=1, ncols=1, *, width="single", height_in=None, labels="(a)", sharex, sharey)` | 按画像栏宽建图；1×1 返回 `(fig, ax)`，否则 `(fig, axes 二维)`；多子图标 `(a)(b)` |
| `line(ax, df, x, series, *, names, markers=True, xlabel, ylabel, legend=True)` | 折线；x 全是整数时刻度取整；> 4 条告警 |
| `grouped_bar(ax, df, categories, series, *, names, edge=True, hatch=True, annotate=False, fmt="{:.2f}", dodge=True, bar_width=0.8, ylim="zero", ylim_note=None, xlabel, ylabel, legend=True)` | 分组柱：黑边 0.6 pt、角色纹理；`dodge=False` 各系列画在类别中心（行选择器分组时）；`annotate` 仅 ≤ 8 根柱；`ylim="tight"` 必须给 `ylim_note`；有正有负时画 0 参考线 |
| `heatmap(ax, df, index, columns, *, kind="sequential"|"diverging"|"cyclic", vmin, vmax, center=0, colorbar=True, colorbar_label, xlabel, ylabel)` | 热力图（栅格数据层）；`columns` 可为 `{列: 系列名}` |
| `error_band(ax, x, mean, lo, hi, role, *, name, band_kind="SD"|"SE"|"CI95", alpha=0.25, markers=False)` | 均值线 + 误差带；规格 `error_bars.kind` 必须声明同一口径 |
| `shared_legend(fig, axes, *, ncols=None)` | 多子图共享图例放图下方（图外、无框） |
| `grouped_bar(..., annotate="series_color")` | 柱顶标值用系列色（`annotate=True` 仍是墨色）；同样 ≤ 8 根柱、基准字号 |
| `stacked_barh(ax, df, categories, series, *, names, annotate="inside", total=True, fmt="{:.2f}", total_fmt=None, edge=True, hatch=False, bar_height=0.6, min_label_frac=0.08, xlabel, ylabel, legend=True)` | 堆叠横条：第一个类别在最上；段中标段值（暗底反白）、条末标合计；段值非负；每段 gid `series:<名>`，plot_data 取**段长**；有网格时换成 x 向网格 |
| `direct_labels(ax, series_names=None, *, offset_pt=3.0)` | 线末端写系列名（同色、基准字号、自动错开），代替图例；文字 gid `direct_label:<名>`；**规格须声明** `grayscale.direct_labels: true`（否则 `override_without_reason`） |
| `stem(ax, x, y, role, *, name, baseline=True)` | 茎叶图；gid 绑在标记线（`series:<名>`），基线 `ref:stem:<名>` |
| `reference_line(ax, *, y= 或 x=, label=None, name, role="neutral")` | 参考线（角色色 + 线型，0.75 pt），gid `ref:<名>`，标签写在线端 |
| `shade_window(ax, x0, x1, *, name, label=None, role="neutral", amount=0.85)` | 阴影窗（`tint` 填充、压在数据下），gid `ref:<名>`，标签写在窗顶 |

## schematic（示意图，`kind: schematic`）

画布数据坐标 = 英寸（原点左下、y 向上）；`xy` 是左下角（`sum_node` 是圆心）。所有文字 / 图形必须在画幅内，文字放不下 →
`SchematicError`（不缩字；节点文字只在空格或两个中文字符之间自动换行）。每个原语设 gid：`panel:<标签>`（标题
`panel:<标签>:title`）/ `node:<id>` / `edge:<id>` / `glyph:<id>`；同一 gid 只能画一次。颜色全部经 `sci_style`。

| 原语 | 说明 |
|---|---|
| `canvas(profile=None, width="single", height_in=2.4) -> (fig, ax)` | 画幅宽 = 画像栏宽；单个 Axes 占满、无坐标轴、无版式引擎 |
| `panel(ax, box, label, title=None)` | `box=(x, y, w, h)`；淡灰圆角框（0.5 pt）+ 粗体 `(label)` 10 pt + 标题 8 pt |
| `box(ax, xy, wh, text, role, *, id, shape="round"|"rect"|"pill")` | 节点：`tint(role)` 填充、角色色 0.6 pt 描边、8 pt 墨色居中文字；返回 `(框, 文字)` |
| `arrow(ax, p, q, *, id, kind="straight"|"elbow", via="h"|"v", label=None)` | 0.6 pt 墨色、小 `-|>` 头；`elbow` 走一个直角 |
| `elbow(ax, points, *, id, label=None)` | 显式直角折线（斜段 → 错误），最后一段带箭头；标签写在最长段中点（7 pt、白底） |
| `sum_node(ax, xy, r=0.07, *, id)` | ⊕（圆 + 两笔描边） |
| `matrix_glyph(ax, xy, wh, *, id, rows=3, cols=8, roles=(...), edge_role=None, caption=None)` | 色块矩阵（每行一个角色两档淡色交替），说明 7 pt 注释灰 |
| `sparkline(ax, xy, wh, values, role, *, id, ticks=("1","28"), ylabel=None, caption=None)` | 迷你曲线（示意，不是数据）+ L 形轴 + 端点刻度 |
| `timeline(ax, xy, w, segments, *, id, cut_at=None, cut_label=None, height=0.24)` | `segments=[{text, role, weight?}]`，截止日虚线在第 `cut_at` 个段边界 |
| `checklist(ax, xy, items, role, *, id, row_h=0.2, w=None)` | 勾选清单（描边勾） |
| `config_table(ax, xy, rows, *, id, col_widths=None, row_h=0.17, header=True)` | 三线小表，7 pt |
| `dimension(ax, p, q, text, *, id, orient="h"|"v")` | 双箭头尺寸标注 |
| `spec_node / spec_panel / spec_edge / spec_glyph(row, …)` | 取规格项（深拷贝）；没有 → `SchematicError` |
| `node_from_spec(ax, row, id, xy, wh, *, shape)` / `panel_from_spec(ax, row, label, box)` | 直接按规格画（文字逐字取规格） |

带标签的边 id 写 `"<from>-><to>"`（检查器按它找规格边）。示意图里**不许**有不带 gid 的自由文字。

## save

`save(fig, out_dir, name, spec_row, data_files, plot_data_expected=None, *, script_path=None, manifest_path=None) -> ManifestEntry`

- 出 `<out_dir>/<name>.pdf` + `.png`（600 dpi），`SOURCE_DATE_EPOCH=0`、无创建时间，逐字节可复现；
- 实测页框 / PNG 尺寸、栅格对象数、应有文字字符数；遍历图元记 `artists[]` 与系列实际编码 `series[]`；
- 从图元提取实际 `(x, y)` 与预期（`None` = 按规格现算）配对成 `plot_data[]`；
- 写 `<out_dir 上一级>/figure_manifest.json`（同名替换）。路径一律规范位置（`figures/out/…`、`evidence/data/…`）。
- `spec_row` 原样传（控制器核它的摘要）；`data_files` 只能在某个 `evidence/data/` 下。
- 示意图：传工作区规格行（占位已替换，带 `original` / `resolved`）即可——`spec_sha256` 按还原的原规格行算；另记
  `schematic.texts[]{gid, text, color, size_pt, bbox_in}` 与 `schematic.resolved`。占位值已由控制器排好版（负数用减号 `−`，
  `schematic_spec.format_value`）；脚本逐字取用，不要再换字符。
- 柱图提取认竖柱 / 横条（按柱容器方向）与堆叠段（段长）；有 `direct_labels` 的图在 `overrides_applied` 记 `grayscale.direct_labels=true`。
- 版式 lint（契约 1.2 §十六）：最后跑 `lint.lint(fig, allow=spec_row["layout_allow"])`，结果记 `layout{rules, findings[], allowed[]}`
  并打 `LINT …` 行到 stdout（见下节）；有 finding **不抛异常**——控制器复现时这张图不同步（`draw_figures` 的 `layout_lint_failed`），
  已同步的由 S4 `layout_lint_failed` 复核。

## lint（版式自查，W9-1）

`lint.lint(fig, *, allow=()) -> list[Finding]`（`save()` 自动调；画到一半也可以自己调来试位置）。`Finding{rule, artists,
texts, message, allowed, reason}`；`f.line(图名)` → 固定格式一行。五条规则：`text_outside_canvas`（出画幅）、
`text_overlap`（文字相距 < 2 pt）、`legend_over_data`（图例压 `series:/band:/matrix:` 图元）、`text_over_line`（线穿文字：
数据线、`ref:` 参考线、示意图边与节点 / 面板框线）、`ticklabel_overlap`（相邻刻度标签相交）。Agg 渲染后按显示坐标算，
不改 rcParams、不改图。

```text
LINT text_over_line | text "Spring Festival", ref:spring | fig_x: 线 ref:spring 穿过文字 "Spring Festival"——…
LINT-ALLOWED <rule> | <artists> | <图名>: <message> | reason: <理由>
LINT-SUMMARY fig_x | findings=1 | allowed=0
```

- 读法：`<artists>` 第一个通常是文字（gid 或 `text` / `xtick` / `ylabel` / `legend` + 原文），第二个是压它的东西（线的 gid、
  另一段文字、数据系列）。改法按规则：挪文字（`xytext` 偏移、换 `ha/va`、换位置）、图例移出数据区（`loc` 换角、
  `bbox_to_anchor` 放轴外、多子图 `charts.shared_legend`）、减刻度或旋转刻度标签、加高画布把脚注收进来（不缩字）。
- 确需保留（如标签刻意写在参考线上）→ **规格作者**在规格行加 `layout_allow: [{rule, text_contains, reason}]`（理由 ≥ 5 字）；
  Codex 画图时规格是只读副本，不能加放行。不要为过闸加允许清单，复核会看到（参考线轻微穿过但可读 → minor，遮住数据 → block）。
- 交图前逐图的自检行（任务书「自检」节）：`SELFCHECK <图名> | viewed=yes | findings=<n>`，`<n>` 取最后一次运行的 `LINT-SUMMARY`。

## 禁止

直接改 `matplotlib.rcParams` / `plt.style.use`；裸 `ax.plot/ax.bar/ax.scatter` 画数据；自己筛选排序聚合；
`plt.figure(figsize=…)` 定宽；`bbox_inches="tight"`；随机数 / 时间 / 绝对路径进图；脚本里写色值；
示意图里不经原语的 `ax.text`、改写规格文字、嵌入 / 描摹版式参考图。
