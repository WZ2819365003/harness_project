"""W10-B 测试的共用助手（文献检索与知识库）。

不是测试文件（没有 `test_` 前缀）。三件事：

1. `write_kb_entry()`：在 tmp 项目里按目录约定写一条知识库 `bib/kb/<key>/`（meta 的 sha256 现算）；
2. `full_notes()`：七个固定标题齐全、可引句合规的 notes.md；
3. `FakeHttp`：按 URL 子串分派的假网络出口，读 `fixtures/literature/` 的录制响应，并记下每次请求。

**一律在 tmp 副本上做变异**（`conftest.tmp_project`）。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).resolve().parent / "fixtures"
LIT = FIXTURES / "literature"


#: 缺省摘要含 `full_notes()` 第一条可引句（定位 abstract）的原句：W10-D 起 `check_kb` 核可引句逐字在存档摘要里
#: （`kb_quote_mismatch`）；第二条定位 p.3 §2、只存摘要时无从核，不报。
DEFAULT_ABSTRACT = ("We present a methodology for probabilistic load forecasting. Results show that the proposed "
                    "methodology outperforms two multiple linear regression based benchmarks.")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def full_notes(key: str, *, quotes: list[str] | None = None) -> str:
    """七个标题齐全的 notes.md。`quotes` 给「可引句」下的原样列表行（缺省两条合规的）。"""
    qs = quotes if quotes is not None else [
        '- "the proposed methodology outperforms two multiple linear regression based benchmarks" (abstract)',
        '- “holiday effects are modelled explicitly” (p.3 §2)',
    ]
    return "\n".join([
        f"# {key}",
        "",
        "## 问题",
        "节假日负荷预测（测试夹具的概括，不是对原文的引证）。",
        "",
        "## 方法",
        "线性模型 + 节假日哑变量。",
        "",
        "## 数据",
        "GEFCom2014 负荷轨道。",
        "",
        "## 指标",
        "pinball loss。",
        "",
        "## 关键数字",
        "未记录（夹具）。",
        "",
        "## 与本文主张的关系",
        "背景：节假日效应的常见处理。",
        "",
        "## 可引句",
        *qs,
        "",
    ])


def write_kb_entry(
    root: Path,
    key: str,
    *,
    doi: str | None = "10.1016/j.ijforecast.2016.01.001",
    title: str = "Lasso estimation for GEFCom2014 probabilistic electric load forecasting",
    year: int | None = 2016,
    abstract: str | None = DEFAULT_ABSTRACT,
    notes: str | None = "__full__",
    fulltext: str | None = None,
    license: str | None = "https://www.elsevier.com/tdm/userlicense/1.0/",
    fulltext_allowed: bool = False,
    basis: dict[str, Any] | None = None,
    source_url: str = "https://doi.org/10.1016/j.ijforecast.2016.01.001",
    retrieved_on: str = "2026-09-27",
    meta_overrides: dict[str, Any] | None = None,
    write_meta: bool = True,
) -> Path:
    """写一条 `bib/kb/<key>/`；meta 的 `stored_files` 按实际写下的文件现算 sha256。"""
    d = root / "bib" / "kb" / key
    d.mkdir(parents=True, exist_ok=True)
    stored: dict[str, str] = {}
    if abstract is not None:
        (d / "abstract.txt").write_text(abstract, encoding="utf-8")
        stored["abstract.txt"] = sha256_text(abstract)
    if fulltext is not None:
        (d / "fulltext.txt").write_text(fulltext, encoding="utf-8")
        stored["fulltext.txt"] = sha256_text(fulltext)
    if notes is not None:
        (d / "notes.md").write_text(full_notes(key) if notes == "__full__" else notes, encoding="utf-8")
    if write_meta:
        meta: dict[str, Any] = {
            "version": 1,
            "key": key,
            "doi": doi,
            "title": title,
            "year": year,
            "venue": "International Journal of Forecasting",
            "source_url": source_url,
            "license": license,
            "retrieved_on": retrieved_on,
            "stored_files": stored,
            "fulltext_allowed": fulltext_allowed,
            "fulltext_basis": basis or {"kind": "not_allowed",
                                        "detail": "出版社 TDM 许可，不是开放许可：只存摘要"},
        }
        meta.update(meta_overrides or {})
        (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return d


def read_json(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8"))


def write_json(p: Path, doc: Any) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


class FakeHttp:
    """假网络出口：`routes` = `[(URL 子串, 状态码, 夹具文件名或原文)]`，按顺序第一条命中者回。

    同一路由可给一个**序列**（`[(状态码, 夹具), …]`）：依次回，回完停在最后一个（模拟 503 → 503 → 200）。
    `calls` 记下每次请求的 `(url, headers)`。没有路由命中 → 抛 `AssertionError`（测试不许漏网）。
    """

    def __init__(self, routes: list[tuple[str, Any]]) -> None:
        self.routes = [(needle, list(resp) if isinstance(resp, list) else [resp]) for needle, resp in routes]
        self.calls: list[tuple[str, dict[str, str]]] = []

    @staticmethod
    def _body(spec: str) -> str:
        p = LIT / spec
        return p.read_text(encoding="utf-8") if p.is_file() else spec

    def __call__(self, url: str, *, headers: dict[str, str], timeout: float) -> tuple[int, str]:
        self.calls.append((url, dict(headers)))
        for needle, seq in self.routes:
            if needle in url:
                status, spec = seq.pop(0) if len(seq) > 1 else seq[0]
                if isinstance(spec, BaseException):
                    raise spec
                return status, self._body(spec)
        raise AssertionError(f"FakeHttp 没有路由命中：{url}")

    def urls(self, needle: str = "") -> list[str]:
        return [u for u, _ in self.calls if needle in u]
