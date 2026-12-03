#!/usr/bin/env python3
"""通用标书验收（配置驱动，只读不改文件）。
读取 config/项目配置.json，对各章节 docx 校验：
  存在性 / 空模板 / 关键词 / 报告式语言(禁用元话语) / 评分项点题 / 字体(违禁+中文宋体) /
  详实度(段落/配图/功能条目/字数) / 图片占位 / 对标成品达成比。
阻断项( exit 2 )：违禁字体 / 中文未落宋体 / 评分项未点题 / 正文含元话语 / 读取失败。
提示项( warning )：缺关键词 / 详实度偏低 / 对标比 / 图片占位 等。
"""
from __future__ import annotations   # 注解惰性化：list[str]|tuple[...] 等在 py3.9 运行期不报错
import argparse
import sys, re, json, zipfile
from pathlib import Path

try:
    from docx import Document
except ImportError:
    # 缺依赖 = 基础设施失败，不得静默 exit 0 冒充"验收通过"（Codex P1-4b）。
    print("❌ 【基础设施】python-docx 未安装，无法验收（非通过）。pip install python-docx", file=sys.stderr)
    sys.exit(3)

sys.path.insert(0, str(Path(__file__).parent))
from load_config import load_merged, DATA_ROOT
from leak_words import load_leak_words
from check_refined_outline import check as check_refined_outline
from check_refined_draft_coverage import check as check_refined_draft_coverage
from project_route import requires_outline_refinement
ROOT = DATA_ROOT                      # 项目数据根（活动项目）；参考成品/输出/草稿均在此下
CFG = load_merged()
TMPL_DIR = ROOT / CFG.get("输出目录", "输出")
DRAFT_DIR = ROOT / CFG.get("草稿目录", "草稿")
INPUT_DIR = ROOT / CFG.get("输入目录", "输入")   # 用户提供的原始壳（装配进壳的章节从此取字体基线）

def _resolve_ref_dir():
    """容错解析参考成品目录：精确名不存在则按匹配模式 glob（防 Drop Box 自动改名加 -N 后缀）。"""
    d = ROOT / CFG.get("参考成品目录", "参考标书")
    if d.exists(): return d
    pat = CFG.get("参考成品目录匹配", "参考标书*")
    cands = sorted(ROOT.glob(pat))
    return cands[0] if cands else d
REF_DIR = _resolve_ref_dir()
BANNED_FONTS = set(CFG.get("违禁字体", ["calibri", "等线", "arial", "cambria"]))
# 允许的中文 eastAsia 字体 = 配置声明的正文字体 + 标题字体（如国网标题用黑体），其余视为异常。
_FMT = CFG.get("格式", {})
ALLOWED_EA = {"宋体"}
for _k in ("正文字体", "标题字体"):
    _ea = (_FMT.get(_k) or {}).get("eastAsia")
    if _ea:
        ALLOWED_EA.add(_ea)
FORBIDDEN = CFG.get("正文禁用元话语", [])
# 成品串味黑名单：参考标书特有、本招标没有的概念/品牌一旦出现在正文即为串味（内容防火墙）
# 加载顺序：项目配置.json 词表 → 回落 config/串味黑名单.md 词表小节（见 leak_words.py）
LEAK_WORDS = load_leak_words(ROOT / "config", CFG)
PLACEHOLDER_MARKER = "评审办法"
FUNC_ITEM_RE = re.compile(r'^\s*(#{2,4}\s*)?\*{0,2}(（[0-9一二三四五六七八九十]+）|\([0-9]+\)|[0-9]+[）\.]、?)')
# 字体属性只认 w:rFonts 标签——w:lang 也带 eastAsia 属性（如 zh-CN 语言标记），不是字体
RFONTS_TAG = re.compile(r"<w:rFonts\b[^>]*>")
FONT_ATTR = re.compile(r'w:(?:ascii|hAnsi|eastAsia|cs)="([^"]*)"')
EA = re.compile(r'w:eastAsia="([^"]*)"')
BLIP = re.compile(r"<a:blip\b")

def cjk(s): return len(re.findall(r'[一-鿿]', s))

def classify_image_placeholders(label: str, count: int, strict: bool = False, allowed: bool = False):
    if count <= 0:
        return None, ""
    # 终稿(--final)无视『允许图片提示词占位』：任何 [IMAGE:] 占位都阻断
    if allowed and not strict:
        return None, ""
    if strict:
        return "ERROR", f"【图片占位】{label} — 终稿仍有 {count} 个图片占位符（交标前必须替换为真实图表）"
    return "WARN", f"【图片占位】{label} — 剩余 {count} 个占位符（最终稿需替换）"

from sensitive_terms import SENSITIVE_TERMS, find_sensitive
EXEMPT_HEADER = "配图豁免（需人工确认）"
BANNED_ORG_RE = re.compile(r"[\u4e00-\u9fff]{0,8}指导委员会")


