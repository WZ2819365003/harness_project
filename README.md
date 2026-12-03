<h1 align="center">✝️</h1>

<h1 align="center">AI 的潮水一层层漫上来，<br>这些沉在滩上的，就成了旧时代的墓碑。</h1>

<p align="center">谨以此，缅怀那些还在为一个闸门熬到凌晨、<br>仍相信流程能替人兜住疏忽的夜晚。</p>

---

# Harness Project

四套把「文档类交付」工程化的框架：**专利技术交底书**、**技术标书**、**SCI 论文**、**售前方案**。

它们解决的是同一个问题：这类文档的价值不在辞藻，而在可复现、可划界、可验收。但人在写到第一万字时，注意力和写第一段时已经不一样了——支柱断链、数据与公式对不上、图悄悄丢了、口径前后不一，这些缺陷都极其隐蔽。四套框架的共同答案是把每一次踩过的坑从「人要记得」变成「机制自动拦」：流程拆成有明确产物的阶段，阶段之间架一道道脚本闸门，产物文件本身就是接口。

---

## 什么叫「harness 工程」

harness 原本是试验台上的夹具：把被测件固定住、接上仪表，让同一次试验可以被别人重跑一遍。这套东西借的就是这层意思——模型是那个会漂的件，harness 是夹住它的那副夹具。

它夹住的不是人的笔，是三样最容易丢的东西：顺序、边界、判据。所以一个 harness 工程的最小骨架只有四件：

1. **一张阶段表**。谁是上游、谁是下游、哪一步允许跳过、跳过要留什么痕迹。
2. **一份产物契约**。每个阶段必须交出哪个文件、叫什么名、里面必须有哪几块。产物文件是阶段之间唯一的接口，上下文不直接传递。
3. **一组闸脚本**。每个脚本只回答一个问题，且只回答 pass 或 fail；结论落在退出码上，不落在措辞里。
4. **一套失败语义**。红了之后能做什么、不能做什么、谁签字才放行。

这四件之外的一切——提示词、话术、模型选型——都是可替换件。这也是四套工程为什么长得像：它们的差别不在骨架，而在往骨架里填的行业知识。

---

## 共同架构：四层分离，产物即接口

| 层 | 目录 | 职责 |
|---|---|---|
| 知识层 | `skills/` | 每个 skill 对应一个阶段或一项专门能力，按需加载，执行者任一时刻只背负当前阶段需要的知识 |
| 引擎层 | `lib/` | 与行业无关的脚本与回归测试：渲染、闸门、装配对账。铁律是「机制不认行业」 |
| 资产层 | `assets/` | 被 skill 引用的方法论、契约、格式预设、写法样板 |
| 数据层 | `projects/` | 每个真实项目一个子目录，不纳入版本管理 |

层与层之间从不直接传上下文，只通过项目里的配置文件与草稿文件交接。

**本仓库只公开知识与引擎两层**，`assets/` 与 `projects/` 见下文「未公开内容」。

---

## 四套框架速览

| 框架 | 解决什么 | 编排入口 | 阶段 | skills |
|---|---|---|---|---|
| `通用专利Harness` | 写专利技术交底书：七章、三支柱纵向贯通、代理师可据以拆权利要求 | 无统一 runner，按阶段调 `lib/scripts/*.py` | 六阶段 + AI 生图支路 | 8 |
| `通用投标Harness` | 写中文技术标书：从招标文件解析到成品 docx | `lib/scripts/harness_run.py` | S1–S5 + release | 15 |
| `SCI写作Harness` | 写英文 SCI 论文：从选题定位到投稿包 | `lib/scripts/harness_run.py` | S0–S6（含 S2_5） | 11 |
| `通用售前方案Harness` | 写售前技术方案：从客户交底到可出件 docx | `lib/scripts/harness_run.py` | P0–P5 | 6 |

