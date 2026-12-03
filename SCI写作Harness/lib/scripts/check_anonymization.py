#!/usr/bin/env python3
"""S6 匿名闸（最小，只读）：匿名投稿时 PDF 文字层与元数据里不得有作者名、单位、邮箱（切片 2 §3D）。

| rule | severity | 判什么 |
|---|---|---|
| `anonymization_leak` | block | 匿名投稿，而 `build/paper.pdf` 的文字层（全部页）或元数据（`pdfinfo` 的 Title/Author/Subject/Keywords/Creator…）里出现了作者名 / 单位 / 邮箱 |
| `anonymization_unverifiable` | block | 匿名投稿，但 `config/authorship.json` 与 `paper.json.authors[]` 都没有——查什么都不知道 |
| `pdf_missing` | block | 匿名投稿且没有 `build/paper.pdf` |

匿名 ⇔ `config/paper.json` 的 `anonymous: true`，或 `submission_mode: "double_blind"`。否则本闸 0 条命中。
比对口径：大小写不敏感、空白与 `~` 归一（PDF 里姓名常被断行）；探针短于 3 个字符的跳过。
2G 起 `build_main_tex` 在匿名项目里自动生成匿名作者块（`Anonymous (trial draft)` / `Anonymous`，无脚注、
无简介）：按匿名视图重建并重编译后本闸应为 0；仍用署名 PDF 的匿名项目照旧阻断（反例见 test_2d_anonymization）。
探针用子串比对，所以正文里恰好出现与占位作者名相同的字样（如 `Author A`）同样算泄露——宁严勿松。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from pdf_kit import compile_log as CL  # noqa: E402
from pdf_kit import layout  # noqa: E402

_WS = re.compile(r"\s+")
_KIND_ZH = {"name": "作者名", "affiliation": "单位", "email": "邮箱"}


def _norm(s: str) -> str:
    return _WS.sub(" ", s.replace("~", " ")).strip().lower()


def is_anonymous(paper: dict) -> bool:
    return paper.get("anonymous") is True or str(paper.get("submission_mode", "")).lower() == "double_blind"


def identity_probes(root: Path, paper: dict) -> list[tuple[str, str]] | None:
    """`[(种类, 探针文本)]`；两处都没有作者信息 → None。"""
    f = paths.project_paths(root)["config"] / "authorship.json"
    authors = None
    if f.is_file():
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"config/authorship.json 不是合法 JSON（{exc}）") from exc
        authors = doc.get("authors") if isinstance(doc, dict) else None
    if not authors:
        authors = paper.get("authors")
    if not isinstance(authors, list) or not authors:
        return None
    probes: list[tuple[str, str]] = []
    for a in authors:
        a = {"name": a} if isinstance(a, str) else (a if isinstance(a, dict) else {})
        for kind in ("name", "affiliation", "email"):
            v = str(a.get(kind, "") or "").strip()
            if v and (kind, v) not in probes:
                probes.append((kind, v))
    return probes


def main(args: argparse.Namespace) -> GateResult:
    root = paths.data_root()
    result = GateResult(target=args.target)
    paper = layout.load_paper_config(root)
    if not is_anonymous(paper):
        return result

    probes = identity_probes(root, paper)
    if probes is None:
        result.add(Finding(
            file="config/authorship.json", line=0, rule="anonymization_unverifiable", severity="block",
            message="匿名投稿，但 config/authorship.json 与 paper.json.authors[] 都没有作者信息：泄露无从查起",
        ))
        return result
    pdf = CL.build_files(root)["pdf"]
    if not pdf.is_file():
        result.add(Finding(file="build/paper.pdf", line=0, rule="pdf_missing", severity="block",
                           message="匿名投稿但 build/paper.pdf 不存在：先跑 compile_paper.py"))
        return result

    from pdf_kit.common import run_pdfinfo
    from pdf_kit.pages import page_texts

    pages = [_norm(t) for t in page_texts(pdf)]
    meta = {k: _norm(v) for k, v in run_pdfinfo(pdf).metadata.items()
            if k not in ("Pages", "Page size", "Page rot", "File size", "PDF version", "Encrypted",
                         "Optimized", "Tagged", "Form", "JavaScript", "Suspects", "UserProperties")}
    for kind, value in probes:
        needle = _norm(value)
        if len(needle) < 3:
            continue
        hits_pages = [i + 1 for i, t in enumerate(pages) if needle in t]
        hits_meta = [k for k, v in meta.items() if needle in v]
        if hits_pages or hits_meta:
            where = []
            if hits_pages:
                where.append(f"第 {', '.join(map(str, hits_pages[:5]))} 页文字层")
            if hits_meta:
                where.append(f"元数据 {', '.join(hits_meta)}")
            result.add(Finding(
                file="build/paper.pdf", line=hits_pages[0] if hits_pages else 0,
                rule="anonymization_leak", severity="block",
                message=f"匿名投稿的 PDF 泄露了{_KIND_ZH[kind]}「{value}」：{'；'.join(where)}",
                extra={"kind": kind, "value": value, "pages": hits_pages, "metadata_fields": hits_meta},
            ))
    return result


if __name__ == "__main__":
    run_gate_main(main, description="S6 匿名闸（最小）：匿名投稿时 PDF 文字层与元数据不得含作者名/单位/邮箱（只读）",
                  prog="check_anonymization.py")
