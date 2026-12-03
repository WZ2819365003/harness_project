"""文献检索与知识库（W10-B · S1_5）的纯函数层。

- `literature`：Crossref / arXiv / OpenAlex / Semantic Scholar 的请求 URL、响应解析、去重合并、
  带限速与退避的检索循环（网络出口由调用方注入，本模块不自己联网）；
- `notes`：`notes.md` 的固定标题、可引句解析、词数；
- `kb`：`bib/kb/<key>/` 目录约定、meta 来源复核、许可判定、索引、家族缓存。
"""
