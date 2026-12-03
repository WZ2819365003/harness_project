#!/usr/bin/env python3
"""draw_figures.py —— S4 Codex 画图的控制器（计划 §3C / §6C-13/14 / §7C-7；契约 §十一）。

三种模式（互斥）：

| 模式 | 做什么 |
|---|---|
| `--dry-run` | 只生成 `figures/work/任务书.md`（不动证据副本、不调 Codex） |
| `--taskbook` | 任务书 + 准备工作区 `figures/work/{evidence/data/（只读副本）, src/, out/, figure_spec.json, profile.json}` |
| `--placeholder` | **不调 Codex**（计划 §13，Codex 无额度时）：给缺产物（或 `--redraw`）的图画同栏宽的占位图（外框 + 图名 + kind + 绘图提示词），manifest 条目 `placeholder: true`；`check_figure_style` 对它记缺口 `figure_placeholder:<name>` |
| `--go` | 上面两步 → 三次摘要 → `review_core.call(kind="draw", sandbox="workspace-write", cwd=figures/work)` → 核证据未被改 → **控制器在干净临时目录重跑 `src/make_figures.py` 复现** → 产物逐字节一致才同步 `figures/src`、`figures/out` → 控制器生成 manifest（预期绘图数据由控制器重算）→ 灰度预览 |

`--redraw <name>`（可多次）：把已有产物的图也列入任务书，并按图计重画次数（`figures/redraw_count.json`，
`store.locked_update`；每图预算 4 次，用尽 → block `redraw_budget_exhausted`，转人工）。

| rule | 级别 | 什么意思 |
|---|---|---|
| `redraw_budget_exhausted` | block | 该图重画已达 4 次（调用前查；Codex 调用真起过之后才计一次） |
| `review_budget_exhausted` | gap | `config/paper.json` 的 `codex_budget` 用完（`BudgetExhausted`，不起进程），不同步、不计重画（review 1 / submission 2） |
| `codex_unavailable` | error | Codex 不可用（`CodexUnavailable`：找不到可执行文件，或 pytest 里没设 `CODEX_BIN`）→ 2 |
| `redraw_unknown_figure` | block | `--redraw` 的图不在规格里 |
| `only_unknown_figure` | block | `--only` 的图不在规格里（W9-3） |
| `draw_call_failed` | block | Codex 调用失败（`CallResult.outcome=call_failed`），不同步 |
| `evidence_tampered` | block | 证据原件或工作区只读副本（含规格 / 画像副本）调用前后摘要不同，不同步 |
| `draw_script_missing` | block | 工作区没有 `src/make_figures.py` |
| `reproduce_failed` | block | 控制器复现运行失败（退出码非 0、超时、没写 manifest） |
| `reproduce_mismatch` | block | 复现产物的文件集合或任一 sha256 与 Codex 产物不同，不同步 |
| `draw_unplanned_figure` | block | 脚本画了规格里没有的图 |
| `spec_row_substituted` | block | 脚本传给 `save()` 的规格行与规格真源不符 |
| `targets_not_drawn` | block | 任务书里的图没有产出 |
| `draw_selfcheck_missing` | block | （W9-3）Codex 最终消息里本批某张目标图缺自检行 `SELFCHECK <图名> …`（格式见任务书「自检」节；或 viewed 不是 yes、findings 不是整数）：按调用失败处理，整批不同步 |
| `layout_lint_failed` | block | （W9-3）复现 manifest 里该图有未放行的版式 lint 发现（或没有 `layout` / 规则不全）：**该图**不同步，同批其他图照常同步；message 列出 `LINT` 行 |

**manifest 只由 `save()`（复现运行里）与本控制器写**，不采信 Codex 自报。

W7（契约 1.1 C-11）：
- 工作区规格 `figures/work/figure_spec.json`（与控制器复现目录里的那份）是**占位已替换**的副本：示意图文字字段里的
  `{MF:<fact_id>}` / `{EV:<键>[@视图]}` 按当前 `config/method_facts.json` / `evidence/ledger.json` 换成值，
  该行 `schematic` 另带 `original`（原对象）与 `resolved`（映射）；原规格 `figures/figure_spec.json` 一个字节不改。
  解析不了的占位 → 执行错误（先过 `check_figure_spec`）。没有占位的规格照旧逐字节复制。
- 控制器核定的 manifest 条目里 `schematic.resolved` 由控制器按当前事实表 / 台账重算，不采信脚本。
- `figures/style_reference/*.png` 存在时任务书附「版式参考图」段（只作构图参考，禁止嵌入或描摹），`--go` 时作为
  图片附给 Codex。

W8-C（重画不再盲画）：任务书里每张目标图，只要 `台账/reviews/figure_<name>.json` 是**有效**的 needs_fix 记录
（`figure_kit.review.needs_fix_record`：过 schema、`status == valid`、`outcome == ok`、是这张图的记录、结论按
`effective_verdict` 为 needs_fix——口径同 `review_figures --check`），就在该图规格行之后加
「#### 复核意见（上一版；必须逐条解决，不解决的要在回复里说明理由）」：记录 id、时间、复核方（`reviewer.kind` /
`label`）、结论与建议动作、该图重画预算（`figures/redraw_count.json` 已用 / 剩余，本次按 `--redraw` 调用后还剩几次），
然后逐条照录问题（`items[].issues` 再顶层 `issues`，逐字相同的只列一次；`kind`、`file`、`message` 原文——
review_result schema 的问题条目只有 file / line / kind / message，改法写在 message 里）。记录的指纹与当前产物不符（runner 还没刷新 status）时照列并注明「已过期」。固定规则加第 11 条
（逐条回复）；`--go` 的 `draw_record.json` 记 `review_feedback{图名: record_id}`。invalidated / superseded、
调用失败、pass、insufficient_evidence 的记录不列。

W9-3（契约 1.2 §十一；计划 §十一-3）：

- `--only a,b,c`（可重复、逗号分隔）：目标（缺产物 + `--redraw`）再与它取交集——只收窄、不扩大；`--dry-run` / `--taskbook`
  出的就是这几张的任务书。不在 `--only` 里的 `--redraw` 图不画、不计次。
- `--batch N`（缺省 3）：`--go` 把目标按规格顺序切成连续的批，**每批一次** Codex 调用，各自准备工作区、写任务书子集、
  三次摘要、核自检行、复现、同步——失败只丢这一批；闸结果汇总全部批次（finding 的 `extra` 带 `batch` / `figures`，
  多批时 message 以「第 k/K 批（…）：」开头）。上一批一张都没同步时，下一批开工前工作区 `src/` 回到已同步的
  `figures/src/`、`out/` 清空（没过自检 / 复现的改动不带进下一批）。重画计数按图、随它所在那一批的调用计 1 次；
  `台账/codex_calls.jsonl` 每次调用一行（codex_call 照旧）。预算中途用完 → 余下的批记 gap、不起进程。
- 任务书「自检」节（`SELFCHECK_HEADING`）：脚本跑通后逐图打开 `out/<name>.png` 按刊载宽度看（画像栏宽，TII 单栏 3.5 in /
  双栏 7.16 in）、读 `LINT` 行修到 `findings=0`（只有规格作者写在 `layout_allow` 的放行除外，Codex 不能加放行）、最终消息逐图写
  `SELFCHECK <图名> | viewed=yes | findings=<n>`。控制器从 `-o` 最终消息逐行解析（`parse_selfcheck`），缺行 →
  `draw_selfcheck_missing`。
- 复现后 manifest 条目有未放行的 lint 发现 → 该图不同步（`lint_refusals` → `layout_lint_failed`），其余照常同步。
- 任务书另列：`status: invalidated` 但**只因该图规格行变了**的记录（`figure_kit.review.spec_only_invalidated_record`：
  图未变，意见仍适用）→「#### 复核意见（记录因规格改动失效，图未变，意见仍适用）」；有效 pass 记录的 minor 意见（W9-2
  `polish_record`，及只因规格改动失效的 pass 记录）→「#### 打磨清单（上一版 pass 的 minor 意见；顺手处理）」。
  `draw_record.json` 记 `review_feedback` / `polish_feedback{图名: record_id}` 与每批的 `batches[]`。

W11（图像模型出图；契约 1.2 §十七，不升版）：`config/paper.json.figure_mode ∈ {script, image_model}`（缺省 script = 上面的全部流程，
一字不变；写错 → `ValueError`，执行错误 2）。`image_model` 下：

- 控制器为每张目标图写**提示词**（`figure_kit.image_model.prompt_for`：示意图逐字节点 + 编号边「恰好 N 条」；数据图
  `plot_data.expected_series` 的全部点 + 角色编码 + 坐标轴 + 图例；共同 IEEE 风格段；宽高比按规格），任务书
  （`build_image_taskbook`）固定规则：只用 Codex 内置 `image_gen`、每张一次、**禁止写或运行任何绘图代码**、结果原样复制成
  `out/<图名>.png`；工作区另有只读的 `prompts/<图名>.md`；不放 `src/make_figures.py`。
- 分批、预算、额度不计重画、重画预算、上一版意见段与脚本模式相同；自检行是
  `SELFCHECK <图名> | viewed=yes | text_verbatim=<yes/no> | edges=<n>/<N> | values=<ok/bad>`，**逐图判**（一张不过不连累同批）。
- 控制器落盘（`finalize_image`）：PNG 核过后原样复制到 `figures/out/`，按栏宽原样包成单页 PDF（`image_model.wrap_png_pdf`，不重采样），
  提示词存 `figures/src/image_prompts/<图名>.md`，manifest `render: image_model` + `image_model{…, reproducible: false}`；没有复现运行。
- 另一模式画的图不算已有产物（`_has_products(mode=…)`）：切换模式后 `--go` 不用 `--redraw`、不耗预算就会重画。

| rule（W11，仅 image_model） | 级别 | 什么意思 |
|---|---|---|
| `image_model_code_found` | block | 调用前后工作区出现新的代码文件（`IM.CODE_SUFFIXES`、`__pycache__/`）→ 整批不同步；PNG 带绘图程序 Software 标记 → 该图不同步 |
| `image_model_png_invalid` | block | `out/<图名>.png` 解不了码、不是 PNG、长边 < 1024 px → 该图不同步（没交 → `targets_not_drawn`，该图不同步） |
| `image_selfcheck_failed` | block | 自检行报 `text_verbatim=no`、`values=bad`，或示意图 `edges=<n>/<N>` 与规格边数不符 → 该图不同步 |
| `draw_selfcheck_missing` | block | 缺行 / `viewed` 不是 yes / 字段格式不对 → 这些图不同步（图像模型模式下不连累同批其他图） |
| `image_model_kind_unsupported` | block | `kind: photo` 的图不画（照片必须是真实设备的照片） |
| `image_attempts_exhausted:<图名>` | block | （W11-b）该图的图像尝试次数（`figures/selfcheck_history.json` 的条目数）已达 `image_attempt_budget`（缺省 4）→ 该图不画（其余目标照画），message / `extra.history` 附历史摘要 |

W11-b（图像模型重画要记得上一次为什么没过）：

- 每批之后（只在 Codex 真起过时；额度 / 鉴权失败、预算用完、Codex 不可用都不算）把本批逐图的结果**追加**进
  `figures/selfcheck_history.json`（`{图名: [{when, call_id, prompt_sha256, base_prompt_sha256, synced, fields{viewed,
  text_verbatim, edges, values}, note, line, failed[], problems[], rules[], source}, …]}`，项目锁，只追加；schema
  `selfcheck_history.schema.json`）。它放在 `figures/` 下：`figures/work/` 按批重置、`draw_record.json` 每次 `--go` 整份重写。
  W11-b 之前的 `draw_record.json`（image_model）按 `(图名, call_id)` 去重导入（`--dry-run` / `--taskbook` 只在内存里合并，
  `--go` 开工前落盘，`source: draw_record`）。
- 任务书：最近一条 `synced: false` 的目标图，提示词之后加「#### 上一次生成未通过（Codex 自检）——本次必须避免」段（自检行、字段、
  说明原文、控制器判定、图像尝试预算，外加「提示词其余部分不变」），固定规则点名这些图；交给 image_gen 的提示词末尾追加一段
  `PREVIOUS ATTEMPT FAILED ON: <未过字段>. … "<说明原文>" …`（`figure_kit.image_model.retry_paragraph`；正文一字不动）——
  提示词 sha 随之变：`draw_record` 每批记 `prompt_sha256`（实际交出的）/ `base_prompt_sha256`（正文）/ `retry_of{图名: 上次 call_id}`。
- 没同步的图没有当前产物，下一次 `--go` 不用 `--redraw` 就重画；每次尝试（同步了的也算）计入该图的图像尝试预算
  `config/paper.json.image_attempt_budget`（缺省 4，正整数；写错 → 执行错误 2），用尽 → `image_attempts_exhausted:<图名>`。
  脚本模式的重画计数（`redraw_count.json`）照旧只管 `--redraw`，与它无关；脚本模式不读不写历史文件。

W12（带问题出件；计划 `2026-09-29-W12-带问题出件与图问题清单.md`；**不改风格契约**，新规则登记在这里、skill「图表生产」与 MVP 规则表）：

- **尝试存档**：图像模型模式每批之后（Codex 真起过），每张目标图交的 `work/out/<图名>.png`（同步与否）复制到
  `figures/attempts/<图名>/attempt_<k>.png`（k = 该图历史第 k 条），提示词原文存 `attempt_<k>.prompt.md`，历史条目记
  `attempt_png` / `attempt_sha256`（`archive_attempts`）。`--import-attempts <tsv>`（一次性，模式互斥）：W12 之前留在
  `$CODEX_HOME/generated_images` 的原图按 `图名<TAB>png 路径<TAB>尝试序号` 补进存档（`import_attempts`）。
- **`--accept-best [--only …] [--accept-attempt 图名=k --reason …]`**（模式互斥；不调 Codex、不写历史、不计任何预算）：只在
  `config/paper.json.figure_ship_policy = ship_with_issues` 下可用。对没通过的图（没有同步过的图像模型图 / 有效复核 needs_fix /
  已带问题接受过的）在存档尝试里按 `attempt_score`（`text_verbatim=yes` +1、`values ∈ {ok, n/a}` +1、`edges=k/N` 加 k/N，`n/a` 记 1）
  挑一张，同分取较晚的；`--accept-attempt` 人工指定（覆盖自动，理由至少 5 字）。装进 `figures/out`（PDF 按栏宽包），manifest 条目
  `accepted_with_issues: true` / `accepted_attempt` / `accepted_score`（不进复核指纹），决定写 `figures/accepted_with_issues.json`
  （`choice: auto|manual`、分数、理由）。按 W12 原口径带问题接受的图不算已有产物、`--go` 不用 `--redraw` 就接着重试——W12-b 起这只在
  strict 下成立；ship_with_issues 下接受图算已有产物、不自动重画（见下 W12-b）。`--placeholder` 不覆盖它。
- 闸：`check_figure_style` 对接受图记缺口 `figure_known_issues:<图名>`（strict 下 block）；`review_figures --check` 在 ship_with_issues 下
  把接受图的有效 needs_fix 改记同名缺口；S6 构建器 `build_figure_issue_report.py` 写图问题清单。

| rule（W12） | 级别 | 什么意思 |
|---|---|---|
| `ship_policy_strict` | block | `figure_ship_policy` 是 strict（缺省）时用了 `--accept-best` / `--accept-attempt` |
| `accept_best_needs_image_model` | block | `figure_mode` 不是 image_model 时用了 `--accept-best`（存档只来自图像模型出图） |
| `accept_best_no_attempt` | block | 要接受的图没有与自检史对得上的存档 PNG（该图不装，其余照装）——先 `--go` 或 `--import-attempts` |
| `accept_attempt_invalid` | block | `--accept-attempt` / `--reason` 写错（格式、图不在规格或不在这次目标里、没有第 k 次存档、缺理由或不足 5 字、没配 `--accept-best`）——什么都不改 |
| `attempt_import_invalid` | block | `--import-attempts` 的 TSV 某行不合格（列不够、图不在规格、序号越界、文件不在或不是合格 PNG、已有不同的存档）——该行不导 |

W12-b（「图出一次就行」；用户 2026-09-29「图出一次就行，把问题反馈到 md 一起出就行」；计划 W12 §W12-b）：只在图像模型模式 +
`figure_ship_policy = ship_with_issues` 下——

- `--go`（与 `--dry-run` / `--taskbook`）只画**完全没有产物**的图（没有同步图、也没有带问题接受的图；`_has_products(accepted_counts=True)`）。
  已同步（哪怕复核 needs_fix）或已带问题接受的图**不自动重画**——没有 W11-b 的自动重试、不挑 N 选 1；`--redraw <图名>` 是唯一的重画办法
  （照旧计重画预算与图像尝试预算，任务书 / 提示词照旧带上一次的自检问题）。另一模式画的图、占位图不是图像模型产物，照旧会画（W11 口径）。
- 单次出图之后，交的 PNG 合格（`image_png_refusal(archivable=True)`：交了、是合格 PNG、无绘图程序标记、不是符号链接）但自检没过
  （`image_selfcheck_failed`）或缺合格自检行（`draw_selfcheck_missing`）的图**自动带问题接受**：这条 finding 降为 gap（另记缺口
  `figure_known_issues:<图名>`）；存档之后用 `--accept-best` 的同一套装法（`install_accepted`）把**这一次**装进稿件——manifest
  `accepted_with_issues: true` / `accepted_attempt` / `accepted_score`；`figures/accepted_with_issues.json` 记 `choice: auto`、
  `reason`「单次出图（ship_with_issues）：自检问题写入图问题清单」、`via: go`（`accept_single_attempts`）。自检史里这一条照旧
  `synced: false`，带未过字段与控制器判定——S6 图问题清单照录。`draw_record.json` 另记 `accepted`。
- PNG 缺 / 不合格 / 带绘图程序标记的图不接受：原 finding 照报，自检 finding 仍是 block，该图没有产物（清单里是「缺图」），下一次 `--go` 照画。
  整批作废的情况（调用失败、证据被改、工作区出现代码）也不接受。
- strict（缺省）与脚本模式不变（脚本模式与 `--placeholder` 不读出件策略）；`--accept-best` / `--accept-attempt` 照旧，是做过重试的项目的可选工具。

| rule（W12-b，ship_with_issues + image_model） | 级别 | 什么意思 |
|---|---|---|
| `image_selfcheck_failed` / `draw_selfcheck_missing` | gap | 交的 PNG 合格：单次出图带问题接受（缺口 `figure_known_issues:<图名>`，review 1 / submission 2）；PNG 不合格时仍是 block |
| `accept_best_no_attempt` | block | 要接受的这一次没有与自检史对得上的存档（不应出现）——该图不同步 |
"""
from __future__ import annotations

import argparse
import dataclasses
import inspect
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths, store  # noqa: E402
from core.paths import project_paths  # noqa: E402
from core.protocol import Finding, Gap, GateResult, run_gate_main  # noqa: E402
from figure_kit import image_model as IM  # noqa: E402
from figure_kit import plot_data  # noqa: E402
from figure_kit import review as FR  # noqa: E402
from figure_kit import schematic_spec as SS  # noqa: E402
from figure_kit.manifest import Manifest, ManifestEntry, PlotData, ScriptRef, DataFile  # noqa: E402
from figure_kit.spec import (  # noqa: E402
    CONTRACT_PATH,
    SpecError,
    load_profile,
    read_json,
    sha256_bytes,
    sha256_file,
    spec_row_sha,
    spec_rows,
)

LIB_DIR: Path = Path(__file__).resolve().parents[1]
REDRAW_BUDGET = 4
SCRIPT_NAME = "make_figures.py"
TASKBOOK_NAME = "任务书.md"
DEFAULT_REPRO_TIMEOUT = 600
REVIEW_HEADING = "#### 复核意见（上一版；必须逐条解决，不解决的要在回复里说明理由）"
STALE_REVIEW_HEADING = "#### 复核意见（记录因规格改动失效，图未变，意见仍适用）"
POLISH_HEADING = "#### 打磨清单（上一版 pass 的 minor 意见；顺手处理）"
SELFCHECK_HEADING = "## 自检（脚本跑通之后、交图之前必做；控制器按最终消息里的 SELFCHECK 行核对）"
#: W11-b：图像模型模式下，最近一次尝试没同步的目标图带这一段（上一次 Codex 自检的字段与说明原文）。
RETRY_HEADING = "#### 上一次生成未通过（Codex 自检）——本次必须避免"
RETRY_KEEP = ("提示词的其余部分与上一次逐字相同：控制器写的正文不改写、不删减、不自行补充（「复核意见」/「打磨清单」要求追加的 "
              "AVOID / POLISH 段照旧追加在最后），只针对上列问题重新生成。")
#: `--batch` 缺省：一次 Codex 调用画几张（W9-3；首轮一次 10 张太多，Codex 不看自己的图）。
DEFAULT_BATCH = 3
#: 画像读不到时的刊载宽度（TII：单栏 3.5 in、双栏 7.16 in；契约 §二）。
NOMINAL_WIDTH_IN = {"single": 3.5, "double": 7.16}


# ——————————————————————————— 路径 ———————————————————————————

