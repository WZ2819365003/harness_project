#!/usr/bin/env python3
"""图像模型出图模式（W11；`config/paper.json.figure_mode = "image_model"`；契约「图像模型模式」节）的纯逻辑。

用户 2026-09-28：「限定一下用 codex 画图，不要用 python 画了」——图由 Codex 内置的 `image_gen` 按**控制器写的提示词**生成位图，
Codex 不写、不跑任何绘图代码。代价（用户 09-27 已知悉）：位图、文字不可提取、连线与曲线可能画错——所以提示词把一切可核的
东西写死（逐字文字、编号边「恰好 N 条」、全部数据点），复核方按同一份表逐字 / 逐边 / 逐值核对。

| 函数 | 做什么 | 谁用 |
|---|---|---|
| `figure_mode(root)` / `figure_mode_problem(paper)` | 读 / 校验 `figure_mode ∈ {script, image_model}`（缺省 script） | `draw_figures`、`check_scoping`（S0） |
| `expected_data_md(row, evidence_dir)` | 期望数据表（`plot_data.expected_series` 的**全部**点；同 x 的系列并成宽表；变换后的源表与规格提到的辅助表） | 提示词、复核包 `expected_data.md` |
| `schematic_spec_md(row)` | 示意图的面板 / 节点（逐字）/ 编号边「恰好 N 条」/ 图元清单（row 须已替换占位） | 复核包 `schematic_spec.md` |
| `review_docs(root, row)` | 复核包的两份文件（占位按当前事实表 / 台账替换）；其摘要进记录指纹 | `figure_kit.review.binding`、`review_figures` |
| `prompt_for(row, profile, evidence_dir)` | 该图交给 image_gen 的提示词（示意图沿用 `build_style_reference_prompts` 的写法；数据图带全表、角色编码、坐标轴、图例） | `draw_figures` |
| `aspect(row, profile)` | 刊载宽 × 高（高：规格 `emphasis` 里「高约 X–Y in」取中值；没写 → 单栏 4:3、双栏 3:2） | 提示词 |
| `png_problem(path)` / `plotting_software(path)` | PNG 合格？（存在、能解码、是 PNG、长边 ≥ 1024 px）/ 带绘图库 Software 标记？ | `draw_finalize` |
| `wrap_png_pdf(png, pdf, width_in)` | 单页 PDF，页宽 = 栏宽，**原样嵌入**（8 位 RGB / 灰度非隔行 PNG 直接搬 IDAT，其余解码后无损 Flate；带透明的铺白）；逐字节确定 | `draw_figures` |
| `image_attempt_budget(root)` / `image_attempt_budget_problem(paper)` | （W11-b）每张图图像模型出图的尝试次数上限 `config/paper.json.image_attempt_budget`（缺省 4，正整数；写错 → `ValueError`） | `draw_figures` |
| `retry_paragraph(fields, failed, note, rules)` / `with_retry(prompt, paragraph)` | （W11-b）上一次没同步的图：提示词末尾追加 `PREVIOUS ATTEMPT FAILED ON: …`（未过的字段 + Codex 说明原文加引号），正文一字不动 | `draw_figures` |
| `ship_policy(root)` / `ship_policy_problem(paper)` | （W12）出件策略 `config/paper.json.figure_ship_policy ∈ {strict, ship_with_issues}`（缺省 strict；写错 → `ValueError`） | `draw_figures --accept-best`、`check_figure_style`、`review_figures --check`、`check_scoping`（S0）、图问题清单 |

本模块不导入 matplotlib（`prompt_for` 取角色编码时才按需导入 `sci_style`）。
"""
from __future__ import annotations

import json
import math
import re
import zlib
from pathlib import Path
from typing import Any, Mapping

from . import plot_data
from . import schematic_spec as SS

__all__ = [
    "FIGURE_MODES",
    "DEFAULT_FIGURE_MODE",
    "IMAGE_MODEL",
    "MIN_LONG_SIDE_PX",
    "LOW_DPI",
    "PROMPT_DIR",
    "UNSUPPORTED_KINDS",
    "REVIEW_DOCS",
    "CODE_SUFFIXES",
    "figure_mode_problem",
    "figure_mode",
    "print_width_in",
    "aspect",
    "edge_count",
    "fmt",
    "expected_data_md",
    "schematic_spec_md",
    "review_docs",
    "prompt_for",
    "png_size",
    "png_problem",
    "plotting_software",
    "effective_dpi",
    "wrap_png_pdf",
    "contract_section",
    "DEFAULT_IMAGE_ATTEMPT_BUDGET",
    "image_attempt_budget_problem",
    "image_attempt_budget",
    "RETRY_MARK",
    "retry_paragraph",
    "with_retry",
    "SHIP_POLICIES",
    "DEFAULT_SHIP_POLICY",
    "SHIP_WITH_ISSUES",
    "ship_policy_problem",
    "ship_policy",
]

