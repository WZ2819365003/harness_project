#!/usr/bin/env python3
"""版面：TeX 侧的**声明子集**解析 + PDF 侧的浮动体页位（切片 2 §3D / §6D-20 / §7D-10）。

S6 的 `compile_paper`（deps）、`check_assembly`、`check_layout`、`check_limits` 共用。只读。

**一、TeX 侧**（`scan_tex(root)`）

从 `paper/main.tex` 起按 `\\input` / `\\include` **文档顺序**展开（相对 `paper/`，与 tectonic 的
工作目录一致），去注释后（`tex_kit.parse.mask_comments`，等长替换、行号不乱）收集：

- `figure` / `figure*` 环境：起始行、`\\includegraphics`、`\\caption` 个数、`\\label`、包装命令；
  带题注的图按文档顺序编号（`figure` 与 `figure*` 共用计数器，与 LaTeX 一致）；
- 全部 `\\includegraphics[opts]{target}`（含环境外的）；`\\graphicspath`；`\\bibliography`。

插入宽度只认**声明子集**（§6D-20）：

| 写法 | 解析 |
|---|---|
| `width=<n>in|cm|mm|pt` | 绝对宽（`pt` 按 TeX 72.27/in） |
| `width=<f>\\columnwidth` | f × 画像 `column_width_in` |
| `width=<f>\\linewidth` | `figure` 内 = 栏宽，`figure*` 内 = 通栏宽 |
| `width=<f>\\textwidth` | f × 画像 `double_column_width_in`（双栏排版里 `\\textwidth` 是通栏宽） |
| 无可选参数 | 原尺寸（插入宽 = 源宽） |
| 其余（`scale=`、`height=`、`angle=`、`trim=`…；`\\resizebox`/`\\scalebox`/`minipage`/子图包） | **不支持** → `layout_unsupported` |

**二、PDF 侧**（`float_placements(pages, body_size)`）

- 题注作用域：行首 `^Fig\\. \\d+\\.` **且**行首字号比正文小（IEEEtran 题注是 `\\footnotesize`
  8 pt，正文 10 pt）——正文换行后恰好以 `Fig. 1.` 起头的句子不会被当成题注；
- 正文作用域：其余行里的 `Figs?\\. ?\\d+`（PDF 里 `Fig.~\\ref{}` 的 `~` 是普通空格）。
"""
from __future__ import annotations

import json
import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core import paths

__all__ = [
    "UNIT_IN",
    "ALLOWED_GRAPHICS_KEYS",
    "GRAPHIC_EXTS",
    "TexFile",
    "GraphicsUse",
    "FigureEnv",
    "TexScan",
    "WidthSpec",
    "FloatPlacement",
    "load_paper_config",
    "load_profile",
    "load_manifest",
    "manifest_index",
    "scan_tex",
    "resolve_graphic",
    "parse_width",
    "float_placements",
    "CAPTION_LINE_RE",
    "BODY_REF_RE",
    "PLACEHOLDER_RE",
]

#: 长度单位 → 英寸（TeX 的 pt 是 1/72.27 in）。
UNIT_IN: dict[str, float] = {"in": 1.0, "cm": 1 / 2.54, "mm": 1 / 25.4, "pt": 1 / 72.27}
#: 声明子集里允许出现的 `\includegraphics` 键（`keepaspectratio` 只配 width 时无副作用）。
ALLOWED_GRAPHICS_KEYS = frozenset({"width", "keepaspectratio"})
#: graphicx 按这个顺序补扩展名（XeTeX 驱动实际支持的几种）。
GRAPHIC_EXTS: tuple[str, ...] = ("", ".pdf", ".png", ".jpg", ".jpeg", ".eps")

_INPUT_RE = re.compile(r"\\(?P<cmd>input|include)\s*\{(?P<target>[^{}]+)\}")
_GRAPHICS_RE = re.compile(
    r"\\includegraphics\s*(?P<star>\*)?\s*(?:\[(?P<opts>[^\]]*)\])?\s*\{(?P<target>[^{}]+)\}"
)
_BIB_RE = re.compile(r"\\bibliography\s*\{(?P<names>[^{}]+)\}")
_GRAPHICSPATH_RE = re.compile(r"\\graphicspath\s*\{(?P<body>(?:\s*\{[^{}]*\})+)\s*\}")
_FIG_TOKEN_RE = re.compile(r"\\(?P<kind>begin|end)\s*\{(?P<env>figure\*?)\}")
_CAPTION_RE = re.compile(r"\\caption\s*[\[{]")
_LABEL_RE = re.compile(r"\\label\s*\{(?P<name>[^{}]+)\}")
_WRAPPER_RE = re.compile(
    r"\\(?P<cmd>resizebox|scalebox|adjustbox|subfloat|subfigure|subcaptionbox|rotatebox)\b"
    r"|\\begin\s*\{(?P<env>subfigure|subfloat|adjustbox|minipage)\}"
)
_WIDTH_RE = re.compile(
    r"^\s*width\s*=\s*(?P<num>\d*\.?\d+)?\s*"
    r"(?P<unit>in|cm|mm|pt|\\columnwidth|\\linewidth|\\textwidth)\s*$"
)

