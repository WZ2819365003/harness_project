"""schema 能校验夹具（Draft 2020-12，跨文件 $ref 走本地 registry，不联网）。

正反都要有：夹具能过是基本要求，**一个坏样本必须不过**——只验正例的 schema 测试
等于没测，schema 写成 `{}` 也能全绿。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from core.paths import HARNESS_ROOT

SCHEMAS = HARNESS_ROOT / "assets" / "schemas"
FIXTURES = Path(__file__).resolve().parent / "fixtures"

SCHEMA_FILES = [
    "$defs.schema.json",
    "gate_result.schema.json",
    "ledger_spec.schema.json",
    "ledger.schema.json",
    "claims.schema.json",
    "method_facts.schema.json",
    "assertions.schema.json",
    "gaps.schema.json",
    "review_result.schema.json",
    "figure_review_result.schema.json",
    "review_packet_manifest.schema.json",
    "review_record.schema.json",
    "figure_spec.schema.json",
    "figure_manifest.schema.json",
    "bib_verification.schema.json",
    "experiments.schema.json",
    "stages.v2.schema.json",
    # W10-B（S1_5 文献检索与知识库）
    "queries.schema.json",
    "candidates.schema.json",
    "kb_meta.schema.json",
    "kb_index.schema.json",
    # W11-b（图像模型出图的逐图尝试历史）
    "selfcheck_history.schema.json",
]


def _registry() -> Registry:
    resources = []
    for name in SCHEMA_FILES:
        contents = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
        resources.append(
            (contents["$id"], Resource.from_contents(contents, default_specification=DRAFT202012))
        )
    return Registry().with_resources(resources)


def validator_for(name: str, pointer: str | None = None) -> Draft202012Validator:
    contents = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
    schema = {"$ref": contents["$id"] + (pointer or "")}
    return Draft202012Validator(schema, registry=_registry())


def load(rel: str):
    return json.loads((FIXTURES / rel).read_text(encoding="utf-8"))


def check(name: str, instance, pointer: str | None = None) -> None:
    errors = sorted(validator_for(name, pointer).iter_errors(instance), key=lambda e: e.path)
    assert not errors, "\n".join(f"{list(e.path)}: {e.message}" for e in errors)


def refute(name: str, instance, pointer: str | None = None) -> None:
    assert list(validator_for(name, pointer).iter_errors(instance)), "坏样本居然过了 schema"


# ——————————— schema 自身合法 ———————————

@pytest.mark.parametrize("name", SCHEMA_FILES)
def test_schema_itself_is_valid(name):
    contents = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
    assert contents["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert contents["$id"].endswith(name)
    Draft202012Validator.check_schema(contents)


def test_all_schema_files_present():
    on_disk = sorted(p.name for p in SCHEMAS.glob("*.schema.json"))
    assert on_disk == sorted(SCHEMA_FILES)


# ——————————— ledger_spec ———————————



@pytest.mark.parametrize(
    "fixture",
    ["synthetic", "real_t1", "dag"],
)
def test_ledger_spec_fixtures_validate(fixture):
    check("ledger_spec.schema.json", load(f"{fixture}/evidence/ledger_spec.json"))


def test_ledger_spec_numeric_without_value_kind_is_rejected():
    """kind=numeric 必须给 value_kind（否则「0.223」到底是分、比例还是百分点没人说得清）。"""
    bad = {"entries": [{"key": "x", "kind": "numeric", "precision": 3,
                        "allowed_views": ["decimal_3"],
                        "source": {"path": "d.csv", "selector": {"row": {"id": "1"}, "col": "v"}}}]}
    refute("ledger_spec.schema.json", bad)


def test_ledger_spec_derived_without_expression_is_rejected():
    bad = {"entries": [{"key": "x", "kind": "numeric", "value_kind": "value", "precision": 3,
                        "allowed_views": ["decimal_3"], "derived_from": ["a", "b"]}]}
    refute("ledger_spec.schema.json", bad)


def test_ledger_spec_source_layer_entry_needs_selector():
    """来源层单值没有 selector = 定位不到具体一格，来源层核验无从做起。"""
    bad = {"entries": [{"key": "x", "kind": "numeric", "value_kind": "value", "precision": 3,
                        "allowed_views": ["decimal_3"], "source": {"path": "d.csv"}}]}
    refute("ledger_spec.schema.json", bad)


def test_ledger_spec_non_numeric_cannot_carry_numeric_fields():
    """禁止用占位数值把非数值证据伪装成数值证据（设计稿 §3.2）。"""
    bad = {"entries": [{"key": "algo", "kind": "algorithm",
                        "source": {"path": "scoring.py"},
                        "value_kind": "value", "precision": 3, "allowed_views": ["decimal_3"]}]}
    refute("ledger_spec.schema.json", bad)


def test_ledger_spec_unknown_view_is_rejected():
    bad = load("synthetic/evidence/ledger_spec.json")
    bad["entries"][0]["allowed_views"] = ["percent"]  # 少了 _N
    refute("ledger_spec.schema.json", bad)


def test_ledger_spec_unknown_fn_is_rejected():
    bad = load("synthetic/evidence/ledger_spec.json")
    bad["entries"][2]["expression"]["fn"] = "magic"
    refute("ledger_spec.schema.json", bad)


def test_ledger_spec_typo_field_is_rejected():
    """写错字段名必须当场报，不能被悄悄忽略。"""
    bad = load("synthetic/evidence/ledger_spec.json")
    bad["entries"][0]["precison"] = 4
    refute("ledger_spec.schema.json", bad)


# ——————————— ledger（D2 产物；这里用手搭的最小样例钉住形状）———————————

def _minimal_ledger():
    return {
        "version": 1,
        "entries": [
            {
                "key": "t1.city_monthly.baseline", "kind": "numeric", "status": "pending",
                "metric_id": "city_monthly_score", "experiment_id": "E_baseline", "better": "higher",
                "value_kind": "value", "unit": "分", "precision": 3, "allowed_views": ["decimal_3"],
                "raw_value": "18.724",
                "exact_value": "18.724",
                "source": {
                    "path": "data/six_items.csv",
                    "sha256": "6013c1c4c11ba6c76025dbb7631cf17131e1cbdbdcedae449c5e9452bb356a20",
                    "selector": {"row": {"序": "5"}, "col": "基线得分"},
                    "original_repr": "18.724",
                },
                "verification_records": [
                    {"who": "fable", "when": "2026-09-22", "scope": "source"}
                ],
            }
        ],
    }


def test_ledger_minimal_validates():
    check("ledger.schema.json", _minimal_ledger())


def test_ledger_dag_placeholder_validates():
    check("ledger.schema.json", load("dag/evidence/ledger.json"))


def test_ledger_numeric_without_raw_value_is_rejected():
    bad = _minimal_ledger()
    del bad["entries"][0]["raw_value"]
    refute("ledger.schema.json", bad)


def test_ledger_raw_value_must_be_string_not_number():
    """JSON number 会经 float —— 0.1 + 0.2 的教训不能在证据台账上再踩一次。"""
    bad = _minimal_ledger()
    bad["entries"][0]["raw_value"] = 18.724
    refute("ledger.schema.json", bad)


def test_ledger_source_entry_must_carry_sha_and_original_repr():
    bad = _minimal_ledger()
    del bad["entries"][0]["source"]["sha256"]
    refute("ledger.schema.json", bad)


def test_ledger_entry_without_status_is_rejected():
    bad = _minimal_ledger()
    del bad["entries"][0]["status"]
    refute("ledger.schema.json", bad)


# ——————————— claims ———————————

@pytest.mark.parametrize("fixture", ["synthetic", "real_t1", "dag"])
def test_claims_fixtures_validate(fixture):
    check("claims.schema.json", load(f"{fixture}/config/claims.json"))


def test_claims_lock_fixture_validates():
    check("claims.schema.json", load("dag/config/claims.lock.json"), "#/$defs/claims_lock")


def test_claims_unknown_type_is_rejected():
    bad = load("synthetic/config/claims.json")
    bad["claims"][0]["claim_type"] = "opinion"
    refute("claims.schema.json", bad)


def test_claims_unknown_verification_scope_is_rejected():
    bad = load("synthetic/config/claims.json")
    bad["claims"][0]["required_verification_scopes"] = ["vibes"]
    refute("claims.schema.json", bad)


def test_claims_missing_scopes_is_rejected():
    """没有 required_verification_scopes 就没法判「证据够不够格」，必须填。"""
    bad = load("synthetic/config/claims.json")
    del bad["claims"][0]["required_verification_scopes"]
    refute("claims.schema.json", bad)


def test_claims_empty_supporting_evidence_still_validates():
    """候选阶段允许证据为空（check_scoping 不查外键）；S2.5 才判 claim_without_evidence。"""
    ok = load("synthetic/config/claims.json")
    ok["claims"][0]["supporting_evidence"] = []
    check("claims.schema.json", ok)


# ——————————— assertions 与授权源 lock ———————————

@pytest.mark.parametrize("fixture", ["synthetic", "dag"])
def test_assertions_fixtures_validate(fixture):
    check("assertions.schema.json", load(f"{fixture}/outline/assertions.json"))


@pytest.mark.parametrize("fixture", ["synthetic", "dag"])
def test_assertions_lock_fixtures_validate(fixture):
    check("assertions.schema.json", load(f"{fixture}/outline/assertions.lock.json"),
          "#/$defs/assertions_lock")


def test_assertions_lock_sha_matches_file(fixtures_dir):
    """授权源的摘要必须真的是 assertions.json 的摘要——冻结不是写个字符串就算数。"""
    import hashlib

    for fixture in ("synthetic", "dag"):
        src = fixtures_dir / fixture / "outline" / "assertions.json"
        lock = load(f"{fixture}/outline/assertions.lock.json")
        assert lock["sha256"] == hashlib.sha256(src.read_bytes()).hexdigest(), fixture


def test_claims_lock_sha_matches_file(fixtures_dir):
    import hashlib

    src = fixtures_dir / "dag" / "config" / "claims.json"
    lock = load("dag/config/claims.lock.json")
    assert lock["sha256"] == hashlib.sha256(src.read_bytes()).hexdigest()


def test_assertion_with_keys_must_name_metric_and_experiment():
    """有结果数字的断言，指标/实验不得为空或通配（设计稿 §3.2）。"""
    bad = load("synthetic/outline/assertions.json")
    del bad["paragraphs"][0]["assertions"][0]["metric_id"]
    refute("assertions.schema.json", bad)


def test_assertion_wildcard_experiment_is_rejected():
    bad = load("synthetic/outline/assertions.json")
    bad["paragraphs"][0]["assertions"][0]["experiment_id"] = "*"
    refute("assertions.schema.json", bad)


def test_assertion_unknown_relation_is_rejected():
    bad = load("synthetic/outline/assertions.json")
    bad["paragraphs"][0]["assertions"][0]["relation"] = "vibes"
    refute("assertions.schema.json", bad)


def test_lock_without_sha_is_rejected():
    bad = load("synthetic/outline/assertions.lock.json")
    del bad["sha256"]
    refute("assertions.schema.json", bad, "#/$defs/assertions_lock")


# ——————————— method_facts ———————————

def test_method_facts_dag_placeholder_validates():
    check("method_facts.schema.json", load("dag/config/method_facts.json"))


def test_method_facts_minimal_validates():
    check("method_facts.schema.json", {"facts": [
        {"fact_id": "lr", "category": "hyperparameter", "name": "learning rate", "value": "1e-3"},
        {"fact_id": "impl", "category": "implementation", "name": "scoring",
         "implementation": {"path": "harness/lib/scoring.py", "sha256": "0" * 64}},
        {"fact_id": "a1", "category": "assumption", "name": "对数空间损失梯度有界",
         "condition": "预测值与真值同号且均大于零"},
    ]})


def test_method_facts_hyperparameter_without_value_is_rejected():
    refute("method_facts.schema.json", {"facts": [
        {"fact_id": "lr", "category": "hyperparameter", "name": "learning rate"}]})


def test_method_facts_value_must_be_string():
    refute("method_facts.schema.json", {"facts": [
        {"fact_id": "lr", "category": "hyperparameter", "name": "learning rate", "value": 0.001}]})


# ——————————— gate_result 与 gaps ———————————

def test_gate_result_from_protocol_validates():
    from core.protocol import Finding, Gap, GateResult

    r = GateResult(
        target="review",
        findings=[Finding(file="a.tex", line=3, rule="naked_number", severity="block", message="m")],
        gaps=[Gap(gap_id="pending:k", blocked_claims=["C1"], closing_condition="补记录",
                  owner="fable", status="open")],
    )
    check("gate_result.schema.json", r.to_json())


@pytest.mark.parametrize("target", ["review", "submission"])
@pytest.mark.parametrize("status", ["ok", "error"])
def test_gate_result_all_target_status_combinations(target, status):
    from core.protocol import GateResult

    check("gate_result.schema.json", GateResult(target=target, execution_status=status).to_json())


def test_gate_result_unknown_severity_is_rejected():
    refute("gate_result.schema.json", {
        "target": "review", "execution_status": "ok", "publication_eligible": True,
        "findings": [{"file": "a", "line": 1, "rule": "r", "severity": "info", "message": "m"}],
        "gaps": [],
    })


def test_gate_result_missing_gaps_key_is_rejected():
    """`gaps` 必填：缺了它就分不清「没有缺口」和「没查缺口」。"""
    refute("gate_result.schema.json", {
        "target": "review", "execution_status": "ok", "publication_eligible": True, "findings": []})


def test_gaps_file_validates():
    check("gaps.schema.json", {
        "version": 1,
        "generated_at": "2026-09-22T10:00:00",
        "target": "review",
        "generated_by": "harness_run.py run S2_5",
        "gaps": [
            {"gap_id": "pending:t1.city_monthly.delta", "blocked_claims": ["C1"],
             "closing_condition": "为上游两条得分补 computation 核验记录", "owner": "fable",
             "status": "open"},
            {"gap_id": "not_implemented:journal_scope", "blocked_claims": [],
             "closing_condition": "实现期刊范围检查", "owner": "未实施", "status": "open"},
        ],
    })


def test_gaps_unknown_status_is_rejected():
    refute("gaps.schema.json", {"gaps": [
        {"gap_id": "g", "blocked_claims": [], "closing_condition": "c", "owner": "o",
         "status": "maybe"}]})
