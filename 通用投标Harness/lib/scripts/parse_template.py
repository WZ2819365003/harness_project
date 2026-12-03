#!/usr/bin/env python3
"""解析 inputs/标书模板 中的章节骨架与格式线索，产出 config/格式配置.json 与 config/模板解析.json。

支持：
  - 南网：第三章（三）服务方案 …
  - 国网章格式：第二章 技术部分 …
  - 国网-上海技术文件：1技术偏差表 / 2专项响应文件 / 2.3对项目的理解 …

用法:
  python3 lib/scripts/parse_template.py --grid 国网 --template path/to/技术框架.docx --write-project
"""
from __future__ import annotations
import argparse
import json
import re
import sys
import zipfile
from pathlib import Path

import sys as _s; _s.path.insert(0, str(Path(__file__).resolve().parent)); from _paths import DATA_ROOT as ROOT, HARNESS_ROOT  # 活动项目根；框架资源用 HARNESS_ROOT
CONFIG_DIR = ROOT / "config"
PRESETS_DIR = HARNESS_ROOT / "assets" / "presets"

CN_NUM = "一二三四五六七八九十百"
CN_MAP = {c: i for i, c in enumerate(CN_NUM, 1)}
CN_MAP.update({"十": 10, "十一": 11, "十二": 12, "十三": 13, "十四": 14, "十五": 15})

CHAPTER_RE = [
    (re.compile(rf"^第([{CN_NUM}]+)章[　\s]*(.*)$"), "章"),
    (re.compile(rf"^([{CN_NUM}]+)[、．.][　\s]*(.*)$"), "顿号"),
    (re.compile(rf"^（([{CN_NUM}]+)）[　\s]*(.*)$"), "括号"),
]
TOC_LINE_RE = re.compile(r"^(\d+(?:\.\d+)?)(.+?)(\d+)\s*$")
TECH_KW = ("技术", "服务方案", "技术响应", "技术部分", "技术文件", "实施方案", "技术建议书")
SCORE_KW = ("服务团队", "进度", "质量", "承诺", "人员", "保障", "培训", "售后", "组织", "理解", "规划", "履约")
# 国网上海：需 Harness 撰写正文的节（格式自拟类）
SG_SH_WRITE = ("对项目的理解", "工作规划", "履约能力", "质量保证", "服务承诺", "项目团队")
SG_SH_SKIP = ("技术偏差表", "业绩文件", "支撑材料", "资质业绩", "规定的其他", "凭证单", "其他")


def cn_to_int(s: str) -> int | None:
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if s in CN_MAP:
        return CN_MAP[s]
    if s.startswith("十") and len(s) > 1:
        tail = s[1:]
        return 10 + (CN_MAP.get(tail, 0) if tail else 0)
    if "十" in s:
        parts = s.split("十")
        left = CN_MAP.get(parts[0], 10 if parts[0] == "" else 0)
        right = CN_MAP.get(parts[1], 0) if len(parts) > 1 and parts[1] else 0
        return left + right
    return CN_MAP.get(s[0])


def extract_paragraphs(docx_path: Path) -> list[str]:
    with zipfile.ZipFile(docx_path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
    paras = []
    for p in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S):
        texts = re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, re.S)
        line = re.sub(r"<[^>]+>", "", "".join(texts))
        line = (line.replace("&amp;", "&").replace("&lt;", "<")
                    .replace("&gt;", ">").replace("&quot;", '"'))
        if line.strip():
            paras.append(line.strip())
    return paras


def detect_template_variant(paras: list[str]) -> str:
    head = "\n".join(paras[:40])
    if any(k in head for k in ("（技术文件）", "专项响应文件", "技术偏差表", "响应文件")):
        if "2.1" in head or "2.3" in head or "专项响应文件" in head:
            return "国网-上海技术文件"
    if re.search(r"第[一二三四五六七八九十]+章", head):
        return "国网-章格式"
    if re.search(r"（[一二三四五六七八九十]+）", head):
        return "南网-章格式"
    return "未知"


