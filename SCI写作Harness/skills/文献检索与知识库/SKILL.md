---
name: 文献检索与知识库
description: S1_5 文献检索与知识库（W10-B）：据定位与主张写检索式 → 跨源检索（Crossref/arXiv/OpenAlex/[Semantic Scholar]）→ 在 candidates.json 里筛选 → 纳入的建知识库笔记（bib/kb/<key>/：meta 来源记录、摘要、许可允许时的全文、七节笔记与 ≤ 15 词可引句）→ build_kb_index → check_kb。当用户说「查文献」「补近几年的文献」「相关工作太薄」「检索式怎么写」「search_literature」「candidates.json / triage 怎么填」「知识库 / kb / notes.md 怎么写」「可引句」「kb_note_missing / kb_provenance_missing / kb_fulltext_without_license / kb_quote_too_long / kb_quote_mismatch / bib_recent_share_low / candidates_untriaged」「gap_statement_missing / 空白陈述」「support_from_kb / quote 回填 --backfill-quotes / 确认文件里的『知识库:』行」「复核包里的知识库笔记 / kb_missing」「家族缓存 ~/.sci_harness/kb」「能不能存全文 / 许可」时触发。
---

# 文献检索与知识库（S1_5）

**为什么有这一阶段**：试用稿「形式像、内容薄」（`docs/审阅/试用稿_SCI写法审视_2026-09-27.md`）——相关工作按题名堆引用、
定位表只到「据已核定题名」、没有「最接近工作做了什么、差在哪」的空白陈述。S1_5 把「**先读过、记下来，再引用**」
做成闸：`paper/refs.bib` 里的每一条都要在知识库里有一份笔记，笔记能追溯到从哪取、什么许可、哪天取；
S2 的定位论断可以直接引笔记里的原句（`support_from_kb`），不再停在题名层面。

位置：**S1 之后、S2 之前**（S2 的依赖闭包含知识库：改一条笔记，S2 及下游 STALE）。

## 什么时候用

- 新项目 S1 PASS 之后、写 `paper/refs.bib` 与定位表之前（**必经**：S2 硬依赖 S1_5）。
- 相关工作太薄 / 近年文献太少（`bib_recent_share_low`）/ 审稿人说「没有和最新工作比」。
- refs.bib 加了条目（S1_5 当场 STALE：refs.bib 经 `{project}/paper/refs.bib` 规则输入进 S1_5 指纹）。
- S3 大纲报 `gap_statement_missing`：要从知识库里挑出最接近的工作写空白陈述段。

## 红线（违反任何一条 = 这一阶段结论作废）

1. **不抄原文。** 笔记前六节（问题/方法/数据/指标/关键数字/与本文主张的关系）一律用自己的话写；原样文字只准出现在
   「可引句」，**每句 ≤ 15 词**（英文按词、汉字按字计），并带页码或节号。不得整段粘贴摘要或正文。
2. **来源可追溯。** 每条知识库都有 `meta.json`：`source_url`、`license`、`retrieved_on`、`stored_files{文件: sha256}`、
   `fulltext_allowed` + `fulltext_basis`。取回后改了摘要/全文 → sha256 对不上 → block。
3. **全文只在有依据时存。** `fulltext.txt` 只在两种情况下存：开放许可（CC BY / CC BY-* / CC0 / 公有领域，`basis.kind =
   open_license` 且 `license` 写明）或用户自备（`basis.kind = user_supplied`，`detail` 写清是哪份材料、谁给的）。
   出版社 TDM 许可、arXiv 缺省许可、许可未知 → **只存摘要与笔记**。
4. **不编造。** 不编 DOI、不编可引句、不编页码；没读到原文的节写「未核（原文未读）」，别凭题名脑补方法与数字。
5. **来源如实记录。** 检索式 `written_by`、筛选 `triage.by`、确认文件「姓名」都如实写（人名或代理名）；
   agent 起草没问题（用户 2026-09-23 决定），冒充人工不行。

