# 实测环境锁定

> 实测日期 **2026-09-22** ｜ 宿主 macOS Darwin 25.6.0（arm64）+ zsh
> 采集方式：逐条跑版本命令，输出原样抄录。未实测的不写。

| 件 | 实测版本 | 命令 | 路径 | MVP 是否用到 |
|---|---|---|---|---|
| uv | `uv 0.9.25 (38fcac0f3 2026-01-13)` | `uv --version` | `~/.local/bin/uv` | 是 |
| Python | `3.12.12 (main, Jan 13 2026, 17:48:58) [Clang 21.1.4]` | `uv run --python 3.12 python -c "import sys; print(sys.version)"` | uv 托管（系统 3.9 不用） | 是 |
| tectonic | `Tectonic 0.17.0` | `tectonic --version` | `/opt/homebrew/bin/tectonic` | 否（S6 切片） |
| poppler / pdftotext | `pdftotext version 26.04.0` | `pdftotext -v` | `/opt/homebrew/bin/pdftotext` | 否（后续 pdf_kit） |
| sandbox-exec | 存在（`-rwxr-xr-x root wheel 102368`，macOS 自带，不带版本号） | `ls -l /usr/bin/sandbox-exec` | `/usr/bin/sandbox-exec` | 否（受限重编译） |
| Codex CLI | `codex-cli 0.155.1` | `codex --version` | `CODEX_HOME=~/.codex`，模型 `gpt-6-astra` | 否 |
| Node | `v24.12.0` | `node --version` | nvm | 否（`package.json` 只放中文脚本名，无 node 依赖） |
| LibreOffice | 存在 | `ls /opt/homebrew/bin/soffice` | `/opt/homebrew/bin/soffice` | 否（后续可选） |

## Python 包

`requirements.txt` 用下限约束（`jsonschema>=4.23`、`pytest>=8`），每次 `uv run --with-requirements` 按需解析。
MVP 只依赖 `jsonschema` 与 `pytest`；`pandas/numpy/matplotlib/pypdf/pdfplumber/requests/bibtexparser/pylatexenc/sympy`
已写进 `requirements.txt` 供后续切片使用，**MVP 的测试不导入它们**。

首次解析后的精确版本由 uv 缓存；需要逐包钉死时在此表补 `uv pip compile` 的输出。

## 调用约定（唯一形式）

```bash
uv run --python 3.12 --with-requirements requirements.txt python <脚本或 -m pytest>
```

- tectonic 首次编译联网拉包；投稿包重编译走 `sandbox-exec` + `--only-cached`（设计稿 §十一），缓存副本与工具链白名单另锁。
- `latexdiff.pl` 随 `assets/templates/`（需本机 Perl），本切片未用。

## tectonic 实测（fable，2026-09-22）

- `tectonic --version` → `Tectonic 0.17.0`（Homebrew bottle `tectonic--0.17.0.arm64_tahoe`）
- 首编 IEEEtran（`\documentclass[journal]{IEEEtran}` + amsmath/graphicx/cite）成功：双栏、letter 幅面、1 页 PDF；首跑联网拉包约 5 分钟
- 用户缓存目录：`~/Library/Caches/TectonicProject.Tectonic/bundles/`（`tectonic -X show user-cache-dir`）；受限重编译时复制此目录并 `--only-cached`

## tectonic bundle 锁定（2D 实测，fable 2026-09-23）

- bundle URL：`https://relay.fullyjustified.net/default_bundle_v33.tar`
- bundle 摘要：`6ffe055852f8faf66c0acbe1a7fb27f87b869a90bad1204f3bf4d9683f597c7c`
- 摘要来源：`~/Library/Caches/TectonicProject.Tectonic/bundles/hashes/https,58,,47,,47,relay.fullyjustified.net,47,default_bundle_v33.tar`；`compile_paper.py` 用 `--bundle` 锁定，`check_compile` 对不上报 `bundle_digest_mismatch`(block)，未锁定报 `bundle_unlocked`(warn)
- 首编联网拉包：amssymb/amsfonts/booktabs/xcolor/color.cfg/IEEEtran.bst（≈7 s）+ T1 字体（≈24 s）；此后 `--only-cached` 可禁网
- bibtexparser 实装 2.0.1（`requirements.txt` 已改 `>=2.0`）

