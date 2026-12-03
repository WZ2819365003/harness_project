"""Render the calculation lock workflow diagram."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


FONT_PATH = "/System/Library/Fonts/Hiragino Sans GB.ttc"
OUTPUT_PATH = Path(__file__).resolve().parents[1] / "lock.png"
TEXT = "#1A1D23"
SMALL_TEXT = "#7A828C"
PANEL = "#F6F7F9"
BORDER = "#E3E6EA"
ARROW = "#8F98A3"

STEPS = (
    ("① validate：", "口径与量纲先自检"),
    ("② compute：", "从参数表算出结果"),
    ("③ lock.json：", "结果 + 输入哈希"),
    ("④ 草稿：", "只能读锁，不许自己再算"),
)
STEP_LEFTS = range(92, 1508, 372)
STEP_WIDTH = 300
LOCK_STEP = 2


def draw_arrow(draw, start, tip, y):
    base = tip - 11
    draw.line((start, y, base, y), fill=ARROW, width=4)
    draw.polygon(((base, y - 6), (tip, y), (base, y + 6)), fill=ARROW)


def main():
    image = Image.new("RGB", (1600, 900), "white")
    draw = ImageDraw.Draw(image)
    title_font = ImageFont.truetype(FONT_PATH, 42, index=2)
    step_font = ImageFont.truetype(FONT_PATH, 24, index=2)
    body_font = ImageFont.truetype(FONT_PATH, 22)
    small_font = ImageFont.truetype(FONT_PATH, 18)

    draw.text(
        (800, 70), "测算锁定：算一次，锁一次，之后只许引用",
        font=title_font, fill=TEXT, anchor="mm",
    )

    top, bottom = 330, 478
    y = (top + bottom) // 2
    for step, (left, (label, description)) in enumerate(zip(STEP_LEFTS, STEPS)):
        right = left + STEP_WIDTH
        center = (left + right) // 2
        draw.rounded_rectangle(
            (left, top, right, bottom), radius=14,
            fill=PANEL, outline=BORDER, width=5 if step == LOCK_STEP else 2,
        )
        draw.text((center, y - 18), label, font=step_font, fill=TEXT, anchor="mm")
        draw.text((center, y + 20), description, font=body_font, fill=TEXT, anchor="mm")
        if step < len(STEPS) - 1:
            draw_arrow(draw, right + 9, STEP_LEFTS[step + 1] - 9, y)

    lock_x = STEP_LEFTS[LOCK_STEP] + STEP_WIDTH // 2
    draw.text((lock_x, 288), "唯一的数字来源", font=small_font, fill=SMALL_TEXT, anchor="mm")
    draw.line((lock_x, 307, lock_x, 323), fill=ARROW, width=2)

    draw.text(
        (800, 575), "锁里带着输入哈希；参数一动，锁立刻判失效",
        font=small_font, fill=SMALL_TEXT, anchor="mm",
    )
    draw.line((90, 775, 1510, 775), fill=BORDER, width=1)
    draw.text(
        (800, 820), "售前最贵的事故不是算错，是同一份方案里两个地方算出了两个数",
        font=body_font, fill=TEXT, anchor="mm",
    )
    image.save(OUTPUT_PATH, format="PNG")


if __name__ == "__main__":
    main()
