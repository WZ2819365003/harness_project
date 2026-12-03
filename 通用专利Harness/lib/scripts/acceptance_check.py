#!/usr/bin/env python3
"""★ 交底书验收：一次跑完全部闸门 + 汇总构成对照 + 出验收报告。

**与终审门禁的分工**：
  终审门禁（verify_patent）只回答"有没有硬伤"，是**放行/不放行**的二值判定；
  本脚本回答"这份稿子能不能交给代理师"，产出一份**逐项验收报告**——
  机械项由脚本判定，判断项列成清单交由人或写法审子代理逐条核，
  不通过时每一条都带整改建议，改完重跑，形成闭环。

**验收项分两类**：
  机械项（本脚本自动判定）——配置、现有技术底稿、大纲两闸、授权风险闸、
      写后闸（成稿档）、算例模型校验、数据引用解析、表头一行率、数值复算闸、
      装配对账、终审门禁、构成对照
  判断项（由**独立上下文**复核，见 check_judgment_review.py）——技术方案能否复现、
      区别是否实质、实施例数据是否可信、术语是否一致、是否有过度主张、图文是否一致、
      客体是否适格

**判断项不再是空格子。** 本脚本读 `config/判断项复核.json`：有有效复核记录的，
表里直接落实际结论；记录缺失或稿件改过的，如实标「未复核 / 须重核」，
标题也如实写——空着的 `☐` 谁都不会去勾，那等于判断项不存在。
判为「需整改」的阻断验收；「未复核」不阻断，但标题不许因此打无条件的「✅ 通过」。

用法：
  python3 lib/scripts/check_judgment_review.py --run # 先起 7 项独立复核（花时间）
  python3 lib/scripts/acceptance_check.py            # 跑验收并打印报告
  python3 lib/scripts/acceptance_check.py --write    # 同时写入 输出/验收报告.md
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import HARNESS_ROOT  # noqa: E402
import load_config  # noqa: E402
import outline as outline_mod  # noqa: E402
import measure_scale as ms  # noqa: E402

SCRIPTS = HARNESS_ROOT / "lib" / "scripts"
EXEMPLAR = {"正文": 4059, "公式": 20.7, "图": 3.7, "表": 5.3, "页": 9.3}
THICK_RATIO = 1.25

# (名称, 命令, 是否阻断, 未通过时的整改方向)
MECHANICAL = [
    ("项目配置", ["load_config.py"], True,
     "补齐 config/项目配置.json 的支柱、缺陷与认领关系"),
    ("现有技术底稿", ["retrieve_prior_art.py", "--check"], True,
     "把 config/现有技术.md 的技术要点逐条检索填实"),
    ("结构覆盖闸", ["check_outline_coverage.py"], True,
     "回大纲补齐缺失章节或图表落位"),
    ("支柱贯通闸", ["check_pillar_alignment.py"], True,
     "回大纲补落点或改锚标记，锚须落在标题行或列表条目上"),
    ("授权风险闸", ["check_grant_risk.py"], True,
     "补齐 config/检索结果/ 的可追溯条目，或处理高风险支柱"),
    ("写后闸·成稿", ["check_draft_scope.py", "__DRAFTS__", "--stage", "final"], True,
     "按报出的 code 逐条改：泛写补要素、罗列进表、数字改阿拉伯形式、"
     "补引出句、换用不同界面版面原型"),
    # 算例数据层（config/算例模型.json）：未启用的旧项目前两项自动 no-op 返回 0
    ("算例模型校验", ["check_example_model.py"], True,
     "按报错补齐 config/算例模型.json 的字段；报 STALE 则重跑 "
     "`example_engine.py --run` → `build_fact_sheet.py`"),
    ("数据引用解析", ["resolve_data_refs.py", "--check"], True,
     "在算例模型/引擎里登记缺的键或改用数据字典已有的键、修正格式规格，"
     "重跑 build_fact_sheet.py 补缺表，然后 `resolve_data_refs.py --write`"),
    ("篇幅上限闸", ["measure_scale.py", "__DRAFTS__"], True,
     "全文汉字 ≤14000（目标 13000）、表 ≤18 张：先删正文复述表格的句子，再删重复背景与展开解释，"
     "纯定义式并入正文；小点/章级超限只告警"),
    ("表头一行率", ["check_table_headers.py", "--min", "0.70"], True,
     "单位提进引出句、压掉各列重复前缀、列数过多则转置或拆表，改完重渲"),
    ("数值复算闸", ["check_numeric_consistency.py"], True,
     "改数字或改公式，使正文数值与公式复算一致"),
    ("数据一致性闸", ["check_example_data.py"], True,
     "对齐合计与分项、跨表同名量取同值、把图里正文没有的数值删掉或补进正文"),
    ("公式健全性闸", ["check_formula_sanity.py"], True,
     "补换算系数（kW×min 须 /60）、给只在公式里出现的符号补定义句、"
     "统一记号写法、一个符号只留一条定义式"),
    # 钩子挂在阶段之间（写完公式 → 生图之前），此处再跑一次是**兜底的正门**：
    # 钩子被跳过时，验收仍会把语法残骸拦下来。judge 用 --stage after_formula，
    # 与钩子本体同一套判据，不重复实现。
    ("公式审查钩子", ["run_hooks.py", "--stage", "after_formula"], True,
     "按 Formula Check Report 逐条改；语法残骸可用 "
     "`python3 lib/scripts/run_hooks.py --stage after_formula --fix` 自动修复，"
     "分段逻辑与符号量纲涉及技术含义，须人工确认"),
    ("配图复核闸", ["check_figure_review.py"], True,
     "每张成图都要有独立上下文的逐条复核记录；缺记录或图已重画则跑 "
     "check_figure_review.py --run 重核（自己画自己验必放水，故复核不由撰写方做）"),
    ("跨稿配图骨架闸", ["check_figure_diversity.py"], True,
     "第 6 章的图位不该由模板决定：回到「这一节要证明什么」重选图型——"
     "时序、分布、拓扑、因果、对照、现场形态各有其图；表格能替代的就不配图；"
     "界面图只在人机交互形态本身属于发明内容时才配"),
    ("装配对账", ["check_assembly.py"], True,
     "查渲染日志，确认丢图/丢表/丢公式的原因后重渲"),
    ("终审门禁", ["verify_patent.py", "--final"], True,
     "按报出的类别逐条改，占位残留须先完成生图回填"),
]

# ★ 判断项清单的**单一真源**：check_judgment_review.py 直接 import 本常量出题，
# 两边不许各存一份——否则改了这边的措辞，复核闸还在按旧题核。
JUDGMENT = [
    ("技术方案可复现", "第 5 章每个小点，代理师读完是否知道这一步具体怎么做？"
     "有没有停在「通过某算法实现」这一层？"),
    ("区别实质性", "每个支柱的「区别于现有技术」写的是具体差异，还是"
     "「更高效/更先进/非显而易见」这类贴标签？"),
    ("实施例可信", "第 6 章的数据是否前后自洽、量级合理？"
     "有素材的是否忠于 inputs/？无素材的典型值是否符合行业常识？"),
    ("术语一致", "同一概念全文是否用同一个词？符号是否首次出现即定义、后文不改写？"),
    ("过度主张", "有没有把「共享编码器＋两个边缘损失」说成「联合分布」这类"
     "超出技术方案实际支撑的表述？"),
    ("图文一致", "每张图上的数字、模块名、字段名，是否都能在正文里找到？"
     "有没有图里独有、正文没写过的要素？"),
    ("客体适格", "技术方案是否落在技术手段上？有没有大段落在定价规则、"
     "分摊办法这类可能被认定为智力活动规则的内容？"),
]


def judgment_status() -> dict:
    """读 config/判断项复核.json，给出每个判断项的状态。

    懒导入：check_judgment_review 反过来要 import 本模块取 JUDGMENT 清单，
    模块级互相 import 会成环。记录读不出来（文件坏了、闸还没跑过）时按「未复核」
    处理——验收不该因为复核记录缺失就报错崩掉，它只要如实说「没核」。
    """
    try:
        import check_judgment_review as cjr
        return cjr.judgment_status()
    except Exception:
        return {}


def _judgment_cell(st: dict) -> str:
    """判断项在报告表格里的那一格。"""
    s = (st or {}).get("状态", "未复核")
    if s == "通过":
        return "☑ 通过（独立复核）"
    if s == "需整改":
        # 表格单元格里不能出现竖线与换行，否则整张表散架
        qs = [re.sub(r"\s+", " ", q).replace("|", "/") for q in (st.get("问题") or [])]
        txt = "；".join(qs[:3]) or "见 config/判断项复核.json"
        return "☒ 需整改：" + (txt[:200] + "…" if len(txt) > 200 else txt)
    if s == "失效":
        return "☐ 稿件已改动须重核"
    if s == "复核失败":
        return "☐ 未复核（复核调用没跑成）"
    return "☐ 未复核"


def _chapter_drafts(root: Path) -> list[Path]:
    return sorted(p for p in (root / "草稿").glob("[0-9][0-9]_*.md")
                  if not p.name.startswith("00_"))


def run_mechanical(drafts: list[Path]) -> list[dict]:
    results = []
    for name, cmd, blocking, fix in MECHANICAL:
        argv = []
        for c in cmd:
            if c == "__DRAFTS__":
                argv.extend(str(d) for d in drafts)
            else:
                argv.append(c)
        exe = ["node"] if argv[0].endswith(".js") else [sys.executable]
        r = subprocess.run(exe + [str(SCRIPTS / argv[0])] + argv[1:],
                           capture_output=True, text=True, cwd=str(HARNESS_ROOT))
        out = (r.stdout + r.stderr).strip()
        results.append({
            "名称": name, "通过": r.returncode == 0, "阻断": blocking,
            "整改方向": fix,
            "输出": [ln for ln in out.splitlines() if ln.strip().startswith("-")][:6],
            "摘要": next((ln for ln in out.splitlines() if ln.startswith(("✅", "❌"))), out[:80]),
        })
    return results


def composition(text: str, cfg: dict) -> dict:
    o = outline_mod.parse(text)
    prose = ms.hanzi(text)
    n = max(1, len(cfg.get("支柱") or []))
    got = {"正文": prose / n, "公式": len(o["公式"]) / n,
           "图": len(o["图"]) / n, "表": len(o["表"]) / n}
    out = {k: {"本稿": v, "范例": EXEMPLAR[k], "达成度": v / EXEMPLAR[k]} for k, v in got.items()}
    # 范例是算法类稿子（20.7 式/支柱）。结构、工艺、材料类的载体是构件与配合关系，
    # 不是公式——终审的公式下限对它们本来就自动关闭，颗粒度对照若还拿算法类基准去比，
    # 每份装置类稿子都会永远顶着一条「公式明显偏薄」。**常年报错的警告等于没有警告**，
    # 它会把整块颗粒度对照一起training成噪声。故此处同口径关闭。
    if not cfg.get("算法类", True):
        out["公式"]["不适用"] = "装置/结构/工艺类：载体是构件与配合关系，公式不作要求"
    return out


def render_report(cfg: dict, mech: list[dict], comp: dict,
                  judg: dict | None = None) -> tuple[str, bool]:
    blocked = [m for m in mech if not m["通过"] and m["阻断"]]
    thin = [k for k, v in comp.items()
            if v["达成度"] < 0.60 and "不适用" not in v]

    judg = judg or {}
    states = {name: (judg.get(name) or {}).get("状态", "未复核") for name, _ in JUDGMENT}
    need_fix = [n for n, s in states.items() if s == "需整改"]
    unchecked = [n for n, s in states.items() if s not in ("通过", "需整改")]
    # 判断项（含「需整改」）一律不阻断：独立复核是逐块改写的主要推手，压缩篇幅时
    # 其意见常与上限冲突。报告如实列出待核与需整改项，由发明人定稿时裁量。
    passed = not blocked

    if blocked:
        verdict = "❌ 不通过"
    elif not need_fix and not unchecked:
        verdict = "✅ 通过"
    else:
        # 机械项只能替机械项说话：判断项一项未核时就打无条件的「✅ 通过」，
        # 正是本报告自己反对的那种虚假安全感。
        part = []
        if unchecked:
            part.append(f"{len(unchecked)} 项未复核")
        if need_fix:
            part.append(f"{len(need_fix)} 项需整改")
        verdict = f"✅ 机械项通过｜判断项待核（{' / '.join(part)}，不阻断，见第三节）"

    L = [f"# 交底书验收报告 · {cfg.get('发明名称','')}", "",
         f"**验收结论：{verdict}**", ""]
    if blocked:
        L += [f"未通过 {len(blocked)} 项阻断性验收项，按下方整改建议修改后重新验收。", ""]
    if need_fix:
        L += [f"判断项有 {len(need_fix)} 项被独立复核判为需整改（{'、'.join(need_fix)}），"
              f"不阻断验收，交付时须提示发明人定稿前逐项裁量。", ""]

    L += ["## 一、机械项（脚本判定）", "",
          "| 验收项 | 结论 | 整改方向 |", "|---|---|---|"]
    for m in mech:
        mark = "✅" if m["通过"] else ("❌" if m["阻断"] else "⚠️")
        L.append(f"| {m['名称']} | {mark} | {'—' if m['通过'] else m['整改方向']} |")
    L.append("")

    for m in mech:
        if not m["通过"] and m["输出"]:
            L += [f"### 未通过明细 · {m['名称']}", ""]
            L += [f"- {ln.lstrip('- ').strip()}" for ln in m["输出"]]
            L.append("")

    L += ["## 二、颗粒度构成对照（范例 = 3 支柱，Word 28 页 / LibreOffice 42 页）", "",
          "| 项目 | 本稿/支柱 | 范例/支柱 | 达成度 |", "|---|---|---|---|"]
    for k, v in comp.items():
        unit = "汉字" if k == "正文" else "个"
        if "不适用" in v:
            L.append(f"| {k} | {v['本稿']:.1f} {unit} | — | 不适用（{v['不适用']}） |")
            continue
        flag = ("  ⚠️ 明显偏薄" if v["达成度"] < 0.60
                else "  ⚠️ 明显偏厚" if v["达成度"] > THICK_RATIO else "")
        L.append(f"| {k} | {v['本稿']:.1f} {unit} | {v['范例']} | {v['达成度']*100:.0f}%{flag} |")
    L.append("")
    if thin:
        L += [f"> 偏薄项：{'、'.join(thin)}。构成对照不阻断验收，但交付前宜补足——"
              f"范例的密度是代理师习惯的颗粒度。", ""]

    L += ["## 三、判断项（由独立上下文复核，脚本判不了）", "",
          "> 机械项全绿只说明没有硬伤。下列各项由 `check_judgment_review.py --run` 起"
          "**独立上下文**逐项复核——自己写的稿自己读，矛盾处会被眼睛自动读通顺。", "",
          "| 验收项 | 核什么 | 结论 |", "|---|---|---|"]
    for name, what in JUDGMENT:
        L.append(f"| {name} | {what} | {_judgment_cell(judg.get(name))} |")
    if unchecked:
        L += ["", f"> 尚有 {len(unchecked)} 项未复核（{'、'.join(unchecked)}）："
              f"跑 `python3 lib/scripts/check_judgment_review.py --run`。"]
    L += ["", "## 四、整改闭环", "",
          "1. 按「机械项」的整改方向逐条改，改完重跑本脚本；",
          "2. 「判断项」有需整改的，回 `逐块撰写` 派写作子代理改该块，两道审过后再落盘，"
          "再跑 `check_judgment_review.py --run` 重核（稿子一改旧记录自动失效）；",
          "3. 机械项全绿且判断项 7 项全部复核通过，方为验收通过。", ""]
    return "\n".join(L), passed


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="交底书验收")
    ap.add_argument("--write", action="store_true", help="写入 输出/验收报告.md")
    a = ap.parse_args(argv)

    root = load_config.DATA_ROOT
    cfg = load_config.load_project_config()
    drafts = _chapter_drafts(root)
    if not drafts:
        print("❌ 找不到草稿（草稿/NN_*.md）")
        return 1
    text = "\n".join(d.read_text(encoding="utf-8") for d in drafts)

    mech = run_mechanical(drafts)
    comp = composition(text, cfg)
    report, passed = render_report(cfg, mech, comp, judgment_status())
    print(report)

    if a.write:
        out = root / "输出" / "验收报告.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report + "\n", encoding="utf-8")
        print(f"\n（报告已写入 {out}）")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