def figure_paths(root: Path) -> dict[str, Path]:
    P = project_paths(root)
    fig = P["figures"]
    work = fig / "work"
    return {
        "figures": fig,
        "spec": fig / "figure_spec.json",
        "manifest": fig / "figure_manifest.json",
        "src": fig / "src",
        "out": fig / "out",
        "gray": fig / "out" / "_gray",
        "redraw": fig / "redraw_count.json",
        "work": work,
        "work_src": work / "src",
        "work_out": work / "out",
        "work_evidence": work / "evidence" / "data",
        "work_spec": work / "figure_spec.json",
        "work_profile": work / "profile.json",
        "taskbook": work / TASKBOOK_NAME,
        "draw_record": work / "draw_record.json",
        "selfcheck_history": fig / "selfcheck_history.json",
        "attempts": fig / "attempts",
        "accepted": fig / "accepted_with_issues.json",
        "work_prompts": work / "prompts",
        "image_prompts": fig / "src" / "image_prompts",
        "style_reference": fig / "style_reference",
        "reviews": P["ledger_dir"] / "reviews",
        "evidence_data": P["evidence_data"],
        "evidence": P["evidence"],
    }


# ——————————————————————————— 只读副本与摘要 ———————————————————————————

def _make_writable(p: Path) -> None:
    if not p.exists():
        return
    for dirpath, dirnames, filenames in os.walk(p):
        os.chmod(dirpath, 0o755)
        for f in filenames:
            fp = Path(dirpath) / f
            if not fp.is_symlink():
                os.chmod(fp, 0o644)


def rmtree_force(p: Path) -> None:
    if p.exists():
        _make_writable(p)
        shutil.rmtree(p)


def _make_readonly(p: Path) -> None:
    for dirpath, dirnames, filenames in os.walk(p, topdown=False):
        for f in filenames:
            os.chmod(Path(dirpath) / f, 0o444)
        os.chmod(dirpath, 0o555)


def copy_readonly(src: Path, dst: Path) -> None:
    """`src` 目录 → `dst` 只读副本（文件 0444、目录 0555，即 chmod a-w）。"""
    rmtree_force(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst)
    else:
        dst.mkdir(parents=True)
    _make_readonly(dst)


def _copy_file_readonly(src: Path, dst: Path) -> None:
    if dst.exists():
        os.chmod(dst, 0o644)
        dst.unlink()
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    os.chmod(dst, 0o444)


def resolved_spec_doc(root: Path, spec_doc: dict) -> dict:
    """规格 → 工作区规格（示意图占位按当前事实表 / 台账替换）。解析不了 → `ValueError`（先过 check_figure_spec）。"""
    doc, errors = SS.workspace_spec_doc(spec_doc, SS.load_sources(root))
    if errors:
        lines = "；".join(f"{name}: {e.token} —— {e.message}" for name, e in errors[:6])
        raise ValueError(f"示意图占位解析不了（先跑 check_figure_spec.py 修规格）：{lines}")
    return doc


def write_workspace_spec(root: Path, src: Path, dst: Path) -> None:
    """工作区 / 复现目录的规格只读副本：有示意图占位 → 写替换后的 JSON；没有 → 逐字节复制原件。"""
    spec_doc = read_json(src, what="图规格 figures/figure_spec.json ")
    if not any(SS.has_placeholders(r) for r in spec_doc.get("figures") or [] if isinstance(r, dict)):
        _copy_file_readonly(src, dst)
        return
    doc = resolved_spec_doc(root, spec_doc)
    if dst.exists():
        os.chmod(dst, 0o644)
        dst.unlink()
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(dst, 0o444)


def style_references(fp: dict[str, Path]) -> list[Path]:
    """`figures/style_reference/*.png`（版式参考图，按名排序）。"""
    d = fp.get("style_reference")
    return sorted(p for p in d.glob("*.png") if p.is_file()) if d is not None and d.is_dir() else []


def tree_digest(p: Path) -> dict[str, str]:
    """目录下每个文件的 sha256（相对路径 → 摘要）；单个文件给 `{名: 摘要}`；不存在给 `{}`。"""
    if p.is_file():
        return {p.name: sha256_file(p)}
    if not p.is_dir():
        return {}
    return {str(f.relative_to(p)): sha256_file(f) for f in sorted(p.rglob("*")) if f.is_file()}


def workspace_inputs_digest(fp: dict[str, Path]) -> dict[str, dict[str, str]]:
    return {
        "evidence/data": tree_digest(fp["work_evidence"]),
        "figure_spec.json": tree_digest(fp["work_spec"]),
        "profile.json": tree_digest(fp["work_profile"]),
    }


# ——————————————————————————— 目标图 ———————————————————————————

def _has_products(fp: dict[str, Path], name: str, manifest: Manifest | None, *,
                  placeholder_counts: bool = False, mode: str | None = None, accepted_counts: bool = False) -> bool:
    """有 manifest 条目且 pdf/png 都在。占位图（计划 §13）默认**不算**产物：`--go` 不用 `--redraw`
    （也就不计重画预算）就会把它们换成真图；只有 `--placeholder` 自己把占位当已有产物。

    W11：给了 `mode`（项目的 `figure_mode`）时，**另一种模式**画的图也不算产物（条目 `render` 缺省 = script）——
    切换模式后不用 `--redraw`、不耗重画预算就会按新模式重画（与占位图同口径）。

    W12-b：`accepted_counts=True`（图像模型模式 + `figure_ship_policy: ship_with_issues`，「图出一次就行」）时带问题接受的图
    **算**已有产物——`--go` 不再自动重画它，只有 `--redraw <图名>` 重画。"""
    entry = {e.name: e for e in manifest.figures}.get(name) if manifest is not None else None
    if entry is None or (entry.placeholder and not placeholder_counts):
        return False
    if mode is not None and not entry.placeholder and (entry.render or IM.DEFAULT_FIGURE_MODE) != mode:
        return False
    if entry.accepted_with_issues and not placeholder_counts and not accepted_counts:
        # W12（strict 口径）：带已知问题接受的图不算通过的产物——`--go` 不用 `--redraw` 就接着重试（只受图像尝试预算管）；
        # 占位图照旧不许覆盖它（`--placeholder` 把它当已有产物）
        return False
    return (fp["out"] / f"{name}.pdf").is_file() and (fp["out"] / f"{name}.png").is_file()


