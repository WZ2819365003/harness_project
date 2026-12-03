#!/usr/bin/env python3
"""示意图规格的纯逻辑（W7；契约 1.1 §五 C-11、§十四；计划 §六-1/2）。**不导入 matplotlib**。

`check_figure_spec`（S3）、`draw_figures`（任务书 / 工作区 / 控制器）、`save()`（manifest）、`check_figure_style`（S4）
共用这一份口径：

| 函数 | 做什么 |
|---|---|
| `placeholders(schematic)` | 文字字段里的 `{MF:<fact_id>}` / `{EV:<键>[@视图]}` 占位（按出现顺序去重） |
| `load_sources(root)` | 读 `config/method_facts.json` 与 `evidence/ledger.json`（缺就是 None） |
| `resolve_tokens(tokens, facts, ledger)` | 占位 → 值（经 `format_value`）；解析不了的给 `ResolveError(rule=figure_key_unknown / figure_key_quarantined)` |
| `format_value(s)` | 占位值的图内排版（W8-C）：作负号用的 `-` 换成减号 U+2212，其余原样。**唯一**的格式化口径 |
| `resolve_schematic(schematic, mapping)` | 把文字字段里的占位换成值（深拷贝，原对象不动） |
| `workspace_row(row, mapping)` / `original_row(row)` | 工作区规格行（占位已替换，另带 `original` 原 `schematic` 与 `resolved` 映射）⇄ 原规格行 |
| `structure_errors(schematic)` | ≥ 2 节点、id 唯一、边端点存在（S3） |
| `expected(schematic)` | 检查器用：节点 / 面板 / 带标签边 / 图元的应有文字 |
| `norm_text(s)` | 文字比较口径：空白（含换行）压成一个空格；两个中文字符之间的空白不计 |

**文字字段**：`panels[].title`、`nodes[].text`、`edges[].label`、`glyphs[]` 里除 `id / kind / role / roles /
edge_role / shape / weight` 以外的全部字符串（递归）。占位只在文字字段里解析与替换。

**工作区规格行**（`draw_figures --taskbook` 写 `figures/work/figure_spec.json`）：`schematic` 的文字字段已替换，
另加两个键 `original`（原 `schematic` 对象，含占位）与 `resolved`（`{占位: 值}`）。出图脚本把这一行**原样**传给
`save()`：manifest 的 `spec_sha256` 按 `original_row()` 还原出的**原规格行**算，`schematic.resolved` 记映射。
"""
from __future__ import annotations

import copy
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

__all__ = [
    "PLACEHOLDER_RE",
    "GID_PREFIXES",
    "GLYPH_KINDS",
    "MIN_NODES",
    "NON_TEXT_KEYS",
    "ResolveError",
    "Sources",
    "panel_letter",
    "edge_key",
    "gid_kind",
    "norm_text",
    "text_strings",
    "placeholders",
    "parse_token",
    "MINUS_SIGN",
    "format_value",
    "load_sources",
    "resolve_tokens",
    "resolve_schematic",
    "has_placeholders",
    "workspace_row",
    "original_row",
    "row_resolved_map",
    "row_consistent",
    "Expected",
    "workspace_spec_doc",
    "structure_errors",
    "expected",
    "ev_plain",
]

#: `{MF:<fact_id>}` / `{EV:<键>}` / `{EV:<键>@<视图>}`。
PLACEHOLDER_RE = re.compile(r"\{(MF|EV):([^{}\s]+)\}")
#: 示意图结构件的 gid 前缀（契约 §二 / §八）。只在 `kind: schematic` 里算结构件。
GID_PREFIXES: tuple[str, ...] = ("panel:", "node:", "edge:", "glyph:")
GLYPH_KINDS: tuple[str, ...] = ("matrix", "sparkline", "timeline", "checklist", "table", "dimension", "sum")
MIN_NODES = 2
#: 图元里**不是**文字的键（不解析占位、不当作图内文字）。
NON_TEXT_KEYS: frozenset[str] = frozenset({"id", "kind", "role", "roles", "edge_role", "shape", "weight"})
#: 减号（U+2212 MINUS SIGN）。占位值里作负号用的连字符换成它（W8-C；期刊排版要求负号用减号，
#: 与 `sci_style` 的 `axes.unicode_minus=True` 刻度标签一致）。
MINUS_SIGN = "\u2212"
#: 作负号用的 `-`：后面紧跟数字（或 `.数字`），前面不是字母 / 数字 / 下划线 / `.` / `+` / 右括号。
#: 所以 `-14`、`[-1.20, 1.20]`、`c = -0.5` 换；`2023-01-22`、`T1-02`、`t-1`、`1e-5`、`x - 1`、`+-0.80` 不换。
_NEGATIVE_SIGN_RE = re.compile(r"(?<![\w.+)\]}])-(?=\.?\d)")
#: 工作区规格行 `schematic` 里的两个附加键。
WS_ORIGINAL = "original"
WS_RESOLVED = "resolved"


