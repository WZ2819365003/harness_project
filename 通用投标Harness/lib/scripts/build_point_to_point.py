#!/usr/bin/env python3
"""点对点应答：检测需求 → 从技术规范书提取条款 → 生成 MD 骨架 → fill_template 填入 Word。

分工（推荐）：
  - **脚本**：摘录规范书条款原文、生成表格骨架与 config/点对点应答清单.json
  - **写作者**：在 草稿/*_点对点应答.md 填写「投标人理解」「响应结论」（禁止脚本代写空话）
  - **组装**：python3 lib/scripts/fill_template.py <章节编号>

用法:
  python3 lib/scripts/build_point_to_point.py --detect
  python3 lib/scripts/build_point_to_point.py --build
  python3 lib/scripts/build_point_to_point.py --build --register   # 并写入项目配置.json 章节
  python3 lib/scripts/build_point_to_point.py --build --spec inputs/技术规范书/xxx.docx
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

import sys as _s; _s.path.insert(0, str(Path(__file__).resolve().parent)); from _paths import DATA_ROOT as ROOT, HARNESS_ROOT  # 活动项目根；框架资源用 HARNESS_ROOT
sys.path.insert(0, str(Path(__file__).parent))
from extract_docx_text import extract
from load_config import load_merged, write_runtime_config
from project_route import (load_project_config, point_to_point_required,
                           point_to_point_requested, P2P_REQUEST_PATTERNS)
from preprocess_inputs import content_snippet

CONFIG_DIR = ROOT / "config"
DRAFT_DIR = ROOT / "草稿"
MANIFEST = ROOT / "inputs" / "归档清单.json"
PROJECT_CFG = CONFIG_DIR / "项目配置.json"
P2P_LIST = CONFIG_DIR / "点对点应答清单.json"
P2P_CFG = CONFIG_DIR / "点对点应答配置.json"

# 招标文件 / 模板中出现则判定需要点对点应答
DETECT_KEYWORDS = P2P_REQUEST_PATTERNS

# 默认落入模板节（国网-上海 2.8；南网项目可在配置中改）
DEFAULT_P2P = {
    "启用": False,
    "章节编号": "28",
    "节编号": "2.8",
    "章号": 2,
    "锚点标题": "规定的其他应提交的文件",
    "章节标题": "技术规范书点对点应答",
    "draft": "28_点对点应答.md",
    "out": "28_技术_点对点应答.docx",
    "响应结论默认": "满足（无偏差）",
    "提取": {
        "最小条款字数": 10,
        "跳过节关键词": ["工程量清单", "规章制度名称", "发文单位", "标准/制度文号"],
        "合并规章制度表为一条": True,
    },
}

SECTION_RE = re.compile(r"^([一二三四五六七八九十百]+)[、．.](.+)$")
NUM_TOP_RE = re.compile(r"^(\d+(?:[．.]\d+)+|\d+(?=[、．.]))[、．.]?\s*(.+)$")  # 多级节号 2.2.1 整体取，免截成 2
NUM_SUB_RE = re.compile(r"^（(\d+)）(.+)$")
SKIP_LINE_RE = re.compile(
    r"^(技术规范书|序号|工种名称|计量单位|人工数量|含税|合计|无。?$|详见)"
)


def load_manifest_primary(category: str, project_root: Path | None = None) -> str | None:
    manifest = project_root / "inputs/归档清单.json" if project_root is not None else MANIFEST
    if not manifest.exists():
        return None
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        return data.get("主文件", {}).get(category)
    except json.JSONDecodeError:
        return None


def list_input_docs(category: str, project_root: Path | None = None) -> list[Path]:
    folder = (project_root or ROOT) / "inputs" / category
    if not folder.exists():
        return []
    return sorted(folder.glob("*.docx")) + sorted(folder.glob("*.pdf"))


def read_docx_paras(path: Path) -> list[str]:
    if path.suffix.lower() != ".docx":
        return []
    return extract(str(path))


def detect_need(extra_paths: list[Path] | None = None, project_root: Path | None = None) -> tuple[bool, list[str]]:
    """扫描招标文件 + 标书模板 + 模板解析，返回 (是否需要, 依据列表)。"""
    reasons: list[str] = []
    root = project_root or ROOT
    project = load_project_config(root, strict=(root / "config/项目配置.json").exists())
    decision = project.get("点对点应答") or {}
    if isinstance(decision, dict) and isinstance(decision.get("启用"), bool) and str(decision.get("依据") or "").strip():
        return decision["启用"], [f"项目已确认点对点决定：{decision['依据']}"]
    paths = list_input_docs("招标文件", root) + list_input_docs("技术规范书", root)
    tmpl = load_manifest_primary("标书模板", project_root)
    if tmpl:
        paths.append(root / tmpl)
    for p in extra_paths or []:
        paths.append(p)

    for p in dict.fromkeys(paths):
        if not p.exists():
            continue
        text = "\n".join(read_docx_paras(p)) if p.suffix.lower() == ".docx" else content_snippet(p, max_chars=None)
        if not text.strip():
            raise ValueError(f"无法读取点对点检测输入：{p.name}；不能据此判定无要求。请核读原文，"
                             "在项目配置的点对点应答中记录启用决定与依据，或提供可读取文本。")
        if point_to_point_requested(text):
            reasons.append(f"{p.name} 含明确点对点/逐条应答要求")

    tpl_json = root / "config/模板解析.json"
    if tpl_json.exists():
        try:
            chapters = json.loads(tpl_json.read_text(encoding="utf-8")).get("章节", [])
            for ch in chapters:
                title = ch.get("标题", "")
                if point_to_point_requested(title):
                    reasons.append(f"模板节 {ch.get('节编号')}「{title[:30]}」")
        except json.JSONDecodeError:
            pass

    p2p_config = root / "config/点对点应答配置.json" if project_root is not None else P2P_CFG
    if p2p_config.exists():
        try:
            cfg = json.loads(p2p_config.read_text(encoding="utf-8"))
            if cfg.get("启用") is True:
                reasons.append("config/点对点应答配置.json 已启用")
        except json.JSONDecodeError:
            pass

    if point_to_point_required(project):
        reasons.append("项目配置已启用或明确要求独立逐条应答")

    # 通用“其他资料/响应承诺书”不是启用依据。
    return (len(reasons) > 0, list(dict.fromkeys(reasons)))


def _is_regulation_table_line(line: str) -> bool:
    if re.match(r"^\d+$", line):
        return True
    if re.search(r"国网[（(]|上电|基建质量|国家电网", line) and len(line) < 80:
        return True
    if line in ("序号", "规章制度名称", "发文单位", "序号/管理制度标准名称", "标准/制度文号"):
        return True
    return False


def extract_clauses(spec_path: Path, options: dict) -> list[dict]:
    """从技术规范书段落提取可应答条款。"""
    paras = read_docx_paras(spec_path)
    min_len = options.get("最小条款字数", 10)
    skip_sections = set(options.get("跳过节关键词", []))
    merge_regs = options.get("合并规章制度表为一条", True)

    clauses: list[dict] = []
    section = "前言"
    section_title = ""
    current_id = None
    current_text: list[str] = []
    last_top_num: str | None = None
    heading_num: str | None = None   # 最近的多级节标题号，单级编号挂其下防撞号
    in_reg_table = False
    reg_buffer: list[str] = []

    def flush():
        nonlocal current_id, current_text, in_reg_table, reg_buffer, last_top_num
        if in_reg_table and merge_regs and reg_buffer:
            clauses.append({
                "条款编号": f"{section}-制度",
                "所属节": section,
                "节标题": section_title,
                "层级": "条",
                "规范书原文": "投标人现场施工应遵循招标文件及技术规范书所列规章制度与标准（详见规范书原文附件表）。",
                "投标人理解": "",
                "响应结论": "",
                "_备注": "规章制度表已合并为一条",
            })
            in_reg_table = False
            reg_buffer = []
        if current_id and current_text:
            body = "".join(current_text).strip()
            if len(body) >= min_len and not SKIP_LINE_RE.match(body):
                clauses.append({
                    "条款编号": current_id,
                    "所属节": section,
                    "节标题": section_title,
                    "层级": "条",
                    "规范书原文": body,
                    "投标人理解": "",
                    "响应结论": "",
                })
        current_id = None
        current_text = []
        # last_top_num 保留，供下级 （1） 引用

    for line in paras:
        if SKIP_LINE_RE.match(line):
            continue
        if any(sk in line for sk in skip_sections):
            if "工程量清单" in line:
                flush()
                section = "附件"
                section_title = "工程量清单"
            continue

        sm = SECTION_RE.match(line)
        if sm:
            flush()
            in_reg_table = False
            section = sm.group(1)
            section_title = sm.group(2).strip()
            last_top_num = None
            heading_num = None
            continue

        if _is_regulation_table_line(line):
            if not in_reg_table:
                flush()
                in_reg_table = True
            reg_buffer.append(line)
            continue
        else:
            if in_reg_table:
                flush()

        tm = NUM_TOP_RE.match(line)
        if tm:
            flush()
            num = tm.group(1)
            multi = "." in num or "．" in num
            last_top_num = num if (multi or not heading_num) else f"{heading_num}-{num}"
            current_id = f"{section}-{last_top_num}"
            # 多级节号是原文的一部分（点对点须逐字），整行保留；只有短标题的多级节号行是节标题，不成条
            if multi:
                heading_num = num
            if multi and len(tm.group(2).strip()) < min_len:
                current_id = None
                continue
            current_text = [line.strip() if multi else tm.group(2).strip()]
            continue

        sm2 = NUM_SUB_RE.match(line)
        if sm2:
            flush()
            sub = sm2.group(1)
            if last_top_num:
                current_id = f"{section}-{last_top_num}-{sub}"
            else:
                current_id = f"{section}-{sub}"
            current_text = [sm2.group(2).strip()]
            continue

        if current_id:
            if line.startswith("①") or line.startswith("②") or "⟹" in line:
                current_text.append(line)
            elif len(line) > 3:
                current_text.append(line)

    flush()
    return clauses


def build_markdown(clauses: list[dict], meta: dict) -> str:
    default_resp = meta.get("响应结论默认", "满足（无偏差）")
    lines = [
        f"# {meta.get('章节标题', '技术规范书点对点应答')}",
        "",
        "> 规范书条款为脚本据实摘录；请填写「投标人理解」「响应结论」。",
        "> 响应结论可写：满足（无偏差）/ 满足，见第×章 / 优于（说明）/ 不适用（说明）。",
        "",
    ]
    by_section: dict[str, list[dict]] = {}
    for c in clauses:
        key = f"{c['所属节']}、{c['节标题']}" if c.get("节标题") else c["所属节"]
        by_section.setdefault(key, []).append(c)

    for sec_key, items in by_section.items():
        lines.append(f"## {sec_key}")
        lines.append("")
        lines.append("| 条款编号 | 规范书条款（原文） | 投标人理解 | 响应结论 |")
        lines.append("| --- | --- | --- | --- |")
        for it in items:
            raw = it["规范书原文"].replace("|", "\\|").replace("\n", "<br>")
            lines.append(
                f"| {it['条款编号']} | {raw} | 〔待填写〕 | {default_resp} |"
            )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


# ── 叙述版点对点（南部县式）：短标题引出 + 招标要求 + 应答 ─────────────────────
# 规则：条目引出行是条款自身主题的短标题（不写流水号、不写条款号）；
#       仅有"编号+标题"的条款（如"2.1.1 分布式资源接入管理"）是分组小标题，不单独应答；
#       相邻重复的招标要求只保留一次；应答结尾不追加"详见 25.x.x"。
_NUM_PREFIX = re.compile(r"^\s*(?:★\s*)?(?:[\d一二三四五六七八九十]+(?:[.．、]\d+)*[.．、]?|[（(]\s*[\d一二三四五六七八九十]+\s*[)）])\s*")
TITLE_MAX = 18
TITLE_HARD = 26   # 无词界可截时允许的最长标题（宁长勿截半词）


def strip_clause_number(text: str) -> str:
    prev = None
    while prev != text:
        prev, text = text, _NUM_PREFIX.sub("", text, count=1)
    return text.strip()


def is_heading_only(raw: str) -> bool:
    """条款原文只有"编号+短标题"、无句读 → 分组标题，不作为应答条目。"""
    body = strip_clause_number(raw)
    return bool(body) and body != raw.strip() and len(body) <= 24 and not re.search(r"[，。；：,;:]", body)


def short_title(raw: str) -> str:
    """取条款自身主题作短标题：去编号/★/括注，取首个分句；状语开头取下一分句；
    "X模块构建…"取模块名；过长时取"动词＋最后一个'的'之后的中心语"。"""
    body = re.sub(r"[（(][^）)]*[）)]", "", strip_clause_number(raw).replace("★", ""))
    parts = [p.strip() for p in re.split(r"[，。；：,;:]", body) if p.strip()]
    if not parts:
        return strip_clause_number(raw)[:TITLE_MAX]
    head = parts[0]
    # 去开头的节标签词（如"验收要求项目验收分为…""服务考核标准考核结果应用"）
    head = re.sub(r"^[\u4e00-\u9fff]{2,6}?(要求|标准)(?=[\u4e00-\u9fff]{4,})", "", head)
    if re.match(r"(基于|融合|依据|按照|通过|根据|结合|针对|围绕|在)", head) and len(parts) > 1:
        head = parts[1]
    m = re.match(r"(.{2,14}?模块)(构建|建设|实现|提供|包括)", head)
    if m:
        return m.group(1)
    if len(head) > TITLE_MAX:
        verb = head[:2] if head[:2] in ("支持", "提供", "实现", "具备", "建立", "完成", "满足") else ""
        if "的" in head:
            core = head.rsplit("的", 1)[1]
            if 2 <= len(core) <= TITLE_MAX - len(verb):
                return verb + core
        head = re.sub(r"^(供应商|系统|平台|乙方)?(须|应|需|必须)", "", head)
        k = head.find("须")
        if len(head) > TITLE_MAX and 4 <= k <= TITLE_MAX - 2:
            head = head[:k] + "要求"
        if len(head) > TITLE_MAX:   # 只在词界截断，不截半个词
            bounds = ("、", "并", "且", "及", "和", "与", "的", "分为", "包括", "以")
            cut = max(head.rfind(s, 0, TITLE_MAX + 1) for s in bounds)
            if cut >= 6:
                head = head[:cut]
            elif len(head) > TITLE_HARD:
                cut = max(head.rfind(s, 0, TITLE_HARD + 1) for s in bounds)
                head = head[:cut] if cut >= 6 else head
    head = re.sub(r"(须?包括但不限于|如下|为)$", "", head) or head   # 去悬空的引出尾词
    head = head.rstrip("的与及和、等") or head
    if re.search(r"(承诺书|承诺函|声明函|声明书|保密承诺)$", head):   # 免被版式闸当作承诺书标题
        head += "要求"
    return head


_ITEM_LEAD = re.compile(r"^\*\*(?:\d+\.\s*)?([^*]*)\*\*\s*$")
_REQ = re.compile(r"^\*\*招标要求：\*\*(.*)$")
_ANS = re.compile(r"^\*\*应答：\*\*(.*)$")


def restyle_narrative(md: str, group_level: str = "####") -> str:
    """把已写好的点对点叙述稿规范为短标题引出式；保留全部应答内容与 ##/### 结构。"""
    out, lines, i, last_req = [], md.split("\n"), 0, None
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("#"):
            last_req = None
            out.append(ln); i += 1; continue
        if _ITEM_LEAD.match(ln) or _REQ.match(ln):
            lead_m = _ITEM_LEAD.match(ln)
            keep_lead = lead_m.group(1).strip() if lead_m and not re.match(r"^\*\*\d+\.", ln) else ""
            j = i + 1 if lead_m else i
            while j < len(lines) and not lines[j].strip():
                j += 1
            m = _REQ.match(lines[j]) if j < len(lines) else None
            if m:
                req = m.group(1).strip()
                k = j + 1
                while k < len(lines) and not lines[k].strip():
                    k += 1
                a = _ANS.match(lines[k]) if k < len(lines) else None
                ans = a.group(1).strip() if a else ""
                nxt = k + 1 if a else j + 1
                if req == last_req:                      # 相邻重复条款只留一次
                    i = nxt; continue
                last_req = req
                if is_heading_only(req):
                    while out and not out[-1].strip():
                        out.pop()
                    out += ["", f"{group_level} {strip_clause_number(req)}", ""]
                else:
                    out += [f"**{keep_lead or short_title(req)}**", "", f"**招标要求：**{req}", "", f"**应答：**{ans}", ""]
                i = nxt
                while i < len(lines) and not lines[i].strip():
                    i += 1
                continue
        out.append(ln); i += 1
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out))


