"""Render the stage gates and artifact dependencies diagram."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


FONT_PATH = "/System/Library/Fonts/Hiragino Sans GB.ttc"
OUTPUT_PATH = Path(__file__).resolve().parents[1] / "deps.png"
TEXT = "#1A1D23"
SMALL_TEXT = "#7A828C"
PANEL = "#F6F7F9"
BORDER = "#E3E6EA"
ARROW = "#8F98A3"

STAGES = (
    ("P0", "输入与商务边界"),
    ("P1", "知识库取材"),
    ("P2", "大纲与测算口径"),
    ("P3", "逐块撰写"),
    ("P4", "装配与图件"),
    ("P5", "验收交付"),
)
STAGE_LEFTS = range(90, 1510, 244)
STAGE_WIDTH = 200


def draw_stage_band(draw, y, stage_font, body_font):
    for left, (stage, label) in zip(STAGE_LEFTS, STAGES):
        right = left + STAGE_WIDTH
        center = (left + right) // 2
        draw.rounded_rectangle(
            (left, y - 54, right, y + 54),
            radius=14, fill=PANEL, outline=BORDER, width=2,
        )
        draw.text((center, y - 16), stage, font=stage_font, fill=TEXT, anchor="mm")
        draw.text((center, y + 17), label, font=body_font, fill=TEXT, anchor="mm")


def draw_arrow(draw, source_stage, y, *, dashed=False):
    start = STAGE_LEFTS[source_stage] + STAGE_WIDTH + 6
    tip = STAGE_LEFTS[source_stage + 1] - 6
    base = tip - 9

    if dashed:
        for x in range(start, base, 9):
            draw.line((x, y, min(x + 4, base), y), fill=ARROW, width=2)
    else:
        draw.line((start, y, base, y), fill=ARROW, width=5)

    half_height = 5 if dashed else 7
    draw.polygon(((base, y - half_height), (tip, y), (base, y + half_height)), fill=ARROW)


def main():
    image = Image.new("RGB", (1600, 900), "white")
    draw = ImageDraw.Draw(image)
    title_font = ImageFont.truetype(FONT_PATH, 42, index=2)
    stage_font = ImageFont.truetype(FONT_PATH, 24, index=2)
    body_font = ImageFont.truetype(FONT_PATH, 22)
    small_font = ImageFont.truetype(FONT_PATH, 18)

    draw.text(
        (800, 70), "两层门：阶段门控，与产物级依赖",
        font=title_font, fill=TEXT, anchor="mm",
    )

    draw_stage_band(draw, 270, stage_font, body_font)
    for stage in range(len(STAGES) - 1):
        draw_arrow(draw, stage, 270)
    draw.text(
        (800, 359), "阶段门控：上一阶段没触碰 touch 文件，就进不去",
        font=small_font, fill=SMALL_TEXT, anchor="mm",
    )

    draw_stage_band(draw, 490, stage_font, body_font)
    for stage, dashed in ((0, True), (1, True), (2, False), (3, False), (4, True)):
        draw_arrow(draw, stage, 490, dashed=dashed)
    draw.text(
        (800, 579),
        "DRAFT_DEPENDS：草稿依赖哪些产物，写死在表里",
        font=small_font, fill=SMALL_TEXT, anchor="mm",
    )
    draw.text(
        (800, 616),
        "虚线 = 只读上游；实线 = 计入重算；未在表里声明的 → 不触发重算",
        font=small_font, fill=SMALL_TEXT, anchor="mm",
    )

    draw.line((90, 775, 1510, 775), fill=BORDER, width=1)
    draw.text(
        (800, 820), "阶段门控管的是顺序，产物级依赖管的是重算范围；两者都不能互相代替",
        font=body_font, fill=TEXT, anchor="mm",
    )
    image.save(OUTPUT_PATH, format="PNG")


if __name__ == "__main__":
    main()
