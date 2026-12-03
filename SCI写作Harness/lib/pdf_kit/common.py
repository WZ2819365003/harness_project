#!/usr/bin/env python3
"""poppler 命令行薄封装（切片 2 §3A-A5；2C/2D 共用，**签名冻结**）。

只做三件事：找到工具（找不到 → `PopplerNotInstalled`）、按参数起子进程（`stdin=DEVNULL`、
超时、非 0 退出 → `PdfToolError` 带 stderr）、把输出原样交回（`pdfinfo` 额外解析成 `PdfInfo`）。
**解析 `pdffonts` / `pdfimages -list` 的表格是 2C `figure_probe` 的事**，这里不做。

| 函数 | 命令 | 返回 |
|---|---|---|
| `run_pdfinfo(pdf)` | `pdfinfo -isodates <pdf>` | `PdfInfo`（首页尺寸） |
| `run_pdffonts(pdf, first=, last=)` | `pdffonts [-f N] [-l M] <pdf>` | stdout 文本 |
| `run_pdfimages(pdf, first=, last=)` | `pdfimages -list [-f N] [-l M] <pdf>` | stdout 文本 |
| `run_pdftoppm(pdf, out_prefix, …)` | `pdftoppm -png -r DPI [-gray] [-f N] [-l M] <pdf> <prefix>` | 生成的 PNG 路径列表（排序） |
| `run_pdftotext(pdf, first=, last=, layout=)` | `pdftotext [-layout] [-f N] [-l M] -enc UTF-8 <pdf> -` | 文本 |

工具路径：先看环境变量 `POPPLER_BIN_DIR`（目录），否则 `PATH`。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

__all__ = [
    "POPPLER_TOOLS",
    "POPPLER_BIN_ENV",
    "PopplerNotInstalled",
    "PdfToolError",
    "PdfInfo",
    "poppler_tool",
    "run_pdfinfo",
    "run_pdffonts",
    "run_pdfimages",
    "run_pdftoppm",
    "run_pdftotext",
]

POPPLER_TOOLS: tuple[str, ...] = ("pdfinfo", "pdffonts", "pdfimages", "pdftoppm", "pdftotext")
#: 可选：指定 poppler 可执行文件所在目录（覆盖 PATH 查找）。
POPPLER_BIN_ENV = "POPPLER_BIN_DIR"
DEFAULT_TIMEOUT_S = 120


class PopplerNotInstalled(RuntimeError):
    """找不到 poppler 工具。PDF 检查不能在没有工具的情况下「跳过即通过」。"""


class PdfToolError(RuntimeError):
    """poppler 工具退出码非 0（PDF 坏了、页码越界等）。"""

    def __init__(self, tool: str, argv: Sequence[str], returncode: int, stderr: str) -> None:
        self.tool = tool
        self.argv = list(argv)
        self.returncode = returncode
        self.stderr = stderr
        super().__init__(f"{tool} 退出码 {returncode}：{stderr.strip()[:400]}（命令：{' '.join(argv)}）")


@dataclass(frozen=True)
class PdfInfo:
    """`pdfinfo` 的解析结果。`page_w_pt` / `page_h_pt` 是**首页**尺寸（pt，1 in = 72 pt）。"""

    pages: int
    page_w_pt: float
    page_h_pt: float
    producer: str | None
    metadata: dict[str, str] = field(default_factory=dict)

    @property
    def page_w_in(self) -> float:
        return self.page_w_pt / 72.0

    @property
    def page_h_in(self) -> float:
        return self.page_h_pt / 72.0


def poppler_tool(name: str) -> str:
    """poppler 工具的可执行文件路径；找不到 → `PopplerNotInstalled`。"""
    if name not in POPPLER_TOOLS:
        raise ValueError(f"不是本封装管的 poppler 工具：{name!r}（只有 {', '.join(POPPLER_TOOLS)}）")
    bin_dir = os.environ.get(POPPLER_BIN_ENV, "").strip()
    if bin_dir:
        cand = Path(bin_dir) / name
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
        raise PopplerNotInstalled(f"{POPPLER_BIN_ENV}={bin_dir} 下没有可执行的 {name}")
    found = shutil.which(name)
    if not found:
        raise PopplerNotInstalled(
            f"找不到 poppler 工具 {name}（PATH 里没有）。macOS：brew install poppler；"
            f"或设 {POPPLER_BIN_ENV}=<目录>。PDF 检查不许在没有工具时跳过"
        )
    return found


def _pages(first: int | None, last: int | None) -> list[str]:
    out: list[str] = []
    if first is not None:
        out += ["-f", str(int(first))]
    if last is not None:
        out += ["-l", str(int(last))]
    return out


def _run(tool: str, args: Sequence[str], *, timeout: int) -> str:
    argv = [poppler_tool(tool), *args]
    try:
        proc = subprocess.run(
            argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise PdfToolError(tool, argv, -1, f"超时（{timeout} s）") from exc
    stdout = proc.stdout.decode("utf-8", errors="replace")
    stderr = proc.stderr.decode("utf-8", errors="replace")
    if proc.returncode != 0:
        raise PdfToolError(tool, argv, proc.returncode, stderr)
    return stdout


def _check_pdf(pdf: Path | str) -> Path:
    p = Path(pdf)
    if not p.is_file():
        raise FileNotFoundError(f"PDF 不存在：{p}")
    return p


_SIZE_RE = re.compile(r"^\s*([0-9.]+)\s*x\s*([0-9.]+)\s*pts")


def run_pdfinfo(pdf: Path | str, *, timeout: int = DEFAULT_TIMEOUT_S) -> PdfInfo:
    """`pdfinfo` → `PdfInfo`（页数、首页宽高 pt、Producer、全部 `键: 值`）。"""
    p = _check_pdf(pdf)
    text = _run("pdfinfo", ["-isodates", str(p)], timeout=timeout)
    meta: dict[str, str] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    try:
        pages = int(meta["Pages"])
    except (KeyError, ValueError) as exc:
        raise PdfToolError("pdfinfo", [str(p)], 0, f"输出里没有可读的 Pages：{text[:200]!r}") from exc
    m = _SIZE_RE.match(meta.get("Page size", ""))
    if not m:
        raise PdfToolError("pdfinfo", [str(p)], 0, f"输出里没有可读的 Page size：{meta.get('Page size')!r}")
    return PdfInfo(
        pages=pages,
        page_w_pt=float(m.group(1)),
        page_h_pt=float(m.group(2)),
        producer=meta.get("Producer") or None,
        metadata=meta,
    )


def run_pdffonts(
    pdf: Path | str, *, first: int | None = None, last: int | None = None,
    timeout: int = DEFAULT_TIMEOUT_S,
) -> str:
    """`pdffonts` 原始输出（表头两行 + 每字体一行）。解析归 2C `figure_probe.fonts`。"""
    p = _check_pdf(pdf)
    return _run("pdffonts", [*_pages(first, last), str(p)], timeout=timeout)


def run_pdfimages(
    pdf: Path | str, *, first: int | None = None, last: int | None = None,
    timeout: int = DEFAULT_TIMEOUT_S,
) -> str:
    """`pdfimages -list` 原始输出（表头两行 + 每个栅格对象一行）。"""
    p = _check_pdf(pdf)
    return _run("pdfimages", ["-list", *_pages(first, last), str(p)], timeout=timeout)


def run_pdftoppm(
    pdf: Path | str,
    out_prefix: Path | str,
    *,
    dpi: int = 150,
    first: int | None = None,
    last: int | None = None,
    gray: bool = False,
    timeout: int = DEFAULT_TIMEOUT_S,
) -> list[Path]:
    """`pdftoppm -png` 渲染成 PNG，返回生成的文件（`<prefix>-<页>.png`，排序）。

    `gray=True` 传 `-gray`；poppler 26 对 PNG 仍写 RGB（实测），要单通道请用 PIL `convert("L")`。
    """
    p = _check_pdf(pdf)
    prefix = Path(out_prefix)
    prefix.parent.mkdir(parents=True, exist_ok=True)
    before = set(prefix.parent.glob(f"{prefix.name}*.png"))
    args = ["-png", "-r", str(int(dpi)), *(["-gray"] if gray else []), *_pages(first, last), str(p), str(prefix)]
    _run("pdftoppm", args, timeout=timeout)
    made = sorted(set(prefix.parent.glob(f"{prefix.name}*.png")) - before)
    if not made:
        made = sorted(prefix.parent.glob(f"{prefix.name}*.png"))
    return made


def run_pdftotext(
    pdf: Path | str, *, first: int | None = None, last: int | None = None,
    layout: bool = False, timeout: int = DEFAULT_TIMEOUT_S,
) -> str:
    """`pdftotext -enc UTF-8 … -`（写到 stdout）。"""
    p = _check_pdf(pdf)
    args = [*(["-layout"] if layout else []), *_pages(first, last), "-enc", "UTF-8", str(p), "-"]
    return _run("pdftotext", args, timeout=timeout)
