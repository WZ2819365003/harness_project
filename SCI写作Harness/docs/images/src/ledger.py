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

    def panel(bounds):
        draw.rounded_rectangle(bounds, radius=14, fill=PANEL, outline=BORDER, width=2)

    def right_arrow(start_x, end_x, y):
        draw.line((start_x, y, end_x - 10, y), fill=ARROW, width=3)
        draw.polygon(((end_x, y), (end_x - 12, y - 6), (end_x - 12, y + 6)), fill=ARROW)

    center(800, 70, "证据台账：三态，就是三种取数权限", title)

    states = (
        (280, "normal · 正常", "可被正文取数"),
        (450, "quarantined · 隔离", "记录存疑，只留结论不取数"),
        (620, "pending · 待定", "尚未产出，引用即阻断"),
    )
    draw.line((522, 280, 522, 620), fill=ARROW, width=3)
    right_arrow(522, 573, 450)
    for y, label, detail in states:
        right_arrow(479, 522, y)
        panel((100, y - 57, 479, y + 57))
        center(289.5, y - 17, label, heading)
        center(289.5, y + 20, detail, small, MUTED)

    draw.line(((1025, 450), (1074, 450)), fill=ARROW, width=3)
    draw.line((1074, 378, 1074, 522), fill=ARROW, width=3)
    panel((575, 303, 1025, 597))
    center(800, 357, "宏解析：{{ledger:P1.acc}}", heading)
    rules = (
        "正常 → 取数",
        "隔离 → 有空值，写作须显式说明",
        "待定 → 直接中断",
    )
    for y, rule in zip((421, 472, 523), rules):
        draw.text((634, y), rule, font=body, fill=INK, anchor="lm")

    for y, label in ((378, "读者一：正文撰写"), (522, "读者二：复核 answer_key")):
        right_arrow(1074, 1121, y)
        panel((1123, y - 49, 1500, y + 49))
        center(1311.5, y, label, body)

    center(
        800, 835,
        "三态不是标签，是取数权限；pending 被引用时，闸当场红",
        small, MUTED,
    )
    image.save(Path(__file__).resolve().parents[1] / "ledger.png")


if __name__ == "__main__":
    main()
