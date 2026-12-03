"""2D（S6 拼装编译）测试的共用助手——**本文件没有测试用例**。

以 `test_2d_` 开头只是为了落在 2D 的文件所有权里（计划 §2）；pytest 收集到它不会有用例。
`conftest.py` 的 `td_*` 夹具与各 `test_2d_*.py` 都从这里取函数。

夹具工程 `fixtures/tex/`：最小可编译 IEEEtran 工程（摘要 + 2 节、1 图、2 条 bib、最小合法 manifest、
一条台账与由它生成的 `evidence.tex`）。**tectonic 真跑**：本机缓存缺包时会联网拉（§6D-23：离线则失败，不 skip）。
"""
from __future__ import annotations

import json
import os
import shutil
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence

from d2_helpers import run_script

FIXTURES = Path(__file__).resolve().parent / "fixtures"
TEX_FIXTURE = FIXTURES / "tex"


@contextmanager
def project_env(root: Path) -> Iterator[Path]:
    """临时把 `SCI_PROJECT` 指到 `root`（会话级夹具里用；函数级测试用 monkeypatch）。"""
    old = os.environ.get("SCI_PROJECT")
    os.environ["SCI_PROJECT"] = str(root)
    try:
        yield root
    finally:
        if old is None:
            os.environ.pop("SCI_PROJECT", None)
        else:
            os.environ["SCI_PROJECT"] = old


def run(name: str, argv: Sequence[str] = (), *, root: Path | None = None) -> tuple[int, dict]:
    """跑一个 2D 脚本（进程内，走 `protocol.gate_main`），返回 `(退出码, gate_result)`。"""
    if root is None:
        return run_script(name, argv)
    with project_env(root):
        return run_script(name, argv)


def build(root: Path, mode: str = "review") -> tuple[int, dict]:
    return run("build_main_tex", ["--mode", mode], root=root)


def compile_(root: Path, *extra: str) -> tuple[int, dict]:
    return run("compile_paper", list(extra), root=root)


def build_and_compile(root: Path, mode: str = "review") -> tuple[int, dict]:
    code, res = build(root, mode)
    assert code in (0, 1), res
    return compile_(root)


def make_compiled_base(dst: Path) -> Path:
    """复制夹具并以 review 模式编译一次（会话级复用）。"""
    root = dst / "tex"
    shutil.copytree(TEX_FIXTURE, root)
    code, res = build_and_compile(root)
    assert code == 0, f"夹具工程编译失败：{json.dumps(res, ensure_ascii=False)[:2000]}"
    return root


def rules(result: dict) -> list[str]:
    return [f["rule"] for f in result["findings"]]


def findings(result: dict, rule: str) -> list[dict]:
    return [f for f in result["findings"] if f["rule"] == rule]


def severities(result: dict, rule: str) -> set[str]:
    return {f["severity"] for f in findings(result, rule)}


def edit(root: Path, rel: str, fn: Callable[[str], str]) -> Path:
    p = root / rel
    p.write_text(fn(p.read_text(encoding="utf-8")), encoding="utf-8")
    return p


def read_json(p: Path) -> Any:
    return json.loads(Path(p).read_text(encoding="utf-8"))


def write_json(p: Path, doc: Any) -> None:
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def journals_with(tmp: Path, **profile: Any) -> Path:
    """在 `tmp/journals/TII/regular_paper/initial.json` 写一份画像（基于真画像覆盖字段），返回 journals 目录。"""
    from core import paths

    base = read_json(paths.HARNESS_ROOT / "assets" / "journals" / "TII" / "regular_paper" / "initial.json")
    base.update(profile)
    d = tmp / "journals"
    write_json(d / "TII" / "regular_paper" / "initial.json", base)
    return d


FILLER = (
    "Load forecasting models are compared on a rolling split with the same inputs and the same scoring rule, "
    "and every reported number is taken from the evidence ledger rather than typed by hand. "
)
