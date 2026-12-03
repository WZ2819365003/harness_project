"""Render the partition-level invalidation diagram."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


FONT_PATH = "/System/Library/Fonts/Hiragino Sans GB.ttc"
OUTPUT_PATH = Path(__file__).resolve().parents[1] / "stale.png"
TEXT = "#1A1D23"
SMALL_TEXT = "#7A828C"
PANEL = "#F6F7F9"
BORDER = "#E3E6EA"
ARROW = "#8F98A3"

INPUT = (92, 396, 415, "草稿改动：P3 第 2 节")
FINGERPRINT = (488, 822, 415, "指纹比对：按分区重算")
KEEP = (1052, 1508, 305, "上游产物与测算锁 → 保留")
INVALIDATE = (1052, 1508, 525, "下游 sections 与装配件 → 标记 STALE")


def draw_block(draw, block, font):
    left, right, y, label = block
    draw.rounded_rectangle(
        (left, y - 54, right, y + 54),
        radius=14, fill=PANEL, outline=BORDER, width=2,
    )
    draw.text(((left + right) // 2, y), label, font=font, fill=TEXT, anchor="mm")


def draw_arrow(draw, start, tip, y):
    base = tip - 11
    draw.line((start, y, base, y), fill=ARROW, width=4)
    draw.polygon(((base, y - 6), (tip, y), (base, y + 6)), fill=ARROW)


def main():
    image = Image.new("RGB", (1600, 900), "white")
    draw = ImageDraw.Draw(image)
    title_font = ImageFont.truetype(FONT_PATH, 42, index=2)
    main_font = ImageFont.truetype(FONT_PATH, 24)
    body_font = ImageFont.truetype(FONT_PATH, 22)
    small_font = ImageFont.truetype(FONT_PATH, 18)

    draw.text(
        (800, 70), "改一段草稿，只让该失效的失效",
        font=title_font, fill=TEXT, anchor="mm",
    )

    for block in (INPUT, FINGERPRINT):
        draw_block(draw, block, main_font)
    for block in (KEEP, INVALIDATE):
        draw_block(draw, block, body_font)

    draw_arrow(draw, INPUT[1] + 9, FINGERPRINT[0] - 9, INPUT[2])
    junction_x = 935
    draw.line((FINGERPRINT[1] + 9, FINGERPRINT[2], junction_x, FINGERPRINT[2]), fill=ARROW, width=4)
    draw.line((junction_x, KEEP[2], junction_x, INVALIDATE[2]), fill=ARROW, width=4)
    for left, _, y, _ in (KEEP, INVALIDATE):
        draw_arrow(draw, junction_x, left - 9, y)

    draw.text(
        (800, 652), "退出码 2 = 阻断，或闸脚本自己执行出错：两种都不许当成通过",
        font=small_font, fill=SMALL_TEXT, anchor="mm",
    )
    draw.line((90, 775, 1510, 775), fill=BORDER, width=1)
    draw.text(
        (800, 820), "全量重算最安全，也最贵；分区失效是拿准确性换时间的那一步赌注",
        font=body_font, fill=TEXT, anchor="mm",
    )
    image.save(OUTPUT_PATH, format="PNG")


if __name__ == "__main__":
    main()
