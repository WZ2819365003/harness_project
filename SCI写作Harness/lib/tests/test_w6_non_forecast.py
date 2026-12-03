"""W6 · 非预测竞赛结果记录（切片 3 待办 W6，2026-09-26）。

起因：真实项目为让协议闸放行，把 E_final 的 `forecast_origin` 从真实起点改成信息截止日——篡改字段绕闸。
合法的放法：

1. `experiments.schema.json`：`record_kind: forecast | non_forecast_outcome`（缺省 forecast）；
   `non_forecast_outcome` 必须写 `why_not_forecast`（≥ 20 个非空白字符）。
2. `check_experiment_protocol`：forecast 记录照旧（`information_after_origin` 阻断）；非预测记录不查起点后信息，
   但日期与信息集照旧校验；新规则 `pool_origin_mismatch`（block）——同一 `evaluation_pool_id` 的实验
   `forecast_origin` 必须相同（起点改不动）。
3. `claim_uses_non_forecast`（block）：主张的 `supporting_evidence` 指向非预测记录的台账键
   （`experiment_id` / `baseline_id`，或经 `derived_from` 传递）——`check_research_readiness` 与 `check_ledger` 都查。
4. 正文只能在「无主张锚、授权断言 `relation: outcome`」的段里用 `\\EV` 引非预测键；否则
   `non_forecast_in_claim_paragraph`（block）——`check_outline` 与 `check_numbers` 都查。
"""
from __future__ import annotations

import pytest

from d2_helpers import build, load_script, patch_ledger, patch_spec, read_json, rules, run_script, write_json
from d3_helpers import append_tex, assertions_path, lock_path, numbers, outline_gate, prepared

GATE = "check_experiment_protocol"
RULE_POOL = "pool_origin_mismatch"
RULE_CLAIM = "claim_uses_non_forecast"
RULE_PARA = "non_forecast_in_claim_paragraph"

WHY = "【合成】最终提交用了评估期（预测起点之后）的实测，不是起点上可做出的预测，只作竞赛结果报告"
POST_ORIGIN = {"source": "【合成】评估期实测（预测起点之后才有）", "available_at": "2026-01-04", "note": None}
PRE_ORIGIN = {"source": "【合成】synthetic_mape.csv 的历史段（预测起点之前）", "available_at": "2025-12-31",
              "note": "SYNTHETIC"}


# ——————————————————————————— 助手 ———————————————————————————

def exp_path(root):
    return root / "config" / "experiments.json"


def mutate(root, eid, **fields):
    """改登记表里某条实验（`None` = 删字段；baseline_id 例外，写 null）。"""
    doc = read_json(exp_path(root))
    for e in doc["experiments"]:
        if e["experiment_id"] == eid:
            for k, v in fields.items():
                if v is None and k != "baseline_id":
                    e.pop(k, None)
                else:
                    e[k] = v
            write_json(exp_path(root), doc)
            return doc
    raise KeyError(eid)


def add_outcome_experiment(root, **fields) -> dict:
    """在 synthetic 的评估池里加一条非预测记录 E_out（真实起点 2026-01-01，信息集含起点后实测）。"""
    exp = {
        "experiment_id": "E_out",
        "description": "【合成】竞赛最终提交（非预测记录）",
        "record_kind": "non_forecast_outcome",
        "why_not_forecast": WHY,
        "forecast_origin": "2026-01-01",
        "information_set": [dict(PRE_ORIGIN), dict(POST_ORIGIN)],
        "purpose": "evaluation",
        "evaluation_pool_id": "syn_eval_4days",
        "independent_test": False,
        "baseline_id": None,
        "dataset_id": "synthetic_mape",
        "split_id": None,
        "source": "SYNTHETIC 夹具（W6）",
    }
    for k, v in fields.items():
        if v is None:
            exp.pop(k, None)
        else:
            exp[k] = v
    doc = read_json(exp_path(root))
    doc["experiments"].append(exp)
    write_json(exp_path(root), doc)
    return exp


def found(result, rule):
    return [f for f in result["findings"] if f["rule"] == rule]


def blocks(result):
    return sorted({f["rule"] for f in result["findings"] if f["severity"] == "block"})


@pytest.fixture
def syn(tmp_project):
    root = tmp_project("synthetic")
    build(root)
    return root


@pytest.fixture
def t1(tmp_project):
    root = tmp_project("real_t1")
    build(root)
    return root


# ——————————————————————————— 1. schema 与协议闸 ———————————————————————————