FIGURE_MODES: tuple[str, ...] = ("script", "image_model")
DEFAULT_FIGURE_MODE = "script"
IMAGE_MODEL = "image_model"
#: 交图 PNG 的长边下限（image_gen 的最小常用尺寸 1024）。
MIN_LONG_SIDE_PX = 1024
#: 有效分辨率低于它 → S4 warn `figure_raster_low_dpi`。
LOW_DPI = 300.0
#: 同步后的提示词文件（manifest `script` 指向它）。
PROMPT_DIR = "figures/src/image_prompts"
#: 图像模型不许生成的图型：照片必须是真实设备的照片。
UNSUPPORTED_KINDS: tuple[str, ...] = ("photo",)
#: 图像模型图的复核包附件（`review_docs` 的键）。
REVIEW_DOCS: tuple[str, ...] = ("expected_data.md", "schematic_spec.md")
#: 工作区里出现这些后缀的新文件 = 写了代码（`image_model_code_found`）。
CODE_SUFFIXES: tuple[str, ...] = (
    ".py", ".pyc", ".ipynb", ".svg", ".tex", ".tikz", ".pgf", ".js", ".mjs", ".ts", ".html", ".htm", ".r", ".m",
    ".jl", ".gp", ".gnuplot", ".plt", ".sh", ".bash", ".zsh", ".ps1", ".bat", ".dot", ".mmd", ".vl", ".vg",
)
#: PNG 的 `Software` 文字块里出现这些 → 是绘图程序画的（`image_model_code_found`）。
PLOTTING_SOFTWARE: tuple[str, ...] = (
    "matplotlib", "plotly", "bokeh", "seaborn", "gnuplot", "graphviz", "cairo", "inkscape", "tikz", "pgfplots",
    "vega", "altair", "ggplot", "origin", "matlab",
)
#: 每张图图像模型出图的尝试次数上限缺省值（W11-b；`config/paper.json.image_attempt_budget`）。
DEFAULT_IMAGE_ATTEMPT_BUDGET = 4
#: W12 出件策略：strict（缺省：没通过的图不出件）/ ship_with_issues（`draw_figures --accept-best` 可把存档尝试里最好的一张
#: 带着已知问题装进稿件，闸改记缺口 `figure_known_issues:<图名>`，S6 写图问题清单）。
SHIP_POLICIES: tuple[str, ...] = ("strict", "ship_with_issues")
DEFAULT_SHIP_POLICY = "strict"
SHIP_WITH_ISSUES = "ship_with_issues"
#: 上一次没同步的图，提示词末尾追加段的开头（W11-b）。
RETRY_MARK = "PREVIOUS ATTEMPT FAILED ON:"
NOMINAL_WIDTH_IN = {"single": 3.5, "double": 7.16}
DEFAULT_ASPECT = {"single": (4, 3), "double": (3, 2)}
#: 源表 / 辅助表进提示词的上限（行、列）：更大的表只给系列表。
MAX_SOURCE_ROWS = 60
MAX_SOURCE_COLS = 12


# ——————————————————————————— 模式开关 ———————————————————————————

def figure_mode_problem(paper: Any) -> str | None:
    """`config/paper.json` 的 `figure_mode` 合法？没写 → None（缺省 script）；写了但不是两者之一 → 原因。"""
    if not isinstance(paper, Mapping) or "figure_mode" not in paper:
        return None
    v = paper["figure_mode"]
    if isinstance(v, str) and v in FIGURE_MODES:
        return None
    return (f"config/paper.json.figure_mode={v!r} 不认得：只能是 script（缺省：Codex 写脚本、控制器复现）"
            f"或 image_model（Codex 内置 image_gen 出位图，契约「图像模型模式」节）")


def figure_mode(root: Path | str) -> str:
    """项目的出图模式。`config/paper.json` 读不了 → script（由别的闸报）；`figure_mode` 写错 → `ValueError`。"""
    p = Path(root) / "config" / "paper.json"
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DEFAULT_FIGURE_MODE
    why = figure_mode_problem(doc)
    if why:
        raise ValueError(why)
    return str(doc.get("figure_mode", DEFAULT_FIGURE_MODE)) if isinstance(doc, Mapping) else DEFAULT_FIGURE_MODE


def image_attempt_budget_problem(paper: Any) -> str | None:
    """`config/paper.json` 的 `image_attempt_budget`（W11-b）合法？没写 → None（缺省 4）；不是正整数 → 原因。"""
    if not isinstance(paper, Mapping) or "image_attempt_budget" not in paper:
        return None
    v = paper["image_attempt_budget"]
    if isinstance(v, int) and not isinstance(v, bool) and v >= 1:
        return None
    return (f"config/paper.json.image_attempt_budget={v!r} 不合法：必须是正整数——图像模型模式下每张图最多尝试几次"
            f"（每次 Codex 真起过的画图调用计 1 次，额度失败不计；缺省 {DEFAULT_IMAGE_ATTEMPT_BUDGET}）")


def image_attempt_budget(root: Path | str) -> int:
    """每张图的图像尝试预算（W11-b）。`config/paper.json` 读不了 → 缺省 4（由别的闸报）；写错 → `ValueError`。"""
    p = Path(root) / "config" / "paper.json"
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DEFAULT_IMAGE_ATTEMPT_BUDGET
    why = image_attempt_budget_problem(doc)
    if why:
        raise ValueError(why)
    if isinstance(doc, Mapping) and "image_attempt_budget" in doc:
        return int(doc["image_attempt_budget"])
    return DEFAULT_IMAGE_ATTEMPT_BUDGET


def ship_policy_problem(paper: Any) -> str | None:
    """`config/paper.json` 的 `figure_ship_policy`（W12）合法？没写 → None（缺省 strict）；写了但不是两者之一 → 原因。"""
    if not isinstance(paper, Mapping) or "figure_ship_policy" not in paper:
        return None
    v = paper["figure_ship_policy"]
    if isinstance(v, str) and v in SHIP_POLICIES:
        return None
    return (f"config/paper.json.figure_ship_policy={v!r} 不认得：只能是 strict（缺省：没通过的图不出件）或 ship_with_issues"
            f"（draw_figures --accept-best 把存档尝试里最好的一张带着已知问题装进稿件，S6 另写图问题清单）")


def ship_policy(root: Path | str) -> str:
    """项目的出件策略（W12）。`config/paper.json` 读不了 → strict（由别的闸报）；`figure_ship_policy` 写错 → `ValueError`。"""
    p = Path(root) / "config" / "paper.json"
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DEFAULT_SHIP_POLICY
    why = ship_policy_problem(doc)
    if why:
        raise ValueError(why)
    return str(doc.get("figure_ship_policy", DEFAULT_SHIP_POLICY)) if isinstance(doc, Mapping) else DEFAULT_SHIP_POLICY


# ——————————————————————————— 尺寸 ———————————————————————————

def print_width_in(profile: Mapping[str, Any] | None, width: str | None) -> float:
    """规格 `width` 的刊载宽度（画像 `column_width_in` / `double_column_width_in`；读不到按 TII 3.5 / 7.16）。"""
    key = {"single": "column_width_in", "double": "double_column_width_in"}.get(str(width))
    v = (profile or {}).get(key) if key else None
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
        return float(v)
    return NOMINAL_WIDTH_IN.get(str(width), NOMINAL_WIDTH_IN["single"])


_NUM = r"([0-9]+(?:\.[0-9]+)?)"
_HEIGHT_RES = (
    re.compile(r"高(?:度)?(?:约|大约|为)?\s*" + _NUM + r"(?:\s*[–\-~～至到]\s*" + _NUM + r")?\s*in"),
    re.compile(r"(?:height|high|tall)\D{0,12}?" + _NUM + r"(?:\s*[–\-~]\s*" + _NUM + r")?\s*in", re.I),
)


