# SCI 写作 Harness

把一个已完成的研究项目（代码、数据、结果表、中文技术报告）变成一篇可投 IEEE Transactions 类期刊的英文论文（LaTeX / IEEEtran，tectonic 编译），并承接后续返修。

它面对的核心风险不是「英文写不好」，而是**说了不该说的、漏了该证的**：正文里的数字没有出处、文献条目是编的、审稿人问的那句「你的对照公平吗」没有人检查过、结论比数据走得远。这类问题在投稿前看不出来，在审稿意见里会一次性爆发。

![S0–S6 阶段 DAG](docs/images/architecture.png)

**当前状态**：v0.2.0 切片 2（审阅稿 PDF 全链路）已验收，2F 集成冒烟跑通。阶段表 v2 里 S0–S6 `enabled:true`，S7（投稿包装配）、S8（返修）`enabled:false`。

验收句仍是 **`publication_eligible=false`**——pending 证据、未人工确认的文献定位、缺记录的独立复核、未实施的必要检查（期刊范围、对照公平）都是缺口。**未执行的必要检查不会被其他通过记录覆盖。这不是失败，是「还不许投稿」。**

---

## 一、技术详述

### 1.1 两个独立状态：review 与 submission

这是整套东西最反直觉、也最重要的设计。**「可以给别人看」和「可以投出去」是两个不同的状态**，不是一个状态的两个形容词。

- `--target review`：允许生成审阅稿（PDF 首页带 `NOT FOR SUBMISSION` 水印），供人读、供人挑错
- `--target submission`：允许进投稿流程

`run <S> --target T` **只写 T 那个槽**。`status` 并排列出两列，你可以清楚看到「审阅槽已过 6 个阶段、投稿槽只过了 2 个」。这个双槽结构的价格是多一倍的跑动成本，换来的是**不能拿审阅状态冒充投稿状态**这一条硬保证。

退出码由 `lib/core/protocol.exit_code()` **唯一实现**，runner 与钩子都调它，不各自解释。一条闸报什么码，全系统只有一个答案。

![双槽：一份证据，两条交件路径](docs/images/slots.png)

看图的方式：两列各走一遍同样的九个阶段，中间那条虚线不是通道，是**不可越过的边界**——`run` 一次只在一列里前进一格，永远不横着走。左列可以停在 S5，右列自己跑到 S6，两边的进度各记各的。共享的只有底层的证据台账，不共享任何进度与判定。这样设计防的是一个人的本能：审阅稿大体齐了，顺手就当成投稿稿继续往下推。

### 1.2 指纹与失效传播

每个阶段的 PASS 都带一个指纹。指纹的定义是：

```
fingerprint(X, T) = sha256(闭包产物 + 规则输入(阶段表/判断项/schema/画像) + 上游同槽摘要)
```

三条规则决定了它的行为：

| 规则 | 后果 |
|---|---|
| PASS 槽的指纹算出来对不上 → **STALE** | 改了上游产物，下游自动失效，不需要人记得去重跑 |
| 传播方向**只朝下** | 上游不会因为下游变化而失效 |
| 传播**穿过 `enabled:false` 节点** | S7/S8 关着，不影响 S6 的失效判定能传到底 |
| **可重建索引不进指纹** | 索引类文件删了能重建，不该让它变化导致全链失效 |

一个具体的坑：S1_5 的 `check_kb` 要读 S2 的 `paper/refs.bib`。如果不把 `refs.bib` 记进 S1_5 的指纹，那么 refs.bib 加了新条目、S1_5 的 PASS 也不会失效——**闸的输入必须进指纹**，否则闸的结论会过期而没人知道。

### 1.3 证据台账：事实防火墙的机器实现

正文里每个**结果类数字**只能以 `\EV{键}` 宏出现，不写字面量；参数类数字登记在 `config/method_facts.json`，正文用 `\MF{fact_id}`。

台账条目的三种状态直接决定能不能往下走：

| 状态 | 效果 |
|---|---|
| 正常 | 生成 `\EV` 宏，正文引用得到数字 |
| `quarantined` | **不生成宏**——正文想引也引不到，物理上断掉 |
| `pending` | 在 `submission` 目标下**阻断** |

这条设计解决的是学术写作最难自查的一类问题：数字在正文里被手抄第二遍，就失去了与数据的绑定。`quarantined` 用「不生成」代替「禁止写」，是比判据更强的约束形式——判据可以绕过，宏不在就是引不到。

![证据台账：三态就是三种取数权限](docs/images/ledger.png)

这张图把「状态」和「取数权限」画成了一回事：三态的意义不在标签好看，而在**宏解出来之后是什么**。正常态给数字；隔离态给空值，且要求正文显式说明「这一项记录存疑」；待定态直接中断——它不是警告，它是一次失败。右侧两个读者是同一份台账的两种用法：正文要数字，复核要坐标。