def build_narrative_skeleton(clauses: list[dict], meta: dict) -> str:
    lines = [f"## {meta.get('锚点标题') or '点对点应答'}", "", "〔总述：逐条摘录原文并应答，无偏离、无保留〕", ""]
    sec = None
    for c in clauses:
        key = c.get("节标题") or c.get("所属节")
        if key != sec:
            sec = key
            lines += [f"### {key}", ""]
        raw = c["规范书原文"].strip()
        if is_heading_only(raw):
            lines += [f"#### {strip_clause_number(raw)}", ""]
        else:
            lines += [f"**{short_title(raw)}**", "", f"**招标要求：**{raw}", "", "**应答：**〔理解并满足。具体落实〕", ""]
    return "\n".join(lines).rstrip() + "\n"


# ── 偏离表（兰州式，用户定稿）：保留招标原表列名；无偏离时每行"序号 | / | … | 无偏离 | /"，
#    行数取框架原表空行数；不抄招标编制要求、不重复标题、不加分页/分节。
DEV_COL = re.compile(r"偏离")


def framework_deviation_rows(root: Path) -> int | None:
    import zipfile
    for fw in sorted((root / "输入").glob("*框架*.docx")):
        try:
            x = zipfile.ZipFile(fw).read("word/document.xml").decode("utf-8")
        except Exception:
            continue
        for tbl in re.findall(r"<w:tbl>.*?</w:tbl>", x, re.S):
            rows = re.findall(r"<w:tr[ >].*?</w:tr>", tbl, re.S)
            if rows and "偏离" in "".join(re.findall(r"<w:t[^>]*>([^<]*)", rows[0])):
                return max(len(rows) - 1, 1)
    return None