## Python 包实测版本（2F 回填，2026-09-23）

`uv run --python 3.12 --with-requirements requirements.txt python -c "import importlib.metadata as m; …"` 逐包 `m.version()` 原样抄录
（Python `3.12.12`，uv `0.9.25`；`requirements.txt` 仍用下限约束，这里记本机这一次解析出的版本）：

| 包 | 实测版本 | 切片 2 用在哪 |
|---|---|---|
| jsonschema | 4.26.0 | 全部 schema 校验 |
| referencing | 0.37.0 | jsonschema 的 `$ref` 注册表 |
| pytest | 9.1.1 | 回归测试 |
| pandas | 3.0.6 | `figure_kit.plot_data`（预期绘图数据） |
| numpy | 2.5.3 | 同上；`pdf_kit.pages`（水印像素） |
| matplotlib | 3.11.2 | `figure_kit`（出图 / 占位图） |
| pypdf | 6.19.0 | `pdf_kit` |
| pdfplumber | 0.11.10 | `pdf_kit.figure_probe` / `layout`（字号、版面） |
| pillow | 12.3.0 | PNG 实测尺寸、灰度预览、Codex `-i` 图片预检 |
| requests | 2.34.2 | `verify_bib.py`（Crossref / DataCite） |
| bibtexparser | 2.0.1 | `tex_kit.bib` |
| pylatexenc | 2.11 | 声明未用 |
| sympy | 1.14.0 | 声明未用 |

外部工具（2F 复核）：`pdftotext version 26.04.0`、`Tectonic 0.17.0`（bundle 见上节，未变）、`codex-cli 0.155.1`。

## Codex 调用实测（2F，2026-09-23）

- `--output-schema` 走 OpenAI 严格结构化输出：完整 `review_result.schema.json` 含 `allOf/if/then` → 服务端 400
  `invalid_json_schema`（"'allOf' is not permitted"）。`codex_call` 现在把 `schema_for_cli()` 生成的宽 schema
  （去条件、全属性 required、可选改可空）写进调用目录 `output_schema.cli.json` 交给 CLI，本地仍按完整 schema 校验。
- 画图沙箱（`workspace-write`）不许写 `~/.cache/uv`、没有网络：`uv run --with-requirements` 在沙箱里起不来，
  任务书改为首选控制器自己的解释器（`sys.executable`）。
- 2026-09-23 11:33 起 Codex 工作区额度用尽（"Your workspace is out of credits"）→ `auth_or_quota`，切片 2 改占位图模式（计划 §13）。

## W2 · LaTeX→Word 导出（opus 实测，2026-09-23）

| 件 | 实测版本 | 命令 | 路径 / 来源 | 用在哪 |
|---|---|---|---|---|
| pandoc | `pandoc 3.11`（Features: +server +lua） | `pandoc --version` | `/opt/homebrew/bin/pandoc`（Homebrew） | `export_docx.py`（`-f latex+raw_tex -t docx`，Lua 过滤器 `lib/docx_kit/harness.lua`）、`make_reference_docx.py`（`--print-default-data-file reference.docx`） |
| python-docx | 1.2.0 | `uv run … python -c "import importlib.metadata as m; print(m.version('python-docx'))"` | `requirements.txt`（下限不设） | 生成 `assets/templates/word/reference.docx` 样式；读回 docx（`docx_kit.docx_read`） |
| lxml | 6.1.3 | 同上（`m.version('lxml')`） | python-docx 的依赖 | docx XML 元素树 |
| typing_extensions | 4.16.0 | 同上 | python-docx 的依赖 | — |

