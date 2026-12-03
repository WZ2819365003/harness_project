# Harness 技术方案机制硬化评审稿

> 供 Codex / Claude 共同审阅。本文只记录机制问题与建议改造方案，不直接修改 harness 代码。
> 日期：2026-06-30

## 一、我发现的问题

### 1. 根目录 `scripts/` 是 no-op stub，旧 SOP 仍可能误用

插件化重构后，真实脚本已迁移到 `lib/scripts/`。但根目录仍存在 `scripts/hook_draft_scope.py`、`scripts/hook_font_check.py`、`scripts/hook_reference_ready.py`、`scripts/verify_bid.py` 等文件，内容只是：

```python
import sys
sys.exit(0)
```

同时，部分旧文档、SOP、`.claude/README.md` 仍引用 `python3 scripts/...`。这会造成很危险的“假门禁通过”：Claude 或人工照旧文档运行脚本时，命令返回 0，但实际没有执行任何校验。

### 2. 写后结构闸只看整稿，不看本次新增范围

`lib/scripts/hook_draft_scope.py` 当前在 PostToolUse 后读取整份草稿，并运行：

```python
check_draft_scope.check_draft(text, stage="text")
```

这能拦服务方案缺四级标题、功能模块未拆子功能、培训未成套等问题，但不能判断“这一次 Write/Edit/MultiEdit 到底新增了多少块”。如果一次写入两个 H4 模块，且每个模块内部结构看起来合格，hook 会放行。

这意味着之前出现的“AI 一口气从 7.1 写到 7.3.3，颗粒度很粗”的根因还没有完全被脚本锁死，只是通过提示词和 workflow 降低了概率。

### 3. `build_writing_tasks.py` 用全局最大编号深度抽任务，会漏掉混合层级叶子节点

当前逻辑是：

```python
max_depth = max(t.task_id.count(".") for t in candidates)
return [t for t in candidates if t.task_id.count(".") == max_depth]
```

如果大纲里同时存在 `7.1`、`7.3.1`、`7.4.1`，脚本只会保留更深层级的 `7.3.1`、`7.4.1`，把没有子节点但同样是叶子任务的 `7.1`、`7.2` 漏掉。

这会影响技术方案逐块编排：任务清单不完整，写作者就可能绕过 active 块机制，或者把缺失块当作整段自由发挥。

### 4. `harness_doctor.py` 只检查 retrieval log 是否存在，不检查是否真的召回了格式参考材料

范式 A 写作前置闸要求 active 块存在 `config/retrieval_log/<块ID>.md`，但目前只判断文件存在。如果 retrieval log 里只有“未召回格式参考材料”，doctor 仍可能放行。

这无法强制解决“写 md 时没有参考优秀标书素材写法”的问题。文件存在不等于格式参考有效。

### 5. 测试入口不统一，直接 unittest discover 会失败

当前可通过：

```bash
PYTHONPATH=lib/scripts python3 -m unittest discover -s lib/tests
```

但直接运行：

```bash
python3 -m unittest discover -s lib/tests
```

会因为测试模块找不到 `lib/scripts` 下的脚本而失败。`lib/tests/conftest.py` 对 pytest 有帮助，但 unittest discover 不会自动加载 conftest。

这会降低 Claude / 人工执行测试时的可靠性。

### 6. 技术方案方法论已经增强，但仍存在“提示词强、硬执行弱”的风险

当前 `skills/逐块撰写`、`assets/contracts/块级要素契约.md`、写作子代理、要素审子代理、对标审子代理已经把技术方案写法描述得很清楚：

- 两阶段：先正文写透，再图表增强；
- 功能模块必须拆到子功能；
- 子功能必须写业务场景、对象字段、规则接口、异常权限、输出留痕；
- 服务方案必须有三级总述 + 四级分层；
- 培训计划必须拆成目标、对象、内容、形式、实施、保障、考核；
- 图表提示词必须详细、自包含，实况图必须是深色科技大屏风格。

这些方向是正确的，但只要脚本没锁住“单次新增范围”“任务 leaf 完整性”“参考材料有效性”，Claude 仍可能通过形式合规绕过实质约束。

## 二、总体判断