@dataclass(frozen=True)
class ResolveError:
    token: str
    key: str
    rule: str          # figure_key_unknown / figure_key_quarantined
    message: str


@dataclass(frozen=True)
class Sources:
    facts: dict[str, Any] | None
    ledger: dict[str, Any] | None

    def __iter__(self):  # 便于 `resolve_tokens(tokens, *sources)`
        yield self.facts
        yield self.ledger


# ——————————————————————————— 文字口径 ———————————————————————————

def panel_letter(label: str) -> str:
    """面板标签 `a` → 图上画的 `(a)`（与 `charts.panels` 统一）。"""
    return f"({label})"


def edge_key(frm: str, to: str) -> str:
    """规格边 `{from, to}` 的 gid 约定：`edge:<from>-><to>`（带标签的边必须用它）。"""
    return f"{frm}->{to}"


def gid_kind(gid: str | None) -> tuple[str | None, str | None]:
    """`node:x` → `("node", "x")`；`panel:a:title` → `("panel_title", "a")`；不是示意图 gid → `(None, None)`。"""
    if not gid:
        return None, None
    for p in GID_PREFIXES:
        if gid.startswith(p):
            rest = gid[len(p):]
            if p == "panel:" and rest.endswith(":title"):
                return "panel_title", rest[: -len(":title")]
            return p[:-1], rest
    return None, None


def _wide(ch: str) -> bool:
    return unicodedata.east_asian_width(ch) in ("W", "F")


def norm_text(s: Any) -> str:
    """比较口径：空白（含换行）压成单个空格；两个全角 / 中文字符之间的空白去掉（换行位置不算内容）。"""
    t = " ".join(str(s).split())
    out = []
    for i, ch in enumerate(t):
        if ch == " " and 0 < i < len(t) - 1 and _wide(t[i - 1]) and _wide(t[i + 1]):
            continue
        out.append(ch)
    return "".join(out)


def _walk_glyph(obj: Any, key: str | None = None):
    if isinstance(obj, str):
        if key not in NON_TEXT_KEYS:
            yield obj
    elif isinstance(obj, Mapping):
        for k, v in obj.items():
            if k in NON_TEXT_KEYS:
                continue
            yield from _walk_glyph(v, k)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _walk_glyph(v, key)


