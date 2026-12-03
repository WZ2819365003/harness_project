---
name: 文献核验
description: S2 文献与定位 + S5 引用闸（上游 S1_5 文献检索与知识库见 skill「文献检索与知识库」）：refs.bib 身份核验（Crossref/DataCite）、人工确认、定位论断支持性、正文比较性引用。当用户说「核一下参考文献」「DOI 对不对」「verify_bib」「check_bib」「bib_confirm」「这条文献查不到」「identity_unverified / identity_conflict / identity_record_stale」「positioning_claim_unsupported」「定位表怎么写」「citation_support_unreviewed」「cite_key_unknown」「citation_candidates 是什么」「agent 能不能写文献确认 / by_agent / bib_confirm --by-agent / --trial」「kb_quote_mismatch / support_from_kb.quote / --backfill-quotes」时触发。也用于把参考文献表转成 refs.bib、写确认文件的格式、比较性引用句怎么闭合。
---

# 文献核验（S2 文献与定位 · S5 引用闸）

**文献防火墙**（设计稿 §3.3）：`paper/refs.bib`（投稿用）与 `bib/verification.json`（核验记录）分离。
身份靠**取回的元数据逐字段比对**，不是「DOI 能解析」；比不上、查不到的一律转**确认文件**（人或 agent 核对原文后写，
来源如实记录）。

## 红线（违反任何一条 = 这一阶段的结论作废）

> 用户 2026-09-23 决定：**只要 idea 和实验是作者自己做的，agent 起草初稿与文献确认都可以。**
> 原「agent 不得生成确认文件」「确认人不得是代理名」两条红线**整体移除**，不再依赖 `trial_mode`；
> 换成第 5 条「来源如实记录」——这是记录，不是闸。

1. **不得编造 DOI。** refs.bib 里的 DOI 只能来自原始参考文献表（原文就写了的）或 `verify_bib.py` 自动核定后的回填。
   「印象里是这个 DOI」「按规律拼一个」都是编造。查不到就留空，让它 `unverified`。
2. **确认文件如实写依据。** `bib/confirmations/<key>.txt` 人或 agent 均可写，但「材料」必须是项目里真实存在的文件
   （PDF、出版社页面存档、官网截图，或写明核对了什么、哪些没读原文的说明）；「原文」行只抄真看到的原句，不得编造。
3. **不得手改 `bib/verification.json`。** 它只由 `verify_bib.py`（自动核定）与 `bib_confirm.py`（登记人工确认）写。
   `check_bib` 会复核：自动核定记录用 `bib/cache/` 里的原始响应离线重判；人工记录对照确认文件与材料摘要——
   手写的「verified」「claims_supported」都会被判 `identity_record_unbacked` / `manual_record_unbacked`（2）。
4. **不得删 `bib/cache/`。** 缓存里的原始响应是自动核定记录的证据；删了 → `identity_record_unbacked`。
5. **来源如实记录。** 「姓名」写实际确认人：人写就写人名；agent 起草就如实写代理名（如 `agent`、`Claude Opus 5`），
   或写了人名但由 agent 起草时加 `--by-agent`。代理名（opus / codex / agent / ai / bot / claude / gpt，按词元、大小写不敏感）
   会被自动识别，记录带 `verified_by.by_agent: true`；**不得**把 agent 起草的确认写成人名又不加 `--by-agent`（冒充人工核验）。
   `by_agent` 只是记录：不 block、不 warn；`check_bib` 人类可读输出给一行 `agent_confirmed_count`，
   审阅稿 README 写「N 条由 agent 起草、M 条由人确认」，并计入 AI 使用披露。

## 什么时候用

- 文献检索与知识库（**S1_5**，见 skill「文献检索与知识库」）PASS 之后、研究准入（S2.5）之前：
  **S2 硬依赖 S1 与 S1_5，又是 S2.5 的硬上游**；S2 的依赖闭包含知识库 `bib/kb/**`（改一条笔记，S2 及下游 STALE）。
- 参考文献表有变化（加条目、改题名/作者/年份/刊名/DOI）之后：身份记录绑定条目摘要，改了就失效。
- S5 逐节撰写后：正文里的 `\cite` 与比较性论断由 `check_citations.py` 查。
- 用户问「这条为什么没核上」「冲突怎么解」「定位表每行都要什么」。