#: 题注行 / 正文图引用（PDF 文本）。
CAPTION_LINE_RE = re.compile(r"^Fig\.\s*(?P<n>\d+)\.")
BODY_REF_RE = re.compile(r"\bFigs?\.\s*(?P<n>\d+)\b")
#: 占位符（去注释后判；`\?\?` 是未定义引用在源码里的手写占位）。
PLACEHOLDER_RE = re.compile(r"\b(?:TODO|TBD|XXX)\b|\?\?")


# ——————————————————————————— 配置与画像 ———————————————————————————

def _read_json(p: Path, what: str) -> Any:
    if not p.is_file():
        raise FileNotFoundError(f"{what} 不存在：{p}")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{what} 不是合法 JSON：{p}（{exc}）") from exc


def load_paper_config(root: Path) -> dict[str, Any]:
    doc = _read_json(paths.project_paths(root)["config"] / "paper.json", "config/paper.json")
    if not isinstance(doc, dict):
        raise ValueError("config/paper.json 顶层不是对象")
    return doc


def load_profile(root: Path, paper: dict[str, Any] | None = None) -> tuple[dict[str, Any], str]:
    """`config/paper.json` 指向的期刊画像 `(内容, 相对 harness 根的路径)`。缺 → 执行错误。"""
    cfg = paper if paper is not None else load_paper_config(root)
    missing = [k for k in ("journal", "article_type", "stage") if not str(cfg.get(k, "")).strip()]
    if missing:
        raise ValueError(f"config/paper.json 缺 {', '.join(missing)}，找不到期刊画像")
    p = paths.journal_profile(cfg["journal"], cfg["article_type"], cfg["stage"])
    doc = _read_json(p, "期刊画像")
    if not isinstance(doc, dict):
        raise ValueError(f"期刊画像 {p} 顶层不是对象")
    try:
        rel = p.relative_to(paths.HARNESS_ROOT).as_posix()
    except ValueError:
        rel = str(p)
    return doc, rel


def load_manifest(root: Path) -> dict[str, Any] | None:
    """`figures/figure_manifest.json`；不存在 → None；坏 JSON → 执行错误。"""
    p = paths.project_paths(root)["figures"] / "figure_manifest.json"
    if not p.exists():
        return None
    doc = _read_json(p, "figures/figure_manifest.json")
    if not isinstance(doc, dict) or not isinstance(doc.get("figures"), list):
        raise ValueError("figures/figure_manifest.json 缺 figures 数组")
    return doc


def _norm(rel: str) -> str:
    return posixpath.normpath(rel.replace("\\", "/")) if rel else rel


def manifest_index(manifest: dict[str, Any] | None) -> dict[str, tuple[dict[str, Any], dict[str, Any]]]:
    """manifest 产物路径（相对项目根，规范化）→ `(图条目, 产物条目)`。

    约定路径相对项目根（`figures/out/x.pdf`）；若写成相对 `figures/`（`out/x.pdf`）也认。
    """
    out: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    if not manifest:
        return out
    for fig in manifest.get("figures") or []:
        if not isinstance(fig, dict):
            continue
        for o in fig.get("outputs") or []:
            if not isinstance(o, dict) or not o.get("path"):
                continue
            p = _norm(str(o["path"]))
            out.setdefault(p, (fig, o))
            if not p.startswith("figures/"):
                out.setdefault(_norm("figures/" + p), (fig, o))
    return out


# ——————————————————————————— TeX 扫描 ———————————————————————————

@dataclass
class TexFile:
    rel: str            # 相对项目根
    path: Path
    text: str
    masked: str


@dataclass
class GraphicsUse:
    file: str
    line: int
    target: str
    options: str | None
    env: str | None                 # "figure" | "figure*" | None
    wrappers: list[str] = field(default_factory=list)
    resolved: str | None = None     # 相对项目根；None = 找不到
    figure_number: int | None = None

    @property
    def name(self) -> str:
        stem = self.target.rsplit("/", 1)[-1]
        return stem.rsplit(".", 1)[0] if "." in stem else stem