规模（本仓库内可核实的统计）：Python 脚本 85 / 129 / 253 / 107 个，含测试的文件 48 / 52 / 127 / 39 个。

---

## 快速开始

### 0. 公共前提

```bash
git clone https://github.com/WZ2819365003/harness_project.git
cd harness_project

python3 --version        # 需要 3.10+
python3 -m venv .venv && source .venv/bin/activate
pip install -r 通用专利Harness/requirements.txt     # 各项目分别有 requirements.txt
```

每个工程还需要一个能执行 skill 的 LLM 客户端（Claude Code、Codex 等）。`skills/` 里是给模型读的指令，`lib/scripts/` 是不依赖模型的确定性校验。

### 1. 通用专利Harness

**六阶段**：交底理解 → 大纲生成 → 前置审查 → 逐块撰写 → 拼装出件 → 终极审查。支路 AI 生图在撰写第二阶段后、拼装前插入。

```bash
cd 通用专利Harness

# 建项目（资料可以为空）
python3 lib/scripts/harness_start.py --new 项目名 --topic "一种……方法" --from ~/资料

python3 lib/scripts/preprocess.py                    # docx/pdf 转文本、图片建素材索引
python3 lib/scripts/retrieve_prior_art.py --init     # 现有技术检索底稿
python3 lib/scripts/check_outline_coverage.py        # 结构覆盖闸
python3 lib/scripts/check_pillar_alignment.py        # 支柱贯通闸（核心）
python3 lib/scripts/build_search_queries.py --write
python3 lib/scripts/analyze_grant_prospect.py --init # 授权前景分析表
python3 lib/scripts/check_grant_risk.py              # 高风险支柱阻断撰写
python3 lib/scripts/build_writing_tasks.py --chapter 5 --write
python3 lib/scripts/check_draft_scope.py --stage text
python3 lib/scripts/check_draft_scope.py --stage visual
python3 lib/scripts/check_assembly.py                # 装配对账：缺章/丢图/丢表
```

核心概念是 **pillar（支柱）**：在 `config/项目配置.json` 里声明三个技术大点认领的缺陷、目标、效果和「关键区别」，大纲与草稿用 `[P1]` / `[P1-2]` / `[D1]` 锚标记落点，闸门据此校验缺陷→目的→方案→实施例→效果五处是否对得上（孤点、串位都能报）。

### 2. 通用投标Harness

**五阶段 + 发布**，当前开工入口是 `skills/投标总纲/SKILL.md`。

```bash
cd 通用投标Harness

python3 lib/scripts/project_route.py --json                    # 先看项目分支
python3 lib/scripts/harness_start.py --new 项目名 --from ~/Downloads/投标材料 --write-project
python3 lib/scripts/harness_run.py run s1                      # 逐阶段推进
python3 lib/scripts/check_outline_coverage.py
python3 lib/scripts/check_draft_scope.py 草稿/XX_*.md --stage text
python3 lib/scripts/assemble_into_framework.py
python3 lib/scripts/check_table_headers.py 输出/*_技术_*.docx --min 0.70
python3 lib/scripts/verify_bid.py --final                      # 终审
python3 lib/scripts/harness_run.py release                     # 交付
```

路由与边界见 `docs/重构/路由说明.md`；README 里的历史数量不作为路由判据。

### 3. SCI写作Harness

**S0–S6 阶段 DAG，两级交付**（`review` / `submission`）。`runner` 会建台账、跑闸、写门禁清单，阶段未 PASS 时下游只能 `--force --reason` 越过并留痕。

```bash
cd SCI写作Harness
U=python3

$U lib/scripts/harness_run.py run S0 --target review
$U lib/scripts/harness_run.py run S1 --target review
$U lib/scripts/harness_run.py run S2 --target review     # 定位论断无人确认会直接判 2
$U lib/scripts/harness_run.py run S2_5 --target review
$U lib/scripts/harness_run.py run S3 --target review     # 含 figure_spec 检查
$U lib/scripts/harness_run.py run S4 --target review
$U lib/scripts/harness_run.py run S5 --target review
$U lib/scripts/harness_run.py run S6 --target review
$U lib/scripts/harness_run.py status                     # 各阶段状态与指纹
```

