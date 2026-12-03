"""D6 修复轮 · runner（Codex 实施审查第 1 轮问题 1 / 11 / 12）。

问题 1：资格只按**当前阶段**的闸结果算。synthetic 正常构建、review 跑到 S3 之后，
S5 以 submission 跑出 **1、PASS、eligible=true** —— S2.5 的三个未实施缺口一条都没进来。
裁决：`stages.json` 每阶段持久化 `summary`；跑 X（目标 T）时闭包内任一上游
`summary.gap>0` → 本阶段 gap `upstream_gap:<S>`；T=submission 而上游以 review 跑的
→ gap `upstream_target_mismatch:<S>`。

问题 11：子进程输出 `{}` 被 `payload.get(..., 默认值)` 补成一个合法的空结果 → PASS；
子进程自杀（rc=-15）被 `max(0, code)` 吞掉 → PASS。

问题 12：后置构建器报 warn 之后没有重算退出码，runner 返 0 而 `protocol.exit_code(result)` 是 1。

切片 2（§3A-A1）改写了问题 1 的一半：review / submission 成了两个独立槽，
`upstream_target_mismatch` **废止**——submission 下跑 X 要求硬上游在 **submission 槽** PASS，
review 槽的 PASS 根本不作数（`upstream_not_passed`）；`upstream_gap` 只汇总同槽上游。
本文件相应改用 v2 分槽状态做种子。

探针闸是临时 python 脚本（`gate_command` 被换掉），真实闸文件一个字节都不动。
"""
from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

import pytest

from core import state as st
from core.state import Stage, StageTable

import scripts.harness_run as harness_run
from d3_helpers import prepared
from test_schemas import check

STAGES_SCHEMA = "stages.v2.schema.json"


@pytest.fixture
def project(tmp_project, d4_ledger, d4_claims):
    root = tmp_project("real_t1")
    d4_ledger(root)
    d4_claims(root, keep=("C1",))
    return root


def two_stage_table(gates: tuple[str, ...] = ()) -> StageTable:
    """自造的两阶段表：S1 硬依赖 S0，两边都没有产物，闸由各测试点名。

    用自造表是为了把「闭包资格汇总」这条逻辑与真阶段表的进度解耦——
    真表里哪个阶段带缺口会随切片变，而「上游缺口必须进下游汇总」得一直有人看着。
    """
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


def seed_upstream(root: Path, table: StageTable, *, target="review", gap=0, gap_ids=()) -> None:
    """把 S0 的 `target` 槽写成「带 gap 条缺口的 PASS」（v2 分槽：只写这一槽）。"""
    state = st.read_state(root, table)
    slot = st.blank_slot("PASS")
    slot.update({
        "updated_at": "2026-09-22T00:00:00",
        "summary": {
            "target": target, "block": 0, "gap": gap, "warn": 0,
            "eligible": gap == 0, "gap_ids": list(gap_ids), "warn_rules": [],
        },
    })
    slot["fingerprint"] = st.fingerprint("S0", target, root=root, table=table, state=state)
    state["S0"][target] = slot
    st.write_state(state, root=root)


def gap_ids_of(outcome) -> set[str]:
    return {g.gap_id for g in outcome.result.gaps}


# ——————————————————— 问题 1：资格按依赖闭包汇总 ———————————————————

def test_d6_1_upstream_gap_enters_the_downstream_result(project):
    """上游带缺口 → 下游记 `upstream_gap:<S>`：review 1 / submission 2（v2：两槽各自带缺口）。"""
    table = two_stage_table()
    for target in ("review", "submission"):
        seed_upstream(project, table, target=target, gap=3, gap_ids=["not_implemented:journal_scope"])

    r = st.run("S1", "review", root=project, table=table)
    assert r.exit_code == 1, r.result.to_json()
    assert "upstream_gap:S0" in gap_ids_of(r)
    assert r.result.publication_eligible is False

    s = st.run("S1", "submission", root=project, table=table)
    assert s.exit_code == 2, s.result.to_json()
    assert "upstream_gap:S0" in gap_ids_of(s)


