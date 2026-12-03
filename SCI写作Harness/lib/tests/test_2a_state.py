"""2A · 分槽状态机（切片 2 §3A-A1、§6A-1/2/6/7、§7A-1/2/3、§7G-17）。

review / submission 是**两个独立状态**（设计稿 §1.1）。这里用自造的小阶段表 + 探针闸
（`gate_command` 换成临时 python 脚本）把状态机的每条规则单独钉住；真阶段表上的整链
在 `test_2a_a1_chain.py`。

| 规则 | 反例（切片 1 的行为） |
|---|---|
| `run(X, T)` 只写 `X[T]` | 单槽：submission 探针把 review 的 PASS 冲成 FAIL，得手工复位 |
| 硬上游必须同槽 PASS（`upstream_not_passed`），`upstream_target_mismatch` 废止 | review 的 PASS 放行 submission 下游，只记一条 gap |
| 指纹含规则输入：共享文件一变两槽都 STALE | 契约/schema 改了，PASS 照旧 |
| 指纹含直接上游同槽结论：上游 PASS→FAIL / 结论变化 → 下游同槽 STALE，另一槽不动 | 上游重跑变了结论，下游照旧 PASS |
| `--force` → `forced_upstream:<S>`（本阶段与下游），资格 false | 强制过的 PASS 与正常 PASS 无从区分 |
| PASS ≠ eligible（review 可带缺口而 PASS） | — |
"""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import pytest

from core import paths, store
from core import state as st
from core.state import Stage, StageTable

import scripts.harness_run as harness_run
from test_schemas import check

STAGES_SCHEMA = "stages.v2.schema.json"
#: 探针夹具会把 `st.gate_command` 换掉；这里留一份真的，验命令形状用。
REAL_GATE_COMMAND = st.gate_command


# ——————————————————————————— 夹具与探针 ———————————————————————————

@pytest.fixture
def project(tmp_project, d4_ledger, d4_claims):
    root = tmp_project("real_t1")
    d4_ledger(root)
    d4_claims(root, keep=("C1",))
    return root


PROBE_BODY = r'''
import json, sys
argv = sys.argv[1:]
target = argv[argv.index("--target") + 1]
spec = json.loads(open(SPEC_PATH, encoding="utf-8").read())
if spec.get("record"):
    with open(spec["record"], "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"argv": argv}) + "\n")
findings = spec.get("findings", [])
gaps = spec.get("gaps", [])
sev = {f["severity"] for f in findings}
code = 0
if "block" in sev:
    code = 2
elif "gap" in sev or gaps:
    code = 2 if target == "submission" else 1
elif "warn" in sev:
    code = 1
print(json.dumps({"target": target, "execution_status": "ok",
                  "publication_eligible": code == 0 and not gaps,
                  "findings": findings, "gaps": gaps}))
sys.exit(code)
'''