## 流程（运行期，驱动模型做）

1. **写检索式** `bib/queries.json`（`assets/schemas/queries.schema.json`）：读 `config/positioning.md` 与 `config/claims.json`，
   写 8–15 条，中英文都可以，按主题分组（`topic`），必要时限年份（`year_from`）。例见 `references/检索源与限流.md`。
2. **检索**（联网，只在手动运行时）：
   `search_literature.py [--sources crossref,arxiv,openalex[,s2]] [--per-query 10] [--mailto …]`
   → 合并进 `bib/candidates.json`（DOI/arXiv id/题名归一去重；**永不覆盖**已有 `triage` 与 `kb_key`）。
   源不可用（OpenAlex 503、S2 无 key…）只记 `source_unavailable` warn，稍后重跑补上即可。
3. **筛选**：在 `candidates.json` 里逐条写 `triage: {decision: include|exclude|pending, reason, by}`
   （看题名、年份、出版物、摘要；`reason` 一句话说清为什么纳入/排除）。纳入的写 `kb_key`（与将来的 bib 键一致最好）。
4. **建知识库**（纳入的每一篇）`bib/kb/<key>/`：
   - `abstract.txt`：接口给的摘要（Crossref/OpenAlex/arXiv 有则存）；
   - `fulltext.txt`：**仅**许可允许时（见红线 3）；
   - `meta.json`：来源记录（字段见 `references/笔记模板.md`；sha256 用 `shasum -a 256` 或 Python 现算）；
   - `notes.md`：七个固定标题（模板见 `references/笔记模板.md`；`kb_kit.notes.template()` 可生成空模板）。
   有 DOI 的条目可 `kb_cache.py --push <key>` 推进家族缓存，别的项目 `kb_cache.py --pull <key> --doi <doi>` 复用。
5. **写/补 refs.bib**：纳入且要引的写进 `paper/refs.bib`（S2 的活，但键要与知识库一致或 DOI 一致）。
6. **索引与闸**：`build_kb_index.py`（runner 在 S1_5 闸前自动调）→ `check_kb.py --target review`；
   或直接 `harness_run.py run S1_5 --target review`。
7. **往下游用**：S2 定位表/正文比较句要引原文时，在确认文件的论断块下加一行
   `知识库: <KB 键> <可引句定位>`，`bib_confirm.py` 登记为 `support_from_kb`（见下）；S3 大纲写空白陈述段并标
   `<!-- P: rw.gap -->`（或段内 `<!-- @GAP -->`）。

## 必跑命令

```bash
export SCI_PROJECT=projects/<项目名>
r() { uv run --python 3.12 --with-requirements requirements.txt python "$@"; }

r lib/scripts/search_literature.py                         # 缺省 crossref,arxiv,openalex（设了 S2_API_KEY 再加 s2）
r lib/scripts/search_literature.py --sources crossref,arxiv --per-query 20
r lib/scripts/build_kb_index.py                            # → bib/kb_index.json（确定性、可重建）
r lib/scripts/check_kb.py --target review                  # S1_5 闸（只读、不联网）
r lib/scripts/kb_cache.py --push hong2016probabilistic     # 推进家族缓存（要 DOI）
r lib/scripts/kb_cache.py --pull hong2016probabilistic --doi 10.1016/j.ijforecast.2015.11.011
r lib/scripts/harness_run.py run S1_5 --target review
```

## 产物与闸

| 产物 | 谁写 |
|---|---|
| `bib/queries.json` | 驱动模型（据定位与主张） |
| `bib/candidates.json` | `search_literature.py` 合并写；`triage`、`kb_key` 由人/代理写 |
| `bib/kb/<key>/{meta.json, abstract.txt, fulltext.txt?, notes.md}` | 驱动模型（取回 + 笔记）；或 `kb_cache.py --pull` |
| `bib/kb_index.json` | `build_kb_index.py`（S1_5 闸前构建器；可重建索引，不进指纹） |

