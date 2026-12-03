"""W11 测试共用：图像模型出图模式（`config/paper.json.figure_mode = "image_model"`）的夹具项目与模拟 Codex。

- `image_project(root)`：2C 两张图的夹具（`fig_ablation` 柱图、`fig_trend` 折线）+ W7 的示意图 `fig_flow`（带 `{MF:}` /
  `{EV:}` 占位与方法事实表），并把 `figure_mode` 设成 `image_model`。
- `sim_cmd(tmp_path)`：`FAKE_CODEX_DRAW_CMD`——模拟 Codex 用 image_gen 出图后把结果存成 `out/<name>.png`
  （假 Codex 在 `-C` 工作区里跑它，`FAKE_CODEX_TARGETS` = 本批目标）。行为由环境变量控制：

  | 变量 | 作用 |
  |---|---|
  | `W11_PNG_SIZE` | 缺省 `1536x1024` |
  | `W11_PNG_SMALL` | 逗号分隔：这些图写 800×600（长边 < 1024） |
  | `W11_PNG_JPEG` | 这些图把 JPEG 字节存成 `.png` |
  | `W11_PNG_MPL` | 这些图带 matplotlib 的 `Software` 文字块（等于用 matplotlib 画的） |
  | `W11_PNG_SKIP` | 这些图不写 |
  | `W11_WRITE_CODE` | 非空 → 在工作区写一个 `src/plot.py`（等于写了绘图脚本） |

  假 Codex 按任务书「自检」节的模板行给每张目标图写 `SELFCHECK <图名> | viewed=yes | text_verbatim=yes | edges=N/N |
  values=ok`（示意图 values=n/a、数据图 edges=n/a）；`FAKE_CODEX_IMAGE_TEXT` / `FAKE_CODEX_IMAGE_VALUES` /
  `FAKE_CODEX_IMAGE_EDGES` 改字段值，`FAKE_CODEX_SELFCHECK_OMIT` 漏行。
"""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

from test_w7_spec import FACTS, FLOW, add_flow  # noqa: F401  （FACTS / FLOW 给测试直接用）

SIM_PNG = r'''"""W11 测试：模拟 Codex 用 image_gen 出图、把选定结果复制成 out/<name>.png。"""
import os
from pathlib import Path

from PIL import Image, ImageDraw
from PIL.PngImagePlugin import PngInfo


def names(key):
    return {n for n in os.environ.get(key, "").split(",") if n}


ws = Path.cwd()
(ws / "out").mkdir(exist_ok=True)
size = os.environ.get("W11_PNG_SIZE", "1536x1024")
for t in os.environ.get("FAKE_CODEX_TARGETS", "").split(","):
    if not t or t in names("W11_PNG_SKIP"):
        continue
    w, h = (int(v) for v in ("800x600" if t in names("W11_PNG_SMALL") else size).split("x"))
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    d.rectangle((w // 10, h // 10, w * 9 // 10, h * 9 // 10), outline=(0, 114, 178), width=4)
    d.text((w // 8, h // 8), t, fill=(0, 0, 0))
    out = ws / "out" / f"{t}.png"
    if t in names("W11_PNG_JPEG"):
        im.save(out, "JPEG")
    elif t in names("W11_PNG_MPL"):
        info = PngInfo()
        info.add_text("Software", "Matplotlib version3.9.2, https://matplotlib.org/")
        im.save(out, "PNG", pnginfo=info)
    else:
        im.save(out, "PNG")
if os.environ.get("W11_WRITE_CODE"):
    (ws / "src").mkdir(exist_ok=True)
    (ws / "src" / "plot.py").write_text("import matplotlib.pyplot as plt\n", encoding="utf-8")
'''

THREE = ["fig_ablation", "fig_flow", "fig_trend"]


def df():
    return importlib.import_module("scripts.draw_figures")


def set_mode(root: Path, mode: str | None) -> None:
    """`config/paper.json.figure_mode`：给值就写，`None` 就删键（缺省 script）。"""
    p = root / "config" / "paper.json"
    doc = json.loads(p.read_text("utf-8"))
    if mode is None:
        doc.pop("figure_mode", None)
    else:
        doc["figure_mode"] = mode
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def image_project(root: Path) -> Path:
    add_flow(root)
    set_mode(root, "image_model")
    return root


def sim_cmd(tmp_path: Path) -> str:
    sim = tmp_path / "sim_image_codex.py"
    sim.write_text(SIM_PNG, encoding="utf-8")
    return f'"{sys.executable}" "{sim}"'


def manifest(root: Path) -> dict:
    return json.loads((root / "figures" / "figure_manifest.json").read_text("utf-8"))


def entry(root: Path, name: str) -> dict:
    return {e["name"]: e for e in manifest(root)["figures"]}[name]


def draw_prompts(root: Path) -> list[str]:
    """`台账/codex_calls.jsonl` 里每次画图调用的 prompt。"""
    out = []
    p = root / "台账" / "codex_calls.jsonl"
    if not p.is_file():
        return out
    for line in p.read_text("utf-8").splitlines():
        row = json.loads(line)
        if row["kind"] == "draw":
            out.append((root / "台账" / "codex" / row["call_id"] / "prompt.txt").read_text("utf-8"))
    return out
