"""2B · S2.5 接入 preflight 复核（切片 2 §3B 末条 / §8-8）。

`check_research_readiness` 不再挂固定缺口 `not_implemented:preflight_review`，改为**进程内**调用
`review_judgment` 的 preflight `--check` 函数（`review_core.judgment.check`），结果并入本闸：
无记录 → gap `preflight_missing:<J>`；needs_fix → block；缺 preflight 输入 → error 2。
另：scope 缺口的 owner 按缺的 scope 定（§8-8）。
"""
from __future__ import annotations

import hashlib
import io
import json

import pytest

from core.protocol import gate_main

import scripts.check_research_readiness as readiness
from review_core import judgment

PREFLIGHT_GAPS = {"preflight_missing:J1", "preflight_missing:J3", "preflight_missing:J8"}


@pytest.fixture
def project(tmp_project, d4_ledger, d4_claims, b2_review_inputs, b2_fake_codex):
    root = tmp_project("real_t1")
    d4_ledger(root)
    d4_claims(root, keep=("C1",))
    b2_review_inputs(root)
    # W5：运行期缺省复核后端改为 agent（驱动模型，--run 只导出证据包）；本文件测的是显式选择的 codex 后端（历史兼容）
    from test_w5_helpers import set_reviewer

    set_reviewer(root, "codex")
    return root


def call(target: str = "review") -> tuple[int, dict]:
    buf = io.StringIO()
    code = gate_main(readiness.main, ["--target", target, "--json"], stream=buf)
    return code, json.loads(buf.getvalue())


def gap_ids(payload: dict) -> set[str]:
    return {g["gap_id"] for g in payload["gaps"]}


def rules(payload: dict) -> list[str]:
    return [f["rule"] for f in payload["findings"]]


def test_fixed_preflight_gap_is_replaced_by_real_check(project):
    code, payload = call("review")
    assert code == 1
    assert "not_implemented:preflight_review" not in gap_ids(payload)
    assert PREFLIGHT_GAPS <= gap_ids(payload)
    # 另两条仍未实施（切片 3）
    assert {"not_implemented:journal_scope", "not_implemented:baseline_fairness"} <= gap_ids(payload)
    assert call("submission")[0] == 2


def test_pass_records_close_the_preflight_gaps(project, b2_fake_codex):
    b2_fake_codex("pass")
    judgment.run("preflight", root=project)
    code, payload = call("review")
    assert not (PREFLIGHT_GAPS & gap_ids(payload)), payload["gaps"]
    assert code == 1                      # pending / not_implemented 仍在
    assert not [r for r in rules(payload) if r.startswith("preflight_")]


def test_needs_fix_blocks_readiness_with_location(project, b2_fake_codex):
    b2_fake_codex("pass", ITEM_VERDICTS="J8=needs_fix", ISSUE_FILE="config/method_facts.json", ISSUE_LINE=5)
    judgment.run("preflight", root=project)
    for target in ("review", "submission"):
        code, payload = call(target)
        assert code == 2
        hit = [f for f in payload["findings"] if f["rule"] == "preflight_needs_fix"]
        assert hit and hit[0]["file"] == "config/method_facts.json" and hit[0]["line"] == 5
        assert hit[0]["extra"]["item_id"] == "J8"


def test_missing_preflight_inputs_is_an_error(project):
    (project / "config" / "symbols.json").unlink()
    for target in ("review", "submission"):
        code, payload = call(target)
        assert code == 2 and payload["execution_status"] == "error"
        miss = [f for f in payload["findings"] if f["rule"] == "preflight_missing_inputs"]
        assert miss and miss[0]["file"] == "config/symbols.json"
        assert miss[0]["extra"]["missing_inputs"][0]["item_ids"] == ["J8"]


def test_readiness_stays_read_only_with_records(project, b2_fake_codex):
    judgment.run("preflight", root=project)

    def snapshot():
        return {p.relative_to(project).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(project.rglob("*")) if p.is_file()}

    before = snapshot()
    call("review")
    call("submission")
    assert snapshot() == before


# ——————————————————————————— §8-8：scope 缺口 owner 按缺的 scope 定 ———————————————————————————

def owners(payload: dict) -> dict[str, str]:
    return {g["gap_id"]: g["owner"] for g in payload["gaps"]}


def test_scope_owner_generalization(project, d4_claims):
    d4_claims(project, keep=("C1",),
              C1={"required_verification_scopes": ["source", "computation", "generalization"]})
    _, payload = call("review")
    assert owners(payload)["scope:C1:t1.city_monthly.delta"] == readiness.OWNER_SCOPE == "研究团队（补泛化评估）"


def test_scope_owner_computation(project, d4_claims):
    d4_claims(project, keep=("C1",), C1={"supporting_evidence": ["t1.city_monthly.baseline"],
                                         "required_verification_scopes": ["source", "computation"]})
    _, payload = call("review")
    assert owners(payload)["scope:C1:t1.city_monthly.baseline"] == readiness.OWNER_PENDING == "研究团队（证据核验）"


def test_scope_owner_both(project, d4_claims):
    d4_claims(project, keep=("C1",), C1={"supporting_evidence": ["t1.city_monthly.baseline"],
                                         "required_verification_scopes": ["source", "computation", "generalization"]})
    _, payload = call("review")
    owner = owners(payload)["scope:C1:t1.city_monthly.baseline"]
    assert readiness.OWNER_PENDING in owner and readiness.OWNER_SCOPE in owner


# ——————————————————————————— runner 路径（§7G-17）：跑闸前锁内刷新记录 ———————————————————————————

def test_runner_refreshes_records_before_the_s2_5_gate(project, b2_fake_codex, capsys):
    import scripts.harness_run as harness_run
    from review_core import verdict

    judgment.run("preflight", root=project)
    argv = ["run", "S2_5", "--target", "review", "--force", "--reason", "2B 测试：只验 preflight 接线"]
    assert harness_run.main(argv) == 1
    out = capsys.readouterr().out
    assert "preflight_missing" not in out and "preflight_needs_fix" not in out

    f = project / "config" / "method_facts.json"                 # J1 与 J8 读它，J3 不读
    f.write_bytes(f.read_bytes() + b" ")
    assert harness_run.main(argv) == 1
    out = capsys.readouterr().out
    assert "preflight_missing:J1" in out and "preflight_missing:J8" in out and "preflight_missing:J3" not in out
    status = {r.scope: r.status for r in verdict.load_records(project, "preflight")[0]}
    assert status == {"J1": "invalidated", "J3": "valid", "J8": "invalidated"}   # runner 落盘，闸没写
    gaps = json.loads((project / "台账" / "gaps.review.json").read_text(encoding="utf-8"))
    assert {"preflight_missing:J1", "preflight_missing:J8"} <= {g["gap_id"] for g in gaps["gaps"]}
