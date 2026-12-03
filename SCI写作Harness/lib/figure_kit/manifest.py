#!/usr/bin/env python3
"""图产物清单条目的**冻结**数据形状（切片 2 §6A-8；2C 只实现 `save()`，不改字段）。

字段与 `assets/schemas/figure_manifest.schema.json` 的 `figures.items` **逐字段对齐**（名字、
必填、可空都一样；`test_2a_api_freeze.py` 钉住这一点）。`ManifestEntry.to_json()` 的输出过 schema；
`from_json()` 是它的逆。数值（宽高、线宽、字号）用 float，sha256 用 64 位小写十六进制。

| 块 | 含义（§6C-16 / §7C） |
|---|---|
| `outputs[]` | 实测产物：pdf + png600（路径相对项目根、sha、实测宽高英寸） |
| `series[]` | 每个系列的**实际**编码：color / linestyle / marker / hatch（无则 null） |
| `plot_data[]` | 控制器按规格 DSL 算的预期 `(x, y)` 与 `save()` 从 artist 提取的实际 `(x, y)` 的摘要 |
| `artists[]` | `Line2D / Rectangle / Text / …` 的实际 color / linewidth / fontsize / hatch / marker / linestyle |
| `layers` | 栅格是否允许（按 kind）、栅格对象数、文字对象数 |
| `schematic`（可选，W7） | 示意图：每个文字的 `{gid, text, color, size_pt, bbox_in}` 与占位替换映射 `resolved`（契约 1.1 C-11） |
| `layout`（可选，W9-1） | 版式 lint 结果 `{rules, findings[], allowed[]}`（`figure_kit.lint`；`save()` 写，检查器只读不重跑） |
| `accepted_with_issues` / `accepted_attempt` / `accepted_score`（可选，W12） | `draw_figures --accept-best`（`figure_ship_policy: ship_with_issues`）把存档尝试里挑中的一张**带着已知问题**装进稿件：恒为 `true` / 存档尝试序号 k / 自动评分；只在图像模型条目上出现 |
| `render` / `image_model`（可选，W11） | 图像模型出图（`figure_mode: image_model`）：`render: "image_model"` 与 `image_model{png_sha256, pdf_sha256, prompt_sha256, prompt_path, codex_call_id, codex_session_id, png_px, print_width_in, effective_dpi, reproducible: false, selfcheck}`；`plot_data[]` 只有预期（`actual_sha256: null`、`x` / `y` 空） |
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, fields
from typing import Any, Literal

__all__ = [
    "DataFile",
    "ScriptRef",
    "OutputFile",
    "SeriesEncoding",
    "PlotData",
    "ArtistRecord",
    "Layers",
    "ManifestEntry",
    "Manifest",
    "MANIFEST_ENTRY_FIELDS",
    "MANIFEST_OPTIONAL_FIELDS",
    "ACCEPT_FIELDS",
    "ARTIST_TYPES",
    "MISSING_POLICIES",
]

ARTIST_TYPES: tuple[str, ...] = ("Line2D", "Rectangle", "Text", "PathCollection", "AxesImage", "PolyCollection")
MISSING_POLICIES: tuple[str | None, ...] = ("drop", "zero", "error", None)

OutputFormat = Literal["pdf", "png"]


@dataclass(frozen=True)
class DataFile:
    path: str
    sha256: str

    def to_json(self) -> dict[str, Any]:
        return {"path": self.path, "sha256": self.sha256}


@dataclass(frozen=True)
class ScriptRef:
    path: str
    sha256: str

    def to_json(self) -> dict[str, Any]:
        return {"path": self.path, "sha256": self.sha256}


@dataclass(frozen=True)
class OutputFile:
    path: str
    sha256: str
    width_in: float
    height_in: float
    format: OutputFormat
    dpi: int | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "path": self.path, "sha256": self.sha256,
            "width_in": self.width_in, "height_in": self.height_in,
            "format": self.format, "dpi": self.dpi,
        }


@dataclass(frozen=True)
class SeriesEncoding:
    name: str
    role: str
    color: str
    linestyle: str | None
    marker: str | None
    hatch: str | None

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name, "role": self.role, "color": self.color,
            "linestyle": self.linestyle, "marker": self.marker, "hatch": self.hatch,
        }


@dataclass(frozen=True)
class PlotData:
    series: str
    n_points: int
    sorted_by: str | None
    missing_policy: str | None
    x: tuple[float | str, ...]
    y: tuple[float | None, ...]
    unit: str | None
    expected_sha256: str
    #: 实际绘图数据的摘要；图像模型条目（W11，位图，没有图元可提取）为 None。
    actual_sha256: str | None

    def to_json(self) -> dict[str, Any]:
        return {
            "series": self.series, "n_points": self.n_points, "sorted_by": self.sorted_by,
            "missing_policy": self.missing_policy, "x": list(self.x), "y": list(self.y),
            "unit": self.unit, "expected_sha256": self.expected_sha256,
            "actual_sha256": self.actual_sha256,
        }


@dataclass(frozen=True)
class ArtistRecord:
    type: str
    series: str | None
    color: str | None
    linewidth: float | None
    fontsize: float | None
    hatch: str | None
    marker: str | None
    linestyle: str | None

    def to_json(self) -> dict[str, Any]:
        return {
            "type": self.type, "series": self.series, "color": self.color,
            "linewidth": self.linewidth, "fontsize": self.fontsize, "hatch": self.hatch,
            "marker": self.marker, "linestyle": self.linestyle,
        }


@dataclass(frozen=True)
class Layers:
    raster_allowed: bool
    raster_objects: int
    text_objects: int

    def to_json(self) -> dict[str, Any]:
        return {
            "raster_allowed": self.raster_allowed,
            "raster_objects": self.raster_objects,
            "text_objects": self.text_objects,
        }


@dataclass(frozen=True)
class ManifestEntry:
    """`figure_manifest.json` 的一图一条（schema `figures.items`：15 个必填字段 + 2 个可选的占位图字段）。

    `placeholder` / `placeholder_prompt`（计划 §13，2F）：Codex 无额度时 `draw_figures --placeholder` 生成的
    同尺寸占位图。`to_json()` 只在 `placeholder=True` 时写这两个键——普通条目的 JSON 与条目摘要
    （`figure_kit.review.entry_sha`）与加字段之前逐字节一致。

    `schematic`（W7，契约 1.1 C-11）：只有 `kind: schematic` 的条目有，`{texts: [{gid, text, color, size_pt,
    bbox_in}], resolved: {占位: 值}}`；`None` 时不写键（数据图条目的 JSON 与摘要不变）。

    `layout`（W9-1）：`save()` 跑 `figure_kit.lint` 的结果 `{rules: [跑过的规则], findings: [未放行],
    allowed: [按规格 layout_allow 放行，带 reason]}`，每项 `{rule, artists, texts, message}`；`None`（占位图、
    W9 之前的条目）时不写键——`check_figure_style` 对非占位条目缺它判 `layout_lint_failed`。

    `render` / `image_model`（W11，契约「图像模型模式」节）：`draw_figures` 在 `figure_mode: image_model` 下写
    `render="image_model"` 与 `image_model{…}`（产物 / 提示词摘要、Codex 调用、有效分辨率、`reproducible: false`）；
    `None` 时不写键——脚本模式条目的 JSON 与摘要（`figure_kit.review.entry_sha`）与加字段之前逐字节一致。
    schema 要求两键同在（有 `render: image_model` 必有 `image_model` 块，反之亦然）。

    `accepted_with_issues` / `accepted_attempt` / `accepted_score`（W12）：`draw_figures --accept-best` 在
    `figure_ship_policy: ship_with_issues` 下把存档尝试装进稿件时写（三键同在，只在 `render: image_model` 条目上）；
    `False` 时不写键——其余条目的 JSON 与摘要不变。
    """

    name: str
    kind: str
    spec_sha256: str
    data_files: tuple[DataFile, ...]
    script: ScriptRef
    style_version: str
    font_family: str
    base_font_pt: float
    outputs: tuple[OutputFile, ...]
    series: tuple[SeriesEncoding, ...]
    overrides_applied: tuple[dict[str, Any], ...]
    created_at: str
    plot_data: tuple[PlotData, ...]
    artists: tuple[ArtistRecord, ...]
    layers: Layers
    placeholder: bool = False
    placeholder_prompt: str | None = None
    schematic: dict[str, Any] | None = None
    layout: dict[str, Any] | None = None
    render: str | None = None
    image_model: dict[str, Any] | None = None
    accepted_with_issues: bool = False
    accepted_attempt: int | None = None
    accepted_score: float | None = None

    def to_json(self) -> dict[str, Any]:
        doc = {
            "name": self.name,
            "kind": self.kind,
            "spec_sha256": self.spec_sha256,
            "data_files": [d.to_json() for d in self.data_files],
            "script": self.script.to_json(),
            "style_version": self.style_version,
            "font_family": self.font_family,
            "base_font_pt": self.base_font_pt,
            "outputs": [o.to_json() for o in self.outputs],
            "series": [s.to_json() for s in self.series],
            "overrides_applied": [dict(o) for o in self.overrides_applied],
            "created_at": self.created_at,
            "plot_data": [p.to_json() for p in self.plot_data],
            "artists": [a.to_json() for a in self.artists],
            "layers": self.layers.to_json(),
        }
        if self.placeholder:
            doc["placeholder"] = True
            doc["placeholder_prompt"] = self.placeholder_prompt
        if self.schematic is not None:
            doc["schematic"] = {
                "texts": [dict(t) for t in self.schematic.get("texts", [])],
                "resolved": dict(self.schematic.get("resolved", {})),
            }
        if self.layout is not None:
            doc["layout"] = _layout_json(self.layout)
        if self.render is not None:
            doc["render"] = self.render
        if self.image_model is not None:
            doc["image_model"] = json.loads(json.dumps(self.image_model))
        if self.accepted_with_issues:
            doc["accepted_with_issues"] = True
            doc["accepted_attempt"] = self.accepted_attempt
            doc["accepted_score"] = self.accepted_score
        return doc

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> "ManifestEntry":
        return cls(
            name=d["name"],
            kind=d["kind"],
            spec_sha256=d["spec_sha256"],
            data_files=tuple(DataFile(**x) for x in d["data_files"]),
            script=ScriptRef(**d["script"]),
            style_version=d["style_version"],
            font_family=d["font_family"],
            base_font_pt=d["base_font_pt"],
            outputs=tuple(OutputFile(**x) for x in d["outputs"]),
            series=tuple(SeriesEncoding(**x) for x in d["series"]),
            overrides_applied=tuple(dict(x) for x in d["overrides_applied"]),
            created_at=d["created_at"],
            plot_data=tuple(
                PlotData(**{**x, "x": tuple(x["x"]), "y": tuple(x["y"])}) for x in d["plot_data"]
            ),
            artists=tuple(ArtistRecord(**x) for x in d["artists"]),
            layers=Layers(**d["layers"]),
            placeholder=bool(d.get("placeholder", False)),
            placeholder_prompt=d.get("placeholder_prompt"),
            schematic=(None if d.get("schematic") is None else {
                "texts": [dict(t) for t in d["schematic"].get("texts", [])],
                "resolved": dict(d["schematic"].get("resolved", {})),
            }),
            layout=None if d.get("layout") is None else _layout_json(d["layout"]),
            render=d.get("render"),
            image_model=None if d.get("image_model") is None else json.loads(json.dumps(d["image_model"])),
            accepted_with_issues=bool(d.get("accepted_with_issues", False)),
            accepted_attempt=d.get("accepted_attempt"),
            accepted_score=d.get("accepted_score"),
        )


def _layout_json(lay: dict[str, Any]) -> dict[str, Any]:
    """`layout` 块的规范形（深拷贝；键顺序固定）。"""
    def item(f: dict[str, Any]) -> dict[str, Any]:
        out = {"rule": f["rule"], "artists": list(f.get("artists", [])), "texts": list(f.get("texts", [])),
               "message": f["message"]}
        if "reason" in f:
            out["reason"] = f["reason"]
        return out

    return {
        "rules": list(lay.get("rules", [])),
        "findings": [item(f) for f in lay.get("findings", [])],
        "allowed": [item(f) for f in lay.get("allowed", [])],
    }


#: 条目字段名（顺序即 dataclass 声明顺序）；应 == schema `figures.items.properties` 的键集合。
MANIFEST_ENTRY_FIELDS: tuple[str, ...] = tuple(f.name for f in fields(ManifestEntry))
#: 可选字段（schema 里不在 `required`）：占位图模式（计划 §13）、示意图文字记录（W7）、版式 lint 结果（W9-1）、
#: 图像模型出图（W11）、带已知问题出件（W12）。
MANIFEST_OPTIONAL_FIELDS: tuple[str, ...] = ("placeholder", "placeholder_prompt", "schematic", "layout", "render",
                                             "image_model", "accepted_with_issues", "accepted_attempt", "accepted_score")
#: W12：只记「这张图是带着已知问题接受的」的键——不进复核记录的条目摘要（`figure_kit.review.entry_sha`）：
#: 接受同一张图不该让它的复核记录失效（图变了由 PNG / PDF sha 管）。
ACCEPT_FIELDS: tuple[str, ...] = ("accepted_with_issues", "accepted_attempt", "accepted_score")


@dataclass(frozen=True)
class Manifest:
    """整份 `figures/figure_manifest.json`。"""

    version: int
    style_version: str
    figures: tuple[ManifestEntry, ...]
    environment: dict[str, Any] | None = field(default=None)

    def to_json(self) -> dict[str, Any]:
        doc: dict[str, Any] = {
            "version": self.version,
            "style_version": self.style_version,
            "figures": [f.to_json() for f in self.figures],
        }
        if self.environment is not None:
            doc["environment"] = dict(self.environment)
        return doc

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> "Manifest":
        return cls(
            version=d["version"],
            style_version=d["style_version"],
            figures=tuple(ManifestEntry.from_json(x) for x in d["figures"]),
            environment=d.get("environment"),
        )