def _clean_section_title(title: str) -> str:
    title = re.sub(r"\s*PAGEREF\s+.*$", "", title, flags=re.I)
    title = re.sub(r"\(如有[，,]?格式自拟\)", "", title)
    title = re.sub(r"（如有[，,]?格式自拟）", "", title)
    return title.strip()


def _parse_toc_line(ln: str) -> dict | None:
    """解析单行目录。支持：
      - 1技术偏差表3（紧凑）
      - 2专项响应文件 PAGEREF _Toc... \\h 4（上海国网常见）
      - TOC \\o ... \\u 1技术偏差表 PAGEREF ...
    """
    ln = ln.strip()
    if ln.startswith("TOC"):
        m = re.search(r"\\u\s*(.+)$", ln)
        if not m:
            return None
        ln = m.group(1).strip()
    # 剥 PAGEREF 域与尾部页码
    ln = re.sub(r"\s*PAGEREF\s+.*$", "", ln, flags=re.I).strip()
    m = TOC_LINE_RE.match(ln)
    if m:
        return _section_dict(m.group(1), _clean_section_title(m.group(2)), "目录")
    m = re.match(r"^(\d+(?:\.\d+)?)\s*(.+)$", ln)
    if m:
        return _section_dict(m.group(1), _clean_section_title(m.group(2)), "目录")
    return None


def parse_toc_sections(paras: list[str]) -> list[dict]:
    """从目录区解析 1技术偏差表 / 2.1业绩文件 类条目。"""
    sections = []
    in_toc = False
    for ln in paras:
        if ln == "目录":
            in_toc = True
            continue
        if not in_toc:
            continue
        # 目录结束：正文大标题（无页码尾随）
        item = _parse_toc_line(ln)
        if item:
            sections.append(item)
        elif sections and not re.match(r"^\d", ln) and len(ln) < 50 and not ln.startswith("TOC"):
            break
    return sections


def _section_dict(sec_id: str, title: str, source: str) -> dict:
    parts = sec_id.split(".")
    major = int(parts[0])
    writable = (
        "格式自拟" in title
        or any(k in title for k in SG_SH_WRITE)
    ) and not any(k in title for k in SG_SH_SKIP)
    is_score = writable or any(k in title for k in SCORE_KW)
    return {
        "节编号": sec_id,
        "中文编号": sec_id,
        "章号": major,
        "标题": title,
        "识别样式": source,
        "疑似技术章": True,
        "疑似评分章": is_score and writable,
        "需撰写正文": writable,
    }


def parse_body_sections(paras: list[str], toc_secs: list[dict]) -> list[dict]:
    """从正文标题补全/校验（目录后的独立行标题）。"""
    toc_titles = {s["标题"] for s in toc_secs}
    body_secs = []
    seen = set()
    for ln in paras:
        if ln in toc_titles or ln.startswith("（可在系统") or ln.startswith("（上传招投标"):
            clean = _clean_section_title(ln)
            if clean in seen:
                continue
            # 匹配目录中对应节
            for s in toc_secs:
                if s["标题"] == clean or clean in s["标题"] or s["标题"] in clean:
                    seen.add(clean)
                    body_secs.append({**s, "识别样式": "正文标题"})
                    break
            else:
                if any(k in ln for k in SG_SH_WRITE) and not any(k in ln for k in SG_SH_SKIP):
                    seen.add(clean)
                    body_secs.append(_section_dict("?", clean, "正文标题"))
    return body_secs if body_secs else toc_secs


def parse_sg_shanghai(paras: list[str]) -> list[dict]:
    toc = parse_toc_sections(paras)
    if toc:
        return toc
    # 无目录时扫 arabic 标题
    secs = []
    for ln in paras:
        m = re.match(r"^(\d+(?:\.\d+)?)\s*(.+)$", ln)
        if m:
            secs.append(_section_dict(m.group(1), _clean_section_title(m.group(2)), "arabic"))
    return secs