## 流程

1. **写 refs.bib**：从参考文献表逐条转 BibTeX。类型要对（期刊 `@article`、会议 `@inproceedings`、报告 `@techreport`、
   标准/网页 `@misc`）；必填字段见下表。**只抄原文有的 DOI**。W10-B 起每条都要在知识库里有笔记（S1_5 `check_kb` 的
   `kb_note_missing:<key>`）：键与 `bib/kb/<key>/` 一致，或 DOI 与笔记 `meta.json` 一致；新加的条目先建笔记再写进来。
2. **自动核验**（联网；`config/paper.json` 要有 `contact_email`，Crossref 礼貌池要求 User-Agent 带邮箱）：
   `verify_bib.py`。结果写 `bib/verification.json`，原始响应缓存 `bib/cache/<sha256(url)>.json`。
   - 有 DOI → Crossref `works/<doi>`（404 再试 DataCite）逐字段比：题名 ≥ 0.95、首作者姓、年份、出版物名（规范化 + 常见缩写归一后相等）、出版物类型。
     全对 `verified`；有一项对不上 `conflict`；有字段无从比（远端没刊名等）`unverified`。
   - 无 DOI（期刊/会议/书/学位论文）→ 题名检索 3 条：召回 title ≥ 0.9；**唯一**候选且 title ≥ 0.95 ∧ 首作者 ∧ 年份 ∧ 类型 ∧ 刊名同一
     → `verified` 并**只回填一行 `doi = {…},`**（其余字节不动）；否则 `unverified` + `candidates[]`。
   - 无 DOI 的报告/标准/misc → 不查，直接 `unverified`，走人工。
   - 网络故障（超时/5xx/429）≠ 未命中：身份**保留上次**，`network.status=network_error`，闸记 warn。
3. **跑闸看缺口**：`check_bib.py --target review`。
4. **人工确认**（`unverified` / `conflict` 的条目）：核对原文后写 `bib/confirmations/<key>.txt`（用户本人或 agent 起草均可，
   「姓名」如实写），把依据材料（PDF、官网截图、出版社页面存档）放进项目（建议 `bib/materials/`），然后跑
   `bib_confirm.py --key <key>`（agent 起草而姓名写人名的加 `--by-agent`）。
5. **定位表** `config/positioning.md`：每行一条最接近工作，最后一格给依据标记 `[bib:key p.X §Y]`。
   **每一行**都要有 `claims_supported`：在该文献的确认文件里写「论断: <把这一行原样粘贴>」「定位: p.X §Y」，
   再跑 `bib_confirm.py --key <key>`（身份已自动核定的加 `--claims-only`，身份记录不动）。
6. `harness_run.py run S2 --target review`（再 `--target submission`）。
7. **S5**：写完正文 → `build_citation_candidates.py`（runner 在 J9 复核前调，也可手跑）→ J9 section 复核 → `check_citations.py`。
   正文里做比较的引用句（outperform / superior / unlike / lacks / fails / cannot / first / only / novel / better than / worse than）：
   - 要么在句末同一行加注释标记 `% [bib:key p.X §Y]` 并在确认文件里登记这句（「论断: <本句原样>」）；
   - 要么经 J9 section 复核 `pass`（记录 `target_ids` 含 `claim:<该句 claim_digest>`）。

### 确认文件格式（人或 agent 写；这里只给格式，不给内容）

```text
姓名: <实际确认人：人的真实姓名，或 agent 起草时写代理名>
日期: 2026-09-20                  # YYYY-MM-DD，不得晚于今天
材料: bib/materials/<文件>          # 项目内的依据材料；只记 sha256
备注: <核对了什么>                  # 可选

论断: <定位表那一行原样粘贴 / 正文那一句原样粘贴>   # 可重复
定位: p.3 §2                       # 每条论断必填
原文: <被引文献里的原句>              # 可选
知识库: <KB 键> <可引句定位>          # 可选（W10-B）：由 bib/kb/<KB 键>/notes.md「可引句」里这一句支撑
```

