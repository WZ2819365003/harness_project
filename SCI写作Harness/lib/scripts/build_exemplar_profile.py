#!/usr/bin/env python3
"""投稿范例 → 写作画像（W10-A；计划 `docs/superpowers/plans/2026-09-27-W10-文献知识库与写作画像.md` §W10-A）。

读若干篇已投稿的 IEEE 双栏 PDF（`--pdf`，可重复），逐篇抽统计量（口径见 `lib/style_kit/measure.py`），
合成中位数 + 最小 / 最大，并由此定 `check_style`（S5 文风闸）的阈值：

- `assets/journals/<J>/<type>/exemplar_profile.json`：**只有数**。`sources` 是各 PDF 的 sha256（不记文件名、不记题名）；
  `papers[]` 逐篇统计量；`aggregate` 合成；`thresholds`（平铺的数，可人工改）+ `threshold_basis`（每个阈值怎么来的）；
  `method`（限定语清单、比较词、近五年口径——都是 harness 自己的词表，不是范例原文）；
- `docs/参考/投稿范例_写作画像.md`：人读版，同样只有统计。

**范例原文只在内存里过一遍，不落盘、不进画像**（`案例/` 不入库）。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/build_exemplar_profile.py \\
        --pdf 案例/A.pdf --pdf 案例/B.pdf [--label TII …] --journal TII --article-type regular_paper \\
        [--hedge-patterns 清单.json] [--profile-out …] [--doc-out …]

退出码经 `protocol.exit_code()`：写成 → 0；某篇没认出摘要 / 参考文献等 → warn（1，画像照写，人读版里标出）；
PDF 不存在 / 读不了 / 限定语清单不合法 → 2（不写任何文件）。
"""
from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths, store  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from style_kit import text as T  # noqa: E402
from style_kit.measure import (  # noqa: E402
    RECENT_WINDOW_YEARS,
    aggregate,
    derive_thresholds,
    measure_document,
)
from style_kit.pdf_document import read_pdf, sha256_file  # noqa: E402

PROFILE_NAME = "exemplar_profile.json"
DOC_REL = Path("docs") / "参考" / "投稿范例_写作画像.md"


def _add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--pdf", action="append", required=True, help="范例 PDF（可重复）")
    p.add_argument("--label", action="append", default=None,
                   help="每篇的短标签（如期刊缩写；与 --pdf 同序，可省）。不要写题名")
    p.add_argument("--journal", required=True, help="期刊缩写，如 TII")
    p.add_argument("--article-type", required=True, dest="article_type", help="文章类型，如 regular_paper")
    p.add_argument("--hedge-patterns", dest="hedge_patterns", default=None,
                   help="限定语清单 JSON（字符串数组）；缺省用 style_kit.text.DEFAULT_HEDGE_PATTERNS")
    p.add_argument("--year", type=int, default=None,
                   help="统一覆盖各篇的论文年份（缺省取各 PDF 的 CreationDate）")
    p.add_argument("--profile-out", dest="profile_out", default=None,
                   help=f"画像输出路径（缺省 assets/journals/<J>/<type>/{PROFILE_NAME}）")
    p.add_argument("--doc-out", dest="doc_out", default=None, help=f"人读版输出路径（缺省 {DOC_REL.as_posix()}）")


def _load_hedges(path: str | None) -> T.HedgeMatcher:
    if path is None:
        return T.HedgeMatcher()
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(doc, list) or not all(isinstance(x, str) for x in doc):
        raise ValueError(f"--hedge-patterns {path}：必须是字符串数组")
    return T.HedgeMatcher(doc)


def _rel(p: Path) -> str:
    try:
        return p.resolve().relative_to(paths.HARNESS_ROOT).as_posix()
    except ValueError:
        return str(p)


# ——————————————————————————— 人读版 ———————————————————————————

ROWS: tuple[tuple[str, str, str], ...] = (
    ("abstract_words", "摘要词数", "{:g}"),
    ("introduction_words", "引言词数", "{:g}"),
    ("body_words", "正文词数（引言 … 结论）", "{:g}"),
    ("contribution_bullets", "贡献条目数", "{:g}"),
    ("contribution_disclaimers", "其中以免责分句收尾", "{:g}"),
    ("roadmap_sentence", "有路线图句（1 = 有）", "{:g}"),
    ("related_work_paragraphs", "文献综述段数", "{:g}"),
    ("related_work_cites_per_paragraph_median", "每段引用数（中位）", "{:g}"),
    ("related_work_comparison_share", "带比较词的文献段占比", "{:.0%}"),
    ("related_work_uncompared_cites_max", "无比较词文献段的最大引用数", "{:g}"),
    ("figures", "图数", "{:g}"),
    ("tables", "表数", "{:g}"),
    ("equations", "编号公式数", "{:g}"),
    ("references", "参考文献数", "{:g}"),
    ("references_year_median", "文献年份中位数", "{:g}"),
    ("references_recent_share", "近五年文献占比", "{:.0%}"),
    ("references_ieee_trans_share", "IEEE Trans. 占比", "{:.0%}"),
    ("mean_sentence_length", "平均句长（词）", "{:.1f}"),
    ("hedge_sentences", "限定句数", "{:g}"),
    ("hedge_per_1000_words", "限定句密度（每千词）", "{:.2f}"),
)


