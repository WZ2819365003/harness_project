# CloudCode 复审备注

> 本文件记录本轮 Codex 对通用投标 Harness 的框架级修改，供 CloudCode 下一轮审计时直接对照。

## 本轮目标

- 去掉框架默认路径中的真实项目依赖，避免新项目误继承历史标书路径。
- 强化范式 A 的参考语料链路：不仅检查映射表是否写了 `参考语料/`，还检查锁定的 4 位切片号是否能解析到真实 md。
- 让成品切片器能处理没有 Word 标题样式、但带编号标题的常见历史标书。
- 把 doctor、合规矩阵、终稿门禁写入 README / Cursor 流水线 / 组装者角色，作为交标前固定检查项。

## 重点修改

1. `lib/scripts/slice_reference_to_md.py`
   - `DEFAULT_SOURCES` 只保留 `examples/` 下的演示成品。
   - 新增普通样式编号标题识别：`1. 总体方案`、`1.1 实施步骤`、`一、总体方案`、`（一）实施步骤` 等短标题可被切成独立段。
   - 真实项目成品必须通过 `--source 成品名=/path/to/file.docx` 显式传入。

2. `lib/scripts/harness_doctor.py`
   - 新增映射表检查：
     - `mapping_missing`：范式 A 映射表不存在。
     - `mapping_not_locked`：映射表未锁定到 `参考语料/`。
     - `mapping_reference_unparseable`：写了参考语料但没有 4 位切片号。
     - `mapping_reference_unresolved`：切片号没有解析到真实 `参考语料/<成品名>/NNNN_*.md`。
   - `./输入/` 和 `输入/` 都会被识别为原始投放区模板路径并给出预警。

3. `tests/`
   - 新增 `tests/test_slice_reference_to_md.py`。
   - 扩展 `tests/test_harness_doctor.py`，覆盖映射表锁定失效。
   - 保留并纳入此前的 doctor、合规矩阵、终稿门禁、参考对标测试。

4. 文档与角色提示词
   - `README.md` 增加范式 A 参考语料显式锁定流程。
   - `roles/2_标书写作者.md`、`块级要素契约.md` 去掉对具体真实项目名的示例绑定。
   - `workflow/Cursor_ClaudeCode流水线.md` 和 `roles/4_文档组装者.md` 保留 doctor / matrix / final gate 操作。

## 已验证命令

```bash
python3 -m unittest tests.test_slice_reference_to_md tests.test_harness_doctor -v
python3 -m unittest discover -s tests -v
python3 -m py_compile lib/scripts/*.py
git diff --check
```

当前活动项目执行 `python3 lib/scripts/harness_doctor.py --json` 返回 `exit=2`，原因是 doctor 正常发现了项目现场问题：缺少 `inputs/归档清单.json`、项目配置模板仍指向 `输入/` 原始投放区、映射表锁定的 `0426/0430/0435` 参考切片不存在。这是当前活动项目未完成归档/映射修复的状态，不是脚本编译或单测失败。

## 请 CloudCode 重点复审

- `slice_reference_to_md.py` 的编号标题兜底是否会把正文中的列表项误判为标题；当前用“短行 + 编号 + 标题文本”降低误判，但仍建议用更多历史标书回归。
- `harness_doctor.py` 的映射表解析逻辑是否与 `fetch_reference.py` 保持一致；后续可考虑抽成共享模块，避免两边正则漂移。
- `参考语料/` 目前仍是框架根目录派生数据。若未来要支持每项目独立语料库，需要同步调整 `fetch_reference.py`、`hook_reference_ready.py` 和 doctor。
- `.current_project` 是运行态指针，不应随本次提交入库。

---

## 2026-06-23 Codex 追加修改：块级任务 + 格式参考包

### 背景问题

综合能源项目写作中出现“AI 一口气从 7.1 写到 7.3.3”的粗颗粒度问题。向量数据库/RAG 方案已否定，本轮采用更轻、更可审计的机制：写作任务清单 + 格式参考材料包 + 写前硬门禁。

### 新增/调整

1. `lib/scripts/build_writing_tasks.py`
   - 从 `config/大纲.md` 提取叶子级编号块，生成 `config/写作任务清单.md`。
   - 表格列含 `状态 / 块ID / 标题 / 块型 / 需求切片 / 格式参考 / 允许写入范围`。
   - 每轮只允许一个 `active` 块。

