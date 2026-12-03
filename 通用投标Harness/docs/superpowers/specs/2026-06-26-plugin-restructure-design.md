# 通用投标 Harness 插件化重构 · 设计

- 日期：2026-06-26
- 分支：`refactor/plugin-restructure`（基线 `db3ddcf`）
- 决策：Approach A（扁平 phase-skills + 共享 lib/assets，CC 原生 skill 做按需加载）
- 风险胃口：激进（有分支 + 备份，崩了可复原）

## 1. 背景与目标

Harness 当前是"意大利面"：规则散落 `roles/` + `workflow/`(7文档) + `方法论.md` + `skills/*/references/` + `prompts/`；3+ 份重叠总览文档（README/仓库结构/方法论/流水线总览）无单一权威；30+ 脚本平铺在 `scripts/`；引擎/知识/数据/资产在根目录混杂；中英目录命名不一；`输入/` 是单项目时代死目录。

**双目标（同一结构解决）**：
1. **Agent 按需加载**：每个流水线阶段=一个 CC skill，SKILL.md 只在该阶段触发时加载该阶段的规则/契约/模板（原生 lazy load），不再一股脑或乱翻。
2. **人类可维护**：目录即架构、职责清晰、单一真源、好导航。

**工程原则**：关注点分离·分层架构、单一真源(DRY)、高内聚低耦合、渐进式披露、约定优于配置、可插拔模块、可测试。

## 2. 目标架构

整个 repo = **一个 Claude Code 插件**，三层 + 一组 phase-skills：

```
通用投标Harness/
├── .claude-plugin/plugin.json     # 插件清单（name/description/skills/hooks）
├── README.md                      # 唯一入口：目录地图 + 指向"投标总纲"
├── skills/                        # 知识层：每阶段一个 skill（按需加载）
│   ├── 投标总纲/                  # 入口 skill：流程总览 + 按阶段路由 + 方法论红线
│   ├── 标书理解/                  # 输入预处理·招标理解·init config·串味黑名单·业务素材库
│   ├── 大纲生成/                  # 硬提取软生成·coverage闸·大纲范例
│   ├── 逐块撰写/                  # 两阶段(纯正文→图表)·块级要素契约·深度闸·三类图·素材直插
│   ├── 拼装出件/                  # generate_docx·assemble·insert_screenshots
│   ├── 终极审查/                  # verify_bid·对标审·要素审
│   └── 点对点应答/                # (可选) compliance·point_to_point
├── lib/                           # 引擎层：机制（行业无关，带测试）
│   ├── scripts/                   # 全部 .py/.js/.sh
│   └── tests/
├── assets/                        # 资产层：被 skills 引用的知识/数据（单一真源）
│   ├── contracts/                 # 块级要素契约、配图铁律
│   ├── methodology.md             # 方法论总纲（红线）
│   ├── presets/                   # 国网/南网
│   ├── templates/                 # 项目脚手架模板
│   ├── 大纲范例/
│   ├── 标书素材/                  # 截图素材 + 精华索引（插图脚本归 lib/scripts/）
│   └── examples/                  # 样例项目
├── projects/                      # 数据层：每个投标项目（保持不动）
└── docs/                          # 设计文档/规范（保持）
```

**删除/合并**：`输入/`（死目录）删除；`README.md`+`仓库结构.md`+`方法论.md`+`workflow/流水线总览.md` 合并去重——总览进 README、方法论进 `assets/methodology.md`、阶段 SOP 折进各 skill。`prompts/`（snapshot 机制）评估后大概率废弃。

## 3. 七个 skill（职责·触发·加载·产物接口）

每个 skill 的 `SKILL.md` 声明：何时触发、加载哪些 `assets/` 契约与 `lib/` 脚本、读什么产物、写什么产物。**skill 间不互塞上下文，只通过项目 `config/` + `草稿/` 文件交接**（产物文件=接口）。

