#!/usr/bin/env python3
"""S6 编译闸（只读）：先核编译记录与盘上一致，再看日志（切片 2 §3D / §6D-19 / §6D-21 / §7D-11）。

**先核记录、后看日志**：日志干净不等于这份 PDF 就是当前稿件编出来的——改了一节不重编，
旧的 `build/paper.pdf` 和旧的干净日志都还在，只看日志就是「旧 PDF 假绿」。

| rule | severity | 判什么 |
|---|---|---|
| `compile_record_missing` | block | 没有 `build/compile_record.json`（没编过，或编译器没走完） |
| `compile_inputs_stale` | block | 记录里的输入摘要 ≠ 当前 `paper/**` + `figures/out/**` + 模板（改了没重编） |
| `pdf_missing` | block | `build/paper.pdf` 不在（含编译失败——失败时不许留旧 PDF） |
| `pdf_sha_mismatch` | block | 盘上 PDF 的 sha ≠ 记录的 `pdf_sha`（被替换/篡改） |
| `log_missing` / `log_sha_mismatch` | block | `build/main.log` 不在 / sha ≠ 记录 |
| `compile_error` | block | `rc ≠ 0`，或日志里有 `! …` 错误 |
| `missing_file` | block | 日志：`File … not found` / `Unable to load picture` |
| `undefined_reference` | block | 日志：`Reference … undefined`（定位到源码里的 `\\ref`） |
| `undefined_citation` | block | 日志：`Citation … undefined`（定位到源码里的 `\\cite`） |
| `multiply_defined` | block | 日志：`Label … multiply defined` |
| `missing_character` | block | 日志：`Missing character: There is no X in font F`——字体里没有这个字形，PDF 里**静默丢字**（例：台账单位写成「分」，Times 里没有，`+0.392~分` 印出来只剩 `+0.392`） |
| `overfull_hbox` | block / warn | 任一 > 画像 `overfull_pt_threshold`（缺省 5 pt）→ 逐条 block；其余汇总为一条 warn |
| `bundle_unlocked` | warn | 编译用的 bundle 不是 `requirements.lock.md` 锁定的（lock 未记 URL，用了退回值） |
| `bundle_digest_mismatch` | block | lock 记的 bundle 摘要 ≠ 编译时缓存里的摘要（包集合不再可复现） |
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from pdf_kit import compile_log as CL  # noqa: E402
from pdf_kit import layout  # noqa: E402

DEFAULT_OVERFULL_PT = 5.0


def _locate(root: Path, pattern: re.Pattern[str]) -> tuple[str, int] | None:
    """在 `paper/**/*.tex`（去注释后）里找第一处命中，返回 `(相对路径, 行号)`。"""
    from tex_kit.parse import mask_comments

    P = paths.project_paths(root)
    files = sorted(P["paper"].rglob("*.tex"))
    for f in files:
        try:
            masked, _ = mask_comments(f.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        m = pattern.search(masked)
        if m:
            return f.relative_to(root).as_posix(), masked.count("\n", 0, m.start()) + 1
    return None


def _ref_pattern(label: str) -> re.Pattern[str]:
    return re.compile(r"\\(?:ref|eqref|autoref|pageref|cref|Cref)\s*\{\s*" + re.escape(label) + r"\s*\}")


def _cite_pattern(key: str) -> re.Pattern[str]:
    return re.compile(r"\\cite[a-zA-Z]*\*?\s*(?:\[[^\]]*\])*\s*\{[^}]*(?<![\w:.-])" + re.escape(key) + r"(?![\w:.-])[^}]*\}")


def _label_pattern(label: str) -> re.Pattern[str]:
    return re.compile(r"\\label\s*\{\s*" + re.escape(label) + r"\s*\}")


def main(args: argparse.Namespace) -> GateResult:
    root = paths.data_root()
    B = CL.build_files(root)
    result = GateResult(target=args.target)
    profile, profile_rel = layout.load_profile(root)
    threshold = float(profile.get("overfull_pt_threshold") or DEFAULT_OVERFULL_PT)

    record = CL.read_record(root)
    if record is None:
        result.add(Finding(
            file="build/compile_record.json", line=0, rule="compile_record_missing", severity="block",
            message="没有编译记录：先跑 build_main_tex.py 与 compile_paper.py（只有带记录的 PDF 才算数）",
        ))
        if not B["pdf"].is_file():
            result.add(Finding(file="build/paper.pdf", line=0, rule="pdf_missing", severity="block",
                               message="build/paper.pdf 不存在"))
        return result

    # —— 1. 输入摘要 == 当前 ——
    diff = CL.diff_inputs(record.get("inputs") or [], CL.compile_inputs(root))
    if any(diff.values()):
        shown = []
        for k, label in (("changed", "改动"), ("added", "新增"), ("removed", "删除")):
            if diff[k]:
                shown.append(f"{label} {', '.join(diff[k][:5])}{' …' if len(diff[k]) > 5 else ''}")
        result.add(Finding(
            file="build/compile_record.json", line=0, rule="compile_inputs_stale", severity="block",
            message=(
                f"编译之后输入变了（{'；'.join(shown)}）：盘上的 PDF 不是当前稿件编出来的。"
                f"重跑 compile_paper.py（模板变了还要先重跑 build_main_tex.py）"
            ),
            extra=diff,
        ))

    # —— 2. PDF 与日志的摘要 ——
    if not B["pdf"].is_file():
        result.add(Finding(
            file="build/paper.pdf", line=0, rule="pdf_missing", severity="block",
            message="build/paper.pdf 不存在（编译失败时 compile_paper 不留旧 PDF）",
        ))
    elif record.get("pdf_sha") != CL.sha256_file(B["pdf"]):
        result.add(Finding(
            file="build/paper.pdf", line=0, rule="pdf_sha_mismatch", severity="block",
            message="build/paper.pdf 的 sha256 与编译记录不符：PDF 被替换或篡改过；重跑 compile_paper.py",
            extra={"recorded": record.get("pdf_sha"), "actual": CL.sha256_file(B["pdf"])},
        ))
    log_text = ""
    if not B["log"].is_file():
        result.add(Finding(
            file="build/main.log", line=0, rule="log_missing", severity="block",
            message="build/main.log 不存在：没有日志就判不了未定义引用/缺文件",
        ))
    else:
        if record.get("log_sha") != CL.sha256_file(B["log"]):
            result.add(Finding(
                file="build/main.log", line=0, rule="log_sha_mismatch", severity="block",
                message="build/main.log 的 sha256 与编译记录不符：日志被改过；重跑 compile_paper.py",
            ))
        log_text = B["log"].read_text(encoding="utf-8", errors="replace")

    # —— 3. bundle 锁定 ——
    bundle = record.get("bundle") or {}
    if bundle.get("source") != "lock":
        result.add(Finding(
            file="requirements.lock.md", line=0, rule="bundle_unlocked", severity="warn",
            message=(
                f"编译用的 bundle {bundle.get('url')!r} 不是 requirements.lock.md 锁定的（lock 未记 bundle URL）；"
                f"缓存摘要 {bundle.get('digest')}。把 URL 与摘要写进 lock 后重编"
            ),
            extra={"bundle": bundle},
        ))
    elif bundle.get("lock_digest") and bundle.get("digest") and bundle["lock_digest"] != bundle["digest"]:
        result.add(Finding(
            file="requirements.lock.md", line=0, rule="bundle_digest_mismatch", severity="block",
            message=f"lock 记的 bundle 摘要 {bundle['lock_digest']} ≠ 编译时缓存摘要 {bundle['digest']}：包集合变了",
            extra={"bundle": bundle},
        ))

    # —— 4. rc 与日志 ——
    rc = record.get("rc")
    log = CL.parse_log(log_text)
    if rc != 0 and not log.errors:
        # 退码非 0 却没有 `!` 错误行（例如只缺文件、或超时被杀）：单独记一条，现场在控制台输出里
        result.add(Finding(
            file="build/compile_console.log", line=0, rule="compile_error", severity="block",
            message=f"tectonic 退 {rc}，没有产出 PDF（日志里没有 `!` 错误行，看 build/compile_console.log）",
            extra={"rc": rc},
        ))
    for issue in log.errors:
        result.add(Finding(file="build/main.log", line=issue.log_line, rule="compile_error", severity="block",
                           message=f"tectonic 退 {rc}：{issue.message}" if rc != 0 else issue.message,
                           extra={"rc": rc}))
    for issue in log.missing_files:
        result.add(Finding(
            file="build/main.log", line=issue.log_line, rule="missing_file", severity="block",
            message=f"编译找不到文件 {issue.name}", extra={"name": issue.name},
        ))

    seen: set[tuple[str, str]] = set()
    for issue, rule, pat, what in (
        *((i, "undefined_reference", _ref_pattern, "引用") for i in log.undefined_references),
        *((i, "undefined_citation", _cite_pattern, "文献键") for i in log.undefined_citations),
        *((i, "multiply_defined", _label_pattern, "标签") for i in log.multiply_defined),
    ):
        if (rule, issue.name or "") in seen:
            continue
        seen.add((rule, issue.name or ""))
        where = _locate(root, pat(issue.name or "")) if issue.name else None
        msg = {
            "undefined_reference": f"{what} `{issue.name}` 未定义（正文里 \\ref 了一个不存在的 \\label；PDF 里显示为 ??）",
            "undefined_citation": f"{what} `{issue.name}` 未定义（\\cite 的键不在 refs.bib；PDF 里显示为 [?]）",
            "multiply_defined": f"{what} `{issue.name}` 被定义了不止一次（交叉引用会指错）",
        }[rule]
        result.add(Finding(
            file=where[0] if where else "build/main.log",
            line=where[1] if where else issue.log_line,
            rule=rule, severity="block", message=msg,
            extra={"name": issue.name, "log_line": issue.log_line, "input_line": issue.input_line},
        ))

    chars: dict[str, list] = {}
    for issue in log.missing_characters:
        chars.setdefault(issue.name or "?", []).append(issue)
    for name, issues in chars.items():
        result.add(Finding(
            file="build/main.log", line=issues[0].log_line, rule="missing_character", severity="block",
            message=(
                f"字体里没有字形 {name}（{len(issues)} 处）：PDF 里这些字被静默丢掉。"
                f"英文稿里别出现中文字符（常见来源：台账 unit、图注、作者单位）"
            ),
            extra={"glyph": name, "count": len(issues)},
        ))

    over = log.overfull_over(threshold)
    for issue in over:
        result.add(Finding(
            file="build/main.log", line=issue.log_line, rule="overfull_hbox", severity="block",
            message=f"Overfull \\hbox {issue.amount_pt:.2f} pt > 阈值 {threshold:g} pt（{profile_rel} overfull_pt_threshold）："
                    f"{issue.message}",
            extra={"amount_pt": issue.amount_pt, "threshold_pt": threshold, "input_line": issue.input_line},
        ))
    small = [i for i in log.overfull if i not in over]
    if small:
        result.add(Finding(
            file="build/main.log", line=small[0].log_line, rule="overfull_hbox", severity="warn",
            message=f"{len(small)} 处 Overfull \\hbox 不超过阈值 {threshold:g} pt（最大 {max(i.amount_pt or 0 for i in small):.2f} pt）",
            extra={"count": len(small), "threshold_pt": threshold},
        ))
    return result


if __name__ == "__main__":
    run_gate_main(main, description="S6 编译闸：先核编译记录（输入/PDF/日志摘要），再看日志（只读）",
                  prog="check_compile.py")
