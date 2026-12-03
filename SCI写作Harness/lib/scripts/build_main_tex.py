#!/usr/bin/env python3
"""build_main_tex.py —— 由 IEEEtran 模板生成 `paper/main.tex`（切片 2 §3D / §6D-22 / §7D-12）。

    uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/build_main_tex.py --mode review

模板 `assets/templates/ieeetran/main.tex.tmpl`（`string.Template` 的 `$var` 占位，无 jinja 依赖）：

| 占位 | 来源 |
|---|---|
| `$mode` | `--mode review|final`（写进文件头 `% harness-mode:`，`compile_paper` 据此记 `compile_record.mode`） |
| `$watermark` | review：`\\AddToHookNext{shipout/foreground}{…NOT FOR SUBMISSION…}`（只作用于首页，无新增包）；final：无 |
| `$title` | `config/paper.json` 的 `title_tex`（原样）> `title` > `title_candidates[0]`（后两者做 TeX 转义） |
| `$author_block` | **署名视图**：`config/authorship.json` 的 `authors[]{name, affiliation, email}`；缺该文件 → 退回 `paper.json.authors[]`，再缺 → 占位，均记 warn `authorship_missing`。**匿名视图**（2G）：`--anonymous`，或 `paper.json.anonymous: true` / `submission_mode: "double_blind"` 自动生效 → 作者行 `Anonymous (trial draft)`（`trial_mode: true` 的试用稿）或 `Anonymous`，无 `\\thanks` 脚注、无简介，authorship.json 的任何字段都不进 main.tex |
| `$fact_macros` | `paper/method_facts.tex` 存在 → `\\input{method_facts.tex}`（`\\MF` 方法事实宏，2G）；不存在 → 一行注释 |
| `$abstract_block` | `sections[]` 里有 `abstract` → `\\begin{abstract}\\input{sections/abstract}\\end{abstract}` |
| `$index_terms_block` | `paper.json.index_terms[]` → `IEEEkeywords` 环境 |
| `$sections` | `paper.json.sections[]` 其余各项按顺序 `\\input{sections/<name>}` |

**输出是确定性的**（不含时间戳）：`check_assembly` 用同一个 `render_main_tex()` 重渲染并逐字比对，
不一致 → `main_tex_stale`（手改过，或 `paper.json`/`authorship.json`/模板变了没重建）。
匿名与否的真源是 `paper.json`：`check_assembly` 重渲染时不带 `--anonymous`，所以署名项目手动加
`--anonymous` 出的 main.tex 会被判 `main_tex_stale`——要匿名就把 `paper.json.anonymous` 设成 true。

`paper.json` 缺 `sections[]` → 执行错误：章节顺序只认这一处真源，不从文件名猜。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from string import Template
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402
from core.store import atomic_write_text  # noqa: E402
from pdf_kit.compile_log import MODES, template_path  # noqa: E402

__all__ = ["WATERMARK_TEX", "ANONYMOUS_TRIAL", "render_main_tex", "tex_escape", "normalize_authors",
           "is_anonymous_view", "main"]

#: review 模式的首页水印（§6D-22）。`\AddToHookNext` 只挂到**下一次** shipout（= 第 1 页）；
#: `shipout/foreground` 的 picture 原点在页面左上角，y 向上为正，所以页面中心是 (0.5pw, −0.5ph)。
#: 56 pt 粗体无衬线 + `gray!40`：`check_assembly` 在 50 dpi 渲染图上能稳定测出斜带（见 pdf_kit.pages）。
WATERMARK_TEX = "\n".join([
    "% review 模式：首页水印（\\AddToHookNext{shipout/foreground}，无新增包；只作用于第 1 页）",
    "\\AddToHookNext{shipout/foreground}{%",
    "  \\put(0.5\\paperwidth,-0.5\\paperheight){%",
    "    \\makebox(0,0){\\rotatebox{45}{\\textcolor{gray!40}{%",
    "      \\fontsize{56}{56}\\selectfont\\sffamily\\bfseries NOT FOR SUBMISSION}}}}}",
])
FINAL_NOTE = "% final 模式：无水印"
AUTHOR_PLACEHOLDER = "Author list pending (config/authorship.json)"
#: 匿名视图的作者行（2G，计划 §15-5）：试用稿（`trial_mode: true`）/ 其余匿名稿。
ANONYMOUS_TRIAL = "Anonymous (trial draft)"
ANONYMOUS_PLAIN = "Anonymous"

_SECTION_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]*$")
_TEX_SPECIALS = {
    "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
    "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
}


def tex_escape(s: str) -> str:
    return "".join(_TEX_SPECIALS.get(ch, ch) for ch in str(s))


def _read_json(p: Path, what: str) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{what} 不是合法 JSON：{p}（{exc}）") from exc


def _author_dict(a: Any, where: str) -> dict[str, str]:
    if isinstance(a, str):
        return {"name": a}
    if isinstance(a, dict) and str(a.get("name", "")).strip():
        return {k: str(v) for k, v in a.items() if k in ("name", "affiliation", "email") and v}
    raise ValueError(f"{where} 里的作者条目要么是字符串，要么是带 name 的对象：{a!r}")


def normalize_authors(root: Path, paper: dict[str, Any]) -> tuple[list[dict[str, str]], str]:
    """署名视图的作者表与来源（`authorship` / `paper` / `placeholder`）。"""
    f = paths.project_paths(root)["config"] / "authorship.json"
    if f.is_file():
        doc = _read_json(f, "config/authorship.json")
        authors = doc.get("authors") if isinstance(doc, dict) else None
        if not isinstance(authors, list) or not authors:
            raise ValueError("config/authorship.json 缺非空 authors[]")
        return [_author_dict(a, "config/authorship.json") for a in authors], "authorship"
    fallback = paper.get("authors")
    if isinstance(fallback, list) and fallback:
        return [_author_dict(a, "config/paper.json.authors") for a in fallback], "paper"
    return [], "placeholder"


def _join_names(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return ", ".join(names[:-1]) + f", and {names[-1]}"


def _author_block(authors: list[dict[str, str]]) -> str:
    if not authors:
        return "\\author{" + AUTHOR_PLACEHOLDER + "}"
    names = [tex_escape(a["name"]).replace(" ", "~") for a in authors]
    thanks = []
    for a in authors:
        if a.get("affiliation") or a.get("email"):
            parts = [tex_escape(a["name"])]
            parts.append(f" is with {tex_escape(a['affiliation'])}" if a.get("affiliation") else "")
            parts.append(f" (e-mail: {tex_escape(a['email'])})" if a.get("email") else "")
            thanks.append("\\thanks{" + "".join(parts).strip() + ".}")
    body = _join_names(names)
    if thanks:
        body += "%\n" + "%\n".join(thanks)
    return "\\author{" + body + "}"


def is_anonymous_view(paper: dict[str, Any]) -> bool:
    """配置要求匿名视图：`anonymous: true` 或 `submission_mode: "double_blind"`（与 check_anonymization 同口径）。"""
    return paper.get("anonymous") is True or str(paper.get("submission_mode", "")).lower() == "double_blind"


def _anonymous_block(paper: dict[str, Any]) -> str:
    label = ANONYMOUS_TRIAL if paper.get("trial_mode") is True else ANONYMOUS_PLAIN
    return ("% harness-view: anonymous（作者块不含任何身份信息：config/authorship.json 的姓名/单位/邮箱不进稿件；"
            "无脚注、无简介）\n\\author{" + label + "}")


def _title(paper: dict[str, Any]) -> str:
    if str(paper.get("title_tex", "")).strip():
        return str(paper["title_tex"]).strip()
    title = str(paper.get("title", "")).strip()
    if not title:
        cands = paper.get("title_candidates") or []
        title = str(cands[0]).strip() if cands else ""
    if not title:
        raise ValueError("config/paper.json 缺 title / title_candidates[0]，生成不了标题")
    return tex_escape(title)


def section_names(paper: dict[str, Any]) -> list[str]:
    """`paper.json.sections[]`（校验过的）。缺或不合法 → 执行错误。"""
    secs = paper.get("sections")
    if not isinstance(secs, list) or not secs:
        raise ValueError(
            "config/paper.json 缺非空 sections[]（章节顺序的唯一真源，例如 "
            "[\"abstract\", \"introduction\", \"method\", \"experiments\", \"conclusion\"]）"
        )
    out: list[str] = []
    for s in secs:
        if not isinstance(s, str) or not _SECTION_NAME_RE.match(s):
            raise ValueError(f"config/paper.json 的 sections[] 里有不合法的名字 {s!r}（只许字母数字、_、-）")
        if s in out:
            raise ValueError(f"config/paper.json 的 sections[] 里 {s!r} 重复")
        out.append(s)
    return out


def render_main_tex(root: Path, mode: str, *, anonymous: bool | None = None) -> tuple[str, list[Finding]]:
    """渲染 `paper/main.tex` 正文（确定性），并返回生成过程中的提示级 finding。

    `anonymous=None` → 按 `paper.json` 定（`is_anonymous_view`）；`True` → 强制匿名视图（`--anonymous`）。
    """
    if mode not in MODES:
        raise ValueError(f"未知 mode {mode!r}（只能是 {'/'.join(MODES)}）")
    P = paths.project_paths(root)
    paper_f = P["config"] / "paper.json"
    if not paper_f.is_file():
        raise FileNotFoundError("config/paper.json 不存在")
    paper = _read_json(paper_f, "config/paper.json")
    if not isinstance(paper, dict):
        raise ValueError("config/paper.json 顶层不是对象")
    notes: list[Finding] = []

    secs = section_names(paper)
    anon = is_anonymous_view(paper) if anonymous is None else bool(anonymous)
    authors, source = normalize_authors(root, paper)
    if source != "authorship" and not anon:
        notes.append(Finding(
            file="config/authorship.json", line=0, rule="authorship_missing", severity="warn",
            message=(
                "没有 config/authorship.json：作者块"
                + ("退回 config/paper.json 的 authors[]" if source == "paper" else f"用占位「{AUTHOR_PLACEHOLDER}」")
                + "；署名视图要以 authorship.json 为准（切片 3 的匿名视图也从它生成）"
            ),
            extra={"source": source},
        ))

    abstract = ""
    if "abstract" in secs:
        abstract = "\\begin{abstract}\n\\input{sections/abstract}\n\\end{abstract}"
    else:
        abstract = "% （sections[] 里没有 abstract：不生成摘要环境）"
    terms = paper.get("index_terms")
    if isinstance(terms, list) and terms:
        index_terms = "\\begin{IEEEkeywords}\n" + ", ".join(tex_escape(t) for t in terms) + "\n\\end{IEEEkeywords}"
    else:
        index_terms = "% （paper.json 没有 index_terms[]：不生成 IEEEkeywords 环境）"
    body = "\n".join(f"\\input{{sections/{s}}}" for s in secs if s != "abstract")
    if (P["paper"] / "method_facts.tex").is_file():
        fact_macros = "\\input{method_facts.tex}"
    else:
        fact_macros = "% （没有 paper/method_facts.tex：不引方法事实宏 \\MF）"

    tpl_path = template_path()
    if not tpl_path.is_file():
        raise FileNotFoundError(f"模板不存在：{tpl_path}")
    text = Template(tpl_path.read_text(encoding="utf-8")).substitute(
        mode=mode,
        watermark=WATERMARK_TEX if mode == "review" else FINAL_NOTE,
        title=_title(paper),
        author_block=_anonymous_block(paper) if anon else _author_block(authors),
        fact_macros=fact_macros,
        abstract_block=abstract,
        index_terms_block=index_terms,
        sections=body,
    )
    return text, notes


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--mode", choices=list(MODES), default="review",
                        help="review（首页水印 NOT FOR SUBMISSION，缺省）或 final（无水印）")
    parser.add_argument("--anonymous", action="store_true",
                        help="匿名视图：作者行 Anonymous (trial draft)/Anonymous，无脚注与简介；"
                             "paper.json.anonymous=true 或 double_blind 时自动生效（配置是真源）")


def main(args: argparse.Namespace) -> GateResult:
    root = paths.data_root()
    P = paths.project_paths(root)
    text, notes = render_main_tex(root, args.mode, anonymous=True if args.anonymous else None)
    result = GateResult(target=args.target)
    for f in notes:
        result.add(f)
    paper = _read_json(P["config"] / "paper.json", "config/paper.json")
    for s in section_names(paper):
        if not (P["sections"] / f"{s}.tex").is_file():
            result.add(Finding(
                file=f"paper/sections/{s}.tex", line=0, rule="section_missing", severity="warn",
                message=f"sections[] 列了 {s}，但 paper/sections/{s}.tex 不存在（编译会缺文件；check_assembly 阻断）",
            ))
    out = P["paper"] / "main.tex"
    atomic_write_text(out, text)
    if not args.json:
        view = "anonymous" if (args.anonymous or is_anonymous_view(paper)) else "signed"
        print(f"写出 {out.relative_to(root).as_posix()}（mode={args.mode}，view={view}）")
    return result


if __name__ == "__main__":
    run_gate_main(
        main,
        description="由 IEEEtran 模板生成 paper/main.tex（review 带首页水印 / final 无水印）",
        prog="build_main_tex.py",
        add_arguments=_add_arguments,
    )
