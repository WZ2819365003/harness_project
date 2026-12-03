#!/usr/bin/env python3
"""word_diff.py —— 把 Word 里改过的稿子逐段对照成**改动报告**（W2 · LaTeX→Word，计划 §2-7）。

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/word_diff.py --edited <改过的.docx>

对照基线是导出原件 `build/docx/paper_editable.orig.docx`（`export_docx.py` 留的；`--baseline` 可换）。
两边都按书签 `P_<段 id>` 切段（`docx_kit.docx_read.segments`，与 `check_docx` 同一口径），逐段比
「接受全部修订」后的文字，写 `台账/word_diff/<时间>.md`：每个改过的段给原文、改后、差异高亮（~~删~~ **增**）；
书签丢了的段落对不上，单列原文；标题、文前、参考文献作为伪段一起比。

**新数字**：改后文字里出现、而该段原文与该段原有渲染值（导出记录里的 `\\EV`/`\\MF` 值）里都没有的数字
→ 标 ⚠「须走台账：先登记 ledger_spec/method_facts，再用 \\EV/\\MF」。数字口径用 `tex_kit.parse.NUMBER_RE`
（与 `check_numbers` 认「裸数字」的是同一个正则）。

**不自动写回 LaTeX**：Word 里的数字只是文字，写回就绕开了证据台账这道防火墙；人照报告改 `.tex`。

| rule | severity | 什么时候 |
|---|---|---|
| `word_diff_new_number` | warn | 某段改后出现了新数字（逐段一条） |
| `word_diff_bookmark_lost` | warn | 基线里有的段落书签在改后稿里没了（逐段一条） |
| `word_diff_baseline_stale` | warn | 导出之后 LaTeX 源又改过：报告里的「原文」是导出时的文字，不是当前 `.tex` |

没有改动、也没有上述情况 → 0；有 warn → 1；缺基线/导出记录/改后稿 → 执行错误 2。
"""
from __future__ import annotations

import argparse
import difflib
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from core.store import atomic_write_text  # noqa: E402
from docx_kit import record as R  # noqa: E402
from docx_kit.docx_read import FRONT, HEADINGS, ORPHAN, REFERENCES, normalize, read_docx, segments  # noqa: E402
from tex_kit.parse import NUMBER_RE  # noqa: E402

__all__ = ["numbers_in", "new_numbers", "highlight", "main"]

WARN_TEXT = "须走台账：先登记 ledger_spec/method_facts，再用 \\EV/\\MF"
_PSEUDO = (FRONT, HEADINGS, ORPHAN, REFERENCES)


def _norm_num(tok: str) -> str:
    t = tok.replace("\u2212", "-").replace(",", ".")
    return t[1:] if t.startswith("+") else t


def numbers_in(text: str) -> list[str]:
    t = normalize(text).replace("\u2212", "-")
    return [_norm_num(m.group(0)) for m in NUMBER_RE.finditer(t)]


def new_numbers(original: str, edited: str, values: list[dict[str, Any]] | None = None) -> list[str]:
    """改后文字里的数字 − （原文里的数字 ∪ 原有渲染值里的数字），去重保序。"""
    allowed = set(numbers_in(original))
    for v in values or []:
        allowed.update(numbers_in(str(v.get("text", ""))))
    out: list[str] = []
    for n in numbers_in(edited):
        if n not in allowed and n not in out:
            out.append(n)
    return out


def _md(s: str) -> str:
    return re.sub(r"([*_~`|<>\[\]\\])", r"\\\1", s)


def highlight(a: str, b: str) -> str:
    """词级差异：删去的 `~~…~~`、新增的 `**…**`。"""
    aw, bw = a.split(), b.split()
    out: list[str] = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, aw, bw, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(_md(" ".join(aw[i1:i2])))
        if op in ("delete", "replace"):
            out.append("~~" + _md(" ".join(aw[i1:i2])) + "~~")
        if op in ("insert", "replace"):
            out.append("**" + _md(" ".join(bw[j1:j2])) + "**")
    return " ".join(x for x in out if x)


def _quote(text: str) -> str:
    lines = [ln for ln in text.split("\n") if ln.strip()] or ["（空）"]
    return "\n".join("> " + _md(normalize(ln)) for ln in lines)


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--edited", required=True, help="你在 Word 里改过的 .docx")
    parser.add_argument("--baseline", default=None,
                        help="对照基线（缺省 build/docx/paper_editable.orig.docx，即导出原件）")
    parser.add_argument("--out", default=None, help="报告路径（缺省 台账/word_diff/<时间>.md）")