### 1.4 S0–S6 逐环节

#### S0 立项

- **动作**：`harness_start.py --new 项目名 --journal TII` 建项目，钉死目标期刊；手写 `config/paper.json`（sections、index_terms、contact_email、codex_budget、anonymous）、`config/{claims,method_facts,experiments,symbols,authorship}.json`、`inputs/登记表.json`、`evidence/ledger_spec.json`
- **闸门**：`check_scoping.py`
- **语义**：S0 判的不是「文件齐不齐」，而是**范围有没有钉住**。期刊不同，章节结构、字数、图数、匿名要求都不同。S0 没钉死，后面所有判据都失去了参照。

#### S1 证据导入与核验

- **动作**：`build_ledger.py` 建台账 → `build_evidence_tex.py` 生成 `\EV` 宏 → `build_method_facts_tex.py` 生成 `\MF` 宏
- **闸门**：`check_ledger.py`（台账结构、状态合法性）、`check_experiment_protocol.py`（实验协议完整性）
- **产物**：可编译的宏文件 + 台账视图
- **注意**：这一步不写正文。先把「所有能说的数字」锁进台账，正文阶段才只能引用、不能新造。

#### S1_5 文献检索与知识库

- **动作**：建文献知识库索引，供 S2 的定位与 S5 的引用查找
- **闸门**：`check_kb.py`
- **为什么单列一个阶段**：文献检索与「文献定位」是两件事。检索是建库（可以大量、可以粗糙），定位是要在正文里说「本研究相对某工作有什么推进」（必须精确、必须有人确认）。混在一起做，就会出现「库里有一堆文献，正文里却引了一个没人读过的」。

#### S2 文献与定位

- **动作**：`verify_bib.py` 联网核 DOI（**DOI 只能由它回填，不得编造**）→ `bib_confirm.py --key <key>` 人工写确认文件 → agent 起草的确认要标 `by_agent`，计入 AI 使用披露，但不设门禁
- **闸门**：`check_bib.py`
- **失败码**：定位论断没人确认 → `positioning_claim_unsupported` → 退出码 2
- **这一关拦的是学术不端的最常见形态**：编一条看起来合理的引用。核 DOI 是机械的，确认「这条文献真的支持我说的这句话」只能靠人，所以拆成两步，且第二步留痕。

#### S2_5 研究准入

- **动作**：`review_judgment.py --phase preflight --run` 导出证据包（**不调模型**）→ 驱动模型在**不带写作上下文的新会话**里按 `台账/reviews/pending/<id>/prompt.md` 作答 → `--ingest` 回收
- **闸门**：`check_research_readiness.py`
- **前置复核项**：J1 / J3 / J8（研究问题是否成立、方法是否够、结论是否过界）
- **为什么必须换会话**：同一个人在写完论文后判断「我的结论站得住吗」，答案几乎总是站得住。独立复核的价值全部来自**它不知道作者想听什么**。`--run` 只导出、不调模型，`--ingest` 回收，是为了让「作答」这一步可以被真人在另一个会话、甚至另一台机器上完成。
- **S2 未 PASS 时只能 `--force --reason "…"`**：强制放行只做诊断，下游全部标 `forced_upstream`——留痕，不留后门。

![独立复核：换一个会话，不带刚才的记忆](docs/images/review.png)

这条环是：导出题目与证据快照（**不含答案**）→ 换一个会话作答 → 结论连同证据坐标回流。快照里不放答案，是为了让作答者真的去读证据，而不是去猜作者想要什么结论。回流的也只有结论和坐标，不是整段推理——复核结论不能倒过来当成写作依据，否则一次独立判断会变成第二次自我确认。

#### S3 大纲与断言

- **动作**：`build_assertions.py` 建断言表 → `--freeze` 冻结
- **闸门**：`check_outline.py`、`check_figure_spec.py`
- **冻结的含义**：断言表冻结后，正文只能引用断言、不能新加。这与投标的 `freeze_bid` 是同一个思路——让「审过的结构」与「实际写的结构」不能分叉。

#### S4 分析图表

- **动作**：`draw_figures.py --go` 让 Codex 写绘图脚本 → **控制器复现**（不是信它跑出来的图，是自己重跑脚本）→ 机械闸 → `review_figures.py --run` 导出每图待作答包 → 新会话看 PNG 作答 → `--ingest`
- **闸门**：`check_figure_style.py`、`review_figures.py --check`
- **无额度时**：`--placeholder` 出同尺寸占位图，并记 `figure_placeholder:<name>` 缺口——**缺口是数据，不是静默降级**
- **控制器复现这一步是防「图和脚本不一致」**：模型给的脚本跑出来一张图，和它描述的图，经常不是同一张

#### S5 逐节撰写

