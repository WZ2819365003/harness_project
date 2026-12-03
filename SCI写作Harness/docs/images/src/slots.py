from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


FONT = "/System/Library/Fonts/Hiragino Sans GB.ttc"
INK = "#1A1D23"
MUTED = "#7A828C"
PANEL = "#F6F7F9"
BORDER = "#E3E6EA"
ARROW = "#8F98A3"

STAGES = (
    "S0 定题与范围",
    "S1 证据台账与实验协议",
    "S1.5 知识库准入",
    "S2 引文登记",
    "S2.5 就绪度检查",
    "S3 大纲与图规格",
    "S4 图风格与复核",
    "S5 章节数字·文风·判断·引用",
    "S6 编译·上限·装配·版式·匿名",
)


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

    def panel(bounds, radius=14):
        draw.rounded_rectangle(bounds, radius=radius, fill=PANEL, outline=BORDER, width=2)

    center(800, 70, "双槽：一份证据，两条交件路径", title)
    panel((100, 124, 1500, 184))
    center(800, 154, "run：一次只在一个槽里前进一格，不跨槽", heading)

    center(800, 231, "同输入 → 同指纹", small, MUTED)
    for top in range(254, 775, 14):
        draw.line((800, top, 800, min(top + 6, 774)), fill=ARROW, width=2)

    for x, label in ((395, "review 槽（返修路径）"), (1205, "submission 槽（投稿路径）")):
        panel((x - 190, 207, x + 190, 255), radius=24)
        center(x, 231, label, heading)
        for index, stage in enumerate(STAGES):
            top = 274 + index * 57
            panel((x - 295, top, x + 295, top + 44))
            center(x, top + 22, stage, body)

    center(
        800, 835,
        "两槽共享同一份证据台账，不共享进度；判定结论永远只认闸的退出码",
        small, MUTED,
    )
    image.save(Path(__file__).resolve().parents[1] / "slots.png")


if __name__ == "__main__":
    main()