def height_hint(emphasis: str | None) -> float | None:
    """规格 `emphasis` 里第一处「高约 X–Y in」/「height about X in」→ 中值（英寸）；没写 → None。"""
    text = emphasis or ""
    hits = [m for rx in _HEIGHT_RES for m in [rx.search(text)] if m]
    if not hits:
        return None
    m = min(hits, key=lambda m: m.start())
    lo = float(m.group(1))
    hi = float(m.group(2)) if m.group(2) else lo
    return (lo + hi) / 2.0 if lo > 0 and hi > 0 else None


def aspect(row: Mapping[str, Any], profile: Mapping[str, Any] | None) -> tuple[float, float]:
    """刊载 `(宽, 高)` 英寸：宽 = 栏宽；高 = `emphasis` 的高度提示，没有则单栏 4:3、双栏 3:2（宽 : 高）。"""
    width = str(row.get("width") or "single")
    w = print_width_in(profile, width)
    h = height_hint(row.get("emphasis"))
    if h is None:
        a, b = DEFAULT_ASPECT.get(width, DEFAULT_ASPECT["single"])
        h = w * b / a
    return w, h


def _canvas_line(row: Mapping[str, Any], profile: Mapping[str, Any] | None) -> str:
    w, h = aspect(row, profile)
    width = str(row.get("width") or "single")
    if height_hint(row.get("emphasis")) is None:
        a, b = DEFAULT_ASPECT.get(width, DEFAULT_ASPECT["single"])
        ratio = f"{a}:{b}"
    else:
        ratio = f"{w / h:.2f}:1"
    shape = "landscape" if w > h * 1.05 else ("portrait" if h > w * 1.05 else "square")
    col = "double-column" if width == "double" else "single-column"
    return (f"CANVAS: {shape} image, aspect ratio about {ratio} (width : height); it will be printed {w:g} in wide × about "
            f"{h:.1f} in high ({col}). Generate at the highest resolution available — the long side must be at least "
            f"{MIN_LONG_SIDE_PX} px (1536 px or more preferred). Fill the canvas with the figure; plain white margins only.")


# ——————————————————————————— 小件 ———————————————————————————

def edge_count(row: Mapping[str, Any]) -> int:
    """示意图规格的边数（数据图 → 0）。"""
    sc = row.get("schematic") if row.get("kind") == "schematic" else None
    return len((sc or {}).get("edges") or []) if isinstance(sc, Mapping) else 0


def fmt(v: Any) -> str:
    """表里的值：字符串原样；数值按 12 位有效数字的最短写法（`10.0` → `10`、`2.41666675` 原样）；空值 → `(missing)`。"""
    if v is None:
        return "(missing)"
    if isinstance(v, str):
        return v
    if isinstance(v, bool):
        return str(v)
    if hasattr(v, "item") and not isinstance(v, (int, float)):
        try:
            v = v.item()
        except Exception:  # noqa: BLE001
            return str(v)
    if isinstance(v, (int, float)):
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return "(missing)"
        s = format(f, ".12g")
        return "0" if s in ("-0", "0") else s
    return str(v)


def _cell(v: Any) -> str:
    return fmt(v).replace("|", "\\|").replace("\n", " ")


