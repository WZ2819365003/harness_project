# Harness Project 执行入口

先确定所需交付物。将工作目录切到表中对应模块，依次读取模块 README、存在的模块级 AGENTS.md 和总纲技能。调用模块内相对路径时保持该工作目录。

| 交付物 | 使用手册 | 总纲技能 | 原生入口（相对模块目录） |
| --- | --- | --- | --- |
| 专利交底书 | [专利手册](通用专利Harness/README.md) | [专利总纲](通用专利Harness/skills/专利总纲/SKILL.md) | `python lib/scripts/harness_start.py --help`，随后按阶段调用对应脚本 |
| 技术标书 | [投标手册](通用投标Harness/README.md) | [投标总纲](通用投标Harness/skills/投标总纲/SKILL.md) | `python lib/scripts/harness_start.py --help`，阶段由 `harness_run.py` 检查 |
| SCI 论文 | [论文手册](SCI写作Harness/README.md) | [论文总纲](SCI写作Harness/skills/论文总纲/SKILL.md) | `python lib/scripts/harness_start.py --help`，阶段和目标由 `harness_run.py` 管理 |
| 售前方案 | [售前手册](通用售前方案Harness/README.md) | [方案总纲](通用售前方案Harness/skills/方案总纲/SKILL.md) | `python lib/scripts/new_project.py --help`，阶段由 `harness_run.py` 管理 |

1. 从请求提取材料目录、预期交付物和本轮停止阶段。已有项目先检查路径及阶段产物，首次演练可直接使用手册中的合成样例。
2. 按模块说明安装依赖。建项后记录项目目录。对提供会话级项目参数的模块，使用该参数绑定后续命令。
3. 读取当前阶段的技能，完成其要求的文件，再运行对应检查。保留脚本的原始状态和诊断，按模块文档解释退出码。
4. 需要人工确认、检索证据或独立复核时，将待处理事项落在项目对应的配置、底稿或报告中。修改上游数据后，依照模块状态重跑受影响的步骤。
5. 向使用者返回项目绝对路径、阶段、已生成文件、检查结果及待处理项。交付文件以本次项目的输出或发布清单为准。