def slash_deviation_table(md: str, n_rows: int = 3) -> str:
    """把 md 中表头含"偏离"的表改为无偏离斜杠式；表外内容（标题/项目名称/签章行）原样保留。"""
    lines, out, i = md.split("\n"), [], 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("|") and DEV_COL.search(ln) and i + 1 < len(lines) and re.match(r"^\|\s*-", lines[i + 1]):
            cols = [c.strip() for c in ln.strip().strip("|").split("|")]
            out += [ln, lines[i + 1]]
            i += 2
            while i < len(lines) and lines[i].startswith("|"):
                i += 1
            for n in range(1, n_rows + 1):
                cells = [str(n) if re.search(r"序号", c) else ("无偏离" if DEV_COL.search(c) else "/") for c in cols]
                out.append("| " + " | ".join(cells) + " |")
            continue
        out.append(ln); i += 1
    return "\n".join(out)


def load_p2p_config() -> dict:
    cfg = deepcopy(DEFAULT_P2P)
    if P2P_CFG.exists():
        try:
            user = json.loads(P2P_CFG.read_text(encoding="utf-8"))
            cfg = {**cfg, **user}
            if "提取" in user:
                cfg["提取"] = {**cfg.get("提取", {}), **user["提取"]}
        except json.JSONDecodeError:
            pass
    merged = load_merged()
    if merged.get("点对点应答"):
        u = merged["点对点应答"]
        cfg = {**cfg, **u}
        if "提取" in u:
            cfg["提取"] = {**cfg.get("提取", {}), **u["提取"]}
    return cfg


