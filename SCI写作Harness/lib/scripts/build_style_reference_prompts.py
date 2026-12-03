#!/usr/bin/env python3
"""把示意图规格行转成「图像模型版式参考图」的提示词（不调用任何模型，不花额度）。

用途：用户在 ChatGPT / Codex 的 image_gen 里生成一张**版式参考图**，放进 `figures/style_reference/`，
供 Codex 写脚本时对照构图。参考图本身永远不进论文（位图、文字不可提取、图内数字不受规格约束）。

经验（2026-09-27，4 张试生成）：
- 示意图（kind=schematic）效果好，但会**接错箭头**、把中性说明画成对照色块 → 提示词必须逐条列边、声明「只有这些箭头」。
- 数据图 / 解析曲线（line / bar …）图像模型会画错曲线形状 → 本脚本拒绝为它们出提示词，交给脚本管线。

用法：
    PY lib/scripts/build_style_reference_prompts.py [--only a,b] [--out figures/style_reference/prompts]
读取顺序：优先 `figures/work/figure_spec.json`（占位已替换），否则 `figures/figure_spec.json`（占位原样保留并提示）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import paths  # noqa: E402

ROLE_COLOUR = {
    "proposed": "light blue fill (#DCEBF7) with a medium blue edge",
    "variant1": "very light blue fill (#EAF4FB) with a light-blue edge",
    "variant2": "light green fill (#DFF1EA) with a teal edge",
    "baseline": "light grey fill (#EEEEEE) with a grey edge",
    "contrast": "light pink fill (#F7E1EC) with a mauve edge",
    "highlight": "light orange fill (#FBE8D9) with an orange edge",
    "neutral": "white fill with a dark grey edge (a plain note box)",
}
WIDTH_HINT = {"double": "wide landscape image, aspect ratio 3:2 (it will be printed 7.16 in wide)",
              "single": "portrait or square image, aspect ratio about 3:4 (it will be printed 3.5 in wide)"}
STYLE = (
    "Style: clean scientific schematic for an IEEE journal. White background. No decoration, no icons, no gradients, "
    "no shadows, no 3D, no photographs. Rounded rectangles with a light tinted fill and a slightly darker edge of the "
    "same hue. Thin black right-angle connector lines with small arrowheads. Bold panel letters (a) (b) (c) at the "
    "top-left corner of each panel followed by a short panel title in regular weight. All text in a serif font "
    "(Times New Roman), small, crisp, English only, spelled EXACTLY as given below; do not invent, abbreviate or "
    "translate any text. Even spacing, aligned rows and columns, generous white space. High resolution."
)


def _resolved_rows(root: Path) -> tuple[dict[str, dict], bool]:
    ws = root / "figures" / "work" / "figure_spec.json"
    src = ws if ws.is_file() else root / "figures" / "figure_spec.json"
    doc = json.loads(src.read_text(encoding="utf-8"))
    return {r["name"]: r for r in doc["figures"]}, src == ws


def prompt_for(row: dict) -> str:
    sc = row["schematic"]
    L = [f"Draw a multi-panel schematic figure: {WIDTH_HINT.get(row.get('width'), WIDTH_HINT['single'])}.", STYLE, ""]
    L.append("PANELS (each panel is a rounded frame with a thin light-grey edge; letter + title verbatim):")
    for p in sc["panels"]:
        L.append(f"- ({p['label']}) \"{p['title']}\"")
    L += ["", "NODES — draw exactly these boxes, with this text verbatim (one box per line; the id in [] is for the arrow list only and must NOT appear in the image):"]
    for n in sc["nodes"]:
        L.append(f"- [{n['id']}] \"{n['text']}\" — {ROLE_COLOUR.get(n['role'], ROLE_COLOUR['neutral'])}")
    L += ["", f"ARROWS — draw exactly these {len(sc['edges'])} arrows and NO others; never merge, add, remove or reroute an arrow; "
          "an arrow goes from the first box to the second box (label verbatim if given):"]
    for i, e in enumerate(sc["edges"], 1):
        lab = f", labelled \"{e['label']}\"" if e.get("label") else ""
        L.append(f"{i}. [{e['from']}] -> [{e['to']}]{lab}")
    if sc.get("glyphs"):
        L += ["", "SMALL SCHEMATIC GLYPHS (illustrative only, no real data, keep them small):"]
        for g in sc["glyphs"]:
            desc = {k: v for k, v in g.items() if k not in ("id", "kind")}
            L.append(f"- {g['kind']}: {json.dumps(desc, ensure_ascii=False)}")
    L += ["", "LAYOUT GUIDANCE (follow unless it conflicts with the lists above): " + (row.get("emphasis") or "")[:1200]]
    L += ["", "CHECK BEFORE FINISHING: every box text matches the list letter for letter; the arrow count equals the number "
          "given above and each arrow connects the stated pair; boxes described as 'plain note box' are neutral notes, not "
          "members of any coloured group; no text is cut off at the image border."]
    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", default="", help="逗号分隔的图名；缺省 = 全部 schematic 行")
    ap.add_argument("--out", default="figures/style_reference/prompts")
    args = ap.parse_args(argv)
    root = paths.data_root()
    rows, resolved = _resolved_rows(root)
    only = {s.strip() for s in args.only.split(",") if s.strip()}
    out = root / args.out
    out.mkdir(parents=True, exist_ok=True)
    made, refused = [], []
    for name, row in rows.items():
        if only and name not in only:
            continue
        if row.get("kind") != "schematic":
            refused.append((name, row.get("kind")))
            continue
        (out / f"{name}.prompt.md").write_text(prompt_for(row), encoding="utf-8")
        made.append(name)
    (out / "README.md").write_text(
        "# 版式参考图提示词\n\n由 `build_style_reference_prompts.py` 生成。把某个 `*.prompt.md` 的全文交给图像模型（ChatGPT 的图像生成，"
        "或 Codex 的 image_gen），每张只生成一次；把结果另存为 `figures/style_reference/<图名>_ref.png`。\n\n"
        "参考图**只作构图参考**：Codex 写脚本时对照；不得嵌入论文、不得描摹、不得抄其色值。生成后请人工核对箭头是否与提示词的编号列表一致"
        "（图像模型常接错线）。数据图 / 解析曲线不出提示词：曲线形状由脚本按数据画。\n"
        + ("" if resolved else "\n**注意**：本次读取的是原规格（`figures/work/` 不存在），`{MF:…}` 占位未替换；先跑 `draw_figures.py --taskbook` 再生成。\n"),
        encoding="utf-8")
    print(f"build_style_reference_prompts：{len(made)} 份提示词 → {out}（{', '.join(made)}）"
          + (f"；拒绝非示意图 {', '.join(f'{n}({k})' for n, k in refused)}" if refused else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
