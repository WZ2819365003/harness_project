"""文风画像工具箱（W10-A；计划 `docs/superpowers/plans/2026-09-27-W10-文献知识库与写作画像.md` §W10-A）。

- `text`：纯文本度量（词、句、引用号、限定语、拼写体系、贡献条目形态、路线图句、比较词）；
- `document`：统一的文档模型 `Document`，以及 TeX（`build/docx/flat.tex` 或 `paper/sections/*.tex` + `refs.bib`）读入；
- `pdf_document`：投稿 PDF → `Document`（pdfplumber 按栏、按字号取行；正文 = 正文字号的行）；
- `measure`：`Document` → 统计量（`measure_document`）、多篇合成画像（`aggregate`）、阈值（`derive_thresholds`）。

**只存数字**：画像里没有任何一句范例原文、题名或文件名；来源只记 PDF 的 sha256。
"""
