from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


FONT = "/System/Library/Fonts/Hiragino Sans GB.ttc"
INK = "#1A1D23"
MUTED = "#7A828C"
PANEL = "#F6F7F9"
BORDER = "#E3E6EA"
ARROW = "#8F98A3"


def main():
    image = Image.new("RGB", (1600, 900), "white")
    draw = ImageDraw.Draw(image)
    title = ImageFont.truetype(FONT, 42, index=2)
    heading = ImageFont.truetype(FONT, 24, index=2)
    body = ImageFont.truetype(FONT, 22)
    small = ImageFont.truetype(FONT, 18)

    def center(x, y, text, font, color=INK):
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
        draw.text(
            (x - (left + right) / 2, y - (top + bottom) / 2),
            text,
            font=font,
            fill=color,
        )

    def right_arrow(start_x, end_x, y):
        draw.line((start_x, y, end_x - 10, y), fill=ARROW, width=3)
        draw.polygon(((end_x, y), (end_x - 12, y - 6), (end_x - 12, y + 6)), fill=ARROW)

    center(800, 70, "独立复核：换一个会话，不带刚才的记忆", title)

    top, bottom = 272, 478
    left_center, right_center = 312, 1288
    return_y = 627
    draw.line(
        ((right_center, bottom), (right_center, return_y),
         (left_center, return_y), (left_center, bottom + 10)),
        fill=ARROW,
        width=3,
        joint="curve",
    )
    draw.polygon(
        ((left_center, bottom + 1), (left_center - 6, bottom + 13),
         (left_center + 6, bottom + 13)),
        fill=ARROW,
    )
    center(800, return_y - 24, "只写结论与证据坐标", body)

    right_arrow(524, 586, 375)
    right_arrow(1012, 1074, 375)
    steps = (
        (left_center, "run 导出：", "题目 + 证据快照，不含答案"),
        (800, "新会话独立作答：", "不复用主会话上下文"),
        (right_center, "ingest：", "结论写回复核槽"),
    )
    for x, label, detail in steps:
        draw.rounded_rectangle(
            (x - 212, top, x + 212, bottom),
            radius=14, fill=PANEL, outline=BORDER, width=2,
        )
        center(x, 351, label, heading)
        center(x, 397, detail, body)

    center(
        800, 716,
        "为什么要换会话：同一个上下文里，它记得自己刚写过的答案",
        small, MUTED,
    )
    center(
        800, 835,
        "指纹只认产物与规则输入，不认会话；复核结论不可反推为写作依据",
        small, MUTED,
    )
    image.save(Path(__file__).resolve().parents[1] / "review.png")


if __name__ == "__main__":
    main()
