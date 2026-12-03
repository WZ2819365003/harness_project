# 任务：用 matplotlib 脚本复刻附图（reference_fig1.png）

附图是一张由图像模型生成的技术报告总体框架图（中文）。请写一个 **纯 matplotlib** 脚本 `make_fig1.py`，
在本目录运行后生成 `out/fig1.pdf`（矢量）和 `out/fig1.png`（600 dpi），**尽可能逼近附图的版式与观感**：

- 画幅 7.16 in 宽（IEEE 双栏），高度按内容定（约 4.6–4.8 in）；基准字号 8 pt，任何文字不小于 7 pt。
- 全矢量：只能用 patches / lines / text / annotate，不得嵌入位图，不得 `set_rasterized`。
- 字体：中文用本机可用的宋体族（依次尝试 "Songti SC"、"STSong"、"SimSun"），英文/数字用 Times New Roman；
  `pdf.fonttype = 42`。
- 结构要素必须齐全：三个带圆角边框的分区面板 (a)(b)(c) 与粗体面板字母；圆角矩形节点（淡色填充 + 同色系较深描边，
  描边约 0.6 pt）；细线直角折线箭头；⊕ 求和节点；三个「输入示意」色块矩阵（3 行 × 8 列，三种淡色）；右侧三条迷你曲线
  小图（带简化坐标轴与「1 … 28」刻度）；(b) 里的训练/预测时间轴与截止日虚线；(c) 里的三个检查项。
- 文字内容逐字照抄附图；配色可以用自己的淡色系（不必逐像素相同），但要保持「淡填充 + 深描边同色系」的层次。
- 布局用**英寸坐标**（一个占满画幅的 Axes，`ax.set_xlim(0, W)`、`ax.set_ylim(0, H)`，`set_axis_off()`），
  节点坐标写成常量表，便于后续改成通用函数。请把重复的绘制封装成函数：`panel()`, `box()`, `arrow()`, `elbow()`,
  `matrix_glyph()`, `sparkline()`, `sum_node()`, `timeline()`。
- 运行 `python make_fig1.py` 直到无报错，并用 `python -c` 检查 `out/fig1.pdf` 存在。最后在回复中列出：
  (1) 你认为附图的哪些视觉手法最值得保留；(2) 用 matplotlib 复刻时最难的三处及你的处理办法；
  (3) 若要做成可复用的原语库，建议的函数签名。

环境：`uv run --python 3.12 --with matplotlib --with numpy python make_fig1.py`（本目录无 venv，请用这个命令运行）。
