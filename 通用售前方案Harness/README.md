# 通用售前方案 Harness

本模块将客户交底、建设范围、测算依据和方案正文组织为可追溯的 Word 交付。项目可采用决策型、实施型或简报型框架。执行者先确认范围与大纲，再编制正文及图表。启用测算时，正文使用锁定结果，便于从方案数字回查参数、单位和计算过程。

模块版本为 **1.0.0**，见 [package.json](package.json)。公开版随附通用契约、合成示例与教学测算预设。[仓库版本记录](../CHANGELOG.md)

## 第一章　从合成交底发布 Word

本节在本模块目录执行，使用 Python 3.12、Node.js 和 npm。启用依赖后，合成演示可全程离线运行，无需模型账户。

```bash
python3.12 -m venv .venv
source .venv/bin/activate
npm ci
```

在干净克隆中运行下列命令。示例使用一个确定名称的新项目，方便直接定位下游文件。建项命令会拒绝覆盖已有同名目录。项目指针会切到该演示目录。

```bash
(
  set -e
  # 退出码 1 表示提示。退出码 2 或其他错误会终止演练。
  check() {
    "$@" || test "$?" -eq 1
  }
  project=projects/工单复核演示
  sample=examples/工单复核
  python lib/scripts/new_project.py 工单复核演示 --type 简报型 --chapters 试点安排 --no-costing --no-date --set-current
  python "$sample/准备配置.py"
  cp "$sample/交底.json" "$project/输入/演示交底.json"
  cp "$sample/交底.json" "$project/配置/客户交底.json"
  check python lib/scripts/harness_run.py run p0
  check python lib/scripts/harness_run.py run p1

  cp "$sample/大纲.md" "$project/预处理/大纲.md"
  python lib/scripts/figure_plan.py
  touch "$project/配置/大纲已确认"
  check python lib/scripts/harness_run.py run p2
  check python lib/scripts/harness_run.py run p3a

  cp "$sample/01_试点安排.md" "$project/草稿/"
  check python lib/scripts/harness_run.py run p3
  check python lib/scripts/release.py --stage-only
  check python lib/scripts/harness_run.py run p4
  check python lib/scripts/harness_run.py run p5
  python lib/scripts/harness_run.py status
  ls "$project/输出/"*.docx
)
```

此次演练将“大纲已确认”作为合成样例的预审结果，并按配置跳过测算，最终应得到 `projects/工单复核演示/输出/工单复核演示.docx`。打开文档可看到试点安排、复核范围和试点验收说明。阶段记录保存于 `配置/门禁清单.json`。真实项目须在用户确认后建立大纲确认文件。

## 第二章　阶段依赖与产物

![售前方案编制、装配及发布阶段](docs/images/architecture.png)

| 阶段 | 输入与处理 | 阶段产物与校验 |
| --- | --- | --- |
| P0 客户交底 | 用 `new_project.py` 创建项目，在 `输入/` 保存原件。根据交底把需求、边界、目标和依据写入项目配置。 | `配置/客户交底.json`、`配置/项目配置.json`。预检反馈配置缺项和目录问题。 |
| P1 类型路由 | 按交付目标选决策型、实施型或简报型。登记有权使用的同类案例或外部参照。没有适用案例时在配置说明依据。 | `项目配置.json` 中保留框架和参照理由，供下游大纲与写作使用。 |
| P2 大纲与图表计划 | 在 `预处理/大纲.md` 列章节目标、写作单元和预设图表。用 `figure_plan.py` 生成配图图谱。 | 大纲、`配置/配图图谱.json`、用户确认后的 `配置/大纲已确认`。页数预算随阶段检查。 |
| P3a 测算 | 启用测算时，将参数、量纲和现金流写入 `配置/测算模型.json`。调用测算脚本校验、计算和生成可回填的数据。 | `配置/锁定载荷.json`。如配置声明关闭测算，阶段记录 `SKIPPED`。 |
| P3 撰写 | 依据已确认大纲和事实来源分章撰写，再补图表及素材来源。测算章使用 P3a 的锁定结果。 | `草稿/*.md`，经文风、颗粒度、公式、数值、事实与图表检查。 |
| P4 装配 | 先用 `release.py --stage-only` 在暂存区渲染，再运行 `harness_run.py run p4` 检查编号、文风和草稿同步。 | `中间件/待发布/最近装配.json` 指向本次生成的 DOCX。 |
| P5 验收和发布 | 复核阶段状态与成品，复用有效装配件或按规则重建，登记发布结果。 | `输出/*.docx` 和 `配置/.built_by_harness.json`，供下次判断文件来源及是否安全覆盖。 |

