"""Recreate reference_fig1.png using vector matplotlib primitives only.

Run: uv run --python 3.12 --with matplotlib --with numpy python make_fig1.py
All geometry is in inches, with the origin at the bottom left. Font sizes and
stroke widths are in points. The reference image is never read by this script.
"""

from pathlib import Path
import os
import tempfile

os.environ.setdefault("MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "fig1-mpl-cache"))
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.lines import Line2D
from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch, Rectangle
import numpy as np


W, H = 7.16, 4.78
BASE_FONT = 8
INK = "#26313a"
MUTED = "#778b99"
PALETTE = {
    "teal": ("#eff6f3", "#348e88"),
    "blue": ("#eef3f7", "#43749e"),
    "purple": ("#f3f1f7", "#8777ad"),
    "red": ("#faf1f1", "#c86b73"),
    "orange": ("#fcf7ed", "#d18a32"),
    "gray": ("#f4f6f6", "#718592"),
}

# Rectangles are (left, bottom, width, height), exclusively in inches.
PANELS = {
    "a": (0.055, 1.635, 7.050, 3.090),
    "b": (0.055, 0.060, 4.080, 1.460),
    "c": (4.220, 0.060, 2.885, 1.460),
}
NODES = {
    "city": (0.165, 3.675, 0.530, 0.595),
    "district": (0.165, 2.745, 0.530, 0.595),
    "pv": (0.165, 1.815, 0.530, 0.595),
    "prophet": (2.015, 4.035, 1.745, 0.245),
    "holiday": (2.015, 3.670, 1.745, 0.245),
    "weight45": (4.165, 4.050, 0.535, 0.215),
    "weight55": (4.165, 3.685, 0.535, 0.215),
    "lgbm": (1.970, 3.100, 2.060, 0.245),
    "hgb": (1.970, 2.735, 2.060, 0.245),
    "weighted": (4.430, 2.875, 1.175, 0.345),
    "features": (1.895, 1.8275, 1.310, 0.590),
    "trees": (3.440, 1.870, 1.100, 0.505),
    "calibration": (4.770, 1.870, 0.885, 0.505),
    "build": (0.170, 0.205, 0.660, 0.280),
    "train": (0.950, 0.205, 0.660, 0.280),
    "save": (1.730, 0.205, 0.660, 0.280),
    "load": (2.515, 0.205, 0.660, 0.280),
    "predict": (3.295, 0.205, 0.660, 0.280),
    "restore": (5.195, 0.580, 0.865, 0.480),
    "complete": (6.290, 1.010, 0.660, 0.235),
    "finite": (6.290, 0.635, 0.660, 0.235),
    "nonnegative": (6.290, 0.265, 0.660, 0.235),
}
MATRICES = {
    "city": (0.825, 3.805, 0.825, 0.350),
    "district": (0.825, 2.870, 0.825, 0.350),
    "pv": (0.825, 1.940, 0.825, 0.350),
    "output": (4.385, 0.625, 0.640, 0.405),
}
SPARKLINES = {
    "city": (6.090, 3.785, 0.825, 0.395),
    "district": (6.090, 2.855, 0.825, 0.395),
    "pv": (6.090, 1.925, 0.825, 0.395),
}


def configure_fonts():
    """Prefer the requested Song family, and fail clearly if fonts are absent."""
    available = {f.name for f in font_manager.fontManager.ttflist}
    chinese = next((s for s in ("Songti SC", "STSong", "SimSun") if s in available), None)
    if chinese is None or "Times New Roman" not in available:
        raise RuntimeError("Requires Songti SC / STSong / SimSun and Times New Roman.")
    # Matplotlib's per-glyph fallback keeps Latin/numerals in Times New Roman.
    matplotlib.rcParams.update({
        "font.family": ["Times New Roman", chinese],
        "font.size": BASE_FONT,
        "text.color": INK,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "axes.unicode_minus": False,
        "savefig.facecolor": "white",
    })
    return chinese


def label(ax, x, y, text, *, size=BASE_FONT, ha="center", color=INK, weight="normal"):
    if size < 7:
        raise ValueError("All labels must be at least 7 pt.")
    return ax.text(x, y, text, fontsize=size, ha=ha, va="center", color=color,
                   fontweight=weight, linespacing=1.25, zorder=5)


def panel(ax, bounds, letter, title):
    x, y, w, h = bounds
    ax.add_patch(FancyBboxPatch((x, y), w, h,
                              boxstyle="round,pad=0,rounding_size=0.035",
                              facecolor="white", edgecolor=MUTED, linewidth=0.6, zorder=0))
    label(ax, x + 0.075, y + h - 0.145, letter, size=11.5, ha="left", weight="bold")
    label(ax, x + 0.265, y + h - 0.145, title, size=9, ha="left")


def box(ax, bounds, text, *, tone="blue", fontsize=8.5):
    x, y, w, h = bounds
    fill, stroke = PALETTE[tone]
    patch = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.028",
                          facecolor=fill, edgecolor=stroke, linewidth=0.6, zorder=3)
    ax.add_patch(patch)
    label(ax, x + w / 2, y + h / 2, text, size=fontsize)
    return patch


