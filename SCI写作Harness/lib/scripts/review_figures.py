#!/usr/bin/env python3
"""review_figures.py —— S4 附图独立复核（计划 §3C / 第 1 轮裁决 7 / §6B-11/12 / §7G-17；契约 §十二；W5 运行期分工）。

**运行期谁来判**：`config/paper.json.roles.reviewer`，缺省 `agent` = **驱动 harness 的模型**（不指定基础模型；harness 不调任何
模型）。画图仍交给 Codex（`draw_figures.py`），复核不交给它。

- `--run [--figure NAME …]`（agent 后端）：每图导出一个待作答包到 `台账/reviews/pending/<record_id>/`——`prompt.md`（该图规格行 +
  契约 §十二 判据 + 输出要求，**不给**进度、其他图、前次结论）、`packet_manifest.json`（规格行 / PNG / PDF / manifest 条目 /
  判据版本 / 画像 / 契约的指纹前像）、`result.schema.json`、`README.md`，外加该图 PNG 的副本。**作答方必须真的打开 PNG 看图**
  （路径出现在文字里不算看过）。不起任何子进程；每图记 gap `review_pending:figure:<name>`。
- `--ingest <record_id> [--result <path>] [--label …]`：校验 schema、`items` 恰好一项 `fig:<name>`、`evidence_seen` 覆盖 PNG 与
  规格行、指纹仍等于当前（否则记 `superseded`）；落 `台账/reviews/figure_<name>.json`（`reviewer.kind = "agent"`），待作答目录移到
  `pending_done/`。作答不合格 → error `review_result_invalid`（退 2，不写记录，目录保留）。
  **W9-2 分级**：作答按 `figure_review_result.schema.json` 校验（每条问题必须带 `severity ∈ {block, minor}`），且结论与分级一致
  （`figure_kit.review.grading_problem`）：有 block → `needs_fix` + `redraw`；只有 minor → `pass` + `polish`（问题保留）；
  没有问题 → `pass` + `keep`；不一致同样 `review_result_invalid`。
- `roles.reviewer = "codex"`（或 `--reviewer codex`）：显式选择历史的 Codex 后端——每图一次**冷启动**
  `review_core.call(kind="review", images=[png], sandbox="read-only")`。
- 两种后端：输入指纹未变且已有 `needs_fix` 记录 → **拒绝重抽**（先重画）。codex 后端只有 `call_failed` 会重试。
- `--check`（**闸模式，只读**）：

| rule | 级别 | 什么意思 |
|---|---|---|
| `figure_review_missing:<name>` | gap | 没有记录，或记录已失效（绑定的规格行 / PNG / PDF / manifest 条目 / 判据版本 / 画像 / 契约任一变了）或被标 superseded / invalidated（已导出待作答的，message 里注明包在哪） |
| `figure_review_needs_fix` | block | 有效记录的结论是 `needs_fix`（或建议 `redraw`、或 pass 却带 block / 未分级的问题） |
| `figure_review_call_failed` | block | （codex 后端）有效指纹下的最近一次调用失败 |
| `figure_polish_pending:<name>` | warn | （W9-2）有效记录 `pass` + `polish`：只有 minor 问题，不阻断；message / `extra.issues` 列出打磨条目（`figure_kit.review.polish_items`，下次重画时进任务书） |
| `figure_known_issues:<name>` | gap | （W12）`config/paper.json.figure_ship_policy = ship_with_issues` 且该图 manifest 条目 `accepted_with_issues: true`（`draw_figures --accept-best` 带已知问题接受）时，有效 needs_fix 记录改记这个缺口（review 1 / submission 2），不 block——复核意见原文进 S6 的图问题清单。缺记录照旧 `figure_review_missing`（清单要用复核意见，复核照做）；strict 下不变 |

**旧记录**（W9-2 之前写的，`review_result` 形状、问题没有 severity）照样读：`review_record.schema.json` 对图记录两种形状都收，
缺 severity 的问题按 block 算（`figure_kit.review.issue_blocks`）——needs_fix 仍 block、pass 却带问题仍 needs_fix，结论不会悄悄变。
W9-3 契约升 1.2：判据版本、契约 sha 变了，指纹里的结果 schema 也改绑 `figure_review_result.schema.json`——1.1 时写的记录
整体失效（`figure_review_missing`），重画后按 1.2 判据重新复核。判据文本**只**来自契约 §十二（`criteria_text()`）。
codex 后端（历史、显式选择）的结果同样按 `figure_review_result.schema.json` 校验（`--output-schema` 给它的宽版）；一致性不在
调用器里判，按最严口径 `effective_verdict` 落判。

`--run` 另有：`figure_not_drawn`（block：图还没有完整产物）；codex 后端另有 `review_budget_exhausted`（gap）与
`codex_unavailable`（error 2）。

**记录绑定**（口径在 `figure_kit.review`，runner 的 `refresh_records` 用 `figure_kit.review_fingerprint(record, root)` 复算；
指纹前像 `fingerprint_inputs`，形状同 `review_packet_manifest`）：规格行 sha + PNG sha + PDF sha +
manifest 条目 sha（不含 `created_at`）+ `figure_review_result.schema.json` sha（W9-3 起）+ 判据版本（= 契约 `version`）+ 画像 sha +
契约 sha。`--check` 只读重算、只返回计算所得状态；记录 `status` 的持久化由 runner（`refresh_records`）负责。

W11（图像模型出图，manifest `render: image_model`）：待作答包另带 `expected_data.md`（期望数据表：`plot_data.expected_series`
的全部点）与 `schematic_spec.md`（示意图面板 / 节点逐字 / 编号边「恰好 N 条」清单）——两份都由
`figure_kit.image_model.review_docs` 按盘上当前输入现算，也内嵌进 prompt（冷启动只读 prompt 与图）；prompt 加
「逐字 / 逐边 / 逐值」三条 block 判据（契约 §十二「图像模型图」小节）。两份文件的摘要进记录指纹（`figure_kit.review.binding`）。
脚本模式的包、prompt、指纹不变。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import store  # noqa: E402
from core.paths import project_paths  # noqa: E402
from core.protocol import Finding, Gap, GateResult, run_gate_main  # noqa: E402
import review_core  # noqa: E402
from figure_kit import review as fr  # noqa: E402
from figure_kit.manifest import ManifestEntry  # noqa: E402
from figure_kit.spec import (  # noqa: E402
    CONTRACT_PATH,
    read_json,
    schema_errors,
    sha256_json,
    spec_rows,
)

PHASE = fr.PHASE
RESULT_SCHEMA = fr.RESULT_SCHEMA                  # 进指纹（W9-3 起 = FIGURE_RESULT_SCHEMA，见 figure_kit.review）
FIGURE_RESULT_SCHEMA = fr.FIGURE_RESULT_SCHEMA    # W9-2 起的作答合同（问题带 severity）
OWNER = "驱动模型（review_figures.py --run 导出 → 新会话看图作答 → --ingest）"


# ——————————————————————————— 路径与绑定（口径在 figure_kit.review，runner 共用） ———————————————————————————

def reviews_dir(root: Path) -> Path:
    return project_paths(root)["ledger_dir"] / "reviews"


def record_path(root: Path, name: str) -> Path:
    return reviews_dir(root) / f"figure_{name}.json"


def contract_version() -> str:
    """判据版本 = 契约 version（单独包一层，测试可替换）。"""
    from figure_kit.spec import contract_version as _cv

    return _cv()


def _load_manifest(root: Path):
    return fr.load_manifest(root)


#: 契约 §十二 必须有的小节（W9-2 分级判据；W9-3 并入契约 1.2）。缺了 = 契约被改坏，不拿半截判据去复核。
GRADING_MARKER = "### 问题分级"


def criteria_text() -> str:
    """交给复核方的 §十二（图复核判据）：**只**取契约原文（W9-3 起不再在代码里拼判据；契约 1.2 的 §十二 已含
    「问题分级 / 什么不算问题 / 按刊载尺寸判断 / 结论规则 / 与版式 lint 的分工」）。"""
    text = CONTRACT_PATH.read_text(encoding="utf-8")
    m = re.search(r"^## 十二、.*?(?=^## )", text, flags=re.M | re.S)
    if not m:
        raise RuntimeError("图表风格契约里找不到「## 十二、」图复核判据节")
    sec = m.group(0).strip()
    if GRADING_MARKER not in sec:
        raise RuntimeError(f"图表风格契约 §十二 缺「{GRADING_MARKER}」（契约 1.2 起判据必须分级）——契约被改坏，先修契约")
    return sec


def binding(root: Path, name: str, row: dict, entry: ManifestEntry | None) -> dict[str, Any] | None:
    """该图复核记录的指纹前像（`figure_kit.review.binding`）；图没画全 → None。"""
    return fr.binding(root, name, row, entry, criteria_version=contract_version())


def figure_record_fingerprint(root: Path, name: str) -> str | None:
    """当前输入下该图复核记录应有的指纹（同 `figure_kit.review.figure_fingerprint`）。"""
    return fr.figure_fingerprint(root, name)


# ——————————————————————————— 结论 ———————————————————————————

#: 最严者：各项 verdict、顶层 verdict；pass 却带问题 / 建议 redraw → needs_fix（§6B-11）。
#: 口径在 `figure_kit.review`（W8-C：`draw_figures` 的重画任务书按同一口径挑出要交给 Codex 的 needs_fix 记录）。
effective_verdict = fr.effective_verdict


def validate_result(result: Any, name: str) -> str | None:
    """结果合 `figure_review_result.schema.json`（W9-2：每条问题带 severity）且 `items` 恰好一项 `fig:<name>`；否则返回原因。"""
    errs = schema_errors(result, FIGURE_RESULT_SCHEMA.name)
    if errs:
        return f"不过 {FIGURE_RESULT_SCHEMA.name}：" + "；".join(f"{p}: {m}" for p, m in errs[:3])
    ids = [it.get("item_id") for it in result.get("items") or []]
    if ids != [f"fig:{name}"]:
        return f"items 必须恰好一项 fig:{name}，返回的是 {ids}"
    return None


def record_state(root: Path, name: str, row: dict, entry: ManifestEntry | None) -> tuple[str, dict | None, str]:
    """只读判定：`(状态, 记录, 说明)`，状态 ∈ missing / stale / call_failed / needs_fix / pass。"""
    p = record_path(root, name)
    if not p.is_file():
        return "missing", None, "没有复核记录"
    try:
        rec = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return "missing", None, "复核记录不是合法 JSON，视为无记录"
    if schema_errors(rec, "review_record.schema.json"):
        return "missing", rec, "复核记录不过 review_record.schema.json，视为无记录"
    if rec.get("status") != "valid":
        return "stale", rec, f"复核记录已被标 {rec.get('status')}"
    b = binding(root, name, row, entry)
    if b is None:
        return "stale", rec, "图的产物不全（无 manifest 条目或缺 PNG / PDF），记录无从绑定"
    if rec.get("packet_fingerprint") != sha256_json(b):
        return "stale", rec, "记录已失效：规格行 / PNG / PDF / manifest 条目 / 判据版本 / 画像 / 契约有变"
    if rec.get("outcome") != "ok":
        return "call_failed", rec, f"最近一次复核调用失败（{(rec.get('failure') or {}).get('kind')}）"
    v = effective_verdict(rec.get("result") or {})
    if v != "pass":
        return "needs_fix", rec, f"复核结论 {v}（recommended_action={rec['result'].get('recommended_action')}）"
    return "pass", rec, "有效通过"


# ——————————————————————————— --run ———————————————————————————

IMAGE_BLOCK_RULES = [
    "- **任何文字与规格不逐字一致** → `block`（节点 / 面板标题 / 边标签 / 图元文字 / 系列名 / 轴标签 / 刻度 / 标注；拼错、缺字、"
    "多出规格没有的字都算）；",
    "- **任何箭头与边清单不符** → `block`（多一条、少一条、方向反了、两端接错、标签错）；",
    "- **任何数值与数据表不符** → `block`（点的位置、柱高、标值、类别顺序、刻度范围与下表对不上；多画或漏画系列）。",
]


def is_image_model(entry: ManifestEntry | None) -> bool:
    return getattr(entry, "render", None) == "image_model"


def image_docs(root: Path | None, row: dict) -> dict[str, str]:
    """图像模型图复核包的两份附件（`figure_kit.image_model.review_docs`，按盘上当前输入现算）。"""
    from figure_kit import image_model as IM

    return IM.review_docs(root if root is not None else project_paths()["root"], row)


def _image_section(docs: dict[str, str]) -> list[str]:
    return [
        "## 图像模型出图：逐字 / 逐边 / 逐值核对（本图 `render: image_model`，位图）",
        "",
        "这张图不是脚本按数据画的，而是图像模型按提示词生成的**位图**：文字、箭头、数值都可能画错，机械闸核不了，**由你逐项核对**"
        "（契约 §十二「图像模型图」小节）。除上面的判据外，下面三条任何一处不符都是 `block`：",
        "",
        *IMAGE_BLOCK_RULES,
        "",
        "对照材料就是下面两张表（与本包里的 `expected_data.md`、`schematic_spec.md` 逐字相同）。只有放大到像素级才看得出的毛刺、"
        "位图固有的轻微模糊不算问题；读者按刊载尺寸会读错的才算。",
        "",
        "### 期望数据表（`expected_data.md`）",
        "",
        docs["expected_data.md"].rstrip("\n"),
        "",
        "### 示意图面板 / 节点 / 边清单（`schematic_spec.md`）",
        "",
        docs["schematic_spec.md"].rstrip("\n"),
        "",
    ]


def build_prompt(name: str, row: dict, entry: ManifestEntry, *, root: Path | None = None,
                 docs: dict[str, str] | None = None) -> str:
    png = next(o for o in entry.outputs if o.format == "png")
    image = is_image_model(entry)
    if image:
        im = entry.image_model or {}
        px = im.get("png_px") or [0, 0]
        seen = (f"附图：图 `{name}` 的 PNG（图像模型位图 {px[0]}×{px[1]} px；刊载宽 {im.get('print_width_in')} in，"
                f"约 {im.get('effective_dpi')} dpi——按刊载尺寸判断，不要放大到像素级找毛病）。")
        docs = docs if docs is not None else image_docs(root, row)
    else:
        seen = (f"附图：图 `{name}` 的 PNG（600 dpi；刊载宽 {png.width_in} in、高 {png.height_in} in——按这个尺寸判断，"
                "不要放大到像素级找毛病）。")
    return "\n".join([
        "你是 IEEE 期刊图的独立复核者。这是一次冷启动复核：只依据本消息与附图判断，不要读其他文件。",
        seen,
        f"item_ids: fig:{name}",
        "",
        "## 该图规格行（figures/figure_spec.json）",
        "```json",
        json.dumps(row, ensure_ascii=False, indent=2),
        "```",
        "",
        *(_image_section(docs) if image else []),
        criteria_text(),
        "",
        "## 输出（严格按 review_result schema）",
        f"- `items` 恰好一项：`{{\"item_id\": \"fig:{name}\", \"verdict\": \"pass\"|\"needs_fix\", \"issues\": [...]}}`；",
        f"- 每条问题 `{{\"file\": \"figures/out/{name}.png\", \"line\": 0, \"kind\": <判据编号或短名>, "
        f"\"severity\": \"block\"|\"minor\", \"message\": <具体问题与改法>}}`——`severity` 必填，按上面「问题分级」定；",
        "- 结论按上面「结论规则」：有 `block` → 顶层与该项都 `needs_fix` + `recommended_action: \"redraw\"`；只有 `minor` → 都 `pass` + "
        "`recommended_action: \"polish\"`（问题照写进 `issues`）；没有问题 → 都 `pass` + `recommended_action: \"keep\"`；"
        "`reason: null`。结论与分级不一致的作答会被拒收；",
        "- 问题写在该项的 `issues` 里，顶层 `issues` 写 `[]`（不要再抄一遍）；",
        f"- `evidence_seen` 列出你实际看过的材料：`figures/out/{name}.png`、`figures/figure_spec.json#{name}`。",
    ])


def build_agent_prompt(name: str, row: dict, entry: ManifestEntry, *, png_rel: str, png_copy: str, result: str,
                       root: Path | None = None, docs: dict[str, str] | None = None) -> str:
    """agent 后端的 prompt.md：与 codex 版同一份判据与输出要求，但「附图」换成要作答方**亲自打开**的 PNG 路径。"""
    base = build_prompt(name, row, entry, root=root, docs=docs)
    base = base.replace(
        "你是 IEEE 期刊图的独立复核者。这是一次冷启动复核：只依据本消息与附图判断，不要读其他文件。",
        "你是 IEEE 期刊图的独立复核者。这是一次冷启动复核：只依据本文件与下面这张图判断，不要读其他文件"
        "（不看论文正文、不看其他图、不看此前的复核记录）。\n"
        f"**必须真的打开并查看这张 PNG**（路径相对项目根）：`{png_copy}`（包内副本；原件 `{png_rel}`）。"
        "只读路径、不看图就作答，等于没有复核。",
        1,
    )
    return (f"# 附图独立复核请求 {name}\n\n" + base
            + f"\n\n## 写到哪\n把上面要求的 JSON 对象写到 `{result}`（UTF-8，只有这一个对象；结构见同目录 `result.schema.json`）。"
              f"`evidence_seen` 写 `{png_rel}`（或包内副本路径）与 `figures/figure_spec.json#{name}`。\n")


def _agent_readme(name: str, record_id: str, root: Path, png_copy: str) -> str:
    from review_core.packet import REL_PENDING, REL_PENDING_DONE, RESULT_FILE

    return f"""# 待作答的附图复核：`{record_id}`（图 {name}）

