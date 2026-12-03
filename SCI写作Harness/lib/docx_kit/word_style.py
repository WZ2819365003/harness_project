#!/usr/bin/env python3
"""Word 样式参数文件（W5）：`assets/word_styles/<style_id>.json` —— **Word 版式的全部数值都在这里**，代码只读参数。

「Markdown 正文 + 带 Word 参数的样式文件 + 渲染脚本 = Word」里的中间那一样。键名尽量与家族
`通用模块/写作模块` 的 `doc_config.json` 对齐（`page`、`fonts`、`body`、`headings`、`table`、`image`、`references`、
`footer`；单位同样用 Word 的：长度 twips、字号 half-points），IEEE 双栏另有 `columns`、`geometry`、`title` / `author` /
`abstract` / `index_terms`、`caption{figure, table}`、`equation`、`drop_cap`、`hyphenation`、`header{page_number}`。

| 字段 | 含义 |
|---|---|
| `layout` | `ieee`（pandoc 之后跑 `ieee_layout` 双栏后处理）/ `single`（只用 reference.docx，不后处理） |
| `geometry.source` | `measure_from_pdf`：有编译 PDF 就实测版心（`geometry.measure_pdf`），实测值覆盖下表「几何类字段」；量不出或没给 PDF 就用本文件的数值（`fixed`）。`fixed`：一律用本文件 |
| `geometry.fixed` | 只放别处表达不了的纵向基线（首/末行、页眉、题目、作者、摘要首行，pt）；页面、栏、字号、行距各在各自的节里 |
| 各节的段落属性 | `size`（half-points）、`bold` / `italic` / `small_caps` / `caps`、`line` + `lineRule`、`before` / `after`、`align`（justified / center / left / right）、`firstLine` / `left` / `hanging`、`keep_next` / `keep_lines`、`widow_control`、`hyphenate` |
| `word_styles` | 本节参数落到哪些 Word 样式（styleId → 覆盖项；`name` / `based_on` 用来新建 reference.docx 里没有的样式；值 `null` = 不设） |

**数值表达式**：段落属性可以写 `"1.25*line"`、`"indent"`、`"0.6*abstract_line"`、`"body"`——引用正文行距 `line`、
首行缩进 `indent`、正文字号 `body`、摘要行距 `abstract_line`、题目行距 `title_line`，按**生效**值现算（实测时随实测值变）。
`"auto"` 只用于题目/作者的段前段后，由几何基线反推（`geometry.word_params`）。

**几何类字段**（`measure_from_pdf` 时被实测值覆盖，`GEOMETRY_FIELDS`）：`page.size`、`page.margin`（含由基线反推的上/下边距与
页眉距）、`columns.gap_in`、`body.size/line/firstLine`、`title.size/line/before`、`author.size/line/before/after`、
`abstract.size/line`、`header.page_number.size/line`。
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any, Iterator

from core import paths

from .ooxml import PPR_ORDER, RPR_ORDER, el, put, w

__all__ = [
    "STYLES_DIR",
    "IEEE_STYLE",
    "SINGLE_STYLE",
    "LAYOUTS",
    "PARA_KEYS",
    "GEOMETRY_FIELDS",
    "StyleError",
    "load_style",
    "style_label",
    "profile_style_path",
    "style_for_layout",
    "fixed_geometry",
    "geometry_source",
    "effective_style",
    "style_refs",
    "resolve",
    "word_style_specs",
    "apply_word_styles",
    "sha256_file",
    "text_width_pt",
    "body_font",
    "bib_metrics",
    "fill_auto",
]

STYLES_DIR = paths.HARNESS_ROOT / "assets" / "word_styles"
IEEE_STYLE = STYLES_DIR / "ieee_transactions.json"
SINGLE_STYLE = STYLES_DIR / "single_column.json"
LAYOUTS = ("ieee", "single")

#: 段落样式能写的属性（其余键是给版式后处理 / Lua 过滤器读的，如 `label`、`run_in_suffix`）。
PARA_KEYS = ("size", "bold", "italic", "small_caps", "caps", "line", "lineRule", "before", "after", "align",
             "firstLine", "left", "hanging", "keep_next", "keep_lines", "widow_control", "hyphenate")

#: `measure_from_pdf` 时由实测几何（`geometry.word_params` 的键）覆盖的样式字段：(样式路径, word_params 键)。
GEOMETRY_FIELDS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("page", "size", "w"), "page_w"),
    (("page", "size", "h"), "page_h"),
    (("page", "margin", "left"), "margin_left"),
    (("page", "margin", "right"), "margin_right"),
    (("page", "margin", "top"), "margin_top"),
    (("page", "margin", "bottom"), "margin_bottom"),
    (("page", "margin", "header"), "header"),
    (("page", "margin", "footer"), "footer"),
    (("body", "size"), "body_half_points"),
    (("body", "line"), "line"),
    (("body", "firstLine"), "indent"),
    (("title", "size"), "title_half_points"),
    (("title", "line"), "title_line"),
    (("title", "before"), "title_before"),
    (("author", "size"), "author_half_points"),
    (("author", "line"), "author_line"),
    (("author", "before"), "author_before"),
    (("author", "after"), "author_after"),
    (("abstract", "size"), "abstract_half_points"),
    (("abstract", "line"), "abstract_line"),
    (("header", "page_number", "size"), "header_half_points"),
    (("header", "page_number", "line"), "header_line"),
)

_ALIGN = {"justified": "both", "both": "both", "center": "center", "left": "left", "right": "right"}
_EXPR_RE = re.compile(r"^\s*(?:(?P<k>\d+(?:\.\d+)?)\s*\*\s*)?(?P<ref>[a-z_]+)\s*$")
_GEOM_SOURCES = ("measure_from_pdf", "fixed")
#: 必须解析成数的段落属性。
_NUMERIC = ("size", "line", "before", "after", "firstLine", "left", "hanging")


class StyleError(ValueError):
    """样式文件读不了、缺字段或值不合法。"""


# ——————————————————————————— 读与校验 ———————————————————————————

def sha256_file(p: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _need(doc: dict, *keys: str, what: str) -> Any:
    cur: Any = doc
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            raise StyleError(f"{what}缺字段 {'.'.join(keys)}")
        cur = cur[k]
    return cur


def load_style(path: Path | str) -> dict[str, Any]:
    """读样式文件并做最小校验（缺关键字段、`layout` / `geometry.source` 不认得 → `StyleError`）。"""
    p = Path(path)
    what = f"样式文件 {style_label(p)} "
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except OSError as exc:
        raise StyleError(f"{what}读不了：{exc}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StyleError(f"{what}不是合法 JSON：{exc}") from exc
    if not isinstance(doc, dict):
        raise StyleError(f"{what}顶层不是对象")
    doc["_path"] = str(p)
    layout = _need(doc, "layout", what=what)
    if layout not in LAYOUTS:
        raise StyleError(f"{what}layout={layout!r} 不认得（只能是 {'/'.join(LAYOUTS)}）")
    _need(doc, "style_id", what=what)
    for k in ("w", "h"):
        if not isinstance(_need(doc, "page", "size", k, what=what), int):
            raise StyleError(f"{what}page.size.{k} 必须是整数 twips")
    for k in ("left", "right"):
        if not isinstance(_need(doc, "page", "margin", k, what=what), int):
            raise StyleError(f"{what}page.margin.{k} 必须是整数 twips")
    if not isinstance(_need(doc, "body", "size", what=what), int):
        raise StyleError(f"{what}body.size 必须是整数 half-points")
    src = ((doc.get("geometry") or {}).get("source")) or "fixed"
    if src not in _GEOM_SOURCES:
        raise StyleError(f"{what}geometry.source={src!r} 不认得（只能是 {'/'.join(_GEOM_SOURCES)}）")
    if layout == "ieee":
        _need(doc, "columns", "count", what=what)
        _need(doc, "columns", "gap_in", what=what)
        _need(doc, "body", "line", what=what)
        _need(doc, "body", "firstLine", what=what)
        for k in ("first_baseline_pt", "last_baseline_pt", "header_baseline_pt", "title_first_baseline_pt",
                  "title_last_baseline_pt", "author_baseline_pt", "abstract_first_baseline_pt"):
            _need(doc, "geometry", "fixed", k, what=what)
        for sec in ("title", "author", "abstract"):
            _need(doc, sec, "size", what=what)
        _need(doc, "title", "line", what=what)
        _need(doc, "abstract", "line", what=what)
        _need(doc, "author", "line_factor", what=what)
        _need(doc, "page", "margin", "footer", what=what)
        _need(doc, "header", "page_number", "size", what=what)
        _need(doc, "header", "page_number", "line_factor", what=what)
    for sec, _spec, _over in _sections(doc):
        for k in ("align",):
            v = _spec.get(k)
            if v is not None and v not in _ALIGN:
                raise StyleError(f"{what}{sec}.align={v!r} 不认得")
    return doc


def style_label(p: Path | str) -> str:
    """样式文件的展示路径：harness 里的写 `assets/word_styles/…`，其余写绝对路径。"""
    p = Path(p)
    try:
        return p.resolve().relative_to(paths.HARNESS_ROOT.resolve()).as_posix()
    except ValueError:
        return str(p)


def profile_style_path(root: Path) -> Path | None:
    """项目期刊画像里的 `word_style`（相对 harness 根）；画像读不出或没写 → None。"""
    try:
        paper = json.loads((paths.project_paths(root)["config"] / "paper.json").read_text(encoding="utf-8"))
        prof = paths.journal_profile(paper["journal"], paper["article_type"], paper["stage"])
        doc = json.loads(Path(prof).read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    rel = doc.get("word_style") if isinstance(doc, dict) else None
    if not rel:
        return None
    p = Path(rel)
    return p if p.is_absolute() else paths.HARNESS_ROOT / p


def style_for_layout(root: Path, layout: str) -> tuple[Path, str | None]:
    """`--layout` → 样式文件：`ieee` = 画像的 `word_style`（画像没写 → 缺省 IEEE 样式 + 说明）；`single` = 单栏样式。"""
    if layout == "single":
        return SINGLE_STYLE, None
    p = profile_style_path(root)
    if p is None:
        return IEEE_STYLE, f"期刊画像没有 word_style 字段：用缺省样式 {style_label(IEEE_STYLE)}"
    return p, None


# ——————————————————————————— 几何 ———————————————————————————

def geometry_source(style: dict[str, Any]) -> str:
    return ((style.get("geometry") or {}).get("source")) or "fixed"


def fixed_geometry(style: dict[str, Any]) -> dict[str, Any]:
    """样式文件的「固定版心」，形状同 `geometry.measure_pdf` 的结果（`measured: false`）。

    页面 / 栏 / 字号 / 行距取各自的节，纵向基线取 `geometry.fixed`。单栏样式没有基线：只给横向几何。
    """
    page = style["page"]
    pm = page.get("margin") or {}
    cols = int((style.get("columns") or {}).get("count") or 1)
    gap = float((style.get("columns") or {}).get("gap_in") or 0.0)
    pw, ph = page["size"]["w"] / 1440.0, page["size"]["h"] / 1440.0
    ml, mr = pm["left"] / 1440.0, pm["right"] / 1440.0
    body = style["body"]
    out: dict[str, Any] = {
        "version": 1,
        "measured": False,
        "source": f"{style_label(style.get('_path') or STYLES_DIR / (style['style_id'] + '.json'))}（fixed）",
        "page_width_in": pw,
        "page_height_in": ph,
        "margin_left_in": ml,
        "margin_right_in": mr,
        "column_width_in": (pw - ml - mr - gap * (cols - 1)) / cols,
        "column_gap_in": gap if cols > 1 else None,
        "columns": cols,
        "body_font_pt": body["size"] / 2.0,
    }
    g = (style.get("geometry") or {}).get("fixed") or {}
    if style.get("layout") != "ieee" or not g:
        return out
    pitch = body["line"] / 20.0
    first, last = float(g["first_baseline_pt"]), float(g["last_baseline_pt"])
    title, author, abstract = style["title"], style["author"], style["abstract"]
    hdr = (style.get("header") or {}).get("page_number") or {}
    out.update({
        "text_top_in": g.get("text_top_in"),
        "text_bottom_in": g.get("text_bottom_in"),
        "first_baseline_pt": first,
        "last_baseline_pt": last,
        "lines_per_column": int(round((last - first) / pitch)) + 1,
        "line_pitch_pt": pitch,
        "paragraph_indent_pt": body["firstLine"] / 20.0,
        "header": {"baseline_pt": float(g["header_baseline_pt"]), "font_pt": hdr["size"] / 2.0,
                   "right_in": g.get("header_right_in")},
        "title": {"first_baseline_pt": float(g["title_first_baseline_pt"]),
                  "last_baseline_pt": float(g["title_last_baseline_pt"]),
                  "lines": int(g.get("title_lines") or 1),
                  "font_pt": title["size"] / 2.0,
                  "pitch_pt": title["line"] / 20.0},
        "author": {"baseline_pt": float(g["author_baseline_pt"]), "font_pt": author["size"] / 2.0},
        "abstract": {"first_baseline_pt": float(g["abstract_first_baseline_pt"]), "font_pt": abstract["size"] / 2.0,
                     "pitch_pt": float(abstract["line"]) / 20.0, "first_in_column": True},
    })
    return out


# ——————————————————————————— 生效样式 ———————————————————————————

def _set_path(doc: dict, keys: tuple[str, ...], value: Any) -> None:
    cur = doc
    for k in keys[:-1]:
        if not isinstance(cur.get(k), dict):
            cur[k] = {}
        cur = cur[k]
    cur[keys[-1]] = value


def effective_style(style: dict[str, Any], P: dict[str, Any] | None = None) -> dict[str, Any]:
    """样式文件 + Word 几何参数（`geometry.word_params` 的结果）→ 生效样式（深拷贝）。

    `P` 给了（ieee 版式）：`GEOMETRY_FIELDS` 里的字段一律换成 `P` 的值（实测或固定几何反推的），`columns.gap_in` 同步；
    另记 `_derived`（栏宽、版心宽的 twips 与 EMU、每栏行数）。`P` 为 None：原样（单栏）。
    """
    eff = copy.deepcopy(style)
    if P:
        for keys, pk in GEOMETRY_FIELDS:
            if pk in P and (keys[0] != "header" or (eff.get("header") or {}).get("page_number") is not None):
                _set_path(eff, keys, P[pk])
        cols = eff.setdefault("columns", {})
        cols["gap_in"] = P["col_gap"] / 1440.0
        eff["_derived"] = {k: P[k] for k in ("col_w", "text_w", "col_gap", "col_w_emu", "text_w_emu",
                                             "lines_per_column") if k in P}
    return eff


def style_refs(eff: dict[str, Any]) -> dict[str, float]:
    """表达式能引用的量（按生效值）。"""
    body = eff.get("body") or {}
    out: dict[str, float] = {}
    for name, sec, key in (("line", "body", "line"), ("indent", "body", "firstLine"), ("body", "body", "size"),
                           ("abstract_line", "abstract", "line"), ("title_line", "title", "line")):
        v = (eff.get(sec) or {}).get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[name] = float(v)
    if "line" not in out and isinstance(body.get("line"), (int, float)):
        out["line"] = float(body["line"])
    return out


def resolve(value: Any, refs: dict[str, float], *, what: str = "") -> Any:
    """数值或表达式 → 整数（twips / half-points）；bool、None、`"auto"`、字符串枚举（align、lineRule）原样返回。"""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return int(round(value))
    if isinstance(value, str):
        m = _EXPR_RE.match(value)
        if m and m.group("ref") in refs:
            k = float(m.group("k")) if m.group("k") else 1.0
            return int(round(k * refs[m.group("ref")]))
    return value


def _sections(style: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any], dict[str, Any]]]:
    """样式文件里所有带 `word_styles` 的节：`(节路径, 节参数, word_styles)`（`headings.1` 这样的子节也算）。"""
    for key, sec in style.items():
        if not isinstance(sec, dict) or key.startswith("_"):
            continue
        if isinstance(sec.get("word_styles"), dict):
            yield key, sec, sec["word_styles"]
        for sub, val in sec.items():
            if isinstance(val, dict) and isinstance(val.get("word_styles"), dict):
                yield f"{key}.{sub}", val, val["word_styles"]


def word_style_specs(eff: dict[str, Any]) -> list[dict[str, Any]]:
    """生效样式 → `[{"style_id", "name", "based_on", "section", "spec": {段落属性: 已解析的值}}]`（文件顺序）。"""
    refs = style_refs(eff)
    out: list[dict[str, Any]] = []
    for sec_name, sec, targets in _sections(eff):
        for sid, over in targets.items():
            over = over or {}
            merged = {k: sec[k] for k in PARA_KEYS if k in sec}
            merged.update({k: v for k, v in over.items() if k in PARA_KEYS})
            spec = {k: resolve(v, refs, what=f"{sec_name}.{k}") for k, v in merged.items() if v is not None}
            for k in _NUMERIC:
                if isinstance(spec.get(k), str):
                    raise StyleError(f"{sec_name}.{k}={spec[k]!r}：解析不成数值（表达式只能引用 {sorted(refs)}；"
                                     f"\"auto\" 只用于 ieee 版式的题目/作者，由几何基线反推）")
            out.append({"style_id": sid, "name": over.get("name"), "based_on": over.get("based_on"),
                        "section": sec_name, "spec": spec})
    return out


# ——————————————————————————— 落到 docx 样式表 ———————————————————————————

def _get_style(d, sid: str, name: str | None, based_on: str | None):
    from docx.enum.style import WD_STYLE_TYPE

    for st in d.styles:
        if st.style_id == sid:
            return st
    st = d.styles.add_style(name or sid, WD_STYLE_TYPE.PARAGRAPH)
    st.element.set(w("styleId"), sid)
    base = based_on or "Normal"
    st.base_style = next((s for s in d.styles if s.style_id == base), None)
    return st


def _set_fonts(rpr, fonts: dict[str, str]) -> None:
    """`w:rFonts` 四个槽写成样式文件的字体，去掉主题字体属性（主题属性优先级高于显式字体）。"""
    from docx.oxml.ns import qn

    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = put(rpr, el("w:rFonts"), RPR_ORDER)
    for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        if rfonts.get(qn(attr)) is not None:
            del rfonts.attrib[qn(attr)]
    for attr in ("ascii", "hAnsi", "eastAsia", "cs"):
        if fonts.get(attr):
            rfonts.set(qn(f"w:{attr}"), fonts[attr])


def apply_para_spec(st, spec: dict[str, Any], *, fonts: dict[str, str] | None = None,
                    clear_color: bool = False) -> None:
    """把一个已解析的段落属性表写进 python-docx 样式 `st`（只写给了的属性）。"""
    from docx.shared import Pt

    f = st.font
    if fonts:
        if fonts.get("ascii"):
            f.name = fonts["ascii"]
        _set_fonts(st.element.get_or_add_rPr(), fonts)
    if clear_color and st.element.rPr is not None:
        for old in st.element.rPr.findall(w("color")):
            st.element.rPr.remove(old)
    if spec.get("size") is not None:
        f.size = Pt(spec["size"] / 2)
        rpr = st.element.get_or_add_rPr()
        szcs = rpr.find(w("szCs"))
        if szcs is None:
            szcs = put(rpr, el("w:szCs"), RPR_ORDER)
        szcs.set(w("val"), str(int(spec["size"])))
    for key, attr in (("bold", "bold"), ("italic", "italic"), ("small_caps", "small_caps"), ("caps", "all_caps")):
        if spec.get(key) is not None:
            setattr(f, attr, bool(spec[key]))

    ppr = st.element.get_or_add_pPr()
    if spec.get("widow_control"):
        put(ppr, el("w:widowControl"), PPR_ORDER)
    if any(spec.get(k) is not None for k in ("before", "after", "line")):
        sp = ppr.find(w("spacing"))
        if sp is None:
            sp = put(ppr, el("w:spacing"), PPR_ORDER)
        for k in ("before", "after"):
            if spec.get(k) is not None:
                sp.set(w(k), str(int(spec[k])))
        if spec.get("line") is not None:
            sp.set(w("line"), str(int(spec["line"])))
            sp.set(w("lineRule"), str(spec.get("lineRule") or "exact"))
    if spec.get("align") is not None:
        put(ppr, el("w:jc", {"w:val": _ALIGN[spec["align"]]}), PPR_ORDER)
    if any(spec.get(k) is not None for k in ("firstLine", "left", "hanging")):
        attrs: dict[str, Any] = {"w:left": spec.get("left") or 0, "w:right": 0}
        if spec.get("hanging") is not None:
            attrs["w:hanging"] = spec["hanging"]
        else:
            attrs["w:firstLine"] = spec.get("firstLine") or 0
        put(ppr, el("w:ind", attrs), PPR_ORDER)
    for tag, key in (("keepNext", "keep_next"), ("keepLines", "keep_lines")):
        flag = spec.get(key)
        if flag is None:
            continue
        for old in ppr.findall(w(tag)):
            ppr.remove(old)
        if flag:
            put(ppr, el(f"w:{tag}"), PPR_ORDER)
    if spec.get("hyphenate") is not None:
        for old in ppr.findall(w("suppressAutoHyphens")):
            ppr.remove(old)
        if spec["hyphenate"] is False:
            put(ppr, el("w:suppressAutoHyphens"), PPR_ORDER)


def apply_word_styles(d, eff: dict[str, Any], *, fonts: bool = True, clear_color: bool = False) -> list[str]:
    """把生效样式里每个 `word_styles` 目标写进 docx 的样式表（没有的样式按 `name` / `based_on` 新建）。返回 styleId 列表。"""
    font_map = ((eff.get("fonts") or {}).get("body") or {}) if fonts else {}
    done: list[str] = []
    for item in word_style_specs(eff):
        st = _get_style(d, item["style_id"], item["name"], item["based_on"])
        apply_para_spec(st, item["spec"], fonts=font_map or None, clear_color=clear_color)
        done.append(item["style_id"])
    return done


# ——————————————————————————— 文字宽度与参考文献标签栏 ———————————————————————————

_FONT_CACHE: dict[str, Any] = {}


def _font_file(name: str) -> Path | None:
    """在系统字体目录里找 `name` 的 TrueType 文件（只用来量文字宽度，找不到就估）。"""
    for d in (Path("/System/Library/Fonts/Supplemental"), Path("/Library/Fonts"), Path("/System/Library/Fonts"),
              Path("/usr/share/fonts/truetype/msttcorefonts")):
        for stem in (name, name.replace(" ", "_")):
            p = d / f"{stem}.ttf"
            if p.is_file():
                return p
    return None


def text_width_pt(text: str, size_pt: float, font: str = "Times New Roman") -> float:
    """文字宽度（pt）：有字体文件用 PIL 量，没有按 0.5 em/字估（偏大无害）。"""
    if font not in _FONT_CACHE:
        _FONT_CACHE[font] = False
        try:
            from PIL import ImageFont

            f = _font_file(font)
            if f is not None:
                _FONT_CACHE[font] = ImageFont.truetype(str(f), 1000)
        except Exception:  # noqa: BLE001 —— 量不了就估
            _FONT_CACHE[font] = False
    f = _FONT_CACHE[font]
    if f:
        return f.getlength(text) / 1000 * size_pt
    return len(text) * 0.5 * size_pt


def body_font(eff: dict[str, Any]) -> str:
    return ((eff.get("fonts") or {}).get("body") or {}).get("ascii") or "Times New Roman"


def bib_metrics(eff: dict[str, Any], n_refs: int) -> tuple[int, int]:
    """参考文献标签栏（twips）：`(标签右对齐位置, 正文缩进)` = (最宽标签 `[99]` 的宽, 宽 + `label_sep_pt`)。"""
    ref = eff.get("references") or {}
    size_pt = resolve(ref.get("size"), style_refs(eff)) / 2.0
    widest = "[" + "0" * max(1, len(str(max(n_refs, 1)))) + "]"
    wpt = text_width_pt(widest, size_pt, body_font(eff))
    return int(round(wpt * 20)), int(round((wpt + float(ref.get("label_sep_pt") or 0.0)) * 20))


def fill_auto(eff: dict[str, Any], *, n_refs: int = 9) -> dict[str, Any]:
    """把生效样式里剩下的 `"auto"`（参考文献悬挂缩进）按标签栏宽度填成数（就地改，并返回 eff）。"""
    ref = eff.get("references")
    if isinstance(ref, dict) and ref.get("hanging") == "auto":
        right, indent = bib_metrics(eff, n_refs)
        ref["left"] = indent
        ref["hanging"] = indent
        ref["_label_right"] = right
    return eff
