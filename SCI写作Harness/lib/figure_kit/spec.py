#!/usr/bin/env python3
"""图规格与共用小件：schema 校验、规范 JSON 摘要、画像读取、按图型的栅格策略（契约 §七）。

`check_figure_spec` / `check_figure_style` / `draw_figures` / `review_figures` / `save` 共用，
避免同一口径在几处各写一遍。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

__all__ = [
    "SCHEMAS_DIR",
    "KINDS",
    "DATA_KINDS",
    "RasterPolicy",
    "RASTER_POLICY",
    "SpecError",
    "canonical_json",
    "sha256_bytes",
    "sha256_file",
    "sha256_json",
    "schema_errors",
    "read_json",
    "spec_rows",
    "spec_row_sha",
    "load_profile",
    "profile_path",
    "FIGURE_COUNT_MIN_DEFAULT",
    "FIGURE_COUNT_TARGET_DEFAULT",
    "figure_count_policy",
    "CONTRACT_PATH",
    "contract_version",
    "FONT_ALLOWED",
    "MATH_FONT_EXEMPT",
    "font_key",
    "font_allowed",
    "font_is_math",
]

SCHEMAS_DIR: Path = Path(__file__).resolve().parents[2] / "assets" / "schemas"
CONTRACT_PATH: Path = Path(__file__).resolve().parents[2] / "assets" / "contracts" / "图表风格契约.md"

KINDS: tuple[str, ...] = ("line", "bar", "heatmap", "scatter", "multi-panel", "schematic", "photo", "spectrogram")
#: schema 里要求 `data/transform/error_bars` 的图型。
DATA_KINDS: tuple[str, ...] = ("line", "bar", "heatmap", "scatter", "multi-panel", "spectrogram")


@dataclass(frozen=True)
class RasterPolicy:
    raster_allowed: bool
    text_required: bool
    min_dpi: int | None


#: 契约 §七 栅格策略表（§6C-15 / §7C-8）。
RASTER_POLICY: dict[str, RasterPolicy] = {
    "line": RasterPolicy(False, True, None),
    "bar": RasterPolicy(False, True, None),
    "scatter": RasterPolicy(False, True, None),
    "multi-panel": RasterPolicy(False, True, None),
    "schematic": RasterPolicy(False, True, None),
    "heatmap": RasterPolicy(True, True, None),
    "spectrogram": RasterPolicy(True, True, None),
    "photo": RasterPolicy(True, False, 300),
}


class SpecError(RuntimeError):
    """规格 / 画像读不了（缺文件、坏 JSON）。"""


def _norm(obj: Any) -> Any:
    if isinstance(obj, float):
        if math.isnan(obj):
            return None
        return 0.0 if obj == 0 else obj
    if isinstance(obj, Mapping):
        return {str(k): _norm(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_norm(v) for v in obj]
    return obj


def canonical_json(obj: Any) -> str:
    """规范 JSON：键排序、无空白、UTF-8 原文、`-0.0 → 0.0`、NaN → null。摘要一律过它。"""
    return json.dumps(_norm(obj), ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_json(obj: Any) -> str:
    return sha256_bytes(canonical_json(obj).encode("utf-8"))


def read_json(path: Path, *, what: str) -> Any:
    p = Path(path)
    if not p.is_file():
        raise SpecError(f"{what}不存在：{p}")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SpecError(f"{what}不是合法 JSON：{p}（{exc}）") from exc


_REGISTRY = None


def _registry():
    global _REGISTRY
    if _REGISTRY is None:
        from referencing import Registry, Resource
        from referencing.jsonschema import DRAFT202012

        resources = []
        for f in sorted(SCHEMAS_DIR.glob("*.schema.json")):
            contents = json.loads(f.read_text(encoding="utf-8"))
            if "$id" in contents:
                resources.append((contents["$id"], Resource.from_contents(contents, default_specification=DRAFT202012)))
        _REGISTRY = Registry().with_resources(resources)
    return _REGISTRY


def schema_errors(instance: Any, schema_name: str) -> list[tuple[str, str]]:
    """过 `assets/schemas/<schema_name>`，返回 `[(路径, 消息)]`（空 = 过了）。不抛异常。"""
    from jsonschema import Draft202012Validator

    contents = json.loads((SCHEMAS_DIR / schema_name).read_text(encoding="utf-8"))
    validator = Draft202012Validator({"$ref": contents["$id"]}, registry=_registry())
    errs = sorted(validator.iter_errors(instance), key=lambda e: [str(x) for x in e.absolute_path])
    return [("/".join(str(x) for x in e.absolute_path) or "(根)", e.message) for e in errs]


def spec_rows(spec_doc: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """`{name: 规格行}`（保持规格顺序；重名时后者覆盖——重名由 `check_figure_spec` 报）。"""
    out: dict[str, dict[str, Any]] = {}
    for row in spec_doc.get("figures", []) or []:
        if isinstance(row, Mapping) and isinstance(row.get("name"), str):
            out[row["name"]] = dict(row)
    return out


def spec_row_sha(row: Mapping[str, Any]) -> str:
    """规格行摘要：规范 JSON 的 sha256（manifest `spec_sha256`、复核记录绑定都用它）。"""
    return sha256_json(dict(row))


def profile_path(root: Path) -> Path:
    """`config/paper.json` 指向的期刊画像路径（路径经 `core.paths.journal_profile`）。"""
    from core import paths

    paper = read_json(Path(root) / "config" / "paper.json", what="论文配置 config/paper.json ")
    try:
        return paths.journal_profile(paper["journal"], paper["article_type"], paper["stage"])
    except KeyError as exc:
        raise SpecError(f"config/paper.json 缺 {exc.args[0]}：定不了期刊画像") from exc


def load_profile(root: Path) -> tuple[dict[str, Any], Path]:
    """读项目画像 → `(画像 dict, 画像路径)`。"""
    p = profile_path(root)
    return read_json(p, what="期刊画像 "), p


# ——————————————————————————— 图数下限（W8-A） ———————————————————————————

#: 画像没写 `figure_count_min` / `figure_count_target` 时的缺省（用户 2026-09-27：SCI 论文 8–10 张图的下限）。
FIGURE_COUNT_MIN_DEFAULT = 8
FIGURE_COUNT_TARGET_DEFAULT = 10


def _count_value(profile: Mapping[str, Any], key: str) -> int | None:
    if key not in profile:
        return None
    v = profile[key]
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        raise ValueError(f"画像 {key} 必须是非负整数，得到 {v!r}")
    return v


def figure_count_policy(profile: Mapping[str, Any]) -> tuple[int, int]:
    """画像 → `(下限, 目标)`（`check_figure_spec` 的 `figure_count_below_min` / `figure_count_below_target`）。

    两键都缺 → `(8, 10)`；只写一个时，缺的那个取缺省但不越过写了的那个（下限 ≤ 目标）。
    值不是非负整数、或写明的下限 > 目标 → `ValueError`（画像写错是配置错误，闸归一为执行错误 2）。
    """
    lo = _count_value(profile, "figure_count_min")
    hi = _count_value(profile, "figure_count_target")
    if lo is None and hi is None:
        return FIGURE_COUNT_MIN_DEFAULT, FIGURE_COUNT_TARGET_DEFAULT
    if lo is None:
        lo = min(FIGURE_COUNT_MIN_DEFAULT, hi)
    if hi is None:
        hi = max(FIGURE_COUNT_TARGET_DEFAULT, lo)
    if lo > hi:
        raise ValueError(f"画像 figure_count_min（{lo}）大于 figure_count_target（{hi}）")
    return lo, hi


# ——————————————————————————— 契约版本 ———————————————————————————

_VERSION_RE = re.compile(r"^version:\s*([0-9A-Za-z._-]+)\s*$")


def contract_version(path: Path | None = None) -> str:
    """读 `图表风格契约.md` 头部（前 10 行）的 `version: X`。读不到 → `SpecError`。"""
    p = Path(path) if path is not None else CONTRACT_PATH
    try:
        lines = p.read_text(encoding="utf-8").splitlines()[:10]
    except OSError as exc:
        raise SpecError(f"读不到图表风格契约：{p}（{exc}）") from exc
    for line in lines:
        m = _VERSION_RE.match(line.strip())
        if m:
            return m.group(1)
    raise SpecError(f"图表风格契约头部没有 `version: X`：{p}")


# ——————————————————————————— 字体允许集合（契约 §六） ———————————————————————————

#: 字体族 → 允许的正文字体（规范化键前缀：去子集前缀、去空格 / 连字符 / 逗号、小写）。
FONT_ALLOWED: dict[str, tuple[str, ...]] = {
    "serif": ("timesnewroman", "nimbusroman", "nimbusromno9l", "stixtwotext", "texgyretermes"),
    "sans": ("helvetica", "arial", "nimbussans", "texgyreheros"),
}
#: 数学字体豁免（mathtext 的 STIX / Computer Modern / DejaVu Math）。
MATH_FONT_EXEMPT: tuple[str, ...] = ("stix", "cmr", "cmmi", "cmsy", "cmex", "cmb", "cmss", "cmtt", "dejavumath")


def font_key(name: str) -> str:
    base = re.sub(r"^[A-Z]{6}\+", "", (name or "").strip())
    return re.sub(r"[\s,_-]+", "", base).lower()


def font_allowed(name: str, family: str, extra: tuple[str, ...] | list[str] = ()) -> bool:
    """正文允许字体？`extra` = 画像 `figure_font_cjk_fallback` 并入的键（`sci_style.cjk_font_keys`，契约 §六）。"""
    k = font_key(name)
    return any(k.startswith(p) for p in (*FONT_ALLOWED.get(family, ()), *extra) if p)


def font_is_math(name: str, family: str, extra: tuple[str, ...] | list[str] = ()) -> bool:
    """数学豁免字体（且不是正文允许字体）。"""
    k = font_key(name)
    return not font_allowed(name, family, extra) and any(k.startswith(p) for p in MATH_FONT_EXEMPT)
