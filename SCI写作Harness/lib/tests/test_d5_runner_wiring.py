"""D5 · runner 接线：`product_missing`、PASS 后置构建器、`stages.json` 过 schema。

三件事（计划 §9「D5 任务清单」1）：

1. **`product_missing`**（D4 裁决 7）：闸全过之后，本阶段声明的**非 glob** 产物若不在盘上
   → `block product_missing` → 阶段 FAIL。glob 产物（`evidence/data/*`）不在此列。
2. **PASS 后置构建器**：S2.5 PASS → `build_claim_lock.py` 冻结主张表；S5 PASS →
   `build_claim_index.py` 写 `build/claim_locations.json`（设计稿 §3.1）。
   它们**排在产物检查之前**——S2.5 的 `config/claims.lock.json` 正是构建器产出的。
3. **`台账/stages.json` 过 `stages.v2.schema.json`**（切片 2：v2 分槽，旧 `stages.schema.json` 已删）：
   `harness_start` 之后、每次 `run` 之后（PASS / FAIL / `--force` 三种形态）都要过。

切片 2 改动：后置构建器从 `state.POST_PASS_BUILDERS` 移进阶段表 `post_pass_builders`；
S5 的闸集合多了 2B/2E 的 `review_judgment.py`/`check_citations.py`（未交付 → `gate_missing`），
所以验 S5 后置构建的两条改用「真阶段表、S5 只留已交付闸」的派生表直接调 `st.run`。

跑闸与后置构建都是真起 `uv` 子进程，所以这一组比别的慢；慢的是接线，不是判定逻辑。
"""
from __future__ import annotations

import dataclasses
import json

import pytest

from core import paths
from core import state as st
from core.state import Stage, StageTable

import scripts.harness_run as harness_run
import scripts.harness_start as harness_start

from d3_helpers import prepared
from test_schemas import check

STAGES_SCHEMA = "stages.v2.schema.json"


def state_of(root) -> dict:
    return json.loads((root / "台账" / "stages.json").read_text(encoding="utf-8"))


def slot_of(root, stage: str, slot: str = "review") -> dict:
    return state_of(root)[stage][slot]


def s5_with_delivered_gates() -> StageTable:
    """真阶段表，但 S5 只留切片 1 已交付的 `check_numbers.py`（2B/2E 的闸还没有）。"""
    full = st.load_stage_table()
    return dataclasses.replace(full, stages=tuple(
        dataclasses.replace(s, gates=("check_numbers.py",)) if s.id == "S5" else s
        for s in full.stages
    ))


def one_stage_table(*products: str, gates: tuple[str, ...] = ("check_scoping.py",)) -> StageTable:
    """只有 S0 的自造阶段表：产物集由测试点名，闸用真的 `check_scoping.py`（real_t1 上退 1）。

    用自造表而不是真表，是为了把「产物缺失」这一条与 D2/D3 的交付进度解耦——
    真表里的产物迟早都会齐，而「闸绿了但没有产物」这个坑得一直有人看着。
    """
    return StageTable(
        version=1,
        rebuildable_indexes=(),
        stages=(
            Stage(id="S0", name="立项", enabled=True, depends=(), soft_depends=(),
                  products=products, gates=gates),
        ),
    )


@pytest.fixture
def d5_harness_tree(tmp_path, monkeypatch):
    """tmp 下的影子 harness 树：真树的 `projects/` 与 `.current_project` 一个字节都不动。"""
    root = tmp_path / "harness"
    root.mkdir()
    for name in ("assets", "lib", "requirements.txt"):
        (root / name).symlink_to(paths.HARNESS_ROOT / name)
    (root / "projects").mkdir()
    monkeypatch.setattr(paths, "HARNESS_ROOT", root)
    return root


@pytest.fixture
def d5_t1(tmp_project, d4_ledger, d4_claims):
    """`real_t1` 副本 + 手写台账 + 只留 C1 的主张集（`SCI_PROJECT` 已指过去）。"""
    root = tmp_project("real_t1")
    d4_ledger(root)
    d4_claims(root, keep=("C1",))
    return root


