#!/usr/bin/env python3
"""docx 版式邻接闸：图表粘连 + 承诺书/声明函框线。

- 粘连：表格之后紧跟图片/图注/表注/另一表格（中间无正文段或间隔空段）；
  图片或图注之后紧跟表注/表格（图与表之间须有一句正文引出/承接）；图片紧跟表格同理。
- 框线：标题以 承诺书/承诺函/声明函/声明书/保密承诺 结尾的段，其后第一个非空元素须是 1 行 1 列表格。
用法：check_layout_adjacency.py <docx>…；退出码 0 通过、1 有问题。
"""
from __future__ import annotations
import re, sys, zipfile

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
BOX_HEAD_RE = re.compile(r"(承诺书|承诺函|声明函|声明书|保密承诺)\s*$")
FIGCAP_RE = re.compile(r"^图\s*[\d一二三四五六七八九十]+[-—.．]\d+")
TBLCAP_RE = re.compile(r"^表\s*[\d一二三四五六七八九十]+[-—.．]\d+")


def _ptext(p) -> str:
    return "".join(t.text or "" for t in p.iter(W + "t"))


def classify(body) -> list[tuple[str, str, object]]:
    seq = []
    for el in body:
        tag = el.tag.replace(W, "")
        if tag == "tbl":
            rows = el.findall(W + "tr")
            cols = len(rows[0].findall(W + "tc")) if rows else 0
            seq.append(("TBL", f"{len(rows)}x{cols}", el))
        elif tag == "p":
            txt = _ptext(el).strip()
            ppr = el.find(W + "pPr")
            sty = ppr.find(W + "pStyle") if ppr is not None else None
            sty = sty.get(W + "val") if sty is not None else ""
            heading = (ppr is not None and ppr.find(W + "outlineLvl") is not None) or \
                bool(re.match(r"(?i)^(heading|\d$)", sty or ""))
            if el.find(".//" + W + "drawing") is not None:
                seq.append(("IMG", "", el))
            elif not txt:
                seq.append(("GAP", "", el))
            elif FIGCAP_RE.match(txt) and len(txt) <= 60:
                seq.append(("FIGCAP", txt, el))
            elif TBLCAP_RE.match(txt) and len(txt) <= 60:
                seq.append(("TBLCAP", txt, el))
            elif (heading or len(txt) <= 30) and BOX_HEAD_RE.search(txt):
                seq.append(("BOXHEAD", txt, el))
            elif heading:
                seq.append(("HEAD", txt, el))
            else:
                seq.append(("BODY", txt, el))
    return seq


def check_seq(seq) -> tuple[list[str], list[str]]:
    stuck, unboxed = [], []
    for k in range(len(seq) - 1):
        a, b = seq[k], seq[k + 1]
        if a[0] == "TBL" and b[0] in ("IMG", "FIGCAP", "TBLCAP", "TBL"):
            stuck.append(f"表格后紧跟{b[0]}：{(b[1] or '')[:30]}")
        if a[0] in ("IMG", "FIGCAP"):
            # 跳过图与其图注之间
            if a[0] == "IMG" and b[0] == "FIGCAP":
                continue
            if b[0] in ("TBLCAP", "TBL"):
                stuck.append(f"图后紧跟表（缺正文承接）：{(a[1] or '图片')[:30]} → {(b[1] or '表格')[:30]}")
    for k, (kind, txt, _) in enumerate(seq):
        if kind != "BOXHEAD":
            continue
        nxt = next((x for x in seq[k + 1:] if x[0] != "GAP"), None)
        if not nxt or nxt[0] != "TBL" or nxt[1] != "1x1":
            unboxed.append(txt[:30])
    return stuck, unboxed


def check_docx(path: str) -> tuple[list[str], list[str]]:
    import xml.etree.ElementTree as ET
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    return check_seq(classify(root.find(W + "body")))


def main() -> int:
    bad = 0
    for f in sys.argv[1:]:
        stuck, unboxed = check_docx(f)
        for s in stuck:
            print(f"❌ 【图表粘连】{f}: {s}")
        for u in unboxed:
            print(f"❌ 【承诺书未加框】{f}: {u}")
        bad += len(stuck) + len(unboxed)
    print("✓ 版式邻接通过" if not bad else f"共 {bad} 处")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
