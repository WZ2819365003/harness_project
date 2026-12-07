#!/usr/bin/env python3
"""从 inputs/标书模板 的 docx 里**实测**全部生效格式要点，写入 config/格式配置.json。

与 parse_template.py 的分工：
  - parse_template.py 只抠**章节骨架**（节编号/标题/哪节要写正文），不读格式。
  - 本脚本抠**格式**：正文字体字号行距缩进对齐、各级标题、页面尺寸、页边距(含页眉页脚边距)、
    文档网格、表格边框/表头底纹、以及页眉/页脚的真实内容——按"实际生效值"取，而非样式表里的死定义。

设计原则（应对真实模板常是"百衲衣"docx，styles.xml 里堆着上百个复制粘贴残留的死样式）：
  1. **取实际生效值**：正文格式按 document.xml 里真正用到的 run/段落取众数，不取 Normal 样式的名义值。
  2. **高置信维度直接采信**：页面尺寸、页边距、文档网格、页眉页脚——模板里唯一且明确，原样复刻。
  3. **违禁字体兜底**：模板默认字体若命中违禁表(Calibri/等线/Arial/Cambria)，回退到预设安全值并告警。
  4. **退化维度回退预设**：某维度模板里缺失或明显退化(如各级标题字号全相同)，回退预设并在报告里标注。
  5. **全程透明**：打印"实测值 → 采用值(来源)"对照表，让"一个要点都没漏"可被肉眼核验。

用法:
  python3 lib/scripts/extract_template_format.py                      # 自动找 inputs/标书模板/*.docx
  python3 lib/scripts/extract_template_format.py --template path.docx # 指定模板
  python3 lib/scripts/extract_template_format.py --grid 国网          # 指定预设(兜底用)
  python3 lib/scripts/extract_template_format.py --dry-run            # 只打印实测报告，不写文件
"""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

import sys as _s; _s.path.insert(0, str(Path(__file__).resolve().parent)); from _paths import DATA_ROOT as ROOT, HARNESS_ROOT  # 活动项目根；框架资源用 HARNESS_ROOT
CONFIG_DIR = ROOT / "config"
PRESETS_DIR = HARNESS_ROOT / "assets" / "presets"

# 这些样式/前缀属于目录、页眉页脚、批注、Excel 粘贴残留等——计算"正文众数"时排除
NON_BODY_STYLE_RE = re.compile(r"^(TOC|toc|xl\d|aff|font\d|MY|header|footer|a6|a7|a8|a9)", re.I)
HEADING_STYLE_HINT = ("heading", "标题", "Heading")


# ─── docx 低层读取 ──────────────────────────────────────────────────────────────

def _read(z: zipfile.ZipFile, name: str) -> str:
    try:
        return z.read(name).decode("utf-8", "ignore")
    except KeyError:
        return ""


def _attr(xml: str, tag: str, attr: str):
    m = re.search(rf'<w:{tag}[^>]*\bw:{attr}="([^"]*)"', xml)
    return m.group(1) if m else None


# ─── 样式表解析（带 basedOn 继承链） ─────────────────────────────────────────────