# ——————————————————————————— product_missing（D4 裁决 7）———————————————————————————

def test_all_products_present_stays_pass(d5_t1):
    """正向：产物齐 → 闸的 warn 退 1，阶段 PASS，不报 `product_missing`。"""
    table = one_stage_table("config/paper.json", "config/claims.json", "inputs/登记表.json")
    outcome = st.run("S0", "review", root=d5_t1, table=table)
    assert outcome.exit_code == 1 and outcome.status == "PASS", outcome.result.to_json()
    assert [f.rule for f in outcome.result.findings] == ["profile_uncalibrated"]
    assert outcome.missing == []


def test_missing_non_glob_product_fails_the_stage(d5_t1):
    """反向：闸全过（只有 warn），声明的非 glob 产物不在盘上 → block + FAIL + 2。"""
    table = one_stage_table("config/paper.json", "config/method_facts.json")
    outcome = st.run("S0", "review", root=d5_t1, table=table)

    assert outcome.exit_code == 2 and outcome.status == "FAIL"
    assert "product_missing" in [f.rule for f in outcome.result.findings]
    hit = next(f for f in outcome.result.findings if f.rule == "product_missing")
    assert hit.file == "config/method_facts.json" and hit.severity == "block"
    assert hit.extra["stage"] == "S0" and hit.extra["product"] == "config/method_facts.json"
    assert outcome.missing == ["config/method_facts.json"]
    assert outcome.result.publication_eligible is False

    entry = slot_of(d5_t1, "S0")
    assert entry["status"] == "FAIL" and entry["fingerprint"] is None


def test_missing_product_blocks_both_targets(d5_t1):
    """完整性错误，不是研究缺口：submission 也是 2，不因目标而变。"""
    table = one_stage_table("config/paper.json", "paper/evidence.tex")
    for target in ("review", "submission"):
        outcome = st.run("S0", target, root=d5_t1, table=table)
        assert outcome.exit_code == 2, (target, outcome.result.to_json())


def test_glob_products_are_not_checked(d5_t1):
    """glob 产物命中 0 个 → **不**报 `product_missing`。

    「几个才算够」是闸的判断（`check_numbers` 的 `no_sections` 就是干这个的），
    runner 不替闸猜。`figures/out/*` 在 real_t1 里一个文件都没有，阶段照样 PASS。
    """
    table = one_stage_table("evidence/data/*", "figures/out/*", "paper/sections/*.tex")
    outcome = st.run("S0", "review", root=d5_t1, table=table)
    assert outcome.exit_code == 1 and outcome.status == "PASS"
    assert "product_missing" not in [f.rule for f in outcome.result.findings]


def test_failed_gate_does_not_also_report_product_missing(d5_t1):
    """闸已经判 2 时不再查产物：阶段本来就没跑完，再报一条产物缺失是噪音。"""
    (d5_t1 / "config" / "paper.json").write_text(
        json.dumps({"journal": "NOPE", "article_type": "regular_paper", "stage": "initial"}),
        encoding="utf-8",
    )
    table = one_stage_table("config/paper.json", "config/method_facts.json")
    outcome = st.run("S0", "review", root=d5_t1, table=table)
    rules = [f.rule for f in outcome.result.findings]
    assert outcome.exit_code == 2 and "missing_journal_profile" in rules
    assert "product_missing" not in rules


# ——————————————————————————— PASS 后置构建器 ———————————————————————————