当草稿或上游材料变更时，`status` 按受影响环节报告 `STALE`。例如，修改正文后，应从 P3 重新检查并装配，确保正式输出对应最新正文。查看状态和下一步使用下列命令。

```bash
python lib/scripts/harness_run.py --map
python lib/scripts/harness_run.py status
python lib/scripts/harness_run.py next
```

## 第三章　接入实际项目

### 3.1 初始化、路由和确认

实施型和简报型应显式指定章标题。决策型可从预设骨架开始。先建项，再把原始资料与整理后的交底分别存入 `输入/` 和 `配置/`。仅在当前会话需要选中该项目时使用 `--set-current`。续跑前核对 `.current_project` 指向期望目录。并行编制多个项目时使用独立克隆，以隔离该指针。

```bash
python lib/scripts/new_project.py 巡检试点 --type 实施型 --chapters "现状与目标,总体设计,实施与验收" --set-current
project="$(cat .current_project)"
python lib/scripts/harness_doctor.py --project "$project"
```

根据预检意见填写配置。依次使用 `run p0` 和 `run p1` 检查交底及路由。为每章指定解决的问题、事实来源、内容边界和预计图表；图谱生成后由用户确认。实际编制时可使用已授权的案例、模板和图像文件，参照应在配置及素材记录中可定位。[方案总纲](skills/方案总纲/SKILL.md)

### 3.2 启用收益测算

已有测算依据时，填写 `配置/测算模型.json`，从项目中登记实际范围、参数单位和来源。教学预设演示基于工作量和单位成本计算年折算价值，其数字仅用于练习。可先运行 `python lib/scripts/build_cost_model.py --help` 熟悉可用命令，按测算技能准备模型与适用的结果层。[教学测算预设](assets/presets/测算预设/公开教学.json) · [收益测算技能](skills/收益测算/SKILL.md)

```bash
python lib/scripts/build_cost_model.py validate
python lib/scripts/build_cost_model.py compute
python lib/scripts/harness_run.py run p3a
```

用 `python lib/scripts/build_cost_model.py render 7` 生成收益、支出和净收益表，也可通过 `render 8` 生成现金流表。修改参数后重跑计算与校验。P4 需要正文和测算阶段均已满足当前项目配置。

### 3.3 撰写、复核与交付

正文按分章任务写入 `草稿/`，先说明问题、方案及适用条件，再处理图表、公式和素材引用。图表工具可先检查计划及素材，实际调用外部图像服务时需要相应账户。跑完 P3 后先暂存装配，再执行 P4 和 P5，依据装配清单、发布记录和 Word 文件逐项核对交付件。[逐块撰写技能](skills/逐块撰写/SKILL.md) · [图像操作说明](skills/AI生图/SKILL.md)

### 3.4 由 AI 执行当前阶段

> 使用售前方案 Harness 整理我提供的巡检资料。先根据方案总纲创建实施型项目，确认原始材料、项目路径与预期交付边界。建立交底和案例参照记录，完成 P0、P1。按章列出问题、来源、正文边界和拟用图表，生成图谱后停在待确认大纲。返回大纲路径、阶段状态及需要补充的材料。

AI 运行阶段命令后应读取诊断和产物路径。遇到待确认项时记录所缺条件，待用户补充后恢复。完整案例库、正式报价与企业模板由各项目提供。公开示例验证建项、阶段推进、Word 装配和发布。实际结论仍需用户核对来源与适用条件。

## 第四章　维护验证

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q lib/tests/test_harness_run.py lib/tests/test_release.py lib/tests/test_page_budget.py
```

上述测试覆盖阶段依赖、状态更新、页数预算和发布。完整历史套件另包含对内部认可稿、历史意见台账、素材基准和宿主钩子的测试，这些用例需要原开发环境。更新公共契约时，根据检查器报告核对规则及其指纹。[公共写作契约](assets/contracts/报告体契约.md) · [问题反馈](https://github.com/WZ2819365003/harness_project/issues)