def resolve_spec_path(explicit: str | None) -> Path | None:
    if explicit:
        p = ROOT / explicit if not Path(explicit).is_absolute() else Path(explicit)
        return p if p.exists() else None
    primary = load_manifest_primary("技术规范书")
    if primary:
        p = ROOT / primary
        if p.exists():
            return p
    docs = list_input_docs("技术规范书")
    return docs[0] if docs else None


def register_project_chapter(p2p: dict, spec_rel: str):
    if not PROJECT_CFG.exists():
        print("⚠️  项目配置.json 不存在，跳过 --register"); return
    cfg = json.loads(PROJECT_CFG.read_text(encoding="utf-8"))
    cid = p2p["章节编号"]
    cfg.setdefault("章节", {})
    cfg["章节"][cid] = {
        "中文编号": p2p["节编号"],
        "节编号": p2p["节编号"],
        "章号": p2p.get("章号", 2),
        "标题": p2p.get("锚点标题", p2p["章节标题"]),
        "draft": p2p["draft"],
        "out": p2p.get("out", p2p["draft"].replace(".md", ".docx")),
        "评分": 0,
        "评分子项": ["技术规范书点对点应答（格式/完整性要求）"],
        "评分项标题": ["点对点应答"],
        "关键词": ["满足", "无偏差", "技术规范书"],
        "min_chars": 0,
        "min_img": 0,
        "min_func": 0,
        "min_para": 0,
        "类型": "点对点应答",
        "定性判定": ["条款覆盖完整", "理解表述准确", "响应结论明确"],
        "_模板来源": False,
    }
    cfg["点对点应答"] = {
        "启用": True,
        "规范书": spec_rel,
        "章节编号": cid,
        "节编号": p2p["节编号"],
        "锚点标题": p2p.get("锚点标题"),
    }
    PROJECT_CFG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    write_runtime_config()
    print(f"✅ 已注册章节 {cid} → 模板节 {p2p['节编号']}（{p2p.get('锚点标题')}）")