def parse_styles(styles_xml: str) -> dict:
    """styleId -> {name, eastAsia, ascii, sz, jc, line, lineRule, firstLineChars,
                   firstLine, basedOn, outlineLvl, type}"""
    styles = {}
    for m in re.finditer(r'<w:style\b([^>]*)>(.*?)</w:style>', styles_xml, re.S):
        head, body = m.group(1), m.group(2)
        sid = re.search(r'w:styleId="([^"]*)"', head)
        if not sid:
            continue
        sid = sid.group(1)
        name = re.search(r'<w:name w:val="([^"]*)"', body)
        styles[sid] = {
            "type": (re.search(r'w:type="([^"]*)"', head) or [None, None])[1] if re.search(r'w:type="([^"]*)"', head) else None,
            "name": name.group(1) if name else sid,
            "basedOn": (re.search(r'<w:basedOn w:val="([^"]*)"', body) or [None, None])[1] if re.search(r'<w:basedOn w:val="([^"]*)"', body) else None,
            "eastAsia": _attr(body, "rFonts", "eastAsia"),
            "ascii": _attr(body, "rFonts", "ascii"),
            "sz": (re.search(r'<w:sz w:val="([^"]*)"', body) or [None, None])[1] if re.search(r'<w:sz w:val="([^"]*)"', body) else None,
            "jc": (re.search(r'<w:jc w:val="([^"]*)"', body) or [None, None])[1] if re.search(r'<w:jc w:val="([^"]*)"', body) else None,
            "line": _attr(body, "spacing", "line"),
            "lineRule": _attr(body, "spacing", "lineRule"),
            "firstLineChars": _attr(body, "ind", "firstLineChars"),
            "firstLine": _attr(body, "ind", "firstLine"),
            "outlineLvl": (re.search(r'<w:outlineLvl w:val="([^"]*)"', body) or [None, None])[1] if re.search(r'<w:outlineLvl w:val="([^"]*)"', body) else None,
        }
    return styles


def resolve(styles: dict, sid: str | None, field: str, defaults: dict, _seen=None):
    """沿 basedOn 链解析某样式的某字段，最后回落 docDefaults。"""
    _seen = _seen or set()
    cur = sid
    while cur and cur in styles and cur not in _seen:
        _seen.add(cur)
        v = styles[cur].get(field)
        if v:
            return v
        cur = styles[cur].get("basedOn")
    return defaults.get(field)


# ─── 正文有效格式：取 document.xml 里真正用到的众数 ──────────────────────────────

_BOLD_ON = re.compile(r'<w:b/>|<w:b w:val="(?:1|true|on)"')


def extract_body_format(doc_list: list) -> dict:
    """doc_list: [(doc_xml, styles, docdefaults), ...]。跨一份或多份 docx 聚合正文众数。
    排除：表内段、目录/页眉页脚/标题样式段、含 outlineLvl 段、**加粗段（标题多加粗，正文不加粗）**、短段(<8字)。
    字体优先用 run 级 eastAsia，缺失则回落 docDefaults（中文正文常不在 run 上重设字体）。"""
    sz_c, line_c, rule_c, flc_c, jc_c, ea_c = (Counter() for _ in range(6))
    dd_ea_fallback = None

    for doc_xml, styles, docdefaults in doc_list:
        dd_ea_fallback = dd_ea_fallback or docdefaults.get("eastAsia")
        body_only = re.sub(r'<w:tbl\b.*?</w:tbl>', '', doc_xml, flags=re.S)  # 去表格区，表内文字不算正文
        for p in re.findall(r'<w:p\b.*?</w:p>', body_only, re.S):
            text = "".join(re.findall(r'<w:t[^>]*>(.*?)</w:t>', p, re.S)).strip()
            if len(text) < 8:                       # 太短的（标题/空段/页码）不计入正文众数
                continue
            if _BOLD_ON.search(p):                  # 加粗段 = 标题，跳过（关键：空壳模板里"长段"多是加粗标题）
                continue
            sid_m = re.search(r'<w:pStyle w:val="([^"]*)"', p)
            sid = sid_m.group(1) if sid_m else None
            if sid and (NON_BODY_STYLE_RE.match(sid)
                        or any(h in styles.get(sid, {}).get("name", "") for h in HEADING_STYLE_HINT)):
                continue
            if re.search(r'<w:outlineLvl', p):
                continue
            # 生效值：段落直接设定 > 段落样式链 > docDefaults
            jc = _attr(p, "jc", "val") or resolve(styles, sid, "jc", docdefaults)
            if jc == "center":                  # 居中段 = 标题/题注/封面，不是正文
                continue
            sz = _attr(p, "sz", "val") or resolve(styles, sid, "sz", docdefaults)
            line = _attr(p, "spacing", "line") or resolve(styles, sid, "line", docdefaults)
            rule = _attr(p, "spacing", "lineRule") or resolve(styles, sid, "lineRule", docdefaults)
            flc = _attr(p, "ind", "firstLineChars") or resolve(styles, sid, "firstLineChars", docdefaults)
            ea = _attr(p, "rFonts", "eastAsia") or resolve(styles, sid, "eastAsia", docdefaults)
            if sz: sz_c[sz] += 1
            if line: line_c[line] += 1
            if rule: rule_c[rule] += 1
            if flc: flc_c[flc] += 1
            if jc: jc_c[jc] += 1
            if ea: ea_c[ea] += 1

    def mode(c): return c.most_common(1)[0][0] if c else None
    return {
        "样本段数": sum(sz_c.values()),
        "eastAsia": mode(ea_c) or dd_ea_fallback,
        "sz": mode(sz_c),
        "line": mode(line_c),
        "lineRule": mode(rule_c),
        "firstLineChars": mode(flc_c),
        "jc": mode(jc_c),
        "_分布": {"sz": dict(sz_c.most_common(4)), "line": dict(line_c.most_common(3)),
                  "jc": dict(jc_c.most_common(3)), "eastAsia": dict(ea_c.most_common(3))},
    }


