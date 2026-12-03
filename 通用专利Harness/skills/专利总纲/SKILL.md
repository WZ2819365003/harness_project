---
name: 专利总纲
description: 写专利技术交底书的总入口与流程路由。当用户要"写交底书/专利交底书/技术交底材料""开始一个新专利""不确定下一步该做哪个阶段"时触发。给出六阶段端到端流程与五条红线，并按当前所处阶段路由到 交底理解→大纲生成→前置审查→逐块撰写→拼装出件→终极审查（及可选 AI生图）。
---

# 专利总纲（流程路由 + 红线）

本插件把一份《专利技术交底书》的写作拆成 6 个阶段 skill，**按需加载**——你只需判断当前在哪个阶段，触发对应 skill。

> **⓪ Skill 优先（铁律）**：接到任何交底书相关任务，**动手前先对照 `skills/` 目录找有没有对应 skill**——有就先通读该 SKILL.md 再干，没有才自由发挥。哪怕任务看着简单（如"补个实施例""改张表"），也要先查。判断口径：任务名/交付物能对上任何 skill 的 description，就必须先读它。

## 这份文档要产出什么

单文件 Word，正文 **7 章**，与 `assets/examples/` 里的实例逐一对齐。**没有封面元信息块、没有附录**——实例什么体例就什么体例，不自创。

```
1.发明名称 → 2.所属技术领域 → 3.背景技术（缺陷若干条）→ 4.发明目的（目标逐支柱）
→ 5.技术方案（5.1/5.2/5.3，每节下(1)(2)(3)）→ 6.实施例（6.1/6.2/6.3）→ 7.发明效果（一是/二是/三是）
```

**判据不是"像不像技术说明文"，而是"代理师能不能据此拆出特征、指得到图、证得了效果"。**

## 核心概念：三支柱

「三个大点，每个大点 2–3 个小点，最后是实例」——这三个大点不只在技术方案章，而是**纵向贯穿全文的一条链**：

```
背景技术缺陷 → 发明目的三条 → 技术方案 5.1/5.2/5.3 → 实施例 6.1/6.2/6.3 → 发明效果 一是/二是/三是
```

支柱在 `config/项目配置.json` 里声明，大纲与草稿用锚标记 `[P1]` / `[P1-2]` / `[D1]` 落位，**支柱贯通闸**逐处校验。缺陷与支柱是**多对多**（实例是 4 条缺陷对 3 个支柱）。

## 六阶段流程

1. **交底理解** —— 落 topic、收资料、预处理、检索现有技术缺陷、定三支柱、建 config、圈黑名单。
2. **大纲生成** —— 7 章骨架排到最小写作单元，过**结构覆盖闸**与**支柱贯通闸**。
3. **前置审查** —— 逐支柱检索授权风险，出授权前景分析表，**高风险支柱阻断进入撰写**。这一步放在动笔前，是因为此时改的是大纲、不是几万字正文。
4. **逐块撰写** —— 两阶段不可倒（先正文后图表）+ 多代理并行，过**写后闸**。
5. **拼装出件** —— 渲染单文件 docx、嵌图、**装配对账**、表头一行率审计。
6. **终极审查** —— 数值复算闸（台账值锚定到单元格）+ `verify_patent --final` 门禁 + **判断项独立复核** + `acceptance_check --write` **验收**（交件以「✅ 通过」为准；「机械项通过｜判断项待核」不算）。

支路：**AI生图**（撰写第二阶段后、拼装前，把 `[IMAGE:]` 提示词变成真图）。

## 五条红线（详见 `assets/methodology.md`）

1. **事实防火墙（两层）**：发明点事实只来自 `inputs/`；检索结果只用于把「区别于现有技术」和背景技术写准。**检索产出是内部底稿，不进正文**——实例的背景技术直接叙述缺陷，不引专利号、不列参考文献。
2. **专利禁用语**：绝对化用语、商标名、标书腔（"支持XX功能""满足XX要求"）一律禁止。交底书写的是**怎么实现**。
3. **两阶段不可倒**：第一阶段禁止插图撑篇幅，正文过闸后才配图。
4. **可复现优先**：第 5 章每个小点的「处理」必须三选一落地——步骤序列/状态机或流程/公式，且有参数取值范围或接口字段定义。
5. **单一真源**：编号口径路径以 `config/` 与 `lib/` 为准；图号表号由渲染脚本自动全文连续编号，草稿只写标记。

## 目录地图

- `lib/scripts/` 引擎脚本；`lib/tests/` 回归测试（含端到端冒烟）。
- `assets/`：`methodology.md`（方法论）、`禁用语.md`、`contracts/块级要素契约.md`、`presets/`（格式预设 + 生图范式）、`templates/`、`examples/`（实例七章切片，**只供格式与颗粒度参考**）。
- `projects/<时间戳>_<名>/`：`inputs/ config/ 草稿/ 输出/ 素材库/`。

## 一轮完整命令

```bash
python3 lib/scripts/harness_start.py --new 项目名 --topic "一种……方法" --from ~/资料
python3 lib/scripts/preprocess.py
python3 lib/scripts/retrieve_prior_art.py --init      # 填完再 --check
python3 lib/scripts/check_outline_coverage.py
python3 lib/scripts/check_pillar_alignment.py
python3 lib/scripts/build_search_queries.py --write   # 前置审查
python3 lib/scripts/analyze_grant_prospect.py --init  # 填完再 check
python3 lib/scripts/check_grant_risk.py
python3 lib/scripts/check_example_model.py             # 校验算例模型；无 config/算例模型.json 时 no-op
python3 lib/scripts/example_engine.py --run            # 算例模型 → 算例结果.json（全部量+表+指纹）
python3 lib/scripts/build_fact_sheet.py                # 算例结果 → 实施例数据事实表 + 数值台账（自动锚定）
python3 lib/scripts/check_table_headers.py --md config/实施例数据事实表.md --min 0.70   # 事实表表头预检
python3 lib/scripts/build_writing_tasks.py --chapter 5 --write
python3 lib/scripts/resolve_data_refs.py --write       # 草稿/源/ → 草稿/；无 源/ 时 no-op
python3 lib/scripts/check_draft_scope.py --stage text
python3 lib/scripts/check_draft_scope.py --stage visual
python3 lib/scripts/gen_image.py --taskbook          # Codex 通道：任务书 + 提示词存档
python3 lib/scripts/gen_image.py --adopt 路径清单.txt   # 认领→核验→回填
python3 lib/scripts/check_figure_review.py --run     # 独立上下文复核
node    lib/scripts/generate_docx.js
python3 lib/scripts/check_assembly.py
python3 lib/scripts/check_table_headers.py --min 0.70
python3 lib/scripts/check_figure_diversity.py     # 跨稿配图骨架
python3 lib/scripts/check_numeric_consistency.py
python3 lib/scripts/check_numeric_consistency.py --suggest-anchors   # 台账值自动找单元格位置（无歧义的加 --write）
python3 lib/scripts/verify_patent.py --final
python3 lib/scripts/check_judgment_review.py --run    # 7 个判断项由独立上下文逐条核
python3 lib/scripts/acceptance_check.py --write
```

回归测试：

```bash
uv run --python 3.12 --with-requirements requirements.txt python -m pytest lib/tests -q
```