pandoc 3.11 行为实测（决定实现的几条）：

- 段首 `\label{X}` → docx **段内**书签 `X`（`<w:p>` 里的 `w:bookmarkStart`）；`\phantomsection\label{X}` 同样；
  `\hypertarget{X}{}` → 两段**之间**的正文层空书签（不在任何段落里）。所以段落锚点用 `\label{P_<id>}`。
  但 `-f latex+raw_tex` 下段内 `\label` 读成 RawInline——由 `harness.lua` 换回空 Span（id 不变），书签照常生成。
- `\tag{n}` 被 texmath 接受、但 docx 写出器**丢掉**式号 → 式号改为在公式末尾写 `\qquad (n)`。
- `\ref` 对节/图/表按 **阿拉伯数字**解析，`\eqref` 解析成 `[标签]` → 编号由 `flatten` 按 IEEEtran 口径（节 I/II、小节 III-A、表 I、图 1、式 (1)）自己算。
- `thebibliography` 环境与 `\bibitem` 被跳过 → 参考文献由 `build/main.bbl` 转成编号段落。
- 不开 `raw_tex` 时认不得的命令被**静默丢掉**（`--verbose` 才有 `Skipped`）；开了 `raw_tex` 后由 Lua 过滤器把它们变成可见文字，`check_docx` 的 `docx_unresolved_command` 拦。

## W5 · Word = Markdown + 样式参数 + 脚本（opus 实测，2026-09-24）

| 件 | 实测版本 | 用在哪 |
|---|---|---|
| pandoc | `pandoc 3.11`（Features: +server +lua；Scripting engine: Lua 5.4） | `export_docx.py`：`flat.tex -f latex+raw_tex -t markdown-smart -s --wrap=preserve --lua-filter lib/docx_kit/to_markdown.lua` → `paper.md`；`render_docx.py`：`paper.md -f markdown-smart -t docx --reference-doc <由样式文件现生成> --lua-filter lib/docx_kit/harness.lua` |
| LibreOffice | `LibreOffice 26.2.3.2`（`soffice --version`） | `compare_layout` 的回退渲染器（Word 60 s 不返回 / 被拒时）；测试里固定用它 |
| Microsoft Word | 16.110（AppleScript 驱动，W3 起） | `compare_layout` 的首选渲染器 |

pandoc 3.11 行为实测（决定实现的几条）：

- md 方言固定 `markdown-smart`（写与读都关 smart）：开着 smart 读，pandoc 会把 `pp. 679`、`ed. Melbourne` 这类缩写后的空格改成不断行空格，
  文字就与 LaTeX 直转不同；关掉后弯引号 / 破折号 / 不断行空格按 Unicode 原样写进 md。
- LaTeX 读取器把 `{[}1{]}` 读成无属性 Span 包着的 `[` `1` `]`：`to_markdown.lua` 拆壳并字符串再输出为原样的 `[1]`（否则 md 里是 `\[1\]`）。
- 图的 `latex-placement` 属性会让 md 写出器退回 `<figure>` HTML：`to_markdown.lua` 去掉它，图才写成 `![题注](路径){#fig:x width=…}`。
- 陈列公式在 md 里不能含空行（`$$…$$` 跨段就断了）：`to_markdown.lua` 去掉 `equation` 外壳与空行，式号 `\qquad (n)` 换成公式后的 `{#eq:n}`
  （多行 `align` 换成 `\tag{n}`），`harness.lua` 渲染时换回 `\qquad (n)`，`ieee_layout` 再做成 Word 原生编号。
- Lua 过滤器读 JSON（图片路径表、样式参数文件）用 `pandoc.json.decode`。
- 真实项目回归：md 路线与「flat.tex 直转 + 同一份样式与实测几何」逐块文字、样式、书签、分节、式号完全相同（`test_w5_word_pipeline.py`）。