def parse_chapters_classic(paras: list[str]) -> list[dict]:
    chapters = []
    seen = set()
    for ln in paras:
        for pat, style in CHAPTER_RE:
            m = pat.match(ln)
            if not m:
                continue
            cn, title = m.group(1), (m.group(2) or "").strip()
            num = cn_to_int(cn)
            if num is None or num in seen:
                break
            seen.add(num)
            is_tech = any(k in title for k in TECH_KW)
            is_score_hint = is_tech or any(k in title for k in SCORE_KW)
            chapters.append({
                "中文编号": cn,
                "章号": num,
                "标题": title or f"第{cn}章",
                "识别样式": style,
                "疑似技术章": is_tech,
                "疑似评分章": is_score_hint and num >= 2,
                "需撰写正文": is_score_hint,
            })
            break
    return chapters


def parse_template(paras: list[str], grid: str) -> tuple[str, list[dict], dict]:
    variant = detect_template_variant(paras)
    if variant == "国网-上海技术文件":
        sections = parse_sg_shanghai(paras)
        tech = {
            "技术标起始章号": 1,
            "技术标起始中文编号": "1",
            "依据": "上海国网技术文件模板：全文即技术文件，起始于「1 技术偏差表」",
            "模板变体": variant,
            "编号体系": "arabic_section",
            "章标题格式": "{节编号} {标题}",
        }
        return variant, sections, tech

    chapters = parse_chapters_classic(paras)
    if chapters:
        tech_chs = [c for c in chapters if c["疑似技术章"]]
        if tech_chs:
            first = min(tech_chs, key=lambda x: x["章号"])
            tech = {
                "技术标起始章号": first["章号"],
                "技术标起始中文编号": first["中文编号"],
                "依据": f"模板章节「{first['标题']}」含技术类关键词",
                "模板变体": variant,
                "编号体系": "chapter_cn",
            }
            return variant, chapters, tech

    if grid == "国网":
        return variant, [], {
            "技术标起始章号": 2, "技术标起始中文编号": "二",
            "依据": "国网预设默认", "模板变体": variant, "编号体系": "chapter_cn",
        }
    return variant, [], {
        "技术标起始章号": 3, "技术标起始中文编号": "三",
        "依据": "南网预设默认", "模板变体": variant, "编号体系": "chapter_cn",
    }


def find_template_file(explicit: str | None) -> Path | None:
    if explicit:
        p = Path(explicit)
        return p if p.exists() else None
    folder = ROOT / "inputs" / "标书模板"
    if not folder.exists():
        folder = ROOT / "inputs"
    cands = sorted(folder.glob("*.docx")) + sorted(folder.glob("**/*.docx"))
    for key in ("技术框架", "标书模板", "技术标模板", "模板", "技术标"):
        for c in cands:
            if key in c.name:
                return c
    return cands[0] if cands else None


def build_format_config(preset: dict, chapters: list[dict], tech: dict, template_path: Path) -> dict:
    fmt = {
        "电网": preset["电网"],
        "来源": "parse_template",
        "模板文件": str(template_path.relative_to(ROOT)) if template_path and template_path.is_relative_to(ROOT) else str(template_path),
        "技术标起始章号": tech["技术标起始章号"],
        "技术标起始中文编号": tech["技术标起始中文编号"],
        "技术标起始依据": tech["依据"],
        "模板变体": tech.get("模板变体"),
        "编号体系": tech.get("编号体系", preset.get("编号体系", "chapter_cn")),
        "模板章节骨架": chapters,
        "评分章候选": [c for c in chapters if c.get("疑似评分章")],
        "非评分章候选": [c for c in chapters if not c.get("疑似评分章")],
        "上传位置说明": _upload_hints(chapters, tech.get("模板变体")),
    }
    if tech.get("章标题格式"):
        fmt["章标题格式"] = tech["章标题格式"]
    elif chapters:
        style = chapters[0].get("识别样式")
        if style == "章":
            fmt["章标题格式"] = "第{中文编号}章 {标题}"
        elif style == "括号":
            fmt["章标题格式"] = "（{中文编号}）{标题}"
        elif style == "目录" and chapters[0].get("节编号"):
            fmt["章标题格式"] = "{节编号} {标题}"
    return _deep_merge_preset_format(preset, fmt)