# ─── 各级标题：从 heading 样式定义取（退化则回退预设） ────────────────────────────

BODY_INDENT_CHARS_RANGE = (100, 400)   # 正文首行缩进合理区间（1~4 字）；标准为 200=2 字


def plausible_body_indent_chars(v) -> bool:
    try:
        v = int(v)
    except (TypeError, ValueError):
        return False
    return BODY_INDENT_CHARS_RANGE[0] <= v <= BODY_INDENT_CHARS_RANGE[1]


def extract_heading_format(styles: dict, docdefaults: dict) -> dict:
    out = {}
    for lvl, sid_names in {1: ("1", "10"), 2: ("2",), 3: ("3", "32"), 4: ("4",)}.items():
        found = None
        for sid, st in styles.items():
            nm = st.get("name", "")
            if re.fullmatch(rf'heading {lvl}', nm, re.I) or nm == f"标题 {lvl}":
                found = sid
                break
        if found:
            out[lvl] = {
                "sz": resolve(styles, found, "sz", docdefaults),
                "eastAsia": resolve(styles, found, "eastAsia", docdefaults),
                "jc": resolve(styles, found, "jc", docdefaults),
            }
    return out


# ─── 页面 / 页边距 / 文档网格 ────────────────────────────────────────────────────

def extract_page(doc_xml: str) -> dict:
    sect = re.search(r'<w:sectPr\b.*?</w:sectPr>', doc_xml, re.S)
    sect = sect.group(0) if sect else doc_xml
    pgsz = re.search(r'<w:pgSz\b([^>]*)>', sect)
    pgmar = re.search(r'<w:pgMar\b([^>]*)>', sect)
    grid = re.search(r'<w:docGrid\b([^>]*)>', sect)

    def num(s, k):
        m = re.search(rf'w:{k}="([^"]*)"', s) if s else None
        return int(m.group(1)) if m and m.group(1).lstrip("-").isdigit() else None

    page = {}
    if pgsz:
        page["页面尺寸"] = {"w": num(pgsz.group(1), "w"), "h": num(pgsz.group(1), "h")}
        if _attr_raw(pgsz.group(1), "orient"):
            page["页面尺寸"]["orient"] = _attr_raw(pgsz.group(1), "orient")
    if pgmar:
        g = pgmar.group(1)
        page["页边距"] = {k: num(g, k) for k in ("top", "right", "bottom", "left", "header", "footer", "gutter")
                        if num(g, k) is not None}
    if grid:
        g = grid.group(1)
        page["文档网格"] = {k: (_attr_raw(g, "type") if k == "type" else num(g, k))
                         for k in ("type", "linePitch", "charSpace") if (_attr_raw(g, k) or num(g, k)) is not None}
    return page


def _attr_raw(s: str, k: str):
    m = re.search(rf'w:{k}="([^"]*)"', s)
    return m.group(1) if m else None


# ─── 表格：边框 + 表头底纹 ───────────────────────────────────────────────────────