1. **开一个不带写作上下文的新会话（子代理）来答**，用驱动 harness 的那个模型（不指定基础模型；它必须能看图）。
2. 把 `prompt.md` 交给它；它必须**打开** `{png_copy}` 实际看图（按刊载尺寸），再对照 prompt 里的规格行与契约 §十二 判据逐条判断，
   每条问题标 `severity`（`block` / `minor`，见 prompt「问题分级」「什么不算问题」）。
3. 让它把一个 JSON 对象写到本目录的 `{RESULT_FILE}`（结构见 `result.schema.json`；`items` 恰好一项 `fig:{name}`；结论按 prompt
   「结论规则」：有 block → needs_fix + redraw，只有 minor → pass + polish，没有问题 → pass + keep，不一致的回收时拒收）。
4. 回收：`uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/review_figures.py --ingest {record_id}
   [--label <子代理标识>]`——通过则落 `台账/reviews/figure_{name}.json`（`reviewer.kind = "agent"`），本目录移到 `{REL_PENDING_DONE}/`；
   作答不合格退 2、不写记录、本目录保留。项目根：`{Path(root).resolve()}`。
5. 结论是 needs_fix → 按意见重画（`draw_figures.py --redraw {name}`，画图仍交给 Codex）后再 `--run`；pass + polish → 不阻断
   （`--check` 报 warn `figure_polish_pending:{name}`），打磨意见随下次重画进任务书。