def test_post_pass_builders_are_wired_to_the_two_stages():
    """接线表本身（切片 2：在阶段表 `post_pass_builders` 里）：S2.5 冻结主张表，S5 写落点索引，
    S6 出审阅稿（2D 交付 `build_review_pdf.py`），再重出 Word 稿（W5：`export_docx.py`，内含 check_docx）与版式比对
    （W5：`compare_layout.py`，`word_compare: true` 才跑）；W12 在 Word 稿之后写图问题清单（`build_figure_issue_report.py`）。
    别的阶段没有后置构建。"""
    table = st.load_stage_table()
    wired = {s.id: s.post_pass_builders for s in table.stages if s.post_pass_builders}
    assert wired == {
        "S2_5": ("build_claim_lock.py",),
        "S5": ("build_claim_index.py",),
        "S6": ("build_review_pdf.py", "export_docx.py", "build_figure_issue_report.py", "compare_layout.py"),
    }
    assert not hasattr(st, "POST_PASS_BUILDERS")          # 单一真源：不许 state.py 里再留一份
    for sid in ("S2_5", "S5"):
        for name in wired[sid]:
            assert (paths.HARNESS_ROOT / "lib" / "scripts" / name).is_file(), name


def test_s2_5_lock_is_produced_before_the_product_check(d5_t1, capsys, b2_review_inputs):
    """S2.5 的产物 `config/claims.lock.json` 由后置构建器产出 —— 不许被判成缺失。

    顺序反了这条就会红：查产物排在冻结之前的话，S2.5 永远 FAIL。
    """
    b2_review_inputs(d5_t1)                      # 2B：S2.5 的 preflight 复核要这些输入
    assert harness_run.main(["run", "S0", "--target", "review"]) == 1
    rc = harness_run.main([
        "run", "S2_5", "--target", "review",
        "--force", "--reason", "D5 接线测试：台账是手写夹具，S1 的 check_ledger 另有测试",
    ])
    out = capsys.readouterr().out
    assert rc == 1, out
    assert "product_missing" not in out
    assert "后置构建 build_claim_lock.py exit=" in out
    assert (d5_t1 / "config" / "claims.lock.json").is_file()
    assert slot_of(d5_t1, "S2_5")["status"] == "PASS"
    # 冻结件是 S2.5 的产物：写完之后指纹要对得上，否则刚 PASS 就 STALE
    assert st.status(root=d5_t1)["S2_5"]["review"]["status"] == "PASS"


def test_s5_pass_builds_the_claim_index(tmp_project, capsys):
    """S5 PASS → runner 调 `build_claim_index.py` 写 `build/claim_locations.json`（§8 D3 补充交付）。"""
    root = prepared(tmp_project, "synthetic")
    index = root / "build" / "claim_locations.json"
    assert not index.exists()

    outcome = st.run(
        "S5", "review", root=root, table=s5_with_delivered_gates(),
        force=True, reason="D5 接线测试：只验 S5 PASS 之后的落点索引，不跑上游",
    )
    out = outcome.result.to_json()
    # upstream_forced(warn) + forced_upstream:S5(gap：强制过的结论不可发表) → review 1
    assert outcome.exit_code == 1, out
    # 切片 2 §9-2：S5 还有闸前构建器 build_citation_candidates.py（也应退 0）；断言收窄到各自的码
    assert outcome.builders.get("build_claim_index.py") == 0, outcome.builders
    assert outcome.builders.get("build_citation_candidates.py", 0) == 0, outcome.builders

    assert index.is_file(), out
    doc = json.loads(index.read_text(encoding="utf-8"))
    assert doc["C_syn"] == [{
        "section": "experiments",
        "paragraph_id": "exp.p1",
        "file": "paper/sections/experiments.tex",
        "line": 3,
    }]


def test_claim_index_does_not_stale_its_own_stage(tmp_project, capsys):
    """落点索引是 `rebuildable_indexes`：runner 刚写完它，S5 不许当场 STALE。"""
    root = prepared(tmp_project, "synthetic")
    table = s5_with_delivered_gates()
    st.run("S5", "review", root=root, table=table, force=True, reason="D5 接线测试")
    assert slot_of(root, "S5")["status"] == "PASS"
    assert st.status(root=root, table=table)["S5"]["review"]["status"] == "PASS"


