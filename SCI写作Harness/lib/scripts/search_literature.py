#!/usr/bin/env python3
"""search_literature.py —— 按 `bib/queries.json` 跨源检索文献，合并进 `bib/candidates.json`（W10-B · S1_5）。

    search_literature.py [--queries bib/queries.json] [--sources crossref,arxiv,openalex[,s2]]
                         [--per-query 10] [--mailto you@example.org] [--timeout 20] [--retries 3]

**只在手动运行时联网**（不是闸、不在 runner 里自动跑）。驱动模型先据 `config/positioning.md` 与
`config/claims.json` 写 `bib/queries.json`（8–15 条，中英文），再跑本脚本，然后在 `candidates.json`
里逐条筛选（`triage`），纳入的建知识库笔记（见 `skills/文献检索与知识库/SKILL.md`）。

| 源 | 用法 |
|---|---|
| Crossref（主） | 缺省启用；`mailto` 进 User-Agent 与参数（polite pool） |
| arXiv | 缺省启用；Atom；两次请求相隔 ≥ 3 s |
| OpenAlex | 缺省启用；带 `mailto`，有 `OPENALEX_API_KEY` 就带 `api_key`；匿名检索常 503 → 退避重试，仍失败记 warn |
| Semantic Scholar（`s2`） | **只在设了 `S2_API_KEY` 时**缺省启用；显式点名而无 key → 不发请求、记 warn |

- **网络失败不是执行错误**：某源某检索式在重试后仍失败 → `source_unavailable` **warn**（退 1），其余结果照样落盘。
- **合并不覆盖筛选**：去重键 DOI（小写）→ arXiv id → 题名归一；已有条目的 `triage`、`kb_key` 永不改，
  本次没命中的已有条目原样保留（详见 `kb_kit.literature`）。
- 写入在项目锁 `台账/.lock` 内原子替换，写前过 `candidates.schema.json`，不过则一字不写（退 2）。
- 一条命中都没有、且原来没有 `candidates.json` → 不建空文件（产物缺失让 S1_5 看得见「还没检索出东西」）。

| rule | severity | 什么意思 |
|---|---|---|
| `queries_missing` / `queries_invalid` | error | 没有检索式文件 / 不过 `queries.schema.json` |
| `source_unknown` | error | `--sources` 里有不认识的源 |
| `candidates_invalid` | error | 已有 `candidates.json` 坏了，或合并结果不过 schema（一字不写） |
| `source_unavailable` | warn | 某源某检索式重试后仍失败（503/429/超时/连接失败/4xx/解析失败），或 s2 无 key |
| `mailto_missing` | warn | 用 Crossref/OpenAlex 却没有邮箱（`--mailto` 或 `config/paper.json.contact_email`） |

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/search_literature.py
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import store  # noqa: E402
from core.paths import project_paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from kb_kit import literature as L  # noqa: E402
from tex_kit import bib as B  # noqa: E402

QUERIES_REL = "bib/queries.json"
CANDIDATES_REL = "bib/candidates.json"
DEFAULT_PER_QUERY = 10
HTTP_TIMEOUT_S = 20.0

# —— 注入点（测试 monkeypatch 这几个；运行时就是真网络与真时钟）——
monotonic = time.monotonic
sleep = time.sleep


def today() -> str:
    return date.today().isoformat()


def http_get(url: str, *, headers: dict[str, str], timeout: float) -> tuple[int, str]:
    """唯一的网络出口。"""
    import requests

    resp = requests.get(url, headers=headers, timeout=timeout)
    return resp.status_code, resp.text


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--queries", default=QUERIES_REL, help=f"检索式文件（相对项目根，缺省 {QUERIES_REL}）")
    parser.add_argument("--sources", default=None,
                        help="逗号分隔：crossref,arxiv,openalex,s2（缺省 crossref,arxiv,openalex；设了 S2_API_KEY 再加 s2）")
    parser.add_argument("--per-query", type=int, default=DEFAULT_PER_QUERY, help="每源每条检索式取几条（缺省 10）")
    parser.add_argument("--mailto", default=None, help="礼貌池邮箱（缺省 config/paper.json 的 contact_email）")
    parser.add_argument("--timeout", type=float, default=HTTP_TIMEOUT_S, help="单次请求超时秒数（缺省 20）")
    parser.add_argument("--retries", type=int, default=3, help="429/5xx/网络异常的重试次数（缺省 3，退避 2/4/8 s）")


def _contact_email(config_dir: Path) -> str | None:
    try:
        paper = json.loads((config_dir / "paper.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    email = paper.get("contact_email") if isinstance(paper, dict) else None
    return email.strip() if isinstance(email, str) and email.strip() else None


def main(args: argparse.Namespace) -> GateResult:
    P = project_paths()
    root = P["root"]
    target = args.target

    if args.sources:
        sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    else:
        sources = ["crossref", "arxiv", "openalex"] + (["s2"] if os.environ.get("S2_API_KEY") else [])
    unknown = [s for s in sources if s not in L.SOURCES]
    if unknown or not sources:
        return GateResult.error(target, "source_unknown",
                                f"不认识的源：{', '.join(unknown) or '(空)'}（只能是 {', '.join(L.SOURCES)}）")
    if args.per_query < 1:
        return GateResult.error(target, "source_unknown", "--per-query 必须 ≥ 1")

    qpath = (root / args.queries).resolve()
    qrel = args.queries
    if not qpath.is_file():
        return GateResult.error(target, "queries_missing",
                                f"没有检索式文件 {qrel}：先据 config/positioning.md 与 config/claims.json 写 8–15 条"
                                f"（格式见 assets/schemas/queries.schema.json）", file=qrel)
    try:
        qdoc = json.loads(qpath.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        return GateResult.error(target, "queries_invalid", f"{qrel} 不是合法 JSON：{exc}", file=qrel)
    errs = B.schema_errors(qdoc, "queries.schema.json")
    if errs:
        return GateResult.error(target, "queries_invalid",
                                f"{qrel} 不过 queries.schema.json：" + "；".join(
                                    f"{'/'.join(map(str, p)) or '(顶层)'}: {m}" for p, m in errs[:5]), file=qrel)
    ids = [q["id"] for q in qdoc["queries"]]
    if len(set(ids)) != len(ids):
        return GateResult.error(target, "queries_invalid", f"{qrel} 里检索式 id 重复", file=qrel)

    result = GateResult(target=target)
    mailto = args.mailto or _contact_email(P["config"])
    if not mailto and any(s in ("crossref", "openalex") for s in sources):
        result.add(Finding(file="config/paper.json", line=0, rule="mailto_missing", severity="warn",
                           message="没有礼貌池邮箱（--mailto 或 config/paper.json 的 contact_email）：Crossref/OpenAlex "
                                   "会把请求放进公共池，更慢、更容易被限流"))

    outcome = L.search(
        qdoc["queries"], sources,
        fetch=lambda url, *, headers, timeout: http_get(url, headers=headers, timeout=timeout),
        sleep=lambda s: sleep(s), monotonic=lambda: monotonic(),
        per_query=args.per_query, mailto=mailto,
        keys={"s2": os.environ.get("S2_API_KEY") or None, "openalex": os.environ.get("OPENALEX_API_KEY") or None},
        timeout=args.timeout, retries=max(0, args.retries),
    )
    for f in outcome.failures:
        result.add(Finding(
            file=qrel, line=0, rule="source_unavailable", severity="warn",
            message=(f"{f['source']} 对检索式 {f['query_id']} 不可用（{f['attempts']} 次尝试）：{f['detail']}；"
                     f"其余源的结果照常合并。稍后重跑本脚本即可补上（合并不会覆盖已做的筛选）"),
            extra=dict(f)))

    cpath = P["bib"] / "candidates.json"
    stats = {"new": 0, "merged": 0}
    if outcome.hits or cpath.is_file():
        def mutate(current: Any) -> dict[str, Any]:
            if current is not None and B.schema_errors(current, "candidates.schema.json"):
                raise ValueError(f"已有 {CANDIDATES_REL} 不过 candidates.schema.json；先修好它（不会覆盖）")
            new, st = L.merge_candidates(current, outcome.hits, retrieved_on=today())
            errs2 = B.schema_errors(new, "candidates.schema.json")
            if errs2:
                raise ValueError("合并结果不过 candidates.schema.json：" + "；".join(
                    f"{'/'.join(map(str, p))}: {m}" for p, m in errs2[:5]))
            stats.update(st)
            return new

        try:
            store.locked_update(cpath, mutate, root=root, default=None)
        except (ValueError, store.StoreError) as exc:
            return GateResult.error(target, "candidates_invalid", str(exc), file=CANDIDATES_REL)

    if not args.json:
        for key in sorted(outcome.counts):
            print(f"  {key}: {outcome.counts[key]} 条")
        total = len(json.loads(cpath.read_text(encoding="utf-8"))["candidates"]) if cpath.is_file() else 0
        print(f"命中 {len(outcome.hits)} 条（新增 {stats['new']}、并入已有 {stats['merged']}）；"
              f"{CANDIDATES_REL} 现有候选 {total} 条；源不可用 {len(outcome.failures)} 处")
    return result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="按 bib/queries.json 跨源检索（Crossref/arXiv/OpenAlex/[S2]），合并进 bib/candidates.json（不覆盖筛选）",
        prog="search_literature.py",
        add_arguments=_add_arguments,
    )