class Probes:
    """按闸名分派的探针：`probes.set("check_scoping.py", findings=[…])` 改变下一次的输出。"""

    def __init__(self, tmp_path: Path, monkeypatch) -> None:
        self.dir = tmp_path / "probes"
        self.dir.mkdir()
        self.record = self.dir / "calls.jsonl"
        monkeypatch.setattr(st, "gate_command", self._command)

    def _paths(self, gate) -> tuple[Path, Path]:
        name = st.gate_argv(gate)[0].replace(".py", "")
        return self.dir / f"{name}.py", self.dir / f"{name}.json"

    def set(self, gate: str, *, findings=(), gaps=()) -> None:
        script, spec = self._paths(gate)
        spec.write_text(json.dumps({"findings": list(findings), "gaps": list(gaps),
                                    "record": str(self.record)}), encoding="utf-8")
        script.write_text(f"SPEC_PATH = {str(spec)!r}\n" + PROBE_BODY, encoding="utf-8")

    def _command(self, gate, target):
        script, _ = self._paths(gate)
        if not script.exists():
            self.set(gate if isinstance(gate, str) else gate[0])
        return [sys.executable, str(script), *st.gate_argv(gate)[1:], "--target", target, "--json"]

    def calls(self) -> list[list[str]]:
        if not self.record.exists():
            return []
        return [json.loads(line)["argv"] for line in self.record.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def probes(tmp_path, monkeypatch):
    return Probes(tmp_path, monkeypatch)


def gap_finding(rule="pending_evidence"):
    return {"file": "x", "line": 0, "rule": rule, "severity": "gap", "message": "探针缺口", "extra": {}}


def block_finding(rule="probe_block"):
    return {"file": "x", "line": 0, "rule": rule, "severity": "block", "message": "探针阻断", "extra": {}}


def table_of(*stages: Stage) -> StageTable:
    return StageTable(version=2, rebuildable_indexes=(), stages=stages)


def stage(sid, depends=(), gates=("check_scoping.py",), **kw) -> Stage:
    return Stage(id=sid, name=sid, enabled=True, depends=tuple(depends), soft_depends=(),
                 products=kw.pop("products", ()), gates=tuple(gates), **kw)


CHAIN = table_of(stage("S0"), stage("S1", ["S0"]), stage("S2", ["S1"]))


def slot(root, sid, target="review") -> dict:
    return json.loads((root / "台账" / "stages.json").read_text(encoding="utf-8"))[sid][target]


def cur_status(root, table, sid, target="review") -> str:
    return st.status(root=root, table=table)[sid][target]["status"]


# ——————————————————————————— v1 硬报错 ———————————————————————————

def test_v1_state_file_is_a_hard_error(project, capsys):
    """读到 v1 单槽文件 → `StateVersionError`，提示 migrate_stages.py；runner 退 2。"""
    (project / "台账").mkdir(exist_ok=True)
    (project / "台账" / "stages.json").write_text(json.dumps({
        "S0": {"status": "PASS", "fingerprint": "0" * 64, "target": "review",
               "updated_at": "2026-09-22T00:00:00", "forced": None}
    }), encoding="utf-8")
    with pytest.raises(st.StateVersionError, match="migrate_stages.py"):
        st.read_state(project)
    assert harness_run.main(["status"]) == 2
    assert "migrate_stages.py" in capsys.readouterr().err


# ——————————————————————————— 只写本槽 / 同槽上游 ———————————————————————————

def test_run_writes_only_its_own_slot(project, probes):
    out = st.run("S0", "review", root=project, table=CHAIN)
    assert (out.exit_code, out.status) == (0, "PASS")
    assert slot(project, "S0")["status"] == "PASS"
    assert slot(project, "S0", "submission") == st.blank_slot()
    assert slot(project, "S0")["summary"]["target"] == "review"


def test_hard_upstream_must_pass_in_the_same_slot(project, probes):
    """review 的 PASS 不算 submission 的 PASS：`upstream_not_passed`，不再有 upstream_target_mismatch。"""
    st.run("S0", "review", root=project, table=CHAIN)
    out = st.run("S1", "submission", root=project, table=CHAIN)
    rules = [f.rule for f in out.result.findings]
    assert out.exit_code == 2 and "upstream_not_passed" in rules
    assert not any("target_mismatch" in r for r in rules + [g.gap_id for g in out.result.gaps])
    hit = next(f for f in out.result.findings if f.rule == "upstream_not_passed")
    assert hit.extra["target"] == "submission" and hit.extra["upstream"] == "S0"


def test_submission_probe_does_not_reset_the_review_slot(project, probes):
    """A1 的核心：review 全链 PASS 后跑 submission 探针，review 槽原封不动——不再需要复位。"""
    for sid in ("S0", "S1", "S2"):
        assert st.run(sid, "review", root=project, table=CHAIN).status == "PASS"
    before = slot(project, "S2")
    out = st.run("S2", "submission", root=project, table=CHAIN)
    assert out.exit_code == 2 and "upstream_not_passed" in [f.rule for f in out.result.findings]
    assert slot(project, "S2") == before
    assert cur_status(project, CHAIN, "S2") == "PASS"
    assert slot(project, "S2", "submission")["status"] == "FAIL"


def test_gaps_are_written_per_slot(project, probes):
    probes.set("check_scoping.py", findings=[gap_finding()],
               gaps=[{"gap_id": "pending:k", "blocked_claims": ["C1"], "closing_condition": "c",
                      "owner": "研究团队（证据核验）", "status": "open"}])
    st.run("S0", "review", root=project, table=CHAIN)
    st.run("S0", "submission", root=project, table=CHAIN)
    for target in ("review", "submission"):
        doc = json.loads((project / "台账" / f"gaps.{target}.json").read_text(encoding="utf-8"))
        check("gaps.schema.json", doc)
        assert doc["target"] == target
        assert [g["gap_id"] for g in doc["gaps"]] == ["pending:k"]
    assert not (project / "台账" / "gaps.json").exists()


def test_broken_gaps_file_is_rewritten_not_fatal(project, probes):
    """坏了的 `gaps.<T>.json` 不是放行真源：重写，不中断 run。"""
    (project / "台账").mkdir(exist_ok=True)
    (project / "台账" / "gaps.review.json").write_text("{坏", encoding="utf-8")
    out = st.run("S0", "review", root=project, table=CHAIN)
    assert out.status == "PASS"
    check("gaps.schema.json", json.loads((project / "台账" / "gaps.review.json").read_text(encoding="utf-8")))


# ——————————————————————————— 指纹：规则输入与上游结论 ———————————————————————————

def test_rule_input_change_stales_both_slots(project, probes, tmp_path):
    """共享文件（规则输入）一变：两槽都 STALE，原因 `rule_inputs_changed`，下游同样失效。"""
    contract = tmp_path / "契约.md"
    contract.write_text("v1\n", encoding="utf-8")
    table = table_of(stage("S0", rule_inputs=(str(contract),)), stage("S1", ["S0"]))
    for target in ("review", "submission"):
        for sid in ("S0", "S1"):
            assert st.run(sid, target, root=project, table=table).status == "PASS"
    assert slot(project, "S0")["rule_inputs_sha256"] == st.rule_inputs_digest("S0", root=project, table=table)

    contract.write_text("v2\n", encoding="utf-8")
    cur = st.status(root=project, table=table)
    for target in ("review", "submission"):
        assert cur["S0"][target]["status"] == "STALE"
        assert cur["S0"][target]["stale_reason"] == "rule_inputs_changed"
        assert cur["S1"][target]["status"] == "STALE"


def test_profile_token_resolves_to_the_journal_profile(project):
    """`{profile}` = config/paper.json 指向的期刊画像；改画像 → 规则输入摘要变。"""
    table = table_of(stage("S0", rule_inputs=("{profile}",)))
    pairs = dict(st.rule_input_pairs("S0", root=project, table=table))
    assert list(pairs) == ["{profile}=assets/journals/TII/regular_paper/initial.json"]
    assert len(next(iter(pairs.values()))) == 64
    (project / "config" / "paper.json").write_text("{}", encoding="utf-8")
    assert st.rule_input_pairs("S0", root=project, table=table) == [("{profile}", st.UNRESOLVED)]


def test_slot_local_result_change_propagates_only_in_that_slot(project, probes):
    """上游 review 槽重跑换了结论（多了缺口）→ 下游 review 槽 STALE；submission 槽不动。"""
    for target in ("review", "submission"):
        for sid in ("S0", "S1"):
            st.run(sid, target, root=project, table=CHAIN)
    probes.set("check_scoping.py", findings=[gap_finding()])
    assert st.run("S0", "review", root=project, table=CHAIN).status == "PASS"   # review 带缺口照样 PASS
    cur = st.status(root=project, table=CHAIN)
    assert cur["S1"]["review"]["status"] == "STALE"
    assert cur["S1"]["submission"]["status"] == "PASS"
    assert cur["S0"]["submission"]["status"] == "PASS"


def test_upstream_pass_to_fail_stales_the_downstream(project, probes):
    for sid in ("S0", "S1", "S2"):
        st.run(sid, "review", root=project, table=CHAIN)
    probes.set("check_scoping.py", findings=[block_finding()])
    assert st.run("S0", "review", root=project, table=CHAIN).status == "FAIL"
    cur = st.status(root=project, table=CHAIN)
    assert cur["S1"]["review"]["status"] == "STALE"
    assert cur["S2"]["review"]["status"] == "STALE"


def test_review_records_are_stage_products(project, probes):
    """§7A-2：`台账/reviews/preflight_*.json` 是 S2_5 的产物——删/改记录 → 该阶段 STALE；空 glob 不算缺失。"""
    table = st.load_stage_table()
    assert "台账/reviews/preflight_*.json" in table.stage("S2_5").products
    assert "台账/reviews/figure_*.json" in table.stage("S4").products
    assert "台账/reviews/section_*.json" in table.stage("S5").products
    t = table_of(stage("S0", products=("台账/reviews/preflight_*.json",)))
    out = st.run("S0", "review", root=project, table=t)
    assert out.status == "PASS" and out.missing == []          # 空 glob 不是 product_missing
    rec = project / "台账" / "reviews" / "preflight_J1.json"
    rec.parent.mkdir(parents=True, exist_ok=True)
    rec.write_text("{}", encoding="utf-8")
    assert cur_status(project, t, "S0") == "STALE"


# ——————————————————————————— --force 与资格 ———————————————————————————

def test_forced_run_is_diagnostic_only(project, probes):
    """`--force` → `forced≠null`、本阶段 gap `forced_upstream:<自己>`；下游记 `forced_upstream:<它>`。"""
    out = st.run("S1", "review", root=project, table=CHAIN, force=True, reason="诊断")
    assert out.status == "PASS" and out.exit_code == 1
    assert "forced_upstream:S1" in [g.gap_id for g in out.result.gaps]
    assert out.result.publication_eligible is False
    assert slot(project, "S1")["forced"]["reason"] == "诊断"
    assert slot(project, "S1")["summary"]["eligible"] is False

    sub = st.run("S1", "submission", root=project, table=CHAIN, force=True, reason="诊断")
    assert sub.exit_code == 2                                     # 强制过的结论在 submission 下阻断

    down = st.run("S2", "review", root=project, table=CHAIN)
    assert "forced_upstream:S1" in [g.gap_id for g in down.result.gaps]
    assert st.publication_eligible("S2", "review", root=project, table=CHAIN) is False


def test_pass_is_not_eligible(project, probes):
    """§7A-1：review 下带缺口也能 PASS，但 `publication_eligible` 为 false；闭包里一处不合格，下游全不合格。"""
    probes.set("check_scoping.py", findings=[gap_finding()])
    assert st.run("S0", "review", root=project, table=CHAIN).status == "PASS"
    assert slot(project, "S0")["summary"]["eligible"] is False
    probes.set("check_scoping.py")
    st.run("S1", "review", root=project, table=CHAIN)                 # 自己干净，但上游有缺口
    assert slot(project, "S1")["summary"]["eligible"] is False     # upstream_gap:S0 进了本次结果
    elig = st.eligibility(root=project, table=CHAIN)["review"]
    assert elig == {"S0": False, "S1": False, "S2": False}


def test_eligible_requires_the_whole_closure_fresh(project, probes):
    t = table_of(stage("S0", products=("config/claims.json",)), stage("S1", ["S0"]))
    for sid in ("S0", "S1"):
        st.run(sid, "submission", root=project, table=t)
    assert st.publication_eligible("S1", "submission", root=project, table=t) is True
    assert st.publication_eligible("S1", "review", root=project, table=t) is False  # 另一槽没跑
    (project / "config" / "claims.json").write_text("{}", encoding="utf-8")       # 上游产物变了
    assert st.publication_eligible("S1", "submission", root=project, table=t) is False


# ——————————————————————————— argv 闸条目 / 后置构建器 / 顺序 ———————————————————————————

def test_argv_gate_entries_pass_their_arguments(project, probes, tmp_path):
    """阶段表 gates 支持 argv 数组；runner 把参数排在脚本名后、再追加 --target/--json。"""
    tbl_file = tmp_path / "表.json"
    tbl_file.write_text(json.dumps({"version": 2, "stages": [
        {"id": "S0", "name": "立项", "depends": [], "products": [],
         "gates": ["check_scoping.py", ["check_ledger.py", "--phase", "section", "--check"]]}
    ]}), encoding="utf-8")
    table = st.load_stage_table(tbl_file)
    assert table.stage("S0").gates == ("check_scoping.py", ("check_ledger.py", "--phase", "section", "--check"))
    assert REAL_GATE_COMMAND(("review_judgment.py", "--phase", "section", "--check"), "review")[-7:] == [
        "lib/scripts/review_judgment.py", "--phase", "section", "--check", "--target", "review", "--json"]
    out = st.run("S0", "review", root=project, table=table)
    assert set(out.gate_codes) == {"check_scoping.py", "check_ledger.py --phase section --check"}
    assert ["--phase", "section", "--check", "--target", "review", "--json"] in probes.calls()


def test_missing_argv_gate_is_gate_missing(project):
    table = table_of(stage("S0", gates=(("review_figures_不存在.py", "--check"),)))
    out = st.run("S0", "review", root=project, table=table)
    assert [f.rule for f in out.result.findings] == ["gate_missing"]
    assert out.result.findings[0].extra["gate"] == "review_figures_不存在.py --check"


def test_bad_gate_entry_in_table_is_rejected(tmp_path):
    f = tmp_path / "表.json"
    f.write_text(json.dumps({"version": 2, "stages": [{"id": "S0", "gates": [[]]}]}), encoding="utf-8")
    with pytest.raises(st.StageStateError):
        st.load_stage_table(f)


def test_post_pass_builders_come_from_the_table_and_run_after_gaps_are_persisted(project, probes, monkeypatch):
    """§6A-6：先持久化本次 gaps.<T>.json，再跑阶段表里的后置构建器。"""
    probes.set("check_scoping.py", findings=[gap_finding()],
               gaps=[{"gap_id": "pending:k", "blocked_claims": [], "closing_condition": "c",
                      "owner": "o", "status": "open"}])
    seen: list[tuple[str, list[str]]] = []

    def fake_builder(script, root, **kw):
        doc = json.loads((root / "台账" / "gaps.review.json").read_text(encoding="utf-8"))
        seen.append((script, [g["gap_id"] for g in doc["gaps"] if g["extra"]["stage"] == "S0"]))
        return 0

    monkeypatch.setattr(st, "_run_builder", fake_builder)
    table = table_of(stage("S0", post_pass_builders=("build_a.py", "build_b.py")))
    out = st.run("S0", "review", root=project, table=table)
    assert out.builders == {"build_a.py": 0, "build_b.py": 0}
    assert seen == [("build_a.py", ["pending:k"]), ("build_b.py", ["pending:k"])]


def test_missing_builder_script_fails_the_stage(project, probes):
    """阶段表列了后置构建器、脚本还没交付（如 S6 的 build_review_pdf.py）→ 127 → builder_failed。"""
    table = table_of(stage("S0", post_pass_builders=("build_不存在.py",)))
    out = st.run("S0", "review", root=project, table=table)
    assert out.builders == {"build_不存在.py": 127}
    assert out.status == "FAIL" and "builder_failed" in [f.rule for f in out.result.findings]


def test_review_records_are_refreshed_inside_the_lock_before_gates(project, probes, monkeypatch):
    """§7G-17：跑闸前、在 台账/.lock 内调 `review_core.verdict.refresh_records(root, target)`。"""
    from review_core import verdict

    held_before_gates: list[bool] = []

    def fake_refresh(root, target):
        key = str(store.lock_file(root).resolve())
        held = store._HELD.get(key)
        held_before_gates.append(bool(held and held.depth > 0) and not probes.calls())
        return ["preflight_J1_abc"]

    monkeypatch.setattr(verdict, "refresh_records", fake_refresh)
    out = st.run("S0", "review", root=project, table=CHAIN)
    assert held_before_gates == [True]
    assert out.refreshed_records == ["preflight_J1_abc"]


def test_gap_report_is_written_from_s2_5_on(project, probes):
    table = table_of(stage("S0"), stage("S2_5", ["S0"]), stage("S3", ["S2_5"]))
    report = project / "输出" / "证据缺口清单.review.md"
    st.run("S0", "review", root=project, table=table)
    assert not report.exists()                                  # S2.5 之前不写
    out = st.run("S2_5", "review", root=project, table=table)
    assert out.gap_report == report and report.is_file()
    blocked = st.run("S3", "submission", root=project, table=table)   # 被上游挡住的 run 也写
    assert blocked.gap_report == project / "输出" / "证据缺口清单.submission.md"


# ——————————————————————————— schema / 并发 ———————————————————————————

def test_stages_json_matches_v2_schema_in_every_shape(project, probes):
    """PASS / FAIL / --force 之后都过 `stages.v2.schema.json`（含 PASS ⇒ summary.target == 槽名）。"""
    st.run("S0", "review", root=project, table=CHAIN)
    st.run("S1", "submission", root=project, table=CHAIN)                       # FAIL
    st.run("S2", "submission", root=project, table=CHAIN, force=True, reason="诊断")
    doc = json.loads((project / "台账" / "stages.json").read_text(encoding="utf-8"))
    check(STAGES_SCHEMA, doc)
    bad = json.loads(json.dumps(doc))
    bad["S0"]["review"]["summary"]["target"] = "submission"
    with pytest.raises(AssertionError):
        check(STAGES_SCHEMA, bad)


def test_concurrent_persists_do_not_lose_updates(project, probes):
    """两个阶段并发落盘：锁内读改写，谁也不把对方那格抹回旧值（§6A-7）。"""
    table = table_of(*[stage(f"S{i}") for i in range(8)])
    probes.set("check_scoping.py")          # 先把探针写好，别让线程们并发生成同一个文件
    errors: list[BaseException] = []

    def worker(sid):
        try:
            st.run(sid, "review", root=project, table=table)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(f"S{i}",)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    doc = json.loads((project / "台账" / "stages.json").read_text(encoding="utf-8"))
    assert all(doc[f"S{i}"]["review"]["status"] == "PASS" for i in range(8))


# ——————————————————————————— harness_run 两列 ———————————————————————————

def test_status_shows_two_columns_and_eligibility(project, capsys):
    assert harness_run.main(["run", "S0", "--target", "review"]) == 1
    capsys.readouterr()
    assert harness_run.main(["status"]) == 0
    out = capsys.readouterr().out
    header = out.splitlines()[1]
    assert "review" in header and "submission" in header
    s0 = next(line for line in out.splitlines() if line.startswith("S0"))
    assert "PASS" in s0 and "PENDING" in s0
    assert "publication_eligible[review]" in out and "publication_eligible[submission]" in out

    assert harness_run.main(["status", "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["version"] == 2 and doc["S0"]["review"]["status"] == "PASS"
    # profile_uncalibrated 只是 warn：S0 自身无 error/block/gap → eligible；另一槽没跑 → false
    assert doc["S0"]["review"]["summary"]["eligible"] is True
    assert doc["publication_eligible"]["review"]["S0"] is True
    assert doc["publication_eligible"]["submission"]["S0"] is False
    assert doc["publication_eligible"]["review"]["S1"] is False


def test_dag_fixture_is_a_valid_v2_state(fixtures_dir):
    doc = json.loads((fixtures_dir / "dag" / "台账" / "stages.json").read_text(encoding="utf-8"))
    check(STAGES_SCHEMA, doc)
    assert doc["version"] == 2
    assert all(doc[sid][s]["status"] == "PASS" for sid in st.load_stage_table().ids for s in st.SLOTS)
