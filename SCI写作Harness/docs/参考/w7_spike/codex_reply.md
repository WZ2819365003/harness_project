已完成：[脚本](<./make_fig1.py>) · [矢量 PDF](<./out/fig1.pdf>) · [600 dpi PNG](<./out/fig1.png>)。

已核验：画幅 7.16 × 4.78 英寸，PNG 为 4296 × 2868；PDF 无位图，已嵌入宋体和 Times New Roman；最小字号 7 pt。渲染检查通过，`python -c` 已确认 PDF 存在。

1. **最值得保留的视觉手法**：三个面板的清晰分工、三行流程的横向对齐、淡填充与深描边，以及矩阵和迷你曲线对输入输出的直观表达。

2. **复刻最难的三处及处理办法**：
   - **中英文混排**：使用 Times New Roman 优先、宋体逐字回退，保持数字与中文各自的字体。
   - **密集布局与连线对齐**：统一英寸坐标，将节点集中为常量表，利用左右中点连接直角折线。
   - **小尺寸下的细节清晰度**：控制线宽与箭头比例，矩阵、曲线、求和符号全部用矢量图元绘制，并检查 PDF 渲染结果。

3. **可复用原语库建议签名**：

```python
panel(ax, bounds, letter, title)
box(ax, bounds, text, *, tone="blue", fontsize=8.5)
arrow(ax, start, end, *, color, linewidth=0.65, head=4.4)
elbow(ax, points, *, color, linewidth=0.65, head=4.4)
matrix_glyph(ax, bounds, *, rows=3, cols=8, edgecolor, caption=None)
sparkline(ax, bounds, values, *, title, last_day, color)
sum_node(ax, center, *, radius=0.077)
timeline(ax, train_bounds, predict_bounds, *,
         cutoff_x, axis_y, bottom_y, top_y)
```

环境说明：指定的 `uv run` 命令触发本机 macOS 系统配置崩溃；最终使用已有 uv 缓存环境中的 Python 3.12 成功运行脚本并完成核验。