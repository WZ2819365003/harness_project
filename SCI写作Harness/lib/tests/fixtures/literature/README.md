# fixtures/literature —— W10-B 文献检索夹具（测试全程离线）

`search_literature.py` 的测试把网络出口（`http_get`）换成按 URL 分派的假取回器，读这里的录制响应。

| 文件 | 来源 | 用途 |
|---|---|---|
| `crossref_q1.json` | 2026-09-27 实取 `api.crossref.org/works?query=lunar calendar holiday load forecasting&rows=3`（摘要截短、作者留前 3 位、link 留 1 条；结构不变） | q1 的 Crossref 命中（含 CC BY 许可的一条） |
| `crossref_q2.json` | 2026-09-27 实取 `…query=probabilistic electric load forecasting tutorial review&rows=2`（同上精简） | q2；第 1 条 Hong & Fan (2016) 与 OpenAlex 同 DOI → DOI 去重 |
| `arxiv_q1.xml` | 2026-09-27 实取 `export.arxiv.org/api/query?search_query=all:holiday AND all:load AND all:forecasting&max_results=3`（summary 截短） | arXiv Atom 解析；两条带 `arxiv:doi` |
| `openalex_503.json` | 2026-09-27 实取 OpenAlex 匿名检索的 503 响应体（带 mailto 也一样） | 源不可用 → 退避重试 → `source_unavailable` warn |
| `openalex_q2.json` | **构造的**检索信封；`results[0]` 是实取的 `works/doi:10.1016/j.ijforecast.2015.11.011`（字段精简） | OpenAlex 解析与 DOI 去重 |
| `s2_q1.json` | **构造的**（按 Semantic Scholar Graph API `paper/search` 的形状；DOI `10.9999/…` 是假的） | 只有设了 `S2_API_KEY` 才会查；第 1 条与 arXiv 的 2310.15662 只能按题名归一去重 |
| `queries.json` | 测试用检索式（2 条） | — |

摘要只保留前 160–200 字符（「…[trimmed]」）：夹具只需要「有摘要」，不需要原文。
