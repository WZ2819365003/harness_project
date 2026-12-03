"""Render the gate aggregation and orphan checks as a 1600 × 900 PNG."""

from math import hypot
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


FONT_PATH = "/System/Library/Fonts/Hiragino Sans GB.ttc"
OUTPUT_PATH = Path(__file__).resolve().parents[1] / "gates.png"
TEXT = "#1A1D23"
SECONDARY = "#7A828C"
PANEL = "#F6F7F9"
BORDER = "#E3E6EA"
ARROW = "#8F98A3"
ORPHAN = "#B54747"

CENTER = (720, 442)
CENTER_HALF_SIZE = (130, 62)
GATE_HALF_SIZE = (100, 36)
GATES = (
    ((720, 187), "覆盖闸"),
    ((1000, 262), "写后闸·文本"),
    ((1116, 442), "写后闸·配图"),
    ((1000, 622), "串味闸"),
    ((720, 697), "公式闸"),
    ((440, 622), "编号闸"),
    ((324, 442), "装配对账"),
    ((440, 262), "表头一行率"),
)


def bounds(center, half_size):
    x, y = center
    half_width, half_height = half_size
    return x - half_width, y - half_height, x + half_width, y + half_height


def edge_distance(unit_x, unit_y, half_size):
    half_width, half_height = half_size
    return 1 / max(abs(unit_x) / half_width, abs(unit_y) / half_height)


def draw_gate_arrow(draw, gate):
    gate_x, gate_y = gate
    center_x, center_y = CENTER
    dx, dy = center_x - gate_x, center_y - gate_y
    length = hypot(dx, dy)
    ux, uy = dx / length, dy / length

    start_offset = edge_distance(ux, uy, GATE_HALF_SIZE) + 7
    tip_offset = edge_distance(ux, uy, CENTER_HALF_SIZE) + 7
    start = (gate_x + ux * start_offset, gate_y + uy * start_offset)
    tip_x, tip_y = center_x - ux * tip_offset, center_y - uy * tip_offset
    base_x, base_y = tip_x - 10 * ux, tip_y - 10 * uy

    draw.line((start, (base_x, base_y)), fill=ARROW, width=2)
    draw.polygon(
        ((tip_x, tip_y), (base_x - 5 * uy, base_y + 5 * ux), (base_x + 5 * uy, base_y - 5 * ux)),
        fill=ARROW,
    )


def main():
    image = Image.new("RGB", (1600, 900), "white")
    draw = ImageDraw.Draw(image)
    title_font = ImageFont.truetype(FONT_PATH, 42, index=2)
    body_font = ImageFont.truetype(FONT_PATH, 24)
    body_bold = ImageFont.truetype(FONT_PATH, 24, index=2)
    secondary_font = ImageFont.truetype(FONT_PATH, 20)
    note_font = ImageFont.truetype(FONT_PATH, 22)

    draw.text((800, 68), "闸门怎么跑起来：一处聚合，孤儿自检", font=title_font, fill=TEXT, anchor="mm")

    for center, label in GATES:
        draw_gate_arrow(draw, center)
        draw.rounded_rectangle(bounds(center, GATE_HALF_SIZE), radius=14, fill=PANEL, outline=BORDER, width=2)
        draw.text(center, label, font=body_font, fill=TEXT, anchor="mm")

    draw.rounded_rectangle(bounds(CENTER, CENTER_HALF_SIZE), radius=16, fill=PANEL, outline=TEXT, width=2)
    draw.text((720, 425), "verify_bid", font=body_bold, fill=TEXT, anchor="mm")
    draw.text((720, 461), "唯一聚合执行器", font=secondary_font, fill=SECONDARY, anchor="mm")

    draw.rounded_rectangle((1250, 250, 1514, 634), radius=16, fill=PANEL, outline=BORDER, width=2)
    for y, label in ((348, "未挂阶段"), (412, "未进 verify_bid"), (476, "非钩子/软验收")):
        draw.text((1382, y), label, font=body_font, fill=TEXT, anchor="mm")
    draw.text((1382, 574), "→ 孤儿闸：被点名", font=body_bold, fill=ORPHAN, anchor="mm")

    draw.text(
        (800, 820),
        "聚合集合从 verify_bid 源码派生，删掉一处调用，集合自动收缩",
        font=note_font,
        fill=SECONDARY,
        anchor="mm",
    )
    image.save(OUTPUT_PATH, format="PNG")


if __name__ == "__main__":
    main()
