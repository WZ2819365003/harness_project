"""闸协议：**坏输入一律 2，不是 1**（用例 13-4 / 13-5）。

家族 2026-08-19 实测的坑：Python 未捕获异常本身返 1，会被 runner 读成「普通提示」——
闸看着绿其实没跑完。所以每个 `check_*` / `build_*` 的入口都套 `protocol.run_gate_main`，
把任何异常归一成 `execution_status=error` → `exit_code()` → 2。

> D3 / D4 在本文件**追加**各自的闸：把脚本名加进 `GATES`，
> 再按需要补该闸特有的坏输入。通用的几条（坏项目指针、缺必需输入、非法 JSON）由
> `GATES` 参数化覆盖，不用各写一遍。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from core.protocol import GateResult, exit_code, gate_main
from d2_helpers import LIB_ROOT, build, run_script, spec_path, write_json

#: 已实现的闸/构建器（D3 / D4 往里加自己的）。
GATES = ["check_ledger", "build_ledger", "build_evidence_tex"]

#: 每个闸跑起来需要的夹具。
GATE_FIXTURE = {
    "check_ledger": "synthetic",
    "build_ledger": "synthetic",
    "build_evidence_tex": "synthetic",
}


# ——————————————————— 通用：坏输入一律 2 ———————————————————

@pytest.mark.parametrize("gate", GATES)
def test_broken_project_pointer_exits_2(gate, tmp_path, monkeypatch):
    """`SCI_PROJECT` 指向不存在的目录 → `ProjectPointerError` 被归一为 error（用例 13-5）。"""
    monkeypatch.setenv("SCI_PROJECT", str(tmp_path / "没有这个项目"))
    code, result = run_script(gate)
    assert code == 2
    assert result["execution_status"] == "error"
    assert result["publication_eligible"] is False


@pytest.mark.parametrize("gate", GATES)
def test_directory_without_config_is_not_a_project(gate, tmp_path, monkeypatch):
    """有目录但缺 `config/` → 硬报错，不回落到 harness 根（`paths.py` 的契约）。"""
    (tmp_path / "空壳").mkdir()
    monkeypatch.setenv("SCI_PROJECT", str(tmp_path / "空壳"))
    code, result = run_script(gate)
    assert (code, result["execution_status"]) == (2, "error")


@pytest.mark.parametrize("gate", GATES)
def test_bad_target_is_rejected_by_argparse(gate, tmp_project):
    tmp_project(GATE_FIXTURE[gate])
    with pytest.raises(SystemExit) as exc:
        run_script(gate, ["--target", "maybe"])
    assert exc.value.code == 2


# ——————————————————— check_ledger 的坏输入 ———————————————————

@pytest.mark.parametrize("gate", ["check_ledger", "build_ledger"])
def test_missing_ledger_spec_is_error_not_a_pass(gate, tmp_project):
    """用例 13-2：没有声明不是「没问题」，是没查。"""
    root = tmp_project("synthetic")
    spec_path(root).unlink()
    code, result = run_script(gate)
    assert (code, result["execution_status"]) == (2, "error")


@pytest.mark.parametrize("gate", ["check_ledger", "build_ledger"])
def test_ledger_spec_that_is_not_json(gate, tmp_project):
    root = tmp_project("synthetic")
    spec_path(root).write_text("{这不是 JSON", encoding="utf-8")
    code, result = run_script(gate)
    assert (code, result["execution_status"]) == (2, "error")


@pytest.mark.parametrize("gate", ["check_ledger", "build_ledger"])
def test_ledger_spec_that_fails_schema(gate, tmp_project):
    """写错字段名必须当场报，不能被悄悄忽略。"""
    root = tmp_project("synthetic")
    doc = json.loads(spec_path(root).read_text(encoding="utf-8"))
    doc["entries"][0]["precison"] = 4
    write_json(spec_path(root), doc)
    code, result = run_script(gate)
    assert (code, result["execution_status"]) == (2, "error")


def test_ledger_json_that_is_not_json(tmp_project):
    root = tmp_project("synthetic")
    build(root)
    (root / "evidence" / "ledger.json").write_text("[[[", encoding="utf-8")
    code, result = run_script("check_ledger")
    assert (code, result["execution_status"]) == (2, "error")


def test_missing_ledger_json_is_a_block_not_an_error(tmp_project):
    """计划 §3.4：台账缺失 → `block ledger_out_of_date`（可修，不是执行失败）。"""
    tmp_project("synthetic")
    code, result = run_script("check_ledger")
    assert code == 2
    assert result["execution_status"] == "ok"
    assert [f["rule"] for f in result["findings"]] == ["ledger_out_of_date"]


def test_check_ledger_writes_nothing(tmp_project):
    """只读闸：跑完一个字节都不许变。"""
    root = tmp_project("synthetic")
    build(root)
    before = {p: p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    code, _ = run_script("check_ledger")
    after = {p: p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    assert code == 0
    assert before == after


# ——————————————————— 归一化本身 ———————————————————

def test_any_exception_becomes_exit_2_not_1():
    def boom(args):
        raise RuntimeError("炸了")

    import io

    buf = io.StringIO()
    code = gate_main(boom, ["--json"], stream=buf)
    result = json.loads(buf.getvalue())
    assert code == 2
    assert result["execution_status"] == "error"
    assert result["findings"][0]["rule"] == "gate_execution_failed"


def test_exit_code_is_the_only_implementation():
    """闸脚本里不许出现自己解释的退出码常数——都走 `protocol.exit_code()`。"""
    assert exit_code(GateResult(target="review"), "review") == 0
    for name in GATES:
        src = (LIB_ROOT / "scripts" / f"{name}.py").read_text(encoding="utf-8")
        assert "sys.exit(2)" not in src and "sys.exit(1)" not in src, name
        assert "run_gate_main(" in src, name


# ——————————————————— 作为独立脚本跑（runner 是起子进程的）———————————————————

@pytest.mark.parametrize("gate", GATES)
def test_script_runs_as_a_subprocess(gate, tmp_project):
    """runner 用 `--target --json` 起子进程读结果，所以脚本必须能脱离 pytest 自己跑起来。"""
    root = tmp_project(GATE_FIXTURE[gate])
    if gate != "build_ledger":
        build(root)
    env = {**os.environ, "SCI_PROJECT": str(root)}
    proc = subprocess.run(
        [sys.executable, str(LIB_ROOT / "scripts" / f"{gate}.py"), "--target", "review", "--json"],
        capture_output=True, text=True, env=env, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["target"] == "review" and payload["execution_status"] == "ok"


@pytest.mark.parametrize("gate", GATES)
def test_help_is_chinese(gate):
    proc = subprocess.run(
        [sys.executable, str(LIB_ROOT / "scripts" / f"{gate}.py"), "--help"],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0
    assert "--target" in proc.stdout and "审阅" in proc.stdout


# ——————————————————— D4 的闸：check_scoping / check_research_readiness ———————————————————
#
# 不并进上面的 `GATES`：那一组的 `test_script_runs_as_a_subprocess` 断言 rc==0，而 S0 闸在
# 当前夹具上恒有一条 `profile_uncalibrated` warn（画像还没校准）→ rc=1，S2.5 闸恒有缺口 → 1/2。
# 「正向分支返 0」是 D2 那三个脚本的性质，不是全体闸的性质。

D4_GATES = ["check_scoping", "check_research_readiness", "build_claim_lock"]


@pytest.mark.parametrize("gate", D4_GATES)
@pytest.mark.parametrize("target", ["review", "submission"])
def test_d4_broken_project_pointer_exits_2(gate, target, tmp_path, monkeypatch):
    """用例 13-5：坏指针 → `ProjectPointerError` → error → 2（两目标都是 2）。"""
    monkeypatch.setenv("SCI_PROJECT", str(tmp_path / "没有这个项目"))
    code, result = run_script(gate, ["--target", target])
    assert code == 2
    assert result["execution_status"] == "error"
    assert result["publication_eligible"] is False


@pytest.mark.parametrize("gate", D4_GATES)
def test_d4_empty_project_exits_2(gate, tmp_path, monkeypatch):
    """用例 13-2/13-3：空壳项目（只有 `config/`，必需输入一个没有）→ 2，不是 0。

    「没有输入就没有问题」是最便宜的假绿：空目录跑出 0，等于告诉人这一项检查过了。
    """
    (tmp_path / "空项目" / "config").mkdir(parents=True)
    monkeypatch.setenv("SCI_PROJECT", str(tmp_path / "空项目"))
    code, result = run_script(gate)
    assert code == 2, f"{gate} 在空项目上返了 {code}"
    assert result["publication_eligible"] is False


@pytest.mark.parametrize("gate", D4_GATES)
def test_d4_gate_result_conforms_to_schema(gate, tmp_path, monkeypatch):
    """闸的 `--json` 输出必须过 `gate_result.schema.json`——runner 就是照这个 schema 读的。"""
    from test_schemas import check

    monkeypatch.setenv("SCI_PROJECT", str(tmp_path / "没有这个项目"))
    _, result = run_script(gate)
    check("gate_result.schema.json", result)


@pytest.mark.parametrize("gate", D4_GATES)
def test_d4_exit_code_is_the_only_implementation(gate):
    src = (LIB_ROOT / "scripts" / f"{gate}.py").read_text(encoding="utf-8")
    assert "sys.exit(2)" not in src and "sys.exit(1)" not in src, gate
    assert "run_gate_main(" in src, gate


@pytest.mark.parametrize("gate", D4_GATES)
def test_d4_help_is_chinese(gate):
    proc = subprocess.run(
        [sys.executable, str(LIB_ROOT / "scripts" / f"{gate}.py"), "--help"],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0
    assert "--target" in proc.stdout and "审阅" in proc.stdout


def test_check_scoping_runs_as_a_subprocess(tmp_project):
    """runner 起子进程读 `--json`，所以脚本必须能脱离 pytest 自己跑起来。"""
    root = tmp_project("real_t1")
    proc = subprocess.run(
        [sys.executable, str(LIB_ROOT / "scripts" / "check_scoping.py"), "--target", "review", "--json"],
        capture_output=True, text=True, check=False, env={**os.environ, "SCI_PROJECT": str(root)},
    )
    assert proc.returncode == 1, proc.stderr          # 画像未校准 → warn
    payload = json.loads(proc.stdout)
    assert payload["target"] == "review" and payload["execution_status"] == "ok"
    assert [f["rule"] for f in payload["findings"]] == ["profile_uncalibrated"]


# —— check_scoping 的坏输入 ——

@pytest.mark.parametrize("rel", ["config/paper.json", "config/claims.json", "inputs/登记表.json"])
def test_scoping_illegal_json_exits_2(tmp_project, rel):
    root = tmp_project("real_t1")
    (root / rel).write_text("{ 这不是 JSON", encoding="utf-8")
    code, result = run_script("check_scoping")
    assert (code, result["execution_status"]) == (2, "error")


@pytest.mark.parametrize("rel", ["config/paper.json", "config/claims.json", "inputs/登记表.json"])
def test_scoping_missing_required_input_exits_2(tmp_project, rel):
    root = tmp_project("real_t1")
    (root / rel).unlink()
    code, result = run_script("check_scoping")
    assert (code, result["execution_status"]) == (2, "error")


# —— check_research_readiness 的坏输入 ——

@pytest.mark.parametrize("rel", ["config/claims.json", "evidence/ledger.json"])
def test_readiness_illegal_json_exits_2(tmp_project, d4_ledger, rel):
    root = tmp_project("real_t1")
    d4_ledger(root)
    (root / rel).write_text("{ 这不是 JSON", encoding="utf-8")
    code, result = run_script("check_research_readiness")
    assert (code, result["execution_status"]) == (2, "error")


def test_readiness_without_ledger_is_error(tmp_project):
    """台账还没建就跑准入 → 必需输入缺失 → error 2（不是「没有台账所以没问题」）。"""
    tmp_project("real_t1")
    code, result = run_script("check_research_readiness")
    assert (code, result["execution_status"]) == (2, "error")


def test_readiness_broken_claim_lock_is_error(tmp_project, d4_ledger):
    root = tmp_project("real_t1")
    d4_ledger(root)
    (root / "config" / "claims.lock.json").write_text("{ 坏掉的 lock", encoding="utf-8")
    code, result = run_script("check_research_readiness")
    assert (code, result["execution_status"]) == (2, "error")


# ——————————————————— D3 的闸：数值、大纲、断言表、任务卡、落点索引 ———————————————————
#
# 同样不并进上面的 `GATES`：`build_writing_tasks` 在合成夹具上恒有一条 `claims_not_frozen`
# warn（主张表要到 S2.5 才冻），rc=1 是它的正常结局，不是坏输入。

D3_GATES = [
    "check_numbers",
    "check_outline",
    "build_assertions",
    "build_writing_tasks",
    "build_claim_index",
]

#: 每个 D3 闸读的必需输入（喂非法 JSON 用）。
D3_BAD_JSON = [
    ("check_numbers", [], "outline/assertions.lock.json"),
    ("check_numbers", [], "evidence/ledger.json"),
    ("check_outline", [], "outline/assertions.json"),
    ("check_outline", [], "config/claims.json"),
    ("build_assertions", ["--freeze"], "outline/assertions.json"),
    ("build_writing_tasks", [], "outline/assertions.lock.json"),
    ("build_claim_index", [], "outline/assertions.lock.json"),
]


@pytest.mark.parametrize("gate", D3_GATES)
@pytest.mark.parametrize("target", ["review", "submission"])
def test_d3_broken_project_pointer_exits_2(gate, target, tmp_path, monkeypatch):
    """用例 13-5：坏指针 → `ProjectPointerError` → error → 2（两目标都是 2）。"""
    monkeypatch.setenv("SCI_PROJECT", str(tmp_path / "没有这个项目"))
    code, result = run_script(gate, ["--target", target])
    assert code == 2
    assert result["execution_status"] == "error"
    assert result["publication_eligible"] is False


@pytest.mark.parametrize("gate", D3_GATES)
def test_d3_empty_project_exits_2(gate, tmp_path, monkeypatch):
    """用例 13-2/13-3：空壳项目（只有 `config/`）→ 2。

    「没有大纲/没有授权源/没有正文所以没问题」是最便宜的假绿。
    """
    (tmp_path / "空项目" / "config").mkdir(parents=True)
    monkeypatch.setenv("SCI_PROJECT", str(tmp_path / "空项目"))
    code, result = run_script(gate)
    assert code == 2, f"{gate} 在空项目上返了 {code}"
    assert result["publication_eligible"] is False


@pytest.mark.parametrize("gate, argv, rel", D3_BAD_JSON)
def test_d3_illegal_json_exits_2(gate, argv, rel, tmp_project):
    root = tmp_project("synthetic")
    build(root)
    (root / rel).write_text("{ 这不是 JSON", encoding="utf-8")
    code, result = run_script(gate, argv)
    assert (code, result["execution_status"]) == (2, "error")


def test_d3_malformed_outline_exits_2(tmp_project):
    """`build_assertions` 的必需输入是 `outline/outline.md`（不是 JSON，单独喂一次坏的）。"""
    root = tmp_project("synthetic")
    (root / "outline" / "outline.md").write_text("<!-- A: a1 | relation=value -->\n", encoding="utf-8")
    code, result = run_script("build_assertions")
    assert (code, result["execution_status"]) == (2, "error")


@pytest.mark.parametrize("gate", D3_GATES)
def test_d3_gate_result_conforms_to_schema(gate, tmp_path, monkeypatch):
    from test_schemas import check

    monkeypatch.setenv("SCI_PROJECT", str(tmp_path / "没有这个项目"))
    _, result = run_script(gate)
    check("gate_result.schema.json", result)


@pytest.mark.parametrize("gate", D3_GATES)
def test_d3_exit_code_is_the_only_implementation(gate):
    src = (LIB_ROOT / "scripts" / f"{gate}.py").read_text(encoding="utf-8")
    assert "sys.exit(2)" not in src and "sys.exit(1)" not in src, gate
    assert "run_gate_main(" in src, gate


@pytest.mark.parametrize("gate", D3_GATES)
def test_d3_help_is_chinese(gate):
    proc = subprocess.run(
        [sys.executable, str(LIB_ROOT / "scripts" / f"{gate}.py"), "--help"],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0
    assert "--target" in proc.stdout and "审阅" in proc.stdout


@pytest.mark.parametrize("gate", ["check_numbers", "check_outline", "build_claim_index"])
def test_d3_script_runs_as_a_subprocess(gate, tmp_project):
    """runner 起子进程读 `--json`：脚本必须能脱离 pytest 自己跑起来，且在合成夹具上返 0。"""
    root = tmp_project("synthetic")
    build(root)
    proc = subprocess.run(
        [sys.executable, str(LIB_ROOT / "scripts" / f"{gate}.py"), "--target", "review", "--json"],
        capture_output=True, text=True, check=False,
        env={**os.environ, "SCI_PROJECT": str(root)},
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["target"] == "review" and payload["execution_status"] == "ok"
    assert payload["publication_eligible"] is True


@pytest.mark.parametrize("gate", ["check_numbers", "check_outline"])
def test_d3_read_only_gates_write_nothing(gate, tmp_project):
    root = tmp_project("synthetic")
    build(root)
    before = {p: p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    code, _ = run_script(gate)
    assert code == 0
    assert {p: p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()} == before