### 4. 通用售前方案Harness

**P0–P5 六阶段**，编排器带接线自检与指纹失效（改一份草稿只动 P3+ 的指纹，不误伤 P0–P2）。

```bash
cd 通用售前方案Harness

python3 lib/scripts/harness_run.py --map          # 打印阶段表 + 接线自检
python3 lib/scripts/harness_run.py run P0
python3 lib/scripts/harness_run.py status          # PASS/FAIL/SKIPPED/STALE
python3 lib/scripts/harness_run.py next            # 下一步该做什么
```

闸门覆盖：契约完整性、事实登记、公式语法与量纲、颗粒度、口语化、配图覆盖与来源、页数预算、docx 版面、草稿与产物同步。

---

## 未公开内容：`assets/` 与 `projects/`

这两个目录**刻意不在本仓库中**，各自留了一份 `README.txt` 说明。

- `projects/`：真实客户/论文项目的数据层，含客户原始资料、草稿、成品、素材库。属于委托内容或未发表材料，不能公开。
- `assets/`：被 skill 引用的资产——方法论红线、块级要素契约、格式预设、写法样板、真实案例截图。其中相当一部分是从真实项目切出来的，且体积较大。

**这意味着本仓库不是开箱即跑的分发包**。要让某一套跑起来，你得自建 `assets/`（按各项目 `README.md` 与 skill 里的引用路径补齐），或者把 skill 里指向 `assets/` 的引用改成你自己的资料。这也正是「知识层与资产层分离」的好处：把行业内容换掉，机制层不用动。

配置驱动是硬约束：接入一个新项目原则上只改 `config/`（专利纳）或 `projects/<项目>/配置/`，`lib/` 一行不动。如果你发现必须改引擎层才能适配新行业，那是框架的缺陷，不是用法。

---

## 家族的其余成员

这次只开源这四套，是家族里「文档类、可脱敏、结构最完整」的那一批。同一台机器上还有这些没有放出来：

| 工程 | 体量 | 为什么没放出来 |
|---|---|---|
| 挖漏洞Harness | 2.0 G | 攻击面清单与 payload 库，公开即等于武器化 |
| 知识库抽取Harness | 1.8 G | 语料来自未授权来源 |
| 数据挖掘Harness | 31 G | 数据集本身不可分发 |
| PPT制作Harness | 1.8 G | 模板与图库是商用素材 |
| 微信公众号软文Harness | 108 M | 账号矩阵与投放数据 |
| 通用模块 / personal-skills | 53 M / 29 M | 与上面各套强耦合，单独拿出去跑不起来 |

同样的骨架，装进去的东西不一样，命运就不一样。这大概是这套东西最诚实的一句注脚。

---

## 已知限制

- **闸门验的是形式与算术，不是学术/商业判断**。授权风险闸输出的是风险提示与规避建议，不是授权结论；能不能授权由审查员定。
- **渲染与生图依赖外部服务**。`AI生图` 需要自备图片 API；docx 渲染依赖 `python-docx`。
- **测试集按原始环境编写**，部分 fixture 指向真实案例的切片，脱敏后语义未变但可能有个别断言需要按你的环境重校。
- **不同框架的成熟度不同**：专利与售前的自省文档最全（含真实翻车记录），投标的文档与代码漂移最严重（README 的历史数量已滞后），SCI 的测试量最大但曾有两例红测（防假绿相关）未修。

---

## 许可

Apache License 2.0，见 [LICENSE](LICENSE)。

这套东西的价值来自踩坑，坑是真实的，代价也是真实的。如果它对你有用，欢迎提 issue 讲讲你在哪一步翻车了——那正是下一道闸门的来源。