def _table(header: list[str], rows: list[list[Any]]) -> list[str]:
    out = ["| " + " | ".join(_cell(h) for h in header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(_cell(v) for v in r) + " |" for r in rows]
    return out


def _data_index(row: Mapping[str, Any], column: str) -> int | None:
    col = plot_data.parse_series_column(column).column
    return next((i for i, d in enumerate(row.get("data") or []) if col in (d.get("columns") or [])), None)


def _panel_label(row: Mapping[str, Any], idx: int) -> str | None:
    panels = row.get("panels") or []
    if row.get("kind") != "multi-panel" or len(panels) != len(row.get("data") or []):
        return None
    return str(panels[idx])


def _numeric_range(values) -> tuple[float, float] | None:
    nums = [float(v) for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return (min(nums), max(nums)) if nums else None


_AUX_RE = re.compile(r"data/[A-Za-z0-9_.\-/]+?\.csv")


def _aux_files(row: Mapping[str, Any], evidence_dir: Path) -> list[str]:
    """规格 `emphasis` 里点名、但不在 `data[]` 里的证据表（参考线锚点等），且存在于 `evidence/`。"""
    own = {d.get("file") for d in row.get("data") or []}
    out: list[str] = []
    for rel in _AUX_RE.findall(row.get("emphasis") or ""):
        if rel in own or rel in out or ".." in Path(rel).parts:
            continue
        if (Path(evidence_dir) / rel).is_file():
            out.append(rel)
    return out


def _non_ascii_column(df, column: str) -> bool:
    """该列有非 ASCII 的字符串值（中文取值等）：不进源表——图像模型会把它画进图里。"""
    return any(isinstance(v, str) and any(ord(ch) > 127 and ch not in "†‡*§¶" for ch in v) for v in df[column].tolist())


def _category_order(row: Mapping[str, Any], evidence_dir: Path, idx: int, xcol: str, xs: list[Any],
                    categorical: bool) -> list[Any]:
    """类别轴顺序 = 变换后数据表里 x 列的出现顺序（与脚本模式的柱图原语同口径），只留本数据文件各系列实际有的类别；
    源表读不了就按系列拼接顺序。"""
    seen: list[Any] = []
    for x in xs:
        if x not in seen:
            seen.append(x)
    try:
        df = plot_data.load_transformed(row, evidence_dir, idx)
    except plot_data.PlotDataError:
        return seen
    if xcol not in df.columns:
        return seen
    order: list[Any] = []
    for x in plot_data.canon_x(df[xcol].tolist(), categorical=categorical):
        if x in seen and x not in order:
            order.append(x)
    return order + [x for x in seen if x not in order]


def _raw_lookup(path: Path) -> dict[str, dict[float, str]]:
    """数据文件里数值单元格的**原文写法**，按列、按数值索引：`{"delta": {0.02: "+0.020", 0.34: "+0.34"}}`。期望数据表用它显示数值，
    保留数据记录的有效位数（W12 实跑发现：按浮点输出会把 −0.030 显示成 −0.03，复核者据此判反了标签的末位 0）。
    按列分开（同一数值在不同列可有不同写法，如 day 列的 `2` 与误差列的 `2.0`）；同列同值多种写法取首次出现的；
    读不了 → 空表（退回 `fmt` 的最短写法）。"""
    import csv

    out: dict[str, dict[float, str]] = {}
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.reader(line for line in fh if not line.lstrip().startswith("#"))
            header = next(reader, None) or []
            for rec in reader:
                for col, cell in zip(header, rec):
                    t = cell.strip()
                    try:
                        v = float(t)
                    except ValueError:
                        continue
                    if t and v == v:
                        out.setdefault(col, {}).setdefault(v, t)
    except (OSError, UnicodeDecodeError):
        return {}
    return out


def _disp(raw: Mapping[str, Mapping[float, str]], v: Any, column: str | None) -> Any:
    """数值按数据文件该列的原文显示（有记录时），其余交给 `fmt`。"""
    if isinstance(v, bool) or not isinstance(v, (int, float)) and not hasattr(v, "item"):
        return v
    try:
        f = float(v)
    except (TypeError, ValueError):
        return v
    return (raw.get(column or "") or {}).get(f, v)


def _df_table(df, columns: list[str], raw: Mapping[str, Mapping[float, str]] | None = None) -> list[str]:
    rows = [[_disp(raw or {}, r[c], c) for c in columns] for _, r in df[columns].iterrows()]
    return _table(columns, rows)


# ——————————————————————————— 期望数据表 ———————————————————————————

def expected_data_md(row: Mapping[str, Any], evidence_dir: Path | str) -> str:
    """该图的期望数据表（Markdown）：每个系列的**全部**预期点（与 `check_figure_style` 同一口径算），同一数据文件里 x 相同
    的系列并成一张宽表；x 范围 / 类别顺序、y 范围；变换后的源表（有规格声明但不是系列的列、≤ 60 行时）；`emphasis` 点名的辅助表。
    示意图 / 照片 / 没有数据 → 一句「不适用」。算不出 → 一行 `ERROR:`（不抛异常：复核包与指纹照样可算）。"""
    name, kind = row.get("name"), row.get("kind")
    evidence_dir = Path(evidence_dir)
    lines = [f"# Expected data — {name}", ""]
    data = row.get("data") or []
    if kind in ("schematic", "photo") or not data:
        lines += [f"Not applicable: this figure has no data series (kind: {kind}).", ""]
        return "\n".join(lines)
    try:
        series = plot_data.expected_series(row, evidence_dir)
    except plot_data.PlotDataError as exc:
        lines += [f"ERROR: the expected data cannot be computed from the spec: {exc}", ""]
        return "\n".join(lines)
    t = {k: v for k, v in (row.get("transform") or {}).items() if v}
    steps = "; ".join(f"{k} = {v}" for k, v in t.items()) or "none"
    lines += [f"Kind: {kind}. Transform (filter → aggregate → sort): {steps}. Missing values: dropped per series.",
              "Every row below is one point that must appear in the figure at exactly this value; nothing else is data.", ""]
    specs = {s.get("name"): s for s in row.get("series") or []}
    groups: dict[int, list] = {}
    for e in series:
        idx = _data_index(row, specs[e.series]["column"])
        groups.setdefault(idx if idx is not None else 0, []).append(e)
    for idx in sorted(groups):
        d = data[idx]
        cols = list(d.get("columns") or [])
        xcol = cols[0] if cols else "x"
        unit = d.get("unit") or "n/a"
        members = groups[idx]
        panel = _panel_label(row, idx)
        lines += [f"## Data file {idx + 1}: evidence/{d.get('file')} (unit: {unit})" + (f" — panel {panel}" if panel else ""), ""]
        categorical = kind in plot_data.CATEGORICAL_KINDS
        for e in members:
            s = specs[e.series]
            lines.append(f"- Series \"{e.series}\" — role {s.get('role')}; column `{s.get('column')}`; {e.n_points} points")
        lines.append("")
        raw = _raw_lookup(evidence_dir / str(d.get("file")))
        same_x = all(m.x == members[0].x for m in members)
        if same_x:
            ycols = [plot_data.parse_series_column(specs[m.series]["column"]).column for m in members]
            lines += _table([xcol] + [m.series for m in members],
                            [[_disp(raw, x, xcol)] + [_disp(raw, m.y[i], ycols[j]) for j, m in enumerate(members)]
                             for i, x in enumerate(members[0].x)])
            lines.append("")
        else:
            for m in members:
                lines += [f"### Series \"{m.series}\"", ""]
                ycol = plot_data.parse_series_column(specs[m.series]["column"]).column
                lines += _table([xcol, m.series], [[_disp(raw, x, xcol), _disp(raw, y, ycol)] for x, y in zip(m.x, m.y)])
                lines.append("")
        xs = [x for m in members for x in m.x]
        if categorical or not _numeric_range(xs):
            order = _category_order(row, evidence_dir, idx, xcol, xs, categorical)
            lines.append(f"x = `{xcol}`: {len(order)} categories; the category axis shows them in this order: "
                         + ", ".join(fmt(x) for x in order))
        else:
            lo, hi = _numeric_range(xs)
            lines.append(f"x = `{xcol}` (numeric): from {fmt(lo)} to {fmt(hi)}")
        yr = _numeric_range([y for m in members for y in m.y])
        if yr:
            lines.append(f"y ({unit}): data range {fmt(yr[0])} to {fmt(yr[1])}")
        lines.append("")
        used = {xcol} | {plot_data.parse_series_column(specs[m.series]["column"]).column for m in members}
        extra = [c for c in cols if c not in used]
        if extra:
            try:
                df = plot_data.load_transformed(row, evidence_dir, idx)
            except plot_data.PlotDataError:
                df = None
            if df is not None and len(df) <= MAX_SOURCE_ROWS:
                present = [c for c in cols if c in df.columns]
                show = [c for c in present if not _non_ascii_column(df, c)][:MAX_SOURCE_COLS]
                hidden = [c for c in present if c not in show]
                lines += [f"Source table after the transform (evidence/{d.get('file')}; for tick labels, markers and "
                          "reference values — the series values above are the data to plot):", ""]
                lines += _df_table(df, show, raw)
                if hidden:
                    lines.append(f"(columns with non-English values not shown: {', '.join(hidden)})")
                lines.append("")
    for rel in _aux_files(row, evidence_dir):
        try:
            df = plot_data.load_table(evidence_dir / rel)
        except (plot_data.PlotDataError, ValueError, OSError):
            continue
        if len(df) > MAX_SOURCE_ROWS or len(df.columns) > MAX_SOURCE_COLS:
            lines += [f"Auxiliary table evidence/{rel}: {len(df)} rows × {len(df.columns)} columns (too large to list).", ""]
            continue
        lines += [f"## Auxiliary table: evidence/{rel} (named in the spec guidance; values for reference lines and anchors)", ""]
        lines += _df_table(df, list(df.columns), _raw_lookup(evidence_dir / rel))
        lines.append("")
    return "\n".join(lines)


# ——————————————————————————— 示意图清单 ———————————————————————————

def _glyph_desc(g: Mapping[str, Any]) -> str:
    desc = {k: v for k, v in g.items() if k not in ("id", "kind")}
    return f"- [{g.get('id')}] {g.get('kind')}: {json.dumps(desc, ensure_ascii=False)}"


def schematic_spec_md(row: Mapping[str, Any]) -> str:
    """示意图清单（Markdown；`row` 的占位须已替换）：面板（字母 + 标题逐字）、节点（逐字；[id] 只供对照，不上图）、
    编号边「恰好 N 条」、图元（只作示意，文字逐字）。不是示意图 → 一句「不适用」。"""
    name, kind = row.get("name"), row.get("kind")
    lines = [f"# Schematic spec — {name}", ""]
    sc = row.get("schematic")
    if kind != "schematic" or not isinstance(sc, Mapping):
        lines += [f"Not applicable: this figure is not a schematic (kind: {kind}).", ""]
        return "\n".join(lines)
    panels = sc.get("panels") or []
    nodes = sc.get("nodes") or []
    edges = sc.get("edges") or []
    glyphs = sc.get("glyphs") or []
    lines += [f"## Panels — exactly {len(panels)} (letter + title verbatim)", ""]
    lines += [f"- ({p.get('label')}) \"{p.get('title')}\"" if p.get("title") else f"- ({p.get('label')}) (no title)"
              for p in panels]
    lines += ["", f"## Nodes — exactly {len(nodes)} boxes, text verbatim (the [id] is for this list only and must not "
              "appear in the image)", ""]
    lines += [f"- [{n.get('id')}] \"{n.get('text')}\" — role {n.get('role')}" for n in nodes]
    lines += ["", f"## Arrows — exactly {len(edges)} (and no others); each goes from the first box to the second", ""]
    for i, e in enumerate(edges, 1):
        lab = f", labelled \"{e['label']}\"" if e.get("label") else ""
        lines.append(f"{i}. [{e.get('from')}] -> [{e.get('to')}]{lab}")
    if glyphs:
        lines += ["", f"## Glyphs — {len(glyphs)} (illustrative only, not measured data; their text verbatim)", ""]
        lines += [_glyph_desc(g) for g in glyphs]
    lines.append("")
    return "\n".join(lines)


def _resolved_row(root: Path, row: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """示意图占位按当前方法事实表 / 台账替换后的行（与 `draw_figures` 的工作区规格同一口径）；解析不了的列出来。"""
    if not SS.has_placeholders(row):
        return dict(row), []
    doc, errors = SS.workspace_spec_doc({"figures": [dict(row)]}, SS.load_sources(root))
    if errors:
        return dict(row), [f"{e.token}: {e.message}" for _n, e in errors]
    return doc["figures"][0], []


def review_docs(root: Path | str, row: Mapping[str, Any]) -> dict[str, str]:
    """图像模型图复核包的两份附件 `{expected_data.md, schematic_spec.md}`（按盘上当前规格 / 数据 / 事实表 / 台账现算；
    文本逐字节确定，摘要进复核记录指纹——数据或事实一变，记录就失效）。"""
    from core.paths import project_paths

    root = Path(root)
    resolved, errors = _resolved_row(root, row)
    sch = schematic_spec_md(resolved)
    if errors:
        sch += "\nERROR: placeholders that cannot be resolved now: " + "; ".join(errors) + "\n"
    return {"expected_data.md": expected_data_md(row, project_paths(root)["evidence"]), "schematic_spec.md": sch}


# ——————————————————————————— 提示词 ———————————————————————————

_COLOUR_NAMES = {"#0072B2": "blue", "#999999": "grey", "#56B4E9": "sky blue", "#009E73": "bluish green",
                 "#CC79A7": "reddish purple", "#D55E00": "vermillion", "#000000": "black"}
_LINESTYLES = {"-": "solid line", "--": "dashed line", "-.": "dash-dot line", ":": "dotted line"}
_MARKERS = {"o": "circle", "s": "square", "^": "upward triangle", "v": "downward triangle", "D": "diamond", "*": "star",
            "x": "x-shaped"}
_HATCHES = {None: "solid fill, no hatching", "//": "forward-slash diagonal hatching (//)",
            "\\\\": "back-slash diagonal hatching (\\\\)", "..": "dotted hatching pattern", "xx": "cross-hatching (xx)",
            "oo": "small-circle hatching pattern", "--": "horizontal-line hatching"}

STYLE_COMMON = (
    "STYLE: a finished figure for an IEEE Transactions journal paper on a white background; flat 2-D look; no decoration, "
    "icons, clip art, gradients, shadows, glow, 3-D or photographic effects; no title inside the image, no figure number, "
    "no caption, no watermark or signature. All text in a serif font (Times New Roman), black unless stated, upright, "
    "English only, small and uniform (about 8 pt when printed; never smaller than 7 pt), spelled EXACTLY as given in "
    "this prompt — do not invent, abbreviate, translate or paraphrase any text, and add no text that is not listed here. "
    "Negative numbers use a true minus sign (−). Thin crisp lines; generous white space; nothing may be cut off at the "
    "image border."
)
GUIDANCE_NOTE = (
    "(The guidance below comes from the figure specification. It may be written in Chinese and may mention plotting-"
    "library functions: follow its intent only — never draw Chinese characters, code, function names or any text from "
    "it except text it explicitly quotes as a label.)"
)


def _role_desc(role: str, kind: str) -> str:
    from . import sci_style

    c = sci_style.ROLE_COLORS.get(role, "#000000")
    name = _COLOUR_NAMES.get(c.upper(), c)
    line = f"{_LINESTYLES.get(sci_style.ROLE_LINESTYLES.get(role), 'solid line')} with " \
           f"{_MARKERS.get(sci_style.ROLE_MARKERS.get(role), 'circle')} markers"
    bars = f"bars filled {c} with {_HATCHES.get(sci_style.ROLE_HATCHES.get(role), 'no hatching')} and a thin black edge"
    if kind == "bar":
        what = bars
    elif kind in ("line", "scatter"):
        what = line
    elif kind in ("heatmap", "spectrogram"):
        what = "shown as a heatmap column (colour map below)"
    else:
        what = f"{line} (if drawn as bars: {bars})"
    return f"colour {c} ({name}); {what}"


def _node_desc(role: str) -> str:
    from . import sci_style

    if role == "neutral":
        return "white fill with a thin dark-grey edge (a plain note box, not a member of any coloured group)"
    c = sci_style.ROLE_COLORS.get(role, "#000000")
    return f"light {_COLOUR_NAMES.get(c.upper(), c)} fill ({sci_style.tint(role)}) with a {c} edge"


def _role_legend() -> str:
    from . import sci_style

    return "; ".join("neutral = white with a thin dark-grey edge" if r == "neutral" else
                     f"{r} = light {_COLOUR_NAMES.get(sci_style.ROLE_COLORS[r].upper(), sci_style.ROLE_COLORS[r])} "
                     f"{sci_style.tint(r)} with a {sci_style.ROLE_COLORS[r]} edge" for r in sci_style.ROLES)


def _axes_style(profile: Mapping[str, Any] | None) -> str:
    if (profile or {}).get("axes_frame") == "open":
        return ("AXES STYLE: only the left and bottom axis lines (no top or right frame), tick marks pointing outwards, "
                "light-grey horizontal grid lines behind the data, black 0.75 pt axis lines.")
    return "AXES STYLE: a full thin black rectangular frame, tick marks pointing inwards, no grid lines."


def _data_prompt(row: Mapping[str, Any], profile: Mapping[str, Any] | None, evidence_dir: Path) -> str:
    kind = str(row.get("kind"))
    specs = list(row.get("series") or [])
    kind_desc = {"bar": "bar chart", "line": "line chart", "scatter": "scatter plot", "heatmap": "heatmap",
                 "spectrogram": "spectrogram (time–frequency heatmap)", "multi-panel": "multi-panel chart"}.get(kind, kind)
    L = [f"Draw ONE finished scientific {kind_desc} for an IEEE Transactions journal paper (the final figure printed "
         "in the paper, not a sketch or an illustration).", _canvas_line(row, profile), STYLE_COMMON,
         _axes_style(profile), ""]
    L += ["DATA — plot EVERY point in the tables below exactly at its value: do not smooth, resample, interpolate extra "
          "points, extrapolate, round, reorder, drop or invent data; draw no series that is not listed. For categories, "
          "use exactly the order given in the line \"the category axis shows them in this order\".", ""]
    L += [expected_data_md(row, evidence_dir), ""]
    L.append("SERIES ENCODING (the legend text is the series name, verbatim):")
    for s in specs:
        L.append(f"- \"{s.get('name')}\" — role {s.get('role')}: {_role_desc(str(s.get('role')), kind)}")
    L.append("")
    try:
        exp = plot_data.expected_series(row, evidence_dir)
    except plot_data.PlotDataError:
        exp = []
    ys = [y for e in exp for y in e.y if isinstance(y, (int, float))]
    L.append("AXES:")
    for i, d in enumerate(row.get("data") or []):
        cols = list(d.get("columns") or [])
        where = f" (data file {i + 1}" + (f", panel {_panel_label(row, i)}" if _panel_label(row, i) else "") + ")"
        L.append(f"- x{where}: `{cols[0] if cols else 'x'}` as listed in the table; y: in {d.get('unit') or 'n/a'}.")
    L.append("- Axis label text: use the wording given in the guidance below; otherwise the quantity in plain English "
             "with its unit in parentheses (or \"(dimensionless)\").")
    if kind == "bar":
        L.append("- " + ("Bar chart: the value axis must start at 0 (zero baseline visible)." if ys and min(ys) >= 0
                         else "Bar chart: the value axis must include 0 and show the zero baseline; bars go up or down "
                              "from it."))
    if kind in ("heatmap", "spectrogram"):
        L.append("- Colour map: sequential cividis (or diverging RdBu_r centred at 0 when values change sign); add a "
                 "colour bar labelled with the unit.")
    eb = row.get("error_bars") or {}
    if eb.get("kind") not in (None, "none"):
        L.append(f"- Uncertainty: the spec declares {eb.get('kind')} over {eb.get('unit_of_replication')}; draw it only "
                 "from columns given in the tables and name the kind in the legend.")
    L.append("")
    flags = {o.get("key"): o.get("value") for o in row.get("style_overrides") or []}
    if flags.get("grayscale.direct_labels"):
        L.append("LEGEND: no legend box — label each series directly at the end of its line with its series name, in "
                 "the series colour; labels must not overlap each other, the lines or the border.")
    else:
        L.append("LEGEND: entries = the series names above, verbatim and in this order; no legend frame; place it where "
                 "it covers no data (outside the plotting area if needed). A single-series figure may omit the legend "
                 "only if the series name is the y-axis label.")
    L.append("VALUE LABELS: draw value labels only where the guidance asks for them; each label must equal the table "
             "value, formatted as the guidance says.")
    if row.get("kind") == "multi-panel":
        L.append("PANELS: label the panels (a), (b), … in bold at their top-left corners, in the order of the data files.")
    L += ["", "LAYOUT AND ANNOTATION GUIDANCE " + GUIDANCE_NOTE + ":", str(row.get("emphasis") or "(none)"), ""]
    L += ["WHAT THE READER MUST BE ABLE TO SEE (an instruction, not text to draw): "
          + str(row.get("allowed_conclusion") or ""), ""]
    L += ["CHECK BEFORE FINISHING: every point, bar and value label matches the table; category order as listed; "
          "every word (axis labels, tick labels, legend, annotations) is spelled exactly as given; no extra series, "
          "text or decoration; nothing is cut off at the border."]
    return "\n".join(L)


def _schematic_prompt(row: Mapping[str, Any], profile: Mapping[str, Any] | None) -> str:
    sc = row.get("schematic") or {}
    L = ["Draw ONE finished multi-panel schematic figure for an IEEE Transactions journal paper (the final figure "
         "printed in the paper, not a sketch).", _canvas_line(row, profile), STYLE_COMMON,
         "SCHEMATIC STYLE: rounded rectangles with a light tinted fill and a slightly darker edge of the same hue; thin "
         "black right-angle connector lines with small arrowheads; each panel is a rounded frame with a thin light-grey "
         "edge; bold panel letters (a) (b) (c) at the top-left corner of each panel followed by the panel title in "
         "regular weight; node text about 8 pt, annotations about 7 pt; even spacing, aligned rows and columns.", ""]
    L.append("PANELS (letter + title verbatim):")
    for p in sc.get("panels") or []:
        L.append(f"- ({p.get('label')}) \"{p.get('title')}\"" if p.get("title") else f"- ({p.get('label')}) (no title)")
    nodes = sc.get("nodes") or []
    L += ["", f"NODES — draw exactly these {len(nodes)} boxes, with this text verbatim (one box per line; the id in [] is "
          "for the arrow list only and must NOT appear in the image):"]
    for n in nodes:
        L.append(f"- [{n.get('id')}] \"{n.get('text')}\" — {_node_desc(str(n.get('role')))}")
    edges = sc.get("edges") or []
    L += ["", f"ARROWS — draw exactly these {len(edges)} arrows and NO others; never merge, add, remove or reroute an "
          "arrow; an arrow goes from the first box to the second box (label verbatim if given):"]
    for i, e in enumerate(edges, 1):
        lab = f", labelled \"{e['label']}\"" if e.get("label") else ""
        L.append(f"{i}. [{e.get('from')}] -> [{e.get('to')}]{lab}")
    if sc.get("glyphs"):
        L += ["", "SMALL SCHEMATIC GLYPHS (illustrative only, no real data, keep them small; any text in them verbatim). "
              "In these descriptions only string values such as text, caption, cut_label, ticks and labels are drawn as "
              "text; `role` names a colour (" + _role_legend() + ") and `weight` a relative length — never draw the "
              "words role, weight, id or kind:"]
        L += [_glyph_desc(g) for g in sc.get("glyphs") or []]
    L += ["", "LAYOUT GUIDANCE (follow unless it conflicts with the lists above) " + GUIDANCE_NOTE + ":",
          str(row.get("emphasis") or "(none)"), ""]
    L += ["CHECK BEFORE FINISHING: every box text matches the list letter for letter; the arrow count equals "
          f"{len(edges)} and each arrow connects the stated pair in the stated direction; boxes described as 'plain note "
          "box' are neutral notes, not members of any coloured group; no ids, no extra text; no text is cut off at the "
          "image border."]
    return "\n".join(L)


def prompt_for(row: Mapping[str, Any], profile: Mapping[str, Any] | None, evidence_dir: Path | str) -> str:
    """该图交给 image_gen 的提示词（英文）。`row` 须是占位已替换的工作区规格行（`draw_figures.resolved_spec_doc`）。"""
    if row.get("kind") == "schematic":
        return _schematic_prompt(row, profile) + "\n"
    return _data_prompt(row, profile, Path(evidence_dir)) + "\n"


# ——————————————————————————— 上一次没通过（W11-b） ———————————————————————————

#: 没有未过的自检字段时（控制器拒的），追加段里规则名后的英文说明。
RETRY_RULE_HINTS: dict[str, str] = {
    "targets_not_drawn": "no image was delivered",
    "image_model_png_invalid": "the delivered file was not a valid PNG with a long side of at least 1024 px",
    "image_model_code_found": "the image was made with plotting code instead of image_gen",
    "draw_call_failed": "the call failed before a self-check",
    "evidence_tampered": "read-only inputs were modified",
}


def retry_paragraph(fields: Mapping[str, Any] | None, failed: list[str], note: str | None,
                    rules: list[str] | None = None) -> str:
    """上一次没同步的图，提示词末尾追加的一段（英文框架；Codex 的说明**原文**加引号，不翻译）：

    `PREVIOUS ATTEMPT FAILED ON: text_verbatim=no, values=bad. Self-check note from that attempt (verbatim; …): "<说明>". …`

    `failed` 是未过的自检字段名（`selfcheck_line` = 没有合格的自检行）；一个都没有（调用失败、PNG 不合格、没交）→ 列 `rules`。"""
    fields = fields or {}
    items: list[str] = []
    for k in failed:
        if k == "selfcheck_line":
            items.append("no valid self-check line")
        else:
            v = fields.get(k)
            items.append(f"{k}={v}" if v is not None else f"{k} (missing)")
    if not items:
        items = [f"{r} ({RETRY_RULE_HINTS[r]})" if r in RETRY_RULE_HINTS else str(r) for r in (rules or [])] or ["not synced"]
    text = f"{RETRY_MARK} " + ", ".join(items) + "."
    if note:
        text += (f' Self-check note from that attempt (verbatim; guidance only, do NOT draw this text): "{note}".')
    text += (" Fix exactly these problems this time; everything else in this prompt is unchanged and still applies — "
             "every text verbatim, every data point and every arrow exactly as listed above.")
    return text


def with_retry(prompt: str, paragraph: str) -> str:
    """提示词正文（一字不动，末尾换行规整成一个）+ 空行 + 追加段 + 换行；在「空行 + `RETRY_MARK`」处切开、补回换行即还原正文。"""
    return prompt.rstrip("\n") + "\n\n" + paragraph + "\n"


# ——————————————————————————— PNG ———————————————————————————

def png_size(path: Path | str) -> tuple[int, int]:
    from PIL import Image

    with Image.open(path) as im:
        return int(im.size[0]), int(im.size[1])


def png_problem(path: Path | str) -> str | None:
    """交图 PNG 合格？存在、能解码、格式是 PNG、长边 ≥ 1024 px → None；否则原因。"""
    from PIL import Image

    p = Path(path)
    if not p.is_file():
        return "没有这个文件"
    try:
        with Image.open(p) as im:
            fmt_ = im.format
            w, h = im.size
            im.load()
    except Exception as exc:  # noqa: BLE001 —— 任何解码失败都是「不是合格图像」
        return f"不是能解码的图像（{type(exc).__name__}: {exc}）"
    if fmt_ != "PNG":
        return f"文件是 {fmt_} 格式，不是 PNG（原样复制 image_gen 的 PNG，不要转格式）"
    if max(w, h) < MIN_LONG_SIDE_PX:
        return f"{w}×{h} px，长边 < {MIN_LONG_SIDE_PX} px（用 image_gen 的最高分辨率，不要缩小）"
    return None


def plotting_software(path: Path | str) -> str | None:
    """PNG 文字块里的 `Software` 等字段是绘图程序（matplotlib …）→ 返回该字段原文；否则 None。"""
    from PIL import Image

    try:
        with Image.open(path) as im:
            info = {**{str(k): v for k, v in (im.info or {}).items()}, **{str(k): v for k, v in (getattr(im, "text", None) or {}).items()}}
    except Exception:  # noqa: BLE001
        return None
    for key in ("Software", "software", "Creator", "Producer", "Source", "Comment"):
        v = info.get(key)
        if isinstance(v, bytes):
            v = v.decode("latin-1", "replace")
        if isinstance(v, str) and any(s in v.lower() for s in PLOTTING_SOFTWARE):
            return v.strip()
    return None


def effective_dpi(px_w: int, width_in: float) -> float:
    """按刊载宽度算的有效分辨率（像素宽 / 栏宽英寸），一位小数。"""
    return round(float(px_w) / float(width_in), 1)


# ——————————————————————————— PNG → 单页 PDF（不重采样） ———————————————————————————

def _png_passthrough(data: bytes) -> tuple[int, int, int, bytes] | None:
    """8 位灰度 / RGB、非隔行、无透明的 PNG → `(宽, 高, 通道数, IDAT 拼接)`：PDF 用 `/Predictor 15` 直接用这段压缩数据
    （PNG 的逐行滤波就是 PDF 的 PNG 预测器），像素一个不动。其余 PNG → None（改走解码后无损 Flate）。"""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos, ihdr, idat = 8, None, []
    while pos + 8 <= len(data):
        ln = int.from_bytes(data[pos:pos + 4], "big")
        typ = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            ihdr = body
        elif typ == b"IDAT":
            idat.append(body)
        elif typ in (b"tRNS", b"PLTE"):
            return None
        elif typ == b"IEND":
            break
    if ihdr is None or len(ihdr) < 13 or not idat:
        return None
    w, h = int.from_bytes(ihdr[0:4], "big"), int.from_bytes(ihdr[4:8], "big")
    depth, ctype, interlace = ihdr[8], ihdr[9], ihdr[12]
    if depth != 8 or interlace != 0 or ctype not in (0, 2):
        return None
    return w, h, (1 if ctype == 0 else 3), b"".join(idat)


def _decoded(png: Path) -> tuple[int, int, int, bytes]:
    """解码（透明铺白、调色板 / 16 位转 8 位 RGB 或灰度）→ `(宽, 高, 通道数, zlib 压缩的原始像素)`。"""
    from PIL import Image

    with Image.open(png) as im:
        im.load()
        if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info) or "transparency" in im.info:
            rgba = im.convert("RGBA")
            img = Image.alpha_composite(Image.new("RGBA", rgba.size, (255, 255, 255, 255)), rgba).convert("RGB")
        elif im.mode == "L":
            img = im.copy()
        elif im.mode in ("1", "I;16", "I;16B", "I", "F"):
            img = im.convert("L") if im.mode == "1" else im.convert("I").point(lambda v: v * (1 / 256)).convert("L")
        else:
            img = im.convert("RGB")
    comps = 1 if img.mode == "L" else 3
    return img.size[0], img.size[1], comps, zlib.compress(img.tobytes(), 9)


def _num(x: float) -> str:
    s = f"{x:.4f}".rstrip("0").rstrip(".")
    return s or "0"


def wrap_png_pdf(png: Path | str, pdf: Path | str, width_in: float) -> tuple[float, float]:
    """PNG → 单页 PDF：页宽 = `width_in`（栏宽），页高按像素比例；图像**原样**嵌入（不重采样、不有损压缩），无时间戳，
    同一 PNG 两次输出逐字节相同。返回 `(页宽, 页高)` 英寸。"""
    png, pdf = Path(png), Path(pdf)
    raw = png.read_bytes()
    pt = _png_passthrough(raw)
    if pt is not None:
        px_w, px_h, comps, stream = pt
        parms = f" /DecodeParms << /Predictor 15 /Colors {comps} /BitsPerComponent 8 /Columns {px_w} >>"
    else:
        px_w, px_h, comps, stream = _decoded(png)
        parms = ""
    cs = "/DeviceGray" if comps == 1 else "/DeviceRGB"
    W = round(float(width_in) * 72.0, 4)
    H = round(W * px_h / px_w, 4)
    content = f"q\n{_num(W)} 0 0 {_num(H)} 0 0 cm\n/Im0 Do\nQ\n".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_num(W)} {_num(H)}] "
         f"/Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>").encode("ascii"),
        (f"<< /Type /XObject /Subtype /Image /Width {px_w} /Height {px_h} /ColorSpace {cs} /BitsPerComponent 8 "
         f"/Filter /FlateDecode{parms} /Length {len(stream)} >>\nstream\n").encode("ascii") + stream + b"\nendstream",
        f"<< /Length {len(content)} >>\nstream\n".encode("ascii") + content + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode("ascii") + b"0000000000 65535 f \n"
    out += b"".join(f"{o:010d} 00000 n \n".encode("ascii") for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii")
    pdf.parent.mkdir(parents=True, exist_ok=True)
    tmp = pdf.with_name(pdf.name + ".tmp")
    tmp.write_bytes(bytes(out))
    tmp.replace(pdf)
    return W / 72.0, H / 72.0


# ——————————————————————————— 契约节 ———————————————————————————

def contract_section() -> str:
    """契约「图像模型模式」节原文（任务书附上它；读不到 → 空串）。"""
    from .spec import CONTRACT_PATH

    try:
        text = CONTRACT_PATH.read_text(encoding="utf-8")
    except OSError:
        return ""
    m = re.search(r"^## [一二三四五六七八九十]+、图像模型模式.*?(?=^## |\Z)", text, flags=re.M | re.S)
    return m.group(0).strip() if m else ""
