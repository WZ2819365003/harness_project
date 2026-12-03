"""2G · 真 Codex 画图暴露的 `codex_call` 缺陷：`schema=None` 的调用（`kind="draw"`）结果被当 JSON 解析。

2G 第一次真跑 `draw_figures.py --go`（`台账/codex/20260923T143222-draw-c2fe12af`）：Codex 三次尝试都写好了脚本与
产物，最终消息是一段自报文字（没有 `--output-schema` 时 Codex 的 `-o` 就是自由文本），`_classify` 却一律
`json.loads` → `schema_invalid` → 重试 3 次、1.14M token 全部作废。假 Codex 只会写 JSON，所以 2B/2C 的测试没抓到。

口径（修复后）：**有 schema 或有 validate 钩子** → 结果必须是 JSON 并过校验（review 调用不变）；
**两者都没有**（画图）→ 结果只要求非空（沿用 no_output / stale_output 判定），内容不解析——画图的放行真源是
控制器复现与 manifest（`draw_figures.finalize`），不是 Codex 自报。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import review_core
from review_core.codex_call import FailureKind

SCHEMA = Path(review_core.__file__).resolve().parents[2] / "assets" / "schemas" / "review_result.schema.json"


@pytest.fixture
def proj(tmp_path, b2_fake_codex):
    root = tmp_path / "proj"
    (root / "config").mkdir(parents=True)
    (root / "config" / "paper.json").write_text(json.dumps({"journal": "TII"}), encoding="utf-8")
    return root


def test_draw_call_with_free_text_result_is_ok(proj, b2_fake_codex):
    """假 Codex `garbage` 模式写的是非 JSON 文本、事件流完整 → schema=None 的画图调用应为 ok（一次尝试）。"""
    b2_fake_codex("garbage")
    res = review_core.call("draw", "画图", cwd=proj, schema=None, sandbox="workspace-write", timeout=30)
    assert res.outcome == "ok", res
    assert res.attempts == 1 and res.failure is None


def test_review_call_with_free_text_result_is_still_schema_invalid(proj, b2_fake_codex):
    """反例：有 schema 的复核调用，非 JSON 结果照旧 schema_invalid（重试到 3 次）。"""
    b2_fake_codex("garbage")
    res = review_core.call("review", "复核\nitem_ids: J1\n", cwd=proj, schema=SCHEMA, sandbox="read-only", timeout=30)
    assert res.outcome == "call_failed" and res.failure is FailureKind.SCHEMA_INVALID and res.attempts == 3


def test_validate_hook_without_schema_still_requires_json(proj, b2_fake_codex):
    """有 validate 钩子（调用方要解析结果）→ 仍要求 JSON。"""
    from review_core import codex_call

    b2_fake_codex("garbage")
    res = codex_call.run_call("draw", "画图", cwd=proj, schema=None, sandbox="workspace-write", timeout=30,
                              validate=lambda payload: None, max_attempts=1)
    assert res.outcome == "call_failed" and res.failure is FailureKind.SCHEMA_INVALID


@pytest.mark.parametrize("mode,kind", [("no_output", FailureKind.NO_OUTPUT), ("stale_output", FailureKind.NO_OUTPUT)])
def test_draw_call_still_needs_a_fresh_result_file(proj, b2_fake_codex, mode, kind):
    b2_fake_codex(mode)
    res = review_core.call("draw", "画图", cwd=proj, schema=None, sandbox="workspace-write", timeout=30)
    assert res.outcome == "call_failed" and res.failure is kind
