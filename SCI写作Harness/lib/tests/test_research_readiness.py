"""S2.5 研究准入闸 `check_research_readiness.py`（计划 §3.8；用例 2a / 2b / 13-3 / 18）。

台账用 `conftest.py` 的 `d4_ledger` **手写夹具**，不依赖 D2 的 `build_ledger.py`——
D2 与 D4 并行开发，S2.5 的判定逻辑不该等台账工具完工才能测。手写台账过
`ledger.schema.json`（`test_schemas.py` 的那套校验器），状态与核验记录照 `real_t1/README.md`
的期望写：两条来源层条目只有 `source` 记录 → `pending`；派生的 delta 算得对但按传播序继承
`pending`；两条消融条目 `quarantined`。

这一组测试的核心是**两个目标的分岔**：完整性错误（悬空、隔离）两目标都 2，研究缺口
（pending、核验范围不足）review 1 / submission 2。分岔错了，带缺口的稿子就能投出去。
"""
from __future__ import annotations

import hashlib
import io
import json

import pytest

from core.protocol import gate_main

import scripts.build_claim_lock as build_claim_lock
import scripts.check_research_readiness as readiness

NOT_IMPLEMENTED = {
    "not_implemented:journal_scope",
    "not_implemented:baseline_fairness",
    "preflight_missing:J1", "preflight_missing:J3", "preflight_missing:J8",   # 2B：preflight 接入后无记录即缺口
}


@pytest.fixture
def project(tmp_project, d4_ledger, b2_review_inputs):
    """`real_t1` 副本 + 手写台账。主张集由各测试按需裁剪。"""
    root = tmp_project("real_t1")
    d4_ledger(root)
    b2_review_inputs(root)
    return root


def call(target: str = "review") -> tuple[int, dict]:
    buf = io.StringIO()
    code = gate_main(readiness.main, ["--target", target, "--json"], stream=buf)
    return code, json.loads(buf.getvalue())


def rules(payload: dict) -> list[str]:
    return [f["rule"] for f in payload["findings"]]


def gap_ids(payload: dict) -> set[str]:
    return {g["gap_id"] for g in payload["gaps"]}


# ——————————————————————————— 用例 2a：悬空键 ———————————————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_dangling_evidence_key_blocks_both_targets(project, d4_claims, target):
    """2a-2/2a-3：`C_bad_dangling` → `t1.nope` 不在台账里。

    悬空引用是**完整性错误**，不是研究缺口：两目标同码 2。把它记成缺口，
    review 就会以 1 放行一条指着空气的主张。
    """
    d4_claims(project, keep=("C_bad_dangling",))
    code, payload = call(target)
    assert "dangling_evidence_key" in rules(payload)
    assert code == 2
    assert payload["publication_eligible"] is False
    hit = next(f for f in payload["findings"] if f["rule"] == "dangling_evidence_key")
    assert hit["extra"] == {"claim_id": "C_bad_dangling", "key": "t1.nope"}


# ——————————————————————————— 用例 2b：pending / 隔离 / 核验范围 ———————————————————————————

def test_pending_evidence_is_a_gap_on_review(project, d4_claims):
    """2b-1：`C1` 的证据键算得对（0.392）但只到 pending → review 1 + 缺口登记。"""
    d4_claims(project, keep=("C1",))
    code, payload = call("review")
    assert code == 1
    assert "pending_evidence" in rules(payload)
    assert "pending:t1.city_monthly.delta" in gap_ids(payload)
    assert [f for f in payload["findings"] if f["severity"] == "block"] == []
    assert payload["publication_eligible"] is False          # 有缺口就不合格
    gap = next(g for g in payload["gaps"] if g["gap_id"] == "pending:t1.city_monthly.delta")
    assert gap["blocked_claims"] == ["C1"] and gap["status"] == "open" and gap["closing_condition"]


def test_pending_evidence_blocks_submission(project, d4_claims):
    """2b-2：同一份输入、同一个 gap_id，`--target submission` 必须是 2。"""
    d4_claims(project, keep=("C1",))
    code, payload = call("submission")
    assert code == 2
    assert "pending:t1.city_monthly.delta" in gap_ids(payload)


@pytest.mark.parametrize("target", ["review", "submission"])
def test_quarantined_evidence_blocks_both_targets(project, d4_claims, target):
    """2b-4：隔离条目不得支撑任何主张——要么解除隔离，要么收缩主张。"""
    d4_claims(project, keep=("C_bad_q",))
    code, payload = call(target)
    assert "quarantined_evidence" in rules(payload) and code == 2


def test_scope_incomplete_is_a_gap(project, d4_claims):
    """2b-6：主张措辞涉及未见数据性能 → 要求 `generalization`，台账没有 → 缺口。"""
    d4_claims(project, keep=("C1",),
               C1={"required_verification_scopes": ["source", "computation", "generalization"]})
    code, payload = call("review")
    assert code == 1
    assert "scope_incomplete" in rules(payload)
    assert "scope:C1:t1.city_monthly.delta" in gap_ids(payload)


def test_satisfied_scopes_do_not_produce_scope_gap(project, d4_claims):
    """反面：`source + computation` 台账里齐了，就**不该**再报核验范围缺口。

    派生条目的 `computation` 由 build_ledger 自动记、`source` 从上游继承；
    这条测试盯住「pending 与 scope 是两件事」——状态不够格不等于核验范围不够。
    """
    d4_claims(project, keep=("C1",))
    _, payload = call("review")
    assert "scope_incomplete" not in rules(payload)


