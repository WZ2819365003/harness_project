# fixtures/bib —— 2E 文献夹具（S2 文献与定位 / S5 引用闸）

**测试全程离线。** `bib/cache/` 里是**真实 Crossref 响应**（2026-09-23 取，字段精简、结构不变），
文件名 = `sha256(请求 URL).json`，信封 `{kind, url, http_status, fetched_at, response}`。

| 键 | 来源（`南网AI智能大赛/初赛技术报告_v2/07_参考文献.md`） | 离线 verify_bib 的结果 |
|---|---|---|
| `hyndman2006` | [1] IJF 2006，原文献表带 DOI `10.1016/j.ijforecast.2006.03.001` | Crossref `works/<doi>` → verified |
| `ke2017` | [14] NeurIPS 2017 LightGBM，**无 DOI** | Crossref 题名检索（真实结果：无 ≥0.9 候选）→ unverified → 人工确认 |
| `csg2026` | [21] 南网赛题说明（内部材料） | 报告类无自动渠道 → unverified → 人工确认 |

- `bib/confirmations/*.txt`：**模拟**的人工确认文件（设计稿 §3.6：模拟确认只允许在测试项目）；真实项目里只能由人手写。
- `bib/materials/*.txt`：代表人工取得的依据材料（只取 sha256）。
- `responses/crossref_search_hyndman2006.json`：Hyndman 题名检索的真实响应，供「无 DOI → 检索自动核定 / 五条件反例」测试按需放进缓存。
- `config/positioning.md`：三行定位样例；`paper/sections/related_work.tex`：一句带 `[bib:]` 标记的比较句 + 一句未标记的比较句。
- 基线：`verify_bib --offline` → `bib_confirm csg2026` → `bib_confirm ke2017` → `bib_confirm hyndman2006 --claims-only`
  → `check_bib` review/submission 都 0；`check_citations` review 1（未复核比较句缺口）/ submission 2。
- 定位行与出版物页码/章节号仅作夹具示例，不是对原文的引证。
