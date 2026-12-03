#!/usr/bin/env python3
"""docx → PDF 渲染（W3 · `compare_layout.py` 用）：**优先真 Microsoft Word**，不行再用 LibreOffice。

- **Word**（macOS）：`osascript` 驱动 `/Applications/Microsoft Word.app`——`open` 打开、`save as … format PDF`
  另存、`close … saving no` 关闭文档。Word 是沙盒应用，打开沙盒外的文件会弹「授权访问」对话框；所以先把 docx
  复制进 Word 自己的容器目录（`~/Library/Containers/com.microsoft.Word/Data/sci_harness_render/<随机>/`）
  再打开，PDF 也存在那里，拷回后删掉临时目录。AppleScript 被拒（未授权自动化）、出错或超过 `timeout`（缺省 60 s）
  → `RenderError`；超时时 `subprocess` 杀掉 osascript（**不杀 Word 本身**：用户可能开着别的文档）。
- **LibreOffice**：`soffice --headless --convert-to pdf`，用独立的临时用户配置（不和正在运行的 LibreOffice 抢锁）。

`render(docx, pdf, renderer="auto")`：`auto` = 先 Word，失败回退 LibreOffice，返回值写明实际渲染器与回退原因。
环境变量 `SCI_LAYOUT_RENDERER=word|libreoffice|auto` 可改缺省；`SCI_WORD_APP` 可指定 Word.app 路径。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

__all__ = [
    "RENDERER_ENV",
    "RenderError",
    "word_available",
    "render_word",
    "render_libreoffice",
    "render",
]

RENDERER_ENV = "SCI_LAYOUT_RENDERER"
WORD_APP_ENV = "SCI_WORD_APP"
DEFAULT_WORD_APP = "/Applications/Microsoft Word.app"
WORD_CONTAINER = Path("~/Library/Containers/com.microsoft.Word/Data").expanduser()

_WORD_SCRIPT = """on run argv
  set inPath to item 1 of argv
  set outPath to item 2 of argv
  set docName to item 3 of argv
  tell application "Microsoft Word"
    with timeout of {inner} seconds
      open POSIX file inPath
      set d to document docName
      save as d file name outPath file format format PDF
      close d saving no
    end timeout
  end tell
  return "ok"
end run
"""


class RenderError(RuntimeError):
    """渲染失败（程序不存在、被拒、超时、没产出 PDF）。"""


def _word_app() -> Path:
    return Path(os.environ.get(WORD_APP_ENV, "").strip() or DEFAULT_WORD_APP)


def word_available() -> bool:
    """本机是否装了 Word（只看 app 在不在；能不能被 AppleScript 驱动要真跑才知道）。"""
    return os.uname().sysname == "Darwin" and _word_app().is_dir() and shutil.which("osascript") is not None


def _osascript(script: str, args: list[str], timeout: float) -> str:
    try:
        proc = subprocess.run(["osascript", "-", *args], input=script, capture_output=True, text=True,
                              timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RenderError(f"AppleScript 超过 {timeout:.0f} s 没返回（Word 可能弹了对话框或权限提示）") from exc
    if proc.returncode != 0:
        err = (proc.stderr or "").strip()
        if "-1743" in err or "Not authorized" in err or "不允许" in err:
            raise RenderError(f"AppleScript 无权控制 Microsoft Word（系统设置 → 隐私与安全性 → 自动化）：{err[:300]}")
        raise RenderError(f"AppleScript 出错（rc={proc.returncode}）：{err[:300]}")
    return (proc.stdout or "").strip()


def _word_version(timeout: float = 20) -> str:
    try:
        return _osascript('tell application "Microsoft Word" to get version', [], timeout)
    except RenderError:
        return "unknown"


def render_word(docx: Path, pdf: Path, *, timeout: float = 60) -> dict[str, Any]:
    if not word_available():
        raise RenderError(f"没有 Microsoft Word（{_word_app()} 不存在或不是 macOS）")
    t0 = time.monotonic()
    base = WORD_CONTAINER / "sci_harness_render" if WORD_CONTAINER.is_dir() else Path(tempfile.gettempdir())
    work = base / uuid.uuid4().hex[:12]
    work.mkdir(parents=True, exist_ok=True)
    name = f"render_{uuid.uuid4().hex[:8]}.docx"
    src = work / name
    out = work / (Path(name).stem + ".pdf")
    try:
        shutil.copyfile(docx, src)
        inner = max(int(timeout) - 5, 10)
        _osascript(_WORD_SCRIPT.format(inner=inner), [str(src), str(out), name], timeout)
        if not out.is_file() or out.stat().st_size == 0:
            raise RenderError("Word 说存好了但没有 PDF")
        pdf.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(out, pdf)
    except RenderError:
        try:        # 尽量把打开的文档关掉（不杀 Word）
            _osascript(f'tell application "Microsoft Word" to close (every document whose name is "{name}") '
                       f'saving no', [], 10)
        except RenderError:
            pass
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return {"renderer": "word", "detail": f"Microsoft Word {_word_version()}", "seconds": round(time.monotonic() - t0, 2)}


def _soffice() -> str | None:
    found = shutil.which("soffice")
    if found:
        return found
    mac = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
    return mac if Path(mac).is_file() else None


def render_libreoffice(docx: Path, pdf: Path, *, timeout: float = 180) -> dict[str, Any]:
    exe = _soffice()
    if exe is None:
        raise RenderError("找不到 LibreOffice（soffice）")
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="sci_lo_") as td:
        tdp = Path(td)
        src = tdp / "render.docx"
        shutil.copyfile(docx, src)
        profile = (tdp / "profile").as_uri()
        cmd = [exe, f"-env:UserInstallation={profile}", "--headless", "--norestore", "--convert-to", "pdf",
               "--outdir", str(tdp), str(src)]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired as exc:
            raise RenderError(f"LibreOffice 超过 {timeout:.0f} s") from exc
        out = tdp / "render.pdf"
        if proc.returncode != 0 or not out.is_file():
            raise RenderError(f"LibreOffice 转换失败（rc={proc.returncode}）：{(proc.stderr or proc.stdout)[:300]}")
        pdf.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(out, pdf)
    try:
        ver = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=60).stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        ver = "LibreOffice"
    return {"renderer": "libreoffice", "detail": ver.splitlines()[0] if ver else "LibreOffice",
            "seconds": round(time.monotonic() - t0, 2)}


def render(docx: Path, pdf: Path, *, renderer: str | None = None, timeout: float = 60) -> dict[str, Any]:
    """按 `renderer`（word / libreoffice / auto；缺省读 `SCI_LAYOUT_RENDERER`，再缺省 auto）渲染。

    返回 `{"renderer", "detail", "seconds", "requested", "fallback_reason"}`。
    """
    want = (renderer or os.environ.get(RENDERER_ENV, "").strip() or "auto").lower()
    if want not in ("auto", "word", "libreoffice"):
        raise ValueError(f"未知渲染器 {want!r}（word / libreoffice / auto）")
    docx, pdf = Path(docx), Path(pdf)
    if want == "libreoffice":
        info = render_libreoffice(docx, pdf)
        return {**info, "requested": want, "fallback_reason": None}
    try:
        info = render_word(docx, pdf, timeout=timeout)
        return {**info, "requested": want, "fallback_reason": None}
    except RenderError as exc:
        if want == "word":
            raise
        info = render_libreoffice(docx, pdf)
        return {**info, "requested": want, "fallback_reason": f"Word 渲染失败，回退 LibreOffice：{exc}"}
