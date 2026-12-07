# 通用投标 Harness

技术标编制人员可以用这套工具把招标要求、技术评分项和 Word 框架连接起来。每项要求先在大纲中确定主响应位置，再分章写作、独立评审，并将技术章填入框架副本。项目负责人可以从最终文件回查对应的需求、正文、审查记录和发布清单。

本模块标识为 **2.1.1**。软件包、插件清单和 2026 年 11 月 4 日的变更记录一致。技能中的“V3”指大纲、成稿审查和交付的流程设计。版本依据见 [package.json](package.json)、[插件清单](.claude-plugin/plugin.json) 和 [CHANGELOG](CHANGELOG.md)。

## 第一章　安装与首次运行

### 1.1 安装依赖

以下命令适用于 macOS、Linux 或 WSL 的 Bash/Zsh 终端。示例使用 Python 3.12、Node.js 24 和 npm。Python 读取、检查与组装 DOCX，Node.js 把 Markdown 草稿渲染为分章 Word。先在克隆后的仓库根目录进入模块，再执行安装。

```bash
cd 通用投标Harness
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
npm ci --registry=https://registry.npmjs.org
python3 lib/scripts/harness_run.py --map
```

`--map` 列出每个阶段登记的动作、产物和实际调用的检查器。以后在新的终端使用本模块时，先进入模块目录并激活同一虚拟环境。运行完整回归测试时安装开发依赖。

```bash
python -m pip install -r requirements-dev.txt
python -m pytest lib/tests -q
```

### 1.2 用设备借阅登记案例验收安装

```bash
python3 examples/run_demo.py
```

示例生成三份原创 DOCX。采购文件把十分分配给借阅管理，技术规范书列出“登记借用”和“办理归还”，框架保留“基本信息”和“技术方案”两个一级标题。脚本在系统临时目录使用独立活动项目，输出首行给出完整位置。案例无须外部账号、模型或知识库，可以重复运行。[示例源码](examples/run_demo.py)

| 核对位置 | 可以看到什么 |
|---|---|
| `materials/` 和项目的 `inputs/归档清单.json` | 三份源文件按用途归档，清单指向本标主文件。 |
| `config/需求清单.json`、`config/评审索引表.md` | 一个需求模块、两个子功能及其主响应位置。冻结后 S0、S1、S2 均为 PASS。 |
| `输出/借阅登记演示.docx` | 分章渲染后装入框架，脚本重新打开整本，确认基本信息、两项响应及占位段替换结果。 |
| `config/门禁清单.json` | 案例特意保留独立评审这一项待办。S3 记录缺少 `config/成稿审查.json`，发布命令拒绝将预览件交付。脚本核对两次拒绝后以 0 退出。 |

## 第二章　阶段与文件

```mermaid
flowchart TD
    A["招标文件、技术规范书、Word 框架"] --> B["S0 归档、抽取需求与约束、实测格式"]
    B --> C["S1 确认方案路由、参考范式、点对点要求"]
    C --> D["S2 审查大纲、核对映射、冻结事实"]
    D --> E["S3 按块写作 → 独立评分 → 一次精修 → 配图"]
    E --> F["S4 分章渲染、装入框架、检查成品"]
    F --> G["S5 最终检查与分页复核"]
    G --> H["release 重跑终审，生成整本与发布清单"]
```

每个项目独占 `projects/<时间戳>_<名称>/`。下面的路径均相对此目录。阶段命令检查既有工作和文件，分章写作、独立评审等工作由编制人员或其 AI 宿主执行。每次修改上游产物后用 `status` 查看需要重跑的阶段。[阶段实现](lib/scripts/harness_run.py)

| 阶段 | 输入 | 编制动作 | 产物与验收 |
|---|---|---|---|
| S0 输入归档 | 招标文件、技术规范书、可编辑的 DOCX 框架，可附参考标书 | 按来源归档，提取评分及需求，实测模板格式，核对项目配置 | `inputs/归档清单.json`、`config/项目配置.json`、`需求清单.md/.json`、`项目约束.json`。S0 重跑约束抽取和模板格式检查。 |
| S1 路由 | 已确认的项目配置与评分依据 | 显式选择软件平台类、服务研究类、半软半科或通用技术类，声明参考范式，按原文决定是否逐条应答 | `project_route.py --json` 列出依据和应使用的资产。S1 运行 `--check`，未确认的自动候选或缺少的必需资产会阻止推进。 |
| S2 大纲冻结 | 需求、评分项、技术约束、适用路由 | 形成框架大纲，审查覆盖，细化可写单元，复查每条响应位置与事实后冻结 | `大纲.md`、`要素大纲对照.json`、`事实基线.json/.md`、`评审索引表.md`、`流程冻结.json`。研究与混合路由另需 `深化大纲.md`。检查覆盖、深化与冻结指纹。 |
| S3 成稿与图片 | 冻结大纲、技术原文切片、事实基线、评分表 | 为每个写作单元形成正文、表格、图位及提示词。干净上下文独立评分，一次原文精修后生成适用配图 | `草稿/*.md`、独立审查报告、`config/成稿审查.json`，有图时增加素材文件。S3 要求草稿与完成记录存在，调用 `verify_bid.py` 汇总检查。 |
| S4 Word 装配 | 分章草稿、格式绑定、图片、框架模板 | 渲染各章，将技术章装入框架副本，核对标题、表头、图片和框架原有内容 | `输出/*.docx` 及模板绑定记录。S4 要求已有 Word 并调用聚合检查。需提交整本时在配置中指定整本输出名。 |
| S5 验收与发布 | 成稿记录、草稿与整本文档 | 按终稿规则复核技术响应、编号、公式和装配结果，打开 Word 检查分页、宽表与图片可读性 | `run s5 --final` 执行终审。唯一发布命令 `release` 检查上游未过期且未强制越过，再次终审成功后写 `release/<整本输出名>` 和 `release/发布清单.json`。 |

