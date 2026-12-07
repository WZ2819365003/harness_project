#!/usr/bin/env python3
"""build_writing_tasks.py —— 按节生成撰写任务卡（计划 §3.6 / 设计稿 §六）。

`台账/writing_tasks/<section>.md`，模板 `assets/contracts/任务卡模板.md`。
料全部来自**授权源** `outline/assertions.lock.json`、冻结主张表 `config/claims.lock.json`
（没冻结就退回 `config/claims.json` 并在卡上写明）、证据台账 `evidence/ledger.json`、
期刊画像 `assets/journals/<journal>/<article_type>/<stage>.json`。

任务卡是**冷启动、自包含**的：子代理只读这张卡。所以卡上要有它写这一节需要的一切——
段落要点、每条断言授权的键与值、方向词怎么定、主张表切片、输出格式硬规矩。
卡上没有的东西，子代理不许自己找补（找补出来的数字一定过不了 `check_numbers`）。

论文体约定随卡下发。图表清单列出已登记图的名称与允许结论，具体段落仍受冻结断言约束。

用法：

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/build_writing_tasks.py \\
        [--section <节 id>] [--json]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths as corepaths  # noqa: E402
from core.paths import contracts_dir, journal_profile, project_paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from tex_kit import binding  # noqa: E402

PLACEHOLDER_RE = re.compile(r"\{\{([a-z0-9_]+)\}\}")

NOT_IMPLEMENTED = "（本切片未实施：{what}。写作时以本卡 §1–§4 为准，不要自行找补。）"

OUTPUT_FORMAT_EXTRA = """8. 只回传 `.tex` 片段本身：不要写 `\\documentclass`、不要 `\\input{evidence}`、不要落盘。
9. 数字的视图名直接写在可选参数里：`\\EV[decimal_4]{键}`；**不要**写 `\\EV[view=decimal_4]{键}`。
10. 段落顺序按 §2 的清单，不要合并或拆分段落——`% @P` 与授权源是一一对应的。"""


def direction_hint(entry: dict) -> str:
    """方向词口径。差值键才谈「改善/恶化」；水平值键只说明指标方向。"""
    better = entry.get("better")
    if better not in ("higher", "lower"):
        return "—（台账没写 better，不要写方向词）"
    if not entry.get("baseline_id"):
        return f"水平值，不是差值；指标 better={better}（方向词只按差值键写）"
    if better == "lower":
        return "差值为负＝改善（reduce/reduction/decrease）；为正＝恶化（increase）"
    return "差值为正＝改善（increase/improvement）；为负＝恶化（decrease）"


def paragraph_list(paragraphs) -> str:
    rows = ["| paragraph_id | 段落要点（大纲原文） | 挂的主张 |", "|---|---|---|"]
    for p in paragraphs:
        text = (p.outline_text or "（大纲没写要点）").replace("\n", " ").replace("|", "／")
        claims = " ".join(f"[{c}]" for c in p.claims) or "—"
        rows.append(f"| `{p.paragraph_id}` | {text} | {claims} |")
    return "\n".join(rows)


def assertions_table(paragraphs, ledger: dict[str, dict]) -> str:
    blocks: list[str] = []
    for p in paragraphs:
        blocks.append(f"### 段 `{p.paragraph_id}`")
        if not p.assertions:
            blocks.append("（本段没有断言：纯衔接段。**仍然不免数字检查**——一个结果数字都不许出现。）")
            continue
        for a in p.assertions:
            blocks.append(
                f"**`{a.assertion_id}`** ｜ claim `{a.claim_id}` ｜ metric `{a.metric_id}` ｜ "
                f"experiment `{a.experiment_id}` ｜ baseline `{a.baseline_id or '—'}` ｜ "
                f"relation `{a.relation}`"
            )
            rows = [
                "| 证据键 | raw_value | 单位 | value_kind | 允许视图 | better | 方向词口径 |",
                "|---|---|---|---|---|---|---|",
            ]
            pending: list[str] = []
            for key in a.evidence_keys:
                e = ledger.get(key)
                if e is None:
                    rows.append(f"| `{key}` | **台账里没有这个键** | — | — | — | — | — |")
                    continue
                if e.get("status") == "pending":
                    pending.append(key)
                views = ", ".join(e.get("allowed_views") or []) or "—"
                rows.append(
                    f"| `{key}` | `{e.get('raw_value', '—')}` | {e.get('unit') or '（无）'} | "
                    f"{e.get('value_kind', '—')} | {views} | {e.get('better') or '—'} | "
                    f"{direction_hint(e)} |"
                )
            blocks.append("\n".join(rows))
            if pending:
                blocks.append(
                    f"> ⚠ pending 键：{', '.join('`' + k + '`' for k in pending)}"
                    f"——可以写进审阅稿，`--target submission` 下会被阻断。"
                )
            if a.note:
                blocks.append(f"> 备注：{a.note}")
    return "\n\n".join(blocks)


def claims_slice(paragraphs, claims: dict[str, dict]) -> str:
    wanted: list[str] = []
    for p in paragraphs:
        for cid in list(p.claims) + [a.claim_id for a in p.assertions]:
            if cid and cid not in wanted:
                wanted.append(cid)
    if not wanted:
        return "（本节不挂任何主张。）"
    blocks: list[str] = []
    for cid in wanted:
        c = claims.get(cid)
        if c is None:
            blocks.append(f"### `{cid}`\n\n**主张表里没有这条主张**——请回 S2.5 修主张表，不要在正文里现编。")
            continue
        limits = "；".join(c.get("scope_and_limitations", [])) or "（未写边界——写作时不得扩大适用范围）"
        blocks.append(
            f"### `{cid}`（{c.get('claim_type', '—')}）\n\n"
            f"- **主张句**：{c.get('statement', '—')}\n"
            f"- **实质差别**：{c.get('substantive_difference') or '—'}\n"
            f"- **允许载体**：{', '.join(c.get('allowed_carriers', [])) or '—'}\n"
            f"- **必需核验范围**：{', '.join(c.get('required_verification_scopes', [])) or '—'}\n"
            f"- **边界**：{limits}"
        )
    return "\n\n".join(blocks)


def render_card(
    section: str,
    section_title: str,
    paragraphs,
    *,
    template: str,
    ledger: dict[str, dict],
    claims: dict[str, dict],
    profile: dict,
    paper: dict,
    assertions_sha: str,
    claims_sha: str,
    figures: list[dict],
    style_contract: str,
) -> str:
    values = {
        "section_title": section_title,
        "section_id": section,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "assertions_lock_sha256": assertions_sha or "（未冻结）",
        "claims_lock_sha256": claims_sha or "（未冻结：退回 config/claims.json，S2.5 通过后会冻结）",
        "journal": paper.get("journal", "—"),
        "article_type": paper.get("article_type", "—"),
        "journal_stage": paper.get("stage", "—"),
        "template": profile.get("template", "—"),
        "column_width_in": profile.get("column_width_in", "—"),
        "double_column_width_in": profile.get("double_column_width_in", "—"),
        "output_format_extra": OUTPUT_FORMAT_EXTRA,
        "paragraph_list": paragraph_list(paragraphs),
        "assertions_table": assertions_table(paragraphs, ledger),
        "claims_slice": claims_slice(paragraphs, claims),
        "symbols_slice": NOT_IMPLEMENTED.format(what="符号表 config/symbols.json 尚未接线"),
        "figure_slice": "\n".join(
            f"- `{f['name']}` · {f.get('allowed_conclusion', '')}" for f in figures
        ) or "本项目尚未登记图表。",
        "paper_style_contract": style_contract,
        "exemplar_slice": NOT_IMPLEMENTED.format(what="审定范文切片尚未落盘"),
    }
    missing = {m.group(1) for m in PLACEHOLDER_RE.finditer(template)} - set(values)
    if missing:
        raise RuntimeError(
            f"任务卡模板有本脚本没准备的槽位：{sorted(missing)}——"
            f"留着 {{{{…}}}} 发给子代理等于发了一张半张卡"
        )
    return PLACEHOLDER_RE.sub(lambda m: str(values[m.group(1)]), template)


def section_titles(outline_md: Path) -> dict[str, str]:
    """从 `outline/outline.md` 取节标题（没有就用节 id）。"""
    if not outline_md.is_file():
        return {}
    titles: dict[str, str] = {}
    for line in outline_md.read_text(encoding="utf-8").split("\n"):
        m = re.search(r"<!--\s*section\s*:\s*([^\s|>]+)\s*-->", line)
        if m:
            head = re.sub(r"<!--.*?-->", "", line).strip().lstrip("#").strip()
            titles[m.group(1)] = head or m.group(1)
    return titles


def main(args: argparse.Namespace) -> GateResult:
    P = project_paths()
    source = binding.load_authorization_source(P["outline"])
    ledger = binding.load_ledger(P["evidence"])

    claims_lock = P["config"] / "claims.lock.json"
    claims_sha = ""
    if claims_lock.is_file():
        lock = binding.read_json(claims_lock, what="冻结主张表")
        claims_sha = lock.get("sha256", "")
        claims = {c["claim_id"]: c for c in lock.get("claims", {}).get("claims", [])}
    else:
        claims = binding.load_claims(P["config"])

    paper = binding.read_json(P["config"] / "paper.json", what="论文配置")
    profile_path = journal_profile(
        paper.get("journal", ""), paper.get("article_type", "regular_paper"),
        paper.get("stage", "initial"),
    )
    profile = json.loads(profile_path.read_text(encoding="utf-8")) if profile_path.is_file() else {}

    template = (contracts_dir() / "任务卡模板.md").read_text(encoding="utf-8")
    style_contract = (contracts_dir() / "论文体契约.md").read_text(encoding="utf-8")
    figure_spec = P["figures"] / "figure_spec.json"
    figures = binding.read_json(figure_spec, what="图表规格").get("figures", []) if figure_spec.is_file() else []
    titles = section_titles(P["outline"] / "outline.md")

    sections = source.sections()
    if args.section:
        if args.section not in sections:
            raise RuntimeError(
                f"授权源里没有节 {args.section!r}；现有：{', '.join(sections) or '（无）'}"
            )
        sections = {args.section: sections[args.section]}

    out_dir = P["ledger_dir"] / "writing_tasks"
    out_dir.mkdir(parents=True, exist_ok=True)
    result = GateResult(target=args.target)
    written: list[Path] = []
    for section, paragraphs in sections.items():
        card = render_card(
            section, titles.get(section, section), paragraphs,
            template=template, ledger=ledger, claims=claims, profile=profile,
            paper=paper, assertions_sha=source.sha256, claims_sha=claims_sha,
            figures=figures, style_contract=style_contract,
        )
        path = out_dir / f"{section}.md"
        path.write_text(card, encoding="utf-8")
        written.append(path)

    if not claims_sha:
        result.add(Finding(
            file="config/claims.lock.json", line=0,
            rule="claims_not_frozen", severity="warn",
            message="主张表还没冻结（config/claims.lock.json 不存在）：任务卡退回用 config/claims.json，"
                    "卡上已写明。S2.5 通过后 runner 会冻结，届时重跑本脚本",
        ))
    if not args.json:
        root = corepaths.data_root()
        for p in written:
            print(f"写出 {p.relative_to(root).as_posix()}")
    return result


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--section", default=None, help="只生成某一节的任务卡（缺省：授权源里的每一节都生成）")


_add_arguments = add_arguments


if __name__ == "__main__":
    run_gate_main(
        main,
        description="按节生成撰写任务卡 台账/writing_tasks/<section>.md（冷启动、自包含）",
        prog="build_writing_tasks.py",
        add_arguments=add_arguments,
    )
