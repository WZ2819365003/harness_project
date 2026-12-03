"""Render the Harness review workflow as a 1600 × 900 PNG."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


FONT_PATH = "/System/Library/Fonts/Hiragino Sans GB.ttc"
OUTPUT_PATH = Path(__file__).resolve().parents[1] / "sop.png"
TEXT_COLOR = "#1A1D23"
SECONDARY_COLOR = "#7A828C"
ARROW_COLOR = "#C9CED6"

STEPS = (
    ("① AI 审查打分", "干净上下文 · 不带作者聊天与旧分", "逐项分数 · 优缺点 · 修改意见"),
    ("② 原文精修", "控制器采纳全部意见", "一次整改 · 只改原文"),
    ("③ 生成成品", "按修订后提示词生图", "装配 · 对账 · 终审"),
)


def main() -> None:
    width, height = 1600, 900
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    title_font = ImageFont.truetype(FONT_PATH, 54, index=2)
    step_font = ImageFont.truetype(FONT_PATH, 38, index=2)
    subtitle_font = ImageFont.truetype(FONT_PATH, 24, index=0)

    draw.text(
        (width // 2, 194),
        "通用投标 Harness：审查—整改—出件",
        font=title_font,
        fill=TEXT_COLOR,
        anchor="mm",
    )

    card_width, card_height, gap = 448, 248, 60
    row_width = len(STEPS) * card_width + (len(STEPS) - 1) * gap
    row_left = (width - row_width) // 2
    row_top = 326
    row_middle = row_top + card_height // 2

    for index, (heading, first_line, second_line) in enumerate(STEPS):
        left = row_left + index * (card_width + gap)
        right = left + card_width
        center = left + card_width // 2
        draw.rounded_rectangle(
            (left, row_top, right, row_top + card_height),
            radius=24,
            fill="#F6F7F9",
            outline="#E3E6EA",
            width=2,
        )
        draw.text(
            (center, row_top + 74),
            heading,
            font=step_font,
            fill=TEXT_COLOR,
            anchor="mm",
        )
        for y, line in ((row_top + 128, first_line), (row_top + 166, second_line)):
            draw.text(
                (center, y), line, font=subtitle_font, fill=SECONDARY_COLOR, anchor="mm"
            )

    for index in range(len(STEPS) - 1):
        right = row_left + index * (card_width + gap) + card_width
        arrow_start = right + 12
        arrow_tip = right + gap - 12
        arrow_base = arrow_tip - 9
        draw.line(
            (arrow_start, row_middle, arrow_base, row_middle),
            fill=ARROW_COLOR,
            width=2,
        )
        draw.polygon(
            ((arrow_base, row_middle - 5), (arrow_tip, row_middle), (arrow_base, row_middle + 5)),
            fill=ARROW_COLOR,
        )

    draw.text(
        (width // 2, 656),
        "评分不代替机械门禁，也不作为自动放行线",
        font=subtitle_font,
        fill=SECONDARY_COLOR,
        anchor="mm",
    )

    image.save(OUTPUT_PATH)
    if not OUTPUT_PATH.is_file():
        raise FileNotFoundError(OUTPUT_PATH)
    print(OUTPUT_PATH)


if __name__ == "__main__":
    main()
