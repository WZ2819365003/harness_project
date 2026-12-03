#!/usr/bin/env python3
"""2D 夹具的图脚本（SYNTHETIC）：画一张 3.5 in × 2.2 in 的小折线图到 figures/out/fig_demo.pdf。

不依赖 2C 的 figure_kit（并行开发期）：只用 matplotlib 本体，字号 8 pt、pdf.fonttype 42、
元数据去时间戳，产物逐字节可复现。manifest（figures/figure_manifest.json）按实测值手写。

    SOURCE_DATE_EPOCH=0 uv run --python 3.12 --with-requirements requirements.txt \
        python lib/tests/fixtures/tex/figures/src/make_figures.py
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "out" / "fig_demo.pdf"

plt.rcParams.update({"font.size": 8, "pdf.fonttype": 42, "axes.linewidth": 0.75})
fig, ax = plt.subplots(figsize=(3.5, 2.2))
hours = list(range(24))
load = [60 + 25 * ((h - 4) % 24 < 14) + 3 * (h % 5) for h in hours]
ax.plot(hours, load, color="#0072B2", linewidth=1.0, label="Synthetic load")
ax.set_xlabel("Hour")
ax.set_ylabel("Load (MW)")
ax.legend(frameon=False)
fig.tight_layout()
OUT.parent.mkdir(parents=True, exist_ok=True)
fig.savefig(OUT, format="pdf", metadata={"CreationDate": None, "Creator": None, "Producer": None})
plt.close(fig)
print(OUT)
