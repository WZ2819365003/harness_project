---
name: 独立复核
description: 独立复核三级（S2.5 preflight / S5 section / S7 final）与附图复核的运行期流程——证据包导出 → 驱动模型在不带写作上下文的新会话里作答 → --ingest 回收。当用户说「跑一下复核」「review_judgment 怎么用」「pending 目录里是什么」「result.json 怎么写」「--ingest 报 review_result_invalid」「review_pending / preflight_missing / section_review_missing / final_coverage_incomplete 是什么」「needs_fix 能不能重跑一次」「复核记录为什么失效了 / superseded」「证据包缺材料」「复核人报 missing_inputs」「insufficient_research_evidence 和 missing_inputs 有什么区别」「reviewer_reason_raw」「roles.reviewer」「还用不用 Codex 复核」时触发。也用于解释复核记录的 valid / superseded / invalidated、指纹怎么算、为什么不能挑历史 pass。
---

# 独立复核（运行期：驱动模型作答）

**为什么要有这一层。** 判据早就写在契约里；栽跟头从来不是因为不知道判据，而是**核发生在自己写完之后的那一秒**——
稿子是自己写的，读自己的稿，矛盾处会被眼睛自动读通顺。所以机制不是再写一遍判据，而是**换一个没写过这份稿、
不知道进度压力的上下文**，只给它证据包去读。它的结论按 schema 落盘，闸只做机械校验。

**谁来判（用户 2026-09-24 澄清）**：harness 运行时只有**画图**交给 Codex（`draw_figures`）；其余一切——包括所有复核判断——
交给**驱动 harness 的那个模型**。harness **不指定基础模型**、不自己去调任何模型 CLI：`--run` 只把证据包导出来，驱动模型
开一个**不带写作上下文的新会话（子代理）**作答，`--ingest` 回收。记录写 `reviewer.kind = "agent"`，不记录也不要求模型名。

## 三步

```bash
export SCI_PROJECT=projects/20260922_城市负荷预测
R="uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/review_judgment.py"

# 1) 导出（不起任何子进程）：每个缺有效记录的范围一个待作答包
$R --phase preflight --run                      # J1 / J3 / J8 各一包
$R --phase section --run --section experiments  # 只这一节；不给 --section = 所有写作单元
$R --phase final --run                          # 四组各一包

# 2) 驱动模型：对每个 台账/reviews/pending/<record_id>/ 开一个新会话（子代理），把 prompt.md 交给它，
#    让它只读 prompt.md 列出的证据包文件、逐项给结论，把一个 JSON 对象写到同目录 result.json

# 3) 回收：全部校验通过才落记录；然后重跑对应阶段（preflight → S2_5，section → S5）
$R --ingest <record_id> [--label <子代理标识>] [--result <另放的作答文件>]
$R --phase preflight --check --target review    # 闸：只读，不调用、不写任何文件
```

附图复核同样三步：`review_figures.py --run [--figure NAME]` → 作答方**必须真的打开包里的 PNG 看图** → `review_figures.py --ingest <record_id>`。

### 给子代理的交代（驱动模型照做）

- **新会话、零写作上下文**：不要在写这篇论文的会话里自己答；子代理不能看过草稿、进度、前次结论、其他复核记录。
- 只读 `prompt.md` 与它列出的证据包副本（`台账/reviews/packets/<record_id>/files/…`，每行带「原文件:行号: 」前缀）。
  包里没有的材料 → 该项判 `insufficient_evidence{missing_inputs}`，不许凭常识补。
- 每条问题写 `file`（前缀里的原文件相对路径）+ `line`（行号；整文件问题写 0）+ `kind` + 中文 `message`（问题、依据的证据行、最小修正）。
- `items` 恰好各一条（`prompt.md` 末尾的 `item_ids`），`evidence_seen` 逐条列出读过的包内文件（必须覆盖全部）。
- 从严：拿不准就判 needs_fix 并写清要补什么；有 issue 的项不能判 pass。

## 待作答包（`台账/reviews/pending/<record_id>/`）

| 文件 | 是什么 |
|---|---|
| `prompt.md` | 固定头（你是独立复核人、不参与撰写、只看证据包、只写 result.json）+ 判断项 `prompt_zh` + 证据包文件清单（`文件:行` 前缀副本路径）+ 输出要求 |
| `packet_manifest.json` | 证据包清单（与 `台账/reviews/packets/<record_id>/manifest.json` 相同，含 `fingerprint_inputs`） |
| `result.schema.json` | `assets/schemas/review_result.schema.json` 的**宽版**（`codex_call.schema_for_cli`：去条件约束、全属性列出、可选可 null）+ 本次请求说明 `x-harness-request`（item_ids、evidence）；`--ingest` 仍按完整 schema 校验 |
| `README.md` | 给驱动模型的操作说明（上面三步） |
| `result.json` | **作答方写**的结论 |