def main(args: argparse.Namespace) -> GateResult:
    root = paths.data_root()
    F = R.files(root)
    result = GateResult(target=args.target)
    rec = R.read_record(root)
    if rec is None:
        raise FileNotFoundError("没有导出记录 build/docx/export_record.json：先跑 export_docx.py")
    baseline = Path(args.baseline) if args.baseline else F["orig"]
    edited = Path(args.edited)
    for p, what in ((baseline, "对照基线"), (edited, "改后稿")):
        if not p.is_file():
            raise FileNotFoundError(f"{what}不存在：{p}")

    paras = [p for p in rec.get("paragraphs") or [] if isinstance(p, dict)]
    pid_by_bm = {p["bookmark"]: p["paragraph_id"] for p in paras}
    info = {p["paragraph_id"]: p for p in paras}
    base = segments(read_docx(baseline), pid_by_bm)
    ed_view = read_docx(edited)
    ed = segments(ed_view, pid_by_bm)

    stale = R.diff_inputs(rec.get("inputs") or [], R.export_inputs(root))
    if any(stale.values()):
        result.add(Finding(
            file="build/docx/export_record.json", line=0, rule="word_diff_baseline_stale", severity="warn",
            message="导出之后 LaTeX 源又改过：报告里的「原文」是导出时的文字；回收前先对照当前 .tex",
            extra=stale,
        ))

    lost = [k for k in base if k not in _PSEUDO and k not in ed]
    changed: list[tuple[str, str, str, list[str]]] = []
    unchanged: list[str] = []
    for key, seg in base.items():
        if key in lost:
            continue
        a = normalize(seg.text)
        b = normalize(ed[key].text) if key in ed else ""
        if a == b:
            unchanged.append(key)
            continue
        nums = new_numbers(seg.text, ed[key].text if key in ed else "", (info.get(key) or {}).get("values"))
        changed.append((key, seg.text, ed[key].text if key in ed else "", nums))
    for key, seg in ed.items():
        if key not in base and seg.text.strip():
            nums = new_numbers("", seg.text)
            changed.append((key, "", seg.text, nums))

    for key, _, _, nums in changed:
        if nums:
            p = info.get(key) or {}
            result.add(Finding(
                file=p.get("file", "输出/可编辑稿"), line=int(p.get("line", 0) or 0), rule="word_diff_new_number",
                severity="warn", message=f"段 {key} 改后出现新数字 {', '.join(nums)}：{WARN_TEXT}",
                extra={"paragraph_id": key, "numbers": nums},
            ))
    for key in lost:
        p = info.get(key) or {}
        result.add(Finding(
            file=p.get("file", "输出/可编辑稿"), line=int(p.get("line", 0) or 0), rule="word_diff_bookmark_lost",
            severity="warn", message=f"段 {key} 的书签 {p.get('bookmark', '?')} 在改后稿里没了：这一段对不上，报告里单列原文",
            extra={"paragraph_id": key},
        ))

    # —— 报告 ——
    now = datetime.now()
    out = Path(args.out) if args.out else F["diff_dir"] / f"{now.strftime('%Y%m%d_%H%M%S')}.md"
    n_warn_nums = sum(1 for c in changed if c[3])
    lines = [
        "# Word 改动报告",
        "",
        f"- 生成时间：{now.isoformat(timespec='seconds')}",
        f"- 改后稿：`{edited}`（sha256 `{R.sha256_file(edited)[:12]}…`）",
        f"- 对照基线：`{baseline}`（导出于 {rec.get('when', '—')}，docx sha256 `{str(rec.get('docx_sha', ''))[:12]}…`）",
        f"- 统计：改动 {len(changed)} 段、未改 {len(unchanged)} 段、书签丢失 {len(lost)} 段；⚠ 含新数字 {n_warn_nums} 段",
    ]
    if any(stale.values()):
        lines.append("- ⚠ 导出之后 LaTeX 源又改过：下面的「原文」是导出时的文字，回收前先对照当前 `.tex`")
    lines += [
        "",
        "> **不自动写回 LaTeX。** 照本报告手工改 `paper/sections/*.tex`，再走 S5→S6。",
        "> 标 ⚠ 的数字不能直接敲进 `.tex`：" + WARN_TEXT + "。",
        "",
        "## 改动的段落",
        "",
    ]
    if not changed:
        lines += ["（无）", ""]
    for key, a, b, nums in changed:
        p = info.get(key) or {}
        where = f"`{p['file']}:{p['line']}`，书签 `{p['bookmark']}`" if p else "伪段"
        lines += [f"### {key}（{where}）", ""]
        if nums:
            lines += [f"⚠ 新数字：{'、'.join('`' + n + '`' for n in nums)}——{WARN_TEXT}", ""]
        vals, seen = [], set()
        for v in p.get("values") or []:
            sig = (v.get("macro"), v.get("key"), v.get("view"))
            if sig not in seen:
                seen.add(sig)
                vals.append(v)
        if vals:
            shown = "；".join(
                f"`\\{v['macro']}{'[' + v['view'] + ']' if v.get('view') and v['macro'] == 'EV' and v['view'] != 'default' else ''}"
                f"{{{v['key']}}}` = {_md(v.get('text', ''))}" for v in vals
            )
            lines += [f"该段原有渲染值：{shown}", ""]
        lines += ["**原文**", "", _quote(a), "", "**改后**", "", _quote(b), "",
                  "**差异**（~~删~~ **增**）", "", "> " + (highlight(normalize(a), normalize(b)) or "（空）"), ""]
    lines += ["## 书签丢失的段落（对不上，只列原文）", ""]
    if not lost:
        lines += ["（无）", ""]
    for key in lost:
        p = info.get(key) or {}
        lines += [f"### {key}（`{p.get('file', '?')}:{p.get('line', '?')}`，书签 `{p.get('bookmark', '?')}`）", "",
                  _quote(base[key].text), ""]
    lines += ["## 未改动的段落", "", "、".join(unchanged) if unchanged else "（无）", ""]
    atomic_write_text(out, "\n".join(lines))
    if not args.json:
        rel = out.relative_to(root).as_posix() if out.resolve().is_relative_to(root.resolve()) else str(out)
        print(f"写出 {rel}：改动 {len(changed)} 段、书签丢失 {len(lost)} 段、⚠ 新数字 {n_warn_nums} 段")
    return result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="Word 改动报告：按书签把改过的 docx 与导出原件逐段对照（不写回 LaTeX）",
        prog="word_diff.py",
        add_arguments=_add_arguments,
    )
