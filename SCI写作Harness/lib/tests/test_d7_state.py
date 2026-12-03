"""D7 修复轮 2 · 闭包汇总的缺口口径（Codex 实施审查第 2 轮问题 4）。

D6 给每阶段落了 `summary`，但 `summary.gap` 只数 `gaps[]`，而协议里
`GateResult.has_gap` 是「gap 级 finding **或** 非空 gaps」。一个只返
`severity=gap` finding、不带 `Gap` 对象的闸：本阶段退 1、`eligible=false`，
落盘却是 `summary.gap = 0` —— 下游读这一格，`upstream_gap` 一条都不记，
review 退 0、`eligible=true`。缺口在闭包里凭空消失了。

裁决（第 2 轮第 4 条）：`summary.gap` 与传播用 `GateResult.has_gap` 同一口径；
计划 §13 定的算法是 `gap = count("gap") + len(gaps)`，`gap_ids` 合并
`finding.rule` 与 `gap_id`。下游 `upstream_gap` 对两者都触发。

探针闸是临时 python 脚本（`gate_command` 被换掉），真实闸文件一个字节都不动。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from core import state as st
from core.protocol import Finding, GateResult, Gap
from core.state import Stage, StageTable


@pytest.fixture
def project(tmp_project, d4_ledger, d4_claims):
    root = tmp_project("real_t1")
    d4_ledger(root)
    d4_claims(root, keep=("C1",))
    return root


def two_stage_table(gates: tuple[str, ...] = ()) -> StageTable:
    """S0（带探针闸）→ S1（无闸）。下游自己一条 finding 都没有，看的全是闭包汇总。"""
    return StageTable(
        version=1,
        rebuildable_indexes=(),
        stages=(
            Stage(id="S0", name="立项", enabled=True, depends=(), soft_depends=(),
                  products=(), gates=gates),
            Stage(id="S1", name="证据导入与核验", enabled=True, depends=("S0",),
                  soft_depends=(), products=(), gates=()),
        ),
    )


def write_probe(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "probe_gate.py"
    p.write_text(
        "import json, sys\n"
        "target = sys.argv[sys.argv.index('--target') + 1]\n" + body,
        encoding="utf-8",
    )
    return p


def use_probe(monkeypatch, probe: Path) -> None:
    monkeypatch.setattr(
        st, "gate_command",
        lambda gate, target: [sys.executable, str(probe), "--target", target, "--json"],
    )


#: 只有 gap 级 finding、`gaps` 为空 —— 协议认它有缺口（`has_gap`），D6 的摘要不认。
GAP_FINDING_ONLY = (
    "print(json.dumps({'target': target, 'execution_status': 'ok',"
    " 'publication_eligible': False,"
    " 'findings': [{'file': 'config/claims.json', 'line': 0, 'rule': 'not_implemented',"
    " 'severity': 'gap', 'message': '协议探针：gap 级 finding，没有 Gap 对象',"
    " 'extra': {}}], 'gaps': []}))\n"
)

PROBE_GATE = ("check_scoping.py",)


def summary_of(root: Path, stage_id: str, slot: str = "review") -> dict:
    doc = json.loads((root / "台账" / "stages.json").read_text(encoding="utf-8"))
    return doc[stage_id][slot]["summary"]      # 切片 2：v2 分槽


def gap_ids_of(outcome) -> set[str]:
    return {g.gap_id for g in outcome.result.gaps}


# ——————————————————— summarize() 自身的口径 ———————————————————

def test_d7_4_summarize_counts_a_gap_finding_without_a_gap_object():
    """`summarize()` 必须与 `GateResult.has_gap` 同一口径。"""
    result = GateResult(target="review")
    result.add(Finding(file="x", line=0, rule="not_implemented", severity="gap", message="m"))
    assert result.has_gap is True
    summary = st.summarize(result, "review")
    assert summary["gap"] > 0, summary
    assert "not_implemented" in summary["gap_ids"], summary
    assert summary["eligible"] is False


def test_d7_4_summarize_merges_gap_ids_and_finding_rules():
    """`gap_ids` 合并 `Gap.gap_id` 与 gap 级 finding 的 rule（计划 §13）。"""
    result = GateResult(target="review")
    result.add(Finding(file="x", line=0, rule="pending_key", severity="gap", message="m"))
    result.add_gap(Gap(gap_id="pending:k", closing_condition="c", owner="o"))
    summary = st.summarize(result, "review")
    assert summary["gap"] == 2, summary
    assert set(summary["gap_ids"]) == {"pending:k", "pending_key"}, summary


def test_d7_4_no_gap_stays_zero():
    """正向：既没有 gap finding 也没有 Gap → 0，不许把 warn 算成缺口。"""
    result = GateResult(target="review")
    result.add(Finding(file="x", line=0, rule="upstream_forced", severity="warn", message="m"))
    summary = st.summarize(result, "review")
    assert (summary["gap"], summary["gap_ids"], summary["eligible"]) == (0, [], True)


# ——————————————————— 闭包传播 ———————————————————

def test_d7_4_gap_finding_without_a_gap_object_propagates_downstream(
    project, tmp_path, monkeypatch
):
    """问题 4 的原样复现：上游只返 gap finding，下游 review 退 0、eligible=true。"""
    table = two_stage_table(PROBE_GATE)
    use_probe(monkeypatch, write_probe(tmp_path, GAP_FINDING_ONLY))

    up = st.run("S0", "review", root=project, table=table)
    assert up.exit_code == 1, up.result.to_json()
    assert up.result.publication_eligible is False
    assert summary_of(project, "S0")["gap"] > 0, summary_of(project, "S0")

    down = st.run("S1", "review", root=project, table=table)
    assert down.exit_code == 1, down.result.to_json()
    assert "upstream_gap:S0" in gap_ids_of(down), down.result.to_json()
    assert down.result.publication_eligible is False

    # 切片 2：submission 是独立槽，上游得先在 submission 槽跑过（带同样的 gap finding）
    up_sub = st.run("S0", "submission", root=project, table=table)
    assert up_sub.exit_code == 2 and summary_of(project, "S0", "submission")["gap"] > 0
    # 上游 submission 槽 FAIL（gap 在 submission 下阻断）→ 下游 submission 直接 upstream_not_passed
    sub = st.run("S1", "submission", root=project, table=table)
    assert sub.exit_code == 2, sub.result.to_json()
    assert "upstream_not_passed" in [f.rule for f in sub.result.findings]


def test_d7_4_a_clean_upstream_still_lets_the_downstream_through(
    project, tmp_path, monkeypatch
):
    """正向：上游一条缺口都没有 → 下游照旧 0，不许把干净的上游读成带缺口。"""
    table = two_stage_table(PROBE_GATE)
    clean = (
        "print(json.dumps({'target': target, 'execution_status': 'ok',"
        " 'publication_eligible': True, 'findings': [], 'gaps': []}))\n"
    )
    use_probe(monkeypatch, write_probe(tmp_path, clean))
    up = st.run("S0", "review", root=project, table=table)
    assert up.exit_code == 0, up.result.to_json()
    assert summary_of(project, "S0")["gap"] == 0

    down = st.run("S1", "review", root=project, table=table)
    assert (down.exit_code, gap_ids_of(down)) == (0, set()), down.result.to_json()