### 2.1 参考范式与可用资产

范式 B 适用于缺少可用同域成品的项目。公开包内的排版起点、块级要素契约、四条路由的大纲示例和通用章节标尺均为合成材料。两种电网格式名称用于兼容既有配置，真实招标要求和模板实测结果决定最终版式。[公开资产说明](assets/README.txt)

范式 A 适用于已有授权成品的项目。在 `config/项目配置.json` 中指定 `"范式": "A"` 和 `"参考成品目录": "inputs/参考标书"`，准备可读的成品或 Markdown 切片，并由编制人员确认其适用章节。项目格式、写法和展开深度可以参照成品，所述技术能力、承诺和证据需由本标材料支持。截图库、客户文稿、业务素材、已认可成品及外部知识库由使用方管理。

## 第三章　在自己的项目中执行

### 3.1 建项与归档

将“招标文件.docx”“技术规范书.docx”“技术框架.docx”放入一个材料目录，设置实际路径后执行。显式 `--from` 复制来源。省略它会将模块根 `输入/` 投放区内的材料迁入新项目。

```bash
BID_INPUTS="$PWD/我的投标材料"
python3 lib/scripts/harness_start.py --new 借阅登记 --from "$BID_INPUTS"
project=$(cat .current_project)
cat "$project/inputs/归档报告.md"
python3 lib/scripts/harness_doctor.py
python3 lib/scripts/extract_requirements.py
python3 lib/scripts/extract_constraints.py
```

开工程序创建项目、分类材料、生成配置草案，并实测框架的页面与文字样式。核对归档清单里的三类主文件。如需指定分类，可在来源目录提供 `归类指引.json`，例如 `{"归类":{"附件一.docx":"技术规范书"}}`。已归档的项目可用 `python3 lib/scripts/harness_start.py` 重跑。显式使用 `--write-project` 会重建配置草案，请在确需重建时使用。

### 3.2 核准需求、评分与路由

打开项目的 `config/项目配置.json`，保留初始化生成的 `章节` 对象。在每章核对 `标题`、`draft`、`out`、`评分`、`评分项标题` 和 `评分子项`。下面是合成案例采用的顶层字段节选，可对照本标材料填写。

```json
{
  "项目名称": "设备借阅登记演示",
  "方案路由": "软件平台类",
  "范式": "B",
  "技术分总分": 10,
  "点对点应答": {"启用": false, "依据": "演示采购文件仅要求编制技术方案"},
  "框架模板": "inputs/标书模板/技术框架.docx",
  "装配模式": "整本填充",
  "整本输出名": "借阅登记演示.docx"
}
```

```bash
python3 lib/scripts/harness_run.py run s0
python3 lib/scripts/project_route.py --check --json
python3 lib/scripts/harness_run.py run s1
```

若抽取器未识别表头或叙述体，退出码 2 会提示人工整理。按原文补全 `需求清单.md` 中的 `## 模块·借阅管理` 及结构化条目，例如 `[{"module":"借阅管理","功能子项":[{"name":"登记借用","desc":"按资产编号登记借用，返回登记号。"}]}]`。低置信约束经人工逐条比对原件后，可在 `config/项目约束.补录.json` 的 `confirmed` 数组登记对应条目的 `id` 和完整 `quote`，再执行抽取。原文变化时需重新核对。

### 3.3 生成、核对和冻结大纲

将确认过的大纲写为 `config/大纲.md`。示例中的标题路径为“技术方案 → 借阅管理 → 登记借用”及“技术方案 → 借阅管理 → 办理归还”。评分项和需求叶子都应能定位到标题。软件平台类在原大纲中展开功能，研究类与混合类按路由生成独立深化大纲。

```bash
python3 lib/scripts/freeze_bid.py --prepare
```

检查候选 `要素大纲对照.json` 中的原文编号、摘句、草稿文件和标题路径，确认 `事实基线.json` 中的数值、单位与依据。完成两次大纲审查后执行冻结。

```bash
python3 lib/scripts/freeze_bid.py --freeze
python3 lib/scripts/harness_run.py run s2
python3 lib/scripts/build_packs.py
```

### 3.4 撰写、审查与交付

