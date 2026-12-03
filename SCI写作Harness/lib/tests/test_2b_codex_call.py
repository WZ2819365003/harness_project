"""2B · Codex 调用核心（切片 2 §3B / §6B-9 / §6B-10 / §7B-4 / §8-6；用例 10）。

全部走假 Codex（`b2_fake_codex`）：每种假模式 → 正确的 `FailureKind` 与 attempt 次数；
进程组清理（孙进程/超时）后无残留；每次 attempt 独立目录；记账一行一调用；预算；resume 只给 dialog。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

import review_core
from review_core import CallResult, FailureKind, codex_call
from core.paths import HARNESS_ROOT

SCHEMA = HARNESS_ROOT / "assets" / "schemas" / "review_result.schema.json"
PROMPT = "请独立复核。\nitem_ids: J1\n"


@pytest.fixture
def proj(tmp_path, b2_fake_codex):
    root = tmp_path / "proj"
    (root / "config").mkdir(parents=True)
    (root / "config" / "paper.json").write_text(json.dumps({"journal": "TII"}), encoding="utf-8")
    return root


def invoke(proj: Path, *, kind="review", prompt=PROMPT, sandbox="read-only", timeout=30, **kw) -> CallResult:
    return review_core.call(kind, prompt, cwd=proj, schema=SCHEMA, sandbox=sandbox, timeout=timeout, **kw)


def ledger(proj: Path) -> list[dict]:
    p = proj / "台账" / "codex_calls.jsonl"
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def counter(tmp_path: Path) -> Path:
    return tmp_path / "count.txt"


def invocations(tmp_path: Path) -> int:
    f = counter(tmp_path)
    return int(f.read_text().strip()) if f.exists() else 0


def pid_gone(pid: int, wait_s: float = 3.0) -> bool:
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


# ——————————————————————————— 成功路径与命令形状 ———————————————————————————

def test_pass_is_ok_and_records_one_ledger_line(proj, tmp_path, b2_fake_codex):
    argv_log, stdin_log = tmp_path / "argv.txt", tmp_path / "stdin.txt"
    b2_fake_codex("pass", ARGV_LOG=argv_log, STDIN_LOG=stdin_log, SESSION="sess-abc")
    res = invoke(proj)
    assert res.outcome == "ok" and res.failure is None and res.rc == 0 and res.attempts == 1
    assert res.session_id == "sess-abc" and res.tokens == 150
    # 每次 attempt 独立目录：台账/codex/<call_id>/attempt_1/{work/,result.json,events.jsonl,stderr.txt}
    att = res.result_path.parent
    assert att.name == "attempt_1" and att.parent.parent == proj / "台账" / "codex"
    assert {p.name for p in att.iterdir()} >= {"work", "result.json", "events.jsonl", "stderr.txt"}
    assert json.loads(res.result_path.read_text(encoding="utf-8"))["verdict"] == "pass"
    # stdin 必须到 EOF（没关的话假 Codex 的 cat 会挂住直到超时）
    assert stdin_log.read_text() == ""
    argv = argv_log.read_text(encoding="utf-8").splitlines()
    assert argv[:2] == ["exec", "--skip-git-repo-check"]
    assert argv[argv.index("-s") + 1] == "read-only"
    assert Path(argv[argv.index("-C") + 1]) == proj.resolve()
    assert argv[argv.index("-m") + 1] == "gpt-6-astra"
    assert 'model_reasoning_effort="high"' in argv and "--json" in argv
    # 2F（计划 §11-4）：CLI 拿的是调用目录里的宽 schema（strict 结构化输出不收 allOf/if/then），
    # 内容 = schema_for_cli(完整 schema)；本地校验仍用完整 schema（见 test_2f_schema_for_cli.py）
    from review_core.codex_call import CLI_SCHEMA_NAME, schema_for_cli
    cli = Path(argv[argv.index("--output-schema") + 1])
    assert cli == att.parent / CLI_SCHEMA_NAME
    assert json.loads(cli.read_text(encoding="utf-8")) == schema_for_cli(json.loads(SCHEMA.read_text(encoding="utf-8")))
    assert Path(argv[argv.index("-o") + 1]) == res.result_path
    assert argv[argv.index("--") + 1] == "请独立复核。"          # 多行提示词：日志按行拆开
    rows = ledger(proj)
    assert len(rows) == 1
    row = rows[0]
    assert row["kind"] == "review" and row["outcome"] == "ok" and row["attempts"] == 1
    assert row["session_id"] == "sess-abc" and row["tokens"] == 150 and row["model"] == "gpt-6-astra"
    assert row["result_path"].startswith("台账/codex/") and len(row["attempt_log"]) == 1
    assert (att.parent / "prompt.txt").read_text(encoding="utf-8") == PROMPT


def test_prompt_is_passed_verbatim_after_double_dash(proj, tmp_path, b2_fake_codex):
    argv_log = tmp_path / "argv.txt"
    b2_fake_codex("pass", ARGV_LOG=argv_log)
    invoke(proj, prompt="单行提示词 -o 不是参数")
    argv = argv_log.read_text(encoding="utf-8").splitlines()
    assert argv[-2:] == ["--", "单行提示词 -o 不是参数"]


# ——————————————————————————— 失败分类与重试（§6B-9 / 用例 10）———————————————————————————

FAILURES = [
    # mode,          FailureKind,                          attempts, rc
    ("rc2",          FailureKind.RC_NONZERO,               3,        2),
    ("no_output",    FailureKind.NO_OUTPUT,                3,        0),
    ("garbage",      FailureKind.SCHEMA_INVALID,           3,        0),
    ("negative_rc",  FailureKind.RC_NONZERO,               3,        -15),
    ("stale_output", FailureKind.NO_OUTPUT,                3,        0),
    ("bad_events",   FailureKind.EVENT_STREAM_TRUNCATED,   3,        0),
    ("lock_busy",    FailureKind.LOCK_BUSY,                3,        1),
    ("turn_failed",  FailureKind.RC_NONZERO,               3,        1),
    ("quota",        FailureKind.AUTH_OR_QUOTA,            1,        1),   # 重试不会变好：不重试
]


@pytest.mark.parametrize("mode,kind,attempts,rc", FAILURES, ids=[f[0] for f in FAILURES])
def test_fake_modes_map_to_failure_kinds(proj, tmp_path, b2_fake_codex, mode, kind, attempts, rc):
    b2_fake_codex(mode, COUNTER=counter(tmp_path))
    res = invoke(proj)
    assert res.outcome == "call_failed"
    assert res.failure is kind, res
    assert res.attempts == attempts and invocations(tmp_path) == attempts
    assert res.rc == rc
    call_dir = proj / "台账" / "codex" / ledger(proj)[0]["call_id"]
    assert sorted(p.name for p in call_dir.glob("attempt_*")) == [f"attempt_{n}" for n in range(1, attempts + 1)]
    row = ledger(proj)[0]
    assert row["outcome"] == "call_failed" and row["failure"] == kind.value
    assert [a["failure"] for a in row["attempt_log"]] == [kind.value] * attempts
    assert all(a["detail"] for a in row["attempt_log"])


def test_bin_false_is_call_failed_and_stops_after_two_retries(proj, monkeypatch):
    """用例 10：`CODEX_BIN=/bin/false` → call_failed、rc≠0、不写 pass；重试 2 次后停。"""
    monkeypatch.setenv("CODEX_BIN", "/usr/bin/false" if Path("/usr/bin/false").exists() else "/bin/false")
    res = invoke(proj)
    assert res.outcome == "call_failed" and res.failure is FailureKind.RC_NONZERO
    assert res.rc != 0 and res.attempts == 3 and res.result_path is None


def test_retry_then_success_counts_all_attempts(proj, tmp_path, b2_fake_codex):
    b2_fake_codex("rc2", COUNTER=counter(tmp_path), SWITCH_AT=3, MODE_AFTER="pass")
    res = invoke(proj)
    assert res.outcome == "ok" and res.attempts == 3 and invocations(tmp_path) == 3
    assert res.result_path.parent.name == "attempt_3"
    assert [a["failure"] for a in ledger(proj)[0]["attempt_log"]] == ["rc_nonzero", "rc_nonzero", None]


def test_validate_hook_failure_is_schema_invalid_and_retried(proj, tmp_path, b2_fake_codex):
    b2_fake_codex("pass", COUNTER=counter(tmp_path))
    res = codex_call.run_call("review", PROMPT, cwd=proj, schema=SCHEMA, sandbox="read-only", timeout=30,
                              validate=lambda payload: "请求项缺 J8")
    assert res.failure is FailureKind.SCHEMA_INVALID and res.attempts == 3
    assert "请求项缺 J8" in ledger(proj)[0]["attempt_log"][0]["detail"]


def test_run_call_records_label_and_fingerprint(proj, b2_fake_codex):
    res = codex_call.run_call("review", PROMPT, cwd=proj, schema=SCHEMA, sandbox="read-only", timeout=30,
                              label="preflight_J1_x", fingerprint="f" * 64)
    assert res.outcome == "ok"
    row = ledger(proj)[0]
    assert row["label"] == "preflight_J1_x" and row["fingerprint"] == "f" * 64


# ——————————————————————————— 超时与进程组清理 ———————————————————————————

def test_timeout_kills_the_process_group_and_retries(proj, tmp_path, b2_fake_codex):
    pid_file = tmp_path / "child.pid"
    b2_fake_codex("timeout", COUNTER=counter(tmp_path), CHILD_PID_FILE=pid_file)
    t0 = time.monotonic()
    res = invoke(proj, timeout=1)
    assert res.outcome == "call_failed" and res.failure is FailureKind.TIMEOUT
    assert res.attempts == 3 and invocations(tmp_path) == 3
    assert time.monotonic() - t0 < 20
    assert pid_gone(int(pid_file.read_text().strip())), "超时后进程组里的 sleep 还活着"


def test_timeout_escalates_to_sigkill_when_term_is_ignored(proj, tmp_path, b2_fake_codex):
    pid_file = tmp_path / "child.pid"
    b2_fake_codex("timeout", IGNORE_TERM=1, CHILD_PID_FILE=pid_file)
    res = codex_call.run_call("review", PROMPT, cwd=proj, schema=SCHEMA, sandbox="read-only",
                              timeout=1, max_attempts=1)
    assert res.failure is FailureKind.TIMEOUT and res.attempts == 1
    assert pid_gone(int(pid_file.read_text().strip())), "忽略 SIGTERM 的进程没被 SIGKILL 掉"


@pytest.mark.parametrize("ignore_term", [0, 1])
def test_child_process_leftovers_are_reaped(proj, tmp_path, b2_fake_codex, ignore_term):
    """§6B-10 `child_process`：主进程正常退出、留下孙进程 → 调用返回后**无残留进程**。"""
    pid_file = tmp_path / "child.pid"
    b2_fake_codex("child_process", CHILD_PID_FILE=pid_file, IGNORE_TERM=ignore_term)
    res = invoke(proj)
    assert res.outcome == "ok" and res.attempts == 1
    assert pid_gone(int(pid_file.read_text().strip()), wait_s=1.0), "孙进程活过了 call()"
    assert ledger(proj)[0]["attempt_log"][0]["orphans_killed"] is True


# ——————————————————————————— 图片（调用前拦）———————————————————————————

def _png(path: Path) -> Path:
    from PIL import Image

    Image.new("RGB", (8, 8), (255, 0, 0)).save(path)
    return path


def test_missing_image_is_caught_before_launch(proj, tmp_path, b2_fake_codex):
    b2_fake_codex("missing_image", COUNTER=counter(tmp_path))
    res = invoke(proj, images=[tmp_path / "nope.png"])
    assert res.failure is FailureKind.IMAGE_MISSING and res.attempts == 0 and res.rc is None
    assert invocations(tmp_path) == 0, "缺图应在起进程前就拦下"
    assert ledger(proj)[0]["attempts"] == 0


def test_undecodable_image_is_image_missing(proj, tmp_path, b2_fake_codex):
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"\x89PNG\r\n\x1a\n" + b"garbage" * 10)
    b2_fake_codex("pass", COUNTER=counter(tmp_path))
    res = invoke(proj, images=[bad])
    assert res.failure is FailureKind.IMAGE_MISSING and invocations(tmp_path) == 0


def test_valid_image_is_attached_with_dash_i(proj, tmp_path, b2_fake_codex):
    img = _png(tmp_path / "fig.png")
    argv_log = tmp_path / "argv.txt"
    b2_fake_codex("missing_image", ARGV_LOG=argv_log)
    res = invoke(proj, images=[img])
    assert res.outcome == "ok"
    argv = argv_log.read_text(encoding="utf-8").splitlines()
    assert argv[argv.index("-i") + 1] == str(img.resolve())


# ——————————————————————————— resume 只给 dialog（§8-6）与同 session 串行（§7B-4）———————————————————————————

@pytest.mark.parametrize("kind,sandbox", [("review", "read-only"), ("draw", "workspace-write")])
def test_resume_is_refused_for_review_and_draw(proj, kind, sandbox):
    with pytest.raises(ValueError, match="resume"):
        invoke(proj, kind=kind, sandbox=sandbox, resume="sess-1")
    assert not (proj / "台账" / "codex_calls.jsonl").exists()


def test_review_must_be_read_only(proj):
    with pytest.raises(ValueError, match="read-only"):
        invoke(proj, sandbox="workspace-write")


def test_dialog_resume_command_shape(proj, tmp_path, b2_fake_codex):
    argv_log = tmp_path / "argv.txt"
    b2_fake_codex("pass", ARGV_LOG=argv_log)
    res = invoke(proj, kind="dialog", resume="sess-777")
    assert res.outcome == "ok" and res.session_id == "sess-777"
    argv = argv_log.read_text(encoding="utf-8").splitlines()
    assert argv[:3] == ["exec", "resume", "--skip-git-repo-check"]
    assert 'sandbox_mode="read-only"' in argv and "-C" not in argv and "-s" not in argv
    dd = argv.index("--")
    assert argv[dd + 1] == "sess-777"


def test_same_session_is_serialized(proj, tmp_path, b2_fake_codex):
    reg = proj / "台账" / "codex" / "active.json"
    reg.parent.mkdir(parents=True)
    reg.write_text(json.dumps({"calls": {"other": {"pid": os.getpid(), "session": "sess-9", "kind": "dialog"}}}),
                   encoding="utf-8")
    b2_fake_codex("pass", COUNTER=counter(tmp_path))
    res = invoke(proj, kind="dialog", resume="sess-9")
    assert res.failure is FailureKind.LOCK_BUSY and res.attempts == 0 and invocations(tmp_path) == 0
    # 别的 session 不受影响；登记里死掉的进程被清理
    ok = invoke(proj, kind="dialog", resume="sess-10")
    assert ok.outcome == "ok"


def test_stale_registration_of_dead_process_does_not_block(proj, tmp_path, b2_fake_codex):
    reg = proj / "台账" / "codex" / "active.json"
    reg.parent.mkdir(parents=True)
    reg.write_text(json.dumps({"calls": {"old": {"pid": 999999, "session": "sess-9", "kind": "dialog"}}}),
                   encoding="utf-8")
    res = invoke(proj, kind="dialog", resume="sess-9")
    assert res.outcome == "ok"
    assert json.loads(reg.read_text(encoding="utf-8"))["calls"] == {}


# ——————————————————————————— 预算（§6B-9）———————————————————————————

def set_budget(proj: Path, **budget) -> None:
    f = proj / "config" / "paper.json"
    doc = json.loads(f.read_text(encoding="utf-8"))
    doc["codex_budget"] = budget
    f.write_text(json.dumps(doc), encoding="utf-8")


def test_budget_max_calls_refuses_new_calls(proj, tmp_path, b2_fake_codex):
    set_budget(proj, max_calls=2)
    b2_fake_codex("pass", COUNTER=counter(tmp_path))
    assert invoke(proj).outcome == "ok"
    assert invoke(proj).outcome == "ok"
    with pytest.raises(review_core.BudgetExhausted, match="max_calls=2"):
        invoke(proj)
    assert invocations(tmp_path) == 2 and len(ledger(proj)) == 2


def test_budget_counts_retries_and_stops_retrying(proj, tmp_path, b2_fake_codex):
    set_budget(proj, max_calls=2)
    b2_fake_codex("rc2", COUNTER=counter(tmp_path))
    res = invoke(proj)
    assert res.failure is FailureKind.RC_NONZERO and res.attempts == 2 and invocations(tmp_path) == 2


def test_budget_max_tokens(proj, b2_fake_codex):
    set_budget(proj, max_tokens=150)
    assert invoke(proj).tokens == 150
    with pytest.raises(review_core.BudgetExhausted, match="max_tokens=150"):
        invoke(proj)


def test_bad_budget_config_is_an_error(proj, b2_fake_codex):
    set_budget(proj, max_calls="lots")
    with pytest.raises(ValueError, match="max_calls"):
        invoke(proj)


# ——————————————————————————— 不调真 Codex ———————————————————————————

def test_refuses_real_codex_under_pytest(proj, monkeypatch):
    monkeypatch.delenv("CODEX_BIN", raising=False)
    with pytest.raises(review_core.CodexUnavailable, match="CODEX_BIN"):
        invoke(proj)


def test_every_declared_fake_mode_is_implemented():
    """`review_core.FAKE_CODEX_MODES` 与假脚本的 case 分支一一对应（§6B-10 的模式全在）。"""
    text = review_core.FAKE_CODEX_PATH.read_text(encoding="utf-8")
    for mode in review_core.FAKE_CODEX_MODES:
        assert f"\n  {mode})" in text or f"\n  {mode}|" in text or f"|{mode})" in text, mode
    assert set(review_core.FAKE_CODEX_MODES_2A) <= set(review_core.FAKE_CODEX_MODES)
    required = {"needs_fix", "garbage", "timeout", "negative_rc", "stale_output", "child_process",
                "bad_events", "missing_image", "lock_busy", "quota"}
    assert required <= set(review_core.FAKE_CODEX_MODES)
