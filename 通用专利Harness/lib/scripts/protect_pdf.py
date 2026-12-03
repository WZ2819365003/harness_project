#!/usr/bin/env python3
"""交付件保护：docx → 带水印、难以转录提取的 PDF。

**做了什么（三层，依次生效）**：
  1. 栅格化    —— 每页渲染成位图后重建 PDF，**文本层被彻底移除**。
                  复制粘贴、pdftotext、正则抓取一律取不到字。
  2. 水印      —— 在位图上叠加倾斜平铺的半透明文字，与内容像素混在一起，
                  无法像 PDF 注释水印那样被"删除水印"工具剥掉。
  3. 权限口令  —— 用 owner password 关掉复制与提取权限。

**必须如实说明的边界**：
  - 栅格化挡的是"取文本"，挡不住 **OCR**。想拿走内容的人截图跑 OCR 仍能得到
    大部分文字，只是水印会污染识别结果、公式与表格会错乱。
  - PDF 权限位是**协议层约定**，主流阅读器遵守，但任何 PDF 库都能无视它。
    它防的是顺手复制，不是防定向破解。
  - 想要更强的保护只能靠 DRM 或不发文件本身，那不在本脚本范围内。

用法：
  python3 lib/scripts/protect_pdf.py 输出/xx.docx
  python3 lib/scripts/protect_pdf.py 输出/xx.docx --mark "机密 · 仅供评审" --dpi 200
  python3 lib/scripts/protect_pdf.py 输出/xx.pdf --keep-text   # 只加水印、保留文本层
"""
from __future__ import annotations

import argparse
import glob
import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa: E402,F401

# 中文字体：水印含中文时必须指定，否则 PIL 默认字体画出来是方框
FONT_CANDIDATES = [
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
]
DEFAULT_MARK = "技术交底书 · 保密"


def _find_font(size: int):
    from PIL import ImageFont
    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def docx_to_pdf(src: Path, workdir: Path) -> Path:
    """LibreOffice 转 PDF。已经是 pdf 的直接返回。"""
    if src.suffix.lower() == ".pdf":
        return src
    r = subprocess.run(
        ["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(workdir), str(src)],
        capture_output=True, text=True, timeout=600,
    )
    out = sorted(workdir.glob("*.pdf"))
    if not out:
        raise RuntimeError(f"docx 转 PDF 失败: {r.stdout} {r.stderr}")
    return out[0]


def _watermark_tile(w: int, h: int, mark: str, opacity: int, size: int, gap: int):
    """生成一整页的倾斜平铺水印图层（RGBA）。"""
    from PIL import Image, ImageDraw

    font = _find_font(size)
    # 先在一个大画布上水平写满，再整体旋转 —— 比逐个旋转文字快且不失真
    diag = int((w ** 2 + h ** 2) ** 0.5) + gap * 2
    layer = Image.new("RGBA", (diag, diag), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    bbox = d.textbbox((0, 0), mark, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    step_x, step_y = tw + gap, th + gap
    for row, y in enumerate(range(0, diag, step_y)):
        # 隔行错开半格，避免形成规则竖直通道、也更难被图像修补抹除
        offset = (step_x // 2) if row % 2 else 0
        for x in range(-step_x, diag, step_x):
            d.text((x + offset, y), mark, font=font, fill=(128, 128, 128, opacity))
    layer = layer.rotate(30, resample=Image.BICUBIC)
    left, top = (diag - w) // 2, (diag - h) // 2
    return layer.crop((left, top, left + w, top + h))


def protect(src: Path, out: Path, mark: str, dpi: int, opacity: int,
            font_size: int, gap: int, keep_text: bool,
            owner_pw: str | None) -> dict:
    import fitz
    from PIL import Image
    from pypdf import PdfReader, PdfWriter

    stat = {"页数": 0, "模式": "保留文本层" if keep_text else "栅格化"}
    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        pdf = docx_to_pdf(src, work)
        doc = fitz.open(str(pdf))
        stat["页数"] = doc.page_count

        if keep_text:
            # 只叠水印，文本层保留（可搜索但也可提取）
            for page in doc:
                r = page.rect
                img = _watermark_tile(int(r.width * 2), int(r.height * 2),
                                      mark, opacity, font_size, gap)
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                page.insert_image(r, stream=buf.getvalue(), overlay=True)
            doc.save(str(out))
            doc.close()
        else:
            # 栅格化：整页渲染成位图 → 叠水印 → 重建 PDF，文本层不复存在
            pages = []
            zoom = dpi / 72.0
            for page in doc:
                pm = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                im = Image.frombytes("RGB", (pm.width, pm.height), pm.samples).convert("RGBA")
                im = Image.alpha_composite(
                    im, _watermark_tile(pm.width, pm.height, mark, opacity, font_size, gap))
                pages.append(im.convert("RGB"))
            doc.close()
            tmp_out = work / "raster.pdf"
            pages[0].save(str(tmp_out), save_all=True, append_images=pages[1:],
                          resolution=float(dpi))
            # 权限位：关掉复制/提取。协议层约定，防顺手复制不防定向破解
            if owner_pw:
                rd = PdfReader(str(tmp_out))
                wr = PdfWriter()
                for p in rd.pages:
                    wr.add_page(p)
                wr.encrypt(user_password="", owner_password=owner_pw,
                           permissions_flag=0b0100)   # 仅允许打印
                with open(out, "wb") as f:
                    wr.write(f)
                stat["权限"] = "已关闭复制与提取"
            else:
                tmp_out.replace(out)
    stat["大小MB"] = round(out.stat().st_size / 1024 / 1024, 1)
    return stat


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="交付件保护：加水印 + 难以转录提取")
    ap.add_argument("src", help="docx 或 pdf 路径")
    ap.add_argument("--out", default=None, help="输出 pdf（缺省为同目录 _水印版.pdf）")
    ap.add_argument("--mark", default=DEFAULT_MARK, help=f"水印文字（缺省「{DEFAULT_MARK}」）")
    ap.add_argument("--dpi", type=int, default=180, help="栅格化分辨率，越高越清晰也越大")
    ap.add_argument("--opacity", type=int, default=42, help="水印不透明度 0-255")
    ap.add_argument("--font-size", type=int, default=52, help="水印字号（按栅格像素计）")
    ap.add_argument("--gap", type=int, default=150, help="水印平铺间距")
    ap.add_argument("--keep-text", action="store_true",
                    help="只加水印、保留文本层（可搜索，但内容也可被提取）")
    ap.add_argument("--owner-pw", default="protect", help="所有者口令；设为空串则不加密")
    a = ap.parse_args(argv)

    src = Path(a.src)
    if not src.exists():
        print(f"❌ 找不到文件: {src}")
        return 1
    out = Path(a.out) if a.out else src.with_name(src.stem + "_水印版.pdf")

    stat = protect(src, out, a.mark, a.dpi, a.opacity, a.font_size, a.gap,
                   a.keep_text, a.owner_pw or None)
    print(f"✅ 已生成: {out}")
    print(f"   {stat['页数']} 页 | {stat['模式']} | {stat['大小MB']}MB"
          + (f" | {stat['权限']}" if "权限" in stat else ""))
    if not a.keep_text:
        print("   注：栅格化后无文本层，复制与 pdftotext 取不到字；"
              "但截图 OCR 仍可还原大部分文字，水印会污染其结果。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
