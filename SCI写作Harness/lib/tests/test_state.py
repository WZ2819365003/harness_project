"""状态传播（用例 9 / 18-2 / 25-1）：改产物 → 所属阶段及其**下游闭包** STALE，祖先不动。

夹具 `fixtures/dag/` 是 11 阶段（W10-B 起含 S1_5）、**两槽**（review / submission）全 PASS 的完整 DAG，**不跑闸**——
这里测的是 `lib/core/state.py` 的指纹与传播算法本身。变异一律在 tmp 副本上做（`tmp_project`）。

切片 2 改动（§3A-A1 / §6A-2）：状态文件 v2 分槽；指纹 = 闭包产物 + 规则输入 + 直接上游同槽结论。
本文件的 `table` 夹具把阶段表的 `rule_inputs` 清空——dag 夹具只验产物与 DAG 传播，
不该随 `assets/schemas/*` 的任何改动变红（规则输入的传播在 `test_2a_state.py` 里用 tmp 文件单测）。

传播方向是这组测试的全部意义：改 `sections/*.tex` 让 S0 失效，或者改 `claims.json`
而 S5 照旧 PASS，都是致命的——前者逼人把整条链重跑一遍（然后没人再信 STALE），
后者让正文接着引用已经改掉的主张。
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from core import state as st
from core.state import fingerprint, fingerprint_inputs, load_stage_table, status

ALL = ("S0", "S1", "S1_5", "S2", "S2_5", "S3", "S4", "S5", "S6", "S7", "S8")   # W10-B：S1_5 文献检索与知识库
SLOTS = ("review", "submission")


def dag_table():
    """真阶段表去掉 `rule_inputs`：dag 夹具的指纹只由产物与上游结论决定。"""
    full = load_stage_table()
    return dataclasses.replace(
        full, stages=tuple(dataclasses.replace(s, rule_inputs=()) for s in full.stages)
    )


@pytest.fixture
def table():
    return dag_table()


@pytest.fixture
def dag(tmp_project):
    return tmp_project("dag")


def statuses(root: Path, table, slot: str = "review") -> dict[str, str]:
    return {sid: e[slot]["status"] for sid, e in status(root=root, table=table).items()}


def touch(root: Path, rel: str, text: str = "\n% 被测试改动了一个字\n") -> None:
    p = root / rel
    p.write_text(p.read_text(encoding="utf-8") + text, encoding="utf-8")


# ——————————————————————————— 阶段表本身 ———————————————————————————

def test_stage_table_matches_contract():
    """阶段表是单一真源；这条测试钉住读到的形，改契约必须先改它（切片 2 §6A-4 的 v2 形）。"""
    table = load_stage_table()
    assert table.version == 2
    assert table.ids == ALL
    assert table.rebuildable_indexes == ("build/claim_locations.json", "bib/kb_index.json")   # W10-B
    assert all(table.stage(s).enabled for s in ("S2", "S4", "S6"))
    assert not table.stage("S7").enabled and not table.stage("S8").enabled
    assert table.stage("S2_5").soft_depends == ()
    assert table.stage("S2_5").hard_depends == ("S1", "S2")
    assert table.stage("S5").hard_depends == ("S3", "S4")
    assert all("assets/contracts/阶段表.json" in table.stage(s).rule_inputs for s in ALL)


def test_ancestors_and_descendants_are_transitive(table):
    assert table.ancestors("S5") == ["S0", "S1", "S1_5", "S2", "S2_5", "S3", "S4"]
    assert table.ancestors("S0") == []
    assert table.descendants("S1") == ["S1_5", "S2", "S2_5", "S3", "S4", "S5", "S6", "S7", "S8"]
    assert table.descendants("S8") == []


# ——————————————————————————— 指纹 ———————————————————————————

def test_fingerprint_covers_closure_not_just_own_products(dag, table):
    """S5 的指纹必须含祖先的产物；只哈希自己的产物，上游一改本阶段就察觉不到。"""
    rels = {rel for rel, _ in fingerprint_inputs("S5", root=dag, table=table)}
    assert "paper/sections/experiments.tex" in rels          # 本阶段
    assert "config/claims.json" in rels                      # S0
    assert "evidence/ledger.json" in rels                    # S1
    assert "build/paper.pdf" not in rels                     # S6 是下游，不进


def test_fingerprint_is_deterministic(dag, table):
    for slot in SLOTS:
        assert fingerprint("S3", slot, root=dag, table=table) == fingerprint("S3", slot, root=dag, table=table)


def test_fingerprint_records_missing_file(dag, table):
    (dag / "config" / "method_facts.json").unlink()
    pairs = dict(fingerprint_inputs("S1", root=dag, table=table))
    assert pairs["config/method_facts.json"] == st.MISSING


def test_glob_product_flattens_directories(dag, table):
    """`revision/*` 命中的是目录 `R1/`；不摊平就会当成「没有产物」记 MISSING。"""
    pairs = dict(fingerprint_inputs("S8", root=dag, table=table))
    assert "revision/R1/response.tex" in pairs
    assert pairs["revision/R1/response.tex"] != st.MISSING


def test_rebuildable_index_is_excluded_from_fingerprint(dag, table):
    before = fingerprint("S5", "review", root=dag, table=table)
    (dag / "build" / "claim_locations.json").write_text('{"locations": []}', encoding="utf-8")
    assert fingerprint("S5", "review", root=dag, table=table) == before


# ——————————————————————————— 夹具自洽 ———————————————————————————

def test_dag_fixture_fingerprints_are_current(fixtures_dir, table):
    """`fixtures/dag/台账/stages.json`（v2）两槽 22 个指纹必须是**实算值**（W10-B 起 11 个阶段）。

    夹具产物一改、指纹算法一改，这条就红——它是「全 PASS 基线」的真假开关。
    """
    root = fixtures_dir / "dag"
    recorded = json.loads((root / "台账" / "stages.json").read_text(encoding="utf-8"))
    assert recorded["version"] == 2
    state = st.read_state(root, table)
    for sid in ALL:
        for slot in SLOTS:
            assert recorded[sid][slot]["fingerprint"] == fingerprint(
                sid, slot, root=root, table=table, state=state
            ), (sid, slot)


def test_untouched_dag_is_all_pass(dag, table):
    """9-0 正向：不变异 → 11 个阶段两槽全 PASS，一个 STALE 都没有。"""
    for slot in SLOTS:
        assert set(statuses(dag, table, slot).values()) == {"PASS"}, slot


# ——————————————————————————— 传播（用例 9）———————————————————————————

@pytest.mark.parametrize(
    "changed, stale, intact",
    [
        # 9-1：改实验节 → S5 及下游；S0–S4 一动不动
        ("paper/sections/experiments.tex", ["S5", "S6", "S7", "S8"], ["S0", "S1", "S1_5", "S2", "S2_5", "S3", "S4"]),
        # 9-2：改台账 → S1 及下游全失效，只有 S0 幸免
        ("evidence/ledger.json", ["S1", "S1_5", "S2", "S2_5", "S3", "S4", "S5", "S6", "S7", "S8"], ["S0"]),
        # 9-3：改主张表 → S0 及全部下游
        ("config/claims.json", list(ALL), []),
        # 25-1：冻结后的断言表工作副本改一字 → S3 及下游；准入之前的阶段不受影响
        ("outline/assertions.json", ["S3", "S4", "S5", "S6", "S7", "S8"], ["S0", "S1", "S1_5", "S2", "S2_5"]),
        # 18-2：主张表冻结件改一字 → S2_5 及下游（与 check_research_readiness 的 block 双保险）
        ("config/claims.lock.json", ["S2_5", "S3", "S4", "S5", "S6", "S7", "S8"], ["S0", "S1", "S1_5", "S2"]),
    ],
)
def test_change_stales_stage_and_downstream_only(dag, table, changed, stale, intact):
    """产物是两槽共享的：改一个产物，**两槽**同样失效（§6A-2）。"""
    touch(dag, changed)
    for slot in SLOTS:
        got = statuses(dag, table, slot)
        assert [sid for sid in ALL if got[sid] == "STALE"] == stale, slot
        assert all(got[sid] == "PASS" for sid in intact), slot


def test_missing_product_stales_its_stage(dag, table):
    """9-5：删掉 `figures/out/placeholder.pdf` → glob 命中 0 个 → MISSING → S4 及下游。"""
    (dag / "figures" / "out" / "placeholder.pdf").unlink()
    for slot in SLOTS:
        got = statuses(dag, table, slot)
        assert [sid for sid in ALL if got[sid] == "STALE"] == ["S4", "S5", "S6", "S7", "S8"]
        assert all(got[sid] == "PASS" for sid in ("S0", "S1", "S1_5", "S2", "S2_5", "S3"))


def test_rebuilding_claim_locations_stales_nothing(dag, table):
    """9-4：可重建索引每跑一次 runner 都会重写；把它算进指纹 = 每跑一次全树失效。"""
    (dag / "build" / "claim_locations.json").write_text('{"locations": [{"claim": "C1"}]}', encoding="utf-8")
    for slot in SLOTS:
        assert set(statuses(dag, table, slot).values()) == {"PASS"}


def test_propagation_crosses_disabled_stages(dag, table):
    """9-6：S7/S8 是 `enabled:false`（切片 2 起 S2/S4/S6 已启用），照样要被标 STALE。

    「未实施」说的是没有闸可跑，不是「它的产物永远新鲜」。跳过它们，S6 的失效就传不到 S8。
    """
    touch(dag, "evidence/ledger.json")
    got = statuses(dag, table)
    for sid in ("S7", "S8"):
        assert not table.stage(sid).enabled
        assert got[sid] == "STALE", f"{sid}（enabled:false）没有被传播到"


def test_downstream_stale_even_if_its_own_products_unchanged(dag, table):
    """S6 的产物 `build/paper.pdf` 没动，但上游变了 → 它照样 STALE（指纹含闭包 + 下游标记双保险）。"""
    pdf_before = (dag / "build" / "paper.pdf").read_bytes()
    touch(dag, "paper/sections/experiments.tex")
    assert statuses(dag, table)["S6"] == "STALE"
    assert (dag / "build" / "paper.pdf").read_bytes() == pdf_before


def test_stale_reason_is_recorded(dag, table):
    touch(dag, "paper/sections/experiments.tex")
    cur = status(root=dag, table=table)
    # 下游阶段的指纹含上游闭包，所以它们各自也算出「指纹变了」——这是设计使然。
    for slot in SLOTS:
        assert cur["S5"][slot]["stale_reason"] == "fingerprint_changed"
        assert cur["S7"][slot]["stale_reason"] == "fingerprint_changed"


def test_downstream_marking_works_without_own_fingerprint_change(dag, table):
    """传播的第二条腿：上游 STALE 而本阶段指纹没变，本阶段也必须 STALE。

    这里不动任何产物，只把 S1 记录的指纹改坏（模拟「上游重跑过/记录被改」）：
    S2 的产物与闭包一个字节没动，指纹照样对得上，只能靠下游标记把它带走。
    """
    p = dag / "台账" / "stages.json"
    state = json.loads(p.read_text(encoding="utf-8"))
    state["S1"]["review"]["fingerprint"] = "0" * 64
    p.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

    cur = status(root=dag, table=table)
    r = {sid: e["review"] for sid, e in cur.items()}
    assert r["S1"]["status"] == "STALE" and r["S1"]["stale_reason"] == "fingerprint_changed"
    assert r["S2"]["status"] == "STALE" and r["S2"]["stale_reason"] == "upstream_stale:S1"
    assert r["S0"]["status"] == "PASS"
    # 只动了 review 槽的记录：submission 槽一个都不许跟着失效（纯槽内变化只按槽传播）
    assert {e["submission"]["status"] for e in cur.values()} == {"PASS"}


def test_status_does_not_write_state_file(dag, table):
    """`status()` 是纯函数：看一眼状态不该改盘上的状态文件。"""
    p = dag / "台账" / "stages.json"
    before = p.read_bytes()
    touch(dag, "config/claims.json")
    status(root=dag, table=table)
    assert p.read_bytes() == before


def test_non_pass_stages_are_left_alone(dag, table):
    """只有 PASS 才需要重算指纹：PENDING/FAIL 本来就不是「有效结论」，传播不该改写它们。"""
    state = json.loads((dag / "台账" / "stages.json").read_text(encoding="utf-8"))
    state["S3"]["review"]["status"] = "FAIL"
    state["S4"]["review"]["status"] = "PENDING"
    (dag / "台账" / "stages.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    touch(dag, "config/claims.json")
    got = statuses(dag, table)
    assert got["S3"] == "FAIL" and got["S4"] == "PENDING"
    assert got["S5"] == "STALE"


def test_bad_status_value_is_rejected(dag, table):
    state = json.loads((dag / "台账" / "stages.json").read_text(encoding="utf-8"))
    state["S0"]["review"]["status"] = "绿了"
    (dag / "台账" / "stages.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(st.StageStateError):
        st.read_state(dag, table)


def test_unknown_stage_raises(table):
    with pytest.raises(st.UnknownStageError):
        table.stage("S99")
