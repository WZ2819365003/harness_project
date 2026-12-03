"""LaTeX→Word 导出与回收（W2；W5：Word = Markdown 正文 + 样式参数文件 + 渲染脚本）。

- `flatten`：`paper/main.tex` → pandoc 友好的单文件 flat.tex（`\\EV`/`\\MF` 渲染成最终文字、`\\cite` → `[n]`、
  IEEE 编号、段落书签锚点、未知命令报错清单）；
- `bbl`：`build/main.bbl` → 编号参考文献与引用编号；
- `docx_read`：读 docx（段落/表格/书签/公式/图），按书签切段——`check_docx` 与 `word_diff` 共用；
- `word_style`（W5）：样式参数文件 `assets/word_styles/*.json` 的读取、校验、固定几何、生效样式（实测几何覆盖几何类字段）、
  表达式解析、落 docx 样式表——**Word 版式的全部数值都在样式文件里**；
- `markdown`（W5）：`tex_to_markdown`（flat.tex → paper.md，`to_markdown.lua`）与 `render_markdown`（paper.md + 样式文件 →
  docx：现生成 reference.docx → pandoc → ieee 双栏后处理）；`render_docx.py` 与 `export_docx.py` 共用；
- `make_reference_docx`：由样式参数文件生成 pandoc 的 reference.docx（入库的 `assets/templates/word/reference.docx` 是单栏样式的生成物）；
- `to_markdown.lua` / `harness.lua`：pandoc Lua 过滤器——前者把 flatten 的标记换成 md 约定写法，后者渲染时换回来
  （未识别的原始 TeX 可见化、摘要/Index Terms/参考文献段落样式、式号、首字下沉、跨栏；非 ieee 版式去掉版式标记）；
- `ooxml`（W5）：OOXML 元素与 schema 顺序小工具；
- `checks`：残留命令 / 引用检查与 IEEE 版式四条（`check_docx`、`render_docx` 共用）；
- `geometry`（W3）：从编译 PDF 实测版心几何（页边距、栏宽、栏间距、行距、标题区基线…）→ `build/docx/layout_geometry.json`，并换算成 Word 参数
  （缺的字段与标称版心取样式文件）；
- `ieee_layout`（W3；W5 数值全读样式文件）：pandoc 产出的 docx → IEEE 双栏版式后处理（分节、页面、断字、样式、首字下沉、Word 原生编号
  陈列公式、图宽、三线表、参考文献悬挂缩进；书签不动）；`read_layout` 给 `check_docx` 的只读视图；
- `render`（W3）：docx → PDF，优先真 Microsoft Word（AppleScript），失败/超时回退 LibreOffice——`compare_layout` 用。

**不自动写回 LaTeX**：Word 里改过的数字必须回到证据台账 / 方法事实表，再经 `\\EV` / `\\MF` 进正文。
"""
