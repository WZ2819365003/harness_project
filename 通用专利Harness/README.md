# 通用专利 Harness

本模块将发明人的技术材料整理为七章专利技术交底书，交付物包含可编辑的 Word 正文、公式、表格和附图。每个技术支柱在背景缺陷、发明目的、技术方案、实施例和效果中使用同一标识。审阅者可以沿编号核对一项改进的动机、实现方法和验证依据。[阶段指引](skills/专利总纲/SKILL.md)

## 第一章　从公开样例生成 Word

以下命令在本模块目录运行，使用 Python 3.12、Node.js 和 npm。在 macOS 或 Linux 中打开终端，创建环境并安装依赖。

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
npm ci
```

仓库提供一份循环水泵调节方法的测试配置、大纲和七章草稿。以下命令将其复制至独立临时目录。渲染器读取该目录中的配置和草稿，保留临时目录内的 Word 文件供打开检查。

```bash
export PATENT_PROJECT="$(mktemp -d)"
mkdir -p "$PATENT_PROJECT/config" "$PATENT_PROJECT/草稿"
cp lib/tests/fixtures/小样本_config.json "$PATENT_PROJECT/config/项目配置.json"
cp lib/tests/fixtures/小样本_大纲.md "$PATENT_PROJECT/草稿/00_大纲.md"
cp lib/tests/fixtures/小样本/*.md "$PATENT_PROJECT/草稿/"
python lib/scripts/check_outline_coverage.py
python lib/scripts/check_pillar_alignment.py
node lib/scripts/generate_docx.js
ls "$PATENT_PROJECT/输出/"*.docx
unset PATENT_PROJECT
```

该样例有一个技术支柱、两个子点。打开 Word 后可看到七章正文、四张表和六个行间公式。三个图位保留提示词，便于在接入生图服务之前审阅结构。要验证真实位图的嵌入、表头审计、终审门禁以及两个应被拒绝的反例，可运行下列测试。它使用临时项目和测试位图，无需外部模型账户。

```bash
python -m pytest -q lib/tests/test_e2e_smoke.py
```

## 第二章　从交底材料到验收报告

六阶段以项目文件为交接依据，阶段间的检查脚本构成闸门。写作任务遵循“两阶段不可倒”的顺序，先完成文本检查，再补齐配图。

![专利交底书从建项到终审的六个阶段](docs/images/architecture.png)

| 阶段 | 输入与处理 | 产物及进入下一阶段的条件 |
| --- | --- | --- |
| 1. 交底理解 | 归档发明名称、原始资料，提取文档文字和图像。发明人说明技术问题及实现原理，执行者核对背景检索记录。 | 在 `config/项目配置.json` 中登记缺陷、支柱、子点和关键区别，在检索底稿中记录来源。 |
| 2. 大纲生成 | 按七章规划技术内容，将 `[D1]`、`[P1]`、`[P1-1]` 等锚标记写入对应条目。 | `草稿/00_大纲.md` 通过结构覆盖与支柱贯通检查。若实施例缺少对应支柱，返回大纲补齐。 |
| 3. 前置审查 | 按支柱生成检索式，实际检索后登记对比文献、共同特征、关键区别和风险等级。 | `config/检索结果/` 和 `config/授权前景分析.md` 有可追溯记录。高风险且未处置的支柱会阻断撰写。 |
| 4. 逐块撰写 | 按缺陷、支柱或子点拆写作任务。先完成正文及必要表格，再核对提示词和真实位图。使用算例模型时，从同一份结果生成事实表和数值台账。 | 七章 Markdown 分别落入 `草稿/`。写后检查按文本、配图、成稿三个模式核验，提示具体章节及问题。 |
| 5. 拼装出件 | Node.js 渲染器读取正文与格式预设，生成 Word 数学公式对象，连续编号图表并嵌入图片。 | 在 `输出/` 生成交底书。装配对账核对缺章、漏图、漏表等问题，表头检查单独报告折行情况。 |
| 6. 终极审查 | 重新核对成稿、数值和配图，再由独立复核者检查技术论述与证据的一致性。 | 生成 `输出/验收报告.md`。按报告区分机械检查结果、待核判断项与需整改事项，修改后重新验收。 |

例如，若 `P1` 在第五章定义了一种调节方法，但第六章没有对应实施过程，结构完整的七章仍可能在贯通检查中被拒绝。回到大纲补入对应实施过程，再从受影响的环节重跑。

![缺陷、目的、方案、实施例和效果之间的支柱对应关系](docs/images/pillars.png)

## 第三章　建立自己的项目

### 3.1 初始化和指定工作目录

将 `--from` 后的路径替换为自己已有的资料目录。仅有题目时可以省略该参数。新项目默认成为当前项目，配置中的占位内容须根据交底材料填写。

```bash
python lib/scripts/harness_start.py --new 样机标定 --topic "一种传感器的分段标定方法" --from "/path/to/materials"
export PATENT_PROJECT="$(cat .current_project)"
python lib/scripts/preprocess.py
python lib/scripts/retrieve_prior_art.py --init
```

多个任务并行时，建项加 `--no-switch`，并将输出中的项目路径设为本会话的 `PATENT_PROJECT`。在 `inputs/` 存原件，在 `config/` 记录来源与配置，在 `素材库/` 存图。用 `--switch 项目名片段` 可恢复已有项目。

### 3.2 按实际产物逐步运行

以下命令按所处阶段使用。填写检索底稿和项目配置后，按公开大纲模板编制七章大纲再运行前两项校验。生成风险分析表后须先完成真实检索与评估，再运行风险检查。

```bash
python lib/scripts/retrieve_prior_art.py --check
python lib/scripts/check_outline_coverage.py
python lib/scripts/check_pillar_alignment.py
python lib/scripts/build_search_queries.py --write
python lib/scripts/analyze_grant_prospect.py --init
# 填写各支柱的检索记录与分析表
python lib/scripts/check_grant_risk.py
python lib/scripts/build_writing_tasks.py --chapter 5 --write
```

第五章按子点生成任务书。执行者依据任务书写入分章草稿，完成正文后运行文本检查，补配图后运行配图检查。交件前应把图片占位更新为可核实的 PNG 或 JPEG 引用。模型复核需要本机可用的 Codex CLI 和相应模型权限。

```bash
python lib/scripts/check_draft_scope.py --stage text
# 完成图表后继续
python lib/scripts/check_draft_scope.py --stage visual
node lib/scripts/generate_docx.js
python lib/scripts/check_assembly.py
python lib/scripts/check_table_headers.py --min 0.70
python lib/scripts/verify_patent.py --final
# 配图和判断项分别独立复核，复核记录供验收汇总
python lib/scripts/check_figure_review.py --run
python lib/scripts/check_judgment_review.py --run
python lib/scripts/acceptance_check.py --write
```

### 3.3 AI 调用示例

> 使用通用专利 Harness 整理我提供的传感器标定材料。先读取专利总纲和交底理解技能，核对材料路径并建项。列出技术支柱、各自对应的缺陷、证据出处和待确认事项。运行到大纲覆盖及支柱贯通检查后暂停，返回项目目录、大纲路径和检查结果。

模型从总纲进入当前阶段的技能，再调用本章脚本。遇到待填检索记录、缺少数据或未复核的判断项时，应返回文件路径、待补事实和恢复命令。正式使用的技术事实与判断由发明人及代理师核实。[写作任务要求](assets/contracts/块级要素契约.md) · [终审与验收说明](skills/终极审查/SKILL.md)

## 第四章　版本与验证

模块版本为 **1.2.0**。1.1.0 加入行间公式和分章颗粒度要求。1.2.0 加入共享算例数据层、数值台账和判断项复核。运行 `python -m pytest -q lib/tests` 可检查完整的模块回归套件。公开发行快照与其他模块的对应关系见[仓库版本记录](../CHANGELOG.md)。
