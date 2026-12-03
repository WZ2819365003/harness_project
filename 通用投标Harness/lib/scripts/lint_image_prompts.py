#!/usr/bin/env python3
"""AI 生图提示词机械 lint（硬闸，出图前跑）+ Codex 任务书生成。

输入 `素材库/AI生图/_prompts.json`：[{"file": "01_xx.png", "type": "非实况|流程|实况", "prompt": "…",
  "blocks": [可选，块/层/节点短标签], "labels": [可选，图内全部短标签]}]

判据（依据：旧项目好图提示词 100~200 字、"要素简洁"；成都电信VPP密图提示词 1000~4500 字、塞正文）：
- 非实况/流程：提示词 ≤200 字；"、"与"/"枚举分隔 ≤9（≈ 图内短标签 ≤8~10）；声明块/节点 ≤6/≤7；
  blocks ≤6、labels ≤8、单标签 ≤8 字；不得出现句号成段（≤1 个"。"）、泳道、"每块列/职责"类堆字指令。
- 实况：提示词 ≤240 字；必须含"顶栏"与"面板"；声明面板 6~9；禁风景/天际线/城市夜景/人物/实景照片等装饰底图。
- 全部：禁"指导委员会"（统一用"项目领导小组"）。
退出码：0 通过；1 有违规。`--task out.md` 额外生成标准 Codex 任务书。
"""
from __future__ import annotations
import argparse, json, re, sys
from pathlib import Path

# v4（2026-10 用户指示）：提示词只写 意图 + 布局 + 密度（+风格参考），不逐项列标签/面板/KPI/节点文字；
# 必含关键词 ≤3 个，其余措辞与构图交给 Codex。
CAPS = {"非实况": {"chars": 200}, "流程": {"chars": 260}, "实况": {"chars": 220}}
MAX_ENUM = 6          # “、”“/”枚举分隔上限：超过即判为逐项罗列（过度指定）
INTENT_RE = re.compile(r"表达|说明|体现|展示|讲清|突出|呈现|传达")
LAYOUT_RE = re.compile(r"分层|自下而上|自上而下|自左向右|左中右|中心|辐射|卡片|汇聚|分区|顶栏|栅格|横排|横向|纵向|闭环|环形|主链|三列|拓扑|铺满|流程链")
DENSITY_RE = re.compile(r"≤|不超过|以内|短标签|少量|精简|适中")
LABEL_MAX = 8
BANNED_ALL = {"指导委员会": "禁用“…指导委员会”，统一写“项目领导小组”"}
from sensitive_terms import SENSITIVE_TERMS as _SEN
BANNED_ALL.update({w: f"禁用政治敏感/口号化比喻“{w}”，改为{r}" for w, r in _SEN.items()})
BANNED_DIAGRAM = ("泳道", "职责短标签", "每块列", "框内列", "逐项标注", "依据下面正文", "信息密度")
BANNED_LIVE = ("风景", "天际线", "城市夜景", "夜景", "人物", "实景照片", "建筑群", "风机剪影")

HEADER = """# 生图任务（逐张顺序生成）

硬性要求：必须调用内置 `image_gen` 工具直接产出栅格位图 PNG；严禁 SVG / matplotlib / graphviz / ImageMagick / convert / 任何代码画图再转换。逐张顺序生成，绝不并发；每张用 image_gen 本次返回的确切路径 cp（覆盖）为下表文件名，禁止去 ~/.codex/generated_images ls 猜文件。全部完成后输出各 png 的 md5，确认互不相同。
统一约束：16:9 横版，不透明白底（禁透明背景），全中文，文字清晰无乱码、不重叠；图中不加图题；不出现任何真实公司名、品牌、城市名。
- 提示词只给意图、布局、密度：具体标签措辞与构图由你根据意图自定，保持专业书面短语。
- 非实况/流程图（成品样式，见 skills/AI生图 §成品样式参考）：白底扁平商务风，主色深蓝#1F4E9A＋中蓝＋浅蓝灰分区底，橙色仅 1 处强调；内容铺满画幅（主体占画面≥85%，四周窄边距，不得缩在中间留大片空白）；圆角卡片＋细描边或浅投影；每个主块配 1 个蓝色线性图标，块标题用深蓝标题条白字或加粗大字；文字大而清晰（主标签约为图高 4%~5%）；连接用粗实线箭头；只画提示词列出的块与短标签，不添加说明长句。
- 实况图：真实软件产品界面截图质感（像真实系统截屏，不是海报）：深蓝近黑底、青蓝细边框、橙黄高亮数字；顶栏=左侧 logo 与系统名、中部导航页签、右侧日期与用户；下方 KPI 翻牌卡一排 + 左中右三列面板栅格，面板内为真实感图表（折线/柱状/环形/表格/地图）与带单位的数值；无任何背景风景、城市夜景、人物或装饰插画。

| 文件名 | 类型 | 提示词 |
|---|---|---|
"""


