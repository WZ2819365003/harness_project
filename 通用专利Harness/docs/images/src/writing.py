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
    label = ImageFont.truetype(FONT, 26)
    phase = ImageFont.truetype(FONT, 24)
    detail = ImageFont.truetype(FONT, 20)
    note = ImageFont.truetype(FONT, 22)

    def center(x, y, value, font, color=INK):
        left, top, right, bottom = draw.textbbox((0, 0), value, font=font)
        draw.text((x - (left + right) / 2, y - (top + bottom) / 2),
                  value, font=font, fill=color)

    def box(bounds):
        draw.rounded_rectangle(bounds, radius=12, fill=FILL, outline=BORDER, width=2)

    def line(points):
        draw.line(points, fill=CONNECTOR, width=2)

    def arrow(x, start, end):
        base = end - 8 if end > start else end + 8
        line((x, start, x, base))
        draw.polygon(((x - 5, base), (x + 5, base), (x, end)), fill=CONNECTOR)

    center(800, 109, "逐块撰写：两阶段不可倒 · 多代理并行", title)

    box((84, 181, 1136, 243))
    center(610, 212, "主代理：拆块 · 备料 · 派发 · 收审 · 落盘", label)

    line((610, 244, 610, 271))
    line((254, 271, 966, 271))
    for x in (254, 610, 966):
        arrow(x, 271, 300)
        box((x - 170, 301, x + 170, 419))
        center(x, 343, "写作子代理", label)
        center(x, 384, "冷启动 · 自包含 · 契约全文内联", detail, MUTED)
        line((x, 420, x, 453))
    line((254, 453, 966, 453))
    arrow(610, 453, 486)

    box((84, 487, 1136, 550))
    center(610, 519, "要素审：对着契约核有无", label)
    arrow(610, 551, 616)
    center(700, 583, "顺序不可反", detail, MUTED)
    box((84, 617, 1136, 680))
    center(610, 649, "写法审：对着实例判够不够格", label)

    box((1180, 181, 1516, 680))
    line((1204, 365, 1492, 365))
    line((1204, 496, 1492, 496))
    center(1348, 257, "第一阶段：", phase)
    center(1348, 299, "只写正文，禁用图片", phase)
    arrow(1244, 457, 404)
    center(1370, 431, "过 text 闸才准入", detail, MUTED)
    center(1348, 591, "第二阶段：图表增强", phase)

    center(800, 800, "子代理不让它自己翻文件；契约不许自拟精简版", note, MUTED)

    image.save(Path(__file__).resolve().parents[1] / "writing.png")


if __name__ == "__main__":
    main()
