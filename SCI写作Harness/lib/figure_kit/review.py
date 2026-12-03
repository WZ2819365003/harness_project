#!/usr/bin/env python3
"""图复核记录的绑定与指纹（切片 2 第 1 轮裁决 7 / §6B-12 / §7G-17 / §11-7；契约 §十二）。

`review_figures.py`（写记录、`--check` 只读判定）与 runner 的 `refresh_records`（2F 接线：判断
`台账/reviews/figure_*.json` 是否失效）共用同一个指纹口径：

    fingerprint = sha256(canonical_json(fingerprint_inputs))
    fingerprint_inputs = {phase: "figure", section: null, item_ids: ["fig:<name>"],
                          files: [[规格行#name, sha], [PNG, sha], [PDF, sha], [manifest#name, 条目 sha（不含 created_at）]],
                          schema_sha256（figure_review_result.schema.json；W9-3 起）, criteria_version（= 契约 version）,
                          profile_sha256（项目画像文件）, contract_sha256（图表风格契约.md）}

形状同 `review_packet_manifest.fingerprint_inputs`。本模块只读、不导入 matplotlib。

W8-C：记录结论的口径 `effective_verdict`（最严者；pass 却带问题 / 建议 redraw → needs_fix）也放在这里，
`review_figures --check` 与 `draw_figures` 的重画任务书（`needs_fix_record`：把上一版的复核意见交给 Codex）共用。

W9-2：图复核的问题分两级 `severity ∈ {block, minor}`（`SEVERITIES`；作答合同 `figure_review_result.schema.json`）。
有 block → needs_fix / redraw；只有 minor → pass / polish（不阻断，`--check` 报 warn）；`grading_problem` 是 `--ingest`
的一致性校验，`polish_items(root, name)` 取有效 pass 记录里的打磨意见（W9-3 放进重画任务书）。W9-2 之前写的旧记录
是 `review_result` 的形状（问题没有 severity）：`review_record.schema.json` 对图记录两种形状都收，`issue_blocks` 把缺
severity 的问题按 block 算，结论与以前一样。

W9-3（契约 1.2）：指纹里的结果 schema 改绑 `figure_review_result.schema.json`（`RESULT_SCHEMA` 现在就是
`FIGURE_RESULT_SCHEMA`）——W9-2 为了不让旧记录立刻失效没改；升 1.2 本来就让全部图记录失效（判据版本与契约 sha 都变），
一并改绑。`spec_only_invalidated_record(root, name)`：`status == invalidated` 且**只因该图规格行变了**（按记录的指纹前像
`台账/reviews/packets/<record_id>/manifest.json` 与当前逐项比：PNG / PDF / manifest 条目 / 判据版本 / 画像 / 契约 /
结果 schema 全同，只有规格行 sha 不同）的记录——复核方看到的就是现在这张图，意见仍适用，重画任务书照列（Fable 对
W8-C 待裁决项的裁定）。

W11（图像模型出图，manifest `render: image_model`）：该图的指纹前像 `files` 另加两项——
`["expected_data.md#<name>", sha]`、`["schematic_spec.md#<name>", sha]`（`figure_kit.image_model.review_docs`：期望数据表与
节点 / 边清单，按盘上当前规格 / 数据 / 方法事实表 / 台账现算，也就是复核包里给作答方的那两份文件）。数据或事实一变，位图
图的复核记录就失效（位图图的数值与文字只能靠复核核对）。脚本模式条目的前像不变（没有这两项）。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from .manifest import Manifest, ManifestEntry
from .spec import (
    CONTRACT_PATH,
    SCHEMAS_DIR,
    SpecError,
    contract_version,
    profile_path,
    read_json,
    schema_errors,
    sha256_bytes,
    sha256_file,
    sha256_json,
    spec_row_sha,
    spec_rows,
)

__all__ = [
    "PHASE",
    "RESULT_SCHEMA",
    "FIGURE_RESULT_SCHEMA",
    "entry_sha",
    "load_manifest",
    "binding",
    "current_binding",
    "figure_fingerprint",
    "review_fingerprint",
    "record_figure_name",
    "effective_verdict",
    "needs_fix_record",
    "SEVERITIES",
    "issue_blocks",
    "minor_issues",
    "grading_problem",
    "polish_record",
    "polish_items",
    "load_record",
    "record_inputs",
    "spec_only_change",
    "spec_only_invalidated_record",
]

PHASE = "figure"
#: W9-2 起图复核作答的合同（问题带 severity；`--ingest` 与 codex 后端都按它校验，agent 包里给它的宽版）。
FIGURE_RESULT_SCHEMA: Path = SCHEMAS_DIR / "figure_review_result.schema.json"
#: 进指纹的结果 schema（`schema_sha256`）。W9-3（契约 1.2）起就是 `FIGURE_RESULT_SCHEMA`：W9-2 时仍绑
#: `review_result.schema.json`（改绑会让当时仍有效的图记录立刻失效）；升 1.2 本就让全部图记录失效，一并改绑。
#: J1–J10 的 `review_result.schema.json` 与这里无关（`review_core.packet` 自己绑）。
RESULT_SCHEMA: Path = FIGURE_RESULT_SCHEMA


def entry_sha(entry: ManifestEntry) -> str:
    """manifest 条目摘要（去掉 `created_at`：同样的产物重新登记不该让复核失效；W12 起也去掉 `accepted_*`：
    带已知问题接受的是不是同一张图由 PNG / PDF sha 管，接受这件事本身不让复核记录失效。没有这些键的条目摘要不变）。"""
    from .manifest import ACCEPT_FIELDS

    doc = entry.to_json()
    doc.pop("created_at", None)
    for k in ACCEPT_FIELDS:
        doc.pop(k, None)
    return sha256_json(doc)


def load_manifest(root: Path) -> Manifest | None:
    p = Path(root) / "figures" / "figure_manifest.json"
    if not p.is_file():
        return None
    try:
        return Manifest.from_json(json.loads(p.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, KeyError, TypeError):
        return None


def binding(root: Path, name: str, row: Mapping[str, Any], entry: ManifestEntry | None,
            *, criteria_version: str | None = None) -> dict[str, Any] | None:
    """该图复核记录的指纹前像；图没画全（无条目 / 缺 PNG 或 PDF）→ None。"""
    root = Path(root)
    if entry is None:
        return None
    outs = {o.format: root / o.path for o in entry.outputs}
    png, pdf = outs.get("png"), outs.get("pdf")
    if png is None or pdf is None or not png.is_file() or not pdf.is_file():
        return None
    files = [
        [f"figures/figure_spec.json#{name}", spec_row_sha(row)],
        [str(png.relative_to(root)), sha256_file(png)],
        [str(pdf.relative_to(root)), sha256_file(pdf)],
        [f"figures/figure_manifest.json#{name}", entry_sha(entry)],
    ]
    if getattr(entry, "render", None) == "image_model":
        from . import image_model as IM

        for doc_name, text in IM.review_docs(root, row).items():
            files.append([f"{doc_name}#{name}", sha256_bytes(text.encode("utf-8"))])
    return {
        "phase": PHASE,
        "section": None,
        "item_ids": [f"fig:{name}"],
        "files": files,
        "schema_sha256": sha256_file(RESULT_SCHEMA),
        "criteria_version": criteria_version if criteria_version is not None else contract_version(),
        "profile_sha256": sha256_file(profile_path(root)),
        "contract_sha256": sha256_file(CONTRACT_PATH),
    }


def current_binding(root: Path, name: str) -> dict[str, Any] | None:
    """按盘上当前的规格 / manifest / 产物算 `name` 的指纹前像；规格里没有或没画全 → None。"""
    root = Path(root)
    rows = spec_rows(read_json(root / "figures" / "figure_spec.json", what="图规格 figures/figure_spec.json "))
    if name not in rows:
        return None
    manifest = load_manifest(root)
    entry = {e.name: e for e in manifest.figures}.get(name) if manifest else None
    return binding(root, name, rows[name], entry)


def figure_fingerprint(root: Path, name: str) -> str | None:
    """当前输入下 `name` 的复核记录应有的指纹；图不在规格或没画全 → None。"""
    b = current_binding(root, name)
    return sha256_json(b) if b is not None else None


def record_figure_name(record: Mapping[str, Any]) -> str:
    """图复核记录 → 图名（`target_ids == ["fig:<name>"]`）；不是图记录 → ValueError。"""
    ids = list(record.get("target_ids") or [])
    if record.get("phase") != PHASE or len(ids) != 1 or not str(ids[0]).startswith("fig:"):
        raise ValueError(f"不是图复核记录（phase={record.get('phase')!r}, target_ids={ids}）")
    return str(ids[0])[len("fig:"):]


def review_fingerprint(record: Mapping[str, Any], root: Path) -> str:
    """供 runner `refresh_records` 用：按记录绑定的那张图，用盘上**当前**输入重算指纹。

    与 `record["packet_fingerprint"]` 不等 → 记录已失效（invalidated）。图已不在规格或产物不全时返回
    一个永远不等于任何记录指纹的哨兵摘要（`sha256({"unbound": 图名})`），调用方照「不等 → 失效」处理即可。
    """
    name = record_figure_name(record)
    fp = figure_fingerprint(Path(root), name)
    return fp if fp is not None else sha256_json({"unbound": name})


# ——————————————————————————— 结论口径（W8-C 从 review_figures 移来，两处共用） ———————————————————————————

_VERDICT_ORDER = {"pass": 0, "insufficient_evidence": 1, "needs_fix": 2}
#: W9-2 图复核问题分级（`review_result.schema.json` 的 `graded_issue.severity`；契约 §十二「问题分级」）。
SEVERITIES: tuple[str, ...] = ("block", "minor")


def issue_blocks(issue: Any) -> bool:
    """这条问题算不算阻断：只有明确标 `severity: "minor"` 的不算。

    缺 severity（W9-2 之前写的旧记录、J 判断项的条目）一律按 block 算——旧口径「pass 却带问题 → needs_fix」
    对旧记录原样保留，不会因为分级上线而悄悄放行。"""
    return not (isinstance(issue, Mapping) and issue.get("severity") == "minor")


def effective_verdict(result: Mapping[str, Any]) -> str:
    """最严者：各项 verdict、顶层 verdict；pass 却带**阻断**问题 / 建议 redraw → needs_fix（§6B-11）。

    W9-2：只带 `minor` 问题的 pass 仍是 pass（`recommended_action: polish`，`--check` 报 warn
    `figure_polish_pending:<name>`）；`block` 或缺 severity 的问题（`issue_blocks`）照旧把 pass 升成 needs_fix。
    结论与分级是否一致由 `grading_problem` 在 `--ingest` 时判；这里只取最严，不替作答方纠错。"""
    worst = result.get("verdict", "needs_fix")
    for it in result.get("items") or []:
        v = it.get("verdict", "needs_fix")
        if _VERDICT_ORDER.get(v, 2) > _VERDICT_ORDER.get(worst, 2):
            worst = v
        if any(issue_blocks(i) for i in it.get("issues") or []) and worst == "pass":
            worst = "needs_fix"
    if (any(issue_blocks(i) for i in result.get("issues") or [])
            or result.get("recommended_action") == "redraw") and worst == "pass":
        worst = "needs_fix"
    return worst


def _all_issues(result: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """`items[].issues` 在前、顶层 `issues` 在后。"""
    out: list[Mapping[str, Any]] = []
    for it in result.get("items") or []:
        out.extend(i for i in it.get("issues") or [] if isinstance(i, Mapping))
    out.extend(i for i in result.get("issues") or [] if isinstance(i, Mapping))
    return out


def minor_issues(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    """结果里 `severity == "minor"` 的问题（副本；`items[].issues` 在前、顶层在后，逐字相同的只留一条——
    有的复核方把 items 里的问题在顶层再写一遍）。"""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i in _all_issues(result):
        if i.get("severity") != "minor":
            continue
        key = json.dumps(i, ensure_ascii=False, sort_keys=True)
        if key not in seen:
            seen.add(key)
            out.append(dict(i))
    return out


def grading_problem(result: Mapping[str, Any]) -> str | None:
    """图复核作答的结论是否与问题分级一致（W9-2；`review_figures --ingest` 用，不一致 → `review_result_invalid`）。

    | 问题 | 顶层与 `items[]` 的 verdict | `recommended_action` |
    |---|---|---|
    | 至少一条 `block` | `needs_fix` | `redraw` |
    | 只有 `minor` | `pass` | `polish` |
    | 没有问题 | `pass` | `keep` |

    图复核只有这两种结论（`insufficient_evidence` 不适用：证据包就是这张图本身）。一致 → None，否则返回原因。
    """
    issues = _all_issues(result)
    sev = [i.get("severity") for i in issues]
    unmarked = sum(1 for s in sev if s not in SEVERITIES)
    if unmarked:
        return f"结论与问题分级不一致：{unmarked} 条问题没有标 severity（block / minor）"
    n_block, n_minor = sev.count("block"), sev.count("minor")
    want_v = "needs_fix" if n_block else "pass"
    want_a = "redraw" if n_block else ("polish" if n_minor else "keep")
    top_v, action = result.get("verdict"), result.get("recommended_action")
    item_v = [it.get("verdict") for it in result.get("items") or []]
    if top_v == want_v and all(v == want_v for v in item_v) and action == want_a:
        return None
    return (f"结论与问题分级不一致：{n_block} 条 block、{n_minor} 条 minor → 顶层与该项 verdict 都应为 {want_v}、"
            f"recommended_action 应为 {want_a}；作答是 verdict={top_v}（项 {item_v}）、recommended_action={action}"
            "（有 block → needs_fix + redraw；只有 minor → pass + polish；没有问题 → pass + keep）")


def needs_fix_record(path: Path, name: str) -> dict[str, Any] | None:
    """`台账/reviews/figure_<name>.json` → 记录本身，仅当它是图 `name` 的**有效** needs_fix 记录（W8-C 重画任务书用）。

    有效 = JSON 合法且过 `review_record.schema.json`、`status == "valid"`、`outcome == "ok"`、
    `phase == "figure"` 且 `target_ids == ["fig:<name>"]`；needs_fix = `effective_verdict(result) == "needs_fix"`
    （pass 却带问题 / 建议 redraw 也算，口径同 `review_figures --check` 的 `figure_review_needs_fix`）。
    其余（没有文件、坏 JSON、不过 schema、invalidated / superseded、call_failed、pass、insufficient_evidence、
    别的图的记录）→ None。**不核指纹**：指纹与当前产物不符而 status 仍是 valid（runner 的 `refresh_records` 还没刷）
    时照样返回，由调用方标注「可能已部分解决」——不在这里替 runner 改判。
    """
    p = Path(path)
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(doc, dict) or schema_errors(doc, "review_record.schema.json"):
        return None
    if doc.get("status") != "valid" or doc.get("outcome") != "ok":
        return None
    try:
        if record_figure_name(doc) != name:
            return None
    except ValueError:
        return None
    if effective_verdict(doc.get("result") or {}) != "needs_fix":
        return None
    return doc


# ——————————————————————————— 打磨意见（W9-2；W9-3 放进重画任务书） ———————————————————————————

def polish_record(path: Path, name: str) -> dict[str, Any] | None:
    """`台账/reviews/figure_<name>.json` → 记录本身，仅当它是图 `name` 的**有效 pass 记录且带打磨意见**（minor）。

    有效的口径同 `needs_fix_record`（JSON 合法、过 `review_record.schema.json`、`status == "valid"`、`outcome == "ok"`、
    是这张图的记录；**不核指纹**，由调用方自行标注是否过期）；再要求 `effective_verdict(result) == "pass"` 且
    `minor_issues(result)` 非空。needs_fix 记录 → None：它的全部意见（含其中的 minor）已由 `needs_fix_record`
    整份交给重画任务书，这里不重复。W9-2 之前的旧记录没有 minor 条目 → None。
    """
    p = Path(path)
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(doc, dict) or schema_errors(doc, "review_record.schema.json"):
        return None
    if doc.get("status") != "valid" or doc.get("outcome") != "ok":
        return None
    try:
        if record_figure_name(doc) != name:
            return None
    except ValueError:
        return None
    res = doc.get("result") or {}
    if effective_verdict(res) != "pass" or not minor_issues(res):
        return None
    return doc


def polish_items(root: Path, name: str) -> list[dict[str, Any]]:
    """图 `name` 当前有效复核记录（`台账/reviews/figure_<name>.json`）里的打磨意见：`severity == "minor"` 的问题
    （副本，`file / line / kind / message / severity`；顶层重复的只留一条）。没有记录、记录无效、needs_fix、
    旧记录、pass 无意见 → `[]`。口径见 `polish_record`；`review_figures --check` 的 warn
    `figure_polish_pending:<name>` 列的就是它们（`--check` 另核指纹）。"""
    from core.paths import project_paths

    doc = polish_record(project_paths(Path(root))["ledger_dir"] / "reviews" / f"figure_{name}.json", name)
    return minor_issues(doc["result"]) if doc is not None else []


# ——————————————————————————— 只因规格行变动而失效的记录（W9-3；Fable 对 W8-C 待裁决项的裁定） ———————————————————————————

def load_record(path: Path, name: str) -> dict[str, Any] | None:
    """`台账/reviews/figure_<name>.json` → 记录本身：JSON 合法、过 `review_record.schema.json`、`outcome == "ok"`、
    是图 `name` 的记录；**不看 status**（调用方自己判）。否则 None。"""
    p = Path(path)
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(doc, dict) or schema_errors(doc, "review_record.schema.json") or doc.get("outcome") != "ok":
        return None
    try:
        if record_figure_name(doc) != name:
            return None
    except ValueError:
        return None
    return doc


def record_inputs(root: Path, record: Mapping[str, Any]) -> dict[str, Any] | None:
    """记录写下时的指纹前像：`台账/reviews/packets/<record_id>/manifest.json`（两种后端都写）的 `fingerprint_inputs`，
    找不到再看 `台账/reviews/pending_done/<record_id>/packet_manifest.json`。包的 `fingerprint` 与前像的摘要都必须等于
    记录的 `packet_fingerprint`（否则那不是这条记录的前像）→ 否则 None。"""
    from core.paths import project_paths

    rid = str(record.get("record_id") or "")
    if not rid or "/" in rid or rid.startswith("."):
        return None
    reviews = project_paths(Path(root))["ledger_dir"] / "reviews"
    for p in (reviews / "packets" / rid / "manifest.json", reviews / "pending_done" / rid / "packet_manifest.json"):
        if not p.is_file():
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        inputs = doc.get("fingerprint_inputs") if isinstance(doc, dict) else None
        want = record.get("packet_fingerprint")
        if isinstance(inputs, dict) and doc.get("fingerprint") == want and sha256_json(inputs) == want:
            return inputs
    return None


def spec_only_change(old: Mapping[str, Any], now: Mapping[str, Any], name: str) -> bool:
    """图 `name` 本身没变而记录失效：两份指纹前像里该图的 PNG 与 PDF sha 相同，其余（规格行、manifest 条目、判据版本、
    画像、契约、结果 schema）可以不同。Fable 裁决（W9-3 验收，2026-09-27）：意见是对图说的，图没变意见就仍适用，
    不管记录是因规格改动、契约升版还是 schema 变化而失效。"""
    try:
        of = {str(a): b for a, b in old.get("files") or []}
        nf = {str(a): b for a, b in now.get("files") or []}
    except (TypeError, ValueError):
        return False
    image_keys = [k for k in of if k.startswith("figures/out/") and k.endswith((f"/{name}.png", f"/{name}.pdf"))]
    if not image_keys or any(k not in nf for k in image_keys):
        return False
    if any(of[k] != nf[k] for k in image_keys):
        return False
    return old != now


def spec_only_invalidated_record(root: Path, name: str) -> dict[str, Any] | None:
    """图 `name` 的复核记录，仅当它 `status == "invalidated"` 且**只因该图规格行变了**而失效（图未变，意见仍适用）。

    口径：`load_record` 合格（过 schema、`outcome == ok`、是这张图）→ `status == "invalidated"`（superseded 不算：复核期间
    输入就变了，复核方看到的未必是现在的图）→ 记录的指纹前像（`record_inputs`）与按盘上当前输入算的前像
    （`current_binding`）只差规格行 sha（`spec_only_change`）。前像找不到、图没画全 → None。结论不限（needs_fix 进
    「复核意见（记录因规格改动失效…）」，pass + minor 进「打磨清单」，由调用方分）。"""
    from core.paths import project_paths

    root = Path(root)
    doc = load_record(project_paths(root)["ledger_dir"] / "reviews" / f"figure_{name}.json", name)
    if doc is None or doc.get("status") != "invalidated":
        return None
    old = record_inputs(root, doc)
    if old is None:
        return None
    try:
        now = current_binding(root, name)
    except (OSError, ValueError, KeyError, SpecError):
        return None
    if now is None or not spec_only_change(old, now, name):
        return None
    return doc