def _map_glyph(obj: Any, fn, key: str | None = None):
    if isinstance(obj, str):
        return obj if key in NON_TEXT_KEYS else fn(obj)
    if isinstance(obj, Mapping):
        return {k: (v if k in NON_TEXT_KEYS else _map_glyph(v, fn, k)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_map_glyph(v, fn, key) for v in obj]
    return obj


def text_strings(schematic: Mapping[str, Any] | None) -> list[str]:
    """示意图对象里全部文字字段（按规格顺序）。"""
    if not isinstance(schematic, Mapping):
        return []
    out: list[str] = []
    for p in schematic.get("panels") or []:
        if isinstance(p, Mapping) and isinstance(p.get("title"), str):
            out.append(p["title"])
    for n in schematic.get("nodes") or []:
        if isinstance(n, Mapping) and isinstance(n.get("text"), str):
            out.append(n["text"])
    for e in schematic.get("edges") or []:
        if isinstance(e, Mapping) and isinstance(e.get("label"), str):
            out.append(e["label"])
    for g in schematic.get("glyphs") or []:
        if isinstance(g, Mapping):
            out.extend(_walk_glyph(g))
    return out


def _map_texts(schematic: Mapping[str, Any], fn) -> dict[str, Any]:
    out = copy.deepcopy(dict(schematic))
    for p in out.get("panels") or []:
        if isinstance(p, dict) and isinstance(p.get("title"), str):
            p["title"] = fn(p["title"])
    for n in out.get("nodes") or []:
        if isinstance(n, dict) and isinstance(n.get("text"), str):
            n["text"] = fn(n["text"])
    for e in out.get("edges") or []:
        if isinstance(e, dict) and isinstance(e.get("label"), str):
            e["label"] = fn(e["label"])
    if isinstance(out.get("glyphs"), list):
        out["glyphs"] = [_map_glyph(g, fn) if isinstance(g, Mapping) else g for g in out["glyphs"]]
    return out


# ——————————————————————————— 占位 ———————————————————————————

def placeholders(schematic: Mapping[str, Any] | None) -> list[str]:
    """文字字段里的占位（原样的 `{…}` 串，按出现顺序去重）。"""
    seen: dict[str, None] = {}
    for s in text_strings(schematic):
        for m in PLACEHOLDER_RE.finditer(s):
            seen.setdefault(m.group(0), None)
    return list(seen)


def has_placeholders(row: Mapping[str, Any]) -> bool:
    return bool(placeholders(row.get("schematic")))


def parse_token(token: str) -> tuple[str, str, str | None]:
    """`{MF:k}` → `("MF", "k", None)`；`{EV:k@percent_1}` → `("EV", "k", "percent_1")`。"""
    m = PLACEHOLDER_RE.fullmatch(token)
    if not m:
        raise ValueError(f"不是占位：{token!r}")
    kind, body = m.group(1), m.group(2)
    if kind == "EV" and "@" in body:
        key, _, view = body.partition("@")
        return kind, key, view
    return kind, body, None


def format_value(value: str) -> str:
    """占位值 → 图内文字（W8-C）：作负号用的 `-` 换成减号 U+2212（`-14` → `−14`），其余一个字符不动；幂等。

    这是占位值**唯一**的格式化口径：只在 `resolve_tokens` 里调用。工作区规格（任务书 / Codex 画的字）、控制器核定的
    manifest `schematic.resolved`、`check_figure_style` 的重算都经 `resolve_tokens`，三者因此一致——消费方不许自己
    再做负号替换（否则 `schematic_text_mismatch`）。规格里手写的文字（不在占位里的）不经这里，原样逐字核。
    """
    return _NEGATIVE_SIGN_RE.sub(MINUS_SIGN, value)


def load_sources(root: Path | str) -> Sources:
    """`config/method_facts.json` 与 `evidence/ledger.json`（不存在 / 坏 JSON → None，由调用方报）。"""
    root = Path(root)

    def read(p: Path) -> dict[str, Any] | None:
        if not p.is_file():
            return None
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        return doc if isinstance(doc, dict) else None

    return Sources(facts=read(root / "config" / "method_facts.json"), ledger=read(root / "evidence" / "ledger.json"))


def ev_plain(tex: str) -> str:
    """台账视图的宏正文（TeX）→ 图内纯文字：`\\%` → `%`，`~` / `\\,` → 空格。剩下反斜杠 / `$` → ValueError。"""
    s = tex.replace(r"\%", "%").replace("~", " ").replace(r"\,", " ")
    if "\\" in s or "$" in s:
        raise ValueError(f"视图正文 {tex!r} 含 TeX 命令，图里写不出纯文字")
    return s


def _resolve_mf(key: str, facts: Mapping[str, Any] | None) -> tuple[str | None, str | None]:
    if facts is None:
        return None, "没有 config/method_facts.json（方法事实表是 {MF:} 占位的单一真源）"
    for f in facts.get("facts") or []:
        if isinstance(f, Mapping) and f.get("fact_id") == key:
            v = f.get("value")
            if not isinstance(v, str) or not v.strip():
                return None, f"方法事实 {key} 没有 value，图里写不出值"
            return v.strip(), None
    return None, f"方法事实 {key} 不在 config/method_facts.json 里"


def _resolve_ev(key: str, view: str | None, ledger: Mapping[str, Any] | None) -> tuple[str | None, str | None, str]:
    if ledger is None:
        return None, "没有 evidence/ledger.json（先跑 build_ledger.py）", "figure_key_unknown"
    entry = next((e for e in ledger.get("entries") or [] if isinstance(e, Mapping) and e.get("key") == key), None)
    if entry is None:
        return None, f"证据键 {key} 不在 evidence/ledger.json 里", "figure_key_unknown"
    if entry.get("status") == "quarantined":
        return None, (f"证据键 {key} 已隔离（{entry.get('quarantine_reason', '未写理由')}）：隔离的证据不得进图"), \
            "figure_key_quarantined"
    if entry.get("kind") != "numeric":
        return None, f"证据键 {key} 不是数值条目，没有可写进图的视图", "figure_key_unknown"
    from evidence_kit import ledger as L

    v = view or "default"
    if v not in L.allowed_view_names(entry):
        return None, (f"证据键 {key} 没有视图 {v}（台账允许视图：{', '.join(L.allowed_view_names(entry))}）"), \
            "figure_key_unknown"
    try:
        return ev_plain(L.render_view(entry, v)), None, ""
    except Exception as exc:  # noqa: BLE001 —— LedgerError / ValueError：都是「这个键写不进图」
        return None, f"证据键 {key} 的视图 {v} 渲染不了：{exc}", "figure_key_unknown"


def resolve_tokens(tokens: Iterable[str], facts: Mapping[str, Any] | None,
                   ledger: Mapping[str, Any] | None) -> tuple[dict[str, str], list[ResolveError]]:
    """占位 → 值。方法事实取 `value` 原文（去首尾空白）；证据键取台账**允许视图**的渲染（缺省视图 =
    `allowed_views[0]`），TeX 转纯文字；两者再经 `format_value`（负号 → U+2212）。解析不了的进 `errors`（不进映射）。"""
    mapping: dict[str, str] = {}
    errors: list[ResolveError] = []
    for tok in tokens:
        kind, key, view = parse_token(tok)
        if kind == "MF":
            val, err = _resolve_mf(key, facts)
            rule = "figure_key_unknown"
        else:
            val, err, rule = _resolve_ev(key, view, ledger)
        if err is not None:
            errors.append(ResolveError(token=tok, key=key, rule=rule, message=err))
        else:
            mapping[tok] = format_value(val)  # type: ignore[arg-type]
    return mapping, errors


def resolve_schematic(schematic: Mapping[str, Any], mapping: Mapping[str, str]) -> dict[str, Any]:
    """文字字段里的占位按 `mapping` 替换（映射里没有的占位原样保留）。返回深拷贝。"""
    def sub(s: str) -> str:
        return PLACEHOLDER_RE.sub(lambda m: mapping.get(m.group(0), m.group(0)), s)

    return _map_texts(schematic, sub)


def workspace_row(row: Mapping[str, Any], mapping: Mapping[str, str]) -> dict[str, Any]:
    """原规格行 → 工作区规格行。没有占位的行原样返回（深拷贝）。"""
    out = copy.deepcopy(dict(row))
    sch = row.get("schematic")
    if not isinstance(sch, Mapping) or not placeholders(sch):
        return out
    resolved = resolve_schematic(sch, mapping)
    resolved[WS_ORIGINAL] = copy.deepcopy(dict(sch))
    resolved[WS_RESOLVED] = {t: mapping[t] for t in placeholders(sch) if t in mapping}
    out["schematic"] = resolved
    return out


def original_row(row: Mapping[str, Any]) -> dict[str, Any]:
    """工作区规格行 → 原规格行（`schematic` 换回 `original`）；本来就是原行 → 原样（深拷贝）。"""
    out = copy.deepcopy(dict(row))
    sch = out.get("schematic")
    if isinstance(sch, Mapping) and WS_ORIGINAL in sch:
        out["schematic"] = copy.deepcopy(sch[WS_ORIGINAL])
    return out


def row_resolved_map(row: Mapping[str, Any]) -> dict[str, str]:
    sch = row.get("schematic")
    if isinstance(sch, Mapping) and isinstance(sch.get(WS_RESOLVED), Mapping):
        return {str(k): str(v) for k, v in sch[WS_RESOLVED].items()}
    return {}


def row_consistent(row: Mapping[str, Any]) -> bool:
    """工作区行自洽：按 `resolved` 替换 `original` 的文字 = 行里现有的 `schematic`（去掉两个附加键）。"""
    sch = row.get("schematic")
    if not isinstance(sch, Mapping) or WS_ORIGINAL not in sch:
        return True
    body = {k: v for k, v in sch.items() if k not in (WS_ORIGINAL, WS_RESOLVED)}
    return resolve_schematic(sch[WS_ORIGINAL], row_resolved_map(row)) == body


def workspace_spec_doc(spec_doc: Mapping[str, Any], sources: Sources) -> tuple[dict[str, Any], list[tuple[str, ResolveError]]]:
    """整份规格 → 工作区规格（每个示意图行按当前事实表 / 台账替换占位）。返回 `(文档, [(图名, 错误)])`。"""
    out = copy.deepcopy(dict(spec_doc))
    errors: list[tuple[str, ResolveError]] = []
    figs = []
    for row in spec_doc.get("figures") or []:
        if isinstance(row, Mapping) and has_placeholders(row):
            mapping, errs = resolve_tokens(placeholders(row["schematic"]), sources.facts, sources.ledger)
            errors.extend((str(row.get("name")), e) for e in errs)
            figs.append(workspace_row(row, mapping))
        else:
            figs.append(copy.deepcopy(row))
    out["figures"] = figs
    return out, errors


# ——————————————————————————— 结构（S3） ———————————————————————————

def structure_errors(schematic: Any) -> list[str]:
    """示意图结构问题（`check_figure_spec` 报 `figure_spec_invalid`）。schema 已管字段形状与角色枚举。"""
    if not isinstance(schematic, Mapping):
        return ["kind=schematic 必须有 schematic 对象（panels / nodes / edges / glyphs）"]
    errs: list[str] = []
    nodes = [n for n in schematic.get("nodes") or [] if isinstance(n, Mapping)]
    if len(nodes) < MIN_NODES:
        errs.append(f"示意图至少 {MIN_NODES} 个节点（现有 {len(nodes)} 个）")
    ids: dict[str, str] = {}
    for n in nodes:
        nid = str(n.get("id"))
        if nid in ids:
            errs.append(f"节点 id {nid} 重复")
        ids[nid] = "node"
    for g in schematic.get("glyphs") or []:
        if not isinstance(g, Mapping):
            continue
        gid = str(g.get("id"))
        if gid in ids:
            errs.append(f"图元 id {gid} 与{'节点' if ids[gid] == 'node' else '图元'}重复")
        ids[gid] = "glyph"
    labels = [str(p.get("label")) for p in schematic.get("panels") or [] if isinstance(p, Mapping)]
    for lab in sorted({x for x in labels if labels.count(x) > 1}):
        errs.append(f"面板标签 {lab} 重复")
    seen_edges: set[str] = set()
    for e in schematic.get("edges") or []:
        if not isinstance(e, Mapping):
            continue
        for end in ("from", "to"):
            if str(e.get(end)) not in ids:
                errs.append(f"边 {e.get('from')} → {e.get('to')} 的 {end} 端 {e.get(end)!r} 不是规格里的节点或图元")
        k = edge_key(str(e.get("from")), str(e.get("to")))
        if k in seen_edges:
            errs.append(f"边 {k} 重复")
        seen_edges.add(k)
    return errs


# ——————————————————————————— 检查器用：应有文字 ———————————————————————————

@dataclass(frozen=True)
class Expected:
    nodes: dict[str, str]                 # id → 文字
    panels: dict[str, str | None]         # 标签 → 标题（无标题 None）
    edges: dict[str, str]                 # "from->to" → 标签（只收有标签的边）
    glyphs: dict[str, frozenset[str]]     # 图元 id → 允许的文字（norm 后）


def expected(schematic: Mapping[str, Any]) -> Expected:
    """（已替换占位的）示意图对象 → 各 gid 应有的文字。"""
    nodes = {str(n["id"]): str(n.get("text", "")) for n in schematic.get("nodes") or [] if isinstance(n, Mapping)}
    panels = {str(p["label"]): (p.get("title") if isinstance(p.get("title"), str) and p.get("title").strip() else None)
              for p in schematic.get("panels") or [] if isinstance(p, Mapping)}
    edges = {edge_key(str(e.get("from")), str(e.get("to"))): str(e["label"])
             for e in schematic.get("edges") or []
             if isinstance(e, Mapping) and isinstance(e.get("label"), str) and e["label"].strip()}
    glyphs = {str(g["id"]): frozenset(norm_text(s) for s in _walk_glyph(g))
              for g in schematic.get("glyphs") or [] if isinstance(g, Mapping)}
    return Expected(nodes=nodes, panels=panels, edges=edges, glyphs=glyphs)