def test_failed_stage_does_not_run_builders(d5_t1, capsys):
    """FAIL 的阶段不跑后置构建：没 PASS 就不冻结（D4 已有的性质，这里盯住新接线没破坏它）。"""
    harness_run.main(["run", "S0", "--target", "review"])
    rc = harness_run.main([
        "run", "S2_5", "--target", "submission", "--force", "--reason", "D5 接线测试",
    ])
    capsys.readouterr()
    assert rc == 2
    assert not (d5_t1 / "config" / "claims.lock.json").exists()


# ——————————————————————————— stages.json 过 schema（D4 裁决 6）———————————————————————————

def test_stages_json_after_start_matches_schema(d5_harness_tree):
    """`harness_start` 落盘的全 PENDING 状态过 `stages.v2.schema.json`。"""
    assert harness_start.main(["--new", "甲", "--journal", "TII"]) == 0
    doc = state_of(paths.data_root())
    check(STAGES_SCHEMA, doc)
    assert doc.pop("version") == 2
    assert list(doc) == list(st.load_stage_table().ids)
    assert {e[slot]["status"] for e in doc.values() for slot in ("review", "submission")} == {"PENDING"}


def test_stages_json_after_pass_matches_schema(d5_t1, capsys):
    """PASS 之后：`fingerprint` 是 64 位十六进制、`summary.target` == 槽名（§7A-3）。"""
    assert harness_run.main(["run", "S0", "--target", "review"]) == 1
    capsys.readouterr()
    doc = state_of(d5_t1)
    check(STAGES_SCHEMA, doc)
    assert len(doc["S0"]["review"]["fingerprint"]) == 64
    assert doc["S0"]["review"]["summary"]["target"] == "review"


def test_stages_json_after_fail_matches_schema(d5_t1, capsys):
    """FAIL 之后：非 PASS 阶段 `fingerprint` 是 `null`（实现口径，schema 要容得下）。"""
    assert harness_run.main(["run", "S3", "--target", "review"]) == 2
    capsys.readouterr()
    doc = state_of(d5_t1)
    check(STAGES_SCHEMA, doc)
    assert doc["S3"]["review"]["status"] == "FAIL" and doc["S3"]["review"]["fingerprint"] is None


def test_stages_json_after_force_matches_schema(d5_t1, capsys):
    """`--force` 之后：`forced` 是 `{reason, at}`；没 force 的阶段是 `null`。"""
    harness_run.main(["run", "S0", "--target", "review"])
    harness_run.main([
        "run", "S2_5", "--target", "review", "--force", "--reason", "D5 接线测试：schema 形状",
    ])
    capsys.readouterr()
    doc = state_of(d5_t1)
    check(STAGES_SCHEMA, doc)
    assert doc["S2_5"]["review"]["forced"]["reason"] == "D5 接线测试：schema 形状"
    assert doc["S2_5"]["review"]["forced"]["at"]
    assert doc["S0"]["review"]["forced"] is None


def test_stages_json_after_product_missing_matches_schema(d5_t1):
    """`product_missing` 判 FAIL 之后，状态文件照样过 schema（自造阶段表，只有 S0）。"""
    st.run("S0", "review", root=d5_t1, table=one_stage_table("config/method_facts.json"))
    check(STAGES_SCHEMA, state_of(d5_t1))


def test_broken_stages_json_is_a_hard_error(d5_t1):
    """坏的状态文件不许被当成「全 PENDING」悄悄放过（v2 形状里的坏 status 同样硬报错）。"""
    (d5_t1 / "台账").mkdir(exist_ok=True)
    (d5_t1 / "台账" / "stages.json").write_text('{"S0": {"status": "绿了"}}', encoding="utf-8")
    with pytest.raises(st.StageStateError):
        st.read_state(d5_t1)
    (d5_t1 / "台账" / "stages.json").write_text(
        '{"version": 2, "S0": {"review": {"status": "绿了"}}}', encoding="utf-8")
    with pytest.raises(st.StageStateError):
        st.read_state(d5_t1)
