# 点对点应答SOP

启用条件、位置和写作规则以同目录上级`SKILL.md`为准；本页说明既有工具怎样接入统一管线。

## 1. 判断独立应答是否需要

运行`python3 lib/scripts/build_point_to_point.py --detect`辅助定位。检测读取招标及规范书原文，PDF读取全文；通用“其他资料”锚点不触发。模型直接核读PDF时，在项目配置记录启用决定和原文依据。未启用时保留内部需求覆盖映射，不生成应答章。

## 2. 提取原文与填写正文

```bash
python3 lib/scripts/build_point_to_point.py --build
# 原文为指定可读规范书时加 --spec <路径>
# 只有本标明确要求表格时加 --table
```

产物仍为`config/点对点应答清单.json`及项目配置指定的应答草稿。骨架只负责摘录和留出填写位置，不证明已满足条款。写作者结合本标已写技术方案填写具体落实；按清单核对覆盖、原文准确性及真实结论。

已写叙述稿可用`--restyle <MD>`整理短标题与标签，原稿存为`.bak`。偏离表、响应承诺书分别服从招标原格式，不因存在这些文件就扩成点对点。

## 3. 登记位置、渲染和装配

先在项目配置确认章节编号、标题、章号、草稿、输出及实际框架锚点；旧默认“28/2.8”只属于历史项目，不能直接用于新标。`--register`会改写项目章节配置，只有确认这些值后才使用。

用`node lib/scripts/generate_docx.js <章节ID>`统一渲染。整本、节级填充分别使用既有`assemble_into_framework.py`、`assemble_tech_sections.py`或`fill_template.py`；选择依据为本项目装配模式及格式绑定，不另起出件链。最后通过`check_assembly.py`及既有S5/release。

`insert_point_to_point.py`保留作无法重渲时的兜底；其末章默认锚点不是新标的通用位置规则。
