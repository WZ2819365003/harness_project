"""Render the two-stage writing workflow as a 1600 × 900 PNG."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


FONT_PATH = "/System/Library/Fonts/Hiragino Sans GB.ttc"
OUTPUT_PATH = Path(__file__).resolve().parents[1] / "writing.png"
TEXT = "#1A1D23"
SECONDARY = "#7A828C"
PANEL = "#F6F7F9"
BORDER = "#E3E6EA"
ARROW = "#8F98A3"

MAIN_AGENT = (120, 165, 1200, 220)
AGENT_BOXES = ((120, 255, 455, 350), (495, 255, 830, 350), (870, 255, 1200, 350))
ELEMENT_REVIEW = (120, 385, 1200, 438)
STYLE_REVIEW = (120, 470, 1200, 523)
SECOND_STAGE_TOP = 590
ENHANCEMENT_STEPS = (
    ((120, 635, 500, 715), "按修订后提示词生图", "只改图，不动正文"),
    ((535, 635, 915, 715), "图件装配", "按冻结清单落位"),
    ((950, 635, 1330, 715), "图—文对账", "表头一行率 · 编号对齐"),
)


def midpoint(bounds):
    left, top, right, bottom = bounds
    return (left + right) / 2, (top + bottom) / 2


def draw_panel(draw, bounds, radius=12):
    draw.rounded_rectangle(bounds, radius=radius, fill=PANEL, outline=BORDER, width=2)


def draw_down_arrow(draw, x, start_y, tip_y):
    base_y = tip_y - 9
    draw.line((x, start_y, x, base_y), fill=ARROW, width=2)
    draw.polygon(((x - 5, base_y), (x + 5, base_y), (x, tip_y)), fill=ARROW)


def draw_right_arrow(draw, y, start_x, tip_x):
    base_x = tip_x - 9
    draw.line((start_x, y, base_x, y), fill=ARROW, width=2)
    draw.polygon(((base_x, y - 5), (base_x, y + 5), (tip_x, y)), fill=ARROW)


def main():
    image = Image.new("RGB", (1600, 900), "white")
    draw = ImageDraw.Draw(image)
    title_font = ImageFont.truetype(FONT_PATH, 42, index=2)
    body_font = ImageFont.truetype(FONT_PATH, 24, index=2)
    label_font = ImageFont.truetype(FONT_PATH, 20, index=2)
    small_font = ImageFont.truetype(FONT_PATH, 18)
    note_font = ImageFont.truetype(FONT_PATH, 22)

    draw.text((800, 70), "撰写：两阶段不可倒 · 多代理并行", font=title_font, fill=TEXT, anchor="mm")

    stage_labels = (
        ((120, 118, 430, 152), 120, 1530, "第一阶段：纯正文，禁用图片"),
        ((120, 588, 330, 622), SECOND_STAGE_TOP, 1330, "第二阶段：图表增强"),
    )
    for bounds, top, right, label in stage_labels:
        draw.line((bounds[2] + 16, top, right, top), fill=BORDER, width=2)
        draw_panel(draw, bounds, radius=17)
        draw.text(midpoint(bounds), label, font=label_font, fill=TEXT, anchor="mm")

    flow_x, _ = midpoint(MAIN_AGENT)
    agent_centers = tuple(midpoint(bounds)[0] for bounds in AGENT_BOXES)
    branch_y, merge_y = 234, 366
    draw.line((flow_x, MAIN_AGENT[3], flow_x, branch_y), fill=ARROW, width=2)
    draw.line((agent_centers[0], branch_y, agent_centers[-1], branch_y), fill=ARROW, width=2)
    for agent_x, bounds in zip(agent_centers, AGENT_BOXES):
        draw_down_arrow(draw, agent_x, branch_y, bounds[1])
        draw.line((agent_x, bounds[3], agent_x, merge_y), fill=ARROW, width=2)
    draw.line((agent_centers[0], merge_y, agent_centers[-1], merge_y), fill=ARROW, width=2)
    draw_down_arrow(draw, flow_x, merge_y, ELEMENT_REVIEW[1])
    draw_down_arrow(draw, flow_x, ELEMENT_REVIEW[3], STYLE_REVIEW[1])
    draw_down_arrow(draw, flow_x, STYLE_REVIEW[3], SECOND_STAGE_TOP)

    bands = (
        (MAIN_AGENT, "主代理：拆块 · 派发 · 收审 · 统一落盘"),
        (ELEMENT_REVIEW, "要素审：契约五要素齐不齐"),
        (STYLE_REVIEW, "写法审：对着范例判颗粒度"),
    )
    for bounds, label in bands:
        draw_panel(draw, bounds)
        draw.text(midpoint(bounds), label, font=body_font, fill=TEXT, anchor="mm")

    for bounds in AGENT_BOXES:
        draw_panel(draw, bounds)
        x, y = midpoint(bounds)
        draw.text((x, y - 15), "写作子代理", font=body_font, fill=TEXT, anchor="mm")
        draw.text((x, y + 16), "冷启动 · 任务书内联事实与契约", font=small_font, fill=SECONDARY, anchor="mm")

    review_gap_y = (ELEMENT_REVIEW[3] + STYLE_REVIEW[1]) / 2
    stage_gap_y = (STYLE_REVIEW[3] + SECOND_STAGE_TOP) / 2
    draw.text((flow_x + 68, review_gap_y), "顺序不可反", font=small_font, fill=SECONDARY, anchor="mm")
    draw.text((flow_x - 165, stage_gap_y), "text 闸：写法审通过才准入", font=note_font, fill=SECONDARY, anchor="mm")

    boundary = (1250, 255, 1530, 523)
    boundary_x, _ = midpoint(boundary)
    draw_panel(draw, boundary)
    draw.text((boundary_x, 288), "子代理的边界", font=label_font, fill=TEXT, anchor="mm")
    for y, label in ((341, "串味黑名单"), (406, "事实基线"), (471, "流程冻结.json")):
        draw.text((boundary_x, y), label, font=note_font, fill=SECONDARY, anchor="mm")

    for bounds, label, detail in ENHANCEMENT_STEPS:
        draw_panel(draw, bounds)
        x, y = midpoint(bounds)
        draw.text((x, y - 13), label, font=body_font, fill=TEXT, anchor="mm")
        draw.text((x, y + 14), detail, font=small_font, fill=SECONDARY, anchor="mm")
    for (left, _, _), (right, _, _) in zip(ENHANCEMENT_STEPS, ENHANCEMENT_STEPS[1:]):
        _, y = midpoint(left)
        draw_right_arrow(draw, y, left[2], right[0])

    draw.text(
        (800, 800),
        "子代理不许自拟契约精简版；那一次 45 处返工就是这么来的",
        font=note_font,
        fill=SECONDARY,
        anchor="mm",
    )
    image.save(OUTPUT_PATH, format="PNG")


if __name__ == "__main__":
    main()