def extract_table(doc_xml: str) -> dict:
    out = {}
    tb = re.search(r'<w:tblBorders\b.*?</w:tblBorders>', doc_xml, re.S)
    if tb:
        first = re.search(r'<w:(?:top|insideH)[^>]*w:sz="([^"]*)"[^>]*w:color="([^"]*)"', tb.group(0))
        out["表格边框存在"] = True
        if first:
            out["表格边框线宽"] = int(first.group(1)) if first.group(1).isdigit() else first.group(1)
    fills = Counter(re.findall(r'<w:shd[^>]*w:fill="([0-9A-Fa-f]{6})"', doc_xml))
    fills = Counter({k: v for k, v in fills.items() if k.upper() != "FFFFFF" and k.upper() != "auto"})
    if fills:
        out["表头底色"] = fills.most_common(1)[0][0].upper()
    return out


# ─── 页眉 / 页脚：真实内容复刻 ───────────────────────────────────────────────────

def extract_header_footer(z: zipfile.ZipFile) -> dict:
    # 始终带 页眉/页脚 两个键：值为 None 表示『模板确实没有该部件』（区别于"未实测"），生成器据此忠实地不输出
    out = {"页眉": None, "页脚": None}
    for kind, fname in (("页眉", "word/header1.xml"), ("页脚", "word/footer1.xml")):
        xml = _read(z, fname)
        if not xml:
            continue
        lines = []
        has_page = False
        for p in re.findall(r'<w:p\b.*?</w:p>', xml, re.S):
            text = "".join(re.findall(r'<w:t[^>]*>(.*?)</w:t>', p, re.S))
            jc = _attr(p, "jc", "val") or "left"
            instr = " ".join(re.findall(r'<w:instrText[^>]*>(.*?)</w:instrText>', p, re.S))
            instr += " " + " ".join(re.findall(r'<w:fldSimple[^>]*w:instr="([^"]*)"', p))
            if re.search(r'\bPAGE\b', instr, re.I):
                has_page = True
            lines.append({"对齐": jc, "文本": text})
        out[kind] = {
            "段落": lines,
            "含页码域": has_page,
            "含图或表": bool(re.search(r'<w:(drawing|pict|object|tbl)\b', xml)),
            "是否空白": all(not ln["文本"].strip() for ln in lines) and not has_page
                       and not re.search(r'<w:(drawing|pict|object|tbl)\b', xml),
        }
    return out


# ─── 组装：实测值 → 采用值（违禁兜底 + 预设回退） ────────────────────────────────

BANNED = {"calibri", "等线", "arial", "cambria"}


def to_int(v, d=None):
    try:
        return int(v)
    except (TypeError, ValueError):
        return d


