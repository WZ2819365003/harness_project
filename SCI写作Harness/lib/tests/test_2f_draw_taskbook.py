"""2F · 画图任务书的运行命令必须能在 Codex workspace-write 沙箱里跑（最小修复，回传已登记）。

2F 实测：沙箱（写权限只到工作区与 TMPDIR、无网络）里 `uv run --with-requirements …` 失败——
`failed to open file ~/.cache/uv/…: Operation not permitted`。控制器复现本来就用 `sys.executable`
（`run_script()`），任务书首选同一个解释器即可；uv 命令只作沙箱外手跑的备选。

先红后绿：修复前任务书第 7 条只有 `uv run …`，`test_taskbook_run_command_uses_controller_interpreter` 失败。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from core.paths import HARNESS_ROOT

_SPEC = importlib.util.spec_from_file_location("draw_figures_2f", HARNESS_ROOT / "lib" / "scripts" / "draw_figures.py")
draw = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(draw)


def _rule7(text: str) -> str:
    return next(line for line in text.splitlines() if line.startswith("7. "))


def test_taskbook_run_command_uses_controller_interpreter(tmp_path):
    fp = draw.figure_paths(tmp_path)
    row = {"name": "fig_x", "kind": "line", "width": "single", "style_overrides": [], "series": []}
    text = draw.build_taskbook(tmp_path, fp, {"fig_x": row}, ["fig_x"])
    line = _rule7(text)
    first = line.split("`")[1]
    assert sys.executable in first and "uv run" not in first
    assert f"PYTHONPATH={draw.LIB_DIR}" in first and first.endswith("src/make_figures.py")
    # 同一解释器也是控制器复现用的那一个
    assert "sys.executable" in Path(draw.__file__).read_text(encoding="utf-8").split("def run_script", 1)[1].split("def ", 1)[0]
    # uv 命令保留为沙箱外备选
    assert "uv run --python 3.12" in line
