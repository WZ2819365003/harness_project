"""2A · 公共 API 冻结（切片 2 §6A-8 / §6F-30 / §7G-17）：2B–2E 只实现、不改签名。

钉住三件：`review_core`（`call` / `CallResult` / `FailureKind` / `refresh_records` / 假 Codex 约定）、
`figure_kit.manifest`（字段与 `figure_manifest.schema.json` 逐字段对齐）、假 Codex 骨架的三种模式。
改这些签名 = 改契约，先改这里、回传 fable。
"""
from __future__ import annotations

import dataclasses
import inspect
import json
import os
import subprocess
from pathlib import Path

import pytest

import review_core
from review_core import CallResult, FailureKind, call, refresh_records
from figure_kit import manifest as M
from test_schemas import SCHEMAS, check, refute


# ——————————————————————————— review_core ———————————————————————————

def test_failure_kinds_are_the_eight_of_6b9():
    assert [k.value for k in FailureKind] == [
        "timeout", "rc_nonzero", "no_output", "schema_invalid",
        "event_stream_truncated", "auth_or_quota", "image_missing", "lock_busy",
    ]
    assert FailureKind("timeout") is FailureKind.TIMEOUT and FailureKind.TIMEOUT == "timeout"


def test_call_result_fields_and_invariant():
    assert [f.name for f in dataclasses.fields(CallResult)] == [
        "outcome", "rc", "session_id", "result_path", "elapsed", "tokens", "failure", "stderr_path", "attempts",
    ]
    ok = CallResult(outcome="ok", rc=0, session_id="s", result_path=Path("r.json"), elapsed=1.5,
                    tokens=150, failure=None, stderr_path=None, attempts=1)
    assert ok.to_json()["failure"] is None and ok.to_json()["result_path"] == "r.json"
    bad = CallResult(outcome="call_failed", rc=2, session_id=None, result_path=None, elapsed=0.1,
                     tokens=None, failure=FailureKind.RC_NONZERO, stderr_path=Path("e.txt"), attempts=3)
    assert bad.to_json()["failure"] == "rc_nonzero"
    with pytest.raises(ValueError):
        CallResult(outcome="ok", rc=0, session_id=None, result_path=None, elapsed=0, tokens=None,
                   failure=FailureKind.TIMEOUT, stderr_path=None, attempts=1)
    with pytest.raises(ValueError):
        CallResult(outcome="call_failed", rc=2, session_id=None, result_path=None, elapsed=0, tokens=None,
                   failure=None, stderr_path=None, attempts=1)
    with pytest.raises(dataclasses.FrozenInstanceError):
        ok.rc = 1  # type: ignore[misc]


def test_call_signature_is_frozen_and_unimplemented():
    sig = inspect.signature(call)
    params = [(p.name, p.kind.name, p.default) for p in sig.parameters.values()]
    E = inspect.Parameter.empty
    assert params == [
        ("kind", "POSITIONAL_OR_KEYWORD", E),
        ("prompt", "POSITIONAL_OR_KEYWORD", E),
        ("cwd", "KEYWORD_ONLY", E),
        ("schema", "KEYWORD_ONLY", E),
        ("images", "KEYWORD_ONLY", ()),
        ("sandbox", "KEYWORD_ONLY", E),
        ("model", "KEYWORD_ONLY", None),
        ("effort", "KEYWORD_ONLY", "high"),
        ("timeout", "KEYWORD_ONLY", 900),
        ("resume", "KEYWORD_ONLY", None),  # fable §8-6：仅 dialog 允许
    ]
    # 2B 已交付实现（fable 授权去掉「未实现」期望；行为见 test_2b_codex_call.py）


def test_refresh_records_signature_and_stub():
    from review_core import verdict

    assert refresh_records is verdict.refresh_records
    assert [p.name for p in inspect.signature(refresh_records).parameters.values()] == ["root", "target"]
    assert refresh_records(Path("."), "review") == []


def test_fake_codex_conventions():
    assert review_core.FAKE_CODEX_ENV == "CODEX_BIN"
    assert review_core.FAKE_CODEX_MODE_ENV == "FAKE_CODEX_MODE"
    fake = review_core.FAKE_CODEX_PATH
    assert fake.is_file() and os.access(fake, os.X_OK)
    assert set(review_core.FAKE_CODEX_MODES_2A) == {"pass", "rc2", "no_output"}


# ——————————————————————————— 假 Codex 骨架 ———————————————————————————

def fake(mode: str, tmp_path: Path, **env) -> tuple[subprocess.CompletedProcess, Path]:
    out = tmp_path / f"{mode}.json"
    argv_log = tmp_path / f"{mode}.argv"
    proc = subprocess.run(
        [str(review_core.FAKE_CODEX_PATH), "exec", "--skip-git-repo-check", "-s", "read-only",
         "-C", str(tmp_path), "--json", "--output-schema", str(SCHEMAS / "review_result.schema.json"),
         "-o", str(out), "--", "请复核 J1"],
        env={**os.environ, "FAKE_CODEX_MODE": mode, "FAKE_CODEX_ARGV_LOG": str(argv_log), **env},
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30,
    )
    return proc, out


