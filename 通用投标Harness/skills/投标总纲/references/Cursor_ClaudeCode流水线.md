# Cursor / Claude Code 端到端流水线

> 本文保留历史操作示例。当前阶段、路由、审查次数与出件入口以`skills/投标总纲/SKILL.md`和`harness_run.py`为准，当前接线见`docs/重构/路由说明.md`；不按本文旧循环另启流程。

> V2.1.0默认在整份材料完成后独立AI评分、原文精修一次整改，再生图组装；下文逐章“改至放行”的历史示例不作为当前执行顺序或分数放行条件。

> 豆包工作流是「5 个独立会话 + 人工传文件」；本文档把同一套五角色流水线搬到 **Cursor / Claude Code**，用 Agent 自动切换角色、hooks 自动验收，减少手工编排成本。
> **红线不变**：先大纲人工确认 → 逐章写+审+定稿 → 最后才组装 Word。

---

## 一、一次性环境准备

```bash
# 1. 在 Harness 根目录安装依赖
cd 通用投标Harness
npm install

# 2. 可选：验收脚本完整功能需 python-docx
pip install python-docx

# 3. 把方法论设为项目级 AI 背景（二选一）
ln -sf 方法论.md CLAUDE.md
# 或 cp 方法论.md CLAUDE.md
```

用 **Cursor** 或 **Claude Code** 打开 `通用投标Harness/` 根目录作为项目。

`.claude/settings.json` 已配置 hooks（Cursor 兼容 Claude Code 配置）：
- **Stop** → 每轮结束自动跑 `python3 lib/scripts/verify_bid.py`
- **PostToolUse(Bash)** → Bash 后跑 `lib/scripts/hook_font_check.py` 即时查字体

---

## 二、开工：输入 → inputs → 初始化

1. 把原始材料丢进 **`输入/`**（详见 `输入/放这里_README.md`）
2. 一键开工：

```bash
python3 lib/scripts/harness_start.py --write-project
# 或 --grid 国网 / --grid 南网
```

脚本会：归档到 `inputs/` 四类子目录 → 解析**标书模板** → 写出 `config/格式配置.json`、`config/模板解析.json`、`config/运行时配置.json`、`inputs/归档清单.json`。

初始化后立即跑预检：

```bash
python3 lib/scripts/harness_doctor.py
python3 lib/scripts/snapshot_prompts.py
```

若预检出现 `manifest_missing`、必备三件缺失、主文件不存在、范式A缺 `业务素材库.md` / `映射表.md` / `样板确认.md` 等 ❌，先补前置产物，不进入写作者；若出现模板仍指向 `输入/` 的 ⚠️，把项目配置改为 `inputs/标书模板/` 下的主文件，避免最终 Word 脱离归档模板。

`snapshot_prompts.py` 会写入 `config/prompt_snapshot/manifest.json`，记录本项目使用的 roles / skills / workflow 文件 hash，便于后续审计提示词版本。

Agent **只读 `inputs/`**，输出 Word **必须基于** `inputs/标书模板/` 主文件（见 `workflow/输入预处理SOP.md`）。

`inputs/` 子目录（归档后）：
- `inputs/招标文件/` — 含技术评分表
- `inputs/技术规范书/`
- `inputs/标书模板/` — **国网/南网章节位置从此解析，输出壳子**
- （可选）`inputs/参考标书/` → 范式 A

---

## 三、角色流水线（Agent 指令模板）

每个阶段**新开一个 Agent 会话**（或 Cursor 新 Chat），把对应 `roles/X.md` 的【系统提示词】整段贴为第一条消息，再附上该阶段需要的文件内容。

> 审查者（角色 3）务必用**独立会话 / 子代理**，不能与写作者同会话，避免自评护短。

### 阶段 ① 规划者

**贴入**：`roles/0_任务规划者.md` 系统提示词

**附上**：
- `inputs/` 招标文件、技术规范书、标书模板摘要（或全文）
- `方法论.md` 核心思想一节（若未设 CLAUDE.md）

**指令示例**：
```
请按规划者角色产出：
1. 评分骨架表
2. config/项目配置.json（按 templates/项目配置.template.json 结构）
3. config/大纲.md
4. 任务计划与风险点

写完后把 JSON 和大纲保存到 config/ 目录。
```

**⛔ 人工卡点**：确认 `config/大纲.md` 与章节顺序。已注册大纲深化资产的路由继续运行通用`深化大纲`，生成并检查`config/深化大纲.md`后再进入阶段②；当前启用状态以`project_route.py`为准。

---

### 阶段 ② 理解者

**贴入**：`roles/1_投标理解者.md`

**附上**：`config/大纲.md`、`config/项目配置.json`、全部 inputs

**指令示例**：
```
请产出并写入 config/：
- 评分点清单.md
- 需求覆盖核对表（可并入评分点清单或单独文件）
- 业务素材库.md
- （有参考）映射表.md
- （重点章铺开前）样板确认.md，明确写入“状态：已确认”
```