def build_format(body, headings, page, table, hf, preset_fmt, report, body_reliable=True):
    fmt = json.loads(json.dumps(preset_fmt))  # 深拷贝预设作为兜底底座
    p = lambda k: preset_fmt.get(k)

    # 样本不足（空壳骨架模板）：正文格式整体回退预设，不被零星样本带偏
    if not body_reliable:
        n = body.get("样本段数") or 0
        report.append(("正文格式", f"样本仅{n}段(空壳模板)", "回退预设", "正文样本不足→正文字体/字号/行距全回退预设"))
        body = {**body, "eastAsia": None, "sz": None, "line": None, "lineRule": None, "firstLineChars": None, "jc": None}

    # 正文字体（中文实测 + 西文安全值；违禁则回退）
    ea = body.get("eastAsia")
    if ea and ea.lower() in BANNED:
        report.append(("正文中文字体", ea, (p("正文字体") or {}).get("eastAsia", "宋体"), "实测命中违禁→回退预设"))
        ea = None
    body_font = dict(p("正文字体") or {"ascii": "Times New Roman", "hAnsi": "Times New Roman", "eastAsia": "宋体", "cs": "Times New Roman"})
    if ea:
        body_font["eastAsia"] = ea
        report.append(("正文中文字体", ea, ea, "实测采信"))
    else:
        report.append(("正文中文字体", body.get("eastAsia") or "(空)", body_font["eastAsia"], "回退预设"))
    fmt["正文字体"] = body_font

    # 正文字号 / 行距 / 行距规则 / 首行缩进 / 对齐
    _adopt(fmt, "正文字号", to_int(body.get("sz")), p("正文字号"), report, "实测正文众数")
    _adopt(fmt, "正文行距", to_int(body.get("line")), p("正文行距"), report, "实测正文众数")
    if body.get("lineRule"):
        fmt["正文行距规则"] = body["lineRule"]
        report.append(("正文行距规则", body["lineRule"], body["lineRule"], "实测采信"))
    flc = to_int(body.get("firstLineChars")) if body.get("firstLineChars") else None
    if flc is not None and not plausible_body_indent_chars(flc):
        # 框架正文样本稀少时，众数会被封面/落款行（如"投标人："缩进7字）带偏——不采信，回退标准2字
        fmt["正文首行缩进字符"] = 200
        fmt["正文首行缩进"] = round(200 / 100 * (fmt.get("正文字号") or 24) * 10)
        report.append(("正文首行缩进字符", body["firstLineChars"], 200, "实测越界(非正文缩进)·回退2字"))
    elif flc is not None:
        fmt["正文首行缩进字符"] = flc
        report.append(("正文首行缩进字符", body["firstLineChars"], body["firstLineChars"], "实测(字符)"))
    else:
        report.append(("正文首行缩进", "(模板正文未设)", p("正文首行缩进"), "回退预设(标准2字缩进)"))
    if body.get("jc"):
        fmt["正文对齐"] = body["jc"]
        report.append(("正文对齐", body["jc"], body["jc"], "实测采信"))

    # 各级标题（退化—全级同号—则回退预设字号体系；字体同理，退化时不采信继承来的默认字体）
    if headings:
        szs = {lvl: to_int(h.get("sz")) for lvl, h in headings.items() if h.get("sz")}
        degenerate = len(set(szs.values())) <= 1 and len(szs) >= 2
        if degenerate:
            report.append(("各级标题字号", f"全为{list(szs.values())[0] if szs else '?'}(退化)",
                           f"章{p('章标题字号')}/节{p('节标题字号')}/子{p('子节标题字号')}", "模板标题样式退化→回退预设层级"))
            report.append(("标题字体", f"{headings.get(1, {}).get('eastAsia') or '(继承默认)'}",
                           (p("标题字体") or {}).get("eastAsia", "黑体"), "标题样式退化(字体系继承默认)→回退预设"))
        else:
            m = {1: "章标题字号", 2: "节标题字号", 3: "子节标题字号"}
            for lvl, key in m.items():
                if lvl in szs:
                    _adopt(fmt, key, szs[lvl], p(key), report, f"实测heading{lvl}")
            # 仅当标题层级非退化、且 heading1 显式声明了非违禁字体时，才采信标题字体
            ea1 = headings.get(1, {}).get("eastAsia")
            if ea1 and ea1.lower() not in BANNED:
                hf_font = dict(p("标题字体") or {})
                hf_font.update({"ascii": ea1, "hAnsi": ea1, "eastAsia": ea1, "cs": ea1})
                fmt["标题字体"] = hf_font
                report.append(("标题字体", ea1, ea1, "实测heading1"))
            else:
                report.append(("标题字体", ea1 or "(继承默认)", (p("标题字体") or {}).get("eastAsia", "黑体"), "回退预设"))

    # 页面尺寸 / 页边距 / 文档网格（高置信，原样复刻）
    if page.get("页面尺寸"):
        fmt["页面尺寸"] = page["页面尺寸"]
        report.append(("页面尺寸", f'{page["页面尺寸"].get("w")}×{page["页面尺寸"].get("h")}',
                       "原样", "原样复刻"))
    if page.get("页边距"):
        fmt["页边距"] = page["页边距"]
        report.append(("页边距", json.dumps(page["页边距"], ensure_ascii=False), "原样", "原样复刻(含页眉/页脚边距)"))
    if page.get("文档网格"):
        fmt["文档网格"] = page["文档网格"]
        report.append(("文档网格", json.dumps(page["文档网格"], ensure_ascii=False), "原样", "原样复刻"))

    # 表格
    if table.get("表头底色"):
        _adopt(fmt, "表头底色", table["表头底色"], p("表头底色"), report, "实测底纹")
    else:
        report.append(("表头底色", "(模板未检出)", p("表头底色"), "回退预设"))

    return fmt