def arrow(ax, start, end, *, color=INK, linewidth=0.65, head=4.4):
    patch = FancyArrowPatch(start, end, arrowstyle="-|>", mutation_scale=head,
                            linewidth=linewidth, color=color, shrinkA=0, shrinkB=0,
                            joinstyle="miter", capstyle="butt", zorder=2)
    ax.add_patch(patch)
    return patch


def elbow(ax, points, *, color=INK, linewidth=0.65, head=4.4):
    """An explicit orthogonal polyline; only its final segment gets an arrowhead."""
    if len(points) < 2:
        raise ValueError("An elbow needs at least two points.")
    for a, b in zip(points, points[1:]):
        if not (np.isclose(a[0], b[0]) or np.isclose(a[1], b[1])):
            raise ValueError("Elbow segments must be horizontal or vertical.")
    if len(points) > 2:
        xs, ys = zip(*points[:-1])
        ax.add_line(Line2D(xs, ys, linewidth=linewidth, color=color, zorder=2,
                           solid_capstyle="butt", solid_joinstyle="miter"))
    return arrow(ax, points[-2], points[-1], color=color, linewidth=linewidth, head=head)


def matrix_glyph(ax, bounds, *, rows=3, cols=8, edgecolor=MUTED, caption=None):
    """Vector cell glyph with three muted categorical color bands."""
    x, y, w, h = bounds
    colors = (("#edd4c9", "#e0bfb0", "#f4e9e3"),
              ("#aecfc0", "#e7efeb", "#ccdfd7"),
              ("#e4edf3", "#cbdde7", "#aecbd9"))
    for r in range(rows):
        for c in range(cols):
            face = colors[r % 3][(c + r // 2) % 3]
            ax.add_patch(Rectangle((x + c * w / cols, y + (rows - r - 1) * h / rows),
                                   w / cols, h / rows, facecolor=face, edgecolor="white",
                                   linewidth=0.30, zorder=1))
    ax.add_patch(Rectangle((x, y), w, h, fill=False, edgecolor=edgecolor, linewidth=0.45, zorder=2))
    if caption:
        label(ax, x + w / 2, y - 0.100, caption, size=7, color=MUTED)


def sparkline(ax, bounds, values, *, title, last_day, color):
    x, y, w, h = bounds
    ax.add_line(Line2D([x, x, x + w], [y + h, y, y], color=MUTED, linewidth=0.45))
    v = np.asarray(values, dtype=float)
    ax.add_line(Line2D(np.linspace(x, x + w, len(v)), y + h * v,
                      color=color, linewidth=0.95, solid_capstyle="butt"))
    label(ax, x + w / 2, y + h + 0.160, title, size=7.6)
    label(ax, x, y - 0.072, "1", size=7, color=MUTED)
    label(ax, x + w / 2, y - 0.072, "日期", size=7, color=MUTED)
    label(ax, x + w, y - 0.072, str(last_day), size=7, color=MUTED)


def sum_node(ax, center, *, radius=0.077):
    """Draw a circle and plus with strokes, avoiding a font-dependent ⊕ glyph."""
    x, y = center
    ax.add_patch(Circle(center, radius, facecolor="white", edgecolor=INK, linewidth=0.7, zorder=4))
    d = radius * 0.55
    ax.add_line(Line2D([x - d, x + d], [y, y], color=INK, linewidth=0.6, zorder=5))
    ax.add_line(Line2D([x, x], [y - d, y + d], color=INK, linewidth=0.6, zorder=5))


def timeline(ax, train_bounds, predict_bounds, *, cutoff_x, axis_y, bottom_y, top_y):
    matrix_glyph(ax, train_bounds, cols=12)
    matrix_glyph(ax, predict_bounds, cols=9, edgecolor=PALETTE["orange"][1])
    for bounds, title in ((train_bounds, "历史数据（训练）"), (predict_bounds, "目标月份（预测）")):
        x, y, w, h = bounds
        label(ax, x + w / 2, y + h + 0.130, title, size=8)
    ax.add_line(Line2D([cutoff_x, cutoff_x], [bottom_y, top_y], color=MUTED,
                      linewidth=0.6, linestyle=(0, (3, 2)), zorder=1))
    label(ax, cutoff_x, top_y + 0.105, "截止日", size=7.6)
    arrow(ax, (train_bounds[0] - 0.060, axis_y),
          (predict_bounds[0] + predict_bounds[2] + 0.070, axis_y), color="#637987")


def left(name):
    x, y, w, h = NODES[name]
    return (x, y + h / 2)


def right(name):
    x, y, w, h = NODES[name]
    return (x + w, y + h / 2)


def make_figure():
    chinese = configure_fonts()
    fig = plt.figure(figsize=(W, H), facecolor="white")
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(0, H)
    ax.set_axis_off()

    panel(ax, PANELS["a"], "a", "三类预测任务")
    panel(ax, PANELS["b"], "b", "训练与推理")
    panel(ax, PANELS["c"], "c", "输出对齐与检查")

    for name, text, tone in (("city", "地市", "teal"), ("district", "台区", "red"), ("pv", "光伏", "blue")):
        box(ax, NODES[name], text, tone=tone, fontsize=11)
        matrix_glyph(ax, MATRICES[name], edgecolor=PALETTE[tone][1], caption="输入示意")
    for y, text in ((4.330, "日用电量 / 日历 / 日天气"),
                    (3.400, "日用电量 / 滞后统计 / 日天气"),
                    (2.500, "四网格小时气象 / 日历 / 发电量")):
        label(ax, 0.845, y, text, size=7.4, ha="left")

    box(ax, NODES["prophet"], "双Prophet", tone="purple")
    box(ax, NODES["holiday"], "节假日LightGBM")
    box(ax, NODES["weight45"], "0.45", tone="gray")
    box(ax, NODES["weight55"], "0.55", tone="gray")
    arrow(ax, (1.675, 3.985), (1.855, 3.985))
    for name in ("prophet", "holiday"):
        elbow(ax, [(1.855, 3.985), (1.915, 3.985), (1.915, left(name)[1]), left(name)])
    arrow(ax, right("prophet"), left("weight45"))
    arrow(ax, right("holiday"), left("weight55"))
    # The two weighted routes merge under the drawn sum circle.
    for name in ("weight45", "weight55"):
        p = right(name)
        ax.add_line(Line2D([p[0], 5.265, 5.265], [p[1], p[1], 3.970],
                          color=INK, linewidth=0.65, zorder=2))
    sum_node(ax, (5.265, 3.970))
    arrow(ax, (5.342, 3.970), (6.060, 3.970))

    box(ax, NODES["lgbm"], "LightGBM强弱正则与损失分支", tone="purple", fontsize=8.2)
    box(ax, NODES["hgb"], "HGB双尺度回归")
    box(ax, NODES["weighted"], "分日期加权与拼接", tone="orange", fontsize=8.5)
    arrow(ax, (1.675, 3.0475), (1.855, 3.0475))
    for name in ("lgbm", "hgb"):
        elbow(ax, [(1.855, 3.0475), (1.895, 3.0475), (1.895, left(name)[1]), left(name)])
        p = right(name)
        ax.add_line(Line2D([p[0], 4.265, 4.265], [p[1], p[1], 3.0475], color=INK, linewidth=0.65))
    arrow(ax, (4.265, 3.0475), left("weighted"))
    arrow(ax, right("weighted"), (6.060, 3.0475))

    box(ax, NODES["features"], "43项基础\n139项季节交互\n182项日内过程", tone="purple", fontsize=8.5)
    box(ax, NODES["trees"], "逐用户双尺度\nExtraTrees", fontsize=9)
    box(ax, NODES["calibration"], "校准与\n日期选择", tone="orange", fontsize=9)
    arrow(ax, (1.675, 2.1225), (1.850, 2.1225))
    arrow(ax, right("features"), left("trees"))
    arrow(ax, right("trees"), left("calibration"))
    arrow(ax, right("calibration"), (6.060, 2.1225))

    # Schematic curves reproduce the reference's differing rhythms; no data claims.
    t = np.linspace(0, 1, 100)
    city = 0.55 + 0.10 * np.sin(8 * np.pi * t) + 0.075 * np.sin(2.5 * np.pi * t)
    district = 0.53 - 0.12 * np.sin(8.5 * np.pi * t - 0.6) - 0.10 * np.exp(-((t - 0.08) / 0.08) ** 2)
    pv = np.array([.62, .81, .55, .36, .52, .50, .38, .58, .69, .43, .39,
                   .68, .65, .48, .70, .88, .68, .58, .80, .65, .40, .55,
                   .66, .44, .43, .44, .75, .71, .55, .76, .88, .61])
    sparkline(ax, SPARKLINES["city"], city, title="2026年2月   10 × 28", last_day=28, color="#348e88")
    sparkline(ax, SPARKLINES["district"], district, title="2026年5月   200 × 31", last_day=31, color="#b56a72")
    sparkline(ax, SPARKLINES["pv"], pv, title="2025年10月   100 × 31", last_day=31, color="#43749e")

    timeline(ax, (0.245, 0.785, 2.125, 0.250), (2.540, 0.785, 1.380, 0.250),
             cutoff_x=2.455, axis_y=0.715, bottom_y=0.195, top_y=1.160)
    for name, text, tone in (("build", "特征构造", "teal"), ("train", "分支训练", "blue"),
                             ("save", "保存模型", "red"), ("load", "加载模型", "teal"),
                             ("predict", "分支预测", "blue")):
        box(ax, NODES[name], text, tone=tone, fontsize=8)
    for source, target in zip(("build", "train", "save", "load"), ("train", "save", "load", "predict")):
        arrow(ax, right(source), left(target))

    matrix_glyph(ax, MATRICES["output"], cols=5, edgecolor=PALETTE["blue"][1])
    label(ax, 4.705, 0.535, "对象 × 日期", size=7.5)
    box(ax, NODES["restore"], "恢复电量\n融合与拼接", tone="purple", fontsize=8.5)
    arrow(ax, (5.025, 0.810), (5.195, 0.810))
    for name, text, tone in (("complete", "完整性", "teal"), ("finite", "有限值", "blue"),
                             ("nonnegative", "非负", "orange")):
        box(ax, NODES[name], text, tone=tone, fontsize=8)
        elbow(ax, [(6.060, 0.810), (6.175, 0.810), (6.175, left(name)[1]), left(name)])

    # Keep the exact physical page dimensions: deliberately avoid bbox_inches='tight'.
    out = Path(__file__).resolve().parent / "out"
    out.mkdir(exist_ok=True)
    fig.savefig(out / "fig1.pdf", metadata={"Title": "三类预测任务总体框架", "Creator": "matplotlib"})
    fig.savefig(out / "fig1.png", dpi=600)
    plt.close(fig)
    print(f"Fonts: Times New Roman + {chinese}")
    print(f"Saved {out / 'fig1.pdf'} and {out / 'fig1.png'} ({W} × {H} in, 600 dpi)")


if __name__ == "__main__":
    make_figure()
