"""2F · `codex_call.schema_for_cli()`（计划 §11-4）。

2F 真调用实测（codex-cli 0.155.1，2026-09-23，`台账/codex_calls.jsonl` 里 label=2F-output-schema-probe）：
把完整的 `review_result.schema.json` 直接交给 `--output-schema`，服务端 400 `invalid_json_schema`：
"'allOf' is not permitted"。所以 CLI 只能拿去掉条件的宽 schema（strict 结构化输出：无 allOf/if/then、
每个对象 additionalProperties=false 且 required 列全属性，可选属性改为可为 null），本地仍用完整 schema 校验。

先红后绿：改动前 `--output-schema` 指向的就是完整 schema（含 allOf），`test_cli_schema_file_has_no_conditionals`
与 `test_run_call_passes_wide_schema_but_validates_full` 在旧实现上失败。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

import review_core
from core.paths import HARNESS_ROOT
from review_core.codex_call import CLI_SCHEMA_NAME, schema_for_cli

SCHEMA = HARNESS_ROOT / "assets" / "schemas" / "review_result.schema.json"
FULL = json.loads(SCHEMA.read_text(encoding="utf-8"))
FORBIDDEN = {"allOf", "if", "then", "else", "not", "dependentRequired", "dependentSchemas", "$schema", "$id"}


def _walk(node, path=()):
    if isinstance(node, dict):
        yield path, node
        for k, v in node.items():
            yield from _walk(v, path + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk(v, path + (i,))


def _valid(schema, doc) -> bool:
    return not list(Draft202012Validator(schema).iter_errors(doc))


def test_wide_schema_is_strict_mode_shaped():
    wide = schema_for_cli(FULL)
    for path, node in _walk(wide):
        assert not (FORBIDDEN & set(node)), f"{path} 还有条件/元数据关键字 {FORBIDDEN & set(node)}"
        if node.get("type") == "object" or isinstance(node.get("properties"), dict):
            props = node.get("properties") or {}
            assert node.get("additionalProperties") is False, path
            assert sorted(node.get("required") or []) == sorted(props), path
    # 原本可选的字段：顶层 reason / recommended_action、item.reason → 必填但可为 null
    assert set(wide["required"]) >= {"reason", "recommended_action"}
    assert None in wide["properties"]["recommended_action"]["enum"]
    assert "reason" in wide["properties"]["items"]["items"]["required"]


def test_schema_for_cli_does_not_mutate_input_and_is_idempotent():
    before = json.dumps(FULL, sort_keys=True)
    wide = schema_for_cli(FULL)
    assert json.dumps(FULL, sort_keys=True) == before
    assert schema_for_cli(wide) == wide


GOOD_DOCS = [
    {"verdict": "pass", "items": [{"item_id": "J1", "verdict": "pass", "issues": []}], "issues": [], "evidence_seen": ["a"]},
    {"verdict": "needs_fix", "reason": None, "recommended_action": None,
     "items": [{"item_id": "J8", "verdict": "needs_fix", "reason": None,
                "issues": [{"file": "config/method_facts.json", "line": 3, "kind": "derivation_error", "message": "x"}]}],
     "issues": [], "evidence_seen": []},
    {"verdict": "insufficient_evidence", "reason": "insufficient_research_evidence", "recommended_action": None,
     "items": [{"item_id": "J3", "verdict": "insufficient_evidence", "reason": "insufficient_research_evidence", "issues": []}],
     "issues": [], "evidence_seen": []},
    {"verdict": "pass", "reason": None, "recommended_action": "keep",
     "items": [{"item_id": "fig:fig_x", "verdict": "pass", "issues": [], "reason": None}], "issues": [], "evidence_seen": []},
]


def _fill_nulls(doc):
    """宽 schema 下模型会把可选字段显式写 null。"""
    d = json.loads(json.dumps(doc))
    d.setdefault("reason", None)
    d.setdefault("recommended_action", None)
    for it in d["items"]:
        it.setdefault("reason", None)
    return d


@pytest.mark.parametrize("doc", GOOD_DOCS)
def test_wide_schema_only_relaxes(doc):
    """完整 schema 下合法的输出（可选字段显式写 null 后）在宽 schema 下也合法。"""
    assert _valid(FULL, doc)
    filled = _fill_nulls(doc)
    assert _valid(FULL, filled)
    assert _valid(schema_for_cli(FULL), filled)


def test_conditional_constraint_is_enforced_locally_not_by_cli():
    """insufficient_evidence 却 reason=null：宽 schema 放行，完整 schema 拒绝（本地 schema_invalid 兜住）。"""
    doc = {"verdict": "insufficient_evidence", "reason": None, "recommended_action": None,
           "items": [{"item_id": "J1", "verdict": "insufficient_evidence", "reason": None, "issues": []}],
           "issues": [], "evidence_seen": []}
    assert _valid(schema_for_cli(FULL), doc)
    assert not _valid(FULL, doc)


@pytest.fixture
def proj(tmp_path, b2_fake_codex):
    root = tmp_path / "proj"
    (root / "config").mkdir(parents=True)
    (root / "config" / "paper.json").write_text(json.dumps({"journal": "TII"}), encoding="utf-8")
    return root


def test_cli_schema_file_has_no_conditionals(proj, tmp_path, b2_fake_codex):
    argv_log = tmp_path / "argv.txt"
    b2_fake_codex("pass", ARGV_LOG=argv_log)
    res = review_core.call("review", "复核\nitem_ids: J1\n", cwd=proj, schema=SCHEMA, sandbox="read-only", timeout=30)
    assert res.outcome == "ok"
    argv = argv_log.read_text(encoding="utf-8").splitlines()
    cli = Path(argv[argv.index("--output-schema") + 1])
    assert cli.name == CLI_SCHEMA_NAME and cli != SCHEMA.resolve()
    text = cli.read_text(encoding="utf-8")
    assert '"allOf"' not in text and '"if"' not in text and '"then"' not in text
    # 调用台账记的仍是完整 schema（本地校验用的那一份）
    row = json.loads((proj / "台账" / "codex_calls.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert Path(row["schema"]).name == "review_result.schema.json"


def test_run_call_passes_wide_schema_but_validates_full(proj, tmp_path, b2_fake_codex):
    """本地校验仍按完整 schema：假 Codex 顶层写 insufficient_evidence 却给 reason=null → schema_invalid。"""
    b2_fake_codex("pass", TOP_VERDICT="pass")
    ok = review_core.call("review", "复核\nitem_ids: J1\n", cwd=proj, schema=SCHEMA, sandbox="read-only", timeout=30)
    assert ok.outcome == "ok"
    from review_core import codex_call

    def bad(payload):
        # 用完整 schema 再判一次，证明 validate 看到的就是 -o 原文
        return None if _valid(FULL, payload) else "full schema rejects"

    b2_fake_codex("garbage")
    res = codex_call.run_call("review", "复核\nitem_ids: J1\n", cwd=proj, schema=SCHEMA, sandbox="read-only",
                              timeout=30, validate=bad, max_attempts=1)
    assert res.outcome == "call_failed" and res.failure.value == "schema_invalid"
