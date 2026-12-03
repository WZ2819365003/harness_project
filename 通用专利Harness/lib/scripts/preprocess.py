#!/usr/bin/env python3
"""资料预处理：docx/pptx/pdf/txt → 纯文本；图片 → 素材库索引。

产物：
  inputs/_text/<名>.txt   —— 供撰写子代理引用的纯文本切片
  素材库/索引.md          —— 图片清单（文件名 / 相对路径 / 语义描述待填）

语义描述留空由执行者填——「这张图对哪个支柱、哪个小节」是判断活，脚本不猜。
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa: E402

TEXT_EXT = {".txt", ".md", ".csv", ".json"}
DOCX_EXT = {".docx"}
PPTX_EXT = {".pptx"}
PDF_EXT = {".pdf"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}

INDEX_HEADER = """# 素材库索引

> 语义描述由执行者填写：这张图能证明哪个支柱、适合放第 6 章哪一节。
> 实施例配图优先用语义**完全对口**的真实截图，近似不算对口；同一张图全稿只用一次。

| 文件名 | 相对路径 | 语义描述 |
|---|---|---|
"""


def _docx_text(path: Path) -> str:
    from docx import Document

    doc = Document(str(path))
    parts = [p.text for p in doc.paragraphs]
    for t in doc.tables:
        for row in t.rows:
            parts.extend(c.text for c in row.cells)
    return "\n".join(x for x in parts if x and x.strip())


def _pptx_text(path: Path) -> str:
    """提取 pptx 的文字与表格。方案类 PPT 常是交底书的主要素材来源，
    此前 preprocess 只认 docx/pdf/txt，pptx 会被整份记入跳过清单。"""
    from pptx import Presentation

    prs = Presentation(str(path))
    parts = []
    for i, slide in enumerate(prs.slides, 1):
        buf = []
        for sh in slide.shapes:
            if sh.has_text_frame and sh.text_frame.text.strip():
                buf.append(sh.text_frame.text.strip())
            if getattr(sh, "has_table", False) and sh.has_table:
                for row in sh.table.rows:
                    buf.append(" | ".join(c.text.strip() for c in row.cells))
        if buf:
            parts.append(f"───── 第 {i} 页 ─────\n" + "\n".join(buf))
    return "\n\n".join(parts)


def _pdf_text(path: Path) -> str:
    try:
        out = subprocess.run(
            ["pdftotext", "-layout", str(path), "-"],
            capture_output=True,
            timeout=120,
        )
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.decode("utf-8", errors="replace")
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    try:
        from pypdf import PdfReader

        return "\n".join((pg.extract_text() or "") for pg in PdfReader(str(path)).pages)
    except Exception:
        return ""


def _plain_text(path: Path) -> str:
    for enc in ("utf-8", "gb18030"):
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
    return ""


def run(project_dir: Path | str | None = None) -> dict:
    proj = Path(project_dir) if project_dir else DATA_ROOT
    inputs = proj / "inputs"
    out_dir = inputs / "_text"
    lib_dir = proj / "素材库"
    out_dir.mkdir(parents=True, exist_ok=True)
    lib_dir.mkdir(parents=True, exist_ok=True)

    res: dict[str, list[str]] = {"文本": [], "图片": [], "跳过": []}
    if not inputs.is_dir():
        return res

    for f in sorted(inputs.rglob("*")):
        if not f.is_file() or "_text" in f.parts:
            continue
        ext = f.suffix.lower()
        rel = f.relative_to(inputs).as_posix()
        if ext in IMAGE_EXT:
            res["图片"].append(rel)
            continue
        if ext in TEXT_EXT:
            text = _plain_text(f)
        elif ext in DOCX_EXT:
            text = _docx_text(f)
        elif ext in PPTX_EXT:
            text = _pptx_text(f)
        elif ext in PDF_EXT:
            text = _pdf_text(f)
        else:
            res["跳过"].append(rel)
            continue
        if not text.strip():
            res["跳过"].append(rel)
            continue
        safe = re.sub(r"[/\\]", "_", rel.rsplit(".", 1)[0]) + ".txt"
        (out_dir / safe).write_text(text, encoding="utf-8")
        res["文本"].append(rel)

    _write_index(lib_dir, res["图片"])
    return res


def _write_index(lib_dir: Path, images: list[str]) -> None:
    """写素材库索引；已有描述的行保留（幂等，不覆盖人工填的语义描述）。"""
    idx = lib_dir / "索引.md"
    existing: dict[str, str] = {}
    if idx.exists():
        for line in idx.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]*?)\s*\|$", line)
            if m and m.group(1) not in ("文件名", "---"):
                existing[m.group(2)] = m.group(3)

    rows = []
    for rel in images:
        path = f"inputs/{rel}"
        rows.append(f"| {Path(rel).name} | {path} | {existing.get(path, '')} |")
    idx.write_text(INDEX_HEADER + "\n".join(rows) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="资料预处理")
    ap.add_argument("--project", default=None)
    a = ap.parse_args(argv)
    res = run(a.project)
    print(f"✅ 文本 {len(res['文本'])} 份 → inputs/_text/")
    print(f"✅ 图片 {len(res['图片'])} 张 → 素材库/索引.md（语义描述待填）")
    if res["跳过"]:
        print(f"⚠️  跳过 {len(res['跳过'])} 份无法解析: {', '.join(res['跳过'][:5])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