阶段表 S1_5：`depends: [S1]`；`products` 如上（`bib/kb/**`）；`gates: [check_kb.py]`；`pre_gate_builders: [build_kb_index.py]`；
`rule_inputs` 含 queries/candidates/kb_meta 三个 schema、`assets/journals/*/*/exemplar_profile.json`、
`{project}/config/positioning.md`、`{project}/config/claims.json`、`{project}/paper/refs.bib`
（`{project}/` = 项目根下的文件，W10-B 新增的规则输入写法）。S2 `depends: [S1, S1_5]`。

`check_kb.py`（S1_5）：

| rule | severity | review | submission | 怎么闭合 |
|---|---|---:|---:|---|
| `kb_note_missing`（缺口 `kb_note_missing:<key>`） | gap/block | 1 | 2 | refs.bib 这一条在知识库里没有笔记（按键或 DOI 找）：读原文/摘要，建 `bib/kb/<key>/` |
| `kb_note_incomplete`（同一缺口） | gap/block | 1 | 2 | 笔记缺固定标题或某节空着：补齐七节 |
| `kb_provenance_missing` | block | 2 | 2 | 补/修 `meta.json`（source_url、license、retrieved_on、stored_files 的 sha256）；目录里别放未登记的文件 |
| `kb_fulltext_without_license` | block | 2 | 2 | 删 `fulltext.txt`；或确认许可后写对 `fulltext_allowed` 与 `fulltext_basis` |
| `kb_quote_too_long` | block | 2 | 2 | 可引句缩到 ≤ 15 词；长的改用自己的话写进前六节 |
| `kb_quote_malformed` | block | 2 | 2 | 可引句一行一条：`- "<原句>" (p.3 §2)` |
| `kb_quote_mismatch` | block | 2 | 2 | W10-D：可引句在存档原文里找不到（逐字，只放宽空白）——存了全文的对摘要 ∪ 全文核；只存摘要的核定位写成 `abstract`/`摘要` 的句子。改成原文那一句或写对定位；没存原文可核的不报（`info:` 行计数） |
| `bib_recent_share_low` | warn | 1 | 1 | 近 5 年占比低于阈值（画像 `thresholds.bib_recent_share_min` / `refs_recent_share_min`，缺省 0.3）：补检近年工作 |
| `candidates_untriaged` | warn | 1 | 1 | 候选还有没筛的：写 `triage` |
| `queries_invalid` / `candidates_invalid` | block | 2 | 2 | 按 schema 修文件 |

关联的下游规则（本 W10-B 一并登记）：

| 脚本 | rule | severity | 说明 |
|---|---|---|---|
| `bib_confirm.py` | `kb_support_unknown` | error（拒绝，一字不写） | 确认文件「知识库: K 定位」指向的笔记或那一句可引句不存在 |
| `check_bib.py`（S2） | `kb_support_unbacked` | block | 登记后笔记没了、那一句没了或改过（`quote_sha256` 不符）；与确认文件不一致 → 仍报 `manual_record_unbacked` |
| `check_bib.py`（S2） | `kb_quote_mismatch` | block | W10-D：`support_from_kb` 缺 `quote`、`quote` 与 `quote_sha256` 不符、超过 15 词 |
| `bib_confirm.py --backfill-quotes` | `kb_quote_unfilled` | warn | W10-D 一次性回填：按 `quote_sha256` 在笔记里找不回原句的旧记录（重跑 `bib_confirm --key`） |
| `review_judgment.py`（S5 section / 终审 G3） | —（证据包） | — | W10-D：复核包附正文所引键的 `notes.md`、`abstract.txt`、≤ 200 KB 的 `fulltext.txt`（进复核指纹），缺笔记的键列进清单 `kb_missing` |
| `check_outline.py`（S3） | `gap_statement_missing` | gap（review 1 / submission 2） | 大纲有引言/相关工作节却没有标成空白陈述的段 |
| `search_literature.py` | `source_unavailable` / `mailto_missing` | warn | 源不可用 / 没有礼貌池邮箱 |