2. `lib/scripts/retrieve_format_reference.py`
   - 不引入向量库，使用确定性关键词/结构匹配召回材料。
   - 输出 `config/retrieval_log/<块ID>.md`。
   - 明确区分“内容事实来源”和“格式参考材料”；历史成品只能借写法、层级、表格/图位和要素组织，不能当本项目事实。
   - 支持 `config/成品特有词黑名单.txt`，输出中会提示必须替换/删除的旧项目词。

3. `lib/scripts/harness_doctor.py` / `lib/scripts/hook_reference_ready.py`
   - 范式 A 写草稿前新增阻断项：
     - `writing_task_list_missing`
     - `writing_task_active_missing`
     - `writing_task_active_multiple`
     - `format_reference_missing`
   - hook 阻断提示已补充“写作任务清单”和“格式参考材料包”。

4. `lib/scripts/check_draft_scope.py`
   - 新增 `check_new_content_scope()`。
   - CLI 支持 `--new-content --max-h4 1 --max-h5 3`，用于检查单次新增内容是否横跨多个模块。
   - 默认全稿检查逻辑不变。

5. 文档与入口
   - `package.json` 新增 `tasks:build`、`format:retrieve`。
   - `README.md` 和 `workflow/Cursor_ClaudeCode流水线.md` 增加块级写作闭环：
     `build_writing_tasks → activate one block → retrieve_format_reference → doctor → write only active block → check_draft_scope --new-content → review`。

### 请 CloudCode 重点复审

- `build_writing_tasks.py` 的“最深编号即叶子任务”假设是否适配现有 `config/大纲.md` 写法；若大纲混用中文编号，需要补解析规则。
- `retrieve_format_reference.py` 当前是关键词/结构召回，不是语义召回；优点是可审计，缺点是同义词召回弱。建议先在 2-3 个项目中观察漏召回，再决定是否加同义词表。
- doctor 现在对范式 A 的写作前置更严格；若希望“规划阶段 doctor 不报任务清单缺失”，可后续给 doctor 增加 `--phase writing`，但当前先按硬门禁处理。

---

## 2026-06-23 Codex 追加修改：专业性与颗粒度显式表达

### 背景问题

综合能源项目 7.3 功能设计初稿虽然能覆盖功能清单，但仍存在“多个子功能压在一个点里”“表格替代正文”“评委看不出业务理解深度”的问题。用户确认新的写法标准：二级功能先总述，再把三级/子功能逐段展开；每个子功能要结合业务讲清对象、字段、规则、异常闭环和输出成果；复杂可视功能用实况图展示页面形态。

### 新增/调整

1. `方法论.md`
   - 新增“专业性与颗粒度显式表达”规则。
   - 明确专业性六件套：业务场景、操作对象、关键字段/指标、处理规则/算法/接口、异常/权限/闭环、业务输出/验收痕迹。
   - 明确颗粒度要求：总述 + 子功能逐段展开，复杂可视功能配置实况图。

2. `roles/2_标书写作者.md`
   - 新增写作者硬规则：上级功能含多个子功能时必须总分展开。
   - 要求每个子功能单独自然段，不能只列功能名或用表格替代正文。
   - 写前自检新增业务字段、规则闭环、复杂功能实况图检查项。

3. `roles/3_标书审查者.md`
   - 新增“专业性与颗粒度不足”打回红线。
   - 审查时重点抓：多个子功能并句带过、表格替代正文、缺对象字段/规则闭环、复杂可视功能缺实况图。

4. `lib/scripts/hook_reference_ready.py`
   - 范式 A 前置材料齐备时，也通过 hook 注入“写作深度契约”上下文，不再只在缺材料时提示。
   - 非范式 A 草稿写作同样注入深写契约，但不做参考材料阻断。
   - 缺材料阻断提示中追加深写契约，避免补齐材料后仍泛写。

5. `lib/scripts/check_draft_scope.py`
   - 新增轻量 warning：多子功能标题未逐段展开、子功能正文偏薄、表格替代正文、复杂可视功能缺实况图。
   - 保持 error 只阻断结构性问题，避免误伤合理短段。

6. `templates/业务素材库.template.md`
   - 新项目业务素材库模板内置写作硬约束。

7. `skills/逐块深写编排/`
   - `块级要素契约.md` 增加专业性表达、总分结构、复杂可视功能实况图要求。
   - 写作子代理、要素审子代理、对标审子代理模板同步强化“专业性 + 颗粒度”判定。