def _upload_hints(chapters: list[dict], variant: str | None) -> list[str]:
    if variant != "国网-上海技术文件":
        return []
    return [
        "技术偏差表 → 技术文件-批量维护-技术偏差表批量管理",
        "专项响应文件（2.1~2.10各节）→ 技术文件-批量维护-专项响应文件批量管理",
        "Harness 撰写 md 的节：2.2项目团队、2.3对项目的理解、2.4工作规划、2.5履约质量、2.6服务承诺",
    ]


def _deep_merge_preset_format(preset: dict, overrides: dict) -> dict:
    out = {
        "电网": overrides.get("电网", preset.get("电网")),
        "技术标起始章号": overrides.get("技术标起始章号", preset.get("技术标起始章号")),
        "技术标起始中文编号": overrides.get("技术标起始中文编号", preset.get("技术标起始中文编号")),
        "章标题格式": overrides.get("章标题格式", preset.get("章标题格式")),
        "编号体系": overrides.get("编号体系", preset.get("编号体系", "chapter_cn")),
        "节编号风格": preset.get("节编号风格"),
        "图编号格式": preset.get("图编号格式"),
        "表编号格式": preset.get("表编号格式"),
        "格式": preset.get("格式", {}),
        "违禁字体": preset.get("违禁字体", []),
        "正文禁用元话语": preset.get("正文禁用元话语", []),
    }
    for k in ("来源", "模板文件", "技术标起始依据", "模板变体", "模板章节骨架",
              "评分章候选", "非评分章候选", "上传位置说明"):
        if k in overrides:
            out[k] = overrides[k]
    return out


def skeleton_project_config(preset: dict, chapters: list[dict], tech: dict) -> dict:
    score_candidates = [c for c in chapters if c.get("需撰写正文") or c.get("疑似评分章")]
    if not score_candidates:
        score_candidates = [c for c in chapters if c.get("章号", 99) >= tech.get("技术标起始章号", 1)]
    if not score_candidates and preset.get("典型评分章骨架"):
        score_candidates = preset["典型评分章骨架"]

    chapters_cfg = {}
    base = 28 if preset["电网"] == "南网" else 20
    for i, ch in enumerate(score_candidates):
        prefix = str(base + i)
        title = ch["标题"]
        sec_id = ch.get("节编号", ch.get("中文编号", str(ch.get("章号", i))))
        entry = {
            "中文编号": ch.get("中文编号", sec_id),
            "章号": ch.get("章号", 1),
            "标题": title,
            "draft": f"{prefix}_{_safe_name(title)}.md",
            "out": f"{prefix}_技术_{_safe_name(title)}.docx",
            "评分": 0,
            "评分子项": ["〔待规划者从招标文件评分表填写〕"],
            "评分项标题": ["〔待填写〕"],
            "关键词": _default_keywords(title),
            "min_chars": 0,
            "min_img": 0,
            "min_func": 0,
            "min_para": 0,
            "定性判定": ["功能拆解细度", "叙述详实度", "业务依托到位"],
            "_模板来源": True,
        }
        if ch.get("节编号"):
            entry["节编号"] = ch["节编号"]
        chapters_cfg[prefix] = entry

    return {
        "项目名称": "〔待填写：本次投标项目全称〕",
        "电网": preset["电网"],
        "模板变体": tech.get("模板变体"),
        "说明": "由 parse_template 从模板骨架生成。评分项须规划者从 inputs/招标文件 技术评分标准补全。",
        "草稿目录": "草稿",
        "输出目录": "输出",
        "映射表": "config/映射表.md",
        "技术标起始章号": tech["技术标起始章号"],
        "技术分总分": 100,
        "章节": chapters_cfg,
    }