def test_d6_1_review_upstream_cannot_carry_a_submission_run(project):
    """上游只以 review 跑过 → submission 下 S0 的 submission 槽不是 PASS → `upstream_not_passed`，必须重跑上游。

    切片 2：`upstream_target_mismatch` 废止——它是单槽时代的补丁，现在 review 的 PASS
    根本不在 submission 槽里，下游直接读到「上游没过」。
    """
    table = two_stage_table()
    seed_upstream(project, table, target="review", gap=0)

    ok = st.run("S1", "review", root=project, table=table)
    assert ok.exit_code == 0, ok.result.to_json()

    bad = st.run("S1", "submission", root=project, table=table)
    assert bad.exit_code == 2, bad.result.to_json()
    rules = [f.rule for f in bad.result.findings]
    assert "upstream_not_passed" in rules
    assert not any("upstream_target_mismatch" in r for r in rules + list(gap_ids_of(bad)))
    # 只写了 S1 的 submission 槽：review 槽那次 PASS 原封不动
    doc = json.loads((project / "台账" / "stages.json").read_text(encoding="utf-8"))
    assert doc["S1"]["review"]["status"] == "PASS" and doc["S1"]["submission"]["status"] == "FAIL"


def test_d6_1_submission_upstream_without_gaps_is_clean(project):
    """正向：上游以 submission 跑过且没有缺口 → 下游 submission 0，不许误报。"""
    table = two_stage_table()
    seed_upstream(project, table, target="submission", gap=0)
    outcome = st.run("S1", "submission", root=project, table=table)
    assert (outcome.exit_code, gap_ids_of(outcome)) == (0, set()), outcome.result.to_json()


def test_d6_1_summary_is_persisted_and_schema_valid(project):
    """`summary` 落盘，且 `台账/stages.json` 照样过 `stages.schema.json`。"""
    table = two_stage_table()
    seed_upstream(project, table, gap=2, gap_ids=["pending:x", "not_implemented:y"])
    st.run("S1", "review", root=project, table=table)

    doc = json.loads((project / "台账" / "stages.json").read_text(encoding="utf-8"))
    summary = doc["S1"]["review"]["summary"]
    assert summary["target"] == "review"
    # D7 裁决 4 改了口径：`gap = count("gap") + len(gaps)`、`gap_ids` 合并
    # `Gap.gap_id` 与 gap 级 finding 的 rule。`upstream_gap` 一条缺口出两样凭据
    # （一个 Gap + 一条 finding），所以这里是 2 —— 原先断言的 1 是 D6 的「只数 gaps[]」，
    # 正是让没有 Gap 对象的 gap finding 在闭包里消失的那一口径。
    assert summary["gap"] == len(summary["gap_ids"]) == 2
    assert summary["gap_ids"] == ["upstream_gap:S0", "upstream_gap"]
    assert summary["eligible"] is False
    check(STAGES_SCHEMA, {sid: e for sid, e in doc.items() if sid in ("version", "S0", "S1")})


def test_d6_1_submission_s5_is_not_whitewashed_by_a_review_s2_5(tmp_project, capsys, b2_review_inputs):
    """问题 1 的原样复现（真阶段表、真闸）：S2.5 以 review 跑出三条未实施缺口之后，
    S5 以 submission 跑 —— D6 前是 1、PASS、eligible=true。

    v2：不带 --force → submission 槽上游没过 → `upstream_not_passed` 2；带 --force（S5 只留
    已交付的 check_numbers，2B/2E 的闸未交付）→ `forced_upstream:S5` 缺口 → submission 2。
    """
    root = prepared(tmp_project, "synthetic")
    b2_review_inputs(root)
    assert harness_run.main([
        "run", "S2_5", "--target", "review",
        "--force", "--reason", "D6 反例：只验闭包汇总，不跑 S0/S1",
    ]) == 1
    capsys.readouterr()

    rc = harness_run.main(["run", "S5", "--target", "submission"])
    out = capsys.readouterr().out
    assert rc == 2, out
    assert "upstream_not_passed" in out, out

    full = st.load_stage_table()
    table = dataclasses.replace(full, stages=tuple(
        dataclasses.replace(s, gates=("check_numbers.py",)) if s.id == "S5" else s for s in full.stages
    ))
    forced = st.run("S5", "submission", root=root, table=table,
                    force=True, reason="D6 反例：只验闭包汇总，不跑 S3")
    assert forced.exit_code == 2, forced.result.to_json()
    assert "forced_upstream:S5" in gap_ids_of(forced)
    assert forced.result.publication_eligible is False
    state = json.loads((root / "台账" / "stages.json").read_text(encoding="utf-8"))
    assert state["S5"]["submission"]["status"] == "FAIL"
    assert state["S5"]["review"]["status"] == "PENDING"


# ——————————————————— 问题 11：子进程输出与退出码 ———————————————————