def test_all_claims_block_wins_over_gap(project):
    """2b-5：全量主张 → block 压过 gap，两目标都 2，但缺口照样登记在案。"""
    for target in ("review", "submission"):
        code, payload = call(target)
        assert code == 2
        assert {"dangling_evidence_key", "quarantined_evidence"} <= set(rules(payload))
        assert NOT_IMPLEMENTED <= gap_ids(payload)
        assert "pending:t1.city_monthly.delta" in gap_ids(payload)
        assert payload["publication_eligible"] is False


def test_claim_without_evidence_blocks(project, d4_claims):
    d4_claims(project, keep=("C1",), C1={"supporting_evidence": []})
    code, payload = call("review")
    assert "claim_without_evidence" in rules(payload) and code == 2


# ——————————————————————————— 用例 13-3：空输入不假绿 ———————————————————————————

def test_empty_claims_still_reports_the_three_pending_checks(project, d4_claims):
    """13-3：「没有主张就没有问题」是假绿。三条未实施的必要检查必须一直挂着。

    期刊范围、对照公平、preflight 复核在设计稿里是 S2.5 的必要检查，本切片没实现；
    不登记它们，`publication_eligible` 就会在这三项从未被检查过的情况下变 true。
    """
    d4_claims(project, keep=())
    code, payload = call("review")
    assert code == 1
    assert gap_ids(payload) == NOT_IMPLEMENTED
    assert payload["publication_eligible"] is False
    assert call("submission")[0] == 2
    for g in payload["gaps"]:
        # 切片 2 §3A-A2：owner 统一为「未实施（切片 N）」（N = 预计落地的切片）
        assert g["status"] == "open" and g["owner"] and g["closing_condition"]
    owners = {g["gap_id"]: g["owner"] for g in payload["gaps"]}
    # W5：运行期复核由驱动模型做（导出证据包 → 新会话作答 → --ingest），owner 不再写具体模型名
    assert owners["preflight_missing:J1"] == "驱动模型（--run 导出证据包 → 不带写作上下文的新会话作答 → --ingest）"
    assert owners["not_implemented:journal_scope"] == "未实施（切片 3）"


def test_three_not_implemented_gaps_are_always_present(project, d4_claims):
    d4_claims(project, keep=("C1",))
    _, payload = call("review")
    assert NOT_IMPLEMENTED <= gap_ids(payload)
    assert NOT_IMPLEMENTED <= set(rules(payload))


# ——————————————————————————— 用例 18：主张表冻结 ———————————————————————————

def test_claims_changed_after_freeze_blocks(project, d4_claims):
    """18-1：S2.5 冻结后改 `claims.json` 一个字符 → 两目标都 2。

    与 runner 的 STALE 是**双保险**：状态机拦「阶段结论过期」，这条闸拦「有人绕过 runner
    直接改主张表接着写」。
    """
    d4_claims(project, keep=("C1",))
    assert call("review")[0] == 1
    build_claim_lock.freeze(project, by="test")
    assert call("review")[0] == 1                       # 冻结后立刻重跑：不受影响

    f = project / "config" / "claims.json"
    before = f.read_bytes()
    f.write_text(f.read_text(encoding="utf-8").replace("raises the city-level", "raise the city-level"),
                 encoding="utf-8")
    assert f.read_bytes() != before, "变异没生效，下面的断言就是假绿"
    for target in ("review", "submission"):
        code, payload = call(target)
        assert "claims_changed_after_freeze" in rules(payload), target
        assert code == 2


def test_claim_lock_shape_and_digest(project, d4_claims):
    """18-3：冻结摘要算在**文件字节**上（映射表待裁决点 4 的口径）。"""
    d4_claims(project, keep=("C1",))
    lock_f, written = build_claim_lock.freeze(project, by="test")
    assert written and lock_f == project / "config" / "claims.lock.json"
    lock = json.loads(lock_f.read_text(encoding="utf-8"))
    raw = (project / "config" / "claims.json").read_bytes()
    assert lock["sha256"] == hashlib.sha256(raw).hexdigest()
    assert lock["claims"] == json.loads(raw.decode("utf-8"))
    assert lock["frozen_by"] == "test" and lock["frozen_at"]


def test_refreezing_identical_claims_does_not_rewrite(project, d4_claims):
    """重写会换掉 `frozen_at` → 文件字节变 → S2.5 刚 PASS 就 STALE。冻结不能把自己冻没。"""
    d4_claims(project, keep=("C1",))
    lock_f, _ = build_claim_lock.freeze(project, by="test")
    before = lock_f.read_bytes()
    _, written = build_claim_lock.freeze(project, by="test")
    assert written is False and lock_f.read_bytes() == before


def test_claim_lock_validates_against_schema(project, d4_claims):
    from test_schemas import check

    d4_claims(project, keep=("C1",))
    lock_f, _ = build_claim_lock.freeze(project, by="test")
    check("claims.schema.json", json.loads(lock_f.read_text(encoding="utf-8")), "#/$defs/claims_lock")


# ——————————————————————————— 闸是只读的 ———————————————————————————

def test_gate_is_read_only(project):
    """`check_*` 只读、只返回 `gate_result`；产物由 `build_*` 与 runner 写（设计稿 §四）。"""
    def snapshot():
        return {
            p.relative_to(project).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(project.rglob("*")) if p.is_file()
        }

    before = snapshot()
    call("review")
    call("submission")
    assert snapshot() == before
