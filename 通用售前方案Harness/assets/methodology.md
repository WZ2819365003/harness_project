# 方案编制约定

以当前项目的交底、来源登记和已确认大纲作为写作依据。每小节回答一个业务问题，指明数据来源，并说明交付或验收条件。涉及测算时从锁定载荷取数。确认后的外部意见先归入项目记录，再决定是否修改草稿。

## 可选的编辑器钩子

支持工具事件的代理宿主可从本模块根目录调用以下脚本。脚本读取标准输入中的事件 JSON，具体事件字段见各脚本说明。单独运行阶段命令即可校验项目。

| 宿主事件 | 可执行入口 | 用途 |
|---|---|---|
| SessionStart 或 PostToolUse | `python3 lib/scripts/hook_flow_guard.py` | 提示阶段与大纲依赖 |
| PreToolUse（Bash） | `python3 lib/scripts/hook_bash_draft_guard.py` | 检查通过命令行改写草稿的条件 |
| 写入或编辑 | `python3 lib/scripts/hook_colloquial.py`、`python3 lib/scripts/hook_granularity.py` | 提示口语、核对小节分量 |
| 写入或编辑 | `python3 lib/scripts/hook_report_style.py`、`python3 lib/scripts/hook_formula.py` | 检查报告结构和公式写法 |
| Stop | `python3 lib/scripts/hook_stop_dryrun.py` | 执行会话结束时的发布预检 |