def _fmt(v: Any, fmt: str) -> str:
    if v is None:
        return "—"
    try:
        return fmt.format(v)
    except (ValueError, TypeError):
        return str(v)


def render_doc(profile: dict[str, Any]) -> str:
    papers = profile["papers"]
    agg = profile["aggregate"]
    names = [f"范例 {chr(65 + i)}" for i in range(len(papers))]
    L: list[str] = [
        "# 投稿范例写作画像（统计，不含原文）",
        "",
        f"> 由 `lib/scripts/build_exemplar_profile.py` 于 {profile['built_on']} 生成——**请勿手改**（重跑会覆盖）；"
        f"阈值要改就改 `{profile['profile_path']}` 的 `thresholds`，并在 `threshold_basis` 写依据。",
        f"> 期刊画像：{profile['journal']} / {profile['article_type']}；范例 {profile['n_papers']} 篇。"
        "只记统计量：没有任何一句范例原文、题名或文件名，来源只记 PDF 的 sha256。",
        "",
        "## 范例",
        "",
        "| 范例 | 标签 | sha256（前 12 位） | 页数 | 论文年份 |",
        "|---|---|---|---|---|",
    ]
    for name, p in zip(names, papers):
        L.append(f"| {name} | {p.get('label') or '—'} | `{p['sha256'][:12]}` | {p.get('pages') or '—'} | "
                 f"{p.get('year') or '—'}（{p.get('year_source', '—')}） |")
    L += ["", "## 逐篇统计与合成", "",
          "| 统计量 | " + " | ".join(names) + " | 中位数 | 范围 |",
          "|---|" + "---|" * len(names) + "---|---|"]
    for key, label, fmt in ROWS:
        vals = [_fmt(p.get(key), fmt) for p in papers]
        a = agg.get(key) or {}
        rng = f"{_fmt(a.get('min'), fmt)} – {_fmt(a.get('max'), fmt)}"
        L.append(f"| {label} | " + " | ".join(vals) + f" | {_fmt(a.get('median'), fmt)} | {rng} |")
    sp = agg["spelling"]
    L += ["", "## 拼写体系", "",
          "| 范例 | 美式变体 | 英式变体 | 判定 |", "|---|---|---|---|"]
    for name, p in zip(names, papers):
        s = p["spelling"]
        L.append(f"| {name} | {s['us']} | {s['uk']} | {s['system']} |")
    L.append(f"| 合计 | {sp['us']} | {sp['uk']} | 主导：{sp['dominant']} |")
    dist = agg["references_age_distribution"]
    L += ["", "## 参考文献年龄分布（论文年份 − 文献年份，合计）", "",
          "| 0–2 年 | 3–5 年 | 6–10 年 | 11 年以上 | 年份不明 |", "|---|---|---|---|---|",
          "| " + " | ".join(f"{dist['counts'][k]}（{_fmt(dist['shares'][k], '{:.0%}')}）"
                           for k in ("0-2", "3-5", "6-10", "11+", "unknown")) + " |"]
    L += ["", "## 由画像定的文风闸阈值（`check_style.py`，S5，全部 warn）", "",
          "| 阈值键 | 值 | 依据 | 用在哪条规则 |", "|---|---|---|---|"]
    uses = {
        "abstract_words_max": "`abstract_too_long`",
        "hedge_per_1000_words_max": "`hedge_density_high`",
        "refs_min": "`refs_too_few`",
        "refs_recent_share_min": "`refs_recent_share_low`（W10-B `check_kb` 的 `bib_recent_share_low` 也读它）",
        "recent_window_years": "近五年口径",
        "related_work_listy_min_cites": "`related_work_listy`",
        "spelling_system": "`spelling_mixed`",
        "contribution_disclaimer_share_max": "`contribution_not_claim`",
    }
    for k, v in profile["thresholds"].items():
        L.append(f"| `{k}` | {v} | {profile['threshold_basis'].get(k, '—')} | {uses.get(k, '—')} |")
    m = profile["method"]
    L += ["", "## 口径", "",
          "- **词**：字母数字串（小数算一个词），引用号 `[n]` 不计；**正文** = 引言到结论各节的段落（不含摘要、附录、致谢、"
          "图表题注、表格、公式、参考文献）。PDF 里只收正文字号（全文字号众数）的行。",
          "- **贡献条目**：引言里最后一个提到 contribution 且后面跟着列表条目的段之后的连续条目（或该段里的 `1) … 2) …`）；"
          "条目最后一句的最后一个分句含限定语或否定式（is not / neither / cannot …）→ **免责句**，否则是主张句。",
          "- **文献综述段**：「相关工作」节的全部段 ∪ 引言里带引用的段（贡献条目、路线图段除外）。"
          "每段引用数 = 段内不同文献号数；比较词表见 `method.comparison_terms`。",
          f"- **近五年**：{m['recent_rule']}；论文年份取 PDF 的 CreationDate（本稿取检查当年）。",
          "- **IEEE Trans. 占比**：条目里出现 `IEEE Trans.` / `IEEE Transactions` 的比例。",
          "- **限定句密度**：摘要 + 正文里含下列任一模式的句数 ÷ 词数 × 1000（大小写不敏感、按词边界）：",
          "  " + "、".join(f"`{p}`" for p in m["hedge_patterns"]) + "。",
          "- **拼写体系**：-ize/-ise、-yze/-yse、-or/-our、-l-/-ll-、-er/-re、-ense/-ence、-ment/-ement 各族的美式 / 英式变体计数；"
          "只存数。",
          "- 图 / 表 / 编号公式：图题行首 `Fig. N`、表题 `TABLE N`、栏右缘的 `(N)`；编号连续时取最大号。",
          ""]
    return "\n".join(L)


