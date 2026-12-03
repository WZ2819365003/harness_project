"""图表生产工具箱（切片 2 任务 2C）。

- `manifest`：`figures/figure_manifest.json` 条目的数据形状（**2A 冻结**，字段与
  `assets/schemas/figure_manifest.schema.json` 一一对齐）；
- `sci_style` / `charts` / `save`：风格、图原语与落盘（2C 实现；`save.save()` 返回 `manifest.ManifestEntry`）；
- `plot_data`：规格 DSL → 预期绘图数据；`spec`：schema / 摘要 / 画像 / 栅格策略；
- `review`：图复核记录的绑定与指纹；`review_fingerprint(record, root)` 供 runner `refresh_records` 判失效。
- `schematic`（W7）：示意图原语（英寸坐标画布、面板、节点、直角折线、⊕、色块矩阵、迷你曲线、时间轴……）；
  `schematic_spec`：示意图规格的纯逻辑（`{MF:}` / `{EV:}` 占位解析、工作区规格行、检查器的应有文字；不导入 matplotlib）。
- `lint`（W9-1）：版式 lint（出画幅 / 文字重叠 / 图例压数据 / 线穿文字 / 刻度标签重叠），`save()` 自动跑并记进 manifest `layout`。
- `image_model`（W11）：图像模型出图模式（`config/paper.json.figure_mode = "image_model"`）的纯逻辑——模式开关、提示词、
  期望数据表 / 示意图清单（复核包附件）、PNG 核查、PNG → 单页 PDF（不重采样）。

本文件只导入轻量模块（不导入 matplotlib）；`sci_style / charts / save` 按需 `from figure_kit import …`。
"""
from .manifest import (  # noqa: F401
    ArtistRecord,
    DataFile,
    Layers,
    Manifest,
    ManifestEntry,
    MANIFEST_ENTRY_FIELDS,
    OutputFile,
    PlotData,
    ScriptRef,
    SeriesEncoding,
)
from .review import review_fingerprint  # noqa: F401