"""


def _packet_manifest(root: Path, record_id: str, b: dict) -> dict:
    files = []
    for logical, sha in b["files"]:
        path = logical.split("#", 1)[0]
        p = root / path
        files.append({"logical": logical, "path": path, "sha256": sha,
                      "bytes": p.stat().st_size if p.is_file() else 0})
    return {
        "packet_id": record_id,
        "phase": PHASE,
        "item_ids": list(b["item_ids"]),
        "criteria_version": b["criteria_version"],
        "files": files,
        "fingerprint": sha256_json(b),
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "fingerprint_inputs": b,
    }


def run_one(root: Path, name: str, row: dict, entry: ManifestEntry, result: GateResult, *, timeout: int) -> str:
    """一图一次冷启动复核；返回结果状态（pass / needs_fix / call_failed / skipped / superseded）。"""
    import review_core

    b = binding(root, name, row, entry)
    fp = sha256_json(b)
    state, rec, why = record_state(root, name, row, entry)
    if state == "pass":
        print(f"review_figures：{name} 已有有效通过记录，跳过", file=sys.stderr)
        return "skipped"
    if state == "needs_fix":
        result.add(Finding(
            file=str(record_path(root, name).relative_to(root)), line=0, rule="figure_review_needs_fix",
            severity="block",
            message=f"{name}：输入指纹未变且已有 needs_fix 记录——拒绝重抽（§6B-11），先按意见重画再复核",
            extra={"figure": name},
        ))
        return "needs_fix"
    png = next(root / o.path for o in entry.outputs if o.format == "png")
    call = review_core.call("review", build_prompt(name, row, entry, root=root), cwd=root, schema=FIGURE_RESULT_SCHEMA,
                            images=[png], sandbox="read-only", timeout=timeout)
    now = datetime.now().isoformat(timespec="seconds")
    record_id = f"figure_{name}_{fp[:12]}"
    rec: dict[str, Any] = {
        "record_id": record_id,
        "phase": PHASE,
        "packet_fingerprint": fp,
        "criteria_version": b["criteria_version"],
        "session_id": call.session_id,
        "model": None,
        "tokens": call.tokens,
        "elapsed_s": round(float(call.elapsed), 3),
        "when": now,
        "target_ids": [f"fig:{name}"],
        "status": "valid",
        "reviewer": {"kind": "codex", "label": None},
    }
    outcome = "call_failed"
    if call.outcome == "ok" and call.result_path is not None and Path(call.result_path).is_file():
        try:
            res = json.loads(Path(call.result_path).read_text(encoding="utf-8"))
            bad = validate_result(res, name)
        except json.JSONDecodeError as exc:
            res, bad = None, f"结果不是合法 JSON：{exc}"
        if bad is None:
            outcome = "ok"
            rec.update({"outcome": "ok", "result": res})
        else:
            rec.update({"outcome": "call_failed",
                        "failure": {"kind": "schema_invalid", "detail": bad, "attempts": max(1, call.attempts)}})
    else:
        kind = call.failure.value if call.failure else "no_output"
        rec.update({"outcome": "call_failed",
                    "failure": {"kind": kind, "detail": f"rc={call.rc}", "attempts": max(1, call.attempts)}})
    # 调用期间输入变了 → superseded（§6B-12）：记录保留但不生效。
    b_after = binding(root, name, row, _current_entry(root, name))
    if b_after is None or sha256_json(b_after) != fp:
        rec["status"] = "superseded"
    errs = schema_errors(rec, "review_record.schema.json")
    if errs:
        raise RuntimeError(f"{name}：复核记录不过 review_record.schema.json：{errs[:3]}")
    store.locked_update(record_path(root, name), lambda _cur: rec, root=root, default=None)
    packet = reviews_dir(root) / "packets" / record_id / "manifest.json"
    store.atomic_write_json(packet, _packet_manifest(root, record_id, b))
    if rec["status"] == "superseded":
        print(f"review_figures：{name} 调用期间输入已变，记录标 superseded（不生效）", file=sys.stderr)
        return "superseded"
    if outcome != "ok":
        result.add(Finding(
            file=str(record_path(root, name).relative_to(root)), line=0, rule="figure_review_call_failed",
            severity="block", message=f"{name}：复核调用失败（{rec['failure']['kind']}：{rec['failure']['detail']}）",
            extra={"figure": name},
        ))
        return "call_failed"
    v = effective_verdict(rec["result"])
    if v != "pass":
        result.add(Finding(
            file=str(record_path(root, name).relative_to(root)), line=0, rule="figure_review_needs_fix",
            severity="block",
            message=f"{name}：Codex 复核 {v}（recommended_action={rec['result'].get('recommended_action')}）："
                    + "；".join(i.get("message", "") for it in rec["result"].get("items", [])
                               for i in it.get("issues", []))[:400],
            extra={"figure": name},
        ))
        return "needs_fix"
    return "pass"


def _current_entry(root: Path, name: str) -> ManifestEntry | None:
    m = _load_manifest(root)
    return {e.name: e for e in m.figures}.get(name) if m else None


# ——————————————————————————— 入口 ———————————————————————————

def export_one(root: Path, name: str, row: dict, entry: ManifestEntry, result: GateResult) -> str:
    """agent 后端：该图导出一个待作答包（不起任何子进程）。返回 pass（跳过）/ needs_fix（拒绝重抽）/ pending。"""
    import shutil

    from review_core import packet as K

    b = binding(root, name, row, entry)
    fp = sha256_json(b)
    state, _rec, _why = record_state(root, name, row, entry)
    if state == "pass":
        print(f"review_figures：{name} 已有有效通过记录，跳过", file=sys.stderr)
        return "skipped"
    if state == "needs_fix":
        result.add(Finding(
            file=str(record_path(root, name).relative_to(root)), line=0, rule="figure_review_needs_fix",
            severity="block",
            message=f"{name}：输入指纹未变且已有 needs_fix 记录——拒绝重抽（§6B-11），先按意见重画再复核",
            extra={"figure": name},
        ))
        return "needs_fix"
    record_id = f"figure_{name}_{fp[:12]}"
    png = next(root / o.path for o in entry.outputs if o.format == "png")
    png_rel = str(png.relative_to(root))
    reused = False
    for it in K.list_pending(root, phase=PHASE):
        if list((it["manifest"] or {}).get("item_ids") or []) != [f"fig:{name}"]:
            continue
        if it["record_id"] == record_id and (it["manifest"] or {}).get("fingerprint") == fp:
            reused = True
        else:
            K.retire_pending(root, it["record_id"], "superseded：图或判据已变，旧证据包作废（未回收）")
    pdir = K.pending_dir(root) / record_id
    png_copy = f"{K.REL_PENDING}/{record_id}/{png.name}"
    if not reused:
        manifest = _packet_manifest(root, record_id, b)
        store.atomic_write_json(reviews_dir(root) / "packets" / record_id / "manifest.json", manifest)
        evidence = [png_rel, png_copy, f"figures/figure_spec.json#{name}"]
        docs = image_docs(root, row) if is_image_model(entry) else None
        K.write_pending(
            root, record_id,
            prompt=build_agent_prompt(name, row, entry, png_rel=png_rel, png_copy=png_copy,
                                      result=f"{K.REL_PENDING}/{record_id}/{K.RESULT_FILE}", root=root, docs=docs),
            manifest=manifest,
            readme=_agent_readme(name, record_id, root, png_copy),
            schema_doc=K.result_schema_for(record_id, [f"fig:{name}"], evidence, schema_name=FIGURE_RESULT_SCHEMA.name),
        )
        shutil.copyfile(png, pdir / png.name)
        for doc_name, text in (docs or {}).items():
            (pdir / doc_name).write_text(text, encoding="utf-8")   # W11：图像模型图的期望数据表 / 节点边清单
        print(f"review_figures：{name} 的证据包已导出待作答：{K.REL_PENDING}/{record_id}/（不起任何子进程）", file=sys.stderr)
    gid = f"review_pending:figure:{name}"
    result.add(Finding(
        file=f"{K.REL_PENDING}/{record_id}", line=0, rule=gid, severity="gap",
        message=(f"{name} 的附图复核{'仍在' if reused else '已导出'}待作答（{record_id}）：驱动模型在不带写作上下文的新会话里"
                 f"打开 PNG 看图作答、写 result.json，再 review_figures.py --ingest {record_id}"),
        extra={"figure": name, "record_id": record_id, "fresh": not reused},
    ))
    result.add_gap(Gap(gap_id=gid, blocked_claims=[],
                       closing_condition=f"按 {K.REL_PENDING}/{record_id}/README.md 作答后 review_figures.py --ingest {record_id}",
                       owner=OWNER, status="open"))
    return "pending"


def _evidence_problem(res: dict, name: str, png_rel: str, png_copy: str) -> str | None:
    seen = {str(x).strip().lstrip("./") for x in res.get("evidence_seen") or [] if isinstance(x, str)}
    lacking = []
    if not ({png_rel, png_copy} & seen):
        lacking.append(png_rel)
    if not ({f"figures/figure_spec.json#{name}", "figures/figure_spec.json"} & seen):
        lacking.append(f"figures/figure_spec.json#{name}")
    return f"evidence_seen 没覆盖证据（缺 {lacking}）：必须真的看过 PNG、读过规格行" if lacking else None


def ingest_figure(root: Path, record_id: str, result: GateResult, *, result_path: Path | None = None,
                  label: str | None = None) -> GateResult:
    """`--ingest <record_id>`：回收附图复核的作答，校验后落 `台账/reviews/figure_<name>.json`（`reviewer.kind = agent`）。"""
    from review_core import packet as K

    pdir = K.pending_dir(root) / record_id
    rel_dir = f"{K.REL_PENDING}/{record_id}"
    if not pdir.is_dir():
        done = K.pending_done_dir(root) / record_id
        why = "已经回收过（在 pending_done/ 里）" if done.is_dir() else "没有这个待作答目录（先 --run 导出）"
        return GateResult.error(result.target, "review_result_invalid", f"{record_id}：{why}", file=rel_dir)
    try:
        manifest = json.loads((pdir / "packet_manifest.json").read_text(encoding="utf-8"))
        (item,) = manifest.get("item_ids") or []
        name = str(item)[len("fig:"):]
        assert str(item).startswith("fig:") and manifest.get("phase") == PHASE
    except (OSError, ValueError, AssertionError) as exc:
        return GateResult.error(result.target, "review_result_invalid",
                                f"{record_id}：packet_manifest.json 读不了或不是附图复核包（{exc.__class__.__name__}）", file=rel_dir)
    rp = Path(result_path) if result_path is not None else pdir / K.RESULT_FILE
    rel_result = str(rp.relative_to(root)) if rp.is_relative_to(root) else str(rp)
    keep = "（不写记录；待作答目录保留，改好后再 --ingest）"
    if not rp.is_file():
        return GateResult.error(result.target, "review_result_invalid", f"{record_id}：还没有作答，{rel_result} 不存在",
                                file=rel_result)
    try:
        res = json.loads(rp.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return GateResult.error(result.target, "review_result_invalid", f"{record_id}：作答不是合法 JSON（{exc}）{keep}",
                                file=rel_result)
    png_rel = next((f["path"] for f in manifest.get("files") or [] if str(f.get("path", "")).endswith(".png")), "")
    bad = (validate_result(res, name) or _evidence_problem(res, name, png_rel, f"{rel_dir}/{Path(png_rel).name}")
           or fr.grading_problem(res))
    if bad:
        return GateResult.error(result.target, "review_result_invalid", f"{record_id}：{bad}{keep}", file=rel_result)
    fp = manifest.get("fingerprint")
    b_now = binding(root, name, *_row_entry(root, name))
    superseded = b_now is None or sha256_json(b_now) != fp
    rec: dict[str, Any] = {
        "record_id": record_id,
        "phase": PHASE,
        "packet_fingerprint": fp,
        "criteria_version": manifest.get("criteria_version"),
        "session_id": None,
        "model": None,
        "tokens": None,
        "elapsed_s": None,
        "when": datetime.now().isoformat(timespec="seconds"),
        "target_ids": [f"fig:{name}"],
        "status": "superseded" if superseded else "valid",
        "outcome": "ok",
        "result": res,
        "failure": None,
        "reviewer": {"kind": "agent", "label": label},
    }
    errs = schema_errors(rec, "review_record.schema.json")
    if errs:
        raise RuntimeError(f"{name}：复核记录不过 review_record.schema.json：{errs[:3]}")
    store.locked_update(record_path(root, name), lambda _cur: rec, root=root, default=None)
    K.retire_pending(root, record_id, "superseded：作答期间图或判据已变" if superseded else "已回收（--ingest）")
    out = GateResult(target=result.target)
    _check_all(root, out)
    if superseded:
        out.add(Finding(file=str(record_path(root, name).relative_to(root)), line=0, rule="review_superseded",
                        severity="warn",
                        message=f"{name}：作答期间图 / 规格 / 判据已变——记录记 superseded、不生效；重新 --run 导出新包",
                        extra={"figure": name, "record_id": record_id}))
    return out


def _row_entry(root: Path, name: str) -> tuple[dict, ManifestEntry | None]:
    rows = spec_rows(read_json(project_paths(root)["figures"] / "figure_spec.json", what="图规格 figures/figure_spec.json "))
    return rows.get(name) or {}, _current_entry(root, name)


# ——————————————————————————— 入口 ———————————————————————————

def _add_arguments(parser: argparse.ArgumentParser) -> None:
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", action="store_true",
                      help="每图起一次独立复核：缺省（agent）只导出待作答证据包，不调任何模型")
    mode.add_argument("--check", action="store_true", help="闸模式（只读）：记录缺 / 失效 → gap；needs_fix / call_failed → block；pass + polish → warn")
    mode.add_argument("--ingest", metavar="RECORD_ID", default=None,
                      help="回收驱动模型的作答（台账/reviews/pending/<RECORD_ID>/result.json），校验后落记录")
    parser.add_argument("--figure", action="append", default=[], metavar="NAME", help="只复核这些图（--run 用）")
    parser.add_argument("--result", default=None, help="配合 --ingest：作答文件（缺省 pending 目录里的 result.json）")
    parser.add_argument("--label", default=None, help="配合 --ingest：复核方的自由标识（不要求写模型名）")
    parser.add_argument("--reviewer", default=None, choices=("agent", "codex"),
                        help="配合 --run：显式指定后端（缺省读 config/paper.json.roles.reviewer，再缺省 agent）")
    parser.add_argument("--timeout", type=int, default=900, help="codex 后端每次复核调用超时（秒）")


def _gap(result: GateResult, root: Path, name: str, why: str) -> None:
    gap_id = f"figure_review_missing:{name}"
    result.add(Finding(file=str(record_path(root, name).relative_to(root)), line=0, rule=gap_id, severity="gap",
                       message=f"{name}：{why}——跑 review_figures.py --run", extra={"figure": name}))
    result.add_gap(Gap(gap_id=gap_id, blocked_claims=[],
                       closing_condition=f"对 {name} 跑 review_figures.py --run（缺省：导出证据包 → 新会话看图作答 → --ingest），"
                                         f"取得绑定当前产物的有效 pass 记录",
                       owner=OWNER, status="open"))


def _pending_note(root: Path, name: str, fp: str | None) -> str:
    from review_core import packet as K

    ids = [it["record_id"] for it in K.list_pending(root, phase=PHASE)
           if list((it["manifest"] or {}).get("item_ids") or []) == [f"fig:{name}"]
           and fp is not None and (it["manifest"] or {}).get("fingerprint") == fp]
    return (f"；证据包已导出待作答：{K.REL_PENDING}/{ids[0]}（作答后 --ingest）") if ids else ""


def _polish_warn(result: GateResult, rel: str, name: str, rec: dict | None) -> None:
    """有效 pass 记录带打磨意见（W9-2：只有 minor → `pass` + `polish`）→ warn `figure_polish_pending:<name>`，不阻断。"""
    minors = fr.minor_issues((rec or {}).get("result") or {})
    if not minors:
        return
    listed = "；".join(f"{i}. [{m.get('kind')}] {m.get('message')}" for i, m in enumerate(minors, 1))
    result.add(Finding(
        file=rel, line=0, rule=f"figure_polish_pending:{name}", severity="warn",
        message=f"{name}：复核 pass，带 {len(minors)} 条打磨意见（minor，不阻断；下次重画时进任务书）：{listed}",
        extra={"figure": name, "record_id": (rec or {}).get("record_id"), "issues": minors},
    ))


def _ship_with_issues(root: Path) -> bool:
    """（W12）出件策略是不是 ship_with_issues（写错按缺省 strict，由 S0 `invalid_figure_ship_policy` 报）。"""
    from figure_kit import image_model as IM

    try:
        return IM.ship_policy(root) == IM.SHIP_WITH_ISSUES
    except ValueError:
        return False


def _known_issues_gap(result: GateResult, rel: str, name: str, why: str, rec: dict | None) -> None:
    gap_id = f"figure_known_issues:{name}"
    result.add(Finding(file=rel, line=0, rule=gap_id, severity="gap",
                       message=f"{name}：{why}——带已知问题出件（figure_ship_policy=ship_with_issues，draw_figures --accept-best），"
                               f"复核意见原文进 S6 的图问题清单",
                       extra={"figure": name, "record_id": (rec or {}).get("record_id")}))
    result.add_gap(Gap(gap_id=gap_id, blocked_claims=[],
                       closing_condition=f"按复核意见重画 {name}（draw_figures --go：带问题接受的图不算已有产物）后重新复核到 pass",
                       owner="研究团队（带已知问题出件的图）", status="open"))


def _check_all(root: Path, result: GateResult) -> None:
    rows = spec_rows(read_json(project_paths(root)["figures"] / "figure_spec.json", what="图规格 figures/figure_spec.json "))
    manifest = _load_manifest(root)
    entries = {e.name: e for e in manifest.figures} if manifest else {}
    ship = _ship_with_issues(root)
    for name, row in rows.items():
        state, rec, why = record_state(root, name, row, entries.get(name))
        rel = str(record_path(root, name).relative_to(root))
        if state in ("missing", "stale"):
            b = binding(root, name, row, entries.get(name))
            _gap(result, root, name, why + _pending_note(root, name, sha256_json(b) if b else None))
        elif state == "call_failed":
            result.add(Finding(file=rel, line=0, rule="figure_review_call_failed", severity="block",
                               message=f"{name}：{why}——重跑 review_figures.py --run", extra={"figure": name}))
        elif state == "needs_fix" and ship and getattr(entries.get(name), "accepted_with_issues", False):
            _known_issues_gap(result, rel, name, why, rec)
        elif state == "needs_fix":
            result.add(Finding(file=rel, line=0, rule="figure_review_needs_fix", severity="block",
                               message=f"{name}：{why}——按意见重画（draw_figures --redraw {name}）后再复核",
                               extra={"figure": name}))
        elif state == "pass":
            _polish_warn(result, rel, name, rec)


def main(args: argparse.Namespace) -> GateResult:
    from review_core.judgment import reviewer_backend

    root = project_paths()["root"]
    result = GateResult(target=args.target)
    if args.ingest:
        return ingest_figure(root, args.ingest, result, result_path=Path(args.result) if args.result else None,
                             label=args.label)
    if args.check:
        _check_all(root, result)
        return result

    backend = args.reviewer or reviewer_backend(root)
    rows = spec_rows(read_json(project_paths(root)["figures"] / "figure_spec.json", what="图规格 figures/figure_spec.json "))
    manifest = _load_manifest(root)
    entries = {e.name: e for e in manifest.figures} if manifest else {}
    wanted = list(args.figure) or list(rows)
    for name in wanted:
        if name not in rows:
            result.add(Finding(file="figures/figure_spec.json", line=0, rule="figure_not_in_spec", severity="block",
                               message=f"--figure {name}：规格里没有这张图", extra={"figure": name}))
            continue
        entry = entries.get(name)
        if binding(root, name, rows[name], entry) is None:
            result.add(Finding(file="figures/figure_manifest.json", line=0, rule="figure_not_drawn", severity="block",
                               message=f"{name}：还没有完整产物（manifest 条目 + PNG + PDF），先 draw_figures --go",
                               extra={"figure": name}))
            continue
        if backend == "agent":
            export_one(root, name, rows[name], entry, result)
            continue
        try:
            run_one(root, name, rows[name], entry, result, timeout=int(args.timeout))
        except review_core.BudgetExhausted as exc:
            # 预算用完不是失败：不起进程、不写记录，余下的图留待核（review 1 / submission 2）
            budget_gap(result, str(exc), remaining=wanted[wanted.index(name):])
            break
        except review_core.CodexUnavailable as exc:
            return GateResult.error(args.target, "codex_unavailable", f"Codex 不可用：{exc}")
    return result


def budget_gap(result: GateResult, why: str, *, remaining: list[str]) -> None:
    """`codex_budget` 用完：记 gap `review_budget_exhausted`（计划 §11-6）。"""
    result.add(Finding(file="config/paper.json", line=0, rule="review_budget_exhausted", severity="gap",
                       message=f"Codex 预算用完，未复核：{', '.join(remaining)}（{why}）",
                       extra={"figures": list(remaining)}))
    result.add_gap(Gap(gap_id="review_budget_exhausted", blocked_claims=[],
                       closing_condition="调高 config/paper.json 的 codex_budget 或等额度恢复后重跑 review_figures.py --run",
                       owner="研究团队（Codex 预算）", status="open"))


if __name__ == "__main__":
    run_gate_main(
        main,
        description="S4 附图独立复核：--run 导出待作答证据包（缺省 agent 后端，不调模型；codex 后端每图一次冷启动复核）；"
                    "--ingest 回收作答落记录（问题分级 block / minor，结论须一致）；--check 只读闸（缺 / 失效 → 缺口，needs_fix / 调用失败 → 阻断，"
                    "pass + 打磨意见 → 提示）",
        prog="review_figures.py",
        add_arguments=_add_arguments,
    )