「知识库」行让论断支持**超出题名层面**：`bib_confirm` 先确认笔记与那一句存在（不存在 → 拒绝 `kb_support_unknown`，
一字不写），登记为 `claims_supported[].support_from_kb = {key, location, quote, quote_sha256}`（W10-D 起 `quote` 必填 =
那一句可引句的原文，复核人在证据包里直接看到它）；`check_bib` 复核那一句仍在、未改（`kb_support_unbacked`）、记录的
`quote` 与 `quote_sha256` 一致且 ≤ 15 词（`kb_quote_mismatch`），人类可读输出给 `kb_backed_claims=N … other_claims=M`。
那一句本身是存档摘要/全文里的原句，由 S1_5 `check_kb` 核（同名 `kb_quote_mismatch`）。定位表写着「据已核定题名」的行，
读过原文后改成引笔记里的可引句。

**W10-D 之前登记的记录没有 `quote`**：先 `bib_confirm.py --backfill-quotes --dry-run` 看能填几条（按 `quote_sha256`
从笔记「可引句」里找回原句），再去掉 `--dry-run` 写入；填不上的（笔记里那一句登记后改过）逐条报 `kb_quote_unfilled`，
核对笔记后对该键重跑 `bib_confirm.py --key <键>`。回填只动 `support_from_kb.quote`，别的字节不动。

**节复核看得到知识库**（W10-D）：S5 `section` 复核包（与终审 G3 带 J9 的包）对正文 `\cite` 的每个键附上
`bib/kb/<key>/notes.md`、`abstract.txt`、≤ 200 KB 的 `fulltext.txt`，没有笔记的键列进清单 `kb_missing`。J9 据此核
「超出题名的归属与存档摘要/笔记相符；只有题名可依的引用只承载题名本身」。这些文件进复核指纹：**改一条笔记或摘要，
引它的节复核记录失效**，要重新复核。

规范化：论断去掉 `[bib:…]` 标记、LaTeX 注释、多余空白后算 `claim_digest`；表格行按格规范化，
所以把定位表那一行连同 `|` 与依据标记原样粘进来就能对上。**改了定位行或正文句子 → 摘要变 → 要重新确认。**

## 必跑命令

```bash
export SCI_PROJECT=projects/<项目名>
r() { uv run --python 3.12 --with-requirements requirements.txt python "$@"; }   # bash/zsh 通用

r lib/scripts/verify_bib.py                     # 联网核验（缺省先读缓存）
r lib/scripts/verify_bib.py --offline           # 只读缓存，一次网络也不发
r lib/scripts/verify_bib.py --refresh --key k1  # 强制重取某几条
r lib/scripts/check_bib.py --target review      # S2 闸（只读、不联网）
r lib/scripts/bib_confirm.py --key csg2026      # 登记确认文件（姓名是代理名 → 自动记 by_agent）
r lib/scripts/bib_confirm.py --key hyndman2006 --claims-only
r lib/scripts/bib_confirm.py --key k1 --by-agent              # agent 起草、姓名写人名时如实记 by_agent（--trial 是兼容别名）
r lib/scripts/bib_confirm.py --backfill-quotes --dry-run      # W10-D：旧记录缺 support_from_kb.quote → 只报能填几条
r lib/scripts/bib_confirm.py --backfill-quotes                # 按 quote_sha256 从笔记回填（锁内原子写；填不上的报 kb_quote_unfilled）
r lib/scripts/harness_run.py run S2 --target review

r lib/scripts/build_citation_candidates.py      # → 台账/citation_candidates.json（J9 输入）
r lib/scripts/check_citations.py --target review  # S5 引用闸
```

## 产物与闸

| 产物 | 谁写 |
|---|---|
| `paper/refs.bib` | 人/代理从参考文献表转写；`verify_bib` 只回填缺失 DOI |
| `bib/verification.json` | `verify_bib.py`、`bib_confirm.py`（项目锁内原子写，写前过 schema） |
| `bib/cache/*.json` | `verify_bib.py`（原始响应信封：kind/url/http_status/fetched_at/response） |
| `bib/confirmations/<key>.txt`、`bib/materials/*` | 人或 agent（来源记 `by_agent`；材料须真实核对过） |
| `config/positioning.md` | 人/代理起草；每行的支持性在确认文件里登记 |
| `台账/citation_candidates.json` | `build_citation_candidates.py`（只有内容，无状态/时间戳） |

