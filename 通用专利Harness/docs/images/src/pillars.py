from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


FONT = "/System/Library/Fonts/Hiragino Sans GB.ttc"
INK = "#1A1D23"
MUTED = "#7A828C"
FILL = "#F6F7F9"
BORDER = "#E3E6EA"
CONNECTOR = "#8F98A3"


def main():
    image = Image.new("RGB", (1600, 900), "white")
    draw = ImageDraw.Draw(image)
    title = ImageFont.truetype(FONT, 42, index=2)
    label = ImageFont.truetype(FONT, 26)
    alert = ImageFont.truetype(FONT, 24)
    note = ImageFont.truetype(FONT, 22)

    def write(x, y, value, font, color=INK, *, centered=True):
        left, top, right, bottom = draw.textbbox((0, 0), value, font=font)
        offset_x = (left + right) / 2 if centered else left
        draw.text((x - offset_x, y - (top + bottom) / 2),
                  value, font=font, fill=color)

    write(800, 109, "支柱：一条贯穿五章的链", title)

    chapters = ["背景技术的缺陷", "发明目的", "技术方案 5.x", "实施例 6.x", "发明效果"]
    for index, chapter in enumerate(chapters):
        y = 232 + index * 97
        draw.rounded_rectangle((112, y, 920, y + 66), radius=12,
                               fill=FILL, outline=BORDER, width=2)
        write(272, y + 33, chapter, label)

    for x, pillar in zip((490, 646, 802), ("P1", "P2", "P3")):
        write(x, 184, pillar, note, MUTED)
        draw.line((x, 207, x, 708), fill=CONNECTOR, width=2)
        draw.polygon(((x - 6, 704), (x + 6, 704), (x, 714)), fill=CONNECTOR)

    write(975, 413, "孤点：某支柱在某章无落点 → 阻断", alert, centered=False)
    write(975, 497, "串位：5.n 与 6.n 讲的不是同一个支柱 → 阻断", alert, centered=False)
    write(800, 800, "缺陷与支柱多对多；支柱个数不是质量判据，贯通关系才是", note, MUTED)

    image.save(Path(__file__).resolve().parents[1] / "pillars.png")


if __name__ == "__main__":
    main()
