#!/usr/bin/env python3
"""出件图片压缩（generate_docx 调用）：长边限宽 1600px（A4 版心 ≈16cm，≈250dpi 足够清晰），
无透明通道转 JPEG q85，有透明保留 PNG 优化；结果缓存，源文件不动。打印输出路径。
用法：compress_image.py <src> <cache_dir> [--max-w 1600] [--q 85]
"""
from __future__ import annotations
import argparse, hashlib, sys
from pathlib import Path


def compress(src: Path, cache: Path, max_w: int = 1600, q: int = 85) -> Path:
    from PIL import Image
    st = src.stat()
    key = hashlib.sha1(f"{src.resolve()}|{st.st_size}|{st.st_mtime_ns}|{max_w}|{q}".encode()).hexdigest()[:16]
    cache.mkdir(parents=True, exist_ok=True)
    for ext in (".jpg", ".png"):
        hit = cache / (key + ext)
        if hit.exists():
            return hit
    im = Image.open(src)
    alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
    if alpha and im.mode == "RGBA" and im.getchannel("A").getextrema()[0] == 255:
        alpha = False
    if im.width > max_w:
        im = im.resize((max_w, round(im.height * max_w / im.width)), Image.LANCZOS)
    if alpha:
        out = cache / (key + ".png")
        im.save(out, optimize=True)
    else:
        out = cache / (key + ".jpg")
        im.convert("RGB").save(out, quality=q, optimize=True, progressive=True)
    if out.stat().st_size >= st.st_size and im.width == Image.open(src).width:
        out.unlink()
        return src          # 压不小就用原图
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("src"); ap.add_argument("cache")
    ap.add_argument("--max-w", type=int, default=1600); ap.add_argument("--q", type=int, default=85)
    a = ap.parse_args()
    print(compress(Path(a.src), Path(a.cache), a.max_w, a.q))
    return 0


if __name__ == "__main__":
    sys.exit(main())
