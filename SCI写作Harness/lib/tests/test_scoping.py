"""S0 立项闸 `check_scoping.py`（计划 §3.9，用例 2a-1/2a-4/2a-5）。

立项**不查证据外键**：`real_t1` 的 `C_bad_dangling` 指着一个不存在的键，这一步照样放行——
台账是 S1 的产物，S0 这会儿无从查起。那条悬空引用由 S2.5 判 `dangling_evidence_key`
（见 `test_research_readiness.py`）。用例 2a 要的正是「立项放行、准入阻断」这一前一后两个结论。
"""
from __future__ import annotations

import io
import json

import pytest

from core.protocol import gate_main

import scripts.check_scoping as check_scoping


def call(target: str = "review") -> tuple[int, dict]:
    buf = io.StringIO()
    code = gate_main(check_scoping.main, ["--target", target, "--json"], stream=buf)
    return code, json.loads(buf.getvalue())


def rules(payload: dict) -> list[str]:
    return [f["rule"] for f in payload["findings"]]


def write(root, rel: str, doc) -> None:
    (root / rel).write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def read(root, rel: str):
    return json.loads((root / rel).read_text(encoding="utf-8"))


# ——————————————————————————— 正向（用例 2a-1）———————————————————————————

@pytest.mark.parametrize("target", ["review", "submission"])
def test_real_t1_passes_scoping_with_only_the_uncalibrated_warning(tmp_project, target):
    """2a-1：候选证据键悬空**不影响立项**；唯一的命中是画像未校准的 warn。

    映射表 2a-1 写的是「0/0；无 finding」，那是 D1 定 `profile_uncalibrated` 之前的写法。
    `assets/journals/TII/regular_paper/initial.json` 现在是 `calibrated:false`（页数/字数还是
    占位值），按计划 §7 的规则表就该记 warn → 退 1。**两目标都 1**（warn 不分目标）。
    """
    tmp_project("real_t1")
    code, payload = call(target)
    assert rules(payload) == ["profile_uncalibrated"]
    assert code == 1
    assert payload["execution_status"] == "ok"
    # warn 不影响投稿资格：block/gap/error 才影响（协议 §1.1）
    assert payload["publication_eligible"] is True


def test_scoping_does_not_check_evidence_foreign_keys(tmp_project):
    """夹具里有 `C_bad_dangling` → `t1.nope`；立项闸不得因此报任何 block。"""
    root = tmp_project("real_t1")
    assert any(c["claim_id"] == "C_bad_dangling" for c in read(root, "config/claims.json")["claims"])
    _, payload = call()
    assert [f for f in payload["findings"] if f["severity"] == "block"] == []


def test_synthetic_passes_scoping(tmp_project):
    tmp_project("synthetic")
    code, payload = call()
    assert rules(payload) == ["profile_uncalibrated"] and code == 1


def test_empty_claims_still_passes_scoping(tmp_project):
    """空主张表在**立项**阶段是合法的（候选还没定）。真正的拦截在 S2.5。"""
    root = tmp_project("real_t1")
    write(root, "config/claims.json", {"version": 1, "claims": []})
    code, payload = call()
    assert rules(payload) == ["profile_uncalibrated"] and code == 1


# ——————————————————————————— 画像（用例 2a-4）———————————————————————————

def test_unknown_journal_blocks(tmp_project):
    root = tmp_project("real_t1")
    paper = read(root, "config/paper.json")
    paper["journal"] = "NOPE"
    write(root, "config/paper.json", paper)
    code, payload = call()
    assert "missing_journal_profile" in rules(payload) and code == 2


@pytest.mark.parametrize("field", ["journal", "article_type", "stage"])
def test_missing_paper_field_blocks(tmp_project, field):
    root = tmp_project("real_t1")
    paper = read(root, "config/paper.json")
    del paper[field]
    write(root, "config/paper.json", paper)
    code, payload = call()
    assert rules(payload) == ["missing_journal_profile"] and code == 2


@pytest.mark.parametrize("target", ["review", "submission"])
def test_missing_profile_blocks_both_targets(tmp_project, target):
    root = tmp_project("real_t1")
    paper = read(root, "config/paper.json")
    paper["stage"] = "revision"          # assets/journals/TII/regular_paper/revision.json 不存在
    write(root, "config/paper.json", paper)
    code, _ = call(target)
    assert code == 2


# ——————————————————————————— 主张表结构 ———————————————————————————

def test_invalid_claims_schema_blocks(tmp_project):
    root = tmp_project("real_t1")
    claims = read(root, "config/claims.json")
    claims["claims"][0]["claim_type"] = "opinion"      # 不在枚举里
    write(root, "config/claims.json", claims)
    code, payload = call()
    assert "invalid_claims_schema" in rules(payload) and code == 2


def test_claim_without_required_scopes_blocks(tmp_project):
    """没有 `required_verification_scopes` 就没法判「证据够不够格」——结构层就要拦住。"""
    root = tmp_project("real_t1")
    claims = read(root, "config/claims.json")
    del claims["claims"][0]["required_verification_scopes"]
    write(root, "config/claims.json", claims)
    code, payload = call()
    assert "invalid_claims_schema" in rules(payload) and code == 2


# ——————————————————————————— 输入登记（用例 2a-5）———————————————————————————

@pytest.mark.parametrize("field", ["path", "source", "purpose"])
def test_input_item_missing_field_blocks(tmp_project, field):
    root = tmp_project("real_t1")
    reg = read(root, "inputs/登记表.json")
    del reg["items"][0][field]
    write(root, "inputs/登记表.json", reg)
    code, payload = call()
    assert "invalid_inputs_registry" in rules(payload) and code == 2
    hit = next(f for f in payload["findings"] if f["rule"] == "invalid_inputs_registry")
    assert hit["extra"]["missing"] == [field]


def test_registry_without_items_blocks(tmp_project):
    root = tmp_project("real_t1")
    write(root, "inputs/登记表.json", {"version": 1})
    code, payload = call()
    assert "invalid_inputs_registry" in rules(payload) and code == 2


def test_empty_registry_is_allowed(tmp_project):
    """空登记表合法（还没导素材）；登记了却缺来源/用途才是问题。"""
    root = tmp_project("real_t1")
    write(root, "inputs/登记表.json", {"version": 1, "items": []})
    code, payload = call()
    assert rules(payload) == ["profile_uncalibrated"] and code == 1
