"""PDF 工具箱（切片 2）。

- `common`：poppler 命令行的薄封装（`pdfinfo/pdffonts/pdfimages/pdftoppm/pdftotext`），2A 建；
- `figure_probe` / `grayscale`：图产物探针（2C）；
- `compile_log` / `layout` / `pages`：编译日志与版面（2D）。

未装 poppler → `PopplerNotInstalled`（明确报错，不降级、不静默跳过）。
"""
from .common import (  # noqa: F401
    PdfInfo,
    PdfToolError,
    PopplerNotInstalled,
    POPPLER_TOOLS,
    poppler_tool,
    run_pdffonts,
    run_pdfimages,
    run_pdfinfo,
    run_pdftoppm,
    run_pdftotext,
)