阶段 ② 完成后重新运行 `python3 lib/scripts/harness_doctor.py`；范式 A 仍有 ❌ 时不得写草稿。若准备进入重点章写作，还要先生成块级任务清单：

```bash
python3 lib/scripts/build_writing_tasks.py --write --activate 7.1.1
```

`config/写作任务清单.md` 里只能有一个 `active` 块。active 块代表本轮允许写入的唯一范围，不能让写作者把 7.1、7.2、7.3.3 一次性全部铺开。

---

### 阶段 ③④ 逐章循环（写作者 ↔ 审查者）

按 `项目配置.json` 中**分值从高到低**排序，每章走完再下一章。

#### 写作者（角色 2）

**贴入**：`roles/2_标书写作者.md`

**附上本章**：
- 该章评分子项 + `config/评分点清单.md` 对应行
- `config/业务素材库.md`
- （有参考）`config/映射表.md` 该章行
- `config/大纲.md` 该章结构
- `config/写作任务清单.md` 中当前 `active` 行
- `config/retrieval_log/<active块ID>.md`（格式参考材料包）

**指令示例**：
```
请只写 config/写作任务清单.md 中 active 的 7.1.1 块，不得顺手写 7.1.2 或 7.2。
先执行第一阶段：只输出正文填充版 Markdown 片段，保存到 草稿/07_项目服务方案.md 的对应位置；本阶段不插 [IMAGE] 提示词、不插 [TABLE] 表格。
遵守踩点 7 原则，评分子项必须作显式标题；格式参考材料只借写法和要素组织，不得照搬旧项目事实。
若该块含多个子功能，必须采用“总述 + 子功能逐段展开”；每个子功能单独自然段，写清业务场景、对象字段、规则接口、异常闭环和输出成果。全景监控、交易看板、需求响应执行监视等复杂可视功能第一阶段先写清页面布局、核心指标、下钻联动和业务闭环，第二阶段再配置实况图。
```

范式 A 重章不要一次性铺完整章：先写一个最小样板块，人工确认后写入 `config/样板确认.md`；随后按 `config/写作任务清单.md` 推进，每块先生成格式参考材料：

```bash
python3 lib/scripts/retrieve_format_reference.py "7.1.1 用户管理 权限配置 审计日志" --task-id 7.1.1 --write
python3 lib/scripts/harness_doctor.py
```

`retrieve_format_reference.py` 会把召回内容分成“内容事实来源”和“格式参考材料”。写作者只可把历史成品的标题层级、表格样式、要素组织作为格式参考，事实依据必须回到当前项目 `inputs/`、`评分点清单.md` 和 `业务素材库.md`。

写作质量按“专业性 + 颗粒度 + 层次感”三闸判断：专业性看业务场景、操作对象、关键字段/指标、处理规则/算法/接口、异常/权限/闭环、业务输出/验收痕迹；颗粒度看是否总分展开、每个子功能是否单独成段、复杂可视功能是否写清页面布局和业务联动；层次感看实施、运维、售后、培训、应急、人员、质保等服务方案块是否采用“三级标题总述 + 四级标题分层”的成品标书形态。第一阶段先用 `check_draft_scope.py --stage text` 审正文深度；第二阶段再插入图提示词和表格，用 `check_draft_scope.py --stage visual` 审图表和提示词质量。只有表格没有正文展开，或长小节只有三级标题没有四级标题，视为未写透。

#### 审查者（角色 3）—— 独立会话

**贴入**：`roles/3_标书审查者.md`

**附上**：本章 `草稿/XX_*.md` + 评分点 +（有参考）成品对应段

**指令示例**：
```
请按审查者 SOP 评审 草稿/28_服务方案.md，输出估分+挑刺+放行结论。
不达标请给出可直接执行的改稿建议。
第一阶段重点检查正文是否存在：多个子功能压在一句话里、功能点缺业务对象字段和规则闭环、复杂可视功能未写清页面布局与业务联动；7.4/7.5 这类服务方案块是否只有三级标题和自然段，缺少四级标题分层。第二阶段再检查实况图/非实况图/流程图/表格是否补到位，是否存在表格替代正文展开。
```

**本地量化辅助**（有参考时）：
```bash
python3 lib/scripts/check_draft_scope.py 草稿/XX_*.md --stage text
# 第二阶段图表增强后再跑：
python3 lib/scripts/check_draft_scope.py 草稿/XX_*.md --stage visual
python3 lib/scripts/compare_with_reference.py 28
```
第一阶段先用 `check_draft_scope.py --stage text` 拦截“样板待确认”、功能模块未深写、服务方案长小节缺四级标题、培训计划未成套展开；第二阶段用 `--stage visual` 检查图表和提示词质量。再对照映射表要素缺失项，补进审查意见。

**⛔ 人工卡点**：审查者「达标放行」+ 你本人定稿，才进入下一章。

---

### 阶段 ⑤ 组装者（本地终端）

所有评分章定稿后，在 Cursor 终端执行：