@pytest.mark.parametrize("kind", [None, "forecast"])
def test_forecast_record_with_post_origin_info_blocks(syn, kind):
    """forecast（显式或缺省）照旧：信息集里有起点后的条目 → information_after_origin。"""
    mutate(syn, "E_cur", record_kind=kind, information_set=[dict(PRE_ORIGIN), dict(POST_ORIGIN)])
    code, result = run_script(GATE)
    assert code == 2 and rules(result) == ["information_after_origin"], result


def test_non_forecast_outcome_skips_information_after_origin(syn):
    add_outcome_experiment(syn)
    code, result = run_script(GATE)
    assert (code, rules(result)) == (0, []), result


def test_non_forecast_flag_on_existing_record_skips_only_that_record(syn):
    """同一条起点后信息：E_cur 标非预测 → 放行；另一条 forecast 记录照样被拦。"""
    mutate(syn, "E_cur", record_kind="non_forecast_outcome", why_not_forecast=WHY,
           information_set=[dict(PRE_ORIGIN), dict(POST_ORIGIN)])
    mutate(syn, "E_base", information_set=[dict(PRE_ORIGIN), dict(POST_ORIGIN)])
    code, result = run_script(GATE)
    assert code == 2 and rules(result) == ["information_after_origin"]
    assert result["findings"][0]["extra"]["experiment_id"] == "E_base"


@pytest.mark.parametrize("field, value", [
    ("available_at", "二月底"),
    ("forecast_origin", "竞赛开始前"),
])
def test_non_forecast_outcome_still_validates_dates(syn, field, value):
    if field == "available_at":
        add_outcome_experiment(syn, information_set=[{"source": "x", "available_at": value, "note": None}])
    else:
        add_outcome_experiment(syn, forecast_origin=value)
    code, result = run_script(GATE)
    assert code == 2 and "experiment_schema_invalid" in rules(result), result


def test_non_forecast_outcome_still_validates_information_set_shape(syn):
    add_outcome_experiment(syn, information_set=[{"source": "缺 available_at"}])
    code, result = run_script(GATE)
    assert code == 2 and set(rules(result)) == {"experiment_schema_invalid"}, result


@pytest.mark.parametrize("why", [
    None,                                  # 缺字段
    "用了测试月观测",                        # 不足 20 字
    " " * 40,                              # 全是空白
    "短" + " " * 30,                        # 空白凑长度
])
def test_missing_or_thin_why_not_forecast_is_schema_error(syn, why):
    add_outcome_experiment(syn, why_not_forecast=why)
    code, result = run_script(GATE)
    assert code == 2 and set(rules(result)) == {"experiment_schema_invalid"}, result
    assert any("why_not_forecast" in f["message"] or "non_forecast_outcome" in f["message"]
               or "does not match" in f["message"] or "is too short" in f["message"]
               for f in result["findings"])


def test_unknown_record_kind_is_schema_error(syn):
    mutate(syn, "E_cur", record_kind="outcome")
    code, result = run_script(GATE)
    assert code == 2 and set(rules(result)) == {"experiment_schema_invalid"}, result
    assert any("record_kind" in f["message"] for f in result["findings"]), result


def test_schema_default_and_requirement_directly(syn):
    mod = load_script(GATE)
    doc = read_json(exp_path(syn))
    assert mod._schema_errors(doc) == []                       # 缺 record_kind = forecast，合法
    doc["experiments"][0]["record_kind"] = "non_forecast_outcome"
    errs = mod._schema_errors(doc)
    assert errs and any("why_not_forecast" in e for e in errs), errs
    doc["experiments"][0]["why_not_forecast"] = WHY
    assert mod._schema_errors(doc) == []


# ——————————————————————————— 2. pool_origin_mismatch ———————————————————————————

def test_origin_rewritten_within_pool_blocks(syn):
    """把非预测记录的起点改成信息截止日（真实项目 2b 的做法）→ 与同池其他实验起点不一致 → 阻断。"""
    add_outcome_experiment(syn, forecast_origin="2026-01-04")
    code, result = run_script(GATE)
    assert code == 2 and rules(result) == [RULE_POOL], result
    extra = result["findings"][0]["extra"]
    assert extra["evaluation_pool_id"] == "syn_eval_4days"
    assert extra["origins"] == {"2026-01-01": ["E_base", "E_cur"], "2026-01-04": ["E_out"]}


