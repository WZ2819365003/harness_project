#!/usr/bin/env python3
"""编译日志解析 + 编译记录（`build/compile_record.json`）的共用规则（切片 2 §3D / §6D-19 / §7D-11）。

两半，`compile_paper.py`（写）与 `check_compile.py`（只读核）共用同一份规则——两边各写一份
「哪些文件算编译输入」，就会出现「编译器记的一套、检查器算的另一套」，旧 PDF 假绿就从这条缝里钻出来。

**一、日志解析** `parse_log(text) -> CompileLog`

TeX 日志按 `max_print_line = 79` 硬折行（tectonic 0.17 实测最长 79 列），长标签的警告会被拆成两行：

    LaTeX Warning: Reference `fig:a-very-long-label-name-that-will-certainly-wrap-t
    he-tex-log-line' on page 1 undefined on input line 2.

所以先 `unwrap_log()`：一行恰好 79 列就与下一行拼接，再按逻辑行匹配。认这几类：

| 类 | 形状 |
|---|---|
| `errors` | 以 `! ` 开头的行（缺文件类除外）；tectonic 遇错即停，`rc≠0` 且无 PDF |
| `missing_files` | `! LaTeX Error: File `x' not found.`、`! Unable to load picture or PDF file 'x'.` |
| `undefined_references` | `LaTeX Warning: Reference `x' on page N undefined on input line M.` |
| `undefined_citations` | `… Warning: Citation `x' on page N undefined …` |
| `multiply_defined` | `LaTeX Warning: Label `x' multiply defined.` |
| `overfull` | `Overfull \\hbox (12.3pt too wide) in paragraph at lines a--b` / `detected at line n` / `in alignment at lines a--b` |
| `missing_characters` | `Missing character: There is no 分 ("5206) in font ptmr8t!`（字体里没有这个字形，PDF 里**静默丢字**） |

**二、编译记录**

- 编译输入 = `paper/**` + `figures/out/**`（跳过以 `.` 开头的路径段）+ 模板
  `assets/templates/ieeetran/main.tex.tmpl`（harness 侧，`scope: harness`）。`compile_paper` 复制进
  `build/tmp_<ts>/` 的就是这一套；`check_compile` 重算这一套与记录比。
- `paper/main.tex` 首部 `% harness-mode: review|final` 是模式标记（`build_main_tex.py` 写）。
- bundle：`requirements.lock.md` 里的 `bundle URL：`<url>`` 与 `bundle 摘要：`<sha256>``
  （格式见 `skills/拼装编译/SKILL.md`）；lock 未记时退回 `FALLBACK_BUNDLE_URL` 并在记录里标
  `source: fallback`（`check_compile` 记 warn `bundle_unlocked`）。摘要取 tectonic 用户缓存
  `hashes/<转义 URL>` 文件的内容（`:` → `,58,`，`/` → `,47,`，0.17 实测）。
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from core import paths

__all__ = [
    "MAX_PRINT_LINE",
    "LogIssue",
    "CompileLog",
    "unwrap_log",
    "parse_log",
    "RECORD_VERSION",
    "MODES",
    "MODE_RE",
    "FALLBACK_BUNDLE_URL",
    "TECTONIC_BIN_ENV",
    "build_files",
    "template_path",
    "template_rel",
    "sha256_file",
    "sha256_bytes",
    "iter_input_files",
    "compile_inputs",
    "diff_inputs",
    "read_mode",
    "read_record",
    "locked_bundle",
    "cache_name_for_url",
    "cached_bundle_digest",
    "find_tectonic",
    "tectonic_version",
    "tectonic_cache_dir",
]

#: TeX 日志折行宽度（tectonic 0.17 实测：最长行 79 列）。
MAX_PRINT_LINE = 79


# ——————————————————————————— 日志解析 ———————————————————————————

@dataclass
class LogIssue:
    """日志里的一条问题。`log_line` 是**物理行号**（1 起），`input_line` 是 TeX 报的源文件行号。"""

    kind: str
    log_line: int
    message: str
    name: str | None = None
    input_line: int | None = None
    amount_pt: float | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "kind": self.kind, "log_line": self.log_line, "message": self.message,
            "name": self.name, "input_line": self.input_line, "amount_pt": self.amount_pt,
        }


@dataclass
class CompileLog:
    errors: list[LogIssue] = field(default_factory=list)
    missing_files: list[LogIssue] = field(default_factory=list)
    undefined_references: list[LogIssue] = field(default_factory=list)
    undefined_citations: list[LogIssue] = field(default_factory=list)
    multiply_defined: list[LogIssue] = field(default_factory=list)
    overfull: list[LogIssue] = field(default_factory=list)
    missing_characters: list[LogIssue] = field(default_factory=list)

    @property
    def max_overfull_pt(self) -> float:
        return max((i.amount_pt or 0.0 for i in self.overfull), default=0.0)

    def overfull_over(self, threshold_pt: float) -> list[LogIssue]:
        return [i for i in self.overfull if (i.amount_pt or 0.0) > threshold_pt]


def unwrap_log(text: str) -> list[tuple[int, str]]:
    """把 79 列硬折行拼回逻辑行，返回 `[(起始物理行号, 逻辑行), …]`。"""
    out: list[tuple[int, str]] = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        start = i + 1
        buf = lines[i]
        cur = lines[i]
        while len(cur) == MAX_PRINT_LINE and i + 1 < len(lines):
            i += 1
            cur = lines[i]
            buf += cur
        out.append((start, buf))
        i += 1
    return out


_MISSING_RES = (
    re.compile(r"^! LaTeX Error: File `(?P<name>[^']+)' not found"),
    re.compile(r"^! Unable to load picture or PDF file '(?P<name>[^']+)'"),
    re.compile(r"^! I can't find file `(?P<name>[^']+)'"),
)
_UNDEF_REF_RE = re.compile(
    r"LaTeX Warning: Reference `(?P<name>.+?)' on page (?P<page>\d+) undefined on input line (?P<line>\d+)"
)
_UNDEF_CITE_RE = re.compile(
    r"Warning: Citation `(?P<name>.+?)' on page (?P<page>\d+) undefined(?: on input line (?P<line>\d+))?"
)
_MULTI_RE = re.compile(r"LaTeX Warning: Label `(?P<name>.+?)' multiply defined")
_MISSING_CHAR_RE = re.compile(r"^Missing character: There is no (?P<ch>.+?) \((?P<code>[^)]*)\) in font (?P<font>[^!]+)!")
_OVERFULL_RE = re.compile(
    r"^Overfull \\hbox \((?P<pt>\d+(?:\.\d+)?)pt too wide\) "
    r"(?:in paragraph at lines (?P<a>\d+)--(?P<b>\d+)|detected at line (?P<d>\d+)|in alignment at lines (?P<c>\d+)--\d+)"
)


def parse_log(text: str) -> CompileLog:
    """解析 `main.log` 全文。只认形状，不猜含义；同一标签/键多次出现各记一条（调用方自己去重）。"""
    log = CompileLog()
    for lineno, line in unwrap_log(text):
        if line.startswith("! "):
            for rx in _MISSING_RES:
                m = rx.match(line)
                if m:
                    log.missing_files.append(
                        LogIssue("missing_file", lineno, line[2:].strip(), name=m["name"])
                    )
                    break
            else:
                log.errors.append(LogIssue("error", lineno, line[2:].strip()))
            continue
        m = _UNDEF_REF_RE.search(line)
        if m:
            log.undefined_references.append(
                LogIssue("undefined_reference", lineno, line.strip(), name=m["name"],
                         input_line=int(m["line"]))
            )
            continue
        m = _UNDEF_CITE_RE.search(line)
        if m:
            log.undefined_citations.append(
                LogIssue("undefined_citation", lineno, line.strip(), name=m["name"],
                         input_line=int(m["line"]) if m["line"] else None)
            )
            continue
        m = _MULTI_RE.search(line)
        if m:
            log.multiply_defined.append(
                LogIssue("multiply_defined", lineno, line.strip(), name=m["name"])
            )
            continue
        m = _MISSING_CHAR_RE.match(line)
        if m:
            log.missing_characters.append(
                LogIssue("missing_character", lineno, line.strip(), name=f"{m['ch']} ({m['code']}) / {m['font']}")
            )
            continue
        m = _OVERFULL_RE.match(line)
        if m:
            at = m["a"] or m["d"] or m["c"]
            log.overfull.append(
                LogIssue("overfull_hbox", lineno, line.strip(), input_line=int(at) if at else None,
                         amount_pt=float(m["pt"]))
            )
    return log


# ——————————————————————————— 编译记录 ———————————————————————————

RECORD_VERSION = 1
MODES: tuple[str, ...] = ("review", "final")
#: `paper/main.tex` 里的模式标记（`build_main_tex.py` 写在文件头）。
MODE_RE = re.compile(r"^%\s*harness-mode:\s*(?P<mode>review|final)\s*$", re.M)

#: lock 未记 bundle 时的退回值（本机 tectonic 0.17 用户缓存里实际存在的那一个，2026-09-23 实测）。
FALLBACK_BUNDLE_URL = "https://relay.fullyjustified.net/default_bundle_v33.tar"
#: 可选：指定 tectonic 可执行文件（测试「未安装」时用）。
TECTONIC_BIN_ENV = "TECTONIC_BIN"

_LOCK_URL_RE = re.compile(r"bundle\s*URL[^`\n]*`(?P<url>https?://[^`\s]+)`", re.I)
_LOCK_DIGEST_RE = re.compile(r"bundle\s*摘要[^`\n]*`(?P<digest>[0-9a-f]{64})`", re.I)


def build_files(root: Path) -> dict[str, Path]:
    """S6 在 `build/` 下的固定文件名。"""
    b = paths.project_paths(root)["build"]
    return {
        "dir": b,
        "pdf": b / "paper.pdf",
        "log": b / "main.log",
        "blg": b / "main.blg",
        "record": b / "compile_record.json",
        "deps": b / "deps.json",
        "console": b / "compile_console.log",
    }


def template_path() -> Path:
    return paths.templates_dir() / "ieeetran" / "main.tex.tmpl"


def template_rel() -> str:
    return template_path().relative_to(paths.HARNESS_ROOT).as_posix()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _hidden(rel_parts: Iterable[str]) -> bool:
    return any(part.startswith(".") for part in rel_parts)


def iter_input_files(root: Path) -> list[tuple[str, Path]]:
    """编译输入里的**项目文件**：`paper/**` + `figures/out/**`（排序；跳过 `.` 开头的路径段）。"""
    P = paths.project_paths(root)
    out: list[tuple[str, Path]] = []
    for base in (P["paper"], P["figures"] / "out"):
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(root)
            if _hidden(rel.parts):
                continue
            out.append((rel.as_posix(), p))
    return out


def compile_inputs(root: Path) -> list[dict[str, str]]:
    """当前盘上的编译输入摘要（`compile_record.inputs` 的同一口径）。"""
    items = [
        {"scope": "project", "path": rel, "sha256": sha256_file(p)}
        for rel, p in iter_input_files(root)
    ]
    tpl = template_path()
    items.append({
        "scope": "harness",
        "path": template_rel(),
        "sha256": sha256_file(tpl) if tpl.is_file() else "MISSING",
    })
    return items


def diff_inputs(recorded: list[dict[str, Any]], current: list[dict[str, Any]]) -> dict[str, list[str]]:
    """两份输入摘要的差：`changed` / `added`（当前有、记录无）/ `removed`（记录有、当前无）。"""
    def keyed(items: list[dict[str, Any]]) -> dict[str, str]:
        out: dict[str, str] = {}
        for it in items:
            if isinstance(it, dict) and "path" in it:
                label = it["path"] if it.get("scope", "project") == "project" else f"@harness/{it['path']}"
                out[label] = str(it.get("sha256"))
        return out

    old, new = keyed(recorded), keyed(current)
    return {
        "changed": sorted(k for k in old.keys() & new.keys() if old[k] != new[k]),
        "added": sorted(new.keys() - old.keys()),
        "removed": sorted(old.keys() - new.keys()),
    }


def read_mode(main_tex_text: str) -> str | None:
    m = MODE_RE.search(main_tex_text)
    return m["mode"] if m else None


def read_record(root: Path) -> dict[str, Any] | None:
    """读 `build/compile_record.json`；不存在 → None；坏 JSON → `ValueError`（执行错误）。"""
    p = build_files(root)["record"]
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{p} 不是合法 JSON（{exc}）；重跑 compile_paper.py") from exc
    if not isinstance(doc, dict):
        raise ValueError(f"{p} 顶层不是对象；重跑 compile_paper.py")
    return doc


# ——————————————————————————— tectonic 与 bundle ———————————————————————————

def locked_bundle(lock_path: Path | None = None) -> tuple[str | None, str | None]:
    """`requirements.lock.md` 里锁定的 `(bundle URL, bundle 摘要)`；没记的项为 None。"""
    p = lock_path or (paths.HARNESS_ROOT / "requirements.lock.md")
    if not p.is_file():
        return None, None
    text = p.read_text(encoding="utf-8")
    url = _LOCK_URL_RE.search(text)
    digest = _LOCK_DIGEST_RE.search(text)
    return (url["url"] if url else None), (digest["digest"] if digest else None)


def cache_name_for_url(url: str) -> str:
    """tectonic 用户缓存 `hashes/` 下的文件名：`:` → `,58,`，`/` → `,47,`（0.17 实测）。"""
    return url.replace(":", ",58,").replace("/", ",47,")


def cached_bundle_digest(url: str, cache_dir: Path | None) -> str | None:
    if cache_dir is None:
        return None
    f = Path(cache_dir) / "hashes" / cache_name_for_url(url)
    if not f.is_file():
        return None
    text = f.read_text(encoding="utf-8", errors="replace").strip()
    return text if re.fullmatch(r"[0-9a-f]{64}", text) else None


def find_tectonic() -> str:
    """tectonic 可执行文件；找不到 → `FileNotFoundError`（执行错误，不降级）。"""
    import os

    env = os.environ.get(TECTONIC_BIN_ENV, "").strip()
    if env:
        if Path(env).is_file() and os.access(env, os.X_OK):
            return env
        raise FileNotFoundError(f"{TECTONIC_BIN_ENV}={env} 不是可执行文件")
    found = shutil.which("tectonic")
    if not found:
        raise FileNotFoundError(
            "找不到 tectonic（PATH 里没有）。macOS：brew install tectonic；"
            f"或设 {TECTONIC_BIN_ENV}=<可执行文件>。编译不许在没有工具时跳过"
        )
    return found


def tectonic_version(binary: str) -> str:
    proc = subprocess.run([binary, "--version"], stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=60)
    return (proc.stdout or proc.stderr).strip().splitlines()[0] if (proc.stdout or proc.stderr).strip() else "unknown"


def tectonic_cache_dir(binary: str) -> Path | None:
    """`tectonic -X show user-cache-dir`（打印的是 `…/bundles`）。取不到 → None。"""
    try:
        proc = subprocess.run([binary, "-X", "show", "user-cache-dir"], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    for line in (proc.stdout or "").splitlines():
        line = line.strip()
        if line.startswith("/"):
            return Path(line)
    return None