@dataclass
class FigureEnv:
    file: str
    line: int
    env: str
    captions: int = 0
    labels: list[str] = field(default_factory=list)
    wrappers: list[str] = field(default_factory=list)
    graphics: list[GraphicsUse] = field(default_factory=list)
    number: int | None = None

    @property
    def name(self) -> str:
        if self.graphics:
            return self.graphics[0].name
        return self.labels[0] if self.labels else f"{self.file}:{self.line}"


@dataclass
class TexScan:
    files: list[TexFile] = field(default_factory=list)
    figures: list[FigureEnv] = field(default_factory=list)
    graphics: list[GraphicsUse] = field(default_factory=list)
    missing_inputs: list[tuple[str, int, str]] = field(default_factory=list)
    graphic_dirs: list[str] = field(default_factory=list)
    bibliographies: list[tuple[str, int, list[str]]] = field(default_factory=list)

    def file(self, rel: str) -> TexFile | None:
        for f in self.files:
            if f.rel == rel:
                return f
        return None


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _resolve_tex(paper_dir: Path, root: Path, target: str) -> Path | None:
    target = target.strip()
    cands = [target] if target.endswith(".tex") else [target + ".tex", target]
    for c in cands:
        p = (paper_dir / c).resolve()
        if p.is_file() and _inside(p, root):
            return p
    return None


def _inside(p: Path, root: Path) -> bool:
    try:
        p.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def resolve_graphic(target: str, root: Path, graphic_dirs: list[str]) -> str | None:
    """graphicx 的查找顺序：先按原名（相对 `paper/`），再逐个 `\\graphicspath`；每处按 `GRAPHIC_EXTS` 补扩展名。"""
    paper_dir = paths.project_paths(root)["paper"]
    for d in ["", *graphic_dirs]:
        for ext in GRAPHIC_EXTS:
            p = (paper_dir / d / (target.strip() + ext)).resolve()
            if p.is_file() and _inside(p, root):
                return p.relative_to(root.resolve()).as_posix()
    return None


def scan_tex(root: Path, main_rel: str = "paper/main.tex") -> TexScan:
    """从 `main.tex` 按文档顺序展开 `\\input`，收集图环境与 `\\includegraphics`（见模块说明）。"""
    from tex_kit.parse import mask_comments

    root = Path(root)
    paper_dir = paths.project_paths(root)["paper"]
    scan = TexScan()
    main = root / main_rel
    if not main.is_file():
        raise FileNotFoundError(f"{main_rel} 不存在；先跑 build_main_tex.py")

    seen: set[Path] = set()

    def visit(p: Path) -> None:
        rp = p.resolve()
        if rp in seen:
            return
        seen.add(rp)
        text = p.read_text(encoding="utf-8")
        masked, _ = mask_comments(text)
        rel = rp.relative_to(root.resolve()).as_posix()
        scan.files.append(TexFile(rel=rel, path=p, text=text, masked=masked))

        for m in _GRAPHICSPATH_RE.finditer(masked):
            for d in re.findall(r"\{([^{}]*)\}", m["body"]):
                if d not in scan.graphic_dirs:
                    scan.graphic_dirs.append(d)
        for m in _BIB_RE.finditer(masked):
            names = [n.strip() for n in m["names"].split(",") if n.strip()]
            scan.bibliographies.append((rel, _line_of(masked, m.start()), names))

        # 事件：图环境起止、graphics、input —— 按偏移排序后顺序处理，input 就地递归（文档顺序）。
        events: list[tuple[int, str, re.Match[str]]] = []
        events += [(m.start(), "fig", m) for m in _FIG_TOKEN_RE.finditer(masked)]
        events += [(m.start(), "gfx", m) for m in _GRAPHICS_RE.finditer(masked)]
        events += [(m.start(), "input", m) for m in _INPUT_RE.finditer(masked)]
        events.sort(key=lambda e: e[0])

        current: FigureEnv | None = None
        cur_start = 0
        for off, kind, m in events:
            if kind == "fig":
                if m["kind"] == "begin" and current is None:
                    current = FigureEnv(file=rel, line=_line_of(masked, off), env=m["env"])
                    cur_start = m.end()
                elif m["kind"] == "end" and current is not None:
                    body = masked[cur_start:off]
                    current.captions = len(_CAPTION_RE.findall(body))
                    current.labels = [x["name"].strip() for x in _LABEL_RE.finditer(body)]
                    current.wrappers = sorted({(w["cmd"] or w["env"]) for w in _WRAPPER_RE.finditer(body)})
                    for g in current.graphics:
                        g.wrappers = list(current.wrappers)
                    if current.captions:
                        current.number = sum(1 for f in scan.figures if f.number) + 1
                        for g in current.graphics:
                            g.figure_number = current.number
                    scan.figures.append(current)
                    current = None
            elif kind == "gfx":
                g = GraphicsUse(
                    file=rel,
                    line=_line_of(masked, off),
                    target=m["target"].strip(),
                    options=(m["opts"] if m["opts"] is not None else None),
                    env=current.env if current is not None else None,
                )
                if current is None:
                    # 环境外：只看同一行里、命令之前有没有包装命令
                    line_start = masked.rfind("\n", 0, off) + 1
                    g.wrappers = sorted({(w["cmd"] or w["env"]) for w in _WRAPPER_RE.finditer(masked[line_start:off])})
                else:
                    current.graphics.append(g)
                scan.graphics.append(g)
            elif kind == "input":
                child = _resolve_tex(paper_dir, root, m["target"])
                if child is None:
                    scan.missing_inputs.append((rel, _line_of(masked, off), m["target"].strip()))
                else:
                    visit(child)

    visit(main)
    for g in scan.graphics:
        g.resolved = resolve_graphic(g.target, root, scan.graphic_dirs)
    return scan