def test_origin_rewritten_on_forecast_record_also_blocks(syn):
    """规则不看 record_kind：forecast 记录把起点挪后同样被拦（这里信息集都在起点前，只剩这一条）。"""
    mutate(syn, "E_cur", forecast_origin="2026-01-02")
    code, result = run_script(GATE)
    assert code == 2 and rules(result) == [RULE_POOL], result


def test_origin_mismatch_is_tracked_per_pool(syn):
    add_outcome_experiment(syn, forecast_origin="2026-01-04", evaluation_pool_id="syn_other_pool")
    code, result = run_script(GATE)
    assert (code, rules(result)) == (0, []), result


def test_real_t1_origin_rewrite_of_final_blocks(t1):
    """real_t1：E_final 标非预测记录 + 测试月观测 → 放行；再把起点改成 2026-02-28 → pool_origin_mismatch。"""
    obs = {"source": "测试月观测气象", "available_at": "2026-02-28", "note": None}
    doc = read_json(exp_path(t1))
    final = next(e for e in doc["experiments"] if e["experiment_id"] == "E_final")
    mutate(t1, "E_final", record_kind="non_forecast_outcome", why_not_forecast=WHY,
           information_set=[*final["information_set"], obs])
    code, result = run_script(GATE)
    assert (code, rules(result)) == (0, []), result
    mutate(t1, "E_final", forecast_origin="2026-02-28")
    code, result = run_script(GATE)
    assert code == 2 and rules(result) == [RULE_POOL], result
    assert result["findings"][0]["extra"]["origins"]["2026-02-28"] == ["E_final"]


# ——————————————————————————— 3. claim_uses_non_forecast ———————————————————————————

def _mark_non_forecast(root, eid):
    mutate(root, eid, record_kind="non_forecast_outcome", why_not_forecast=WHY)


def test_claim_citing_non_forecast_key_blocks_readiness(t1):
    _mark_non_forecast(t1, "E_final")
    code, result = run_script("check_research_readiness")
    hits = found(result, RULE_CLAIM)
    assert code == 2 and hits, result
    assert [(h["extra"]["claim_id"], h["extra"]["key"], h["extra"]["experiment_id"], h["extra"]["field"])
            for h in hits] == [("C1", "t1.city_monthly.delta", "E_final", "experiment_id")]
    assert hits[0]["severity"] == "block"


def test_claim_citing_non_forecast_baseline_blocks_readiness(t1):
    _mark_non_forecast(t1, "E_baseline")
    code, result = run_script("check_research_readiness")
    hits = found(result, RULE_CLAIM)
    assert [(h["extra"]["claim_id"], h["extra"]["field"]) for h in hits] == [("C1", "baseline_id")]


def test_claim_citing_key_derived_from_non_forecast_blocks_readiness(syn):
    """传递：主张的键本身挂在 forecast 实验上，但 derived_from 里有非预测键。"""
    add_outcome_experiment(syn)
    patch_spec(syn, "syn.rows", experiment_id="E_out")
    build(syn)
    ledger = read_json(syn / "evidence" / "ledger.json")
    delta = next(e for e in ledger["entries"] if e["key"] == "syn.mape.delta")
    patch_ledger(syn, "syn.mape.delta", derived_from=[*delta["derived_from"], "syn.rows"])
    code, result = run_script("check_research_readiness")
    hits = found(result, RULE_CLAIM)
    assert [(h["extra"]["claim_id"], h["extra"]["key"], h["extra"]["field"], h["extra"]["via"])
            for h in hits] == [("C_syn", "syn.mape.delta", "derived_from", ["syn.rows"])], result


def test_non_forecast_record_not_cited_by_any_claim_is_fine(t1):
    """非预测记录本身不是问题：没有主张引它的键 → 不报。"""
    _mark_non_forecast(t1, "E_abl_T1_20")
    _, result = run_script("check_research_readiness")
    assert found(result, RULE_CLAIM) == []
    _, result = run_script("check_ledger")
    assert found(result, RULE_CLAIM) == []


def test_claim_citing_non_forecast_key_blocks_check_ledger(t1):
    _, before = run_script("check_ledger")
    assert found(before, RULE_CLAIM) == []
    _mark_non_forecast(t1, "E_final")
    code, result = run_script("check_ledger")
    hits = found(result, RULE_CLAIM)
    assert code == 2 and [(h["extra"]["claim_id"], h["extra"]["key"]) for h in hits] == [
        ("C1", "t1.city_monthly.delta")], result


# ——————————————————————————— 4. 正文：outcome 段 ———————————————————————————

