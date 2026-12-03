#!/usr/bin/env python3
"""从历史成品标书 docx 抽"图表密度基准"，按路由(软件类/服务类/半软半科)聚合，写 assets/图表密度基准.json。

为什么(③ 图文并茂支柱·用户提议)：check_effective_thickness 的视觉密度下限历史是【写死单数】
(包5=2.35/包3=1.87)。本脚本把它变成【数据驱动】——扫真实成品，按路由算 视觉密度(图+表/千字)、
图每子功能、表每子功能 的中位数作基准，让密度闸能对标成品回归、且随成品库扩充自动更新。

口径：
· 成品 = 各项目 输出/ 里最像终版的 docx(名含 终版/完整/final 优先，否则取最大非临时件)。
· 子功能数 = Heading 3~5 标题数(近似功能子项/worked 子单元)。
· 图 = document.xml 的 a:blip(内嵌图)数；表 = w:tbl 数；字数 = 中文字符数。
· 路由 = 各项目 config/项目配置.json 经 project_route.solution_route 判定。

用法：
  python3 lib/scripts/build_figure_baseline.py                 # 扫 projects/*/输出/ 成品，写基准
  python3 lib/scripts/build_figure_baseline.py --print-only    # 只打印
  python3 lib/scripts/build_figure_baseline.py --docs a.docx b.docx --route 服务研究类
"""
from __future__ import annotations
import argparse
import json
import re
import statistics
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from project_route import solution_route, load_project_config  # noqa: E402

HARNESS_ROOT = Path(__file__).resolve().parents[2]
BASELINE = HARNESS_ROOT / "assets" / "图表密度基准.json"
CJK = re.compile(r"[一-鿿]")
_TMP = ("~$", "_rendered", "rendered")
_FINAL_HINT = ("终版", "完整", "final", "定稿", "最终")


def _pick_final(docs: list[Path]) -> Path | None:
    real = [d for d in docs if not any(t in d.name for t in _TMP)]
    if not real:
        return None
    hinted = [d for d in real if any(h in d.name.lower() for h in _FINAL_HINT)]
    pool = hinted or real
    return max(pool, key=lambda p: p.stat().st_size)


def _metrics(docx: Path) -> dict | None:
    """抽单个 docx 的 (图,表,子功能数,字数)。用 zipfile 数 a:blip/w:tbl，python-docx 取标题/文字。"""
    try:
        with zipfile.ZipFile(docx) as z:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
    except Exception:
        return None
    imgs = xml.count("<a:blip")
    tbls = xml.count("<w:tbl>")
    try:
        from docx import Document
        d = Document(str(docx))
        subs = 0
        for p in d.paragraphs:
            sty = (p.style.name if p.style else "") or ""
            m = re.search(r"Heading\s*(\d)|标题\s*(\d)", sty)
            if m and p.text.strip() and int(m.group(1) or m.group(2)) >= 3:
                subs += 1
        cjk = sum(len(CJK.findall(p.text)) for p in d.paragraphs)
    except Exception:
        text = re.sub(r"<[^>]+>", "", xml)
        cjk = len(CJK.findall(text))
        subs = 0
    if cjk < 500:
        return None   # 太短/非正文成品，跳过
    return {"docx": docx.name, "图": imgs, "表": tbls, "子功能": subs, "字数": cjk}


def _agg(samples: list[dict]) -> dict:
    def med(vals):
        vals = [v for v in vals if v is not None]
        return round(statistics.median(vals), 3) if vals else None
    dens = [(s["图"] + s["表"]) / (s["字数"] / 1000) for s in samples if s["字数"]]
    fig_ps = [s["图"] / s["子功能"] for s in samples if s["子功能"]]
    tbl_ps = [s["表"] / s["子功能"] for s in samples if s["子功能"]]
    return {
        "样本数": len(samples),
        "视觉密度_每千字_中位": med(dens),
        "图每子功能_中位": med(fig_ps),
        "表每子功能_中位": med(tbl_ps),
        "中文字数_中位": med([s["字数"] for s in samples]),   # 成品总量基准（对成品达成比用）
        "图数_中位": med([s["图"] for s in samples]),
        "样本": [s["docx"] for s in samples],
    }


def build(project_docs: list[tuple[str, Path]]) -> dict:
    """project_docs: [(route, 成品docx)]。按路由聚合。"""
    by_route: dict[str, list[dict]] = {}
    for route, docx in project_docs:
        m = _metrics(docx)
        if m:
            by_route.setdefault(route, []).append(m)
    return {route: _agg(samples) for route, samples in by_route.items() if samples}


def discover() -> list[tuple[str, Path]]:
    out = []
    projects = HARNESS_ROOT / "projects"
    if not projects.exists():
        return out
    for proj in sorted(projects.iterdir()):
        odir = proj / "输出"
        if not odir.is_dir():
            continue
        final = _pick_final(list(odir.glob("*.docx")))
        if not final:
            continue
        route = solution_route(load_project_config(proj))
        out.append((route, final))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="成品图表密度基准提取（③ 回归用）")
    ap.add_argument("--docs", nargs="*", help="显式指定成品 docx（配 --route）")
    ap.add_argument("--route", help="--docs 模式下这些成品的路由")
    ap.add_argument("--print-only", action="store_true")
    a = ap.parse_args()

    if a.docs:
        pairs = [(a.route or "未分类", Path(d)) for d in a.docs]
    else:
        pairs = discover()
    if not pairs:
        print("⚠ 未发现成品 docx（projects/*/输出/）", file=sys.stderr)
        return 1
    baseline = build(pairs)
    payload = {"说明": "从历史成品 docx 抽的图表密度基准（视觉密度=图+表/千字），供 check_effective_thickness 对标回归",
               "路由基准": baseline}
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    print(f"✅ 扫成品 {len(pairs)} 份 → 路由 {list(baseline)}")
    for route, b in baseline.items():
        print(f"  {route}: 样本{b['样本数']} 视觉密度{b['视觉密度_每千字_中位']}/千字 图每子功能{b['图每子功能_中位']} 表每子功能{b['表每子功能_中位']}")
    if a.print_only:
        print(text)
    else:
        BASELINE.write_text(text, encoding="utf-8")
        print(f"📄 已写 {BASELINE.relative_to(HARNESS_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