def test_fake_pass_writes_a_schema_valid_result_and_events(tmp_path):
    proc, out = fake("pass", tmp_path, FAKE_CODEX_ITEMS="J1,J8", FAKE_CODEX_EVIDENCE="config/claims.json")
    assert proc.returncode == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    check("review_result.schema.json", result)
    assert [i["item_id"] for i in result["items"]] == ["J1", "J8"]
    assert result["evidence_seen"] == ["config/claims.json"]
    events = [json.loads(line) for line in proc.stdout.splitlines()]
    assert events[0]["type"] == "thread.started" and events[0]["thread_id"]
    assert events[-1]["type"] == "turn.completed" and events[-1]["usage"]["output_tokens"] == 30
    argv = (tmp_path / "pass.argv").read_text(encoding="utf-8").splitlines()
    assert argv[0] == "exec" and argv[-2:] == ["--", "请复核 J1"]


def test_fake_rc2_fails_without_output(tmp_path):
    proc, out = fake("rc2", tmp_path)
    assert proc.returncode == 2 and not out.exists() and "rc2" in proc.stderr


def test_fake_no_output_exits_0_without_the_result_file(tmp_path):
    proc, out = fake("no_output", tmp_path)
    assert proc.returncode == 0 and not out.exists()
    assert json.loads(proc.stdout.splitlines()[-1])["type"] == "turn.completed"


def test_fake_unimplemented_modes_say_so(tmp_path):
    # 2B 补齐后（fable 授权改写）：§6B-10 的全部模式都已实现（不再退 64）；未知模式仍退 64 并说明
    for mode in review_core.FAKE_CODEX_MODES:
        proc, _ = fake(mode, tmp_path, FAKE_CODEX_SLEEP="0")
        assert proc.returncode != 64 and "未知" not in proc.stderr, mode
    proc, _ = fake("no_such_mode", tmp_path)
    assert proc.returncode == 64 and "2B" in proc.stderr


# ——————————————————————————— figure_kit.manifest ———————————————————————————

def _entry_schema() -> dict:
    doc = json.loads((SCHEMAS / "figure_manifest.schema.json").read_text(encoding="utf-8"))
    return doc["properties"]["figures"]["items"]


def _fields(cls) -> list[str]:
    return [f.name for f in dataclasses.fields(cls)]


def test_manifest_entry_fields_match_the_schema_exactly():
    item = _entry_schema()
    # 计划 §13（2F 占位图模式）：schema 加了两个**可选**字段 placeholder / placeholder_prompt，其余照旧全必填
    assert set(M.MANIFEST_ENTRY_FIELDS) == set(item["properties"])
    assert set(item["required"]) == set(M.MANIFEST_ENTRY_FIELDS) - set(M.MANIFEST_OPTIONAL_FIELDS)
    props = item["properties"]
    sub = {
        M.DataFile: props["data_files"]["items"],
        M.ScriptRef: props["script"],
        M.OutputFile: props["outputs"]["items"],
        M.SeriesEncoding: props["series"]["items"],
        M.PlotData: props["plot_data"]["items"],
        M.ArtistRecord: props["artists"]["items"],
        M.Layers: props["layers"],
    }
    for cls, schema in sub.items():
        assert set(_fields(cls)) == set(schema["properties"]), cls.__name__
        required = set(schema.get("required", []))
        optional = {f.name for f in dataclasses.fields(cls)
                    if f.default is not dataclasses.MISSING or f.default_factory is not dataclasses.MISSING}
        assert required == set(_fields(cls)) - optional, cls.__name__
    assert set(M.ARTIST_TYPES) == set(props["artists"]["items"]["properties"]["type"]["enum"])
    assert list(M.MISSING_POLICIES) == props["plot_data"]["items"]["properties"]["missing_policy"]["enum"]


def sample_entry() -> M.ManifestEntry:
    sha = "0" * 64
    return M.ManifestEntry(
        name="fig_ablation", kind="bar", spec_sha256=sha,
        data_files=(M.DataFile("evidence/data/synthetic_mape.csv", sha),),
        script=M.ScriptRef("figures/src/make_figures.py", sha),
        style_version="1.0", font_family="Times New Roman", base_font_pt=8.0,
        outputs=(M.OutputFile("figures/out/fig_ablation.pdf", sha, 3.5, 2.4, "pdf"),
                 M.OutputFile("figures/out/fig_ablation.png", sha, 3.5, 2.4, "png", 600)),
        series=(M.SeriesEncoding("proposed", "proposed", "#0072B2", None, None, "//"),),
        overrides_applied=({"key": "ylim", "value": [0, 1], "reason": "收紧 y 轴并注明"},),
        created_at="2026-09-23T12:00:00",
        plot_data=(M.PlotData("proposed", 2, "day asc", "drop", (1, 2), (0.1, None), "ratio", sha, sha),),
        artists=(M.ArtistRecord("Rectangle", "proposed", "#0072B2", 0.75, None, "//", None, None),
                 M.ArtistRecord("Text", None, "#000000", None, 8.0, None, None, None)),
        layers=M.Layers(raster_allowed=False, raster_objects=0, text_objects=12),
    )


def test_manifest_round_trips_and_validates():
    entry = sample_entry()
    doc = M.Manifest(version=1, style_version="1.0", figures=(entry,), environment={"matplotlib": "3.9"}).to_json()
    check("figure_manifest.schema.json", doc)
    assert M.Manifest.from_json(doc).figures[0] == entry
    broken = json.loads(json.dumps(doc))
    del broken["figures"][0]["artists"]
    refute("figure_manifest.schema.json", broken)