| skill | 触发 | 主要加载 | 读 | 写 |
|---|---|---|---|---|
| 投标总纲 | 开始一个标/不确定下一步 | methodology.md、流程图 | — | 路由到下一阶段 |
| 标书理解 | 有招标输入、要开新标 | 范式A/B、输入预处理SOP、串味规则、init/preprocess 脚本 | inputs/ | config/、业务素材库.md、需求清单.md |
| 大纲生成 | 理解完成、要排大纲 | 大纲两条硬规则、大纲范例、coverage闸 | config/、需求清单 | config/大纲.md |
| 逐块撰写 | 大纲确认、要写正文 | 两阶段铁律、块级要素契约、配图铁律、素材索引、深度闸 | 大纲、业务素材库、素材库 | 草稿/<章>.md |
| 拼装出件 | 草稿过闸、要出件 | generate_docx/assemble/insert_screenshots 用法 | 草稿、框架模板、素材库 | 输出/*.docx |
| 终极审查 | 出件后/交付前 | verify_bid、对标审/要素审红线 | 草稿、产物 | 审查报告 |
| 点对点应答 | 需要应答表 | compliance/point_to_point 用法 | 招标、应答表模板 | 点对点应答.docx |

`roles/0-4` 的内容**折进对应 skill 的 SKILL.md/references**：0→大纲生成、1→标书理解、2→逐块撰写、3→终极审查、4→拼装出件。`skills/参照成品写作`+`逐块深写编排` 合并进 `逐块撰写`。

## 4. lib/ 与路径处理（关键风险点）

- 全部 `scripts/*` → `lib/scripts/`；`tests/*` → `lib/tests/`；`标书素材/insert_screenshots_*.py` → `lib/scripts/`。
- `lib/scripts/_paths.py` 是路径中枢：`HARNESS_ROOT` 改为 `Path(__file__).resolve().parents[2]`（lib/scripts → repo 根），`DATA_ROOT` 逻辑（读 `.current_project`）不变。**所有脚本经 `_paths` 取根，不各自硬编码**。
- 引用 `scripts/xxx`、`skills/逐块深写编排/...`、`templates/...`、`presets/...`、`范例/...` 的字符串路径全量 grep 改为新路径（assets/、lib/scripts/）。
- hooks：`.claude/settings.json`、`.codex/hooks.json` 里 `scripts/hook_*.py` 路径改 `lib/scripts/hook_*.py`。
- `generate_docx.js`/`assemble`/`insert_screenshots` 里 `素材库`/`截图素材`/框架模板等相对 DATA_ROOT 的路径核对不变；`标书素材` → `assets/标书素材`。

## 5. plugin.json + hooks

`.claude-plugin/plugin.json`：声明 name、description、`skills`（指向 skills/ 下 7 个）、`hooks`（PostToolUse=写后闸、PreToolUse=hook_reference_ready/font_check）。把现有 `.claude/settings.json` 的 hook 注册迁/对齐到插件清单（保留 settings.json 兼容或迁移，二选一，迁移期两边一致即可）。

## 6. 迁移计划（分步、可回滚、测试守）

每步一个 commit，每步后 `pytest lib/tests -q` 必须全绿（路径改对的硬验证）。顺序：
1. **建骨架**：建 `lib/ assets/ .claude-plugin/` 空目录与占位。
2. **搬引擎**：`git mv scripts/* lib/scripts/`、`tests/* lib/tests/`；改 `_paths.py` 根算法；跑测试（必绿）。
3. **修脚本内路径**：grep 全量 `scripts/`、`skills/逐块深写编排`、`templates/`、`presets/`、`范例`、`标书素材` 字符串引用 → 新路径；改 hooks 注册；跑测试 + 实测 `generate_docx`/`assemble`/`insert` 在南部县项目仍工作。
4. **搬资产**：`templates/ presets/ 范例/大纲范例 标书素材/ examples/` → `assets/`；契约从 skills/ 抽到 `assets/contracts/`；`方法论.md`→`assets/methodology.md`。
5. **建 skills**：建 7 个 skill 目录与 SKILL.md，折入 roles/ + workflow/ + 方法论 对应内容；合并旧两个 skill 进逐块撰写。
6. **建 plugin.json** + 迁 hooks 注册。
7. **清理**：删 `输入/`、`仓库结构.md`、旧 `roles/ workflow/ prompts/` 冗余；重写 `README.md` 为目录地图。
8. **整体验收**：67 测试全绿；南部县项目跑通"理解→大纲→写作→拼装→审查"代表性脚本；docx 仍正确渲染。

**回滚**：任何步崩 → `git reset --hard` 到上一步 commit；整体崩 → 切回 master/db3ddcf。

## 7. 非目标（YAGNI）
- 不重写任何机制脚本的算法（只搬家+改路径+折叠规则文档）。
- 不动 `projects/` 下已有项目数据与产物。
- 不引入新依赖/新框架。