def _read_manifest(path: Path) -> Manifest | None:
    if not path.is_file():
        return None
    try:
        return Manifest.from_json(json.loads(path.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, KeyError, TypeError):
        return None


def select_targets(fp: dict[str, Path], rows: dict[str, dict], redraw: list[str], *,
                   placeholder_counts: bool = False, mode: str | None = None, accepted_counts: bool = False) -> list[str]:
    manifest = _read_manifest(fp["manifest"])
    out = [n for n in rows if not _has_products(fp, n, manifest, placeholder_counts=placeholder_counts, mode=mode,
                                                accepted_counts=accepted_counts)]
    for n in redraw:
        if n in rows and n not in out:
            out.append(n)
    return out


def parse_only(values: list[str] | None) -> list[str] | None:
    """`--only a,b --only c` → `["a", "b", "c"]`（去空白、去重、保序）；没给 → None（不限）。"""
    if not values:
        return None
    out: list[str] = []
    for v in values:
        for n in str(v).split(","):
            n = n.strip()
            if n and n not in out:
                out.append(n)
    return out


def plan_batches(targets: list[str], size: int) -> list[list[str]]:
    """目标按顺序切成连续的批，每批至多 `size` 张（W9-3 `--batch`）。"""
    if isinstance(size, bool) or not isinstance(size, int) or size < 1:
        raise ValueError(f"--batch 必须是正整数，得到 {size!r}")
    return [list(targets[i:i + size]) for i in range(0, len(targets), size)]


# ——————————————————————————— 任务书 ———————————————————————————

def _api_summary() -> str:
    from figure_kit import charts, save, schematic, sci_style

    items = [
        (sci_style, "apply"), (sci_style, "tint"), (charts, "panels"), (charts, "line"), (charts, "grouped_bar"),
        (charts, "stacked_barh"), (charts, "heatmap"), (charts, "error_band"), (charts, "shared_legend"),
        (charts, "direct_labels"), (charts, "stem"), (charts, "reference_line"), (charts, "shade_window"),
        (schematic, "canvas"), (schematic, "panel"), (schematic, "box"), (schematic, "arrow"), (schematic, "elbow"),
        (schematic, "sum_node"), (schematic, "matrix_glyph"), (schematic, "sparkline"), (schematic, "timeline"),
        (schematic, "checklist"), (schematic, "config_table"), (schematic, "dimension"),
        (schematic, "spec_node"), (schematic, "spec_edge"), (schematic, "spec_glyph"),
        (schematic, "node_from_spec"), (schematic, "panel_from_spec"),
        (plot_data, "load_transformed"), (plot_data, "spec_series"), (save, "save"),
    ]
    lines = []
    for mod, fn in items:
        f = getattr(mod, fn)
        doc = (inspect.getdoc(f) or "").strip()
        lines.append(f"- `{mod.__name__.split('.')[-1]}.{fn}{inspect.signature(f)}`\n\n  " + doc.replace("\n", "\n  "))
    return "\n\n".join(lines)


SKELETON = '''```python
#!/usr/bin/env python3
from __future__ import annotations
import json
from pathlib import Path
from figure_kit import charts, plot_data, save, sci_style

ROOT = Path(__file__).resolve().parents[1]          # 工作区根
SPEC = json.loads((ROOT / "figure_spec.json").read_text(encoding="utf-8"))
PROFILE = json.loads((ROOT / "profile.json").read_text(encoding="utf-8"))
EVID = ROOT / "evidence"
OUT = ROOT / "out"
ROWS = {r["name"]: r for r in SPEC["figures"]}

def draw_example(row):
    sci_style.apply(PROFILE, row["style_overrides"])          # 每张图画前调一次
    df = plot_data.load_transformed(row, EVID)                # 已按 transform 处理
    series, names = plot_data.spec_series(row)                # {角色: 列}, {角色: 系列名}
    fig, ax = charts.panels(1, 1, width=row["width"])
    charts.line(ax, df, row["data"][0]["columns"][0], series, names=names, xlabel="…", ylabel="… (单位)")
    save.save(fig, OUT, row["name"], row, [EVID / d["file"] for d in row["data"]], None)

if __name__ == "__main__":
    draw_example(ROWS["fig_example"])
```'''

SCHEMATIC_SKELETON = '''```python
from figure_kit import schematic as S

def draw_schematic(row):                                   # kind: schematic
    sci_style.apply(PROFILE, row["style_overrides"])
    fig, ax = S.canvas(PROFILE, width=row["width"], height_in=2.4)   # 数据坐标 = 英寸
    S.panel_from_spec(ax, row, "a", (0.05, 1.25, 3.4, 1.1))          # 面板标题逐字取规格
    S.node_from_spec(ax, row, "input", (0.2, 1.5), (0.9, 0.4))       # 节点文字逐字取规格（占位已替换）
    S.node_from_spec(ax, row, "model", (1.4, 1.5), (1.2, 0.4))
    e = S.spec_edge(row, "input", "model")
    S.arrow(ax, (1.1, 1.7), (1.4, 1.7), id="input->model", label=e.get("label"))  # 带标签的边 id = "from->to"
    save.save(fig, OUT, row["name"], row, [], None)          # 规格行原样传（含 original / resolved）
```'''


def review_feedback(fp: dict[str, Path], targets: list[str]) -> dict[str, dict]:
    """目标图里有**有效** needs_fix 复核记录的 → `{图名: 记录}`（`figure_kit.review.needs_fix_record` 的口径）。"""
    out: dict[str, dict] = {}
    for n in targets:
        rec = FR.needs_fix_record(fp["reviews"] / f"figure_{n}.json", n)
        if rec is not None:
            out[n] = rec
    return out


#: 任务书里每张目标图最多带一段上一版的意见：种类 → 段标题。
FEEDBACK_HEADINGS = {
    "review": REVIEW_HEADING,              # 有效 needs_fix（W8-C）
    "stale_review": STALE_REVIEW_HEADING,  # invalidated，只因规格行变了，needs_fix（W9-3）
    "polish": POLISH_HEADING,              # 有效 pass + minor（W9-2 polish_record）
    "stale_polish": POLISH_HEADING,        # invalidated，只因规格行变了，pass + minor（W9-3）
}


def taskbook_feedback(root: Path, fp: dict[str, Path], targets: list[str]) -> dict[str, tuple[str, dict]]:
    """目标图 → `(种类, 记录)`（一张图只有一个记录文件，至多一种）：

    - `review`：有效 needs_fix（`needs_fix_record`，W8-C）；
    - `polish`：有效 pass 且带 minor 意见（`polish_record`，W9-2）；
    - `stale_review` / `stale_polish`：`status == invalidated` 且只因该图规格行变了（`spec_only_invalidated_record`：
      PNG / PDF / manifest 条目 / 判据 / 画像 / 契约 / 结果 schema 都与复核时相同）——结论 needs_fix / pass + minor。
    """
    out: dict[str, tuple[str, dict]] = {}
    for n in targets:
        path = fp["reviews"] / f"figure_{n}.json"
        rec = FR.needs_fix_record(path, n)
        if rec is not None:
            out[n] = ("review", rec)
            continue
        rec = FR.polish_record(path, n)
        if rec is not None:
            out[n] = ("polish", rec)
            continue
        rec = FR.spec_only_invalidated_record(root, n)
        if rec is None:
            continue
        res = rec.get("result") or {}
        verdict = FR.effective_verdict(res)
        if verdict == "needs_fix":
            out[n] = ("stale_review", rec)
        elif verdict == "pass" and FR.minor_issues(res):
            out[n] = ("stale_polish", rec)
    return out


def _record_is_current(root: Path, name: str, rec: dict) -> bool | None:
    """记录指纹是否等于按盘上当前输入重算的指纹；算不出（图没画全、规格 / 画像读不了）→ None。"""
    try:
        now = FR.figure_fingerprint(root, name)
    except (OSError, ValueError, KeyError, SpecError):
        return None
    return None if now is None else now == rec.get("packet_fingerprint")


def _indent(text: str, pad: str = "   ") -> str:
    """多行 message 的续行缩进到列表项里（每行文字原样，只在行首加空格）。"""
    return text.replace("\n", "\n" + pad)


def _record_issues(res: dict, *, only_minor: bool = False) -> list[dict]:
    """`items[].issues` 在前、顶层 `issues` 在后；逐字相同的只列一次（有的复核方把同一条在两处各写一遍）。"""
    issues: list[dict] = []
    for iss in [x for it in res.get("items") or [] for x in it.get("issues") or []] + list(res.get("issues") or []):
        if only_minor and not (isinstance(iss, dict) and iss.get("severity") == "minor"):
            continue
        if iss not in issues:
            issues.append(iss)
    return issues


def _issue_lines(issues: list[dict]) -> list[str]:
    lines = []
    for i, iss in enumerate(issues, 1):
        where = f"`{iss.get('file')}`" + (f" 第 {iss.get('line')} 行" if iss.get("line") else "")
        sev = f"[severity: {iss.get('severity')}] " if iss.get("severity") else ""
        lines.append(f"{i}. [kind: {iss.get('kind')}] {sev}{where}")
        lines.append("   " + _indent(str(iss.get("message", ""))))
    return lines


def _record_line(rec: dict) -> str:
    res = rec.get("result") or {}
    rv = rec.get("reviewer") or {}
    who = " / ".join(str(x) for x in (rv.get("kind"), rv.get("label")) if x) or "未记录（历史 Codex 记录）"
    return (f"- 复核记录：`{rec.get('record_id')}`（{rec.get('when')}；复核方 {who}；结论 "
            f"{FR.effective_verdict(res)}，建议 {res.get('recommended_action')}）")


def review_section(root: Path, name: str, rec: dict, used: int, *, charged: bool, stale: bool = False) -> list[str]:
    """该图「复核意见」段（W8-C；W9-3 `stale=True` 时是「记录因规格改动失效，图未变，意见仍适用」）：
    记录 id / 复核方 / 结论、重画预算、逐条照录的问题。"""
    res = rec.get("result") or {}
    remaining = max(REDRAW_BUDGET - used, 0)
    if remaining == 0:
        budget = (f"已用 {used} / {REDRAW_BUDGET} 次，预算用尽：`--go --redraw {name}` 会被 `redraw_budget_exhausted` "
                  "拦下，转人工处理")
    elif charged:
        budget = (f"已用 {used} / {REDRAW_BUDGET} 次，剩 {remaining} 次；本次按 `--redraw` 调 Codex（`--go`）计 1 次，"
                  f"之后剩 {remaining - 1} 次" + ("——**这是最后一次自动重画**" if remaining == 1 else ""))
    else:
        budget = f"已用 {used} / {REDRAW_BUDGET} 次，剩 {remaining} 次（本次不是 `--redraw`，不计次）"
    lines = [
        STALE_REVIEW_HEADING if stale else REVIEW_HEADING,
        "",
        _record_line(rec),
        f"- 重画预算（`figures/redraw_count.json`）：{budget}",
    ]
    if stale:
        lines.append("- **这条记录已失效，但只因为该图的规格行改了**：复核之后 PNG / PDF / manifest 条目 / 判据 / 画像 / 契约"
                     "都没变，复核方看到的就是现在这张图，下面的意见仍适用。规格行的改动可能已回应其中几条——逐条对照当前"
                     "规格行，已由规格解决的在回复里注明。")
    elif _record_is_current(root, name, rec) is False:
        lines.append("- **记录已过期**：复核之后该图的规格行 / 产物 / 判据已有变动（指纹不符），下面有些问题可能已经解决——"
                     "逐条对照当前规格与图，已解决的在回复里注明。")
    lines += [
        "- 下面逐条照录复核方原文（`kind` 为判据编号 / 短名；改法写在 message 里）。每条都要解决；"
        "不解决的，在最终消息里按「记录 id + 序号」说明理由。",
        "",
    ]
    lines += _issue_lines(_record_issues(res))
    lines.append("")
    return lines


def polish_section(name: str, rec: dict, *, stale: bool = False) -> list[str]:
    """该图「打磨清单」段（W9-3）：上一版 pass 记录的 minor 意见（`figure_kit.review.minor_issues` 同口径），顺手处理。"""
    lines = [POLISH_HEADING, "", _record_line(rec)]
    if stale:
        lines.append("- 这条记录已因该图规格行改动失效（PNG / PDF / manifest 条目 / 判据 / 画像 / 契约都没变，图未变），意见仍适用。")
    lines += [
        "- 这些是 `minor`（打磨，不单独构成重画理由）：这次重画时**顺手处理**；不处理的在最终消息里一句话说明即可。"
        "打磨不许引入新的版式 lint 发现，也不许改动规格要求的内容。",
        "",
    ]
    lines += _issue_lines(_record_issues(rec.get("result") or {}, only_minor=True))
    lines.append("")
    return lines


def print_width_in(profile: dict | None, width: str) -> float:
    """规格 `width` 的刊载宽度（英寸）：画像 `column_width_in` / `double_column_width_in`，读不到按 TII（3.5 / 7.16）。"""
    key = {"single": "column_width_in", "double": "double_column_width_in"}.get(str(width))
    v = (profile or {}).get(key) if key else None
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
        return float(v)
    return NOMINAL_WIDTH_IN.get(str(width), NOMINAL_WIDTH_IN["single"])


def selfcheck_section(rows: dict[str, dict], targets: list[str], profile: dict | None) -> list[str]:
    """任务书「自检」节（W9-3，固定规则）：按刊载宽度看图、读 lint 修到零（放行只有规格作者能写）、逐图写 SELFCHECK 行。"""
    table = [f"   | {n} | {rows[n].get('width')} | {print_width_in(profile, rows[n].get('width')):g} in | `out/{n}.png` |"
             for n in targets]
    return [
        SELFCHECK_HEADING,
        "",
        "脚本跑通之后、写最终消息之前，对本批**每一张**目标图做下面三件事。控制器不采信自报：它会在干净目录重跑脚本、"
        "按复现出的 manifest 判 lint；自检行只证明你做过自检，**缺了就按调用失败处理**。",
        "",
        "1. **按刊载尺寸看图**：打开 `out/<name>.png`，按下表的刊载宽度看（PNG 是 600 dpi，不要放大到像素级找毛病）——"
        "文字有没有被线穿过、互相压住、出画幅；图例压没压数据；刻度标签挤不挤；系列在灰度下分不分得清；"
        "规格的 `allowed_conclusion` 在图上读不读得出。",
        "",
        "   | 图 | 规格 width | 刊载宽度 | 打开看 |",
        "   |---|---|---|---|",
        *table,
        "",
        "2. **读 lint，修到零**：`save()` 每画一张图就往 stdout 打 `LINT <rule> | <artists> | <图名>: <message>`（每条未放行的"
        "发现一行）和末行 `LINT-SUMMARY <图名> | findings=<n> | allowed=<m>`。每张目标图都要改到 **`findings=0`**："
        "挪文字（`xytext` 偏移、换 `ha` / `va`）、图例移出数据区、减刻度或旋转刻度标签、加高画布把脚注收进来、示意图拉开节点"
        "给边标签留位。唯一的例外是规格行 `layout_allow` 里**已经写好**的放行（打 `LINT-ALLOWED`，manifest 记理由）——"
        "放行只有**规格作者**能写：你不能改规格、不能自己加放行，也不许用缩字、删改规格文字、把文字挪出画幅之类的办法让 lint "
        "闭嘴。修不到零的照实报 findings 数并说明原因：控制器复现时这张图不会同步（`layout_lint_failed`），同批其他图照常同步。",
        "",
        "3. **最终消息逐图写自检行**：每张目标图一行，固定格式（控制器逐行解析；放在列表或代码块里都行），`findings=` 之后可接"
        " `| allowed=<m>` 和一句话说明看到了什么、改了什么：",
        "",
        "   ```text",
        *[f"   SELFCHECK {n} | viewed=yes | findings=<n> | allowed=<m> | <看到了什么、改了什么>" for n in targets],
        "   ```",
        "",
        "   `viewed=yes` 表示你确实打开了 PNG、按刊载宽度看过；`<n>` / `<m>` 填**最后一次**运行脚本时该图 `LINT-SUMMARY` 的数"
        "（整数）。本批任一目标图缺这一行、`viewed` 不是 `yes`、或 findings 不是整数 → `draw_selfcheck_missing`："
        "按调用失败处理，**整批不同步**。",
        "",
    ]


def build_taskbook(root: Path, fp: dict[str, Path], rows: dict[str, dict], targets: list[str], *,
                   redraw: list[str] | None = None, profile: dict | None = None,
                   batch: tuple[int, int] | None = None, in_run: list[str] | None = None) -> str:
    """任务书。`batch=(k, K)`：`--go` 的第 k/K 批（标题注明）；`in_run`：本次全部目标（其余图里哪些由别的批画）；
    `profile`：刊载宽度取画像栏宽（缺省按 TII 3.5 / 7.16 in）。"""
    # 2F 实测：Codex 的 workspace-write 沙箱不许写 ~/.cache/uv、也没有网络，`uv run --with-requirements`
    # 在沙箱里起不来（failed to open file …/.cache/uv/…: Operation not permitted）。所以任务书首选
    # **控制器自己的解释器**（`--go` 期间它一直在；控制器复现也用它，`run_script()`），uv 命令只留给沙箱外手跑。
    run_cmd = f"cd {fp['work']} && PYTHONPATH={LIB_DIR} MPLBACKEND=Agg {sys.executable} src/{SCRIPT_NAME}"
    manual_cmd = (
        f"cd {fp['work']} && PYTHONPATH={LIB_DIR} uv run --python 3.12 "
        f"--with-requirements {paths.HARNESS_ROOT / 'requirements.txt'} python src/{SCRIPT_NAME}"
    )
    title = "# 画图任务书（draw_figures.py 生成；工作区根 = 本文件所在目录）"
    if batch is not None and batch[1] > 1:
        title += f"——第 {batch[0]}/{batch[1]} 批：{', '.join(targets)}"
    parts = [
        title,
        "",
        "## 固定规则（违反任何一条，控制器都不会同步你的产物）",
        "",
        f"1. **只能写** `src/{SCRIPT_NAME}`（可在 `src/` 下加辅助模块）与 `out/` 下的产物。"
        "`evidence/data/`、`figure_spec.json`、`profile.json` 是只读副本，改动一个字节整次作废。",
        "2. 风格**只走** `sci_style.apply(PROFILE, 规格行[\"style_overrides\"])`；图元只走 `charts.*`；"
        "落盘只走 `save.save(fig, OUT, name, 规格行, data_files, None)`。**禁止**直接改 matplotlib rcParams"
        "（`save` 抛 `RcParamsTampered`）；**禁止**裸 `ax.plot / ax.bar` 画数据（没有系列绑定 → 闸判 "
        "`series_without_label`）。",
        "3. 数据只从 `evidence/data/` 读：用 `plot_data.load_transformed(规格行, EVID)` 取已按 transform 处理的表，"
        "不要自己再筛选 / 聚合 / 排序；系列用 `plot_data.spec_series(规格行)`。",
        "4. 尺寸只用 `charts.panels(width=规格行[\"width\"])`（画像栏宽）；产物由 `save` 写到 `out/<name>.pdf|png`。",
        "5. 脚本必须**可逐字节复现**：控制器会在干净目录用新的只读副本重跑 `src/make_figures.py`，"
        "产物 sha256 必须与你的 `out/` 完全一致（不要用随机数、当前时间、绝对路径、环境相关内容）。",
        "6. 路径以工作区为根：`ROOT = Path(__file__).resolve().parents[1]`。",
        f"7. 运行（沙箱内用这条；它就是控制器复现时用的解释器）：`{run_cmd}`。"
        f"沙箱外手跑可用 `{manual_cmd}`（沙箱里 uv 写不了缓存、没有网络，起不来）。",
        "8. 轴标签写明量与单位；不加图内标题与图号；图例文字 = 规格系列名。",
        "9. 完成后在最终消息里自报：画了哪些图、产物文件名，并按下面「自检」节**逐图**写一行 "
        "`SELFCHECK <图名> | viewed=yes | findings=<n>`（缺一张图的这一行 → 整批不同步）。控制器不采信自报，以复现与 manifest 为准；"
        "复现时有未放行版式 lint 发现的图不同步。",
        "10. 颜色只经 `sci_style`（角色色、`sci_style.tint(role)`、`INK` / `ANNOT_GRAY`），脚本里**不写色值**。",
    ]
    feedback = taskbook_feedback(root, fp, targets)
    fixes = [n for n in targets if feedback.get(n, ("",))[0] in ("review", "stale_review")]
    polish = [n for n in targets if feedback.get(n, ("",))[0] in ("polish", "stale_polish")]
    k = 11
    if fixes:
        parts.append(
            f"{k}. 下面 {', '.join(fixes)} 带「复核意见」段（上一版的独立复核结论）：**逐条解决**；不解决的，"
            "在最终消息里按「记录 id + 序号」逐条说明理由。控制器不采信自报，重画后会重新复核看图。")
        k += 1
    if polish:
        parts.append(
            f"{k}. 下面 {', '.join(polish)} 带「打磨清单」段（上一版 pass 的 minor 意见，不单独构成重画理由）：这次重画时顺手处理，"
            "不处理的在最终消息里一句话说明；打磨不许引入新的版式 lint 发现。")
    parts += [
        "",
        "## 要画的图（规格行；示意图的占位已按当前方法事实表 / 台账替换，与工作区 `figure_spec.json` 相同）",
        "",
    ]
    counts = _redraw_counts(fp) if fixes else {}
    charged = set(redraw or [])
    shown = resolved_spec_doc(root, {"figures": [rows[n] for n in targets]})["figures"]
    for n, r in zip(targets, shown):
        parts += [f"### {n}", "", "```json", json.dumps(r, ensure_ascii=False, indent=2), "```", ""]
        kind, rec = feedback.get(n, (None, None))
        if kind in ("review", "stale_review"):
            parts += review_section(root, n, rec, counts.get(n, 0), charged=n in charged, stale=kind == "stale_review")
        elif kind in ("polish", "stale_polish"):
            parts += polish_section(n, rec, stale=kind == "stale_polish")
    others = [n for n in rows if n not in targets]
    if others:
        manifest = _read_manifest(fp["manifest"])
        done = [n for n in others if _has_products(fp, n, manifest)]
        elsewhere = [n for n in others if n not in done and n in (in_run or [])]
        rest = [n for n in others if n not in done and n not in elsewhere]
        bits = ([f"已有产物 {', '.join(done)}"] if done else []) \
            + ([f"由本次的其他批次画 {', '.join(elsewhere)}（本批不必画）"] if elsewhere else []) \
            + ([f"还没有产物、本次不画 {', '.join(rest)}"] if rest else [])
        parts += [f"（规格里其余的图：{'；'.join(bits)}。脚本若也画它们，产物同样要能复现、lint 同样要零——复现时有未放行"
                  "版式 lint 发现的图一律不同步；不要为本批改坏它们的画法。）", ""]
    parts += selfcheck_section(rows, targets, profile)
    if any(rows[n].get("kind") == "schematic" for n in targets):
        parts += [
            "## 示意图（kind: schematic）",
            "",
            "1. **只用** `figure_kit.schematic` 原语拼图（`canvas` 建画布、数据坐标 = 英寸）；不画图标、渐变、阴影、立体效果。",
            "2. 节点 / 面板标题 / 边标签 / 图元文字**逐字**取规格行 `schematic`（用 `S.node_from_spec`、`S.spec_node`、"
            "`S.spec_edge`、`S.spec_glyph`）——占位已替换成方法事实 / 台账值，不要自己改写、换算或补数字；"
            "规格里没有的文字（包括不带 gid 的 `ax.text`）一律不许画（闸判 `schematic_text_mismatch`）。",
            "3. 带标签的边 id 写 `\"<from>-><to>\"`；每个节点只画一次；文字色只能是墨色 / 注释灰 / 角色色"
            "（白字、半透明 → `schematic_text_hidden`）。",
            "4. 文字放不下原语会抛 `SchematicError`（不缩字）：加大框、调布局，或回报规格文字太长。",
            "5. 规格行**原样**传给 `save.save`（它带 `original` / `resolved` 两个键，manifest 按原规格行记摘要）。",
            "",
            SCHEMATIC_SKELETON,
            "",
        ]
    refs = style_references(fp)
    if refs:
        parts += [
            "## 版式参考图",
            "",
            "下面这些 PNG 是**构图参考**（面板划分、数据流走向、留白与对齐、淡填充 + 深描边的手法）。",
            "**禁止**把它们嵌入图中、描摹其轮廓或照搬其文字 / 色值；图一律由脚本用原语矢量生成（示意图零栅格，"
            "嵌入会被 `raster_object_forbidden` 拦下）。`--go` 时它们作为图片附在本任务里。",
            "",
        ]
        parts += [f"- `{p}`" for p in refs]
        parts.append("")
    parts += ["## 脚本骨架", "", SKELETON, "", "## figure_kit API 摘要", "", _api_summary(), "",
              "## 图表风格契约（全文）", "", CONTRACT_PATH.read_text(encoding="utf-8")]
    return "\n".join(parts) + "\n"


def prepare_workspace(root: Path, fp: dict[str, Path], profile_file: Path) -> None:
    """`figures/work/{evidence/data（只读）, src, out, figure_spec.json, profile.json}`。

    `src/` 与 `out/` 保留（Codex 在已有脚本上改）；`src/make_figures.py` 缺时从 `figures/src/` 复制。
    """
    fp["work"].mkdir(parents=True, exist_ok=True)
    copy_readonly(fp["evidence_data"], fp["work_evidence"])
    os.chmod(fp["work_evidence"].parent, 0o555)
    write_workspace_spec(root, fp["spec"], fp["work_spec"])
    _copy_file_readonly(profile_file, fp["work_profile"])
    fp["work_src"].mkdir(parents=True, exist_ok=True)
    fp["work_out"].mkdir(parents=True, exist_ok=True)
    seed = fp["src"] / SCRIPT_NAME
    if not (fp["work_src"] / SCRIPT_NAME).exists() and seed.is_file():
        shutil.copyfile(seed, fp["work_src"] / SCRIPT_NAME)


def _prepare_evidence_parent(fp: dict[str, Path]) -> None:
    parent = fp["work_evidence"].parent
    if parent.exists():
        os.chmod(parent, 0o755)


# ——————————————————————————— 自检行（W9-3） ———————————————————————————

_SELFCHECK_LINE = re.compile(r"^SELFCHECK\s+(?P<name>[A-Za-z0-9_.\-]+)\s*\|(?P<rest>.*)$")
_LEAD = re.compile(r"^(?:[-*+>]\s+|\d+[.)]\s+|`+)")
SCRIPT_SELFCHECK_KEYS: tuple[str, ...] = ("viewed", "findings", "allowed")
#: W11 图像模型模式的自检字段（计划 §3）：`SELFCHECK <name> | viewed=yes | text_verbatim=<yes/no> | edges=<n>/<N> | values=<ok/bad>`。
IMAGE_SELFCHECK_KEYS: tuple[str, ...] = ("viewed", "text_verbatim", "edges", "values")
_FIELD = re.compile(r"(viewed|findings|allowed)\s*=\s*(\S*)", re.I)


def _field_re(keys: tuple[str, ...]) -> re.Pattern:
    if keys == SCRIPT_SELFCHECK_KEYS:
        return _FIELD
    return re.compile(r"(" + "|".join(re.escape(k) for k in keys) + r")\s*=\s*(\S*)", re.I)


def parse_selfcheck(text: str | None, keys: tuple[str, ...] = SCRIPT_SELFCHECK_KEYS) -> dict[str, dict[str, Any]]:
    """Codex 最终消息（`-o`）里的自检行 → `{图名: {viewed, findings, allowed, note, line}}`（同名取最后一行）。

    一行 = 去掉列表记号（`- ` / `* ` / `> ` / `1. `）与反引号后以 `SELFCHECK <图名> |` 开头；其后按 `|` 分字段：
    `viewed=…`、`findings=…`、`allowed=…`（值原样记字符串，合不合格由 `selfcheck_problems` 判），其余字段并进 `note`。
    `SELFCHECK` 不在行首的不算。W11：`keys=IMAGE_SELFCHECK_KEYS` 按图像模型的字段（`viewed / text_verbatim / edges /
    values`）解析，合不合格由 `image_selfcheck_problems` 判。"""
    field_re = _field_re(tuple(keys))
    out: dict[str, dict[str, Any]] = {}
    for raw in (text or "").splitlines():
        line = raw.strip()
        prev = None
        while prev != line:
            prev = line
            line = _LEAD.sub("", line).strip()
        line = line.rstrip("`").strip()
        m = _SELFCHECK_LINE.match(line)
        if not m:
            continue
        fields: dict[str, str] = {}
        notes: list[str] = []
        for part in m.group("rest").split("|"):
            part = part.strip().strip("`").strip()
            kv = field_re.fullmatch(part)
            if kv:
                fields[kv.group(1).lower()] = kv.group(2)
            elif part:
                notes.append(part)
        out[m.group("name")] = {**{k: fields.get(k) for k in keys}, "note": " | ".join(notes), "line": line}
    return out


def selfcheck_problems(parsed: dict[str, dict[str, Any]], targets: list[str]) -> list[str]:
    """本批每张目标图都要有合格的自检行：`viewed=yes`（大小写不计）、`findings` 是非负整数、`allowed` 有则是非负整数。
    findings 非零照收——lint 以复现为准（`layout_lint_failed`），自检行只证明做过自检。"""
    probs: list[str] = []
    for n in targets:
        e = parsed.get(n)
        if e is None:
            probs.append(f"{n}：最终消息里没有 `SELFCHECK {n} | viewed=yes | findings=<n>` 行")
        elif str(e.get("viewed") or "").lower() != "yes":
            probs.append(f"{n}：viewed={e.get('viewed')!r}（必须是 yes——打开 PNG 按刊载宽度看过）")
        elif not re.fullmatch(r"\d+", str(e.get("findings") or "")):
            probs.append(f"{n}：findings={e.get('findings')!r} 不是整数（填最后一次运行时 LINT-SUMMARY 的 findings 数）")
        elif e.get("allowed") is not None and not re.fullmatch(r"\d+", str(e.get("allowed"))):
            probs.append(f"{n}：allowed={e.get('allowed')!r} 不是整数")
    return probs


def read_reply(call: Any) -> str:
    """Codex 画图调用的最终消息（`-o` 文件，自由文本）；没有 → 空串。"""
    p = getattr(call, "result_path", None)
    if p is None:
        return ""
    try:
        return Path(p).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def lint_refusals(entries: Any, rows: dict[str, dict] | None = None) -> dict[str, list[str]]:
    """复现 manifest 条目 → 不能同步的图 `{图名: LINT 行}`（W9-3；与 S4 `layout_lint_failed` 同口径）：

    未放行的 finding（每条一行，格式同 `save()` 打的 `LINT …`）；非占位条目没有 `layout`；`layout.rules` 缺当前规则；
    给了 `rows` 时，`layout.allowed[]` 在该图当前规格 `layout_allow` 里找不到依据。占位图不判。"""
    from figure_kit import lint as L

    out: dict[str, list[str]] = {}
    for e in entries:
        if getattr(e, "placeholder", False):
            continue
        lay = getattr(e, "layout", None)
        if not isinstance(lay, dict):
            out[e.name] = [f"LINT-RECORD {e.name}: manifest 条目没有版式 lint 记录（layout）——出图没经过 save() 的 lint"]
            continue
        lines: list[str] = []
        missing = [r for r in L.RULES if r not in (lay.get("rules") or [])]
        if missing:
            lines.append(f"LINT-RECORD {e.name}: layout.rules 缺 {missing}（旧版 lint 的记录）")
        for f in lay.get("findings") or []:
            f = f if isinstance(f, dict) else {}
            lines.append(L.Finding(rule=str(f.get("rule")), artists=tuple(str(a) for a in f.get("artists") or ()),
                                   message=str(f.get("message") or ""),
                                   texts=tuple(str(t) for t in f.get("texts") or ())).line(e.name))
        if rows is not None:
            allow = list((rows.get(e.name) or {}).get("layout_allow") or [])
            for f in lay.get("allowed") or []:
                f = f if isinstance(f, dict) else {}
                if L.match_allow(str(f.get("rule")), f.get("texts") or [], allow) is None:
                    lines.append(f"LINT-ALLOWED-UNJUSTIFIED {f.get('rule')} | {e.name}: 放行在当前规格 layout_allow 里找不到依据")
        if lines:
            out[e.name] = lines
    return out


# ——————————————————————————— 复现 ———————————————————————————

def _out_digest(out_dir: Path) -> dict[str, str]:
    if not out_dir.is_dir():
        return {}
    return {p.name: sha256_file(p) for p in sorted(out_dir.iterdir())
            if p.is_file() and p.suffix.lower() in (".pdf", ".png")}


def run_script(ws: Path, *, timeout: int = DEFAULT_REPRO_TIMEOUT) -> subprocess.CompletedProcess:
    """在工作区 `ws` 跑 `src/make_figures.py`（固定环境：`SOURCE_DATE_EPOCH=0`、`MPLBACKEND=Agg`）。"""
    env = dict(os.environ)
    env.update({
        "PYTHONPATH": str(LIB_DIR),
        "SOURCE_DATE_EPOCH": "0",
        "MPLBACKEND": "Agg",
        "PYTHONHASHSEED": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    return subprocess.run(
        [sys.executable, str(ws / "src" / SCRIPT_NAME)], cwd=str(ws), env=env,
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout,
    )


def _controller_entry(root: Path, fp: dict[str, Path], row: dict, entry: ManifestEntry, script_sha: str,
                      out_digest: dict[str, str]) -> ManifestEntry:
    """复现运行的条目 → 控制器核定的条目：预期绘图数据、数据 / 脚本摘要由控制器重算。"""
    expected = plot_data.expected_series(row, fp["evidence"])
    actual = {p.series: p for p in entry.plot_data}
    rows = []
    for e in expected:
        a = actual.get(e.series)
        x = tuple(a.x) if a else ()
        y = tuple(a.y) if a else ()
        rows.append(PlotData(
            series=e.series, n_points=e.n_points, sorted_by=e.sorted_by, missing_policy=e.missing_policy,
            x=x, y=y, unit=e.unit, expected_sha256=e.sha256,
            actual_sha256=plot_data.series_sha(e.series, list(x), list(y)),
        ))
    data_files = tuple(
        DataFile(path=f"evidence/{d['file']}", sha256=sha256_file(fp["evidence"] / d["file"]))
        for d in row.get("data") or []
    )
    outputs = tuple(dataclasses.replace(o, sha256=out_digest[Path(o.path).name]) for o in entry.outputs)
    schematic = entry.schematic
    if schematic is not None:
        # 占位映射由控制器按当前事实表 / 台账重算（不采信脚本传给 save 的行）
        src = SS.load_sources(root)
        mapping, _errors = SS.resolve_tokens(SS.placeholders(row.get("schematic")), src.facts, src.ledger)
        schematic = {"texts": list(schematic.get("texts", [])), "resolved": mapping}
    return dataclasses.replace(
        entry,
        schematic=schematic,
        spec_sha256=spec_row_sha(row),
        data_files=data_files,
        script=ScriptRef(path=f"figures/src/{SCRIPT_NAME}", sha256=script_sha),
        outputs=outputs,
        plot_data=tuple(rows),
        created_at=datetime.now().isoformat(timespec="seconds"),
    )


def finalize(root: Path, fp: dict[str, Path], rows: dict[str, dict], targets: list[str], profile_file: Path,
             result: GateResult, *, timeout: int = DEFAULT_REPRO_TIMEOUT,
             claims: dict[str, dict[str, Any]] | None = None) -> list[str]:
    """控制器复现 + 比对 + 同步 + 写 manifest + 灰度预览。返回同步的图名（失败返回 []）。

    W9-3：复现 manifest 里有未放行版式 lint 发现的图（`lint_refusals`）**不同步**——记 `layout_lint_failed`（列出 LINT 行；
    `claims` 是 Codex 自检行，写进消息对照），其余图照常同步；一张都不剩则什么都不同步（`src/` 也不动）。"""
    script = fp["work_src"] / SCRIPT_NAME
    if not script.is_file():
        result.add(Finding(file=f"figures/work/src/{SCRIPT_NAME}", line=0, rule="draw_script_missing",
                           severity="block", message="工作区没有 src/make_figures.py：Codex 没写脚本，不同步"))
        return []
    codex_out = _out_digest(fp["work_out"])
    clean = Path(tempfile.mkdtemp(prefix="sci_fig_repro_"))
    try:
        shutil.copytree(fp["work_src"], clean / "src",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        copy_readonly(fp["evidence_data"], clean / "evidence" / "data")
        write_workspace_spec(root, fp["spec"], clean / "figure_spec.json")
        _copy_file_readonly(profile_file, clean / "profile.json")
        (clean / "out").mkdir()
        try:
            proc = run_script(clean, timeout=timeout)
        except subprocess.TimeoutExpired:
            result.add(Finding(file=f"figures/src/{SCRIPT_NAME}", line=0, rule="reproduce_failed", severity="block",
                               message=f"控制器复现运行超时（{timeout} s），不同步"))
            return []
        if proc.returncode != 0:
            tail = (proc.stderr or "").strip().splitlines()[-8:]
            result.add(Finding(file=f"figures/src/{SCRIPT_NAME}", line=0, rule="reproduce_failed", severity="block",
                               message=f"控制器复现运行退出码 {proc.returncode}，不同步：{' | '.join(tail)}"))
            return []
        repro_out = _out_digest(clean / "out")
        diffs = []
        for n in sorted(set(codex_out) | set(repro_out)):
            if codex_out.get(n) != repro_out.get(n):
                diffs.append(f"{n}（Codex {str(codex_out.get(n))[:12]} / 复现 {str(repro_out.get(n))[:12]}）")
        if diffs:
            result.add(Finding(
                file="figures/work/out", line=0, rule="reproduce_mismatch", severity="block",
                message=f"复现产物与 Codex 产物不一致（以 sha256 为准），不同步：{'；'.join(diffs[:6])}",
                extra={"diffs": diffs},
            ))
            return []
        man = _read_manifest(clean / "figure_manifest.json")
        if man is None:
            result.add(Finding(file=f"figures/src/{SCRIPT_NAME}", line=0, rule="reproduce_failed", severity="block",
                               message="复现运行没有写 figure_manifest.json（脚本没走 save.save），不同步"))
            return []
        entries: list[ManifestEntry] = []
        script_sha = sha256_file(script)
        ok = True
        for e in man.figures:
            row = rows.get(e.name)
            if row is None:
                result.add(Finding(file="figures/figure_spec.json", line=0, rule="draw_unplanned_figure",
                                   severity="block", message=f"脚本画了规格里没有的图 {e.name}，不同步",
                                   extra={"figure": e.name}))
                ok = False
                continue
            if e.spec_sha256 != spec_row_sha(row):
                result.add(Finding(file="figures/figure_spec.json", line=0, rule="spec_row_substituted",
                                   severity="block",
                                   message=f"{e.name}：脚本传给 save() 的规格行与规格真源不符，不同步",
                                   extra={"figure": e.name}))
                ok = False
                continue
            entries.append(_controller_entry(root, fp, row, e, script_sha, repro_out))
        attempted = {e.name for e in man.figures}
        missing = [n for n in targets if n not in attempted]
        if missing:
            result.add(Finding(file="figures/work/out", line=0, rule="targets_not_drawn", severity="block",
                               message=f"任务书要求的图没有产出：{missing}，不同步", extra={"figures": missing}))
            ok = False
        if not ok:
            return []
        # —— 版式 lint（W9-3）：有未放行发现的图不同步，同批其他图照常 ——
        refused = lint_refusals(entries, rows)
        for name, lines in refused.items():
            claim = (claims or {}).get(name)
            said = f"（Codex 自检行报 findings={claim.get('findings')}）" if claim else ""
            result.add(Finding(
                file="figures/work/out", line=0, rule="layout_lint_failed", severity="block",
                message=(f"{name}：复现产物有 {len(lines)} 条未放行的版式 lint 问题{said}，该图不同步——改到 findings=0，"
                         f"确有理由的个例由规格作者在 layout_allow 写理由放行：" + "；".join(lines[:12])
                         + ("；……" if len(lines) > 12 else "")),
                extra={"figure": name, "target": name in targets, "lint": lines},
            ))
        entries = [e for e in entries if e.name not in refused]
        if not entries:
            return []
        drawn = {e.name for e in entries}
        # —— 同步（只在全部核过之后）——
        fp["src"].mkdir(parents=True, exist_ok=True)
        for f in sorted(fp["work_src"].rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
                dst = fp["src"] / f.relative_to(fp["work_src"])
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, dst)
        fp["out"].mkdir(parents=True, exist_ok=True)
        for n in repro_out:
            if Path(n).stem not in refused:
                shutil.copyfile(clean / "out" / n, fp["out"] / n)
        from figure_kit.save import write_manifest_entries
        from pdf_kit.grayscale import render_gray_preview

        write_manifest_entries(fp["manifest"], entries, lock_root=root)
        for e in entries:
            render_gray_preview(fp["out"] / f"{e.name}.pdf", fp["gray"] / f"{e.name}.png")
        return sorted(drawn)
    finally:
        rmtree_force(clean)


# ——————————————————————————— 重画预算 ———————————————————————————

def _redraw_counts(fp: dict[str, Path]) -> dict[str, int]:
    p = fp["redraw"]
    if not p.is_file():
        return {}
    doc = json.loads(p.read_text(encoding="utf-8"))
    return {n: int((v or {}).get("count", 0)) for n, v in (doc.get("figures") or {}).items()}


def redraws_exhausted(fp: dict[str, Path], names: list[str], result: GateResult) -> bool:
    """调用前查预算：任一 `--redraw` 图已重画 4 次 → block `redraw_budget_exhausted`（整次不画）。"""
    counts = _redraw_counts(fp)
    exhausted = [n for n in names if counts.get(n, 0) >= REDRAW_BUDGET]
    for n in exhausted:
        result.add(Finding(file="figures/redraw_count.json", line=0, rule="redraw_budget_exhausted",
                           severity="block",
                           message=f"{n} 已重画 {REDRAW_BUDGET} 次（预算用尽）：转人工处理，不再自动重画",
                           extra={"figure": n}))
    return bool(exhausted)


def charge_redraws(root: Path, fp: dict[str, Path], names: list[str]) -> None:
    """Codex 画图调用真的起过之后（不论成败）在项目锁里给每个 `--redraw` 图记一次。"""

    def bump(doc: Any) -> Any:
        doc = dict(doc or {"version": 1, "budget": REDRAW_BUDGET, "figures": {}})
        figs = dict(doc.get("figures") or {})
        now = datetime.now().isoformat(timespec="seconds")
        for n in names:
            cur = dict(figs.get(n) or {"count": 0, "history": []})
            cur["count"] = int(cur.get("count", 0)) + 1
            cur["history"] = list(cur.get("history") or []) + [now]
            figs[n] = cur
        doc["figures"] = figs
        doc["budget"] = REDRAW_BUDGET
        return doc

    store.locked_update(fp["redraw"], bump, root=root, default=None)


# ——————————————————————————— 图像模型模式（W11） ———————————————————————————

IMAGE_SELFCHECK_HEADING = "## 自检（出图之后、交图之前必做；控制器按最终消息里的 SELFCHECK 行核对）"
IMAGE_RULE_TOOL = ("**只用 Codex 内置的 `image_gen` 工具出图**，每张目标图调用一次：把该图「提示词」代码块的全文原样交给 "
                   "image_gen（不改写、不删减、不翻译；带「复核意见」/「打磨清单」段的图见下面的附加条）。不要一次出多个变体再挑，"
                   "也不要为「修一点」反复生成。")
IMAGE_RULE_NO_CODE = ("**禁止写或运行任何绘图代码**：不用 Python / matplotlib / PIL / SVG / TikZ / HTML canvas / gnuplot 或任何"
                      "脚本、程序去生成、修改、拼接或后期处理图像（缩放、裁剪、加字、转格式、重新编码都不行）；也不用 imagegen 技能"
                      "的 CLI 回退（`scripts/image_gen.py`）。复制文件用 `cp`。工作区里出现新的代码文件（`.py` / `.svg` / `.tex` / "
                      "`.js` / `.html` / `.sh` …）→ 整批不同步；PNG 带绘图程序的 Software 标记（如 Matplotlib）→ 该图不同步"
                      "（`image_model_code_found`）。")


def _image_template(n: str, row: dict) -> str:
    """该图的 SELFCHECK 模板行（任务书「自检」节；假 Codex 也按它认本批目标）。"""
    if row.get("kind") == "schematic":
        return f"SELFCHECK {n} | viewed=yes | text_verbatim=<yes/no> | edges=<n>/{IM.edge_count(row)} | values=n/a"
    return f"SELFCHECK {n} | viewed=yes | text_verbatim=<yes/no> | edges=n/a | values=<ok/bad>"


def image_selfcheck_problems(parsed: dict[str, dict[str, Any]], targets: list[str],
                             rows: dict[str, dict]) -> tuple[dict[str, str], dict[str, str]]:
    """图像模型模式的自检行（计划 §3）→ `(缺 / 不合格式 {图名: 原因}, 自报不符 {图名: 原因})`，**逐图**。

    - 缺行、`viewed` 不是 yes、`text_verbatim` 不是 yes/no、示意图 `edges` 不是 `<n>/<N>`、数据图 `values` 不是 ok/bad
      → 第一类（`draw_selfcheck_missing`）；
    - `text_verbatim=no`、示意图 `edges` 的 n 或 N 不等于规格边数、数据图 `values=bad`、示意图 `values=bad`
      → 第二类（`image_selfcheck_failed`）。两类都是**该图**不同步，同批其他图照常。"""
    missing: dict[str, str] = {}
    failed: dict[str, str] = {}
    for n in targets:
        e = parsed.get(n)
        row = rows.get(n) or {}
        schematic = row.get("kind") == "schematic"
        if e is None:
            missing[n] = f"{n}：最终消息里没有 `{_image_template(n, row)}` 这样的自检行"
            continue
        if str(e.get("viewed") or "").lower() != "yes":
            missing[n] = f"{n}：viewed={e.get('viewed')!r}（必须是 yes——打开 out/{n}.png 按刊载宽度看过）"
            continue
        tv = str(e.get("text_verbatim") or "").lower()
        if tv not in ("yes", "no"):
            missing[n] = f"{n}：text_verbatim={e.get('text_verbatim')!r} 不是 yes / no"
            continue
        vals = str(e.get("values") or ("n/a" if schematic else "")).lower()
        reasons: list[str] = []
        if schematic:
            m = re.fullmatch(r"(\d+)/(\d+)", str(e.get("edges") or ""))
            if not m:
                missing[n] = f"{n}：edges={e.get('edges')!r} 不是 <n>/<N>（画对的边数 / 规格边数）"
                continue
            if vals not in ("n/a", "na", "ok", "bad"):
                missing[n] = f"{n}：values={e.get('values')!r}（示意图写 n/a）"
                continue
            got, total, want = int(m.group(1)), int(m.group(2)), IM.edge_count(row)
            if total != want:
                reasons.append(f"edges={got}/{total}：分母应是规格的边数 {want}")
            elif got != want:
                reasons.append(f"edges={got}/{total}：与边清单一致的箭头只有 {got} 条（规格 {want} 条）")
            if vals == "bad":
                reasons.append("values=bad")
        else:
            if vals not in ("ok", "bad"):
                missing[n] = f"{n}：values={e.get('values')!r} 不是 ok / bad"
                continue
            if vals == "bad":
                reasons.append("values=bad（Codex 自报图里的数值与数据表不符）")
        if tv == "no":
            reasons.insert(0, "text_verbatim=no（Codex 自报图里有文字与提示词不逐字一致）")
        if reasons:
            failed[n] = "；".join(reasons)
    return missing, failed


# ——————————————————————————— 图像模型：逐图尝试历史（W11-b） ———————————————————————————

def image_failed_fields(claim: dict[str, Any] | None, row: dict | None = None) -> list[str]:
    """自检行里未过的字段名（口径同 `image_selfcheck_problems`，缺行 / 格式不对也算该字段未过）：

    `viewed` 不是 yes；`text_verbatim` 不是 yes；示意图 `edges` 不是 `<n>/<N>` 或 n、N 不等于规格边数（没给 `row` 时只看
    n ≠ N）；数据图 `values` 不是 ok、示意图 `values` 不是 n/a / ok。没有自检行 → `["selfcheck_line"]`。"""
    if claim is None:
        return ["selfcheck_line"]
    out: list[str] = []
    if str(claim.get("viewed") or "").lower() != "yes":
        out.append("viewed")
    if str(claim.get("text_verbatim") or "").lower() != "yes":
        out.append("text_verbatim")
    schematic = (row or {}).get("kind") == "schematic" if row is not None else \
        str(claim.get("edges") or "").lower() not in ("n/a", "na", "")
    vals = str(claim.get("values") or ("n/a" if schematic else "")).lower()
    if schematic:
        m = re.fullmatch(r"(\d+)/(\d+)", str(claim.get("edges") or ""))
        want = IM.edge_count(row) if row is not None else (int(m.group(2)) if m else None)
        if not m or int(m.group(1)) != want or int(m.group(2)) != want:
            out.append("edges")
        if vals not in ("n/a", "na", "ok"):
            out.append("values")
    elif vals != "ok":
        out.append("values")
    return out


def _call_id_from_path(result_path: Any) -> str | None:
    """`台账/codex/<call_id>/attempt_<n>/result.json` → `<call_id>`（同 `_call_id`，给 `CallResult.to_json()` 的字符串用）。"""
    if not result_path:
        return None
    p = Path(str(result_path))
    return p.parent.parent.name if p.parent.name.startswith("attempt_") else None


def read_selfcheck_history(fp: dict[str, Path]) -> dict[str, list[dict]]:
    """`figures/selfcheck_history.json` → `{图名: [尝试, …]}`（没有 → `{}`）。坏 JSON / 形状不对 → `ValueError`（执行错误）。"""
    p = fp["selfcheck_history"]
    if not p.is_file():
        return {}
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"figures/selfcheck_history.json 读不了（{exc}）——修好或挪走再跑（它是图像尝试预算的依据，不要随手删）") from exc
    if not isinstance(doc, dict) or not all(isinstance(v, list) for v in doc.values()):
        raise ValueError("figures/selfcheck_history.json 的形状不对：应是 {图名: [尝试, …]}（selfcheck_history.schema.json）")
    return {str(k): [e for e in v if isinstance(e, dict)] for k, v in doc.items()}


def _merge_history(doc: dict[str, list[dict]] | None, entries: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """把新条目追加到各图列表末尾（只追加；同一图同一 `call_id` 的已有条目不重复追加——导入旧记录时去重）。"""
    out = {k: list(v) for k, v in (doc or {}).items()}
    for n, es in entries.items():
        cur = out.setdefault(n, [])
        seen = {e.get("call_id") for e in cur if e.get("call_id")}
        for e in es:
            if e.get("call_id") and e["call_id"] in seen:
                continue
            cur.append(e)
            if e.get("call_id"):
                seen.add(e["call_id"])
    return out


def append_selfcheck_history(root: Path, fp: dict[str, Path], entries: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """在项目锁里把条目并进 `figures/selfcheck_history.json`（只追加，去重同上）。没有新条目 → 不写。"""
    entries = {n: es for n, es in entries.items() if es}
    if not entries:
        return read_selfcheck_history(fp)

    def merge(doc: Any) -> Any:
        cur = doc if isinstance(doc, dict) else {}
        new = _merge_history(cur, entries)
        return None if new == cur else new          # 全是已有的（重复导入）→ 不写

    return store.locked_update(fp["selfcheck_history"], merge, root=root, default=None)


def _record_problems(brec: dict[str, Any], n: str, rows: dict[str, dict]) -> tuple[list[str], list[str], list[str]]:
    """旧 `draw_record.json` 的一批里某张图没同步的 `(problems, rules, failed)`（只有规则名与自检行可用）。"""
    call = brec.get("call") or {}
    if call.get("outcome") != "ok":
        why = f"draw_call_failed：Codex 画图调用失败（{call.get('failure')}，rc={call.get('rc')}）"
        return [why], ["draw_call_failed"], []
    sc = brec.get("selfcheck")
    if not isinstance(sc, dict):
        rs = [r for r in brec.get("findings") or [] if r not in ("layout_lint_failed",)] or ["not_synced"]
        return [f"{r}（整批不同步；详见当时的 draw_record.json）" for r in sorted(set(rs))], sorted(set(rs)), []
    lines = sc.get("lines") or {}
    claim = lines.get(n)
    missing, failed = image_selfcheck_problems({n: claim} if claim else {}, [n], rows)
    if n in missing:
        return [missing[n]], ["draw_selfcheck_missing"], image_failed_fields(claim, rows.get(n))
    if n in failed:
        return [failed[n]], ["image_selfcheck_failed"], image_failed_fields(claim, rows.get(n))
    rs = sorted(set(brec.get("findings") or []) - {"image_selfcheck_failed", "draw_selfcheck_missing"}) or ["not_synced"]
    return [f"未同步：{', '.join(rs)}（draw_record.json 只记了规则名）"], rs, []


def draw_record_attempts(fp: dict[str, Path], rows: dict[str, dict]) -> dict[str, list[dict]]:
    """W11-b 之前（或历史没写成）的 `figures/work/draw_record.json`（image_model）→ 逐图尝试条目（`source: draw_record`）。

    只取 Codex 真起过、有 `call_id` 的批次（额度 / 鉴权失败不算尝试）；规格里已没有的图、没有提示词摘要的图跳过。
    合并时按 `(图名, call_id)` 去重，所以反复导入同一份记录不会重复计次。"""
    p = fp["draw_record"]
    if not p.is_file():
        return {}
    try:
        rec = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(rec, dict) or rec.get("mode") != IM.IMAGE_MODEL:
        return {}
    out: dict[str, list[dict]] = {}
    for brec in rec.get("batches") or []:
        call = brec.get("call") if isinstance(brec, dict) else None
        if not isinstance(call, dict) or str(call.get("failure") or "").lower() == "auth_or_quota":
            continue
        cid = _call_id_from_path(call.get("result_path"))
        shas = brec.get("prompt_sha256") or {}
        if cid is None:
            continue
        synced = set(brec.get("synced") or [])
        lines = (brec.get("selfcheck") or {}).get("lines") or {}
        for n in brec.get("targets") or []:
            if n not in rows or not re.fullmatch(r"[0-9a-f]{64}", str(shas.get(n) or "")):
                continue
            claim = lines.get(n) if isinstance(lines.get(n), dict) else None
            ok = n in synced
            probs, rls, failed = ([], [], []) if ok else _record_problems(brec, n, rows)
            out.setdefault(n, []).append({
                "when": str(brec.get("when") or rec.get("when")),
                "call_id": cid,
                "session_id": call.get("session_id"),
                "batch": brec.get("batch"),
                "prompt_sha256": shas[n],
                "synced": ok,
                "fields": {k: (claim or {}).get(k) for k in IMAGE_SELFCHECK_KEYS},
                "note": str((claim or {}).get("note") or ""),
                "line": (claim or {}).get("line"),
                "failed": failed,
                "problems": probs,
                "rules": rls,
                "source": "draw_record",
            })
    return out


def effective_selfcheck_history(fp: dict[str, Path], rows: dict[str, dict]) -> dict[str, list[dict]]:
    """历史文件 + 尚未导入的旧 `draw_record.json`（只在内存里合并；`--go` 开工前才落盘）。"""
    return _merge_history(read_selfcheck_history(fp), draw_record_attempts(fp, rows))


def retry_entry(history: dict[str, list[dict]] | None, name: str) -> dict | None:
    """该图最近一次尝试没同步 → 那一条；没有历史或最近一次同步了 → None。"""
    es = (history or {}).get(name) or []
    return es[-1] if es and es[-1].get("synced") is False else None


def _entry_failed(entry: dict, row: dict | None) -> list[str]:
    """条目里记的未过字段；没记（手写 / 旧条目）且有自检字段 → 按字段重算。"""
    if isinstance(entry.get("failed"), list):
        return [str(x) for x in entry["failed"]]
    fields = entry.get("fields") or {}
    return image_failed_fields(fields, row) if any(v is not None for v in fields.values()) else []


def retry_paragraph_for(entry: dict, row: dict | None) -> str:
    """该图提示词末尾的 `PREVIOUS ATTEMPT FAILED ON: …` 段（`figure_kit.image_model.retry_paragraph`）。"""
    return IM.retry_paragraph(entry.get("fields"), _entry_failed(entry, row), entry.get("note"), entry.get("rules"))


def _field_bits(entry: dict, row: dict | None) -> str:
    fields = entry.get("fields") or {}
    failed = set(_entry_failed(entry, row))
    bits = []
    for k in IMAGE_SELFCHECK_KEYS:
        v = fields.get(k)
        bits.append(f"{k}={'（无）' if v is None else v}" + ("（未过）" if k in failed else ""))
    return "；".join(bits)


def attempt_summary(entries: list[dict], rows: dict[str, dict], name: str) -> list[str]:
    """历史摘要（每次尝试一行）：时间、call_id、同步与否、未过字段、说明原文、控制器判定。"""
    out = []
    for i, e in enumerate(entries, 1):
        head = f"{i}) {e.get('when')} `{e.get('call_id')}`：{'已同步' if e.get('synced') else '未同步'}"
        if e.get("synced"):
            out.append(head)
            continue
        failed = _entry_failed(e, rows.get(name))
        bits = [head]
        if failed:
            fields = e.get("fields") or {}
            bits.append("未过 " + ", ".join(f if f == "selfcheck_line" else f"{f}={fields.get(f)}" for f in failed))
        if e.get("note"):
            bits.append(f"说明「{e['note']}」")
        if e.get("problems"):
            bits.append("判定：" + "；".join(str(p) for p in e["problems"][:2]))
        out.append("，".join(bits))
    return out


def attempts_exhausted(history: dict[str, list[dict]], targets: list[str], budget: int, rows: dict[str, dict],
                       result: GateResult) -> list[str]:
    """图像尝试预算（W11-b）：已尝试 ≥ 预算的目标图 → block `image_attempts_exhausted:<图名>`（附历史摘要），返回这些图名。
    每条历史都算一次尝试（同步了的也算）；额度失败不进历史，所以不算。"""
    out = []
    for n in targets:
        es = history.get(n) or []
        if len(es) < budget:
            continue
        summary = attempt_summary(es, rows, n)
        result.add(Finding(
            file="figures/selfcheck_history.json", line=0, rule=f"image_attempts_exhausted:{n}", severity="block",
            message=(f"{n}：图像尝试预算已用完（{len(es)}/{budget}，`config/paper.json.image_attempt_budget`）——不再自动重画，"
                     f"转人工（看历史里反复出现的问题：改规格 / emphasis 让提示词更好画，或调高预算后再 --go）。历史："
                     + "；".join(summary)),
            extra={"figure": n, "used": len(es), "budget": budget, "history": summary},
        ))
        out.append(n)
    return out


def retry_section(name: str, row: dict, entries: list[dict], budget: int) -> list[str]:
    """任务书里该图的「上一次生成未通过（Codex 自检）——本次必须避免」段（W11-b）：上一次的自检字段与说明**原文**、控制器判定、
    图像尝试预算，以及「提示词其余部分不变」的要求。"""
    last = entries[-1]
    used = len(entries)
    left = budget - used
    turn = f"本次是第 {used + 1} 次" + ("——**这是最后一次自动尝试**" if left == 1 else "")
    lines = [
        RETRY_HEADING,
        "",
        f"- 上一次：{last.get('when')}，Codex 调用 `{last.get('call_id')}`"
        + (f"（第 {last.get('batch')} 批）" if last.get("batch") else "")
        + f"，提示词 sha256 `{str(last.get('prompt_sha256'))[:12]}`；这张图已尝试 {used} 次"
          f"（图像尝试预算 {used}/{budget}，`figures/selfcheck_history.json`；{turn}）。",
    ]
    if last.get("line"):
        lines.append(f"- 当时的自检行（原文）：`{last['line']}`")
    fields = last.get("fields") or {}
    if any(v is not None for v in fields.values()):
        lines.append(f"- 自检字段：{_field_bits(last, row)}")
    else:
        lines.append("- 自检字段：（那一次没有合格的自检行）")
    lines.append(f"- Codex 的说明（原文）：「{last['note']}」" if last.get("note") else "- Codex 的说明：（没写）")
    probs = [str(p) for p in last.get("problems") or []]
    if probs:
        lines.append("- 控制器判定（原文）：")
        lines += [f"  {i}. {_indent(p, '     ')}" for i, p in enumerate(probs, 1)]
    prev = [e for e in entries[:-1] if e.get("synced") is False]
    if prev:
        lines.append(f"- 更早还有 {len(prev)} 次没通过：" + "；".join(attempt_summary(entries[:-1], {name: row}, name)))
    lines += [
        f"- 本次：上面的提示词末尾已由控制器追加一段 `{IM.RETRY_MARK} …`（未过的字段 + 说明原文），随提示词原样交给 image_gen。"
        f"{RETRY_KEEP}交图前按「自检」节逐项核，**尤其是上面未过的项**；照实写自检行。",
        "",
    ]
    return lines


def retry_prompts(base: dict[str, str], history: dict[str, list[dict]] | None,
                  rows: dict[str, dict]) -> dict[str, str]:
    """最近一次没同步的图：提示词正文 + `PREVIOUS ATTEMPT FAILED ON: …` 段；其余原样。"""
    out = {}
    for n, text in base.items():
        e = retry_entry(history, n)
        out[n] = IM.with_retry(text, retry_paragraph_for(e, rows.get(n))) if e is not None else text
    return out


def image_attempt_entries(brec: dict[str, Any], findings: list[Finding], batch: list[str],
                          rows: dict[str, dict]) -> dict[str, list[dict]]:
    """一批（Codex 真起过）之后的逐图尝试条目（`source: draw`）：自检字段 / 说明原文、同步与否、该图的 finding 原因。

    finding 归属：`extra.figure` = 这张图；`extra.by_figure` 里有这张图（缺自检行）；两者都没有 → 整批的（调用失败、证据被改、
    工作区写了代码），记到每张图。"""
    call = brec.get("call") or {}
    cid = _call_id_from_path(call.get("result_path"))
    sc = brec.get("selfcheck")
    lines = (sc or {}).get("lines") or {}
    synced = set(brec.get("synced") or [])
    shas = brec.get("prompt_sha256") or {}
    base = brec.get("base_prompt_sha256") or {}
    out: dict[str, list[dict]] = {}
    for n in batch:
        claim = lines.get(n)
        probs: list[str] = []
        rls: list[str] = []
        for f in findings:
            ex = f.extra or {}
            if ex.get("figure") is not None:
                if ex.get("figure") != n:
                    continue
                probs.append(str(ex.get("reason") or f.message))
            elif isinstance(ex.get("by_figure"), dict):
                if n not in ex["by_figure"]:
                    continue
                probs.append(str(ex["by_figure"][n]))
            else:
                probs.append(f"{f.rule}：{f.message}")
            rls.append(f.rule)
        ok = n in synced
        failed = [] if ok or sc is None else image_failed_fields(claim, rows.get(n))
        e = {
            "when": str(brec.get("when")),
            "call_id": cid,
            "session_id": call.get("session_id"),
            "batch": brec.get("batch"),
            "prompt_sha256": shas.get(n),
            "base_prompt_sha256": base.get(n),
            "synced": ok,
            "fields": {k: (claim or {}).get(k) for k in IMAGE_SELFCHECK_KEYS},
            "note": str((claim or {}).get("note") or ""),
            "line": (claim or {}).get("line"),
            "failed": failed,
            "problems": [] if ok else (probs or ["未同步（没有记到原因）"]),
            "rules": [] if ok else rls,
            "source": "draw",
        }
        out[n] = [{k: v for k, v in e.items() if not (k == "base_prompt_sha256" and v is None)}]
    return out


def image_base_prompts(root: Path, fp: dict[str, Path], rows: dict[str, dict], targets: list[str],
                       profile: dict | None) -> dict[str, str]:
    """每张目标图提示词的正文（示意图占位按当前方法事实表 / 台账替换；`figure_kit.image_model.prompt_for`）。"""
    shown = resolved_spec_doc(root, {"figures": [rows[n] for n in targets]})["figures"]
    return {n: IM.prompt_for(r, profile, fp["evidence"]) for n, r in zip(targets, shown)}


def image_prompts(root: Path, fp: dict[str, Path], rows: dict[str, dict], targets: list[str],
                  profile: dict | None, history: dict[str, list[dict]] | None = None) -> dict[str, str]:
    """每张目标图交给 image_gen 的提示词：正文（`image_base_prompts`）；W11-b：最近一次尝试没同步的图（`history`）末尾追加
    `PREVIOUS ATTEMPT FAILED ON: …` 段（`retry_prompts`），正文一字不动。"""
    return retry_prompts(image_base_prompts(root, fp, rows, targets, profile), history, rows)


def image_selfcheck_section(rows: dict[str, dict], targets: list[str], profile: dict | None, *,
                            single: bool = False) -> list[str]:
    """任务书「自检」节。`single`（W12-b：`figure_ship_policy = ship_with_issues`）时写明每张图只出这一次、报了不符的图带着问题出件。"""
    table = [f"   | {n} | {rows[n].get('kind')} | {rows[n].get('width')} | "
             f"{print_width_in(profile, rows[n].get('width')):g} in | `out/{n}.png` |" for n in targets]
    consequence = ("本项目 `figure_ship_policy` 是 `ship_with_issues`：每张图**只出这一次**、不重试——自检行缺了或报了不符的图照样"
                   "带着问题出件，自检行与说明原文写进图问题清单。" if single else "自检行缺了或报了不符，**该图**不同步。")
    report = ("   照实报：报 `text_verbatim=no`、`values=bad` 或边数不符（或缺行）的图不重画，而是带着你报的问题出件，你的说明原文会原样写进"
              "图问题清单——**说明里写清哪里不对**（哪段文字、哪条边、哪个点）。PNG 没交、不是合格 PNG 或带绘图程序标记的图不收。"
              "不要为过关报 yes / ok——复核方会逐项核。" if single else
              "   照实报：报 `text_verbatim=no`、`values=bad` 或边数不符的图不同步（`image_selfcheck_failed`），同批其他图照常；"
              "缺行、`viewed` 不是 `yes`、字段格式不对 → `draw_selfcheck_missing`（该图不同步）。不要为过关报 yes / ok——"
              "复核方会逐项核。")
    return [
        IMAGE_SELFCHECK_HEADING,
        "",
        "出图并复制到 `out/` 之后、写最终消息之前，对本批**每一张**目标图做下面三件事。控制器不采信自报：它核 PNG（存在、是 PNG、"
        "长边 ≥ 1024 px、没有绘图程序标记），复核方在新会话里看图逐字 / 逐边 / 逐值核对；" + consequence,
        "",
        "1. **按刊载尺寸看图**：打开 `out/<图名>.png`，按下表的刊载宽度看（不要放大到像素级找毛病）。",
        "",
        "   | 图 | kind | 规格 width | 刊载宽度 | 打开看 |",
        "   |---|---|---|---|---|",
        *table,
        "",
        "2. **逐项对照提示词**：",
        "   - 文字：节点 / 面板标题 / 边标签 / 图元文字 / 系列名 / 轴标签 / 刻度 / 标注，逐字对照提示词；任何一处拼错、缺字、多出"
        "提示词里没有的字 → `text_verbatim=no`；",
        "   - 示意图：数箭头，逐条对照提示词的编号边清单（方向、两端、标签）；`edges=<n>/<N>` 里 n = 与清单一致的箭头数，"
        "N = 清单条数（多画的箭头也算不一致）；",
        "   - 数据图：逐点对照提示词的表（点的位置、柱高、标值、类别顺序）；任何一点不符 → `values=bad`。",
        "",
        "3. **最终消息逐图写自检行**（固定格式，控制器逐行解析；放在列表或代码块里都行，末尾可接 `| <一句话说明>`）：",
        "",
        "   ```text",
        *[f"   {_image_template(n, rows[n])}" for n in targets],
        "   ```",
        "",
        report,
        "",
    ]


def build_image_taskbook(root: Path, fp: dict[str, Path], rows: dict[str, dict], targets: list[str], *,
                         prompts: dict[str, str], redraw: list[str] | None = None, profile: dict | None = None,
                         batch: tuple[int, int] | None = None, in_run: list[str] | None = None,
                         history: dict[str, list[dict]] | None = None, budget: int | None = None) -> str:
    """图像模型模式的任务书（W11，计划 §1–§3）：固定规则（只用 image_gen、禁止任何绘图代码、原样复制成 `out/<图名>.png`）、
    每张目标图的提示词（控制器生成，Codex 原样使用）、上一版意见、自检节、契约「图像模型模式」节。

    W11-b：`history`（`figures/selfcheck_history.json`）里最近一次尝试没同步的目标图，提示词之后加
    「上一次生成未通过（Codex 自检）——本次必须避免」段（`retry_section`；`prompts` 应已带 `PREVIOUS ATTEMPT FAILED ON` 段）。"""
    title = "# 画图任务书（图像模型模式；draw_figures.py 生成；工作区根 = 本文件所在目录）"
    if batch is not None and batch[1] > 1:
        title += f"——第 {batch[0]}/{batch[1]} 批：{', '.join(targets)}"
    parts = [
        title,
        "",
        "本项目 `config/paper.json` 的 `figure_mode` 是 `image_model`：图由图像模型按控制器写好的提示词生成位图，**不写任何绘图脚本**。",
        "",
        "## 固定规则（违反任何一条，控制器都不会同步你的产物）",
        "",
        f"1. {IMAGE_RULE_TOOL}",
        f"2. {IMAGE_RULE_NO_CODE}",
        f"3. **交图位置**：image_gen 的结果默认存在 `$CODEX_HOME/generated_images/…`；把该图的生成结果**原样复制**成 "
        f"`out/<图名>.png`（覆盖同名旧文件——本任务明确要求替换）。必须是 PNG、长边 ≥ {IM.MIN_LONG_SIDE_PX} px；控制器按栏宽"
        "把它原样包成单页 PDF（不重采样），没有也不需要复现运行。",
        "4. `evidence/data/`、`figure_spec.json`、`profile.json`、`prompts/` 是只读副本，改动一个字节整批作废（`evidence_tampered`）。"
        "除 `out/<图名>.png` 外不要在工作区写任何文件。",
        "5. **文字逐字**：图里的每段文字只能是提示词给出的文字，逐字一致；不加提示词里没有的文字（图题、图号、水印、签名都不要）。",
        "6. **数据逐点、边逐条**：数据图按提示词的表逐点画，不平滑、不插值、不补点、不改顺序；标值（若有）与表一致。"
        "示意图只画提示词列出的箭头，一条不多、一条不少。",
        "7. 完成后按下面「自检」节逐图打开 `out/<图名>.png` 核对，最终消息逐图写 SELFCHECK 行，再自报画了哪些图。",
    ]
    feedback = taskbook_feedback(root, fp, targets)
    fixes = [n for n in targets if feedback.get(n, ("",))[0] in ("review", "stale_review")]
    polish = [n for n in targets if feedback.get(n, ("",))[0] in ("polish", "stale_polish")]
    retries = [n for n in targets if retry_entry(history, n) is not None]
    if retries and budget is None:
        budget = IM.image_attempt_budget(root)
    k = 8
    if retries:
        parts.append(
            f"{k}. 下面 {', '.join(retries)} 上一次生成没通过（带「上一次生成未通过（Codex 自检）——本次必须避免」段：当时的自检字段与"
            f"说明原文）。这些图提示词末尾的 `{IM.RETRY_MARK} …` 段是控制器追加的，随提示词原样交给 image_gen；{RETRY_KEEP}"
            "交图前对上次未过的项逐项核。")
        k += 1
    if fixes:
        parts.append(
            f"{k}. 下面 {', '.join(fixes)} 带「复核意见」段（上一版的独立复核结论）：把意见要点译成英文，作为一段 "
            "`AVOID (from the previous review): …` 追加在该图提示词末尾再交给 image_gen（提示词其余部分原文不动）；"
            "最终消息里按「记录 id + 序号」说明每条是否已避免。控制器不采信自报，重画后会重新复核看图。")
        k += 1
    if polish:
        parts.append(
            f"{k}. 下面 {', '.join(polish)} 带「打磨清单」段（上一版 pass 的 minor 意见）：同样译成英文，作为 "
            "`POLISH (minor, from the previous review): …` 追加在提示词末尾；不处理的在最终消息里一句话说明。")
    parts += ["", "## 要画的图（每张：提示词原样交给 image_gen；示意图的占位已按当前方法事实表 / 台账替换）", ""]
    counts = _redraw_counts(fp) if fixes else {}
    charged = set(redraw or [])
    for n in targets:
        row = rows[n]
        parts += [f"### {n}", "",
                  f"- kind `{row.get('kind')}`，width `{row.get('width')}`（刊载宽 "
                  f"{print_width_in(profile, row.get('width')):g} in）；交图文件 `out/{n}.png`；提示词文件 `prompts/{n}.md`"
                  "（与下面代码块相同）。",
                  "", "提示词（原样交给 image_gen）：", "", "```text", prompts[n].rstrip("\n"), "```", ""]
        if n in retries:
            parts += retry_section(n, row, (history or {})[n], int(budget or IM.DEFAULT_IMAGE_ATTEMPT_BUDGET))
        kind, rec = feedback.get(n, (None, None))
        if kind in ("review", "stale_review"):
            parts += review_section(root, n, rec, counts.get(n, 0), charged=n in charged, stale=kind == "stale_review")
        elif kind in ("polish", "stale_polish"):
            parts += polish_section(n, rec, stale=kind == "stale_polish")
    others = [n for n in rows if n not in targets]
    if others:
        manifest = _read_manifest(fp["manifest"])
        done = [n for n in others if _has_products(fp, n, manifest, mode=IM.IMAGE_MODEL)]
        elsewhere = [n for n in others if n not in done and n in (in_run or [])]
        rest = [n for n in others if n not in done and n not in elsewhere]
        bits = ([f"已有产物 {', '.join(done)}"] if done else []) \
            + ([f"由本次的其他批次画 {', '.join(elsewhere)}（本批不必画）"] if elsewhere else []) \
            + ([f"本次不画 {', '.join(rest)}"] if rest else [])
        parts += [f"（规格里其余的图：{'；'.join(bits)}。本批只画上面列出的图。）", ""]
    try:
        single = IM.ship_policy(root) == IM.SHIP_WITH_ISSUES          # W12-b
    except ValueError:
        single = False
    parts += image_selfcheck_section(rows, targets, profile, single=single)
    refs = style_references(fp)
    if refs:
        parts += [
            "## 版式参考图",
            "",
            "下面这些 PNG 是早先按同一类提示词生成的**构图参考**（面板划分、数据流走向、留白）。可以把与本图对应的那张交给 "
            "image_gen 作构图参考；**凡与提示词不一致之处一律以提示词为准**（参考图常接错箭头），不要照搬其中的文字。"
            "`--go` 时它们作为图片附在本任务里。",
            "",
        ]
        parts += [f"- `{p}`" for p in refs]
        parts.append("")
    section = IM.contract_section()
    if section:
        parts += ["## 图表风格契约「图像模型模式」节（全文）", "", section]
    return "\n".join(parts) + "\n"


def prepare_image_workspace(root: Path, fp: dict[str, Path], profile_file: Path, prompts: dict[str, str]) -> None:
    """图像模型模式的工作区：`evidence/data`、`figure_spec.json`、`profile.json` 只读副本（同脚本模式），`prompts/<图名>.md`
    只读，`out/` 里本批目标的旧 PNG 先删（调用后出现的才算这次交的图）。不放 `src/make_figures.py`。"""
    fp["work"].mkdir(parents=True, exist_ok=True)
    copy_readonly(fp["evidence_data"], fp["work_evidence"])
    os.chmod(fp["work_evidence"].parent, 0o555)
    write_workspace_spec(root, fp["spec"], fp["work_spec"])
    _copy_file_readonly(profile_file, fp["work_profile"])
    fp["work_out"].mkdir(parents=True, exist_ok=True)
    for n in prompts:
        stale = fp["work_out"] / f"{n}.png"
        if stale.exists() or stale.is_symlink():
            stale.unlink()
    rmtree_force(fp["work_prompts"])
    fp["work_prompts"].mkdir(parents=True)
    for n, text in prompts.items():
        (fp["work_prompts"] / f"{n}.md").write_text(text, encoding="utf-8")
    _make_readonly(fp["work_prompts"])


def _workspace_files(fp: dict[str, Path]) -> dict[str, str]:
    """工作区里的文件（`evidence/` 与 `prompts/` 由摘要另核，不列）→ `{相对路径: sha256}`。"""
    out: dict[str, str] = {}
    base = fp["work"]
    if not base.is_dir():
        return out
    for f in sorted(base.rglob("*")):
        rel = f.relative_to(base)
        if not f.is_file() or rel.parts[0] in ("evidence", "prompts"):
            continue
        out[rel.as_posix()] = sha256_file(f)
    return out


def code_written(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """调用前后新出现或改过的代码文件（后缀在 `IM.CODE_SUFFIXES`，或在 `__pycache__/` 里）。"""
    out = []
    for rel, digest in after.items():
        if before.get(rel) == digest:
            continue
        p = Path(rel)
        if p.suffix.lower() in IM.CODE_SUFFIXES or "__pycache__" in p.parts:
            out.append(rel)
    return out


def _call_id(call: Any) -> str | None:
    """`台账/codex/<call_id>/attempt_<n>/result.json` → `<call_id>`。"""
    p = getattr(call, "result_path", None)
    if p is None:
        return None
    p = Path(p)
    return p.parent.parent.name if p.parent.name.startswith("attempt_") else None


def image_entry(root: Path, fp: dict[str, Path], row: dict, png: Path, pdf: Path, prompt_file: Path, width_in: float,
                call: Any, claim: dict[str, Any] | None) -> ManifestEntry:
    """图像模型图的 manifest 条目（计划 §4）：产物 / 提示词摘要、预期绘图数据（没有实测）、示意图占位映射由控制器重算；
    `series` / `artists` 为空（位图没有图元可量），`layers` 记实测的栅格对象数，`reproducible: false`。"""
    from figure_kit import sci_style
    from figure_kit.manifest import Layers, OutputFile
    from figure_kit.spec import contract_version
    from pdf_kit import figure_probe

    name = str(row["name"])
    expected = plot_data.expected_series(row, fp["evidence"])
    pd = tuple(PlotData(series=e.series, n_points=e.n_points, sorted_by=e.sorted_by, missing_policy=e.missing_policy,
                        x=(), y=(), unit=e.unit, expected_sha256=e.sha256, actual_sha256=None) for e in expected)
    data_files = tuple(DataFile(path=f"evidence/{d['file']}", sha256=sha256_file(fp["evidence"] / d["file"]))
                       for d in row.get("data") or [])
    px_w, px_h = IM.png_size(png)
    dpi_int = max(1, int(round(px_w / width_in)))
    pw, ph = figure_probe.page_box_in(pdf)
    rasters = figure_probe.raster_objects(pdf)
    schematic = None
    if row.get("kind") == "schematic":
        src = SS.load_sources(root)
        mapping, _errors = SS.resolve_tokens(SS.placeholders(row.get("schematic")), src.facts, src.ledger)
        schematic = {"texts": [], "resolved": mapping}
    png_sha, pdf_sha, prompt_sha = sha256_file(png), sha256_file(pdf), sha256_file(prompt_file)
    prompt_rel = prompt_file.relative_to(root).as_posix()
    pdf_rel, png_rel = f"figures/out/{name}.pdf", f"figures/out/{name}.png"
    return ManifestEntry(
        name=name,
        kind=str(row.get("kind")),
        spec_sha256=spec_row_sha(row),
        data_files=data_files,
        script=ScriptRef(path=prompt_rel, sha256=prompt_sha),
        style_version=contract_version(),
        font_family="raster image (Times New Roman requested in the prompt)",
        base_font_pt=float(sci_style.BASE_FONT_PT),
        outputs=(
            OutputFile(path=pdf_rel, sha256=pdf_sha, width_in=round(pw, 4), height_in=round(ph, 4), format="pdf", dpi=None),
            OutputFile(path=png_rel, sha256=png_sha, width_in=round(px_w / dpi_int, 4),
                       height_in=round(px_h / dpi_int, 4), format="png", dpi=dpi_int),
        ),
        series=(),
        overrides_applied=(),
        created_at=datetime.now().isoformat(timespec="seconds"),
        plot_data=pd,
        artists=(),
        layers=Layers(raster_allowed=True, raster_objects=len(rasters), text_objects=0),
        schematic=schematic,
        render=IM.IMAGE_MODEL,
        image_model={
            "png_sha256": png_sha,
            "pdf_sha256": pdf_sha,
            "prompt_sha256": prompt_sha,
            "prompt_path": prompt_rel,
            "codex_call_id": _call_id(call),
            "codex_session_id": getattr(call, "session_id", None),
            "png_px": [px_w, px_h],
            "print_width_in": float(width_in),
            "effective_dpi": IM.effective_dpi(px_w, width_in),
            "reproducible": False,
            "selfcheck": None if claim is None else {k: claim.get(k) for k in (*IMAGE_SELFCHECK_KEYS, "note", "line")},
        },
    )


def image_png_refusal(fp: dict[str, Path], n: str, *, archivable: bool = False) -> Finding | None:
    """交的 `work/out/<图名>.png` 能不能收（`finalize_image` 与 W12-b 的单次出图接受共用）：没交 → `targets_not_drawn`；
    不是 PNG / 长边 < 1024 px / 解不了码 → `image_model_png_invalid`；带绘图程序 Software 标记 → `image_model_code_found`；
    `archivable=True`（要带问题接受：必须能存档）时符号链接也不收（`image_model_png_invalid`）。能收 → None。"""
    png = fp["work_out"] / f"{n}.png"
    if not png.is_file():
        return Finding(file=f"figures/work/out/{n}.png", line=0, rule="targets_not_drawn", severity="block",
                       message=f"{n}：没有交图（`out/{n}.png` 不存在），该图不同步",
                       extra={"figure": n, "reason": f"targets_not_drawn：没有交图（out/{n}.png 不存在）"})
    why = IM.png_problem(png)
    if why:
        return Finding(file=f"figures/work/out/{n}.png", line=0, rule="image_model_png_invalid", severity="block",
                       message=f"{n}：`out/{n}.png` {why}，该图不同步",
                       extra={"figure": n, "reason": f"image_model_png_invalid：out/{n}.png {why}"})
    sw = IM.plotting_software(png)
    if sw:
        return Finding(file=f"figures/work/out/{n}.png", line=0, rule="image_model_code_found", severity="block",
                       message=f"{n}：PNG 的文字块写着 {sw!r}——这是绘图程序画的，不是 image_gen 的出图；该图不同步",
                       extra={"figure": n, "software": sw,
                              "reason": f"image_model_code_found：PNG 带绘图程序 Software 标记 {sw!r}"})
    if archivable and png.is_symlink():
        return Finding(file=f"figures/work/out/{n}.png", line=0, rule="image_model_png_invalid", severity="block",
                       message=f"{n}：`out/{n}.png` 是符号链接（存不了档，不能带问题接受），该图不同步",
                       extra={"figure": n, "reason": f"image_model_png_invalid：out/{n}.png 是符号链接"})
    return None


def finalize_image(root: Path, fp: dict[str, Path], rows: dict[str, dict], names: list[str], profile: dict | None,
                   result: GateResult, *, prompts: dict[str, str], call: Any,
                   claims: dict[str, dict[str, Any]] | None = None) -> list[str]:
    """图像模型图的控制器落盘（计划 §4），**逐图**：`out/<图名>.png` 缺 → `targets_not_drawn`；不是 PNG / 长边 < 1024 px /
    解不了码 → `image_model_png_invalid`；带绘图程序 Software 标记 → `image_model_code_found`。过了的：PNG 原样复制到
    `figures/out/`、按栏宽包成单页 PDF、提示词存 `figures/src/image_prompts/<图名>.md`、写 manifest 条目、灰度预览。
    没有复现运行（位图无从复现）：manifest `image_model.reproducible = false`。返回同步的图名。"""
    ok: list[str] = []
    for n in names:
        refusal = image_png_refusal(fp, n)
        if refusal is not None:
            result.add(refusal)
            continue
        ok.append(n)
    if not ok:
        return []
    from figure_kit.save import write_manifest_entries
    from pdf_kit.grayscale import render_gray_preview

    fp["out"].mkdir(parents=True, exist_ok=True)
    fp["image_prompts"].mkdir(parents=True, exist_ok=True)
    entries: list[ManifestEntry] = []
    for n in ok:
        row = rows[n]
        width_in = print_width_in(profile, row.get("width"))
        png, pdf = fp["out"] / f"{n}.png", fp["out"] / f"{n}.pdf"
        shutil.copyfile(fp["work_out"] / f"{n}.png", png)
        IM.wrap_png_pdf(png, pdf, width_in)
        prompt_file = fp["image_prompts"] / f"{n}.md"
        store.atomic_write_text(prompt_file, prompts[n])
        entries.append(image_entry(root, fp, row, png, pdf, prompt_file, width_in, call, (claims or {}).get(n)))
    write_manifest_entries(fp["manifest"], entries, lock_root=root)
    for e in entries:
        render_gray_preview(fp["out"] / f"{e.name}.pdf", fp["gray"] / f"{e.name}.png")
    return sorted(ok)


def _image_prompt(taskbook: str) -> str:
    return (
        "你是画图执行者（图像模型模式）。工作区根是当前目录（figures/work）。严格按下面的任务书执行：只用你内置的 image_gen "
        "工具出图，每张目标图一次，提示词原样使用；把结果原样复制成 out/<图名>.png；不写、不跑任何绘图代码；交图前按任务书"
        "「自检」节逐图打开 PNG 逐字 / 逐边 / 逐值核对，最终消息逐图写一行自检行（格式见「自检」节），再自报画了哪些图。\n\n"
        + taskbook
    )


def run_image_batch(root: Path, fp: dict[str, Path], rows: dict[str, dict], batch: list[str], k: int, total: int, *,
                    targets: list[str], redraw: list[str], profile: dict, profile_file: Path, result: GateResult,
                    args: argparse.Namespace, reset: bool) -> tuple[dict[str, Any], str | None, GateResult | None]:
    """图像模型模式画一批（W11；`_image_batch`），之后（W11-b）把本批逐图的尝试结果追加进 `figures/selfcheck_history.json`
    （只在 Codex 真起过时：额度 / 鉴权失败、预算用完、Codex 不可用都不算尝试）。W12-b：ship_with_issues 下 `_image_batch` 列进
    `brec["accept"]` 的图（自检没过 / 缺行、PNG 合格）在存档之后由 `accept_single_attempts` 带问题接受，`brec["accepted"]` 记接受了的。"""
    before = len(result.findings)
    brec, stop, err = _image_batch(root, fp, rows, batch, k, total, targets=targets, redraw=redraw, profile=profile,
                                   profile_file=profile_file, result=result, args=args, reset=reset)
    if brec.get("attempted"):
        entries = image_attempt_entries(brec, result.findings[before:], batch, rows)
        archive_attempts(fp, entries)              # W12：交了的 PNG（同步与否）存档，条目记 attempt_png / attempt_sha256
        history = append_selfcheck_history(root, fp, entries)
        brec["history_appended"] = sorted(entries)
        if brec.get("accept"):
            # W12-b：单次出图的结果从存档装进稿件（与 --accept-best 同一套装法），决定记进 accepted_with_issues.json
            brec["accepted"] = accept_single_attempts(root, fp, rows, profile, brec["accept"], history, redraw, result)
    return brec, stop, err


def _image_batch(root: Path, fp: dict[str, Path], rows: dict[str, dict], batch: list[str], k: int, total: int, *,
                 targets: list[str], redraw: list[str], profile: dict, profile_file: Path, result: GateResult,
                 args: argparse.Namespace, reset: bool) -> tuple[dict[str, Any], str | None, GateResult | None]:
    """图像模型模式画一批（W11）：提示词 → 工作区（只读副本 + 提示词）→ 任务书子集 → 摘要 → Codex（image_gen）→ 核证据 /
    提示词未改 → 核有没有写代码（有 → 整批不同步）→ 逐图核自检行 → 逐图核 PNG、包 PDF、写 manifest、同步。
    预算 / 额度 / 重画计数的规矩与脚本模式相同（`run_batch`）。W11-b：最近一次没同步的图，提示词带
    `PREVIOUS ATTEMPT FAILED ON` 段、任务书带「上一次生成未通过」段；`brec` 记 `prompt_sha256`（实际交出的）、
    `base_prompt_sha256`（正文）、`retry_of{图名: 上一次 call_id}`，Codex 真起过则 `attempted: true`。"""
    import review_core

    brec: dict[str, Any] = {"batch": k, "of": total, "targets": list(batch),
                            "when": datetime.now().isoformat(timespec="seconds"), "workspace_reset": reset,
                            "synced": [], "lint_refused": {}}
    history = read_selfcheck_history(fp)
    base = image_base_prompts(root, fp, rows, batch, profile)
    prompts = retry_prompts(base, history, rows)
    brec["retry_of"] = {n: e.get("call_id") for n in batch if (e := retry_entry(history, n)) is not None}
    _prepare_evidence_parent(fp)
    prepare_image_workspace(root, fp, profile_file, prompts)
    charged = [n for n in redraw if n in batch]
    taskbook = build_image_taskbook(root, fp, rows, batch, prompts=prompts, redraw=charged, profile=profile,
                                    batch=(k, total), in_run=targets, history=history,
                                    budget=IM.image_attempt_budget(root))
    store.atomic_write_text(fp["taskbook"], taskbook)
    d0 = tree_digest(fp["evidence_data"])
    d1 = {**workspace_inputs_digest(fp), "prompts": tree_digest(fp["work_prompts"])}
    files_before = _workspace_files(fp)
    feedback = taskbook_feedback(root, fp, batch)
    brec["review_feedback"] = {n: r.get("record_id") for n, (kind, r) in feedback.items() if kind.endswith("review")}
    brec["polish_feedback"] = {n: r.get("record_id") for n, (kind, r) in feedback.items() if kind.endswith("polish")}
    brec["prompt_sha256"] = {n: sha256_bytes(t.encode("utf-8")) for n, t in prompts.items()}
    brec["base_prompt_sha256"] = {n: sha256_bytes(t.encode("utf-8")) for n, t in base.items()}
    t0 = time.monotonic()
    try:
        call = review_core.call("draw", _image_prompt(taskbook), cwd=fp["work"], schema=None,
                                sandbox="workspace-write", timeout=int(args.timeout), images=style_references(fp))
    except review_core.BudgetExhausted as exc:
        _gap_budget(result, exc, [n for n in targets[targets.index(batch[0]):]])
        brec["stopped"] = "review_budget_exhausted"
        return brec, "budget", None
    except review_core.CodexUnavailable as exc:
        return brec, None, GateResult.error(args.target, "codex_unavailable", f"Codex 不可用：{exc}")
    _fk = getattr(call, "failure", None)
    quota_failed = call.outcome != "ok" and str(getattr(_fk, "value", _fk) or "").lower() == "auth_or_quota"
    brec["attempted"] = not quota_failed          # W11-b：额度 / 鉴权失败 = Codex 没画，不算一次图像尝试
    if charged and not quota_failed:
        charge_redraws(root, fp, charged)
    d0_after = tree_digest(fp["evidence_data"])
    d2 = {**workspace_inputs_digest(fp), "prompts": tree_digest(fp["work_prompts"])}
    brec.update({
        "digests": {"original_before": d0, "copy_before": d1, "copy_after": d2, "original_after": d0_after},
        "call": call.to_json(),
        "elapsed_s": round(time.monotonic() - t0, 3),
        "charged": [] if quota_failed else charged,
    })
    if call.outcome != "ok":
        result.add(Finding(
            file="figures/work", line=0, rule="draw_call_failed", severity="block",
            message=f"Codex 画图调用失败（{call.failure.value if call.failure else '?'}，rc={call.rc}，"
                    f"尝试 {call.attempts} 次），不同步",
            extra={"call": call.to_json()},
        ))
        return brec, None, None
    tampered = [key for key in d1 if d1[key] != d2[key]]
    if d0 != d0_after:
        tampered.insert(0, "evidence/data（原件）")
    if tampered:
        result.add(Finding(
            file="figures/work/evidence/data", line=0, rule="evidence_tampered", severity="block",
            message=f"调用前后摘要不同：{tampered}——只读副本（证据 / 规格 / 画像 / 提示词）或原件被改，整批作废，不同步",
            extra={"changed": tampered},
        ))
        return brec, None, None
    code = code_written(files_before, _workspace_files(fp))
    if code:
        brec["code_found"] = code
        result.add(Finding(
            file="figures/work", line=0, rule="image_model_code_found", severity="block",
            message=f"图像模型模式禁止写或运行绘图代码，工作区里出现了代码文件：{', '.join(code[:8])}——整批不同步",
            extra={"files": code},
        ))
        return brec, None, None
    parsed = parse_selfcheck(read_reply(call), keys=IMAGE_SELFCHECK_KEYS)
    missing, failed = image_selfcheck_problems(parsed, batch, rows)
    brec["selfcheck"] = {"lines": {n: parsed[n] for n in batch if n in parsed},
                         "problems": list(missing.values()) + list(failed.values())}
    # W12-b：ship_with_issues 下「图出一次就行」——自检没过 / 缺自检行、但交的 PNG 合格的图，run_image_batch 存档后自动带问题接受
    accept: list[str] = []
    refused: dict[str, Finding] = {}
    if IM.ship_policy(root) == IM.SHIP_WITH_ISSUES:
        for n in batch:
            if n in missing or n in failed:
                refusal = image_png_refusal(fp, n, archivable=True)
                if refusal is None:
                    accept.append(n)
                else:
                    refused[n] = refusal
    brec["accept"] = accept
    miss_refused = {n: w for n, w in missing.items() if n not in accept}
    miss_accepted = {n: w for n, w in missing.items() if n in accept}
    if miss_refused:
        result.add(Finding(
            file="figures/work", line=0, rule="draw_selfcheck_missing", severity="block",
            message="Codex 的最终消息缺合格的逐图自检行（任务书「自检」节），这些图不同步：" + "；".join(miss_refused.values()),
            extra={"problems": list(miss_refused.values()), "figures": list(miss_refused), "by_figure": dict(miss_refused)},
        ))
    if miss_accepted:
        result.add(Finding(
            file="figures/work", line=0, rule="draw_selfcheck_missing", severity="gap",
            message=f"Codex 的最终消息缺合格的逐图自检行（任务书「自检」节）——{SINGLE_SHOT_NOTE}：" + "；".join(miss_accepted.values()),
            extra={"problems": list(miss_accepted.values()), "figures": list(miss_accepted),
                   "by_figure": dict(miss_accepted), "accepted": True},
        ))
    for n, why in failed.items():
        if n in accept:
            result.add(Finding(
                file=f"figures/work/out/{n}.png", line=0, rule="image_selfcheck_failed", severity="gap",
                message=f"{n}：Codex 自检报不符（{why}）——{SINGLE_SHOT_NOTE}",
                extra={"figure": n, "line": (parsed.get(n) or {}).get("line"), "reason": why, "accepted": True},
            ))
            continue
        result.add(Finding(
            file=f"figures/work/out/{n}.png", line=0, rule="image_selfcheck_failed", severity="block",
            message=(f"{n}：Codex 自检报不符（{why}），该图不同步——已记进 figures/selfcheck_history.json：下一次 `--go` 带着这次的"
                     f"自检问题重画（没有当前产物的图不用 `--redraw`；每次计入图像尝试预算 image_attempt_budget）"),
            extra={"figure": n, "line": (parsed.get(n) or {}).get("line"), "reason": why},
        ))
    for n in batch:
        if n in refused:
            result.add(refused[n])
    for n in accept:
        result.add_gap(known_issues_gap(n))
    todo = [n for n in batch if n not in missing and n not in failed]
    synced = finalize_image(root, fp, rows, todo, profile, result, prompts=prompts, call=call, claims=parsed) if todo else []
    brec["synced"] = synced
    if synced:
        print(f"draw_figures：{'第 %d/%d 批 ' % (k, total) if total > 1 else ''}图像模型出图已同步 {', '.join(synced)} → "
              f"figures/out（PNG + 按栏宽包的 PDF）、figures/src/image_prompts、figures/figure_manifest.json；"
              f"灰度预览 → figures/out/_gray/", file=sys.stderr)
    return brec, None, None


# ——————————————————————————— 带问题出件（W12） ———————————————————————————

#: `--accept-attempt` 的理由至少几个字（去空白后；与 `override_without_reason` / `layout_allow` 同口径）。
MIN_REASON_CHARS = 5
PROMPT_NOT_ARCHIVED = "# 提示词原文未存档（W12 之前的尝试）"
#: W12-b：ship_with_issues 下单次出图自动接受的理由（记进 accepted_with_issues.json，图问题清单照录）。
SINGLE_SHOT_REASON = "单次出图（ship_with_issues）：自检问题写入图问题清单"
SINGLE_SHOT_NOTE = ("按 figure_ship_policy=ship_with_issues 单次出图、带问题接受（不自动重画；要重画用 `--redraw <图名>`），"
                    "自检问题写入图问题清单")


def attempt_png_path(fp: dict[str, Path], name: str, k: int) -> Path:
    """该图第 k 次尝试的存档 PNG：`figures/attempts/<图名>/attempt_<k>.png`（旁边 `attempt_<k>.prompt.md` 是那次的提示词）。"""
    return fp["attempts"] / name / f"attempt_{k}.png"


def archive_attempts(fp: dict[str, Path], entries: dict[str, list[dict]]) -> None:
    """（W12）一批（Codex 真起过）之后：把每张目标图交的 `work/out/<图名>.png`（**不论同步与否**）复制到
    `figures/attempts/<图名>/attempt_<k>.png`（k = 该图历史里这一条的序号），交给 image_gen 的提示词原文复制到
    `attempt_<k>.prompt.md`，条目记 `attempt_png` / `attempt_sha256`。没交图（或交的是符号链接）→ 不存、不记。"""
    hist = read_selfcheck_history(fp)
    for n, es in entries.items():
        src = fp["work_out"] / f"{n}.png"
        k = len(hist.get(n) or []) + 1
        for e in es:
            if not src.is_file() or src.is_symlink():
                k += 1
                continue
            dst = attempt_png_path(fp, n, k)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            prompt = fp["work_prompts"] / f"{n}.md"
            if prompt.is_file():
                shutil.copyfile(prompt, dst.with_name(f"attempt_{k}.prompt.md"))
            e["attempt_png"] = dst.relative_to(fp["figures"].parent).as_posix()
            e["attempt_sha256"] = sha256_file(dst)
            k += 1


def attempt_score(fields: dict[str, Any] | None) -> tuple[float, dict[str, float]]:
    """存档尝试的自动评分（W12，只看 Codex 自检字段）：`text_verbatim=yes` +1、`values ∈ {ok, n/a}` +1、`edges=k/N` 加 k/N
    （`n/a` 记 1；没有自检行的字段记 0）。满分 3。返回 `(总分, {字段: 得分})`。"""
    f = fields or {}
    t = 1.0 if str(f.get("text_verbatim") or "").strip().lower() == "yes" else 0.0
    v = 1.0 if str(f.get("values") or "").strip().lower() in ("ok", "n/a", "na") else 0.0
    ed = str(f.get("edges") or "").strip().lower()
    m = re.fullmatch(r"(\d+)/(\d+)", ed)
    if ed in ("n/a", "na"):
        e = 1.0
    elif m:
        got, total = int(m.group(1)), int(m.group(2))
        e = min(got / total, 1.0) if total > 0 else (1.0 if got == 0 else 0.0)
    else:
        e = 0.0
    return t + v + e, {"text_verbatim": t, "values": v, "edges": e}


def attempt_candidates(root: Path, fp: dict[str, Path], name: str, entries: list[dict]) -> list[dict]:
    """该图可接受的存档尝试：历史第 k 条记了 `attempt_png`（= `figures/attempts/<图名>/attempt_<k>.png`）、文件在、sha 对得上、
    是合格 PNG（`IM.png_problem`）、不带绘图程序 Software 标记。`[{attempt, score, detail, entry, path}]`。"""
    out: list[dict] = []
    for k, e in enumerate(entries, 1):
        p = attempt_png_path(fp, name, k)
        if e.get("attempt_png") != p.relative_to(root).as_posix() or not p.is_file() or p.is_symlink():
            continue
        if e.get("attempt_sha256") != sha256_file(p) or IM.png_problem(p) or IM.plotting_software(p):
            continue
        score, detail = attempt_score(e.get("fields"))
        out.append({"attempt": k, "score": score, "detail": detail, "entry": e, "path": p})
    return out


def unpassed_figures(fp: dict[str, Path], rows: dict[str, dict], manifest: Manifest | None) -> dict[str, str]:
    """`--accept-best` 的对象（规格顺序）：没有通过的产物的图 → `{图名: 原因}`，原因 ∈ `accepted`（已带问题接受过，可重选）/
    `no_product`（没有同步过的图像模型图）/ `needs_fix`（有同步图，但有效复核记录为 needs_fix，口径同 W8-C）。照片不在内。"""
    entries = {e.name: e for e in manifest.figures} if manifest is not None else {}
    out: dict[str, str] = {}
    for n, row in rows.items():
        if row.get("kind") in IM.UNSUPPORTED_KINDS:
            continue
        e = entries.get(n)
        if e is not None and e.accepted_with_issues:
            out[n] = "accepted"
        elif not _has_products(fp, n, manifest, mode=IM.IMAGE_MODEL):
            out[n] = "no_product"
        elif FR.needs_fix_record(fp["reviews"] / f"figure_{n}.json", n) is not None:
            out[n] = "needs_fix"
    return out


def parse_accept_attempts(values: list[str], reasons: list[str],
                          rows: dict[str, dict]) -> tuple[dict[str, tuple[int, str]], list[str]]:
    """`--accept-attempt 图名=k`（可重复）与 `--reason`（每个一条，或只给一条共用）→ `({图名: (k, 理由)}, 问题)`。"""
    problems: list[str] = []
    if not values:
        return {}, problems
    if not reasons:
        return {}, ["--accept-attempt 必须配 --reason「为什么用这一次」（去空白后至少 5 个字；记进 accepted_with_issues.json 与图问题清单）"]
    if len(reasons) not in (1, len(values)):
        return {}, [f"--reason 给了 {len(reasons)} 条、--accept-attempt 给了 {len(values)} 个：每个 --accept-attempt 配一条 "
                    "--reason（按顺序），或只给一条共用"]
    out: dict[str, tuple[int, str]] = {}
    for i, v in enumerate(values):
        why = (reasons[i] if len(reasons) > 1 else reasons[0]).strip()
        m = re.fullmatch(r"\s*([A-Za-z0-9_.\-]+)\s*=\s*([1-9][0-9]*)\s*", str(v))
        if not m:
            problems.append(f"--accept-attempt {v!r}：写成 图名=尝试序号（如 fig_t1_ablation=1；序号是 figures/selfcheck_history.json "
                            "里该图第几条、即 figures/attempts/<图名>/attempt_<k>.png 的 k）")
            continue
        name, k = m.group(1), int(m.group(2))
        if name not in rows:
            problems.append(f"--accept-attempt {v}：规格里没有 {name} 这张图")
        elif name in out:
            problems.append(f"--accept-attempt {v}：{name} 指定了两次")
        elif len(why) < MIN_REASON_CHARS:
            problems.append(f"--accept-attempt {v}：理由「{why}」太短——至少 {MIN_REASON_CHARS} 个字，写清为什么用这一次")
        else:
            out[name] = (k, why)
    return out, problems


def _accept_prompt(root: Path, fp: dict[str, Path], rows: dict[str, dict], profile: dict | None, name: str,
                   cand: dict) -> tuple[str, str]:
    """接受图的提示词文件内容与来源：那次的原文已存档（W12 起每次都存）→ `archived`；W12 之前导入的尝试没有原文 →
    写明「未存档」+ 当时的提示词 sha256 + 按当前规格重算的正文（仅供参考）→ `regenerated`。"""
    archived = cand["path"].with_name(f"attempt_{cand['attempt']}.prompt.md")
    if archived.is_file():
        return archived.read_text(encoding="utf-8"), "archived"
    e = cand["entry"]
    try:
        base = image_base_prompts(root, fp, rows, [name], profile)[name]
    except (ValueError, KeyError, OSError, plot_data.PlotDataError) as exc:
        base = f"（按当前规格重算失败：{exc}）"
    return (f"{PROMPT_NOT_ARCHIVED}\n\n{name} 的第 {cand['attempt']} 次尝试（Codex 调用 `{e.get('call_id')}`，{e.get('when')}）"
            f"是 W12 之前生成的，提示词原文没有存档；当时交给 image_gen 的提示词 sha256 = `{e.get('prompt_sha256')}`。"
            "下面是按当前规格重算的提示词正文（不含当时可能追加的 PREVIOUS ATTEMPT FAILED ON 段），仅供参考：\n\n"
            + base), "regenerated"


def install_accepted(root: Path, fp: dict[str, Path], rows: dict[str, dict], profile: dict | None,
                     manifest: Manifest | None, name: str, cand: dict) -> tuple[ManifestEntry, str]:
    """把挑中的存档尝试装进稿件：`figures/out/<图名>.png`（原样复制）+ 按栏宽包的 PDF + 提示词文件 + manifest 条目
    （`render: image_model`、`accepted_with_issues: true`、`accepted_attempt`、`accepted_score`；Codex 调用 / 自检取那次的历史）。
    挑中的正是盘上已同步的那张（sha 相同）→ 沿用原条目只加三个键（复核记录不失效）。返回 `(条目, 提示词来源)`。"""
    k, score, e = cand["attempt"], cand["score"], cand["entry"]
    digest = e["attempt_sha256"]
    cur = {x.name: x for x in manifest.figures}.get(name) if manifest is not None else None
    png, pdf = fp["out"] / f"{name}.png", fp["out"] / f"{name}.pdf"
    if (cur is not None and cur.render == IM.IMAGE_MODEL and not cur.placeholder and png.is_file() and pdf.is_file()
            and sha256_file(png) == digest == (cur.image_model or {}).get("png_sha256")
            and sha256_file(pdf) == (cur.image_model or {}).get("pdf_sha256")):
        return dataclasses.replace(cur, accepted_with_issues=True, accepted_attempt=k, accepted_score=score), "current"
    row = rows[name]
    width_in = print_width_in(profile, row.get("width"))
    fp["out"].mkdir(parents=True, exist_ok=True)
    fp["image_prompts"].mkdir(parents=True, exist_ok=True)
    shutil.copyfile(cand["path"], png)
    IM.wrap_png_pdf(png, pdf, width_in)
    text, source = _accept_prompt(root, fp, rows, profile, name, cand)
    prompt_file = fp["image_prompts"] / f"{name}.md"
    store.atomic_write_text(prompt_file, text)
    claim = {**(e.get("fields") or {}), "note": e.get("note"), "line": e.get("line")}
    entry = image_entry(root, fp, row, png, pdf, prompt_file, width_in, None, claim)
    im = dict(entry.image_model or {})
    im["codex_call_id"] = e.get("call_id")
    im["codex_session_id"] = e.get("session_id")
    return dataclasses.replace(entry, image_model=im, accepted_with_issues=True, accepted_attempt=k,
                               accepted_score=score), source


def _score_text(c: dict) -> str:
    f = c["entry"].get("fields") or {}
    d = c["detail"]
    return (f"{c['score']:.3g} / 3：text_verbatim={f.get('text_verbatim')} +{d['text_verbatim']:g}，values={f.get('values')} "
            f"+{d['values']:g}，edges={f.get('edges')} +{d['edges']:.3g}")


def accept_best(root: Path, fp: dict[str, Path], rows: dict[str, dict], profile: dict | None, only: list[str] | None,
                manual_args: list[str], reasons: list[str], result: GateResult) -> GateResult:
    """`--accept-best`（W12；只在 `figure_ship_policy: ship_with_issues` 下）：对没通过的图（`unpassed_figures`）在存档尝试里挑一张
    装进稿件，决定记进 `figures/accepted_with_issues.json`。自动：分数最高（`attempt_score`），同分取较晚的一次；`--accept-attempt
    图名=k --reason …` 人工指定（覆盖自动选择，记 `choice: manual` 与理由）。不调 Codex、不写自检史、不计任何预算。"""
    policy = IM.ship_policy(root)                  # 写错 → ValueError → 执行错误 2
    if policy != IM.SHIP_WITH_ISSUES:
        result.add(Finding(
            file="config/paper.json", line=0, rule="ship_policy_strict", severity="block",
            message=(f"figure_ship_policy={policy}：没通过的图不出件，--accept-best / --accept-attempt 不可用。要带着已知问题出件，"
                     "在 config/paper.json 写 \"figure_ship_policy\": \"ship_with_issues\"（S4 改记缺口 figure_known_issues:<图名>，"
                     "S6 写图问题清单）"),
            extra={"policy": policy},
        ))
        return result
    mode = IM.figure_mode(root)
    if mode != IM.IMAGE_MODEL:
        result.add(Finding(
            file="config/paper.json", line=0, rule="accept_best_needs_image_model", severity="block",
            message=f"figure_mode={mode}：--accept-best 只从图像模型出图的存档尝试（figures/attempts/）里挑，脚本模式不适用",
            extra={"figure_mode": mode},
        ))
        return result
    manual, problems = parse_accept_attempts(manual_args, reasons, rows)
    manifest = _read_manifest(fp["manifest"])
    todo = unpassed_figures(fp, rows, manifest)
    if only is not None:
        todo = {n: w for n, w in todo.items() if n in only}
    history = effective_selfcheck_history(fp, rows)
    cands = {n: attempt_candidates(root, fp, n, history.get(n) or []) for n in todo}
    for n, (k, _why) in manual.items():
        if n not in todo:
            problems.append(f"--accept-attempt {n}={k}：{n} 不在这次 --accept-best 的目标里（它已有通过的产物、没有 needs_fix 复核，"
                            "或不在 --only 里）")
        elif k not in {c["attempt"] for c in cands[n]}:
            have = ", ".join(str(c["attempt"]) for c in cands[n]) or "无"
            problems.append(f"--accept-attempt {n}={k}：{n} 没有可用的第 {k} 次存档尝试（有存档且 sha 对得上的：{have}；"
                            "W12 之前的原图先用 --import-attempts 导入）")
    if problems:
        for why in problems:
            result.add(Finding(file="figures/selfcheck_history.json", line=0, rule="accept_attempt_invalid",
                               severity="block", message=why + "——什么都没改", extra={}))
        return result
    if not todo:
        print("draw_figures：没有要接受的图（规格里的图都有通过的产物，或 --only 收窄后为空）", file=sys.stderr)
        return result
    when = datetime.now().isoformat(timespec="seconds")
    entries: list[ManifestEntry] = []
    records: dict[str, dict] = {}
    for n, was in todo.items():
        cs = cands[n]
        if not cs:
            result.add(Finding(
                file=f"figures/attempts/{n}", line=0, rule="accept_best_no_attempt", severity="block",
                message=(f"{n}：没有可接受的存档尝试（figures/attempts/{n}/ 下没有与自检史对得上的 PNG）——先 draw_figures --go 出图，"
                         "或用 --import-attempts 导入 W12 之前的原图；这张图不装"),
                extra={"figure": n, "was": was},
            ))
            continue
        auto = max(cs, key=lambda c: (c["score"], c["attempt"]))
        tie = [c["attempt"] for c in cs if c["score"] == auto["score"] and c is not auto]
        if n in manual:
            k, why = manual[n]
            chosen = next(c for c in cs if c["attempt"] == k)
            choice, reason = "manual", why
        else:
            chosen, choice = auto, "auto"
            reason = (f"自动：存档的 {len(cs)} 次尝试里分数最高（{_score_text(auto)}）"
                      + (f"；与第 {', '.join(map(str, tie))} 次同分，取较晚的一次" if tie else ""))
        entry, source = install_accepted(root, fp, rows, profile, manifest, n, chosen)
        entries.append(entry)
        e = chosen["entry"]
        records[n] = {
            "when": when, "policy": policy, "was": was, "choice": choice, "attempt": chosen["attempt"],
            "attempts_total": len(history.get(n) or []), "score": chosen["score"], "score_detail": chosen["detail"],
            "auto_attempt": auto["attempt"], "reason": reason, "png": e.get("attempt_png"),
            "png_sha256": e.get("attempt_sha256"), "call_id": e.get("call_id"), "selfcheck_line": e.get("line"),
            "note": e.get("note") or "", "prompt_source": source,
            "candidates": [{"attempt": c["attempt"], "score": c["score"]} for c in cs],
        }
    if not entries:
        return result
    write_accepted(root, fp, entries, records, policy, when)
    print("draw_figures：带已知问题接受 " + "；".join(f"{n} 第 {r['attempt']} 次（{'人工' if r['choice'] == 'manual' else '自动'}）"
                                         for n, r in records.items())
          + " → figures/out、figures/figure_manifest.json（accepted_with_issues）、figures/accepted_with_issues.json；"
            "S4 记缺口 figure_known_issues:<图名>，复核照做（review_figures --run），S6 写图问题清单", file=sys.stderr)
    return result


def write_accepted(root: Path, fp: dict[str, Path], entries: list[ManifestEntry], records: dict[str, dict], policy: str,
                   when: str) -> None:
    """带问题接受的图落盘：manifest 条目、灰度预览，决定并进 `figures/accepted_with_issues.json`（项目锁）。"""
    from figure_kit.save import write_manifest_entries
    from pdf_kit.grayscale import render_gray_preview

    write_manifest_entries(fp["manifest"], entries, lock_root=root)
    for e in entries:
        render_gray_preview(fp["out"] / f"{e.name}.pdf", fp["gray"] / f"{e.name}.png")

    def merge(doc: Any) -> Any:
        cur = doc if isinstance(doc, dict) else {}
        figs = dict(cur.get("figures") or {})
        figs.update(records)
        return {"version": 1, "when": when, "policy": policy, "figures": figs}

    store.locked_update(fp["accepted"], merge, root=root, default=None)


def known_issues_gap(name: str) -> Gap:
    """（W12-b）单次出图带问题接受的图：缺口 `figure_known_issues:<图名>`（与 check_figure_style 同名）。"""
    return Gap(gap_id=f"figure_known_issues:{name}", blocked_claims=[],
               closing_condition=(f"保持带问题出件（问题见 S6 图问题清单），或 `draw_figures --go --redraw {name}` 重画"
                                  "（或改回脚本出图）到自检通过、review_figures 复核 pass"),
               owner="研究团队（带已知问题出件的图）", status="open")


def accept_single_attempts(root: Path, fp: dict[str, Path], rows: dict[str, dict], profile: dict | None,
                           names: list[str], history: dict[str, list[dict]], redraw: list[str],
                           result: GateResult) -> list[str]:
    """（W12-b，`figure_ship_policy: ship_with_issues`，「图出一次就行」）一批存档之后：自检没过 / 缺自检行、但交的 PNG 合格的图，
    把**这一次**（该图历史的最后一条、刚存档的 `attempt_<k>.png`）装进稿件——与 `--accept-best` 同一套装法（`install_accepted`：
    PNG 原样、PDF 按栏宽包、提示词取存档原文，manifest `accepted_with_issues` / `accepted_attempt` / `accepted_score`），决定并进
    `figures/accepted_with_issues.json`（`choice: auto`、`reason` = `SINGLE_SHOT_REASON`、`via: go`）。返回接受了的图名。"""
    when = datetime.now().isoformat(timespec="seconds")
    entries: list[ManifestEntry] = []
    records: dict[str, dict] = {}
    for n in names:
        es = [e for e in history.get(n) or [] if isinstance(e, dict)]
        k = len(es)
        cand = next((c for c in attempt_candidates(root, fp, n, es) if c["attempt"] == k), None) if k else None
        if cand is None:
            result.add(Finding(
                file=f"figures/attempts/{n}", line=0, rule="accept_best_no_attempt", severity="block",
                message=(f"{n}：这次交的图没有与自检史对得上的存档（figures/attempts/{n}/attempt_{k}.png），不能带问题接受；"
                         "该图不同步"),
                extra={"figure": n},
            ))
            continue
        entry, source = install_accepted(root, fp, rows, profile, None, n, cand)
        entries.append(entry)
        e = cand["entry"]
        records[n] = {
            "when": when, "policy": IM.SHIP_WITH_ISSUES, "was": "redraw" if n in redraw else "no_product",
            "choice": "auto", "attempt": k, "attempts_total": k, "score": cand["score"], "score_detail": cand["detail"],
            "auto_attempt": k, "reason": SINGLE_SHOT_REASON, "png": e.get("attempt_png"),
            "png_sha256": e.get("attempt_sha256"), "call_id": e.get("call_id"), "selfcheck_line": e.get("line"),
            "note": e.get("note") or "", "prompt_source": source,
            "candidates": [{"attempt": k, "score": cand["score"]}], "via": "go",
        }
    if not entries:
        return []
    write_accepted(root, fp, entries, records, IM.SHIP_WITH_ISSUES, when)
    print(f"draw_figures：单次出图、带已知问题接受 {', '.join(sorted(records))}（自检没过或缺自检行；figure_ship_policy="
          "ship_with_issues，不自动重画）→ figures/out、figures/figure_manifest.json（accepted_with_issues）、"
          "figures/accepted_with_issues.json；S4 记缺口 figure_known_issues:<图名>，复核照做，S6 写图问题清单", file=sys.stderr)
    return sorted(records)


def import_attempts(root: Path, fp: dict[str, Path], rows: dict[str, dict], tsv_arg: str,
                    result: GateResult) -> GateResult:
    """`--import-attempts <tsv>`（W12，一次性）：把 W12 之前留在 `$CODEX_HOME/generated_images` 的原图补进存档。TSV 每行
    `图名<TAB>png 路径<TAB>尝试序号`（首行是表头可以有；`#` 开头的行与空行跳过；相对路径相对 TSV 所在目录）。尝试序号 k = 该图
    自检史的第 k 条（先把 W11-b 之前的 `draw_record.json` 并进历史）；合格的行复制到 `figures/attempts/<图名>/attempt_<k>.png` 并给
    那一条补 `attempt_png` / `attempt_sha256`；不合格的行 → block `attempt_import_invalid`（其余照导）。已有同一张 → 跳过；已有
    不同的 → 不覆盖。"""
    tsv = Path(tsv_arg).expanduser()
    if not tsv.is_absolute():
        tsv = Path.cwd() / tsv
    if not tsv.is_file():
        raise FileNotFoundError(f"--import-attempts：{tsv} 不存在")
    append_selfcheck_history(root, fp, draw_record_attempts(fp, rows))
    hist = read_selfcheck_history(fp)
    plan: dict[tuple[str, int], tuple[Path, str]] = {}
    first = True
    for i, raw in enumerate(tsv.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        cols = [c.strip() for c in raw.split("\t")]
        if first:
            first = False
            if len(cols) >= 3 and not re.fullmatch(r"\d+", cols[2]):
                continue                                           # 表头

        def bad(why: str, figure: str | None = None) -> None:
            result.add(Finding(file=str(tsv), line=i, rule="attempt_import_invalid", severity="block",
                               message=f"{tsv.name} 第 {i} 行：{why}——这一行没导入",
                               extra={"line": i, "row": cols, "figure": figure}))

        if len(cols) < 3:
            bad(f"列不够（{len(cols)} 列）：每行 图名<TAB>png 路径<TAB>尝试序号")
            continue
        name, path_s, k_s = cols[:3]
        if name not in rows:
            bad(f"规格里没有 {name} 这张图")
            continue
        if not re.fullmatch(r"[1-9][0-9]*", k_s):
            bad(f"尝试序号 {k_s!r} 不是正整数", name)
            continue
        k = int(k_s)
        es = hist.get(name) or []
        if k > len(es):
            bad(f"{name} 的自检史只有 {len(es)} 次尝试，没有第 {k} 次（导入只给已有的历史条目补存档）", name)
            continue
        src = Path(path_s).expanduser()
        if not src.is_absolute():
            src = tsv.parent / src
        if not src.is_file():
            bad(f"{src} 不存在", name)
            continue
        why = IM.png_problem(src)
        if why:
            bad(f"{src} {why}", name)
            continue
        digest = sha256_file(src)
        have = es[k - 1].get("attempt_sha256") or (plan[(name, k)][1] if (name, k) in plan else None)
        if have is not None:
            if have != digest:
                bad(f"{name} 第 {k} 次已有不同的存档（sha256 {str(have)[:12]}…），不覆盖", name)
            continue                                               # 同一张：跳过
        plan[(name, k)] = (src, digest)
    if plan:
        for (name, k), (src, digest) in plan.items():
            dst = attempt_png_path(fp, name, k)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)

        def annotate(doc: Any) -> Any:
            cur = {n: [dict(e) for e in es] for n, es in (doc or {}).items()}
            for (name, k), (_src, digest) in plan.items():
                cur[name][k - 1]["attempt_png"] = attempt_png_path(fp, name, k).relative_to(root).as_posix()
                cur[name][k - 1]["attempt_sha256"] = digest
            return cur

        store.locked_update(fp["selfcheck_history"], annotate, root=root, default={})
    print(f"draw_figures：导入 {len(plan)} 张尝试原图 → figures/attempts/（自检史对应条目补 attempt_png / attempt_sha256）",
          file=sys.stderr)
    return result


# ——————————————————————————— 主流程 ———————————————————————————

def draw_placeholders(root: Path, fp: dict[str, Path], rows: dict[str, dict], targets: list[str],
                      result: GateResult) -> GateResult:
    """占位图模式（计划 §13）：不调 Codex、不动工作区，直接画占位图并写 manifest 条目。

    出图脚本登记为 `figures/src/make_figures.py`（占位版本，首行带 `STUB_MARKER`）；那里已有**真**脚本
    （不带标记）就不覆盖，改写 `figures/src/placeholder_figures.py`。不计重画次数（没有 Codex 调用）。
    """
    from figure_kit import placeholder as ph
    from figure_kit.save import write_manifest_entries
    from pdf_kit.grayscale import render_gray_preview

    profile, _ = load_profile(root)
    fp["src"].mkdir(parents=True, exist_ok=True)
    main_script = fp["src"] / SCRIPT_NAME
    real_script = main_script.is_file() and ph.STUB_MARKER not in main_script.read_text(encoding="utf-8")
    stub = fp["src"] / ("placeholder_figures.py" if real_script else SCRIPT_NAME)
    store.atomic_write_text(stub, ph.stub_script_text())
    rel = stub.relative_to(root).as_posix()
    entries = [ph.render(rows[n], profile, fp["out"], script_rel=rel, script_file=stub) for n in targets]
    write_manifest_entries(fp["manifest"], entries, lock_root=root)
    for e in entries:
        render_gray_preview(fp["out"] / f"{e.name}.pdf", fp["gray"] / f"{e.name}.png")
    print(f"draw_figures：占位图 {', '.join(targets)} → figures/out/（manifest placeholder=true；"
          f"出图脚本 {rel}）。额度恢复后 draw_figures --go 直接替换（占位图不计为已有产物、不耗重画预算）", file=sys.stderr)
    return result


def _prompt(fp: dict[str, Path], taskbook: str) -> str:
    return (
        "你是画图执行者。工作区根是当前目录（figures/work）。严格按下面的任务书执行："
        f"只写 src/{SCRIPT_NAME} 与 out/，运行脚本出图；跑通后按任务书「自检」节逐图打开 PNG 按刊载宽度看、读 LINT 行修到零，"
        "最终消息逐图写一行自检行（格式见「自检」节），再自报画了哪些图。\n\n" + taskbook
    )


def _positive_int(v: str) -> int:
    try:
        n = int(v)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"--batch 必须是正整数，得到 {v!r}") from exc
    if n < 1:
        raise argparse.ArgumentTypeError(f"--batch 必须是正整数，得到 {v!r}")
    return n


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="只生成 figures/work/任务书.md")
    mode.add_argument("--taskbook", action="store_true", help="生成任务书并准备工作区（只读证据副本）")
    mode.add_argument("--go", action="store_true",
                      help="分批：准备 → 调 Codex 画图 → 核自检行 → 复现校验 → 同步（lint 不过的图不同步）→ 写 manifest")
    mode.add_argument("--placeholder", action="store_true",
                      help="不调 Codex：给缺产物（或 --redraw）的图画同栏宽占位图，manifest 记 placeholder=true（计划 §13）")
    mode.add_argument("--accept-best", action="store_true",
                      help="（W12，figure_ship_policy=ship_with_issues）不调 Codex：没通过的图从存档尝试里挑最好的一张带着已知问题装进稿件")
    mode.add_argument("--import-attempts", metavar="TSV", default=None,
                      help="（W12）把 W12 之前的尝试原图导入 figures/attempts/：TSV 每行 图名<TAB>png 路径<TAB>尝试序号")
    parser.add_argument("--redraw", action="append", default=[], metavar="NAME",
                        help="把已有产物的图也列入（计重画次数，每图预算 4 次）")
    parser.add_argument("--only", action="append", default=[], metavar="A,B,C",
                        help="只画这几张（逗号分隔、可重复；与缺产物 + --redraw 取交集，只收窄不扩大）")
    parser.add_argument("--batch", type=_positive_int, default=DEFAULT_BATCH, metavar="N",
                        help=f"--go 每次 Codex 调用画几张（缺省 {DEFAULT_BATCH}）；每批各自准备、复现、同步，失败只丢一批")
    parser.add_argument("--accept-attempt", action="append", default=[], metavar="NAME=K",
                        help="配合 --accept-best：这张图用第 K 次存档尝试（覆盖自动选择；可重复，每个配一条 --reason）")
    parser.add_argument("--reason", action="append", default=[], metavar="TEXT",
                        help="配合 --accept-attempt：为什么用这一次（至少 5 个字；记进 accepted_with_issues.json 与图问题清单）")
    parser.add_argument("--timeout", type=int, default=1800, help="Codex 调用超时（秒，每批）")
    parser.add_argument("--repro-timeout", type=int, default=DEFAULT_REPRO_TIMEOUT, help="控制器复现运行超时（秒）")


def _src_files(d: Path) -> list[Path]:
    return [f for f in sorted(d.rglob("*")) if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc"] \
        if d.is_dir() else []


def reset_workspace_to_synced(fp: dict[str, Path]) -> None:
    """上一批一张都没同步（调用失败 / 证据被改 / 缺自检行 / 复现不过）→ 下一批开工前把工作区 `src/` 换回已同步的
    `figures/src/`、清空 `out/`：没过关的改动不带进下一批（W9-3「失败只丢这一批」）。"""
    rmtree_force(fp["work_src"])
    fp["work_src"].mkdir(parents=True, exist_ok=True)
    for f in _src_files(fp["src"]):
        dst = fp["work_src"] / f.relative_to(fp["src"])
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, dst)
    rmtree_force(fp["work_out"])
    fp["work_out"].mkdir(parents=True, exist_ok=True)


def _gap_budget(result: GateResult, exc: Exception, figures: list[str]) -> None:
    # 预算用完不是失败：不起进程、不同步、不计重画次数；记 gap（review 1 / submission 2，计划 §11-6）
    result.add(Finding(file="config/paper.json", line=0, rule="review_budget_exhausted", severity="gap",
                       message=f"Codex 预算用完，未画：{', '.join(figures)}（{exc}）", extra={"figures": list(figures)}))
    result.add_gap(Gap(gap_id="review_budget_exhausted", blocked_claims=[],
                       closing_condition="调高 config/paper.json 的 codex_budget 或等额度恢复后重跑 draw_figures.py --go",
                       owner="研究团队（Codex 预算）", status="open"))


def run_batch(root: Path, fp: dict[str, Path], rows: dict[str, dict], batch: list[str], k: int, total: int, *,
              targets: list[str], redraw: list[str], profile: dict, profile_file: Path, result: GateResult,
              args: argparse.Namespace, reset: bool) -> tuple[dict[str, Any], str | None, GateResult | None]:
    """画一批：准备工作区 → 任务书子集 → 三次摘要 → Codex → 核证据 → 核自检行 → 复现 / lint / 同步。

    返回 `(本批记录, 停止原因 | None, 执行错误 | None)`：预算用完 → 停止原因 `budget`（余下的批不起）；
    Codex 不可用 → 执行错误（整次退 2）。本批的 finding 写进 `result`（调用方汇总）。"""
    import review_core

    brec: dict[str, Any] = {"batch": k, "of": total, "targets": list(batch),
                            "when": datetime.now().isoformat(timespec="seconds"), "workspace_reset": reset,
                            "synced": [], "lint_refused": {}}
    if reset:
        reset_workspace_to_synced(fp)
    _prepare_evidence_parent(fp)
    prepare_workspace(root, fp, profile_file)
    charged = [n for n in redraw if n in batch]
    taskbook = build_taskbook(root, fp, rows, batch, redraw=charged, profile=profile, batch=(k, total), in_run=targets)
    store.atomic_write_text(fp["taskbook"], taskbook)
    d0 = tree_digest(fp["evidence_data"])
    d1 = workspace_inputs_digest(fp)
    feedback = taskbook_feedback(root, fp, batch)
    brec["review_feedback"] = {n: r.get("record_id") for n, (kind, r) in feedback.items() if kind.endswith("review")}
    brec["polish_feedback"] = {n: r.get("record_id") for n, (kind, r) in feedback.items() if kind.endswith("polish")}
    t0 = time.monotonic()
    try:
        call = review_core.call("draw", _prompt(fp, taskbook), cwd=fp["work"], schema=None,
                                sandbox="workspace-write", timeout=int(args.timeout),
                                images=style_references(fp))
    except review_core.BudgetExhausted as exc:
        _gap_budget(result, exc, [n for n in targets[targets.index(batch[0]):]])
        brec["stopped"] = "review_budget_exhausted"
        return brec, "budget", None
    except review_core.CodexUnavailable as exc:
        return brec, None, GateResult.error(args.target, "codex_unavailable", f"Codex 不可用：{exc}")
    _fk = getattr(call, "failure", None)
    quota_failed = call.outcome != "ok" and str(getattr(_fk, "value", _fk) or "").lower() == "auth_or_quota"
    if charged and not quota_failed:
        # 额度 / 鉴权失败时 Codex 根本没画：不计重画次数（Fable 2026-09-27：首次分批重画四批全因额度耗尽失败却各扣了 1 次）
        charge_redraws(root, fp, charged)
    d0_after = tree_digest(fp["evidence_data"])
    d2 = workspace_inputs_digest(fp)
    brec.update({
        "digests": {"original_before": d0, "copy_before": d1, "copy_after": d2, "original_after": d0_after},
        "call": call.to_json(),
        "elapsed_s": round(time.monotonic() - t0, 3),
        "charged": [] if quota_failed else charged,
    })
    if call.outcome != "ok":
        result.add(Finding(
            file="figures/work", line=0, rule="draw_call_failed", severity="block",
            message=f"Codex 画图调用失败（{call.failure.value if call.failure else '?'}，rc={call.rc}，"
                    f"尝试 {call.attempts} 次），不同步",
            extra={"call": call.to_json()},
        ))
        return brec, None, None
    tampered = [key for key in d1 if d1[key] != d2[key]]
    if d0 != d0_after:
        tampered.insert(0, "evidence/data（原件）")
    if tampered:
        result.add(Finding(
            file="figures/work/evidence/data", line=0, rule="evidence_tampered", severity="block",
            message=f"调用前后摘要不同：{tampered}——证据只读副本（或原件）被改，整次作废，不同步",
            extra={"changed": tampered},
        ))
        return brec, None, None
    parsed = parse_selfcheck(read_reply(call))
    problems = selfcheck_problems(parsed, batch)
    brec["selfcheck"] = {"lines": {n: parsed[n] for n in batch if n in parsed}, "problems": problems}
    if problems:
        result.add(Finding(
            file="figures/work", line=0, rule="draw_selfcheck_missing", severity="block",
            message="Codex 的最终消息缺逐图自检行（任务书「自检」节），按调用失败处理，整批不同步：" + "；".join(problems),
            extra={"problems": problems},
        ))
        return brec, None, None
    before = len(result.findings)
    synced = finalize(root, fp, rows, batch, profile_file, result, timeout=int(args.repro_timeout), claims=parsed)
    brec["synced"] = synced
    brec["lint_refused"] = {f.extra["figure"]: f.extra.get("lint", []) for f in result.findings[before:]
                            if f.rule == "layout_lint_failed" and f.extra.get("figure")}
    if synced:
        print(f"draw_figures：{'第 %d/%d 批 ' % (k, total) if total > 1 else ''}复现一致，已同步 {', '.join(synced)} → "
              f"figures/src、figures/out、figures/figure_manifest.json；灰度预览 → figures/out/_gray/", file=sys.stderr)
    return brec, None, None


def _merge_batch(result: GateResult, bres: GateResult, k: int, total: int, batch: list[str],
                 lint_pending: dict[str, Finding]) -> None:
    """本批结果并进总结果：finding 的 `extra` 加 `batch` / `figures`（已有 `figures` 的不覆盖），多批时 message 前缀
    「第 k/K 批（…）：」。`layout_lint_failed` 按图暂存（同一张图后面的批次又被拒 → 取最新；后面的批次同步了它 → 撤掉），
    全部批次跑完再并入——总结果反映最终状态，不为已经画好的图报 block。"""
    prefix = f"第 {k}/{total} 批（{', '.join(batch)}）：" if total > 1 else ""
    for f in bres.findings:
        f.extra = dict(f.extra or {})
        f.extra["batch"] = k
        f.extra.setdefault("figures", list(batch))
        if prefix:
            f.message = prefix + f.message
        if f.rule == "layout_lint_failed" and f.extra.get("figure"):
            lint_pending[str(f.extra["figure"])] = f
        else:
            result.add(f)
    for g in bres.gaps:
        result.add_gap(g)


def main(args: argparse.Namespace) -> GateResult:
    root = project_paths()["root"]
    fp = figure_paths(root)
    result = GateResult(target=args.target)
    spec = read_json(fp["spec"], what="图规格 figures/figure_spec.json ")
    rows = spec_rows(spec)
    profile, profile_file = load_profile(root)
    mode = IM.figure_mode(root)            # W11：script（缺省）/ image_model；写错 → ValueError → 执行错误 2

    unknown = [n for n in args.redraw if n not in rows]
    for n in unknown:
        result.add(Finding(file="figures/figure_spec.json", line=0, rule="redraw_unknown_figure", severity="block",
                           message=f"--redraw {n}：规格里没有这张图", extra={"figure": n}))
    only = parse_only(getattr(args, "only", None))
    unknown_only = [n for n in only or [] if n not in rows]
    if unknown_only:
        result.add(Finding(file="figures/figure_spec.json", line=0, rule="only_unknown_figure", severity="block",
                           message=f"--only {', '.join(unknown_only)}：规格里没有这些图", extra={"figures": unknown_only}))
    if unknown or unknown_only:
        return result
    # W12：带问题出件（--accept-best [--accept-attempt 图=k --reason …]）与尝试原图导入
    manual = list(getattr(args, "accept_attempt", None) or [])
    reasons = list(getattr(args, "reason", None) or [])
    if (manual or reasons) and not getattr(args, "accept_best", False):
        result.add(Finding(file="figures/selfcheck_history.json", line=0, rule="accept_attempt_invalid", severity="block",
                           message="--accept-attempt / --reason 只能配合 --accept-best 用（人工指定带已知问题出件用哪一次尝试）",
                           extra={}))
        return result
    if getattr(args, "import_attempts", None):
        return import_attempts(root, fp, rows, args.import_attempts, result)
    if getattr(args, "accept_best", False):
        return accept_best(root, fp, rows, profile, only, manual, reasons, result)
    # W12-b：图像模型模式 + ship_with_issues =「图出一次就行」——已同步 / 已带问题接受的图都算已有产物，不自动重画
    # （只有 --redraw）；脚本模式与 --placeholder 不读出件策略。写错 → ValueError → 执行错误 2
    single = mode == IM.IMAGE_MODEL and not args.placeholder and IM.ship_policy(root) == IM.SHIP_WITH_ISSUES
    # 占位图只补「缺产物」的图：另一模式画的真图不许被占位图覆盖，所以 --placeholder 不按模式过滤（W11）
    targets = select_targets(fp, rows, list(args.redraw), placeholder_counts=bool(args.placeholder),
                             mode=None if args.placeholder else mode, accepted_counts=single)
    redraw = list(args.redraw)
    if only is not None:
        targets = [n for n in targets if n in only]
        dropped = [n for n in redraw if n not in only]
        if dropped:
            print(f"draw_figures：--redraw {', '.join(dropped)} 不在 --only 里：本次不画、不计次", file=sys.stderr)
        redraw = [n for n in redraw if n in only]
    if not targets:
        print("draw_figures：没有要画的（规格里的图都有产物，或 --only 收窄后为空；重画用 --redraw <name>）"
              + ("。figure_ship_policy=ship_with_issues：图出一次就行，已同步 / 已带问题接受的图不自动重画，问题见图问题清单"
                 if single else ""), file=sys.stderr)
        return result

    if args.placeholder:
        return draw_placeholders(root, fp, rows, targets, result)

    image = mode == IM.IMAGE_MODEL
    if image:
        # 照片必须是真实设备的照片：图像模型不许生成（W11）
        unsupported = [n for n in targets if rows[n].get("kind") in IM.UNSUPPORTED_KINDS]
        if unsupported:
            result.add(Finding(file="figures/figure_spec.json", line=0, rule="image_model_kind_unsupported",
                               severity="block",
                               message=f"{', '.join(unsupported)}：kind 是 {'/'.join(IM.UNSUPPORTED_KINDS)}——照片必须是真实"
                                       "设备的照片，图像模型不许生成；这些图不画（换成真实照片走脚本模式，或改规格）",
                               extra={"figures": unsupported}))
            targets = [n for n in targets if n not in unsupported]
            redraw = [n for n in redraw if n not in unsupported]
        # W11-b：图像尝试预算（每图，数 figures/selfcheck_history.json 的条目；含尚未导入的旧 draw_record.json）
        history = effective_selfcheck_history(fp, rows)
        exhausted = attempts_exhausted(history, targets, IM.image_attempt_budget(root), rows, result)
        if exhausted:
            targets = [n for n in targets if n not in exhausted]
            redraw = [n for n in redraw if n not in exhausted]
        if not targets:
            return result

    batch_size = int(getattr(args, "batch", DEFAULT_BATCH) or DEFAULT_BATCH)
    batches = plan_batches(targets, batch_size)
    if args.dry_run or args.taskbook:
        if image:
            prompts = image_prompts(root, fp, rows, targets, profile, history=history)
            taskbook = build_image_taskbook(root, fp, rows, targets, prompts=prompts, redraw=redraw, profile=profile,
                                            history=history)
        else:
            taskbook = build_taskbook(root, fp, rows, targets, redraw=redraw, profile=profile)
        fp["work"].mkdir(parents=True, exist_ok=True)
        plan = "；".join(f"[{', '.join(b)}]" for b in batches)
        if args.taskbook:
            _prepare_evidence_parent(fp)
            if image:
                prepare_image_workspace(root, fp, profile_file, prompts)
            else:
                prepare_workspace(root, fp, profile_file)
        store.atomic_write_text(fp["taskbook"], taskbook)
        what = "任务书" if args.dry_run else "任务书与工作区已就绪"
        print(f"draw_figures：{what} → {fp['taskbook'] if args.dry_run else fp['work']}（目标 {', '.join(targets)}）；"
              f"--go --batch {batch_size} 会分 {len(batches)} 批：{plan}", file=sys.stderr)
        return result

    # —— --go：按批 ——
    redraw_in = [n for n in redraw if n in targets]
    if redraw_in and redraws_exhausted(fp, redraw_in, result):
        return result
    if image:
        # W11-b：W11-b 之前的 draw_record.json（每次 --go 整份重写）里的尝试先落进历史，再开工
        append_selfcheck_history(root, fp, draw_record_attempts(fp, rows))
    record: dict[str, Any] = {
        "when": datetime.now().isoformat(timespec="seconds"),
        "mode": mode,
        "targets": targets,
        "only": only,
        "batch_size": batch_size,
        "batches": [],
        "synced": [],
        "accepted": [],
        "review_feedback": {},
        "polish_feedback": {},
    }
    lint_pending: dict[str, Finding] = {}
    prev_synced = True
    try:
        for k, batch in enumerate(batches, 1):
            bres = GateResult(target=args.target)
            runner = run_image_batch if image else run_batch
            brec, stop, err = runner(root, fp, rows, batch, k, len(batches), targets=targets, redraw=redraw_in,
                                     profile=profile, profile_file=profile_file, result=bres, args=args,
                                     reset=k > 1 and not prev_synced)
            if err is not None:
                record["batches"].append(brec)
                return err
            _merge_batch(result, bres, k, len(batches), batch, lint_pending)
            brec["findings"] = [f.rule for f in bres.findings]
            record["batches"].append(brec)
            for n in brec["synced"]:
                lint_pending.pop(n, None)
            record["synced"] = sorted(set(record["synced"]) | set(brec["synced"]))
            record["accepted"] = sorted(set(record["accepted"]) | set(brec.get("accepted") or []))
            record["review_feedback"].update(brec.get("review_feedback") or {})
            record["polish_feedback"].update(brec.get("polish_feedback") or {})
            prev_synced = bool(brec["synced"])
            store.atomic_write_json(fp["draw_record"], record)
            if stop:
                break
        return result
    finally:
        for f in lint_pending.values():
            result.add(f)
        lint_pending.clear()
        record["findings"] = [f.rule for f in result.findings]
        store.atomic_write_json(fp["draw_record"], record)


if __name__ == "__main__":
    run_gate_main(
        main,
        description="S4 Codex 画图控制器：任务书 / 只读工作区 / 调 Codex / 控制器复现校验 / 同步 / manifest",
        prog="draw_figures.py",
        add_arguments=_add_arguments,
    )
