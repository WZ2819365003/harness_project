#!/usr/bin/env python3
"""灰度可分（切片 2 §6C-18；契约 §十）。

- `lightness(color)`：CIE 1976 L*（sRGB 反伽马 → 相对亮度 Y（D65 白点）→ L*）。
- `low_contrast_pairs(series, threshold=15)`：用 **manifest 记录的实际色**两两算 ΔL*，
  ΔL* < 阈值且线型 / 标记 / 纹理都相同（无双编码）的系列对。
- `render_gray_preview(pdf, out_png, dpi=)`：pdftoppm 渲染 → PIL 转单通道灰度（`pdftoppm -gray`
  对 PNG 仍写 RGB，见 `common.run_pdftoppm` 注释）→ 存 `figures/out/_gray/<name>.png` 供目视。
  **只有 `draw_figures`（控制器）调用它**；检查器只读，不写预览。
"""
from __future__ import annotations

import tempfile
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from typing import Any, Iterable, Mapping

from .common import run_pdftoppm

__all__ = [
    "DELTA_L_THRESHOLD",
    "LowContrastPair",
    "hex_to_rgb",
    "lightness",
    "delta_l",
    "double_encoded",
    "low_contrast_pairs",
    "render_gray_preview",
]

#: 设计稿 §5.2「内部经验阈值」（契约 §十）。
DELTA_L_THRESHOLD = 15.0


@dataclass(frozen=True)
class LowContrastPair:
    a: str
    b: str
    delta_l: float


def hex_to_rgb(color: str) -> tuple[float, float, float]:
    """`#RRGGBB` / `#RRGGBBAA` → 0–1 的 sRGB 三元组。其余写法 → `ValueError`。"""
    s = color.strip().lstrip("#")
    if len(s) not in (6, 8) or any(ch not in "0123456789abcdefABCDEF" for ch in s):
        raise ValueError(f"不是十六进制颜色：{color!r}")
    return tuple(int(s[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]


def _linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def lightness(color: str) -> float:
    """CIE L*（0 黑 – 100 白）。"""
    r, g, b = hex_to_rgb(color)
    y = 0.2126 * _linear(r) + 0.7152 * _linear(g) + 0.0722 * _linear(b)
    eps = (6 / 29) ** 3
    f = y ** (1 / 3) if y > eps else y / (3 * (6 / 29) ** 2) + 4 / 29
    return 116 * f - 16


def delta_l(a: str, b: str) -> float:
    return abs(lightness(a) - lightness(b))


def _enc(v: Any) -> str:
    return "" if v in (None, "", "None", "none") else str(v)


def double_encoded(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """两系列是否在线型 / 标记 / 纹理任一上可区分（`null` 与空视为「无」）。"""
    for key in ("linestyle", "marker", "hatch"):
        if _enc(a.get(key)) != _enc(b.get(key)):
            return True
    return False


def low_contrast_pairs(
    series: Iterable[Mapping[str, Any]], *, threshold: float = DELTA_L_THRESHOLD,
) -> list[LowContrastPair]:
    """同图系列两两：ΔL* < 阈值且无双编码的对。非十六进制色（如 `cmap:*`）不参与。"""
    items = [s for s in series if isinstance(s.get("color"), str) and s["color"].startswith("#")]
    out: list[LowContrastPair] = []
    for a, b in combinations(items, 2):
        dl = delta_l(a["color"], b["color"])
        if dl < threshold and not double_encoded(a, b):
            out.append(LowContrastPair(a=a["name"], b=b["name"], delta_l=round(dl, 2)))
    return out


def render_gray_preview(pdf: Path | str, out_png: Path | str, *, dpi: int = 300) -> Path:
    """PDF 首页 → 单通道灰度 PNG（按实际尺寸目视用）。"""
    from PIL import Image

    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="gray_") as tmp:
        made = run_pdftoppm(pdf, Path(tmp) / "page", dpi=dpi, first=1, last=1)
        if not made:
            raise RuntimeError(f"pdftoppm 没有产出：{pdf}")
        with Image.open(made[0]) as im:
            im.convert("L").save(out, format="PNG", dpi=(dpi, dpi))
    return out