def _adopt(fmt, key, measured, preset_val, report, source_label):
    if measured is not None:
        fmt[key] = measured
        report.append((key, measured, measured, source_label))
    else:
        report.append((key, "(空)", preset_val, "回退预设"))


# ─── 入口 ────────────────────────────────────────────────────────────────────────

def read_docdefaults(styles_xml: str) -> dict:
    dd = re.search(r'<w:rPrDefault>.*?</w:rPrDefault>', styles_xml, re.S)
    dd = dd.group(0) if dd else ""
    ddp = re.search(r'<w:pPrDefault>.*?</w:pPrDefault>', styles_xml, re.S)
    ddp = ddp.group(0) if ddp else ""
    return {
        "eastAsia": _attr(dd, "rFonts", "eastAsia"),
        "ascii": _attr(dd, "rFonts", "ascii"),
        "sz": (re.search(r'<w:sz w:val="([^"]*)"', dd) or [None, None])[1] if re.search(r'<w:sz w:val="([^"]*)"', dd) else None,
        "line": _attr(ddp, "spacing", "line"),
        "lineRule": _attr(ddp, "spacing", "lineRule"),
        "firstLineChars": _attr(ddp, "ind", "firstLineChars"),
        "jc": (re.search(r'<w:jc w:val="([^"]*)"', ddp) or [None, None])[1] if re.search(r'<w:jc w:val="([^"]*)"', ddp) else None,
    }


def collect_docx(paths: list) -> dict:
    """对一份或多份 docx 聚合格式：正文众数跨文件累计；页面/网格投票多数；
    页眉页脚取首个『有内容』者(否则首个存在者)；表格样式取首个检出者；docDefaults/标题取首个非空者。"""
    doc_list = []
    pgsz_v, pgmar_v, grid_v = Counter(), Counter(), Counter()
    page_raw = {"页面尺寸": {}, "页边距": {}, "文档网格": {}}
    hf_pick, table_pick, dd_pick, headings_pick = {}, {}, {}, {}
    for dp in paths:
        with zipfile.ZipFile(dp) as z:
            doc_xml = _read(z, "word/document.xml")
            styles_xml = _read(z, "word/styles.xml")
            docdefaults = read_docdefaults(styles_xml)
            styles = parse_styles(styles_xml)
            doc_list.append((doc_xml, styles, docdefaults))
            pg = extract_page(doc_xml)
            for key, votes in (("页面尺寸", pgsz_v), ("页边距", pgmar_v), ("文档网格", grid_v)):
                if pg.get(key):
                    s = json.dumps(pg[key], ensure_ascii=False, sort_keys=True)
                    votes[s] += 1
                    page_raw[key].setdefault(s, pg[key])
            hf = extract_header_footer(z)
            has_content = lambda d: any(v and not v.get("是否空白", True) for v in d.values())
            if not hf_pick:
                hf_pick = hf
            elif has_content(hf) and not has_content(hf_pick):
                hf_pick = hf            # 用『有内容』的页眉页脚替换之前的空白/无
            tb = extract_table(doc_xml)
            if tb and not table_pick:
                table_pick = tb
            if not dd_pick.get("eastAsia") and docdefaults.get("eastAsia"):
                dd_pick = docdefaults
            h = extract_heading_format(styles, docdefaults)
            if h and not headings_pick:
                headings_pick = h
    page = {}
    for key, votes in (("页面尺寸", pgsz_v), ("页边距", pgmar_v), ("文档网格", grid_v)):
        if votes:
            page[key] = page_raw[key][votes.most_common(1)[0][0]]
    return {
        "body": extract_body_format(doc_list),
        "headings": headings_pick,
        "page": page,
        "table": table_pick,
        "hf": hf_pick,
        "docdefaults": dd_pick,
        "文件数": len(paths),
    }