def main():
    ap = argparse.ArgumentParser(description="点对点应答：检测 + 提取 + 生成 MD 骨架")
    ap.add_argument("--detect", action="store_true", help="仅检测是否需要点对点应答")
    ap.add_argument("--build", action="store_true", help="提取条款并生成草稿/清单")
    ap.add_argument("--register", action="store_true", help="将章节写入项目配置.json")
    ap.add_argument("--force", action="store_true", help="未检测到关键词也强制生成")
    ap.add_argument("--spec", help="指定技术规范书路径")
    ap.add_argument("--restyle", metavar="MD", help="把已写点对点叙述稿规范为短标题引出式（原地改写，先备份 .bak）")
    ap.add_argument("--deviation", metavar="MD", help="把偏离表草稿改为招标原表无偏离斜杠式（兰州式）")
    ap.add_argument("--rows", type=int, help="偏离表行数（默认取框架原表空行数，取不到为3）")
    ap.add_argument("--table", action="store_true", help="旧版表格骨架（默认出叙述骨架）")
    args = ap.parse_args()

    if args.deviation:
        p = Path(args.deviation)
        n = args.rows or framework_deviation_rows(ROOT) or 3
        p.write_text(slash_deviation_table(p.read_text(encoding="utf-8"), n), encoding="utf-8")
        print(f"✅ 偏离表已改为无偏离斜杠式 {n} 行：{p}")
        return

    if args.restyle:
        p = Path(args.restyle)
        src = p.read_text(encoding="utf-8")
        p.with_suffix(p.suffix + ".bak").write_text(src, encoding="utf-8")
        p.write_text(restyle_narrative(src), encoding="utf-8")
        print(f"✅ 已规范 {p}（原稿 {p.name}.bak）")
        return

    if not args.detect and not args.build:
        args.detect = True

    try:
        need, reasons = detect_need()
    except (ValueError, OSError) as exc:
        print(f"❌ 点对点启用判断：{exc}", file=sys.stderr)
        raise SystemExit(2)
    p2p = load_p2p_config()

    if args.detect or not args.build:
        print("=" * 60)
        print("点对点应答 · 检测")
        print("=" * 60)
        if need or p2p.get("启用"):
            print("✅ 建议启用点对点应答章节")
            for r in reasons:
                print(f"   · {r}")
            print("\n下一步:")
            print("  python3 lib/scripts/build_point_to_point.py --build --register")
        else:
            print("ℹ️  未在招标/模板中发现明确点对点要求")
            print("   若甲方仍要求逐条应答，可编辑 config/点对点应答配置.json 设 \"启用\": true 后 --build --force")

    if not args.build:
        return

    if not need and not p2p.get("启用") and not args.force:
        print("\n⛔ 未启用且未检测到需求，加 --force 可强制生成"); sys.exit(1)

    spec = resolve_spec_path(args.spec)
    if not spec:
        print("❌ 未找到技术规范书，请放入 inputs/技术规范书/ 或用 --spec 指定"); sys.exit(1)

    clauses = extract_clauses(spec, p2p.get("提取", {}))
    if not clauses:
        print("❌ 未提取到条款，请检查规范书结构或调整 点对点应答配置.json"); sys.exit(1)

    spec_rel = str(spec.relative_to(ROOT))
    meta = {**p2p, "规范书": spec_rel, "生成时间": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")}
    md = build_markdown(clauses, meta) if args.table else build_narrative_skeleton(clauses, meta)

    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    DRAFT_DIR.mkdir(parents=True, exist_ok=True)
    P2P_LIST.write_text(
        json.dumps({"meta": meta, "条款数": len(clauses), "条款": clauses}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    draft_path = DRAFT_DIR / p2p["draft"]
    draft_path.write_text(md, encoding="utf-8")

    print(f"\n✅ 提取 {len(clauses)} 条 → {P2P_LIST.relative_to(ROOT)}")
    print(f"✅ 草稿骨架 → {draft_path.relative_to(ROOT)}")
    print("▶ 写作者填写「投标人理解」列后：")
    print(f"   python3 lib/scripts/fill_template.py {p2p['章节编号']}")

    if args.register:
        register_project_chapter(p2p, spec_rel)


if __name__ == "__main__":
    main()