Claude 这次重构的方向是正确的，而且比旧版 harness 明显更接近“可长期复用的技术标写作框架”。

尤其是技术方案部分，`skills/逐块撰写` 把主代理从“长上下文里一口气写完整章”改成了“每块独立上下文 + 要素审 + 对标审 + 再落盘”，这是解决 LLM 粗颗粒度泛写的正确架构。

`check_draft_scope.py` 也已经吸收了前期问题：服务方案不只检查有没有 H4，还检查 H4 下面是否写厚；图表阶段能拦过短提示词和浅色实况图；功能设计区识别也不再绑死“系统详细功能设计”这个固定标题。

但目前还不能说“旧问题已经轻松解决”。更准确的判断是：

> 方法论层、提示词层、评审层已经基本到位；脚本硬闸还差最后几处闭环。补齐后，7.3 技术方案、7.4 实施方案、7.5 运维售后方案的稳定性会明显提升。

## 三、建议改造项

### 1. 修复根目录 `scripts/` 的 no-op 风险

推荐二选一：

1. 删除根目录 `scripts/`，强制所有命令使用 `lib/scripts/`；
2. 或保留 `scripts/`，但把每个 stub 改成真实 wrapper，转发到 `lib/scripts/` 对应脚本。

如果保留 wrapper，必须满足：

- `python3 scripts/verify_bid.py --final` 等价执行 `python3 lib/scripts/verify_bid.py --final`；
- `python3 scripts/hook_draft_scope.py` 等价执行 `python3 lib/scripts/hook_draft_scope.py`；
- wrapper 不允许静默 `sys.exit(0)`。

同时全局替换旧文档里的 `python3 scripts/...` 为 `python3 lib/scripts/...`，至少覆盖：

- `.claude/README.md`
- `skills/投标总纲/references/Cursor_ClaudeCode流水线.md`
- `skills/*/references/*.md`
- `assets/methodology.md`
- `assets/presets/README.md`
- `assets/examples/*/README.md`

### 2. 恢复/新增 `check_new_content_scope()`

在 `lib/scripts/check_draft_scope.py` 中恢复或新增新增内容范围检查：

- 单次新增 H4 数量上限：1；
- 单次新增 H5 数量上限：3；
- 超限返回 ERROR：
  - `new_content_too_many_h4`
  - `new_content_too_many_h5`

建议接口：

```python
def check_new_content_scope(text: str, max_h4: int = 1, max_h5: int = 3) -> list[Issue]:
    ...
```

同时补充 `FIX_HINTS`：

- `new_content_too_many_h4`：单次只深写一个 H4 模块，拆成多次输出，逐块过审再合并。
- `new_content_too_many_h5`：单次深写的子功能过多，拆成多次输出，逐块过审再合并。

### 3. 在 `hook_draft_scope.py` 中抽取本次新增文本并阻断跨块写作

`lib/scripts/hook_draft_scope.py` 应从 Claude Hook 事件里抽取本次新增内容：

- `Write`：读取 `tool_input.content`；
- `Edit`：读取 `tool_input.new_string`；
- `MultiEdit`：拼接 `tool_input.edits[].new_string`。

先对新增文本跑 `check_new_content_scope()`，再对整稿跑 `check_draft(stage="text")`。

阻断逻辑建议：

1. 本次新增内容超范围：立即 exit 2；
2. 整稿存在结构性 ERROR：exit 2；
3. 只有 WARN：通过 additionalContext 回注，不阻断。

这样才能真正把“AI 一口气写多个模块”的问题拦在落盘当下。

### 4. 将 `build_writing_tasks.py` 改成树形 leaf 抽取

不要再用全局最大深度筛任务。应按编号前缀判断叶子节点：

- `7.3` 是 `7.3.1` 的父节点，不是 leaf；
- `7.1` 如果没有 `7.1.x`，就是 leaf；
- `7.4.1` 如果没有 `7.4.1.x`，就是 leaf。

预期效果：

大纲包含：

```markdown
## 7.1 总体设计
## 7.2 架构设计
## 7.3 系统详细功能设计
### 7.3.1 平台基础
### 7.3.2 虚拟电厂运营
## 7.4 实施方案
### 7.4.1 实施组织
```

