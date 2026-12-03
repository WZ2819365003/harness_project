#!/usr/bin/env python3
"""终审门禁：交件前的最后一关。

**框架不做专利性裁决**——能不能授权由审查员定。本闸只核对论述与结构的完备性，
报告里不出现「新颖性：通过」这类结论（那会给人虚假的安全感）。

判据（全部 ERROR，退出码 1）：
  1. 支柱贯通复校    —— 成稿可能漂移，大纲期过了不代表成稿还对
  2. 区别论述        —— 每支柱都要有指向现有技术的区别论述，且不是「非显而易见」套话
  3. 图表编号连续    —— 图1..图N / 表1..表N 无跳号
  4. 图表被引用      —— 每个图表前都有引出句
  5. 占位残留        —— 无 [IMAGE:]/[FIGURE:]/TODO/待填/<待填>
  6. 禁用语与黑名单  —— 复跑一遍（wave 拼接可能绕过写后闸）
  7. 七章齐全、无薄节 —— 最小写作单元 ≥400 字符（带表/公式的块 ≥200）
  8. 全文体量 —— 正文 ≥2500 字符/支柱（范例 3485/支柱）；**图表按成稿复卡**
     （图 ≥3/支柱、表 ≥4/支柱，与大纲闸同口径——此前只在大纲期卡，
     写作阶段删掉图表终审不知道）；算法类另require 行间公式 ≥6/支柱

用法：python3 lib/scripts/verify_patent.py --final [草稿...]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import load_config  # noqa: E402
import outline as outline_mod  # noqa: E402
import check_pillar_alignment as cpa  # noqa: E402
import check_draft_scope as cds  # noqa: E402
import measure_scale as ms  # noqa: E402
import check_outline_coverage as coc  # noqa: E402

# 薄节下限分两档：范例最小的小点只有 239 字正文（5.1(1)），但它配了一张表——
# 内容由表承载。一刀切 400 会**拒绝范例本身**，所以带表/带公式的块下限放到 200。
MIN_UNIT_CHARS = 400
MIN_UNIT_CHARS_WITH_VISUAL = 200
MIN_DIFF_CHARS = 20
# 全文体量：范例 3 支柱 → 12176 汉字（4059/支柱，measure_scale 口径：正文+表格，不计
# LaTeX 源码与生图提示词）。取其约 70% 作下限，拦的是"结构齐全但每节两句话"的空壳稿。
# 上限见 measure_scale.ceiling_findings：只设下限时每道审查都只会往稿里加内容。
MIN_PROSE_PER_PILLAR = 2900
# 行间公式：范例 62 个 / 3 支柱 = 20.7 个/支柱。下限取其约 30%，且**只对算法类发明生效**
# ——非算法类（结构、工艺、装置）本就不该被逼着凑公式。算法类的判定：config 显式声明
# `"算法类": false` 则关闭；未声明时按"稿中已出现行间公式"推断（写了就说明是这一类）。
MIN_FORMULA_PER_PILLAR = 6
EXEMPLAR = {"正文": 4059, "公式": 20.7, "图": 3.7, "表": 5.3, "页": 9.3}
THICK_RATIO = 1.25
PLACEHOLDER_PATTERNS = (
    r"\[IMAGE\s*[:：]", r"\[FIGURE\s*[:：]", r"\bTODO\b", r"待填", r"<[^>]{1,20}>",
    r"（待写", r"\[TABLE\](?!\s*[:：])",
    r"\{\{",   # 数据引用占位 {{键}} 未解析（resolve_data_refs.py --write 没跑或键未定义）
)
BOILERPLATE_DIFF = ("非显而易见", "并非简单拼接", "具有创造性", "具备新颖性")
DIFFERENCE_RE = cds.DIFFERENCE_RE
LEAD_IN_RE = cds.LEAD_IN_RE


def _is_substantive_difference(sentence: str) -> bool:
    """区别论述是否有实质内容：剥掉套话后仍有足够长度才算。

    **能力边界**：这是机械判据，只能拦"缺论述"和"纯套话堆砌"两类。
    「区别写得对不对、够不够构成实质区别」是判断活，归写法审子代理与代理师，
    脚本不越界去裁决。
    """
    t = re.sub(r"\s", "", sentence)
    if len(t) < MIN_DIFF_CHARS:
        return False
    for b in BOILERPLATE_DIFF:
        t = t.replace(b, "")
    return len(t) >= MIN_DIFF_CHARS


def _pillar_difference(text: str, cfg: dict) -> list[str]:
    """每个支柱的 5.n 节内必须有实质的区别论述。"""
    errs = []
    lines = text.splitlines()
    pillar_ids = [p["id"] for p in (cfg.get("支柱") or [])]

    # 按 5.n 节切片，归属到支柱
    sections: dict[str, list[str]] = {pid: [] for pid in pillar_ids}
    cur: str | None = None
    for raw in lines:
        s = raw.strip()
        m = outline_mod.SECTION_RE.match(s)
        if m:
            anchors = outline_mod.ANCHOR_RE.findall(s)
            cur = next((a.split("-")[0] for a in anchors
                        if a.split("-")[0] in pillar_ids), None)
            if int(m.group(1)) != 5:
                cur = None
            continue
        if outline_mod.CHAPTER_RE.match(s):
            cur = None
            continue
        if cur:
            sections[cur].append(s)

    for pid in pillar_ids:
        body = "\n".join(sections.get(pid) or [])
        if not body.strip():
            errs.append(f"支柱 {pid} 在第 5 章没有正文——终审不放行空支柱")
            continue
        if not DIFFERENCE_RE.search(body):
            errs.append(f"支柱 {pid} 缺「区别于现有技术」的论述")
            continue
        # 只有套话、没有具体差异 → 不算论述
        sentences = [
            s for s in re.split(r"[。！？\n]", body) if DIFFERENCE_RE.search(s)
        ]
        substantive = [s for s in sentences if _is_substantive_difference(s)]
        if not substantive:
            errs.append(
                f"支柱 {pid} 的区别论述只有套话（{'/'.join(BOILERPLATE_DIFF)}）"
                "——要写出具体差在哪，不是贴标签"
            )
    return errs


def _numbering_and_reference(text: str) -> list[str]:
    """图表标记是否连续可编号、是否都有引出句。"""
    errs = []
    lines = text.splitlines()
    fig_n = tbl_n = 0
    for i, raw in enumerate(lines):
        s = raw.strip()
        is_fig = bool(cds.IMAGE_RE.match(s))
        is_tbl = bool(cds.TABLE_RE.match(s)) and s.startswith("[TABLE")
        if not (is_fig or is_tbl):
            continue
        if is_fig:
            fig_n += 1
        else:
            tbl_n += 1
        lead = ""
        for back in range(i - 1, max(-1, i - 6), -1):
            t = lines[back].strip()
            if t and not t.startswith(("|", "[", "#", ">")):
                lead = t
                break
        if not LEAD_IN_RE.search(lead):
            kind = "图" if is_fig else "表"
            errs.append(f"L{i+1}: {kind}标记前没有引出句（「……如下{kind}所示。」）")
    return errs


def _placeholders(text: str) -> list[str]:
    errs = []
    for i, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if s.startswith(">") or s.startswith("#"):
            continue
        # 「<待填>」式占位只在正文文字里找：行内公式 $e_k>0$ … $u<\bar u$ 的不等号会被
        # 尖括号判据连成一对误报（PID 稿三处）
        s_text = re.sub(r"\[FORMULA\s*[:：][^\]]*\]", "", re.sub(r"\$[^$\n]*\$", "", s))
        for pat in PLACEHOLDER_PATTERNS:
            if re.search(pat, s_text if pat.startswith("<") else s):
                errs.append(f"L{i}: 占位残留（命中 /{pat}/）：{s[:50]}")
                break
    return errs


def _thin_units(text: str) -> list[str]:
    """最小写作单元太薄——大纲期看不出来，成稿必须卡。"""
    errs = []
    for ch, sub, start, buf in cds._blocks(text):
        if ch not in (5, 6) or sub is None:
            continue
        body = "\n".join(buf)
        n = len(re.sub(r"\s", "", "\n".join(
            x for x in buf if not x.strip().startswith(("|", "["))
        )))
        has_carrier = bool(
            re.search(r"\[TABLE\s*[:：]", body) or re.search(r"\[FORMULA\s*[:：]", body)
        )
        floor = MIN_UNIT_CHARS_WITH_VISUAL if has_carrier else MIN_UNIT_CHARS
        if n < floor:
            hint = "（本块有表/公式承载，下限已放宽）" if has_carrier else ""
            errs.append(
                f"L{start}: {sub[:36]} 仅 {n} 字符 < 下限 {floor}{hint}——写透了再出件"
            )
    return errs


def _is_algorithmic(text: str, cfg: dict) -> bool:
    if "算法类" in cfg:
        return bool(cfg["算法类"])
    return "[FORMULA" in text          # 写了行间公式，就按算法类要求


def _composition(text: str, cfg: dict) -> dict:
    o = outline_mod.parse(text)
    n = max(1, len(cfg.get("支柱") or []))
    return {
        "支柱": n, "正文": ms.hanzi(text), "公式": len(o["公式"]),
        "图": len(o["图"]), "表": len(o["表"]),
    }


def advisories(text: str, cfg: dict) -> list[str]:
    """不阻断的提示：把本稿与范例的**每支柱构成**摆在一起，缺哪一类、多哪一类一眼可见。"""
    c = _composition(text, cfg)
    n = c["支柱"]
    out = ["每支柱构成对照（范例 = 3 支柱，Word 28 页 / LibreOffice 42 页）："]
    algo = _is_algorithmic(text, cfg)
    for k in ("正文", "公式", "图", "表"):
        mine = c[k] / n
        ex = EXEMPLAR[k]
        unit = "汉字" if k == "正文" else "个/张"
        # 范例是算法类交底书，其公式密度对结构、工艺、装置类没有参照意义。
        # 硬判据已按 `算法类: false` 关闭，构成对照若仍照比并打上"明显偏薄"，
        # 等于一边放行一边劝人去凑公式——工艺稿的推导本就该落在步骤与参数上。
        if k == "公式" and not algo:
            out.append(f"  {k}：本稿 {mine:.1f} {unit}／非算法类，不与范例对比")
            continue
        pct = mine / ex * 100 if ex else 100
        flag = ("  ⚠️ 明显偏薄" if pct < 60
                else "  ⚠️ 明显偏厚" if pct > THICK_RATIO * 100 else "")
        out.append(f"  {k}：本稿 {mine:.1f} {unit}／范例 {ex} → {pct:.0f}%{flag}")
    for f in ms.ceiling_findings(text):
        if not f["blocking"]:
            out.append(f"⚠️ [{f['code']}] {f['msg']}")
    return out


def _document_scale(text: str, cfg: dict) -> list[str]:
    """全文体量闸：下限拦空壳稿；上限拦越写越厚（只有全文汉字与表数两项阻断）。"""
    prose = ms.hanzi(text)
    n = max(1, len(cfg.get("支柱") or []))
    errs = [f"{f['msg']}" for f in ms.ceiling_findings(text) if f["blocking"]]
    floor = MIN_PROSE_PER_PILLAR * n
    if prose < floor:
        errs.append(
            f"全文正文仅 {prose} 汉字 < 下限 {floor}（{MIN_PROSE_PER_PILLAR}×{n} 支柱）"
            f"——范例是 {EXEMPLAR['正文']} 汉字/支柱，本稿不到范例的 "
            f"{prose / (EXEMPLAR['正文'] * n) * 100:.0f}%"
        )
    o = outline_mod.parse(text)
    need_fig, need_tab = coc.FIG_PER_PILLAR * n, coc.TAB_PER_PILLAR * n
    if len(o["图"]) < need_fig:
        errs.append(
            f"成稿图 {len(o['图'])} 张 < 下限 {need_fig} 张（{coc.FIG_PER_PILLAR}×{n} 支柱）"
            f"——大纲期排定的图表在撰写阶段被删掉了，终审必须复卡"
        )
    if len(o["表"]) < need_tab:
        errs.append(
            f"成稿表 {len(o['表'])} 张 < 下限 {need_tab} 张（{coc.TAB_PER_PILLAR}×{n} 支柱）"
        )

    if _is_algorithmic(text, cfg):
        n_f = len(outline_mod.parse(text)["公式"])
        f_floor = MIN_FORMULA_PER_PILLAR * n
        if n_f < f_floor:
            errs.append(
                f"行间公式仅 {n_f} 个 < 下限 {f_floor}（{MIN_FORMULA_PER_PILLAR}×{n} 支柱）"
                f"——范例是 {EXEMPLAR['公式']} 个/支柱。算法类交底书的推导过程要用 "
                f"[FORMULA:] 写成公式对象，不要压缩成一句话带过；"
                f"若本发明确非算法类，在 config 里声明 \"算法类\": false 关闭本判据"
            )
    return errs


def verify(text: str, cfg: dict) -> list[str]:
    errs: list[str] = []
    o = outline_mod.parse(text)

    for ch in range(1, 8):
        if ch not in o["章"]:
            errs.append(f"缺第 {ch} 章（{outline_mod.CHAPTER_NAMES[ch]}）")

    errs += [f"[贯通] {e}" for e in cpa.check(cfg, o)]
    errs += [f"[区别] {e}" for e in _pillar_difference(text, cfg)]
    errs += [f"[引用] {e}" for e in _numbering_and_reference(text)]
    errs += [f"[占位] {e}" for e in _placeholders(text)]
    errs += [f"[薄节] {e}" for e in _thin_units(text)]
    errs += [f"[体量] {e}" for e in _document_scale(text, cfg)]
    errs += [
        f"[禁用语] L{f['line']}: {f['msg']}"
        for f in cds._check_banned(text)
    ]
    return errs



def _chapter_drafts(root: Path) -> list[Path]:
    """章草稿 = 草稿/01_*.md .. 07_*.md。
    **排除 00_大纲.md**——大纲是计划不是章节，混进来会把图表标记重复计入。"""
    return sorted(
        p for p in (root / "草稿").glob("[0-9][0-9]_*.md")
        if not p.name.startswith("00_")
    )

def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="终审门禁")
    ap.add_argument("draft", nargs="*")
    ap.add_argument("--final", action="store_true")
    a = ap.parse_args(argv)

    cfg = load_config.load_project_config()
    if a.draft:
        paths = [Path(x) for x in a.draft]
    else:
        paths = _chapter_drafts(load_config.DATA_ROOT)
    if not paths:
        print("❌ 找不到草稿（草稿/NN_*.md）")
        return 1

    text = "\n".join(p.read_text(encoding="utf-8") for p in paths)
    errs = verify(text, cfg)

    if errs:
        print(f"❌ 终审门禁未通过（{len(errs)} 项）：")
        for e in errs:
            print(f"  - {e}")
        return 1

    o = outline_mod.parse(text)
    print("✅ 终审门禁通过")
    print(f"   7 章齐全｜{len(cfg.get('支柱') or [])} 支柱贯通｜"
          f"图 {len(o['图'])} 张｜表 {len(o['表'])} 张｜行间公式 {len(o['公式'])} 个")
    for line in advisories(text, cfg):
        print(f"   {line}")
    print("   注：本闸只核对论述与结构完备性，**不做专利性裁决**——"
          "能不能授权由审查员定。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
