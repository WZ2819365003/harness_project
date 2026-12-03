from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


FONT = "/System/Library/Fonts/Hiragino Sans GB.ttc"
INK = "#1A1D23"
MUTED = "#7A828C"
FILL = "#F6F7F9"
BORDER = "#E3E6EA"
CONNECTOR = "#C9CED6"


def main():
    image = Image.new("RGB", (1600, 900), "white")
    draw = ImageDraw.Draw(image)
    title = ImageFont.truetype(FONT, 42, index=2)
    label = ImageFont.truetype(FONT, 20)
    band = ImageFont.truetype(FONT, 26)
    note = ImageFont.truetype(FONT, 22)

    def center(x, y, value, font, color=INK):
        left, top, right, bottom = draw.textbbox((0, 0), value, font=font)
        draw.text((x - (left + right) / 2, y - (top + bottom) / 2),
                  value, font=font, fill=color)

    center(800, 109, "通用专利 Harness：闸门挂在哪", title)

    axis_y = 447
    draw.line((104, axis_y, 1496, axis_y), fill=CONNECTOR, width=2)
    gates = [
        (266, "结构覆盖闸 · 支柱贯通闸", INK),
        (200, "授权风险闸", INK),
        (248, "写后闸：文本档 / 配图档", INK),
        (234, "装配对账 · 表头一行率", INK),
        (200, "终审门禁", INK),
        (224, "（交件后回归）", MUTED),
    ]
    gap = 18
    row_width = sum(width for width, _, _ in gates) + gap * (len(gates) - 1)
    left = (image.width - row_width) // 2
    for width, value, color in gates:
        x = left + width // 2
        draw.line((x, 356, x, axis_y), fill=CONNECTOR, width=2)
        draw.rounded_rectangle((left, 270, left + width, 356),
                               radius=12, fill=FILL, outline=BORDER, width=2)
        center(x, 313, value, label, color)
        draw.ellipse((x - 7, axis_y - 7, x + 7, axis_y + 7),
                     fill="white", outline=CONNECTOR, width=2)
        left += width + gap

    draw.rounded_rectangle((104, 550, 1496, 634), radius=12,
                           fill=FILL, outline=BORDER, width=2)
    center(800, 592, "三道横切闸：数值复算 · 事实一致性 · 篇幅", band)
    center(800, 800, "闸只放在两个位置：阶段之间，与每一次落笔之后", note, MUTED)

    image.save(Path(__file__).resolve().parents[1] / "gates.png")


if __name__ == "__main__":
    main()