def find_template(explicit: str | None, project_root: Path = ROOT):
    """返回 Path（单文件）或文件夹 Path（多章模板）。"""
    if explicit:
        p = Path(explicit)
        if not p.is_absolute():
            p = project_root / p
        return p if p.exists() else None
    folder = project_root / "inputs" / "标书模板"
    if not folder.exists():
        folder = project_root / "inputs"
    cands = sorted(folder.glob("*.docx")) + sorted(folder.glob("**/*.docx"))
    for key in ("技术框架", "标书模板", "技术标模板", "模板", "技术标"):
        for c in cands:
            if key in c.name:
                return c
    return cands[0] if cands else None


def gather_docx_paths(tpl: Path) -> list:
    """单文件→[该文件]；文件夹→其中所有 docx（按名排序）。"""
    if tpl.is_dir():
        return sorted(p for p in tpl.glob("*.docx") if not p.name.startswith("~$"))
    return [tpl]


def _canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def format_fingerprint(fmt_cfg: dict) -> str:
    """Return the stable SHA-256 fingerprint for the extracted format blocks."""
    return hashlib.sha256(_canonical_json(fmt_cfg).encode("utf-8")).hexdigest()


def template_fingerprints(template: Path) -> list[dict]:
    """Return deterministic fingerprints for a docx file or all docx files in a directory."""
    template = Path(template)
    paths = gather_docx_paths(template) if template.is_dir() else [template]
    result = []
    for path in sorted(paths, key=lambda p: str(p.resolve())):
        real = path.resolve()
        if not real.is_file() or real.stat().st_size == 0:
            continue
        result.append({"path": str(real), "sha256": hashlib.sha256(real.read_bytes()).hexdigest()})
    return result


def _print_report(tpl, docx_paths, docdefaults, body, hf, report):
    src_label = f"{tpl.name}" + (f"/ (聚合 {len(docx_paths)} 份章节)" if tpl.is_dir() else "")
    print(f"\n{'='*72}\n模板格式实测报告  ← {src_label}\n{'='*72}")
    print(f"docDefaults: 中文={docdefaults.get('eastAsia')} 西文={docdefaults.get('ascii')} 字号={docdefaults.get('sz')}")
    print(f"正文众数样本: {body.get('样本段数')} 段  分布={json.dumps(body.get('_分布'), ensure_ascii=False)}")
    print(f"\n{'要点':<14}{'实测值':<30}{'采用值':<14}来源/处置")
    print("-" * 72)
    for k, measured, adopted, src in report:
        print(f"{k:<14}{str(measured):<30}{str(adopted):<14}{src}")
    print(f"\n{'─'*72}\n页眉 / 页脚（原样复刻目标）:")
    for kind in ("页眉", "页脚"):
        info = hf.get(kind)
        if not info:
            print(f"  {kind}: 模板无 {kind} 文件")
            continue
        tag = "空白" if info["是否空白"] else ("含页码" if info["含页码域"] else "有内容")
        texts = " | ".join(f'[{ln["对齐"]}]{ln["文本"]!r}' for ln in info["段落"]) or "(无段落)"
        extra = " ⚠含图/表" if info["含图或表"] else ""
        print(f"  {kind}: {tag}{extra}  段落: {texts}")
    print("─" * 72)