- 同一份输入（指纹相同）再 `--run`：复用已有待作答包，不重复导出；输入变了：旧包作废（移到 `pending_done/`，附 `RETIRED.txt`）、导新包。
- `--ingest` 成功（或判 superseded）后整个目录移到 `台账/reviews/pending_done/<record_id>/`。

## `--ingest` 校验什么

1. `result.json` 在、是合法 JSON、过 `review_result.schema.json`；
2. 请求项**恰好各一次**（缺、多、重都不行）；
3. `evidence_seen` 覆盖证据包每个文件（原路径或包内副本路径都认；图复核：PNG + 规格行）；
4. 证据包指纹 = 按**当前**输入重算的指纹——不等（作答期间改了稿 / 台账 / 判据 / 画像）→ 记录照写但 `status = superseded`（不生效）+ warn `review_superseded`，重新 `--run`；
5. §17-1 改判照旧（见下）；落 `台账/reviews/<record_id>.json`（`reviewer = {"kind": "agent", "label": <--label>}`，`model` / `session_id` / `tokens` 为 null）。

1–3 任一不过 → error `review_result_invalid`（退 2）：**不写记录、目录保留**，改好 `result.json` 再 ingest。

## 三级安排（设计稿 §5.3）

| 阶段 | 一个范围 | 判断项 | 缺有效记录 | 谁查 |
|---|---|---|---|---|
| `preflight` | 每个判断项 | J1 方法可复现 / J3 与相关工作差别实质 / J8 公式与理论主张 | gap `preflight_missing:<J>` | `check_research_readiness`（S2.5）进程内调 |
| `section` | 每个写作单元 | J1 / J2 结论被数据支撑 / J5 无过度主张 / J7 统计口径 / J9 引用忠实 | gap `section_review_missing:<节>` | S5 闸 `review_judgment.py --phase section --check` |
| `final` | 四组（G1 方法与理论 / G2 结果与解释 / G3 定位与引用 / G4 全稿一致性） | 全部十项 | block `final_coverage_incomplete` | 机制已有，S7 门禁切片 3 接 |

必需输入按阶段取自 `assets/contracts/审查判断项.json` 的 `required_inputs_by_phase`（逻辑名 → 文件见
`lib/review_core/packet.py` 顶部表）。**知识库材料**（W10-D）：`section` 包与终审带 J9 的包（G3）另附正文 `\cite` 的每个键的 `bib/kb/<key>/notes.md`、
`abstract.txt`、≤ 200 KB 的 `fulltext.txt`（逻辑名 `kb_notes` / `kb_abstract` / `kb_fulltext`，在就附；进指纹，`evidence_seen`
也要覆盖它们）；没有笔记的被引键列进 `packet_manifest.json` 的 `kb_missing`，超过 200 KB 没附的全文列进 `kb_omitted`，
`prompt.md` 有一段【知识库材料】说明怎么对照核归属与引句。它们不是必需输入：缺笔记不是 `missing_inputs`。J10 终审要 `config/reuse_sources.json` 与 `台账/near_duplicate.json`（切片 3 产出），
现在缺 → final 必然 error，这是预期。

## 闸与规则

| rule | severity | review | submission | 怎么闭合 |
|---|---|---:|---:|---|
| `review_pending:<phase>:<范围>`（仅 `--run` 的结果） | gap | 1 | 2 | 待作答包已导出：作答 → `--ingest` |
| `preflight_missing:<J>` / `section_review_missing:<节>` | gap | 1 | 2 | 三步走完得到有效记录（待作答时 message 里写着包在哪） |
| `final_coverage_incomplete` | block | 2 | 2 | 缺哪组补哪组；**别的组的 pass 抵不了** |
| `preflight_needs_fix` / `section_needs_fix` / `final_needs_fix` | block | 2 | 2 | 按 `文件:行` 改输入（或收缩主张）后 `--run` |
| `<phase>_missing_inputs` | block（error） | 2 | 2 | **只有控制器发现缺文件**才是它（见下）；补齐文件后 `--run` |
| `<phase>_insufficient_research:<范围>` | gap | 1 | 2 | 补研究证据或收缩主张 |
| `review_result_invalid`（仅 `--ingest`） | block（error） | 2 | 2 | 作答不合格：按消息改 `result.json` 再 ingest |
| `review_superseded`（仅 `--ingest`） | warn | 1 | 1 | 作答期间输入变了：重新 `--run` |
| `review_rerun_refused`（仅 `--run`） | warn | 1 | 1 | 同一份输入已有学术结论：先改输入 |
| `review_record_invalid` | warn | 1 | 1 | 记录文件被手改坏了：别手改记录 |
| `<phase>_call_failed` / `review_budget_exhausted` | block / gap | | | 只在显式 codex 后端出现（见最后一节） |