# ——————————————————————————— 插入宽度（声明子集） ———————————————————————————

@dataclass
class WidthSpec:
    supported: bool
    width_in: float | None      # None 且 supported = 原尺寸
    expr: str | None
    reason: str = ""


def parse_width(g: GraphicsUse, *, column_in: float, double_in: float) -> WidthSpec:
    """按声明子集解析一次 `\\includegraphics` 的插入宽度（见模块说明表）。"""
    if g.wrappers:
        return WidthSpec(False, None, None, f"外面包着 {', '.join(g.wrappers)}（子集外：插入尺寸算不出来）")
    opts = (g.options or "").strip()
    if not opts:
        return WidthSpec(True, None, None, "原尺寸")
    if "{" in opts or "}" in opts:
        return WidthSpec(False, None, opts, "可选参数里有花括号表达式（子集外）")
    width: WidthSpec | None = None
    for part in [p for p in opts.split(",") if p.strip()]:
        key = part.split("=", 1)[0].strip()
        if key not in ALLOWED_GRAPHICS_KEYS:
            return WidthSpec(False, None, opts, f"键 `{key}` 不在声明子集里（只认 width=… 与 keepaspectratio）")
        if key == "width":
            m = _WIDTH_RE.match(part)
            if not m:
                return WidthSpec(False, None, part.strip(), f"`{part.strip()}` 不在声明子集里")
            num = float(m["num"]) if m["num"] else None
            unit = m["unit"]
            if unit in UNIT_IN:
                if num is None:
                    return WidthSpec(False, None, part.strip(), "绝对单位前缺数值")
                width = WidthSpec(True, num * UNIT_IN[unit], part.strip())
            else:
                f = 1.0 if num is None else num
                if unit == "\\columnwidth":
                    base = column_in
                elif unit == "\\linewidth":
                    base = double_in if g.env == "figure*" else column_in
                else:  # \textwidth
                    base = double_in
                width = WidthSpec(True, f * base, part.strip())
    return width or WidthSpec(True, None, opts, "原尺寸")


# ——————————————————————————— PDF 侧：浮动体页位 ———————————————————————————

@dataclass
class FloatPlacement:
    number: int
    caption_page: int | None = None
    ref_pages: list[int] = field(default_factory=list)

    @property
    def first_ref_page(self) -> int | None:
        return min(self.ref_pages) if self.ref_pages else None


def float_placements(pages, body_size: float, *, caption_margin_pt: float = 0.75) -> dict[int, FloatPlacement]:
    """`pages` = `pages.page_lines()` 的结果。返回 `{图号: FloatPlacement}`（题注页取第一次出现）。"""
    out: dict[int, FloatPlacement] = {}
    for lines in pages:
        for ln in lines:
            text = ln.text.strip()
            m = CAPTION_LINE_RE.match(text)
            if m and body_size and ln.size <= body_size - caption_margin_pt:
                n = int(m["n"])
                fp = out.setdefault(n, FloatPlacement(number=n))
                if fp.caption_page is None:
                    fp.caption_page = ln.page
                continue
            for r in BODY_REF_RE.finditer(text):
                n = int(r["n"])
                out.setdefault(n, FloatPlacement(number=n)).ref_pages.append(ln.page)
    return out