### 请 CloudCode 重点复审

- `check_draft_scope.py` 的 warning 阈值是否过严或过松；当前只提示，不阻断。
- `hook_reference_ready.py` 在材料齐备时输出 additionalContext 是否符合 Claude Code hook 行为预期；已更新单测覆盖。
- 后续若想进一步硬化，可把“业务素材库模板硬约束是否存在”纳入 doctor，但当前暂不阻断旧项目。

---

## 2026-06-23 Codex 追加修改：服务方案层次感门禁（针对 7.4/7.5 机械化）

### 背景问题

综合能源项目中，Claude Code 生成的 7.4 项目实施方案和 7.5 系统运维及售后服务虽然覆盖了组织、进度、质量、验收、运维、售后、培训等关键词，但呈现形态偏机械：大量内容停留在“三级标题 + 连续自然段 + 单张表”，缺少成都成品培训方案那种三级/四级标题分层、多表多图、体系图/流程图/矩阵表穿插的成品标书层次。这个问题说明框架之前对 7.3 功能设计的专业性约束较强，但对 7.4/7.5 服务方案类块的结构契约和脚本门禁不足。

### 根因判断

1. `roles/2_标书写作者.md` 已要求功能模块写厚，但服务方案类块只泛化为“工序、阶段、对象”，没有明确要求四级标题分层。
2. `roles/3_标书审查者.md` 能抓“表格替代正文”，但没有把“服务方案长小节无四级标题”列成打回红线。
3. `块级要素契约.md` 对培训方案要求较细，但实施、应急、运维等块型缺少“多节方案块”的形态要求。
4. `check_draft_scope.py` 主要检查 7.3 系统详细功能设计，对 7.4/7.5 机械化平铺没有脚本告警或阻断。

### 新增/调整

1. `roles/2_标书写作者.md`
   - 新增“服务方案类块必须有层次感”硬规则。
   - 明确实施、运维、售后、培训、应急、人员、质保等块不得写成“一个三级标题 + 若干自然段 + 一张表”。
   - 要求培训计划按“目标、对象、内容、形式、实施、保障、考核”成套展开。

2. `roles/3_标书审查者.md`
   - 新增“服务方案层次判定”和“服务方案结构机械化”打回红线。
   - 明确长小节缺四级标题、培训未成套展开、图表类型单一或裸放，均按不达标处理。

3. `skills/逐块深写编排/references/块级要素契约.md`
   - 通用底线新增“服务方案层次”和“图表丰富度”。
   - 块型 3 实施方案升级为“多节方案块”，补组织、阶段、任务、交付物、质量/文档/验收闭环、图表要求。
   - 块型 7 应急方案补事件分级、标准处置流程、流程图和逐场景预案要求。
   - 块型 8 运维服务补岗位职责、机制、SLA、留痕报告、团队协同图/服务表等要求。

4. `skills/逐块深写编排/prompts/`
   - 写作子代理新增服务方案层次、图表节奏自检。
   - 要素审子代理新增长服务块无下级标题、培训缺七段式结构、图表不足的缺项判定。
   - 对标审子代理新增“服务方案层次感”评分维度。

5. `lib/scripts/check_draft_scope.py`
   - 新增服务方案类 H3 检查：项目实施、系统运维及售后等章节中，篇幅较长但无 H4 分层的小节报 `service_subsection_lacks_h4`。
   - 新增培训计划结构检查：H4 小节、表格、图示和目标/对象/内容/形式/实施/保障/考核要素不足时报 `training_plan_not_structured`。
   - 对服务方案小节缺图表结构给出 `service_subsection_lacks_visual_structure` 提示。

6. `tests/test_check_draft_scope.py`
   - 新增服务方案长小节无四级标题阻断测试。
   - 新增培训计划未成套展开阻断测试。
   - 新增合格培训结构不误伤测试。

### 请 CloudCode 重点复审

- `check_draft_scope.py` 对服务方案小节 `500` 中文字触发 H4 阈值是否合适；当前目标是抓住 7.4/7.5 这类长小节机械化，不阻断短小过渡段。
- 培训计划结构检查是否需要从当前“目标/对象/内容/形式/实施/保障/考核”七类进一步扩展到项目级可配置。
- 后续可考虑把 `check_draft_scope.py` 的 warning 接入 hook，写作者输出后立即暴露层次问题。