## `missing_inputs` 的判定权归控制器（计划 §17-1）

复核人只看证据包；它说「缺材料」时，缺的可能是**证据包里的文件**（控制器的事：执行错误），也可能是**项目根本没有那份
研究记录**（研究团队的事：研究缺口）。二者由控制器区分，不由复核人区分——agent 记录与 codex 记录同一套规则：

1. 控制器用 `packet.verify_record_packet` 核实该记录的证据包（`台账/reviews/packets/<record_id>/manifest.json` 可读、指纹一致、
   每个 `required_inputs_by_phase` 逻辑名都有文件条目、副本都在盘）。
2. 核实**完整** → 复核人的 `insufficient_evidence{missing_inputs}` 一律改记 `insufficient_research_evidence` → gap
   `<phase>_insufficient_research:<范围>`；原判记在 issues 的 message 前缀 `[reviewer_reason_raw=missing_inputs] `。
3. 核实**不了** → 仍是 `<phase>_missing_inputs`（error 2）。
4. 改判不改变「不许重抽」：要消掉它只能补研究记录（输入变 → 指纹变 → 可重跑）或收缩主张。

## 指纹、失效与缓存

- **指纹** = `sha256(canonical_json({phase, section, item_ids, files:[(路径, sha256)], schema_sha256,
  criteria_version, profile_sha256, contract_sha256}))`：不含包 id、时间、输出、复核方。改稿一个字、改台账、
  升判据版本、改一个字的判断指引、换画像（含给画像加字段）、改结果 schema——任何一项都让指纹变。
- `--check` **每次重算**，只认指纹相符的记录；落盘的 `status` 只是 runner 刷新时的快照（`refresh_records` 对 agent 与 codex 记录一视同仁）。
- `superseded`：作答（或调用）返回时输入已经变了，终态，不生效。
- `invalidated`：事后输入/判据变了。输入**改回原样**会重新相符——结论针对的正是那份输入。
- 同一份输入上多条记录取**最严者**：`needs_fix` > `insufficient_evidence{missing_inputs}`（仅控制器核实不了证据包时）>
  `insufficient_evidence{insufficient_research_evidence}` > `pass` > 只有 `call_failed` > 无记录。
- 缓存：只复用「输入与判据版本都相同」的有效 `pass`。

## 常见坑

- **别在写作会话里自己答**：那等于自己审自己，这一层就白设了。一包一个新会话；多个包可以并行开多个子代理。
- **只读路径不算看图**：附图复核的作答方必须打开包里的 PNG；`evidence_seen` 不含 PNG → `review_result_invalid`。
- **不许挑历史 pass**：同一份输入上判过 needs_fix，再答一次 pass 也盖不住它（取最严者），`--run` 也直接拒绝重抽。
- **写了新记录 = 阶段产物变了**：`台账/reviews/preflight_*.json`、`section_*.json` 分别是 S2.5 / S5 的产物，`--ingest` 之后要重跑对应阶段。
- **别手改记录或证据包**：记录被改坏 → `review_record_invalid`；想「对上」指纹的手改一律无效。
- **阶段自己的闸阻断，`--force` 越不过去**：试用稿要继续往下走，是在下游阶段上 `--force --reason "…"`（下游记 `forced_upstream`）。

## 显式 Codex 后端（历史兼容，不是缺省）

`config/paper.json` 写 `"roles": {"drawer": "codex", "reviewer": "codex"}`（或 `--run --reviewer codex`）才走旧路径：`--run`
直接 `codex exec --skip-git-repo-check -s read-only …`（`lib/review_core/codex_call.py`），落 `reviewer.kind = "codex"` 的记录，
按 `config/paper.json.codex_budget` 记账；失败分类（`timeout` / `rc_nonzero` / `schema_invalid` / `auth_or_quota` / `lock_busy`…）
记 `call_failed`（阻断，不是学术结论），额度即停记 `review_budget_exhausted`。2026-09-24 之前落盘的 Codex 记录（没有
`reviewer` 字段 = codex）照常有效。**测试不调真 Codex**：`CODEX_BIN=lib/tests/fixtures/fake_codex/codex FAKE_CODEX_MODE=…`。
