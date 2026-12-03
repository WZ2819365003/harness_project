#!/usr/bin/env python3
"""篇幅度量（框架通用）：全框架统一的「汉字」口径，以及可选的页数实测。

**口径**：汉字 = 正文与表格中的 CJK 字符数，不计 `[IMAGE:…]` 提示词、不计 LaTeX 源码。
此前终审按「源码字符」计正文，行内公式 `$\\varphi_j$` 的源码也算进去；范例的基准却是在
无 LaTeX 的摊平文本上量的。两套口径一混，框架自己强制的行内公式写法反而被记成「正文偏多」。

**范例同口径**（`专利交迪书实例/`：段落 10097 + 表格 2079）= 12176 字，Word 28 页。
harness 渲染的 docx 实测 LibreOffice/Word 页数比 1.19~1.24（5 个旧项目），取 1.2；
范例本身的 1.5 不能用——它是真实文档，版式与 harness 渲染不同。

用法：
  python3 lib/scripts/measure_scale.py                     # 当前项目草稿
  python3 lib/scripts/measure_scale.py --pages             # 另渲染 docx、转 PDF 数页
  python3 lib/scripts/measure_scale.py --pages --placeholder-images
        # 每个 [IMAGE:] 先换成 3:2 灰色占位图再渲染——未生图的稿子也能量到含图页数
仅度量、不改任何项目文件（占位图与临时 docx 都在系统临时目录）。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import outline as outline_mod  # noqa: E402

EXEMPLAR_HANZI = 12176
EXEMPLAR_CHAPTER_HANZI = {1: 24, 2: 133, 3: 935, 4: 684, 5: 7824, 6: 1844, 7: 683}
EXEMPLAR_WORD_PAGES = 28
LO_PER_WORD_PAGE = 1.2

DOC_HANZI_TARGET = 13000
DOC_HANZI_MAX = 14000
# 告警线取 32 份 8 月认可稿（Word 27~34 页）的 p90：常年报警的告警等于没有告警。
# 9 月后的厚稿最小的小点也有 1221 字，这条线足以把膨胀拦在写作阶段。
CH5_UNIT_MAX = 1050
CH6_UNIT_MAX = 1150
CHAPTER_MAX = {3: 1800, 4: 850, 7: 1400}
FORMULA_PER_SUBPOINT_MAX = 6
# 写作预算（任务书下发，比告警线紧）：合计约 13000 汉字
BUDGET = {"ch5_subpoint": 600, "ch6_section": 800, "ch6_intro": 600, 3: 1000, 4: 800, 7: 800}
TABLE_MAX = 18
CH6_TABLE_MAX = 8

_CJK = re.compile(r"[\u4e00-\u9fff]")
_IMAGE_MARK = re.compile(r"\[(?:IMAGE|IMAGE_ASSET|FIGURE|FORMULA)\s*[:：].*\]\s*$")
_IMAGE_LINE = re.compile(r"^\[IMAGE\s*[:：]\s*(.*)\]\s*$")


def hanzi(text: str) -> int:
    n = 0
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(">") or _IMAGE_MARK.match(s):
            continue
        n += len(_CJK.findall(s))
    return n


def split_units(text: str) -> list[dict]:
    """按 `## N.` 章、`### N.M` 节、`#### （n）` 小点切块，各块只含自身正文（不含下级标题行）。"""
    units: list[dict] = []
    ch = sec = None
    cur = {"章": 0, "节": None, "小点": None, "标题": "", "行": []}
    for line in text.splitlines():
        s = line.strip()
        m_ch, m_sec, m_sp = (outline_mod.CHAPTER_RE.match(s), outline_mod.SECTION_RE.match(s),
                             outline_mod.SUBPOINT_RE.match(s))
        if m_ch or m_sec or m_sp:
            units.append(cur)
            if m_ch:
                ch, sec = int(m_ch.group(1)), None
                cur = {"章": ch, "节": None, "小点": None, "标题": s, "行": []}
            elif m_sec:
                sec = f"{m_sec.group(1)}.{m_sec.group(2)}"
                cur = {"章": ch or int(m_sec.group(1)), "节": sec, "小点": None, "标题": s, "行": []}
            else:
                cur = {"章": ch or 0, "节": sec, "小点": m_sp.group(1), "标题": s, "行": []}
            continue
        cur["行"].append(line)
    units.append(cur)
    for u in units:
        body = "\n".join(u.pop("行"))
        u["汉字"] = hanzi(body)
        u["公式"] = sum(1 for ln in body.splitlines() if outline_mod.FORMULA_RE.match(ln.strip()))
        u["表"] = sum(1 for ln in body.splitlines() if outline_mod.TABLE_RE.match(ln.strip()))
    return [u for u in units if u["标题"] or u["汉字"]]


def measure(text: str) -> dict:
    units = split_units(text)
    chapters: dict[int, int] = {}
    for u in units:
        chapters[u["章"]] = chapters.get(u["章"], 0) + u["汉字"]
    o = outline_mod.parse(text)
    ch6_tables = sum(u["表"] for u in units if u["章"] == 6)
    return {
        "汉字": hanzi(text), "章": chapters, "块": units,
        "公式": len(o["公式"]), "表": len(o["表"]), "图": len(o["图"]), "第6章表": ch6_tables,
    }


_NUM = re.compile(r"(?<![\w.])\d+\.\d+|(?<![\w.])\d{3,}(?![\w.])")


def table_restatements(text: str) -> list[tuple[int, str]]:
    """正文句子里过半数值（且 ≥2 个）与同一节表格重复 → 这句在复述表格。

    本稿实测第 6 章 275 个数值中 184 个与表格重复，复述句约 2600 字：数值进表即可，
    正文只写表无法表达的判断、因果与对比结论。按 `###` 节界定「同一节」。"""
    lines = text.splitlines()
    sections: list[tuple[int, int, int | None]] = []
    start, ch = 0, None
    for i, ln in enumerate(lines):
        if ln.startswith(("## ", "### ")) and i > start:
            sections.append((start, i, ch))
            start = i
        m = outline_mod.CHAPTER_RE.match(ln.strip())
        if m:
            ch = int(m.group(1))
    sections.append((start, len(lines), ch))
    out: list[tuple[int, str]] = []
    for a, b, c in sections:
        # 只查第 6 章：第 5 章的「式中…取值 a~b」与参数表同源，是定义不是复述
        if c != 6:
            continue
        tab = set()
        for ln in lines[a:b]:
            if ln.strip().startswith("|"):
                tab |= set(_NUM.findall(ln))
        if not tab:
            continue
        for i in range(a, b):
            s = lines[i].strip()
            if not s or s.startswith(("#", "|", "[", ">")):
                continue
            for sent in re.split(r"(?<=[。；])", re.sub(r"\$[^$]*\$", " ", s)):
                nums = _NUM.findall(sent)
                if len(nums) >= 2 and sum(n in tab for n in nums) * 2 >= len(nums) + 1:
                    out.append((i + 1, sent.strip()))
    return out


def ceiling_findings(text: str) -> list[dict]:
    """篇幅上限判据。返回 [{code, msg, blocking}]；blocking 只在终审层面有意义。

    分级的理由：范例自己就有小点超过 750 字（最长约 1260 字）、第 6 章整章 1844 字。
    小点/章级上限若设阻断，会把范例本身判不合格，也会逼子代理先砍「区别」与符号定义；
    所以只有全文汉字与全文表数两项在终审阻断，其余只告警、给出压缩方向。
    """
    m = measure(text)
    out: list[dict] = []
    if m["汉字"] > DOC_HANZI_MAX:
        out.append({"code": "doc_overlong", "blocking": True,
                    "msg": f"全文 {m['汉字']} 汉字 > 上限 {DOC_HANZI_MAX}（目标 ≤{DOC_HANZI_TARGET}；"
                           f"范例 {EXEMPLAR_HANZI}）——先删正文复述表格的句子、重复的背景与展开解释"})
    elif m["汉字"] > DOC_HANZI_TARGET:
        out.append({"code": "doc_overlong", "blocking": False,
                    "msg": f"全文 {m['汉字']} 汉字 > 目标 {DOC_HANZI_TARGET}（上限 {DOC_HANZI_MAX}）"})
    if m["表"] > TABLE_MAX:
        out.append({"code": "table_overbudget", "blocking": True,
                    "msg": f"全文表 {m['表']} 张 > 上限 {TABLE_MAX}（范例 16）——合并同类字段表、删中间过程表"})
    if m["第6章表"] > CH6_TABLE_MAX:
        out.append({"code": "table_overbudget", "blocking": False,
                    "msg": f"第 6 章表 {m['第6章表']} 张 > {CH6_TABLE_MAX}"})
    for ch, n in sorted(m["章"].items()):
        if ch in CHAPTER_MAX and n > CHAPTER_MAX[ch]:
            out.append({"code": "unit_overlong", "blocking": False,
                        "msg": f"第 {ch} 章 {n} 汉字 > {CHAPTER_MAX[ch]}（预算 {BUDGET[ch]}，"
                               f"范例 {EXEMPLAR_CHAPTER_HANZI[ch]}）"})
    for u in m["块"]:
        if u["章"] == 5 and u["小点"] and u["汉字"] > CH5_UNIT_MAX:
            out.append({"code": "unit_overlong", "blocking": False,
                        "msg": f"{u['标题'][:40]}：{u['汉字']} 汉字 > {CH5_UNIT_MAX}"
                               f"（预算 {BUDGET['ch5_subpoint']}）"})
        if u["章"] == 5 and u["小点"] and u["公式"] > FORMULA_PER_SUBPOINT_MAX:
            out.append({"code": "formula_overbudget", "blocking": False,
                        "msg": f"{u['标题'][:40]}：行间公式 {u['公式']} 个 > {FORMULA_PER_SUBPOINT_MAX}"
                               "——纯定义式并入正文"})
        if u["章"] == 6 and u["节"] and not u["小点"] and u["汉字"] > CH6_UNIT_MAX:
            out.append({"code": "unit_overlong", "blocking": False,
                        "msg": f"{u['标题'][:40]}：{u['汉字']} 汉字 > {CH6_UNIT_MAX}"
                               f"（预算 {BUDGET['ch6_section']}）"})
    return out


def _placeholder_png(path: Path) -> None:
    from PIL import Image
    Image.new("RGB", (1536, 1024), (200, 200, 200)).save(path)


def count_pages(project: Path, placeholder_images: bool) -> dict:
    """在临时目录复制一份项目（只含渲染所需），渲染 docx 并转 PDF 数页。"""
    root = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory() as td:
        t = Path(td) / "proj"
        (t / "config").mkdir(parents=True)
        (t / "草稿").mkdir()
        (t / "输出").mkdir()
        shutil.copy(project / "config" / "项目配置.json", t / "config" / "项目配置.json")
        if (project / "素材库").is_dir():
            shutil.copytree(project / "素材库", t / "素材库")
        png = Path(td) / "placeholder.png"
        if placeholder_images:
            _placeholder_png(png)
        for f in sorted((project / "草稿").glob("[0-9][0-9]_*.md")):
            if f.name.startswith("00_"):
                continue
            lines = f.read_text(encoding="utf-8").splitlines()
            if placeholder_images:
                for i, ln in enumerate(lines):
                    m = _IMAGE_LINE.match(ln.strip())
                    if m:
                        name = m.group(1).rsplit("|", 1)[-1].strip()
                        lines[i] = f"[IMAGE_ASSET: {png} | {name}]"
            (t / "草稿" / f.name).write_text("\n".join(lines) + "\n", encoding="utf-8")
        docx = t / "输出" / "scale.docx"
        env = {**__import__("os").environ, "PATENT_PROJECT": str(t)}
        r = subprocess.run(["node", str(root / "lib/scripts/generate_docx.js"), "--out", str(docx)],
                           capture_output=True, text=True, env=env, cwd=str(root))
        if r.returncode != 0 or not docx.exists():
            return {"错误": (r.stdout + r.stderr)[-400:]}
        r = subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(t), str(docx)],
                           capture_output=True, text=True)
        pdf = t / "scale.pdf"
        if not pdf.exists():
            return {"错误": "soffice 转 PDF 失败：" + (r.stdout + r.stderr)[-300:]}
        lo = len(re.findall(rb"/Type\s*/Page(?!s)", pdf.read_bytes()))
        return {"LO页": lo, "Word页估计": round(lo / LO_PER_WORD_PAGE, 1), "含占位图": placeholder_images}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="篇幅度量")
    ap.add_argument("draft", nargs="*")
    ap.add_argument("--pages", action="store_true")
    ap.add_argument("--placeholder-images", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    import load_config
    project = load_config.DATA_ROOT
    paths = [Path(x) for x in a.draft] or sorted(
        p for p in (project / "草稿").glob("[0-9][0-9]_*.md") if not p.name.startswith("00_"))
    text = "\n".join(p.read_text(encoding="utf-8") for p in paths)
    m = measure(text)
    finds = ceiling_findings(text)
    pages = count_pages(project, a.placeholder_images) if a.pages else None

    if a.json:
        print(json.dumps({"度量": {k: v for k, v in m.items() if k != "块"}, "判据": finds, "页数": pages},
                         ensure_ascii=False, indent=2))
        return 1 if any(f["blocking"] for f in finds) else 0

    print(f"篇幅度量：全文 {m['汉字']} 汉字（目标 ≤{DOC_HANZI_TARGET}，上限 {DOC_HANZI_MAX}；"
          f"范例 {EXEMPLAR_HANZI}，即本稿 {m['汉字'] / EXEMPLAR_HANZI:.2f} 倍）")
    print("  各章：" + "｜".join(f"{c}章 {n}" for c, n in sorted(m["章"].items()) if c))
    print(f"  行间公式 {m['公式']}｜表 {m['表']}（第 6 章 {m['第6章表']}）｜图 {m['图']}")
    for u in m["块"]:
        if (u["章"] == 5 and u["小点"]) or (u["章"] == 6 and u["节"] and not u["小点"]):
            print(f"    {u['汉字']:5d} 字  {u['公式']:2d} 式  {u['表']} 表  {u['标题'][:46]}")
    if pages:
        if "错误" in pages:
            print(f"  页数：❌ {pages['错误']}")
        else:
            print(f"  页数：LO {pages['LO页']} 页 ≈ Word {pages['Word页估计']} 页"
                  f"{'（含占位图）' if pages['含占位图'] else '（不含图）'}")
    for f in finds:
        if f["blocking"]:
            print(f"  - [{f['code']}] {f['msg']}")
        else:
            print(f"  ⚠️  [{f['code']}] {f['msg']}")
    blocked = any(f["blocking"] for f in finds)
    print("❌ 篇幅上限闸未通过" if blocked else "✅ 篇幅上限闸通过（⚠️ 项只告警）" if finds
          else "✅ 篇幅上限闸通过")
    return 1 if blocked else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