`check_bib.py`（S2）：

| rule | severity | review | submission | 怎么闭合 |
|---|---|---:|---:|---|
| `bib_parse_error` | error | 2 | 2 | 修 bib 语法（括号配对） |
| `key_duplicate` | block | 2 | 2 | 删掉或改名重复的那条 |
| `required_field_missing` | block | 2 | 2 | 按类型补字段（article: author/title/journal/year；inproceedings: …/booktitle/…；techreport/misc: title、institution\|howpublished、year、url\|note） |
| `identity_unverified`（缺口 `bib:<key>`） | gap/block | 1 | 2 | 自动核定不了：核对原文后写确认文件（人或 agent）+ `bib_confirm`；或修正条目重跑 `verify_bib` |
| `identity_conflict`（缺口 `bib:<key>`） | gap/block | 1 | 2 | 看 `conflict_note`：条目写错了就改条目重跑；DOI 错了查准再改（不得编造）；确属同一文献写确认文件后 `bib_confirm` |
| `identity_record_stale` | block | 2 | 2 | 条目的题名/作者/年份/刊名/DOI 改过，或匹配器升级：重跑 `verify_bib`（人工的重跑 `bib_confirm`） |
| `identity_record_unbacked` | block | 2 | 2 | 自动核定记录与缓存原始响应对不上：联网重跑 `verify_bib --refresh --key k` |
| `manual_record_incomplete` | block | 2 | 2 | 人工记录缺人/时/材料（格式问题；确认人是 agent **不**触发）：补全确认文件后 `bib_confirm` |
| `manual_record_unbacked` | block | 2 | 2 | 人工记录/论断记录与确认文件或材料摘要不符：重跑 `bib_confirm`（材料换了就是换了，要重新确认） |
| `positioning_claim_unsupported` | block | 2 | 2 | 该行补 `[bib:key p.X §Y]`；在确认文件登记该行论断与定位后 `bib_confirm` |
| `positioning_empty` | block | 2 | 2 | 写定位表（至少最接近的几项工作） |
| `bib_verification_invalid` | block | 2 | 2 | 有人手改了 verification.json：删掉坏记录重跑脚本 |
| `bib_network_error` | warn | 1 | 1 | 联网后重跑 `verify_bib`（不影响资格） |
| `kb_support_unbacked` | block | 2 | 2 | W10-B：`support_from_kb` 指向的笔记没了、那一句可引句没了或改过：核对笔记后重跑 `bib_confirm` |
| `kb_quote_mismatch` | block | 2 | 2 | W10-D：`support_from_kb` 缺 `quote`（旧记录 → `bib_confirm.py --backfill-quotes`）、`quote` 与 `quote_sha256` 不符（手改过）或超过 15 词：回填或重跑 `bib_confirm` |
| `bib_missing` / `positioning_missing` | error | 2 | 2 | S2 产物缺失 |

`check_citations.py`（S5）：

| rule | severity | review | submission | 怎么闭合 |
|---|---|---:|---:|---|
| `cite_key_unknown` | block | 2 | 2 | 键写错了改对；缺条目就回 S2 加并核验 |
| `citation_claim_unsupported` | block | 2 | 2 | 带 `[bib:key]` 的句子要有同摘要（且同定位）的 `claims_supported`：在确认文件登记这句后 `bib_confirm` |
| `citation_support_unreviewed`（缺口 `citation_support_unreviewed:<节>:<行>`） | gap/block | 1 | 2 | 加标记并登记支持，或经 J9 section 复核 `pass`；改了句子要重新复核 |
| `unused_entry` | warn | 1 | 1 | 删掉没引的条目，或 `\nocite` |
| `bib_missing` / `bib_parse_error` | error | 2 | 2 | — |

「已复核」只看**最新**一条覆盖该句 `claim_digest` 的有效 J9 section 记录（`status=valid`，由 runner 跑闸前在锁内刷新）；
最新一条是 `needs_fix` 就不算，不挑历史 pass。