def find_banned_org_terms(text: str) -> list[str]:
    """我方正文中的"…指导委员会"（调用方须已剔除"招标要求："原文摘录行）。"""
    return sorted({m.group(0) for m in BANNED_ORG_RE.finditer(text)})


def parse_exemptions(stdout: str, src: str = "") -> list[str]:
    """从 check_figure_coverage 输出里取『配图豁免（需人工确认）』段的条目（行首 "  ◇ "）。"""
    out, on = [], False
    for ln in stdout.splitlines():
        if EXEMPT_HEADER in ln:
            on = True
            continue
        if on:
            if ln.startswith("  ◇ "):
                out.append((f"[{src}] " if src else "") + ln[4:].strip())
            elif ln.strip():
                on = False
    return out


def classify_missing_output(label: str, strict: bool = False, reason: str = "尚未生成 docx"):
    if strict:
        return "ERROR", f"【待撰写】{label} — 终稿缺少 docx 或仍为空模板：{reason}"
    return "WARN", f"【待撰写】{label} — {reason}"

def classify_refined_outline(passed: bool, messages: list[str] | tuple[str, ...], strict: bool = False):
    if passed:
        return None, ""
    detail = "；".join(messages[:6]) or "深化大纲未通过"
    level = "ERROR" if strict else "WARN"
    return level, f"【大纲深化】{detail}"


def classify_refined_draft_coverage(passed: bool, messages: list[str] | tuple[str, ...], strict: bool = False):
    if passed:
        return None, ""
    detail = "；".join(messages[:10]) or "深化大纲存在未写入正文的小节"
    level = "ERROR" if strict else "WARN"
    return level, f"【深化大纲正文覆盖】{detail}"


def classify_coverage_missing_draft(warnings: list[str] | tuple[str, ...], strict: bool = False):
    """整章草稿缺失只回 warnings、不进 missing——过程期是"还没写"，但终稿(--final)必须阻断，
    否则会显示"✅ 0个章内小节"把漏写整章盖过去。"""
    if not warnings:
        return None, ""
    detail = "；".join(warnings[:10])
    level = "ERROR" if strict else "WARN"
    return level, f"【深化大纲正文覆盖】{detail}"

def _raw_font_sets(p: Path):
    """扫一个 docx 的违禁字体集与异常 eastAsia 集（不做壳扣减，供 check_fonts 复用）。"""
    banned, bad_ea = set(), set()
    try:
        with zipfile.ZipFile(p) as z:
            doc = z.read("word/document.xml").decode("utf-8", "ignore")
            sty = ""
            try: sty = z.read("word/styles.xml").decode("utf-8", "ignore")
            except KeyError: pass
        rfonts_doc = "".join(RFONTS_TAG.findall(doc))
        rfonts_all = rfonts_doc + "".join(RFONTS_TAG.findall(sty))
        for m in FONT_ATTR.finditer(rfonts_all):
            v = m.group(1).lower()
            if any(b in v for b in BANNED_FONTS): banned.add(m.group(1))
        for m in EA.finditer(rfonts_doc):
            v = m.group(1).strip()
            if v and v not in ALLOWED_EA: bad_ea.add(v)
    except Exception: pass
    return banned, bad_ea

def check_fonts(p: Path):
    # 权威判定：优先查装配前的【纯内容渲染稿】（输出/rendered/<同名>），它只含我方内容、
    # 不含壳字体，严格检查、不做任何扣减——这样即便我方误用了与壳相同的字体也能查出。
    # 修复(Codex审计 P1)：旧版对装配成品做"字体名集合相减"会把我方真实违规连同壳字体一起掩盖。
    rendered = TMPL_DIR / "rendered" / p.name
    if rendered.exists():
        return _raw_font_sets(rendered)
    # 回退（无渲染稿时）：查装配成品，对壳（输入/<同名>）自带字体做 grandfather，避免壳主题西文/
    # 壳标题黑体把整章判红。此路径较弱（名集合相减），仅在拿不到纯内容稿时使用。
    banned, bad_ea = _raw_font_sets(p)
    shell = INPUT_DIR / p.name
    try:
        if shell.exists() and shell.resolve() != p.resolve():
            s_banned, s_bad_ea = _raw_font_sets(shell)
            banned = banned - s_banned
            bad_ea = bad_ea - s_bad_ea
    except Exception: pass
    return banned, bad_ea

def count_embedded_images(p: Path) -> int:
    try:
        with zipfile.ZipFile(p) as z:
            doc = z.read("word/document.xml").decode("utf-8", "ignore")
        return len(BLIP.findall(doc))
    except Exception:
        return 0

def ref_chars(refs):
    total = 0
    for rf in refs:
        p = REF_DIR / rf
        if not p.exists(): continue
        try:
            d = Document(str(p))
            total += sum(cjk(par.text) for par in d.paragraphs if par.text.strip())
        except Exception: pass
    return total