OUTCOME_TEX = (
    "% @P exp.outcome\n% @A a_out\n"
    "As the competition outcome only, the organisers scored the final submission over "
    "\\EV{syn.rows} evaluation days; it is not a forecast made at the origin and is not compared."
)


def outcome_project(tmp_project, *, claims=(), relation="outcome"):
    """synthetic + 非预测记录 E_out（syn.rows 挂到它名下）+ 一段报告竞赛结果的段 exp.outcome（冻结进授权源）。"""
    root = prepared(tmp_project)
    add_outcome_experiment(root)
    patch_spec(root, "syn.rows", experiment_id="E_out")
    build(root)
    doc = read_json(assertions_path(root))
    doc["paragraphs"].append({
        "paragraph_id": "exp.outcome",
        "section": "experiments",
        "claims": list(claims),
        "outline_text": "竞赛结果：只报告，不比较。",
        "assertions": [{
            "assertion_id": "a_out", "claim_id": "C_syn", "metric_id": "n_days", "experiment_id": "E_out",
            "evidence_keys": ["syn.rows"], "relation": relation,
        }],
    })
    write_json(assertions_path(root), doc)
    code, res = run_script("build_assertions", ["--freeze", "--force", "--by", "test"])
    assert code == 0, res
    append_tex(root, OUTCOME_TEX)
    return root


def test_assertions_schema_accepts_outcome_relation():
    from tex_kit import binding

    para = {"paragraph_id": "p", "section": "s", "claims": [], "assertions": [{
        "assertion_id": "a", "claim_id": "C", "metric_id": "m", "experiment_id": "E",
        "evidence_keys": ["k"], "relation": "outcome"}]}
    binding.validate({"paragraphs": [para]}, "assertions.schema.json", what="t")
    para["assertions"][0]["relation"] = "bogus"
    with pytest.raises(binding.BindingError):
        binding.validate({"paragraphs": [para]}, "assertions.schema.json", what="t")


def test_outcome_paragraph_without_claim_anchor_passes(tmp_project):
    root = outcome_project(tmp_project)
    assert lock_path(root).is_file()
    code, result = outline_gate()
    assert blocks(result) == [] and found(result, RULE_PARA) == [], result
    code, result = numbers()
    assert blocks(result) == [] and found(result, RULE_PARA) == [], result
    assert code in (0, 1)


def test_outcome_paragraph_with_claim_anchor_blocks(tmp_project):
    outcome_project(tmp_project, claims=["C_syn"])
    for gate in (outline_gate, numbers):
        code, result = gate()
        hits = found(result, RULE_PARA)
        assert code == 2 and hits, (gate.__name__, result)
        assert {h["extra"]["key"] for h in hits} == {"syn.rows"}
        assert all(h["severity"] == "block" for h in hits)


def test_non_forecast_key_under_non_outcome_relation_blocks(tmp_project):
    outcome_project(tmp_project, relation="value")
    for gate in (outline_gate, numbers):
        code, result = gate()
        hits = found(result, RULE_PARA)
        assert code == 2 and {h["extra"]["key"] for h in hits} == {"syn.rows"}, (gate.__name__, result)


def test_non_forecast_key_in_claim_paragraph_blocks(tmp_project):
    """把基线标成非预测记录：exp.p1（主张锚 C_syn，comparison）里凡挂 E_base 的键都被拦，E_cur 的水平值不拦。"""
    root = prepared(tmp_project)
    _mark_non_forecast(root, "E_base")
    expected = {"syn.mape.baseline", "syn.mape.delta", "syn.mape.pp"}
    code, result = numbers()
    assert code == 2 and {h["extra"]["key"] for h in found(result, RULE_PARA)} == expected, result
    code, result = outline_gate()
    assert code == 2 and {h["extra"]["key"] for h in found(result, RULE_PARA)} == expected, result


def test_forecast_keys_in_claim_paragraphs_are_untouched(tmp_project):
    """没有非预测记录时两闸结果不变（夹具原样通过）。"""
    prepared(tmp_project)
    for gate in (outline_gate, numbers):
        _, result = gate()
        assert found(result, RULE_PARA) == []


def test_missing_experiments_registry_does_not_break_paper_gates(tmp_project):
    """登记表缺失归 S1 的 experiments_missing 管；S3/S5 的闸不因此变成执行错误。"""
    root = prepared(tmp_project)
    exp_path(root).unlink()
    for gate in (outline_gate, numbers):
        _, result = gate()
        assert result["execution_status"] != "error", result