def write_probe(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "probe_gate.py"
    p.write_text(
        "import json, os, signal, sys\n"
        "target = sys.argv[sys.argv.index('--target') + 1]\n" + body,
        encoding="utf-8",
    )
    return p


def use_probe(monkeypatch, probe: Path) -> None:
    monkeypatch.setattr(
        st, "gate_command",
        lambda gate, target: [sys.executable, str(probe), "--target", target, "--json"],
    )


PROBE_TABLE = StageTable(
    version=1, rebuildable_indexes=(),
    stages=(Stage(id="S0", name="立项", enabled=True, depends=(), soft_depends=(),
                  products=(), gates=("check_scoping.py",)),),
)

OK_RESULT = (
    "print(json.dumps({'target': target, 'execution_status': 'ok',"
    " 'publication_eligible': True, 'findings': [], 'gaps': []}))\n"
)


def test_d6_11_empty_json_output_is_not_a_pass(project, tmp_path, monkeypatch):
    """问题 11 上半：闸打印 `{}` 正常退出 → 缺字段被补成成功 → PASS、eligible=true。"""
    use_probe(monkeypatch, write_probe(tmp_path, "print('{}')\n"))
    outcome = st.run("S0", "review", root=project, table=PROBE_TABLE)
    assert outcome.exit_code == 2, outcome.result.to_json()
    assert "gate_output_invalid" in [f.rule for f in outcome.result.findings]
    assert outcome.status == "FAIL"


def test_d6_11_wrong_target_in_the_output_is_rejected(project, tmp_path, monkeypatch):
    """闸按 review 被调用却报 submission 的结果 —— 目标不一致就不是本次的结论。"""
    probe = write_probe(tmp_path, OK_RESULT.replace("'target': target", "'target': 'submission'"))
    use_probe(monkeypatch, probe)
    outcome = st.run("S0", "review", root=project, table=PROBE_TABLE)
    assert outcome.exit_code == 2, outcome.result.to_json()
    assert "gate_output_invalid" in [f.rule for f in outcome.result.findings]


def test_d6_11_abnormal_exit_code_is_normalized_to_2(project, tmp_path, monkeypatch):
    """问题 11 下半：输出完整合法结果之后自发 SIGTERM（rc=-15）→ `max(0, code)` 把它吞了。"""
    probe = write_probe(
        tmp_path,
        OK_RESULT + "sys.stdout.flush()\nos.kill(os.getpid(), signal.SIGTERM)\n",
    )
    use_probe(monkeypatch, probe)
    outcome = st.run("S0", "review", root=project, table=PROBE_TABLE)
    assert outcome.exit_code == 2, outcome.result.to_json()
    assert outcome.status == "FAIL"
    assert "gate_output_invalid" in [f.rule for f in outcome.result.findings]


def test_d6_11_normal_gate_output_still_passes(project, tmp_path, monkeypatch):
    """正向：合法输出 + rc=0 → 照旧 PASS，不许把正常闸判成输出不合法。"""
    use_probe(monkeypatch, write_probe(tmp_path, OK_RESULT))
    outcome = st.run("S0", "review", root=project, table=PROBE_TABLE)
    assert (outcome.exit_code, outcome.status) == (0, "PASS"), outcome.result.to_json()


# ——————————————————— 问题 12：后置构建器之后必须重算 ———————————————————

def test_d6_12_builder_warning_is_recomputed_into_the_exit_code(project, tmp_path, monkeypatch):
    """问题 12：闸 0 + 后置构建器 1 → result 里有 `builder_warned`，
    `protocol.exit_code(result)` 是 1，runner 却返 0。"""
    from core.protocol import exit_code

    use_probe(monkeypatch, write_probe(tmp_path, OK_RESULT))
    monkeypatch.setattr(st, "run_post_pass_builders", lambda stage, root, target=None: {"fake_builder.py": 1})
    outcome = st.run("S0", "review", root=project, table=PROBE_TABLE)
    assert "builder_warned" in [f.rule for f in outcome.result.findings]
    assert outcome.exit_code == exit_code(outcome.result, "review") == 1
    assert outcome.status == "PASS"


def test_d6_12_builder_failure_still_fails_the_stage(project, tmp_path, monkeypatch):
    """反向对照：构建器退 2 → `builder_failed` block → 阶段 FAIL（D5 裁决 6-2 不许退化）。"""
    use_probe(monkeypatch, write_probe(tmp_path, OK_RESULT))
    monkeypatch.setattr(st, "run_post_pass_builders", lambda stage, root, target=None: {"fake_builder.py": 2})
    outcome = st.run("S0", "review", root=project, table=PROBE_TABLE)
    assert (outcome.exit_code, outcome.status) == (2, "FAIL"), outcome.result.to_json()
    assert "builder_failed" in [f.rule for f in outcome.result.findings]
