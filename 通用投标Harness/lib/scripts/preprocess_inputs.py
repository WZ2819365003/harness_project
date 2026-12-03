#!/usr/bin/env python3
"""将 输入/ 中的原始材料归档到 inputs/ 子目录，供后续 Agent 与脚本统一读取。

用法:
  python3 lib/scripts/preprocess_inputs.py              # 复制归档（默认）
  python3 lib/scripts/preprocess_inputs.py --dry-run    # 仅预览归类结果
  python3 lib/scripts/preprocess_inputs.py --move       # 归档后从 输入/ 移走源文件
  python3 lib/scripts/preprocess_inputs.py --clean      # 归档前清空 inputs/ 下已有 docx/pdf

归类优先级:
  1. 输入/归类指引.json 手工指定（最高）
  2. 文件名关键词
  3. docx 正文抽样（评标办法→招标；技术偏差表→模板；规范条款→规范书）

产出:
  inputs/归档清单.json — Agent 与 init_from_inputs 可读
  inputs/归档报告.md   — 人工核对
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import sys as _s; _s.path.insert(0, str(Path(__file__).resolve().parent)); from _paths import DATA_ROOT as ROOT, HARNESS_ROOT  # 活动项目根；框架资源用 HARNESS_ROOT
RAW_DIR = ROOT / "输入"
INPUT_DIRS = {
    "招标文件": ROOT / "inputs" / "招标文件",
    "技术规范书": ROOT / "inputs" / "技术规范书",
    "标书模板": ROOT / "inputs" / "标书模板",
    "参考标书": ROOT / "inputs" / "参考标书",
}
MANIFEST_GUIDE = RAW_DIR / "归类指引.json"
MANIFEST_OUT = ROOT / "inputs" / "归档清单.json"
REPORT_OUT = ROOT / "inputs" / "归档报告.md"

# 文件名关键词 → 类别（长词优先）
FILENAME_RULES: list[tuple[str, list[str]]] = [
    ("标书模板", ["技术框架", "框架", "技术文件", "应答文件格式", "投标文件格式", "技术标格式", "格式范本", "投标书格式", "技术部分格式"]),
    ("参考标书", ["参考标书", "中标标书", "成品标书", "历史标书", "样例标书", "中标文件", "参考文件"]),
    ("技术规范书", ["技术规范书", "技术规范", "技术要求书", "服务规范书", "服务规范", "规范书", "工作量清单", "技术需求书"]),
    ("招标文件", ["采购文件", "招标文件", "招标公告", "竞争性谈判", "谈判文件", "询价文件", "比选文件", "磋商文件", "采购公告"]),
]

CONTENT_RULES: dict[str, list[tuple[str, int]]] = {
    "标书模板": [
        ("技术偏差表", 6), ("技术部分", 4), ("投标文件格式", 5), ("应答文件", 4),
        ("（一）", 2), ("（二）", 2), ("格式范本", 4),
    ],
    "招标文件": [
        ("评标办法", 6), ("综合评分", 5), ("技术评分", 5), ("评分标准", 4),
        ("投标人须知", 4), ("采购文件", 3), ("废标", 3),
    ],
    "技术规范书": [
        ("技术规范书", 6), ("技术要求", 4), ("工作内容", 3), ("服务范围", 3),
        ("交付成果", 3), ("性能要求", 3),
    ],
    "参考标书": [
        ("我公司", 2), ("拟投入", 2), ("项目理解", 2),
    ],
}

PRIMARY_HINTS: dict[str, list[str]] = {
    "标书模板": ["技术框架", "技术文件", "应答文件格式", "投标文件格式"],
    "招标文件": ["采购文件", "招标文件"],
    "技术规范书": ["技术规范书", "规范书"],
    "参考标书": ["中标", "参考", "成品"],
}


def pick_primary(category: str, records: list[dict]) -> str | None:
    """从已归档记录中选出该类主文件（供模板解析与填充）。"""
    cands = [r for r in records if r["类别"] == category and r["状态"] in ("已归档", "预览")]
    if not cands:
        return None
    hints = PRIMARY_HINTS.get(category, [])

    def rank(r: dict) -> tuple[int, str]:
        name = r.get("文件名", "")
        score = 0
        for i, h in enumerate(hints):
            if h in name:
                score += (len(hints) - i) * 10
        return (score, name)

    best = max(cands, key=rank)
    return best.get("目标路径")


SKIP_SUFFIXES = {".sign", ".sig", ".tmp", ".ds_store"}


def extract_docx_snippet(path: Path, max_chars: int = 12000) -> str:
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
        texts = re.findall(r"<w:t[^>]*>(.*?)</w:t>", xml, re.S)
        blob = "".join(texts)
        blob = re.sub(r"<[^>]+>", "", blob)
        return blob[:max_chars]
    except Exception:
        return ""


# 招标文件强特征词：文件名像"标书模板"（如"技术文件.pdf"）但正文命中 ≥2 个特征词时，
# 按内容改判为招标文件——"技术文件"关键词把完整《招标文件》三卷本误归标书模板是
# 真实踩坑（虚拟电厂二期项目，人工订正见其 inputs/归档清单.json）。
TENDER_VETO_WORDS = ("投标人须知", "评标办法", "评标委员会", "资格审查", "招标公告", "开标")


def content_snippet(path: Path, max_chars: int | None = 12000) -> str:
    """归档默认抽样；max_chars=None供要求检测读取全文，复用同一输入读取件。"""
    suffix = path.suffix.lower()
    if suffix == ".docx":
        return extract_docx_snippet(path, max_chars)
    import subprocess
    try:
        if suffix == ".pdf" and shutil.which("pdftotext"):
            pages = ["-l", "8"] if max_chars is not None else []
            r = subprocess.run(["pdftotext", *pages, str(path), "-"],
                               capture_output=True, timeout=30)
            if r.returncode:
                return ""
            return r.stdout.decode("utf-8", "ignore")[:max_chars]
        if suffix == ".doc" and shutil.which("textutil"):
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "t.txt"
                subprocess.run(["textutil", "-convert", "txt", "-output", str(out), str(path)],
                               capture_output=True, timeout=30)
                if out.exists():
                    return out.read_text(encoding="utf-8", errors="ignore")[:max_chars]
    except Exception:
        pass
    return ""


def tender_feature_hits(text: str) -> int:
    return sum(1 for w in TENDER_VETO_WORDS if w in text)


def score_by_filename(name: str) -> dict[str, int]:
    scores = {k: 0 for k in INPUT_DIRS}
    lower = name.lower()
    for cat, keywords in FILENAME_RULES:
        for kw in keywords:
            if kw.lower() in lower or kw in name:
                scores[cat] += 3 + len(kw) // 4
    return scores


def score_by_content(text: str) -> dict[str, int]:
    scores = {k: 0 for k in INPUT_DIRS}
    if not text:
        return scores
    for cat, rules in CONTENT_RULES.items():
        for kw, w in rules:
            if kw in text:
                scores[cat] += w
    return scores


def load_manual_guide() -> dict[str, str]:
    if not MANIFEST_GUIDE.exists():
        return {}
    try:
        data = json.loads(MANIFEST_GUIDE.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"⚠️  归类指引.json 解析失败: {e}")
        return {}
    out: dict[str, str] = {}
    for key in ("files", "归类", "mapping"):
        block = data.get(key, {})
        if isinstance(block, dict):
            for fname, cat in block.items():
                if cat in INPUT_DIRS:
                    out[Path(fname).name] = cat
    return out


def classify_file(path: Path, manual: dict[str, str]) -> tuple[str, str]:
    """返回 (类别, 判定依据说明)。"""
    name = path.name
    if name in manual:
        return manual[name], "手工归类指引"

    # 附件/手册类：不自动归类，避免污染 inputs
    attachment_markers = ["指导手册", "操作手册", "分包合同", "告知函", "合同模板"]
    for m in attachment_markers:
        if m in name:
            return "未识别", f"附件类({m})，请移出输入或在归类指引中指定"

    # 文件名强规则（优先于正文）
    strong_filename = [
        ("标书模板", ["技术框架", "框架", "技术文件", "应答文件格式", "投标文件格式"]),
        ("招标文件", ["采购文件", "招标文件", "采购公告", "招标公告"]),
        ("技术规范书", ["技术规范书", "规范书", "技术要求书"]),
        ("参考标书", ["参考标书", "中标标书", "成品标书", "业绩"]),
    ]
    for cat, kws in strong_filename:
        for kw in kws:
            if kw in name:
                # 内容否决：文件名像标书模板、正文却是招标文件本体（"技术文件.pdf"式误判）
                if cat == "标书模板":
                    hits = tender_feature_hits(content_snippet(path))
                    if hits >= 2:
                        return ("招标文件",
                                f"文件名含{kw}似模板，但正文命中 {hits} 个招标文件特征词"
                                "（投标人须知/评标办法等），按内容改判——请人工复核")
                return cat, f"文件名含{kw}"

    fn_scores = score_by_filename(name)
    text = ""
    if path.suffix.lower() == ".docx":
        text = extract_docx_snippet(path)
    content_scores = score_by_content(text)

    total = {k: fn_scores[k] + content_scores[k] for k in INPUT_DIRS}
    best = max(total, key=lambda k: total[k])
    if total[best] <= 0:
        return "未识别", "无足够关键词，请写入 输入/归类指引.json"

    # 采购文件正文常夹带格式范本；仅当文件名未明示招标时，才用技术偏差表判模板
    if "技术偏差表" in text and fn_scores["招标文件"] < 3:
        return "标书模板", "正文含技术偏差表"

    parts = []
    if fn_scores[best]:
        parts.append("文件名")
    if content_scores[best]:
        parts.append("正文")
    return best, "+".join(parts) or "综合"


def collect_raw_files() -> list[Path]:
    found: list[Path] = []
    if not RAW_DIR.exists():
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        return found

    # 解压 zip 到临时目录一并扫描
    temps: list[Path] = []
    for zpath in RAW_DIR.rglob("*.zip"):
        try:
            td = Path(tempfile.mkdtemp(prefix="harness_zip_"))
            temps.append(td)
            with zipfile.ZipFile(zpath) as zf:
                zf.extractall(td)
        except Exception as e:
            print(f"⚠️  跳过 zip {zpath.name}: {e}")

    scan_roots = [RAW_DIR] + temps
    seen: set[str] = set()
    for root in scan_roots:
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            suf = p.suffix.lower()
            if suf in SKIP_SUFFIXES or suf == ".zip":
                continue
            if suf not in (".docx", ".pdf", ".doc"):
                continue
            key = f"{p.name}:{p.stat().st_size}"
            if key in seen:
                continue
            seen.add(key)
            found.append(p)

    found.sort(key=lambda x: x.name)
    return found


def ensure_input_dirs():
    for folder in INPUT_DIRS.values():
        folder.mkdir(parents=True, exist_ok=True)


def clean_inputs_docs():
    for folder in INPUT_DIRS.values():
        for p in folder.glob("*"):
            if p.suffix.lower() in (".docx", ".pdf", ".doc") and p.is_file():
                p.unlink()


def archive_one(src: Path, category: str, *, move: bool, dry_run: bool) -> Path | None:
    if category not in INPUT_DIRS:
        return None
    dest_dir = INPUT_DIRS[category]
    dest = dest_dir / src.name
    if dest.exists() and dest.resolve() == src.resolve():
        return dest
    if dry_run:
        return dest
    dest_dir.mkdir(parents=True, exist_ok=True)
    if move:
        shutil.move(str(src), str(dest))
    else:
        shutil.copy2(src, dest)
    return dest


def write_manifest(records: list[dict], *, dry_run: bool):
    payload = {
        "生成时间": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "源目录": "输入/",
        "目标目录": "inputs/",
        "说明": "Agent 与脚本只读取 inputs/；输出 Word 须基于「标书模板」主文件。",
        "主文件": {
            cat: pick_primary(cat, records)
            for cat in INPUT_DIRS
        },
        "文件": records,
        "必备检查": {
            "招标文件": any(r["类别"] == "招标文件" and r["状态"] == "已归档" for r in records),
            "技术规范书": any(r["类别"] == "技术规范书" and r["状态"] == "已归档" for r in records),
            "标书模板": any(r["类别"] == "标书模板" and r["状态"] == "已归档" for r in records),
        },
    }
    if dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    MANIFEST_OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# inputs/ 归档报告",
        "",
        f"生成时间：{payload['生成时间']}",
        "",
        "## 必备三件",
        "",
    ]
    for cat in ("招标文件", "技术规范书", "标书模板"):
        ok = "✅" if payload["必备检查"][cat] else "❌"
        primary = payload["主文件"].get(cat) or "（缺失）"
        lines.append(f"- {ok} **{cat}**：{primary}")
    lines += ["", "## 全部文件", "", "| 源文件 | 类别 | 依据 | 目标 | 状态 |", "|---|---|---|---|---|"]
    for r in records:
        lines.append(f"| {r['源路径']} | {r['类别']} | {r['依据']} | {r.get('目标路径', '-')} | {r['状态']} |")
    unclassified = [r for r in records if r["类别"] == "未识别"]
    if unclassified:
        lines += [
            "",
            "## ⚠️ 未识别文件",
            "",
            "请在 `输入/归类指引.json` 中指定，例如：",
            "",
            "```json",
            '{ "files": { "某文件.docx": "招标文件" } }',
            "```",
        ]
    REPORT_OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="将 输入/ 原始材料归档到 inputs/")
    ap.add_argument("--dry-run", action="store_true", help="仅预览，不写文件")
    ap.add_argument("--move", action="store_true", help="归档后从 输入/ 移走（默认复制）")
    ap.add_argument("--clean", action="store_true", help="归档前清空 inputs/ 下已有 docx/pdf")
    args = ap.parse_args()

    ensure_input_dirs()
    manual = load_manual_guide()
    raw_files = collect_raw_files()

    print("=" * 60)
    print("输入 → inputs 预处理")
    print("=" * 60)

    if not raw_files:
        print(f"⚠️  {RAW_DIR}/ 下未发现 .docx/.pdf（支持子目录与 .zip 内文件）")
        print(f"   请将原始材料放入 {RAW_DIR}/ 后重试")
        if not args.dry_run:
            write_manifest([], dry_run=False)
        sys.exit(1 if not args.dry_run else 0)

    if args.clean and not args.dry_run:
        clean_inputs_docs()
        print("🧹 已清空 inputs/ 下旧 docx/pdf")

    records: list[dict] = []
    for src in raw_files:
        try:
            rel = src.relative_to(ROOT)
        except ValueError:
            rel = src
        cat, reason = classify_file(src, manual)
        rec = {
            "源路径": str(rel),
            "文件名": src.name,
            "类别": cat,
            "依据": reason,
            "状态": "待处理",
        }
        if cat == "未识别":
            rec["状态"] = "未归档"
            records.append(rec)
            print(f"  ❓ {src.name} → 未识别（请写归类指引）")
            continue

        dest = archive_one(src, cat, move=args.move, dry_run=args.dry_run)
        rec["目标路径"] = str(dest.relative_to(ROOT)) if dest else None
        rec["状态"] = "已归档" if not args.dry_run else "预览"
        records.append(rec)
        verb = "→" if not args.dry_run else "⇢"
        print(f"  ✅ {src.name} {verb} {cat}/  ({reason})")

    write_manifest(records, dry_run=args.dry_run)

    if not args.dry_run:
        print(f"\n📄 清单: {MANIFEST_OUT.relative_to(ROOT)}")
        print(f"📄 报告: {REPORT_OUT.relative_to(ROOT)}")

    missing = [c for c in ("招标文件", "技术规范书", "标书模板")
               if not any(r["类别"] == c and r["状态"] in ("已归档", "预览") for r in records)]
    if missing:
        print(f"\n⚠️  必备输入仍缺: {', '.join(missing)}")
        if any(r["类别"] == "未识别" for r in records):
            print("   有未识别文件时，请编辑 输入/归类指引.json 后重跑")
        sys.exit(2)

    print("\n▶ 下一步: python3 lib/scripts/harness_start.py  或  python3 lib/scripts/init_from_inputs.py --detect --write-project")


if __name__ == "__main__":
    main()
