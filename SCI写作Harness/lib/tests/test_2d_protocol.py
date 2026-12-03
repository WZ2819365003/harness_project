"""2D · 闸协议：2D 的 5 个闸与 3 个构建器——坏输入一律 2、退出码只经 `protocol.exit_code`、子进程可跑。

`test_gate_protocol.py` 的 `GATES` 表不归 2D 改，这里对 2D 自己的脚本做同样的几条（计划 §2 所有权）。
"""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from core import paths
from test_2d_helpers import run

GATES = ["check_compile", "check_limits", "check_assembly", "check_layout", "check_anonymization"]
BUILDERS = ["build_main_tex", "compile_paper", "build_review_pdf"]


@pytest.mark.parametrize("name", GATES + BUILDERS)
def test_broken_project_pointer_is_2(name, tmp_path, monkeypatch):
    monkeypatch.setenv("SCI_PROJECT", str(tmp_path / "没有这个项目"))
    code, res = run(name)
    assert (code, res["execution_status"], res["publication_eligible"]) == (2, "error", False)


@pytest.mark.parametrize("name", GATES + BUILDERS)
def test_bad_target_is_rejected(name, td_project):
    with pytest.raises(SystemExit) as exc:
        run(name, ["--target", "maybe"])
    assert exc.value.code == 2


@pytest.mark.parametrize("name", GATES)
def test_missing_paper_json_is_error(name, td_project):
    (td_project / "config" / "paper.json").unlink()
    code, res = run(name)
    assert (code, res["execution_status"]) == (2, "error")


@pytest.mark.parametrize("name", GATES + BUILDERS)
def test_exit_code_only_via_protocol(name):
    src = (paths.HARNESS_ROOT / "lib" / "scripts" / f"{name}.py").read_text(encoding="utf-8")
    assert "sys.exit(2)" not in src and "sys.exit(1)" not in src
    assert "run_gate_main(" in src


@pytest.mark.parametrize("name", GATES)
def test_gate_runs_as_subprocess_with_schema_valid_json(name, td_project):
    """runner 的调用形：`python lib/scripts/<闸>.py --target review --json`，stdout 过 gate_result schema。"""
    from core.state import _gate_result_schema_errors

    proc = subprocess.run(
        [sys.executable, f"lib/scripts/{name}.py", "--target", "review", "--json"],
        cwd=str(paths.HARNESS_ROOT), capture_output=True, text=True, timeout=300,
        env={**__import__("os").environ, "SCI_PROJECT": str(td_project)},
    )
    payload = json.loads(proc.stdout)
    assert _gate_result_schema_errors(payload) == []
    assert payload["target"] == "review" and proc.returncode in (0, 1)