## 常见坑

- **Crossref 未命中 ≠ 文献不存在。** NeurIPS/ICML 等会议论文多数没有 DOI，检索召回不到很正常 → 人工确认，不是删掉。
- **「差不多像」不是核定。** title 0.92 的唯一候选、两个 ≥0.9 的候选、刊名缩写不在归一表里——都转人工。
  别为了让它自动过去而改条目去迎合候选。
- **改 bib 条目会让身份记录失效**（`identity_record_stale`）。改 `pages`/`volume`/`note` 不会；改题名、作者、年份、刊名、DOI 会。
- **`--offline` 不等于核验过**：无缓存的条目只会记 `not_attempted` + `unverified`。
- **`bib_confirm` 是整份替换论断**：确认文件删掉一条论断再登记，`claims_supported` 也少一条。
- **定位行一改就要重新确认**：论断摘要按整行（去依据标记）算，改一个字就对不上。
- **比较句写在注释里的标记要紧跟在句末同一行**：`… \cite{k}. % [bib:k p.3 §2]`；标记归属于紧挨在它前面的那一句。
- **`cite_key_unknown` / `unused_entry` 在 S5 查，不在 S2**：S2 的指纹不含正文（§6E-29），把正文检查放进 S2 会让 S2 结论依赖一个不进指纹的输入。
- **refs.bib 一改，S1_5 也 STALE**（W10-B）：S1_5 的 `check_kb` 按 refs.bib 查笔记，refs.bib 经 `{project}/paper/refs.bib`
  规则输入进 S1_5 指纹。顺序：先建笔记（S1_5）→ 写 refs.bib → 重跑 S1_5 → 跑 S2。
- **改笔记 = 改复核输入**（W10-D）：`bib/kb/<key>/notes.md` / `abstract.txt` / `fulltext.txt` 进引它那一节的复核指纹，
  改了那一节的 section 记录失效；可引句改了，登记它的 `support_from_kb` 还要重跑 `bib_confirm`（`kb_support_unbacked`）。
- **闸只读**：`check_bib` / `check_citations` 写任何文件都是 bug；缺口由 runner 落盘。


## agent 起草的文献确认（用户 2026-09-23 决定；取代 2G「试用稿模式」）

只要 idea 和实验是作者自己做的，agent 起草文献确认没问题：**不需要 `trial_mode`**，正式项目同样适用。
禁止整体移除，来源如实记录（记录不是闸）。

| 规矩 | 细节 |
|---|---|
| 谁能写确认文件 | 人或 agent；「姓名」写实际确认人（agent 起草就写代理名，或写人名 + `--by-agent`） |
| 格式要求（照旧退 2） | 确认文件缺 → `confirmation_missing`；姓名/日期/材料缺或格式错 → `confirmation_invalid`；材料不在项目里 → `material_missing` |
| 材料 | 仍要有且真实：agent 起草的写 `bib/materials/<key>_*.txt`，内含核对说明（据 refs.bib 与能核对的公开元数据，写明哪些没读原文） |
| 记录 | 代理名或 `--by-agent`（`--trial` 为兼容别名）→ `identity.verified_by` 与每条 `claims_supported[].verified_by` 带 `by_agent: true`；人确认的不带 |
| 闸 | `check_bib` 不因来源报任何 finding（`trial_confirmation` 已废止、代理名不再触发 `manual_record_incomplete`）；人类可读输出一行 `info: … agent_confirmed_count=N … human_confirmed_count=M` |
| 对外 | 审阅稿 README 状态摘要写「文献确认：N 条由 agent 起草、M 条由人确认（by_agent 记录，计入 AI 使用披露）」 |
| 旧记录 | 2G `--trial` 写下的记录（`agent(trial)`、`trial: true`）照样算数，并计为 agent 起草；无需重写 |
| 不能做的 | 编 DOI、手改 `verification.json`、删 `bib/cache/`、把 agent 起草的确认写成人名又不加 `--by-agent`（冒充人工核验）；原文没读过的比较性表述不写（写「未核（原文未读，不作对照）」或删掉） |