def main():
    ap = argparse.ArgumentParser(description="通用标书验收（配置驱动，只读不改文件）")
    ap.add_argument("--final", action="store_true", help="终稿门禁：图片占位等交付风险升为阻断错误")
    args = ap.parse_args()

    errors, warnings, passed = [], [], []
    exemptions_used: list[str] = []
    from check_template_format import check as check_template_format
    for problem in check_template_format(ROOT, final=args.final):
        (errors if args.final else warnings).append(f"【框架 Word 格式】{problem}")
    if requires_outline_refinement(CFG):
        refined = check_refined_outline(ROOT)
        level, msg = classify_refined_outline(refined.passed, refined.errors, strict=args.final)
        if msg:
            (errors if level == "ERROR" else warnings).append(msg)
        else:
            passed.append(f"✅ 大纲深化 — 方法应用闭环单元{refined.unit_count}个")
        coverage = check_refined_draft_coverage(ROOT)
        level, msg = classify_refined_draft_coverage(coverage.passed, coverage.missing, strict=args.final)
        if msg:
            (errors if level == "ERROR" else warnings).append(msg)
        wlevel, wmsg = classify_coverage_missing_draft(coverage.warnings, strict=args.final)
        if wmsg:
            (errors if wlevel == "ERROR" else warnings).append(wmsg)
        if not msg and not wmsg:
            passed.append(f"✅ 深化大纲正文覆盖 — {coverage.checked}个章内小节")
    for prefix, c in CFG["章节"].items():
        label = f"{c['标题']}({c.get('评分','?')}分) ({c['out']})"
        fpath = TMPL_DIR / c["out"]
        if not fpath.exists():
            level, msg = classify_missing_output(label, strict=args.final)
            (errors if level == "ERROR" else warnings).append(msg); continue
        try: doc = Document(str(fpath))
        except Exception as e:
            errors.append(f"【读取失败】{label} — {e}"); continue

        # 表格行也算正文：索引表/偏离表这类章节内容几乎全在表里，只读段落会误判"空模板/缺关键词"。
        table_rows = ["　".join(c.text.strip() for c in row.cells)
                      for t in doc.tables for row in t.rows]
        all_text = "\n".join([p.text for p in doc.paragraphs] + table_rows)
        para_count = sum(1 for s in [p.text for p in doc.paragraphs] + table_rows
                         if s.strip() and len(s.strip()) > 5)
        cjk_count = cjk("\n".join(p.text for p in doc.paragraphs))

        # 空模板 = 还没开始写，属待办提示而非错误（硬错误只针对"已写但有问题"的章节）
        if (PLACEHOLDER_MARKER in all_text and para_count < 5) or para_count < 3:
            level, msg = classify_missing_output(label, strict=args.final, reason="仍为空模板/未填写")
            (errors if level == "ERROR" else warnings).append(msg); continue

        missing_kw = [kw for kw in c.get("关键词", []) if kw not in all_text]
        if missing_kw: warnings.append(f"【缺关键词】{label} — {missing_kw}")

        # 强制写厚·覆盖：采购需求列出的"功能模块/子功能"必须逐一在标书中成节出现（缺=漏项）
        need_func = c.get("必备功能清单", [])
        missing_func = [fn for fn in need_func if fn not in all_text]
        if missing_func:
            msg = f"【缺功能项】{label} — 采购需求要求但标书未体现: {missing_func}（每个功能模块/子功能须各自成节展开）"
            (errors if args.final else warnings).append(msg)

        # 强制写厚·深度：每个已出现的功能项，其小节正文须达最低字数，否则判"过薄"（对标成品颗粒度）
        present_func = [fn for fn in need_func if fn not in missing_func]
        if present_func:
            thin_min = c.get("功能项最低字数", 180)
            segs, cur_h, cur_body = {}, None, []
            for p in doc.paragraphs:
                sty = (p.style.name or "") if p.style else ""
                if sty.startswith("Heading") or sty.startswith("标题"):
                    if cur_h is not None:
                        segs[cur_h] = cjk("".join(cur_body))
                    cur_h, cur_body = p.text.strip(), []
                else:
                    cur_body.append(p.text)
            if cur_h is not None:
                segs[cur_h] = cjk("".join(cur_body))
            thin = [fn for fn in present_func if segs.get(fn, 0) < thin_min]
            if thin:
                msg = f"【功能项过薄】{label} — 以下子功能正文不足{thin_min}字、未达实现级颗粒度: {thin}"
                warnings.append(msg)

        # 点对点"招标要求："段是招标原文逐字摘录（insert_point_to_point 同一标签），不算我方元话语。
        own_text = "\n".join(s for s in all_text.split("\n") if not s.strip().startswith("招标要求："))
        hit_forbidden = sorted({w for w in FORBIDDEN if w in own_text})
        if hit_forbidden:
            warnings.append(f"【提示·非报告式用语】{label} — 正文含元话语: {hit_forbidden}（建议改为正面书面陈述）")

        # 组织称谓禁用语（硬）：我方正文不得出现"…指导委员会"，统一"项目领导小组"；"招标要求："原文摘录豁免（同上）
        hit_org = find_banned_org_terms(own_text)
        if hit_org:
            (errors if args.final else warnings).append(
                f"【禁用称谓】{label} — 正文出现 {hit_org[:5]}（统一改为“项目领导小组”）")

        # 政治敏感/口号化/非书面比喻（硬）：如"三权分立"→"三员分离/不相容岗位分离"
        hit_sen = find_sensitive(own_text)
        if hit_sen:
            (errors if args.final else warnings).append(
                f"【敏感/口号化用语】{label} — 正文出现 {hit_sen[:6]}（改为：" + "；".join(f"{w}→{SENSITIVE_TERMS[w]}" for w in hit_sen[:6]) + "）")

        hit_leak = sorted({w for w in LEAK_WORDS if w in own_text})  # 只查我方应答，排除"招标要求："原文摘录
        if hit_leak:
            errors.append(f"【成品串味】{label} — 正文出现参考标书特有、本招标没有的概念/品牌: {hit_leak}（内容防火墙：招标为唯一内容源，成品只参考格式，删掉这些）")

        # 重复引出句：同段两次"如下表/如下图"（综合写法叠加易产生"…如下表。…如下表所示。"），层次粗略会被扣"内容不足"
        dup_lead = [p.text.strip()[-40:] for p in doc.paragraphs
                    if p.text.count("如下表") >= 2 or p.text.count("如下图") >= 2]
        if dup_lead:
            warnings.append(
                f"【提示·重复引出句】{label} — {len(dup_lead)} 处同段重复'如下表/如下图'（删冗余、留一句）：{dup_lead[:3]}")

        # 评分项显式点题：每个评分子项应作为小节标题出现，让评委一眼看到响应
        miss_title = []
        title_cfg = c.get("评分项标题", [])
        if title_cfg:
            heads = [p.text.strip() for p in doc.paragraphs
                     if p.style and ("Heading" in p.style.name or "标题" in p.style.name)]
            miss_title = [t for t in title_cfg if not any(t in h for h in heads)]
            if miss_title:
                errors.append(f"【评分项未点题】{label} — 缺少小节标题: {miss_title}（应以评分项原话作显式标题、并按其评分要求写详实）")

        banned, bad_ea = check_fonts(fpath)
        if banned: errors.append(f"【违禁字体】{label} — {banned}")
        if bad_ea: errors.append(f"【中文未落宋体】{label} — eastAsia异常: {bad_ea}（须修 FONT_BODY）")

        # 详实度（仅作"提示"，不阻断。真正质量闸=评标专家定性评审：功能拆解细度/叙述详实/业务依托）
        if para_count < c.get("min_para", 0):
            warnings.append(f"【提示·内容偏少】{label} — 实质段落 {para_count}（参考≥{c['min_para']}）")
        if cjk_count < c.get("min_chars", 0):
            warnings.append(f"【提示·字数】{label} — 中文 {cjk_count}（参考≥{c['min_chars']}）")
        image_placeholders = [p.text for p in doc.paragraphs if "[IMAGE:" in p.text]
        embedded_images = count_embedded_images(fpath)
        total_images = embedded_images + len(image_placeholders)
        # 图量预算是质量提示；实际缺图/占位仍由后续交付检查处理。
        derived_floor = round(cjk_count / 10000 * 10)
        is_full_tech = bool(c.get("完整技术标") or c.get("评分", 0) >= 40)
        floor = max(c.get("min_img", 0), derived_floor, 45 if is_full_tech else 0)
        if floor and total_images < floor:
            entry = f"【提示·配图预算】{label} — 当前 {total_images} 张 < 参考下限 {floor}（config {c.get('min_img',0)}/每万字基线 {derived_floor}{'/完整技术标参考45' if is_full_tech else ''}）"
            warnings.append(entry)
        allow_image_placeholders = bool(CFG.get("允许图片提示词占位") or c.get("允许图片提示词占位"))
        level, msg = classify_image_placeholders(
            label,
            len(image_placeholders),
            strict=args.final,
            allowed=allow_image_placeholders,
        )
        if msg:
            (errors if level == "ERROR" else warnings).append(msg)
        if c.get("min_func", 0):
            fc = sum(1 for p in doc.paragraphs if FUNC_ITEM_RE.match(p.text))
            if fc < c["min_func"]:
                warnings.append(f"【提示·拆解】{label} — 功能/要点条目 {fc}（参考≥{c['min_func']}）")

        # 对标达成比（仅提示，供"叙述是否详实/颗粒度是否对齐成品"的人工判断参考）
        rc = ref_chars(c.get("参考成品", []))
        if rc:
            warnings.append(f"【提示·对标】{label} — 中文字数为参考成品的 {cjk_count/rc*100:.0f}%（按映射表对齐功能要求颗粒度，由评标专家定性判定）")

        # 阻断：字体 / 点题 / 元话语。详实度/对标/关键词为提示，交评标专家把关。
        ok = (not missing_kw and not banned and not bad_ea
              and not miss_title and para_count >= c.get("min_para", 0))
        if ok: passed.append(f"✅ {label} — 段落{para_count} 字{cjk_count} 图{total_images}")

    # V3 唯一成稿审查记录：一次 completed=true 即可；不做 SHA 复核、逐问题
    # 关闭证据或修订后的第二轮语义审查。既有整章记录由脚本作为迁移兼容接受。
    import subprocess
    er_script = Path(__file__).parent / "check_editorial_review.py"
    if DRAFT_DIR.exists() and er_script.exists():
        res = subprocess.run([sys.executable, str(er_script)] + (["--final"] if args.final else []),
                             capture_output=True, text=True)
        lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
        bad = [ln for ln in lines if ln.startswith(("❌", "⚠️"))]
        if res.returncode != 0:
            errors.append("【成稿审查未闭合】" + ("；".join(b[:120] for b in bad[:3]) or "completed=false 或存在待处理问题"))
        elif bad:
            warnings.append("【提示·成稿审查】" + "；".join(b[:120] for b in bad[:3]))

    # V3 mechanical contract checker is optional during migration. Its own
    # execution failure is never silently treated as a pass.
    try:
        from check_bid_contract import check_project
    except ImportError:
        check_project = None
    if DRAFT_DIR.exists() and check_project is not None:
        try:
            findings = check_project(ROOT)
        except Exception as exc:
            findings = [type("Finding", (), {"level": "ERROR", "message": f"执行异常：{exc}"})()]
        for finding in findings:
            level = getattr(finding, "level", "ERROR")
            message = getattr(finding, "message", str(finding))
            entry = f"【投标契约检查·{level}】{message}"
            if level == "ERROR" and args.final:
                errors.append(entry)
            else:
                warnings.append(entry)
    # 有效厚度闸（提级）：把 check_effective_thickness 接进终审，堵"漏跑"。
    # 预研究类（config 标书等于预研究=true）加 --preresearch 查专题结构深度+关键小节。
    import subprocess
    thick_script = Path(__file__).parent / "check_effective_thickness.py"
    # 引子段（标题后首段）：书面、概括、约100字；过短/口语 常规WARN，--final ERROR
    if DRAFT_DIR.exists():
        try:
            from check_lead_paragraphs import check as _lead_check, blocking as _lead_block
            for md in sorted(DRAFT_DIR.glob("*.md")):
                for ln, head, why in _lead_block(_lead_check(md.read_text(encoding="utf-8"))):
                    (errors if args.final else warnings).append(f"【引子段不合格】{md.name}:{ln} {head} — {why}")
        except ImportError:
            warnings.append("【提示·引子段】check_lead_paragraphs 不可用")
    if DRAFT_DIR.exists() and thick_script.exists():
        cet_args = [sys.executable, str(thick_script), "--strict"]
        if CFG.get("标书等于预研究"):
            cet_args.append("--preresearch")
        cet_args += [str(p) for p in sorted(DRAFT_DIR.glob("*.md"))]
        res = subprocess.run(cet_args, capture_output=True, text=True)
        if res.returncode != 0:
            bad = [ln.strip() for ln in res.stdout.splitlines() if "❌" in ln]
            summary = "；".join(bad[:6]) or "颗粒度/专题结构深度不达标"
            tag = "--preresearch" if CFG.get("标书等于预研究") else ""
            entry = (f"【有效厚度不达标】草稿颗粒度/专题结构未达标"
                     f"（详见 check_effective_thickness --strict {tag}）：{summary}")
            # 用户确认保留既有厚度硬线：核心叶子均值≥2段/300字、薄叶占比≤65%。
            # 阈值真源仍为 check_effective_thickness，不能用知识库画像自动抬高。
            (errors if args.final else warnings).append(entry)

    # 公式三道闸（提级·理顺）：原来只接了「健全性」一道，查的是**内容层**
    # （量纲/符号/记号），它假定 LaTeX 本身完整、正文数字本身可信——这两条假定
    # 都被实测打破过：控制字符残骸（`\\begin{cases}` 被写入路径吃成 `\x08egin{cases}`）
    # 一路带进 Word 变成肉眼可见的 `begincases`；表里的数按公式复算对不上。
    # 2026-09-07 三个 harness 的公式件抽成共用模块 formula_kit 后，语法层与数值层
    # 各有现成判据，此处一并接进终审，不再让它们停在"建了没入口"。
    #   健全性 check_formula_sanity           非零即不达标（同原口径，未收紧也未放松）
    #   语法   check_formula_syntax           退 2（语法残骸/环境不配对）即不达标；
    #                                         退 1（分段覆盖、未知命令）仅提示
    #   数值   check_numeric_consistency      退 2（数字与公式对不上）即不达标；
    #                                         无台账退 0，不算不达标（多数项目无需登记）
    # 无公式的草稿三道都自然通过；故对服务类无副作用。
    draft_mds = [str(p) for p in sorted(DRAFT_DIR.glob("*.md"))] if DRAFT_DIR.exists() else []
    fml_script = Path(__file__).parent / "check_formula_sanity.py"
    if draft_mds and fml_script.exists():
        res = subprocess.run([sys.executable, str(fml_script), *draft_mds],
                             capture_output=True, text=True)
        if res.returncode != 0:
            # 新版报告按判据分组打印「[级别·code] N 处」，明细在其下的 · 行。
            # 摘要取分组头（哪类错、几处），比截断某一条明细更有用。
            heads = re.findall(r"\[(?:阻断|提示)·([a-z_]+)\]\s*(\d+)\s*处", res.stdout)
            summary = ("；".join(f"{c} {n} 处" for c, n in heads[:5])
                       or "；".join(ln.strip()[:40] for ln in res.stdout.splitlines()
                                    if ln.strip().startswith("·"))[:120]
                       or "公式变量/量纲未通过")
            entry = f"【公式健全性提示】未定义符号/两记号/量纲错（详见 check_formula_sanity）：{summary}"
            # Semantic findings are advisory in V3. A genuine checker/runtime
            # failure remains blocking so an unexecuted check cannot look green.
            execution_failure = any(k in res.stdout for k in ("执行错误", "无法读取", "Traceback", "异常"))
            (errors if (args.final and execution_failure) else warnings).append(entry)

    syn_script = Path(__file__).parent / "check_formula_syntax.py"
    if draft_mds and syn_script.exists():
        # --no-delegate：符号一致性与量纲由上面的 sanity 单独跑过了，语法闸再委托一遍
        # 只会把同一批问题报两次（共用模块默认委托是给"只挂一道钩子"的场景用的）。
        res = subprocess.run([sys.executable, str(syn_script), "--no-delegate", *draft_mds],
                             capture_output=True, text=True)
        if res.returncode == 2:
            bad = [ln.strip() for ln in res.stdout.splitlines() if ln.strip().startswith("问题描述")]
            summary = "；".join(b.split(":", 1)[-1].strip()[:50] for b in bad[:4]) or "公式语法残骸/环境不配对"
            entry = (f"【公式语法残骸】LaTeX 不完整会被 Word 吞成 `begincases` 这类字样"
                     f"（详见 check_formula_syntax，可加 --fix 自动修控制字符残骸）：{summary}")
            (errors if args.final else warnings).append(entry)
        elif res.returncode == 1:
            bad = [ln.strip() for ln in res.stdout.splitlines() if ln.strip().startswith("问题描述")]
            warnings.append(f"【提示·公式语法】分段覆盖/未知命令 {len(bad)} 项（详见 check_formula_syntax）")

    num_script = Path(__file__).parent / "check_numeric_consistency.py"
    if draft_mds and num_script.exists():
        res = subprocess.run([sys.executable, str(num_script), *draft_mds],
                             capture_output=True, text=True)
        if res.returncode == 2:
            bad = [ln.strip("- ").strip() for ln in res.stdout.splitlines() if ln.strip().startswith("- ")]
            summary = "；".join(b[:60] for b in bad[:4]) or "正文数字与公式复算对不上"
            entry = (f"【数值复算不达标】正文/表格里的数字按正文公式算不出来——"
                     f"评标专家按一下计算器就会发现（详见 check_numeric_consistency）：{summary}")
            (errors if args.final else warnings).append(entry)

    # 合规闸（重构路径A·止血）：有 config/项目约束.json 时，禁止项违规始终阻断、进度/技术栈缺失升警。
    # 禁AI平台却写了智能体、进度没照规范书——这类合规硬伤在此堵住。
    comp_script = Path(__file__).parent / "check_compliance.py"
    if (ROOT / "config" / "项目约束.json").exists() and comp_script.exists():
        res = subprocess.run([sys.executable, str(comp_script)] + (["--final"] if args.final else []),
                             capture_output=True, text=True)
        out = res.stdout.splitlines()
        # 禁止项违规：恒阻断
        for f in [ln.strip() for ln in out if "【禁止项违规】" in ln]:
            errors.append(f"【合规·禁止项违规】{f.split('】',1)[-1][:120]}")
        # 进度/技术栈/硬指标/需人工：过程期为警告，--final 升阻断（对齐 check_compliance --final 的返回码语义）
        soft = [ln.strip() for ln in out if any(k in ln for k in ("进度", "强制技术栈", "硬指标")) and "：" in ln and "违规" not in ln]
        manual_ln = next((ln.strip() for ln in out if "需人工核对的禁止项" in ln), "")
        if manual_ln:
            soft.append(manual_ln)
        for w in soft[:8]:
            (errors if args.final else warnings).append(f"【合规·提示】{w[:120]}")
        # 兜底：check_compliance 返回 2 但上面没抓到具体行时，也据返回码给一条
        if res.returncode == 2 and not any("合规" in e for e in errors) and args.final:
            errors.append("【合规·未通过】check_compliance --final 返回阻断（详见 lib/scripts/check_compliance.py 输出）")

    # 业务应用表覆盖（P1-5 直连·免手抄）：读结构化 需求清单.json，按【全草稿语料】聚合核
    # 每个功能项/功能子项是否在标书出现——子功能不再依赖手抄进 必备功能清单，漏项即报。
    req_json = ROOT / "config" / "需求清单.json"
    if req_json.exists() and DRAFT_DIR.exists():
        try:
            reqs = json.loads(req_json.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            reqs = []
        corpus = "\n".join(p.read_text(encoding="utf-8") for p in sorted(DRAFT_DIR.glob("*.md")))
        if corpus and reqs:
            miss_fi = [r["module"] for r in reqs if r.get("module") and r["module"] not in corpus]
            miss_fzi = [s["name"] for r in reqs for s in r.get("功能子项", [])
                        if s.get("name") and s["name"] not in corpus]
            if miss_fi:
                (errors if args.final else warnings).append(
                    f"【缺功能项】业务应用表功能项未在标书出现: {miss_fi[:8]}（详细方案须逐项成节）")
            if miss_fzi:
                (errors if args.final else warnings).append(
                    f"【缺功能子项】业务应用表功能子项未在标书出现 {len(miss_fzi)} 项: {miss_fzi[:8]}（须逐一展开）")

    # 成本边界闸（assets/contracts/成本边界原则.md）：招标未要求的加人承诺/公式过程期警告、--final 阻断；
    # 自设 100% 与待填留白只提示。人工复核清单用 check_draft_scope.py --commitments 输出。
    if DRAFT_DIR.exists():
        import check_draft_scope as _cds
        _cfg = DRAFT_DIR.parent / "config"
        _corpus = _cds.load_tender_corpus(_cfg)
        _allow = _cds._cfg_flag(_cfg, "允许公式")
        _hard, _soft = {}, {}
        for md in sorted(DRAFT_DIR.glob("*.md")):
            for it in _cds.check_overcommit(md.read_text(encoding="utf-8"), _corpus, _allow):
                bucket = _hard if it.level == "ERROR" else _soft
                bucket[it.code] = bucket.get(it.code, 0) + 1
        if _hard:
            (errors if args.final else warnings).append(
                "【成本边界】招标未要求的承诺：" + "、".join(f"{k}×{v}" for k, v in _hard.items())
                + "（check_draft_scope 逐条定位；规则见 assets/contracts/成本边界原则.md）")
        if _soft:
            warnings.append("【成本边界·提示】" + "、".join(f"{k}×{v}" for k, v in _soft.items())
                            + "（逐条确认；交付前留白须填实）")

    # 配图缺口闸（提级·理顺孤儿闸）：既有 check_figure_coverage 原只在 skill 各阶段口头调、
    # 未进验收入口。此处接进终审——逐草稿盘"无图无表"的子功能，过程期警告、--final 升阻断，
    # 治"配图闸建了却漏跑"。图数下限可由 config 的『配图图数下限』给（缺省 0=只盘缺口）。
    fig_script = Path(__file__).parent / "check_figure_coverage.py"
    if DRAFT_DIR.exists() and fig_script.exists():
        floor = int(CFG.get("配图图数下限", 0) or 0)
        fig_gaps = 0
        for md in sorted(DRAFT_DIR.glob("*.md")):
            fa = [sys.executable, str(fig_script), str(md), "--strict"]
            if floor:
                fa += ["--min-images", str(floor)]
            res = subprocess.run(fa, capture_output=True, text=True)
            exemptions_used.extend(parse_exemptions(res.stdout, md.name))
            if res.returncode != 0:
                m = re.search(r"存在\s*(\d+)\s*项缺口", res.stdout)
                fig_gaps += int(m.group(1)) if m else 1
        if fig_gaps:
            entry = (f"【配图缺口】{fig_gaps} 个子功能无图无表"
                     f"（详见 check_figure_coverage --strict；实况/流程/示意任配一种，或书面豁免）")
            (errors if args.final else warnings).append(entry)

    # 版式邻接闸：图表粘连 + 承诺书/声明函 1×1 框线（check_layout_adjacency，--final 阻断）
    try:
        from check_layout_adjacency import check_docx as _layout_check
        for f in sorted(TMPL_DIR.glob("*_技术_*.docx")) if TMPL_DIR.exists() else []:
            stuck, unboxed = _layout_check(str(f))
            if stuck:
                (errors if args.final else warnings).append(
                    f"【图表粘连】{f.name} — {len(stuck)} 处：{stuck[:3]}（图表之间补一句正文承接）")
            if unboxed:
                (errors if args.final else warnings).append(
                    f"【承诺书未加框】{f.name} — {unboxed[:5]}（承诺书/声明函内容须在 1×1 框线表内）")
    except Exception as e:   # 闸自身故障不得静默
        (errors if args.final else warnings).append(f"【版式邻接闸异常】{e}")

    # 跨域真截闸（提级·理顺孤儿闸）：既有 check_domain_scope 只在 skill 里口头调。接进终审——
    # 草稿引用了注册域外的品牌/公共真截即判（新课题必须走生成图），过程期警告、--final 阻断。
    dom_script = Path(__file__).parent / "check_domain_scope.py"
    if DRAFT_DIR.exists() and dom_script.exists():
        res = subprocess.run([sys.executable, str(dom_script)], capture_output=True, text=True)
        if res.returncode == 1:
            bad = [ln.strip() for ln in res.stdout.splitlines() if "❌" in ln or "跨域" in ln]
            summary = "；".join(b[:60] for b in bad[:4]) or "草稿引用了注册域外真截（新课题须走生成图）"
            (errors if args.final else warnings).append(f"【跨域真截】{summary}")

    # 编号自洽闸（提级·理顺孤儿闸）：check_heading_numbering 读装配好的 输出/*.docx，
    # 校验层级派生编号的自洽（跳号/层级错位）。自洽性错误 → 过程期警告、--final 阻断。
    hn_script = Path(__file__).parent / "check_heading_numbering.py"
    if TMPL_DIR.exists() and hn_script.exists() and any(TMPL_DIR.glob("*.docx")):
        res = subprocess.run([sys.executable, str(hn_script)], capture_output=True, text=True)
        if res.returncode == 1:
            bad = [ln.strip() for ln in res.stdout.splitlines() if any(k in ln for k in ("跳号", "层级错位", "子号未从"))]
            summary = "；".join(b[:50] for b in bad[:5]) or "标题派生编号自洽性未通过"
            (errors if args.final else warnings).append(f"【编号自洽】{summary}（详见 check_heading_numbering）")

    # 表头一行率闸（提级·理顺孤儿闸）：check_table_headers 审 generate_docx.js 渲染的技术章 docx，
    # 表头一行率 <阈值 → 过程期警告、--final 阻断（只审我方技术章，不含框架商务表单）。
    th_script = Path(__file__).parent / "check_table_headers.py"
    tech_docx = [p for p in sorted(TMPL_DIR.glob("*技术*.docx"))] if TMPL_DIR.exists() else []
    if th_script.exists() and tech_docx:
        res = subprocess.run([sys.executable, str(th_script), *[str(p) for p in tech_docx]],
                             capture_output=True, text=True)
        if res.returncode == 1:
            bad = [ln.strip() for ln in res.stdout.splitlines() if "❌" in ln or "一行率" in ln]
            summary = "；".join(b[:60] for b in bad[:3]) or "技术章表头一行率未达阈值"
            (errors if args.final else warnings).append(f"【表头一行率】{summary}")

    # 图前说明段闸（提级·理顺孤儿闸）：check_visual_anchors 结构硬闸——图前须有引出说明段
    # （不许图紧跟标题、图组间无承上正文）。有缺 → 过程期警告、--final 阻断。
    va_script = Path(__file__).parent / "check_visual_anchors.py"
    if DRAFT_DIR.exists() and va_script.exists():
        mds = [str(p) for p in sorted(DRAFT_DIR.glob("*.md"))]
        if mds:
            res = subprocess.run([sys.executable, str(va_script), *mds], capture_output=True, text=True)
            if res.returncode == 2:
                bad = [ln.strip() for ln in res.stdout.splitlines() if "图" in ln and ("紧跟" in ln or "无" in ln or "缺" in ln)]
                summary = "；".join(b[:50] for b in bad[:4]) or "存在图前无引出说明段的结构缺陷"
                (errors if args.final else warnings).append(f"【图前说明段】{summary}（详见 check_visual_anchors）")

    # 装配完整性闸（提级·理顺孤儿闸）：check_assembly 对账整本↔分章（缺章/字数缩水/丢图）。
    # 无整本 docx 时该脚本报"不存在"→此处视为 no-op 跳过；有整本且有缺口 → 警告/--final 阻断。
    asm_script = Path(__file__).parent / "check_assembly.py"
    if asm_script.exists():
        res = subprocess.run([sys.executable, str(asm_script)], capture_output=True, text=True)
        if res.returncode == 2 and "不存在" not in res.stdout:
            bad = [ln.strip() for ln in res.stdout.splitlines()
                   if any(k in ln for k in ("缺章", "字数缩水", "丢图", "悬空样式"))]
            summary = "；".join(b[:60] for b in bad[:4]) or "整本与分章装配存在完整性缺口"
            (errors if args.final else warnings).append(f"【装配完整性】{summary}")

    print(f"\n{'='*60}\n标书技术投标文件验收报告（配置驱动）\n{'='*60}\n")
    if passed:
        print("通过："); [print(f"  {p}") for p in passed]
    if warnings:
        print("\n⚠️  警告（建议修复）："); [print(f"  {w}") for w in warnings]
    if errors:
        print("\n❌ 错误（必须修复）："); [print(f"  {e}") for e in errors]
    if exemptions_used:
        print(f"\n📝 {EXEMPT_HEADER}：以下小节按项目配置书面豁免未配图，请人工确认理由成立：")
        [print(f"  · {x}") for x in exemptions_used]
    print(f"\n{'='*60}")
    print(f"汇总：{len(CFG['章节'])}章，{len(passed)}通过，{len(warnings)}警告，{len(errors)}错误")
    print(f"{'='*60}\n")
    sys.exit(2 if errors else 0)

if __name__ == "__main__":
    main()