- **动作**：`build_writing_tasks.py` 拆节 → 写（数字只用 `\EV`/`\EVd`，两图先引后现）→ `review_judgment.py --phase section --run` 节级复核
- **闸门**（四道，runner 先建 `台账/citation_candidates.json` 再跑）：
  - `check_numbers.py` —— 数字必须来自宏，不许手写
  - `check_style.py --source sections` —— 文风
  - `review_judgment.py --phase section --check` —— 节级判断项复核记录
  - `check_citations.py` —— 引用完整性
- **为什么数字闸放在这一步而不是最后**：手写数字一旦落进正文，后面只能靠比对抓，而比对抓的是「不一致」，抓不到「这个数字本来就没有出处」。在写的时刻限制宏，是从源头断掉。

#### S6 拼装与编译

- **动作**（PASS 后 runner 依次调后置构建器）：`build_main_tex.py --mode review` → `compile_paper.py` → `build_review_pdf` 出 `输出/审阅稿/paper_REVIEW_ONLY.pdf` + `输出/证据缺口清单.review.md` → `export_docx` 出可编辑 Word 稿（内含 `check_docx`，不合格 S6 FAIL）→ `compare_layout`（真 Word 渲染比页数与栏几何，超差只警告）
- **闸门**（五道）：`check_compile.py`、`check_limits.py`、`check_assembly.py`、`check_layout.py`、`check_anonymization.py`
- **匿名闸**：`paper.json.anonymous:true` 时作者块必须匿名化。这一条是投稿硬要求，缺了会被直接退稿
- `run S6 --target submission` 在没从 S0 跑起投稿槽时**预期**返回 `upstream_not_passed`——这不是 bug，是双槽结构在正常工作

### 1.5 缺口清单：把「没做的事」变成可读的数据

S2_5 及之后每次 `run` 都会写 `输出/证据缺口清单.<槽>.md`，缺口按**依赖闭包向下游汇总**为 `upstream_gap:<阶段>`，同槽才汇总。

这解决的是一个很常见的心态问题：跑了很多闸、大部分绿了，人就容易觉得「差不多可以投了」。缺口清单的作用是**把没做的事一直摆在明面上**，且它不会被后来的通过记录覆盖——`publication_eligible=false` 就是这么来的。

### 1.6 技术栈与真实依赖

| 件 | 用途 |
|---|---|
| `uv` + Python 3.12 | 所有脚本。**一律 `uv run --python 3.12 --with-requirements requirements.txt python …`**，系统 Python 里没有 `jsonschema` |
| `jsonschema` | 阶段表、状态文件的 schema 校验 |
| `bibtexparser>=2.0` | bib 解析 |
| tectonic 0.17.0 | LaTeX 编译，bundle v33 锁在 lock 文件 |
| pandoc 3.11 | flat.tex → Markdown → Word，公式转 OMML |
| poppler / pypdf / pdfplumber | PDF 字体、字号、栅格、水印、版面检查 |
| python-docx 1.2.0 | Word 导出与读回（书签、公式、图） |
| Microsoft Word / LibreOffice | `compare_layout` 渲染，真 Word 优先，60 s 不返回回退 soffice |
| Codex CLI | **运行期只画图**；复核缺省交驱动模型，`reviewer: codex` 需显式选择 |

### 1.7 测试

```bash
uv run --python 3.12 --with-requirements requirements.txt python -m pytest lib/tests -q
```

实测 1428 passed + 2 failed（与文档早期声称的「1350 全绿」不符）。两条红测都打在**防假绿核心**上：负退出码与信号杀死归一。其中 `test_d6_11` 期望 `exit_code=2` 实测 0——闸被信号杀死反被当成通过，是假绿最危险的一种。这两条没修，是已知缺口。

---

## 二、本仓库的边界

只纳管框架层（`lib/`、`skills/`、`docs/`、`README.md`、`requirements.txt`、`VERSION`）。`projects/`、`案例/`、`assets/`、`logs/` 不入库。

**这里有一个必须说明的硬缺口**：阶段 DAG 的单一真源是 `assets/contracts/阶段表.json`，它不在公开仓库里。没有它，`harness_run.py` 加载阶段表会直接报「阶段表不存在」。也就是说这套东西在公开状态下**连状态都查不了**，必须先补回阶段表。

要跑起来得自建 `assets/`（阶段表、判断项、schema、期刊画像），或按 `lib/core/state.py` 的 `load_stage_table` 约定喂一个等价文件。

---

## 三、反馈与联系

- 提 Issue：https://github.com/WZ2819365003/harness_project/issues
- 邮箱：zhuowang541@gmail.com

这套东西最值得讨论的不是流程，而是「缺口怎么记」。如果你有更好的办法让「没做的事」既不被忘记、也不被误当成失败，欢迎直接开 issue。