def _default_keywords(title: str) -> list[str]:
    kw = []
    for k in ("理解", "规划", "履约", "质量", "承诺", "团队", "人员"):
        if k in title:
            kw.append(k)
    return kw[:3]


def _safe_name(title: str) -> str:
    t = _clean_section_title(title)
    t = re.sub(r'[\\/:*?"<>|]', "", t)
    t = re.sub(r"\(如有.*?\)", "", t)
    t = re.sub(r"\s+", "", t)
    return t[:24] if t else "章节"


def main():
    ap = argparse.ArgumentParser(description="解析标书模板，产出格式配置与项目配置草案")
    ap.add_argument("--grid", choices=["南网", "国网"], default=None)
    ap.add_argument("--template", help="指定模板 docx 路径")
    ap.add_argument("--write-project", action="store_true")
    args = ap.parse_args()

    grid = args.grid or "南网"
    preset_path = PRESETS_DIR / f"{grid}.json"
    if not preset_path.exists():
        print(f"❌ 预设不存在: {preset_path}", file=sys.stderr)
        sys.exit(1)
    preset = json.loads(preset_path.read_text(encoding="utf-8"))

    tpl = find_template_file(args.template)
    if not tpl:
        print("⚠️  未找到标书模板 docx。请将模板放入 inputs/标书模板/ 后用 --template 指定。")
        chapters = preset.get("典型评分章骨架", [])
        variant, tech = "无模板", {
            "技术标起始章号": preset["技术标起始章号"],
            "技术标起始中文编号": preset["技术标起始中文编号"],
            "依据": "无模板文件，使用预设默认值",
        }
        raw = {"模板文件": None, "章节": [], "提示": "请放入 inputs/标书模板/*.docx 后重新运行"}
    else:
        paras = extract_paragraphs(tpl)
        variant, chapters, tech = parse_template(paras, grid)
        raw = {
            "模板文件": str(tpl.relative_to(ROOT)) if tpl.is_relative_to(ROOT) else str(tpl),
            "模板变体": variant,
            "段落数": len(paras),
            "识别章节数": len(chapters),
            "章节": chapters,
            "技术标定位": tech,
        }
        print(f"📄 已解析模板: {tpl.name}")
        print(f"   变体: {variant}")
        print(f"   识别 {len(chapters)} 个节/章")
        print(f"   需撰写正文: {sum(1 for c in chapters if c.get('需撰写正文') or c.get('疑似评分章'))} 节")
        print(f"   技术标: {tech['依据']}")

    fmt_cfg = build_format_config(preset, chapters, tech, tpl or Path(""))
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    (CONFIG_DIR / "格式配置.json").write_text(json.dumps(fmt_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    (CONFIG_DIR / "模板解析.json").write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✅ 已写入 config/格式配置.json（电网={fmt_cfg['电网']}，变体={fmt_cfg.get('模板变体')}）")

    proj_path = CONFIG_DIR / "项目配置.json"
    if args.write_project or not proj_path.exists():
        if tpl and chapters:
            draft = skeleton_project_config(preset, chapters, tech)
            if proj_path.exists() and not args.write_project:
                print("ℹ️  config/项目配置.json 已存在，跳过覆盖（用 --write-project 强制）")
            else:
                proj_path.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
                n = len(draft["章节"])
                print(f"✅ 已写入 config/项目配置.json 草案（{n} 个撰写节）")
        else:
            print("ℹ️  无模板章节，未生成项目配置草案")

    sys.path.insert(0, str(Path(__file__).parent))
    from load_config import write_runtime_config
    rt = write_runtime_config(grid)
    print(f"✅ 已刷新 {rt.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