### 确认文件里的「知识库」行（S2 用）

```text
论断: <定位表那一行或正文那一句，原样>
定位: p.3 §3
知识库: ke2017 p.3 §2        # bib/kb/ke2017/notes.md「可引句」里定位为 p.3 §2 的那一句
```

`bib_confirm.py --key ke2017 [--claims-only]` → 该条 `claims_supported[]` 带
`support_from_kb: {key, location, quote, quote_sha256}`（W10-D：`quote` = 那一句原文，必填）。`check_bib` 人类可读输出给
`kb_backed_claims=N`（超出题名层面的支持）与 `other_claims=M`。W10-D 之前登记、缺 `quote` 的记录：
`bib_confirm.py --backfill-quotes [--dry-run]` 按 `quote_sha256` 从笔记回填。

## 家族缓存（跨项目复用）

`~/.sci_harness/kb/<sha256(规范化 DOI)>/`（`SCI_HARNESS_KB_CACHE` 可改根目录）存同一套文件。
**缺省策略**：拉进项目时 meta + abstract + notes **复制**（项目要改自己的「与本文主张的关系」，meta 的 key 随项目），
fulltext **软链**到缓存（受许可约束的原文不在每个项目里重复存）；`--copy-fulltext` 改为复制。
推回缓存一律复制真实文件；来源/许可有问题的、没有 DOI 的不进缓存。项目里软链的全文照样进 S1_5 指纹（跟随软链算 sha256）。

## 常见坑

- **检索命中 ≠ 读过。** candidates.json 里的摘要只够筛选；笔记要按原文（或至少摘要 + 可读到的正文）写，读不到的写「未核」。
- **OpenAlex 2026-09 匿名检索暂停**（带 mailto 也 503）：有 `OPENALEX_API_KEY` 就设上；没有就靠 Crossref + arXiv，warn 不影响闸。
- **Semantic Scholar 无 key 必 429**：只在设了 `S2_API_KEY` 时用。
- **arXiv 的许可**接口不给：记 `license: null`（未知），全文不存；作者选了 CC BY 的，去 arXiv 页面确认后再写 `open_license`。
- **改了笔记可引句** → 引它的 `support_from_kb` 失效（`kb_support_unbacked`）：核对后重跑 `bib_confirm`。
- **可引句只抄存下来的原文**（W10-D，`kb_quote_mismatch`）：摘要句就从 `abstract.txt` 里原样复制（大小写、标点、连字符都要一样，
  只允许空白不同）；页码/节号句要么存了全文（许可允许时）能核，要么只能由复核人看笔记判断——不要为了「能核」改写原句。
- **笔记进节复核的证据包**（W10-D）：S5 复核人对照 `notes.md` / `abstract.txt` / `fulltext.txt`（≤ 200 KB）核正文归属；
  改笔记或摘要 → 引它的那一节复核记录失效。笔记写得越准，复核越少返工。
- **kb_index.json 不是真源**：`check_kb` 从 `bib/kb/` 重算；手改索引没用，也不进指纹。
- **按 refs.bib 查、不读正文**：正文 `\cite` 的键必在 refs.bib；正文是 S5 产物，不进 S1_5 指纹。

## W10-C 首轮检索（运行期任务简报）

见 `references/W10-C首轮检索简报.md`：三个方向各 ≥ 10 篇（农历/移动节假日负荷预测；评分感知/非对称损失的预测；
全局 GBDT/树模型负荷预测，近五年），产出 candidates、纳入清单与笔记，然后把相关工作改写成按主题综合、加空白陈述段，重跑 S2–S6。