# ——————————————————————————— 主流程 ———————————————————————————

def main(args: argparse.Namespace) -> GateResult:
    result = GateResult(target=args.target)
    hedges = _load_hedges(args.hedge_patterns)
    pdfs = [Path(p) for p in args.pdf]
    labels = list(args.label or [])
    if labels and len(labels) != len(pdfs):
        raise ValueError(f"--label 给了 {len(labels)} 个，--pdf 有 {len(pdfs)} 篇：要么不给，要么一一对应")
    for p in pdfs:
        if not p.is_file():
            raise FileNotFoundError(f"范例 PDF 不存在：{p}")

    from pdf_kit import run_pdfinfo

    papers: list[dict[str, Any]] = []
    sources: list[str] = []
    for i, pdf in enumerate(pdfs):
        digest = sha256_file(pdf)
        doc = read_pdf(pdf, year=args.year)
        meas = measure_document(doc, hedges)
        row: dict[str, Any] = {"sha256": digest}
        if labels:
            row["label"] = labels[i]
        row["pages"] = run_pdfinfo(pdf).pages
        row["year_source"] = "--year" if args.year is not None else (
            "pdf_creation_date" if doc.year is not None else "max_reference_year")
        row.update(meas.numbers)
        papers.append(row)
        sources.append(digest)
        for note in doc.notes:
            result.add(Finding(
                file=f"sha256:{digest[:12]}", line=0, rule="exemplar_extraction_incomplete", severity="warn",
                message=f"范例 {chr(65 + i)}：{note}（该项统计按 0 / 缺计，合成时照算——请人工核一眼 PDF）",
            ))

    agg = aggregate(papers)
    thresholds, basis = derive_thresholds(agg, len(papers))
    profile_path = Path(args.profile_out) if args.profile_out else (
        paths.journals_dir() / args.journal / args.article_type / PROFILE_NAME)
    doc_path = Path(args.doc_out) if args.doc_out else paths.HARNESS_ROOT / DOC_REL
    profile: dict[str, Any] = {
        "kind": "exemplar_profile",
        "version": 1,
        "journal": args.journal,
        "article_type": args.article_type,
        "built_on": datetime.date.today().isoformat(),
        "builder": "lib/scripts/build_exemplar_profile.py",
        "n_papers": len(papers),
        "sources": sources,
        "method": {
            "hedge_patterns": list(hedges.patterns),
            "disclaimer_extra_patterns": list(T.DISCLAIMER_EXTRA_PATTERNS),
            "comparison_terms": list(T.COMPARISON_TERMS),
            "spelling_families": list(T.SPELLING_FAMILIES),
            "recent_rule": f"paper_year - ref_year <= {RECENT_WINDOW_YEARS}（在印的未来年份也算）",
            "text_policy": "只存统计量：不存范例原文、题名、文件名；sources 只是 sha256",
        },
        "papers": papers,
        "aggregate": agg,
        "thresholds": thresholds,
        "threshold_basis": basis,
    }
    store.atomic_write_json(profile_path, profile)
    store.atomic_write_text(doc_path, render_doc({**profile, "profile_path": _rel(profile_path)}))
    print(f"build_exemplar_profile: {len(papers)} 篇 → {_rel(profile_path)}、{_rel(doc_path)}", file=sys.stderr)
    return result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="投稿范例 PDF → 写作画像（只存统计量；assets/journals/<J>/<type>/exemplar_profile.json + 人读版）",
        prog="build_exemplar_profile.py",
        add_arguments=_add_arguments,
    )