def extract_to_config(project_root: Path, template: Path, grid=None, dry_run=False) -> dict:
    """Extract *template* into a project config and return the generated result.

    The reusable API never refreshes runtime configuration.  Callers may inspect the
    returned ``config``/``binding`` and decide when a runtime refresh is appropriate.
    """
    project_root = Path(project_root).resolve()
    tpl = Path(template)
    if not tpl.is_absolute():
        tpl = project_root / tpl
    tpl = tpl.resolve()
    if not tpl.exists():
        raise FileNotFoundError(f"未找到模板: {tpl}")
    docx_paths = gather_docx_paths(tpl)
    if not docx_paths:
        raise ValueError(f"{tpl} 下没有 docx 可解析")
    files = template_fingerprints(tpl)
    if not files:
        raise ValueError(f"{tpl} 下没有可解析的非空 docx 模板")

    config_dir = project_root / "config"
    fmt_cfg_path = config_dir / "格式配置.json"
    existing = json.loads(fmt_cfg_path.read_text(encoding="utf-8")) if fmt_cfg_path.exists() else {}
    selected_grid = grid or existing.get("电网") or "南网"
    preset = json.loads((HARNESS_ROOT / "assets" / "presets" / f"{selected_grid}.json").read_text(encoding="utf-8"))
    agg = collect_docx(docx_paths)
    body, headings, page, table, hf, docdefaults = (agg["body"], agg["headings"], agg["page"], agg["table"], agg["hf"], agg["docdefaults"])
    n = body.get("样本段数") or 0
    szd = (body.get("_分布") or {}).get("sz") or {}
    top_share = (max(szd.values()) / n) if szd and n else 0
    body_reliable = n >= 15 and top_share >= 0.6
    report = []
    fmt = build_format(body, headings, page, table, hf, preset.get("格式", {}), report, body_reliable)
    binding = {"version": 1, "templates": files,
               "extractor_sha256": hashlib.sha256(Path(__file__).resolve().read_bytes()).hexdigest(),
               "format_sha256": format_fingerprint({"格式": fmt, "页眉页脚": hf})}
    out_cfg = dict(existing)
    out_cfg.update({"电网": selected_grid, "格式": fmt, "页眉页脚": hf,
                    "模板文件": str(tpl),
                    "格式来源": "extract_template_format（实测模板）", "格式实测模板": tpl.name,
                    "格式实测报告": [{"要点": k, "实测值": str(m), "采用值": str(a), "处置": s} for k, m, a, s in report],
                    "模板格式绑定": binding})
    _print_report(tpl, docx_paths, docdefaults, body, hf, report)
    if not dry_run:
        config_dir.mkdir(parents=True, exist_ok=True)
        fmt_cfg_path.write_text(json.dumps(out_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n✅ 已写入 {fmt_cfg_path.relative_to(project_root)}（格式块来自实测，页眉页脚已捕获）")
    else:
        print("\n(--dry-run：未写文件)")
    return {"config": out_cfg, "format": fmt, "binding": binding, "report": report,
            "template": tpl, "templates": files, "grid": selected_grid,
            "dry_run": bool(dry_run), "config_path": fmt_cfg_path}


def main():
    ap = argparse.ArgumentParser(description="实测标书模板的全部生效格式要点，写入 config/格式配置.json")
    ap.add_argument("--template")
    ap.add_argument("--project-root", type=Path, default=ROOT,
                    help="项目根目录（配置写入该目录，默认当前活动项目）")
    ap.add_argument("--grid", choices=["南网", "国网"], default=None)
    ap.add_argument("--dry-run", action="store_true", help="只打印实测报告，不写文件")
    args = ap.parse_args()

    project_root = args.project_root.resolve()
    tpl = find_template(args.template, project_root)
    if not tpl:
        print("❌ 未找到模板 docx（放入 inputs/标书模板/ 或用 --template 指定）", file=sys.stderr)
        sys.exit(1)

    result = extract_to_config(project_root, tpl, grid=args.grid, dry_run=args.dry_run)
    if args.dry_run:
        return

    # 刷新运行时配置，供 generate_docx.js 读取
    sys.path.insert(0, str(Path(__file__).parent))
    try:
        import load_config
        # load_config historically binds the active project at import time.  Override
        # its config target here so an explicit --project-root cannot refresh a
        # different project's runtime file.
        load_config.CONFIG_DIR = project_root / "config"
        load_config.DATA_ROOT = project_root
        write_runtime_config = load_config.write_runtime_config
        rt = write_runtime_config(result["grid"])
        print(f"✅ 已刷新 {rt.relative_to(project_root)}")
    except Exception as e:
        print(f"⚠️  刷新运行时配置失败（可手动跑 parse_template 或 load_config）: {e}")


if __name__ == "__main__":
    main()