```bash
bash lib/scripts/backup.sh "组装前"

# 逐章生成（编号见 config/项目配置.json 的「章节」键）
node lib/scripts/generate_docx.js 28
node lib/scripts/generate_docx.js 29
# …

# 全量验收（hooks 也会在 Agent Stop 时自动跑）
python3 lib/scripts/verify_bid.py

# 交标终稿门禁：缺分章 docx、空模板、图片占位均阻断
python3 lib/scripts/verify_bid.py --final

# 生成合规响应矩阵，人工补证据材料位置与核对状态
python3 lib/scripts/build_compliance_matrix.py --write
```

**门禁解读（2025-06 收紧版）**：
| 级别 | 项 |
|------|-----|
| ❌ 阻断 | 违禁字体、中文未落宋体、**评分项未点题**、**正文含元话语** |
| ⚠️ 提示 | 缺关键词、字数/配图/对标比偏低、图片占位 |

出现 ❌ 时 `exit 2`，回到写作者改 md，重新生成 docx。

---

## 四、Cursor 加速技巧

### 1. 用 @ 引用文件，减少粘贴

```
@roles/2_标书写作者.md @config/评分点清单.md @config/业务素材库.md
请写第 31 章，保存到 草稿/31_服务质量保证措施.md
```

### 2. 子代理做独立审查（重要章）

对 40 分服务方案章，用 Task / 子代理：
```
用独立审查者身份（roles/3_标书审查者.md）评审 草稿/28_服务方案.md，
不能与写作者同上下文。输出逐项估分与打回意见。
```

### 3. 让 Agent 直接写文件

明确要求「保存到 `config/` 或 `草稿/`」，避免只输出在对话里还要手工复制。

### 4. 组装后立刻验收

生成 docx 后让 Agent 跑：
```bash
python3 lib/scripts/verify_bid.py && python3 lib/scripts/compare_with_reference.py 28
```
Stop hook 也会自动验收，但主动跑可立刻看到完整报告。

---

## 五、与豆包工作流对照

| 步骤 | 豆包 | Cursor / Claude Code |
|------|------|----------------------|
| 角色切换 | 5 个独立豆包会话 | 5 类 Agent 会话 + @ 文件引用 |
| 产物传递 | 人工复制到 config/草稿/ | Agent 直接写文件 |
| 审查独立性 | 手动开新会话 | 子代理 / 新 Chat |
| 格式验收 | 手动跑 python | Stop hook 自动 + 手动复验 |
| 对标核对 | 手动跑 compare | 审查前 `compare_with_reference.py` |

---

## 六、常见问题

**Q：hooks 没触发？**  
确认用 Claude Code 打开项目，或 Cursor 已加载 `.claude/settings.json`。`CLAUDE_PROJECT_DIR` 需指向 Harness 根目录。

**Q：verify 报「评分项未点题」？**  
md 里用 `## 评分子项原话` 作小节标题，生成 docx 后标题样式须为 Heading。改 md → 重新 `node lib/scripts/generate_docx.js XX`。

**Q：compare 映射表章节找不到？**  
`config/映射表.md` 须用 `## （三）服务方案` 格式，与 `项目配置.json` 的 `中文编号`+`标题` 一致。

**Q：能否一条指令跑完全书？**  
不建议。最高分章需「写→审→改」多轮；框架设计是一章一议，批量生成会概述化、漏点题。

---

## 七、推荐执行顺序（清单）

```
□ 输入/ 已投放 → `harness_start` 或 `preprocess_inputs` 已跑
□ `harness_doctor.py` 无 ❌ 阻断
□ `snapshot_prompts.py` 已生成 config/prompt_snapshot/manifest.json
□ inputs/ 三件齐全（见 归档清单.json）
□ 角色 0 → config/项目配置.json + config/大纲.md → 人工确认大纲
□ 角色 1 → config/评分点清单.md + 业务素材库.md (+ 映射表.md) + 样板确认.md
□ 写草稿前再次 `harness_doctor.py` 无 ❌ 阻断
□ `config/写作任务清单.md` 已生成，且只有一个 active 块
□ active 块已生成 `config/retrieval_log/<块ID>.md`
□ 按分值逐章：
    □ 角色 2 第一阶段写 草稿/XX.md 纯正文填充版
    □ check_draft_scope.py --stage text 无 ❌ 阻断（样板占位/功能模块未深写/服务方案缺四级标题/培训不成套）
    □ 角色 2 第二阶段插入 [IMAGE] 提示词和 [TABLE] 表格
    □ check_draft_scope.py --stage visual 无 ❌ 阻断（图表提示词/实况图风格/表格结构）
    □ compare_with_reference.py（有参考）
    □ 角色 3 独立审查 → 改稿至放行 → 人工定稿
□ node generate_docx.js 各章
□ verify_bid.py 0 错误
□ build_compliance_matrix.py --write 已生成并人工核对
□ 替换 [IMAGE:] 占位为真实图（交标前）
□ verify_bid.py --final 0 错误
```