def _declared(p: str, pat: str):
    m = re.search(r"(\d+)\s*(?:个|条|层|块)?\s*" + pat, p)
    return int(m.group(1)) if m else None


def lint_one(item: dict) -> list[str]:
    typ = (item.get("type") or "").strip()
    p = (item.get("prompt") or "").strip()
    errs = []
    kind = "实况" if "实况" in typ and "非实况" not in typ else ("流程" if "流程" in typ else "非实况")
    cap = CAPS[kind]
    if re.search(r"(?<![\d])(4\s*[:：]\s*3|1\s*[:：]\s*1|3\s*[:：]\s*4|9\s*[:：]\s*16)|竖版|竖构图|方形", p):
        errs.append("画幅须 16:9 横版（提示词出现其它比例/竖版）")
    if item.get("size") and item["size"] not in ("1536x1024", "1672x941", "16:9"):
        errs.append(f"size={item['size']} 非 16:9 横版")
    for w, why in BANNED_ALL.items():
        if w in p or any(w in x for x in item.get("labels", []) + item.get("blocks", [])):
            errs.append(why)
    if len(p) > cap["chars"]:
        errs.append(f"提示词 {len(p)} 字 > 上限 {cap['chars']}（只写意图+布局+密度）")
    for name, rx in (("意图", INTENT_RE), ("布局", LAYOUT_RE), ("密度", DENSITY_RE)):
        if not rx.search(p):
            errs.append(f"缺少{name}要求（提示词须含 意图/布局/密度 三部分）")
    # 「必含：…」段落内是须与正文一致的事实名称（组名/分区名等），不计入枚举，但最多 8 项
    must = re.findall(r"「必含：([^」]*)」", p)
    must_n = sum(len(re.split(r"[、/]", m)) for m in must)
    if must_n > 8:
        errs.append(f"「必含」事实名称 {must_n} 项 > 8")
    p_enum = re.sub(r"「必含：[^」]*」", "", p)
    seps = p_enum.count("、") + p_enum.count("/")
    if seps > MAX_ENUM:
        errs.append(f"枚举分隔 {seps} 处 > {MAX_ENUM}：不要逐项列标签/面板/KPI/节点，只保留≤3个必含关键词")
    if kind == "实况":
        errs += [f"实况图禁装饰底图/场景词“{w}”" for w in BANNED_LIVE if w in p]
    else:
        if p.count("。") > 1:
            errs.append("非实况图提示词不得成段（句号 >1）")
        errs += [f"非实况图禁堆字指令“{w}”" for w in BANNED_DIAGRAM if w in p]
    return errs


def lint(items: list[dict]) -> dict:
    return {it.get("file", f"#{i}"): e for i, it in enumerate(items) if (e := lint_one(it))}


def check_ratio(paths, lo: float = 1.70, hi: float = 1.82) -> list[str]:
    """已生成图片画幅核验：宽高比须≈16:9（1.78）。"""
    from PIL import Image
    bad = []
    for f in paths:
        w, h = Image.open(f).size
        if not (lo <= w / h <= hi):
            bad.append(f"{Path(f).name} {w}x{h} 非 16:9")
    return bad


def task_md(items: list[dict]) -> str:
    rows = [f"| {it['file']} | {it.get('type','')} | {it['prompt'].replace('|', '／')} |" for it in items]
    return HEADER + "\n".join(rows) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("prompts", help="_prompts.json")
    ap.add_argument("--task", help="通过后生成 Codex 任务书路径")
    ap.add_argument("--check-files", action="store_true", help="同时核验 _prompts.json 同目录下已生成图片为 16:9")
    a = ap.parse_args()
    if a.check_files:
        d = Path(a.prompts).parent
        items0 = json.loads(Path(a.prompts).read_text(encoding="utf-8"))
        rb = check_ratio([d / it["file"] for it in items0 if (d / it["file"]).exists()])
        for r in rb:
            print(f"❌ 画幅：{r}")
        if rb:
            return 1
    items = json.loads(Path(a.prompts).read_text(encoding="utf-8"))
    bad = lint(items)
    for f, errs in bad.items():
        print(f"❌ {f}")
        for e in errs:
            print(f"   · {e}")
    if bad:
        print(f"\n提示词 lint 未通过：{len(bad)}/{len(items)} 张违规（修提示词后重跑，不得带违规出图）")
        return 1
    print(f"✓ 提示词 lint 通过：{len(items)} 张")
    if a.task:
        Path(a.task).write_text(task_md(items), encoding="utf-8")
        print(f"任务书：{a.task}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
