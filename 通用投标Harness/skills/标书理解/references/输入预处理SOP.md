# 输入预处理 SOP

> **铁律**：`输入/` 是投放区，`inputs/` 是工作区，`输出/` 必须基于 `inputs/标书模板/` 中的模板生成。

---

## 一、目录职责

```mermaid
flowchart LR
  A[输入/ 原始投放] --> B[preprocess_inputs.py]
  B --> C[inputs/ 标准四类]
  C --> D[init_from_inputs / Agent 五角色]
  D --> E[草稿/ md]
  E --> F[fill_template / generate_docx]
  F --> G[输出/ docx]
  C -->|标书模板| F
```

| 阶段 | 目录/脚本 | 谁操作 |
|------|-----------|--------|
| 投放 | `输入/` | 用户 |
| 归档 | `lib/scripts/preprocess_inputs.py` | 脚本（Agent 可代跑） |
| 初始化 | `lib/scripts/harness_start.py` 或 `init_from_inputs.py` | 脚本 |
| 读写 | `inputs/`、`config/` | Agent / 角色 0–3 |
| 输出 | `输出/`（模板驱动） | 角色 4 / `fill_template.py` |

---

## 二、标准操作（人工或 Agent）

### Step 1 · 投放

将招标文件、技术规范书、**标书模板**、（可选）参考标书放入 `输入/`。允许：

- 多层子目录（如 `输入/包3_完整采购文件/...`）
- `.zip` 包（自动解压扫描 docx/pdf）
- 文件名不统一（靠关键词 + 可选 `归类指引.json`）

### Step 2 · 一键开工

```bash
python3 lib/scripts/harness_start.py --write-project
# 或指定电网: --grid 国网
# 归档后删源: --move
# inputs 已整理好: --skip-preprocess
```

检查产物：

- `inputs/归档清单.json` — 主文件路径、必备三件是否齐全
- `inputs/归档报告.md` — 人工核对表
- `config/格式配置.json` — 从**标书模板**解析的章节骨架
- `config/运行时配置.json` — 含 `填充目标模板` 指向 inputs 模板

### Step 3 · Agent 执行流水线

Agent **只读取** `inputs/` 与 `config/`，不直接读 `输入/`。

推荐首条指令：

```
请先阅读 inputs/归档清单.json 与 config/模板解析.json。
按 skills/大纲生成/references/0_任务规划者.md 执行，素材来自 inputs/ 下四类文件。
输出 Word 时必须使用归档清单中「标书模板」主文件（fill_template 或 generate_docx）。
```

### Step 4 · 输出（模板驱动）

| 场景 | 命令 | 说明 |
|------|------|------|
| 填充既有 Word 模板 | `python3 lib/scripts/fill_template.py 21` | 读 `config` 中 `填充目标模板`（默认 `inputs/标书模板/...`） |
| 按节生成独立 docx | `node lib/scripts/generate_docx.js <编号>` | 格式来自 `config/运行时配置.json` |
| 验收 | `python3 lib/scripts/verify_bid.py` | 对 `草稿/` + `输出/` |

最终成品落在 `输出/`；**不得**脱离 `inputs/标书模板/` 另起空白 Word。

---

## 三、归类规则摘要

1. **手工优先**：`输入/归类指引.json` 的 `files` 映射
2. **文件名**：采购文件→招标；技术规范→规范书；技术框架→模板；等
3. **正文抽样**：评标办法→招标；技术偏差表→模板

未识别文件不会进入 `inputs/`，脚本退出码 `2`，需补 `归类指引.json` 后重跑。

---

## 四、常见问题

**Q：只有PDF，或者技术规范书就在招标PDF内，自动抽取没有结果？**

A：由模型核读原PDF，按条款编号、页码保留原文及完整子项，再把技术原文规范化到`inputs/技术规范书/`下的DOCX，复用既有需求/约束抽取器。漏识别的约束走`config/项目约束.补录.json`，由原抽取器合入`项目约束.json`；不另建第二份需求或约束真源。PDF始终是权威来源，不能拿整理后的摘要替代原文，也不能把抽取为空当作无需求。

**Q：需求已经建档，S0却提示框架格式绑定失败？**

A：先核对是否改过工作框架或格式约束；改动后运行`python3 lib/scripts/check_template_format.py --project-root <项目目录> --ensure`刷新实测，再按总纲推进S0。格式问题与需求读取问题分别定位，不盲目重试抽取，不放宽格式检查。

**Q：模板和招标文件在一个 docx 里？**  
A：在 `归类指引.json` 中拆不了时，请用户手动拆成两个文件再放入 `输入/`。

**Q：inputs/ 里已有上次项目的文件？**  
A：开工时加 `--clean`，或手动清空 `inputs/` 四类子目录中的 docx/pdf。

**Q：Agent 跳过了预处理？**  
A：要求先执行 `python3 lib/scripts/harness_start.py`；无 `归档清单.json` 不得进入规划者阶段。