以 `章节` 配置指定的文件名在 `草稿/` 中保存 Markdown。各节使用 `##`、`###` 等标题层级。表题使用 `[TABLE: 表名]`，图位使用 `[IMAGE: 流程图。图中对象与关系 | 图名]`，已核实的本地图片使用 `[IMAGE_ASSET: 素材库/文件.png | 图名]`。

首次成稿交给独立评审者，记录各评分项的原文、实际响应、得分依据、缺项和修改建议。编制人员核对意见并精修一次，在项目中保存原始审查报告与处理记录，再据实登记 `config/成稿审查.json`。整理完毕后按下列顺序执行。脚本读取项目配置取得各章编号，段落编号由渲染器生成。

```bash
python3 lib/scripts/harness_run.py run s3
python3 - <<'PY'
import json, subprocess
from pathlib import Path
project = Path(Path(".current_project").read_text().strip())
config = json.loads((project / "config/项目配置.json").read_text())
for chapter_id in config["章节"]:
    subprocess.run(["node", "lib/scripts/generate_docx.js", chapter_id], check=True)
PY
python3 lib/scripts/assemble_into_framework.py
python3 lib/scripts/harness_run.py run s4
python3 lib/scripts/harness_run.py run s5 --final
python3 lib/scripts/harness_run.py release
python3 lib/scripts/harness_run.py status
```

上述装配示例适用于单一整本框架。分节框架按模板形态调用 `assemble_tech_sections.py` 或 `fill_template.py`，输出各指定分件。目前 `release` 的发布清单要求唯一整本。收到只交分件的招标要求时，按该要求核对每份输出与格式绑定，并据实记录交付方式。

## 第四章　使用 AI 宿主与定位问题

### 4.1 交给 AI 的第一条指令

在已激活依赖的终端从模块目录启动有项目文件读写权限的 AI 宿主，或在宿主中直接打开本模块。Claude 与 Codex 均可依文件路径读取同一套技能。可复制下面的任务说明，按本项目名称和当前阶段调整。[投标总纲](skills/投标总纲/SKILL.md)

> 读取 skills/投标总纲/SKILL.md 和当前阶段的 SKILL.md。先报告 .current_project、归档主文件、技术评分细则和当前门禁状态。依据原文核对每项主响应位置，把待确认的指标、材料或授权截图单列。执行本阶段动作并实际运行 harness_run.py run 对应阶段。返回命令退出码、产物路径与待处理项。成稿后另开干净上下文，传入评分依据、技术要求、事实基线和同版稿件，完成逐项评分，再依意见精修一次。

编排脚本调用本地检查程序。模型推理、文件编辑和独立上下文由宿主提供；其账号、额度与权限取决于使用方的环境。Codex 技能发现链接位于 `.agents/skills/`，可选宿主适配器位于 `.codex/hooks.json` 与 `.claude/settings.json`。钩子按宿主的项目配置及信任设置加载。直接执行阶段 CLI 也可复核门禁记录。[独立评分技能](skills/AI标书审查/SKILL.md) · [精修技能](skills/原文精修/SKILL.md)

### 4.2 配图与外部依赖

结构图与流程图可交给宿主支持的图像工具生成。证明实际能力的操作界面使用已核验、获授权的真实截图。先对当前章运行 `python3 lib/scripts/gen_image.py --draft "$project/草稿/20_技术方案.md"` 预览图位，该命令使用本地文件。实际章名取自项目配置。使用外部接口前需在所选服务开通图像能力并配置接口，显式提交才产生外部请求。[配图操作说明](skills/AI生图/SKILL.md)

### 4.3 失败如何处理

| 现象 | 处理 |
|---|---|
| 预处理退出 2 | 核对三份主文件与未识别条目，调整文件名或归类指引后在同一项目重跑。归档支持多种格式，需求与约束自动抽取主要读取 DOCX；扫描件应先转录并与原件核对。 |
| S1 返回候选路由或资产缺失 | 显式填写项目路由。范式 A 指定本项目的授权成品目录；无同域成品时用范式 B。 |
| S2 要素未唯一对应标题 | 检查主响应位置中的整条标题路径和目标章。修订大纲或映射后重新冻结，再运行 S2。 |
| 门禁显示 STALE，或下一阶段退出 3 | 输入、产物或执行规则发生变化。从最早失效的阶段重跑。用 `run s2 --dry-run` 可查看所需文件和闸门。 |
| S3/S4 有警告，终审失败 | 查看具体检查器的诊断与 `config/门禁清单.json`。在原始草稿或配置修正，再重新渲染和装配。本版已知组合模块名可能产生字面匹配误报，需回查标题和实际响应位置。 |
| 整本输出存在，release 仍返回 2 | 检查 S0–S4 是否有效且未强制越过，配置的整本名称与实际文件是否一致，再处理终审错误。 |

公开示例覆盖的边界是初始化、前三阶段、Word 渲染和发布阻断。实际项目仍须提供完整且适用的评分依据、完成独立评审、核实商务与资格材料并执行视觉验收。机械检查能够核实文件、映射、格式和部分约束；技术正确性、事实真实性和评分判断需要相应责任人复核。
