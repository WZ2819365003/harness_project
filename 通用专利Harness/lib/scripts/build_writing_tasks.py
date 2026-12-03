#!/usr/bin/env python3
"""把大纲拆成自包含的写作任务书，供并行写作子代理消费。

核心纪律（整套平移自投标 Harness 的逐块撰写，实战验证过）：
  - 备料四样**全文**塞进任务书：项目事实、契约该节全文、实例切片、颗粒度基准
  - **不让子代理自己去翻文件**——它是全新上下文，翻不到也不该翻
  - 子代理**不落盘**，产出回传给控制器，由控制器统一写入草稿
  - 契约**不许自拟精简版**：投标侧控制器为省 token 把契约压成一句话，
    直接诱导全部子代理写成"单大段+表+图堆叠"，45 处返工

用法：
  python3 lib/scripts/build_writing_tasks.py --chapter 5 --write
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import HARNESS_ROOT  # noqa: E402
import load_config  # noqa: E402
import measure_scale as ms  # noqa: E402
import outline as outline_mod  # noqa: E402

CONTRACT_PATH = HARNESS_ROOT / "assets" / "contracts" / "块级要素契约.md"
EXAMPLES_DIR = HARNESS_ROOT / "assets" / "examples"

# 章 → 契约小节标题
CONTRACT_SECTION = {
    3: "契约 D · 第 1–4 章",
    4: "契约 D · 第 1–4 章",
    5: "契约 A · 第 5 章技术方案 · 每个小点",
    6: "契约 B · 第 6 章实施例 · 每一节",
    7: "契约 C · 第 7 章发明效果 · 每一条",
}


def _contract_slice(chapter: int) -> str:
    """取契约的「通用底线」+ 本章那一节，原样返回（不压缩）。"""
    if not CONTRACT_PATH.exists():
        return ""
    text = CONTRACT_PATH.read_text(encoding="utf-8")
    parts = re.split(r"\n---\n", text)
    common = next((p for p in parts if "通用底线" in p), "")
    target = CONTRACT_SECTION.get(chapter, "")
    section = next((p for p in parts if target and target in p), "")
    return (common.strip() + "\n\n---\n\n" + section.strip()).strip()


def _example_slice(chapter: int) -> str:
    names = {
        3: "03_背景技术.md", 4: "04_发明目的.md", 5: "05_技术方案.md",
        6: "06_实施例.md", 7: "07_发明效果.md",
    }
    p = EXAMPLES_DIR / names.get(chapter, "")
    return p.read_text(encoding="utf-8") if p.exists() else ""


def _defect_text(cfg: dict, pillar: dict) -> str:
    by_id = {d["id"]: d for d in (cfg.get("现有技术缺陷") or [])}
    out = []
    for did in pillar.get("对应缺陷") or []:
        d = by_id.get(did)
        if d:
            out.append(f"- {did}：{d.get('描述','')}")
    return "\n".join(out)


def _grant_difference(pid: str) -> str:
    """从授权前景分析表里取该支柱的区别特征——检索结论要落到正文里。"""
    p = load_config.CONFIG_DIR / "授权前景分析.md"
    if not p.exists():
        return ""
    try:
        import analyze_grant_prospect as agp

        rec = agp.parse_report(p.read_text(encoding="utf-8")).get(pid) or {}
        return rec.get("区别特征", "")
    except Exception:
        return ""


def build(cfg: dict, o: dict, chapter: int) -> list[dict]:
    """拆块。第 3 章按缺陷拆，第 5 章按小点拆，第 4/6/7 章按支柱拆。"""
    blocks: list[dict] = []
    pillars = cfg.get("支柱") or []

    if chapter == 3:
        # 背景技术：每条缺陷单独成段，所以每条缺陷是一块
        for d in cfg.get("现有技术缺陷") or []:
            owner = next(
                (p for p in pillars if d["id"] in (p.get("对应缺陷") or [])), None
            )
            blocks.append({
                "id": d["id"], "章": 3, "支柱": owner or (pillars[0] if pillars else {}),
                "子点": None, "标题": d.get("描述", ""), "锚": d["id"], "缺陷": d,
            })
        return blocks

    for p in pillars:
        if chapter == 5:
            for s in p.get("子点") or []:
                blocks.append({
                    "id": s["id"], "章": 5, "支柱": p, "子点": s,
                    "标题": s["名称"], "锚": s["id"],
                })
        else:
            blocks.append({
                "id": p["id"], "章": chapter, "支柱": p, "子点": None,
                "标题": p["名称"], "锚": p["id"],
            })
    return blocks


# 范例 62 个行间公式 / 3 支柱 = 20.7 个/支柱；终审下限 6 个/支柱（与 verify_patent 同源）。
# 预算必须在动笔前给到——但只给目标值时，子代理把它当下限往上凑：4 个小点的支柱按
# 「目标 5 个/小点」写出了 8~9 个，全稿 95 个公式。所以给区间，上沿与篇幅告警线同源。
EXEMPLAR_FORMULA_PER_PILLAR = 20.7
MIN_FORMULA_PER_PILLAR = 6
FORMULA_PER_SUBPOINT = (3, 5)


def _formula_budget(cfg: dict, block: dict) -> list[str]:
    if block["章"] != 5 or not cfg.get("算法类") or not block.get("子点"):
        return []
    n_sub = max(1, len(block["支柱"].get("子点") or []))
    floor = max(2, -(-MIN_FORMULA_PER_PILLAR // n_sub))
    lo, hi = max(FORMULA_PER_SUBPOINT[0], floor), max(FORMULA_PER_SUBPOINT[1], floor)
    return [
        "## 三·五、行间公式预算（本项目 `算法类: true`）",
        "",
        f"- **本小点 {lo}~{hi} 个** `[FORMULA: …]` 行间公式，超过 {ms.FORMULA_PER_SUBPOINT_MAX} 个"
        f"写后闸告警（范例 {EXEMPLAR_FORMULA_PER_PILLAR} 个/支柱；终审按支柱合计卡下限 {MIN_FORMULA_PER_PILLAR} 个）。",
        "- 判据式、闭式解、检验统计量、取整与排序规则落成公式对象，不要压缩成一句话；"
        "**纯定义式**（一个量等于另两个量之比、之和）并入正文行内 `$…$`，不单列行间公式。",
        "- 每个公式后紧跟「式中……」交代符号、单位与取值范围；同一个量全文只用一种记号。",
        "",
    ]


def _block_budget(cfg: dict, block: dict) -> int:
    ch = block["章"]
    if ch == 5:
        return ms.BUDGET["ch5_subpoint"]
    if ch == 6:
        return ms.BUDGET["ch6_section"]
    n = len(cfg.get("现有技术缺陷") or []) if ch == 3 else len(cfg.get("支柱") or [])
    return int(round(ms.BUDGET[ch] / max(1, n), -1))


def _length_discipline(cfg: dict, block: dict) -> list[str]:
    budget = _block_budget(cfg, block)
    warn = {5: ms.CH5_UNIT_MAX, 6: ms.CH6_UNIT_MAX}.get(block["章"])
    return [
        "## 三·六、篇幅纪律（全文目标 ≤"
        f"{ms.DOC_HANZI_TARGET} 汉字，范例 {ms.EXEMPLAR_HANZI}；超 {ms.DOC_HANZI_MAX} 终审阻断）",
        "",
        f"- **本块预算约 {budget} 汉字**（不计公式与表格内 LaTeX）"
        + (f"；超过 {warn} 汉字写后闸告警，审查判不合格。" if warn else "。"),
        "- 「式中」段只写符号、单位、取值，**不超过 2 句**；一个符号全文只在首次出现处定义，后文直接使用。",
        "- **表里已有的数值，正文不再复述**；正文只写表无法表达的判断、因果与对比结论。",
        "- 不复述背景、不复述其他小点、不重述项目事实；「由此可见」「这意味着」类展开解释删掉。",
        "- 压篇幅时**不许删**：「区别于……」关键句、首次出现的符号定义、引出句。",
        "",
    ]


# ---------------------------------------------------------------- 算例模型数据包
# 启用算例模型（config/算例模型.json + 引擎跑出的 config/算例结果.json）的项目，
# 任务书里要把「数从哪里来」一并塞给写作子代理——它翻不到文件，不给就只能自造数字。
# 没有模型或结果的旧项目，数据包为空串，任务书与改造前逐字一致。

def _md_cell(v) -> str:
    return str("" if v is None else v).replace("|", "/").replace("\n", " ")


def _load_json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _pillar_of(entry: dict) -> list[str]:
    v = entry.get("支柱")
    if v is None or v == "":
        return []
    return [str(x) for x in v] if isinstance(v, (list, tuple)) else [str(v)]


def _param_rows(model: dict, qty: dict, pid: str) -> list[str]:
    rows = []
    groups = [("载体", (model.get("载体") or {}).get("参数") or {}),
              ("参数", model.get("参数") or {})]
    for _src, params in groups:
        for key, e in params.items():
            if not isinstance(e, dict):
                continue
            owners = _pillar_of(e)
            if owners and pid not in owners:
                continue
            rng = e.get("范围")
            rng_s = f"{rng[0]}~{rng[1]}" if isinstance(rng, (list, tuple)) and len(rng) == 2 else _md_cell(rng)
            q = qty.get(key)
            shown = q.get("显示", q.get("值")) if isinstance(q, dict) else e.get("值")
            ref = f"`{{{{{key}}}}}`" if isinstance(q, dict) else "（未登记为量，不可引用）"
            rows.append(f"| {ref} | {_md_cell(e.get('符号'))} | {_md_cell(shown)} | {rng_s or '—'} "
                        f"| {_md_cell(e.get('单位')) or '—'} | {_md_cell(e.get('说明'))} |")
    return rows


CH6_DATA_RULES = [
    "**数据写法规则（本项目启用了算例模型，以下规则优先于任何「取典型值」的说法）**：",
    "",
    "1. 正文中的每个数字写成 `{{键}}`（示例 `{{fus.17:00.P_hat}}`），算式里也一样"
    "（`$w\\times{{a}}+(1-w)\\times{{b}}={{c}}$`）；键取自上表末尾的数据字典。",
    "2. 需要特定小数位时写 `{{键|.3f}}`（Python 格式规格）；缺省按数据字典的「显示值」排版。",
    "3. 表格只写 `[TABLE: 表名]` 一行，下面跟一行占位表 `| x |` 与 `|---|`，"
    "拼接时整块换成事实表里的同名表；表名一字不改。单位说明写进表前引出句。",
    "4. **不得自造数字**：数据字典里没有的量不要写数，回传时列明「缺哪个量」，由控制器补进算例模型。",
    "5. 档位名、日期、时段等文本量同样用 `{{键}}` 引用，不手抄。",
]


def _data_pack(chapter: int, block: dict, config_dir: Path | None = None) -> str:
    """算例模型数据包。无 算例模型.json 或 算例结果.json 时返回空串。"""
    cdir = Path(config_dir) if config_dir is not None else load_config.CONFIG_DIR
    model_p, res_p = cdir / "算例模型.json", cdir / "算例结果.json"
    if not model_p.exists() or not res_p.exists():
        return ""
    model = _load_json(model_p)
    res = _load_json(res_p)
    if not isinstance(model, dict) or not isinstance(res, dict):
        return ""
    qty = res.get("量") or {}

    if chapter == 5:
        pid = str((block.get("支柱") or {}).get("id", ""))
        rows = _param_rows(model, qty, pid)
        md = ["## 二之一、参数与符号（算例模型）", ""]
        if rows:
            md += [f"本块可用的参数（本支柱 {pid} 与未标支柱的公共参数）。正文写参数取值一律用「引用」列的 "
                   "`{{键}}`，不手抄数字；取值范围照表写。", "",
                   "| 引用 | 符号 | 值 | 范围 | 单位 | 说明 |", "|---|---|---|---|---|---|"]
            md += rows
        else:
            md += [f"算例模型里没有归属本支柱 {pid} 的参数。"]
        conv = cdir / "符号与公式约定.md"
        if conv.exists():
            md += ["", "**符号与公式约定**（全文统一，原样照用）：", "",
                   conv.read_text(encoding="utf-8").strip()]
        return "\n".join(md) + "\n"

    if chapter == 6:
        fs = cdir / "实施例数据事实表.md"
        md = ["## 二之一、实施例数据事实表（算例模型 · 唯一数据源）", ""]
        if fs.exists():
            md += ["> 下面是 `config/实施例数据事实表.md` 全文（含数据字典）。", "",
                   fs.read_text(encoding="utf-8").strip()]
        else:
            md += ["> ⚠️ 事实表尚未生成——控制器须先跑 `build_fact_sheet.py` 再派发本任务。"]
        md += [""] + CH6_DATA_RULES
        # 第 6 章同样要拿到符号约定：实施例的算式是第 5 章公式的代入，符号若各写各的
        # （d 对 d_99、τ_s 对 T_d、κ 对 k_hys），公式健全性闸会报一符两定义，
        # 读者也对不上第 5 章。实测三节实施例全部出现了这种漂移。
        conv = cdir / "符号与公式约定.md"
        if conv.exists():
            md += ["", "**符号与公式约定**（与第 5 章完全一致，原样照用；本章以代入算式为主，"
                   "引用第 5 章公式时符号、上下标一字不改，不另起新符号）：", "",
                   conv.read_text(encoding="utf-8").strip()]
        return "\n".join(md) + "\n"

    if chapter == 7:
        declared, effects = [], []
        for key, q in qty.items():
            if not isinstance(q, dict):
                continue
            shown = _md_cell(q.get("显示", q.get("值")))
            src = str(q.get("出处") or "")
            if q.get("类型") == "声明":
                declared.append(f"| `{{{{{key}}}}}` | {shown} | {_md_cell(q.get('单位')) or '—'} | {_md_cell(src)} |")
            elif q.get("类型") == "派生" and (key.startswith("eff.") or "效果" in src):
                effects.append(f"| `{{{{{key}}}}}` | {shown} | {_md_cell(q.get('单位')) or '—'} "
                               f"| {_md_cell(q.get('表达式') or src)} |")
        if not declared:
            for key, e in (model.get("声明值") or {}).items():
                if isinstance(e, dict):
                    declared.append(f"| `{{{{{key}}}}}` | {_md_cell(e.get('值'))} | — | {_md_cell(e.get('出处'))} |")
        if not declared and not effects:
            return ""
        md = ["## 二之一、效果数据（算例模型）", "",
              "第 7 章的效果数字一律用 `{{键}}` 引用下列量，不手抄、不自造；声明值须连同出处口径一起写。", ""]
        if declared:
            md += ["**声明值**：", "", "| 引用 | 值 | 单位 | 出处 |", "|---|---|---|---|"] + declared + [""]
        if effects:
            md += ["**第 6 章关键效果量**（引擎派生）：", "",
                   "| 引用 | 值 | 单位 | 表达式/出处 |", "|---|---|---|---|"] + effects + [""]
        return "\n".join(md)

    return ""


def render(cfg: dict, block: dict) -> str:
    p = block["支柱"]
    ch = block["章"]
    sub = block["子点"]
    diff = _grant_difference(p["id"])

    md = [
        f"# 写作任务书 · 第 {ch} 章 · {block['标题']}",
        "",
        "> 你是**写作子代理**：全新上下文，只写这一块。所需的料全在下面，**不要去翻别的文件**。",
        "> 产出**回传**给控制器，**不落盘**（并行写文件会串味，落盘由控制器统一做）。",
        "",
        "## 一、这一块是什么",
        "",
        f"- **块 ID**：`{block['id']}`",
        f"- **落位**：第 {ch} 章，标题末尾保留锚标记 `[{block['锚']}]`（闸门靠它判贯通，不许删）",
        f"- **标题**：{block['标题']}",
        "",
        "## 二、项目事实（唯一内容源，不得编造、不得从别处照搬）",
        "",
        f"- **发明名称**：{cfg.get('发明名称','')}",
        f"- **技术领域**：{cfg.get('技术领域','')}",
        f"- **所属支柱**：{p['id']} {p['名称']}",
        f"- **本支柱要达成的目标**（第 4 章对应条目）：{p.get('目标','')}",
        f"- **本支柱要产出的效果**（第 7 章对应条目）：{p.get('效果','')}",
        f"- **🔥 关键区别（全文题眼，必须在正文落地）**：{p.get('关键区别','')}",
        "",
        "**本支柱认领的现有技术缺陷**（正文要指向它们）：",
        "",
        _defect_text(cfg, p) or "- （config 未声明）",
        "",
    ]

    if diff:
        md += [
            "**前置审查得出的区别特征**（检索结论，必须体现在「区别」要素里）：",
            "",
            f"> {diff}",
            "",
        ]

    if sub:
        md += [
            f"- **本小点**：{sub['名称']}",
            f"- **同一支柱的其它小点**（不要写它们的内容，避免重复）："
            + "、".join(x["名称"] for x in (p.get("子点") or []) if x["id"] != sub["id"]),
            "",
        ]

    pack = _data_pack(ch, block)
    if pack:
        md += [pack, ""]

    if ch == 6:
        has_material = _material_available()
        md += [
            "## 三、实施例走哪条路",
            "",
            f"- 本项目素材库：**{'有素材' if has_material else '无素材'}**",
            "- **有素材**：以 `inputs/` 与 `素材库/` 的真实数据、真实截图为准做包装",
            "- **无素材**：照实例的老套路写——设定一次典型事件贯穿全章，文字叙述完整执行链路，"
            "配数据表与界面示意图，规模与指标取该行业的合理典型值",
            "- 两条路的**结构要求相同**：工程载体 + 规模数据表 + 逐支柱落地 + 章末效果表",
            "",
        ]
        if pack:
            md += [
                "- 🔥 **本项目启用了算例模型**：上面「取合理典型值」一条不适用——"
                "数字只来自「二之一」的事实表与数据字典，一律写成 `{{键}}`",
                "",
            ]

    md += _formula_budget(cfg, block)
    md += _length_discipline(cfg, block)

    md += [
        "## 四、块级要素契约（逐条落齐，要素审会对着它核对）",
        "",
        _contract_slice(ch),
        "",
        "## 五、写法样板与颗粒度基准",
        "",
        "> 🔥 **只看格式与颗粒度，业务内容零参考**——样板里的业务概念一律不得带入本项目。",
        "",
        "```markdown",
        _example_slice(ch)[:4000],
        "```",
        "",
        "## 六、交付要求",
        "",
        "1. **第一阶段只写正文与表格，不插任何图片标记**（两阶段不可倒）。表格用 "
        "`[TABLE: 表名]`（冒号+名同行）紧跟 markdown 表格行，表前要有引出句。",
        "2. 段落节奏：**段→（引出句+表）→段→收束段**。不许一个大段写完把表全堆在段后。",
        "3. 段落开头不得雷同，连续 3 段同前缀会被写后闸拦。",
        "4. 不出现绝对化用语、标书腔（「支持XX功能」「满足XX要求」）、应试元话语。",
        "5. 产出**回传**，不写文件。",
        "",
    ]
    if ch in (3, 4, 7):
        lead = {3: "「（1）」「（2）」", 4: "「（1）」「（2）」", 7: "「一是」「二是」"}[ch]
        md += [
            f"6. **条目体例**：本章条目行直接以{lead}起头，锚标记挂在这一行上。大纲里的"
            "「目标（1）：」「效果一：」「收束段：」是排版标签，**一个字都不许带进正文**"
            "——带了标签，贯通闸不认落点，写后闸也会当场拦。",
            "",
        ]
    return "\n".join(md)


def _material_available() -> bool:
    idx = load_config.DATA_ROOT / "素材库" / "索引.md"
    if not idx.exists():
        return False
    return any(
        line.strip().startswith("|") and line.count("|") >= 3 and "文件名" not in line
        and "---" not in line
        for line in idx.read_text(encoding="utf-8").splitlines()
    )


def write_all(cfg: dict, o: dict, chapter: int) -> int:
    out_dir = load_config.CONFIG_DIR / "写作任务"
    out_dir.mkdir(parents=True, exist_ok=True)
    blocks = build(cfg, o, chapter)
    for b in blocks:
        (out_dir / f"{chapter:02d}_{b['id']}.md").write_text(
            render(cfg, b), encoding="utf-8"
        )
    return len(blocks)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="生成写作任务书")
    ap.add_argument("--chapter", type=int, default=5, choices=(3, 4, 5, 6, 7))
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)

    cfg = load_config.load_project_config()
    path = outline_mod.find_outline(load_config.DATA_ROOT)
    if path is None:
        print("❌ 找不到大纲（草稿/00_大纲.md）")
        return 1
    o = outline_mod.parse_file(path)

    if a.write:
        n = write_all(cfg, o, a.chapter)
        print(f"✅ 第 {a.chapter} 章拆成 {n} 块 → config/写作任务/")
        print("   派发纪律：只并行「写」不并行「落盘」；两道审（要素审→写法审）不能跳、不能反序")
        return 0

    for b in build(cfg, o, a.chapter):
        print(f"{b['id']:8s} {b['标题']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