任务清单应包含：

- `7.1 总体设计`
- `7.2 架构设计`
- `7.3.1 平台基础`
- `7.3.2 虚拟电厂运营`
- `7.4.1 实施组织`

### 5. 强化 retrieval log 有效性校验

`harness_doctor.py` 不应只检查 retrieval log 文件存在，还应检查其内容有效。

建议新增检查：

- active 块对应 retrieval log 不存在：沿用 `format_reference_missing`；
- retrieval log 存在但没有任何 `[格式参考]` 条目：新增 ERROR `format_reference_empty`；
- retrieval log 明确包含“未召回格式参考材料”：新增 ERROR `format_reference_empty`。

这样可以强制范式 A 写作前真的召回格式参考材料，而不是只生成一个空壳文件。

### 6. 增加统一测试入口

推荐在 `package.json` 增加：

```json
"test": "PYTHONPATH=lib/scripts python3 -m unittest discover -s lib/tests"
```

或者调整测试包结构，让以下命令直接可用：

```bash
python3 -m unittest discover -s lib/tests -t .
```

目标是让 Claude、人和 CI 都有一个不容易误用的测试入口。

## 四、技术方案专项判断

当前框架对技术方案的改善是真实的：

- 7.3 功能设计：已经能要求模块拆到子功能，子功能写到业务场景、对象字段、规则接口、异常权限、输出留痕；
- 复杂界面：已经要求先在正文写清页面布局、指标卡、曲线/地图/拓扑/表格、筛选下钻、告警/工单/结算联动，再补实况图；
- 7.4/7.5 服务方案：已经能拦“长小节只有三级标题和自然段”，也能拦“加了 H4 但每个 H4 只有一句话”的形式合规；
- 图表质量：已经能拦过短 `[IMAGE]` 提示词和浅色实况图风格。

但要稳定解决之前的问题，还必须补上：

1. **单次新增范围闸**：防止一口气写多个 H4/H5；
2. **leaf 任务抽取**：保证任务清单不漏真实叶子节点；
3. **retrieval 有效性校验**：保证 active 块真的有格式参考材料；
4. **路径一致性**：保证所有 SOP 调用的是真脚本，不是假 `scripts/` stub。

补齐这四点后，技术方案章节才算从“提示词约束”升级为“流程 + 脚本 + 评审”的闭环。

## 五、建议测试计划

执行改造后至少跑：

```bash
PYTHONPATH=lib/scripts python3 -m unittest discover -s lib/tests
```

新增定向测试：

1. **Write 跨 H4 阻断**
   - 输入：一次 Write 内容包含 2 个 `####` 模块；
   - 预期：`hook_draft_scope.evaluate_event()` 返回 exit code 2；
   - 错误码包含：`new_content_too_many_h4`。

2. **MultiEdit 跨 H5 阻断**
   - 输入：一次 MultiEdit 的多个 `new_string` 合计包含 4 个 `#####` 子功能；
   - 预期：exit code 2；
   - 错误码包含：`new_content_too_many_h5`。

3. **混合层级 leaf 任务抽取**
   - 输入大纲包含 `7.1`、`7.2`、`7.3.1`、`7.3.2`、`7.4.1`；
   - 预期：这些 leaf 都被保留；
   - 父节点 `7.3`、`7.4` 不作为任务。

4. **空 retrieval log 阻断**
   - active 块 retrieval log 存在，但内容只有“未召回格式参考材料”；
   - 预期：doctor 报 `format_reference_empty`。

5. **根目录 scripts 非 no-op**
   - 断言 `scripts/verify_bid.py` 不再只是 `sys.exit(0)`；
   - 若保留 wrapper，执行 `python3 scripts/verify_bid.py --help` 应能展示真实脚本参数。

## 六、默认假设

- 共享目录采用 `docs/ai_handoff/`，因为它是仓库内通用文档区，Codex 和 Claude 都能稳定读取。
- 本文只写机制硬化方案，不直接修改 harness 代码。
- 文件名使用日期前缀，方便后续 Claude 审计和版本追踪。
- 后续如 Claude 评估通过，建议再开一个独立 commit 实施上述机制修复。
