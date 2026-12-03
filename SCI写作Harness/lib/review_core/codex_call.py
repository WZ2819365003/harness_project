"""Codex 调用核心：`codex exec` 的唯一入口（设计稿 §2.1；切片 2 §3B / §6B-9 / §7B-4 / §8-6）。

`review_core.call()`（签名冻结）转发到这里的 `call()`；需要带输入指纹、结果语义校验的调用方
（`review_judgment`）用 `run_call()`，多出来的参数只影响记账与校验，不改调用行为。

一次 `call()` = 至多 `MAX_ATTEMPTS`（1 + 重试 2）次 attempt，每次都是**全新**的一套：

```
台账/codex/<call_id>/prompt.txt
台账/codex/<call_id>/attempt_<n>/{work/, result.json, events.jsonl, stderr.txt}
```

- 进程：`Popen(start_new_session=True)`，`stdin=DEVNULL`（不关 stdin 真 Codex 会挂到超时），
  stdout/stderr 直接落文件（不走管道：孙进程继承了管道就会让读端等到天荒地老）。
- 超时：`SIGTERM` 整个进程组 → 等 `TERM_GRACE_S`（5 s）→ `SIGKILL` → `wait()` 回收；
  **正常退出后也扫一遍进程组**，把留下的孙进程清掉（被杀的孤儿会一直占着会话锁，
  下一次就是「already has an active writer」）。回收完才允许重试。
- 失败分类（`FailureKind`，与学术结论无关），判定顺序：
  `timeout` → `lock_busy`（stderr/错误事件含 already has an active writer）→ `auth_or_quota`
  （out of credits / quota / 未登录…）→ `rc_nonzero`（退出码 ≠ 0，含负码）→
  `event_stream_truncated`（事件流末行坏、没有终态事件、或终态不是 `turn.completed`）→
  `no_output`（`-o` 文件缺、空、或 mtime 早于本次 attempt = 陈旧输出）→
  `schema_invalid`（不是 JSON、不过 `--output-schema`、或调用方的语义校验不过）。
  `image_missing` 在起进程前由 PIL 解码校验拦下（attempts=0）。
- 重试：只对 `call_failed`，至多 2 次；`auth_or_quota`、`image_missing` **不重试**（重试不会变好，
  只会再烧一次额度）；`lock_busy` 重试前等 `RETRY_BACKOFF_S`。
- `resume` 只给 `dialog`（复核与画图一律新会话，§8-6）；同一 session id 串行——
  `台账/codex/active.json` 在 `台账/.lock` 内登记活动调用，撞上 → `lock_busy`，不起进程。
- 预算：`config/paper.json.codex_budget{max_calls, max_tokens}`；次数按**实际起过的 codex 进程**
  （含重试）计，token 按事件流 usage（input + output）计，进行中的调用各记 1 次。
  用完 → 第一次 attempt 前抛 `BudgetExhausted`（不起进程、不记账、不写记录：保留待核）；
  重试途中用完 → 停止重试，返回最后一次失败。未配置预算 = 不限。
- 记账：`台账/codex_calls.jsonl` 每次 `call()` 一行（锁内追加）：调用类型、输入指纹、session id、
  模型、耗时、退出码、结果文件、token、逐 attempt 明细。路径一律相对项目根。

`CODEX_BIN` 覆盖可执行文件（测试指向假 Codex）；在 pytest 里没设 `CODEX_BIN` 直接拒绝——测试
永远不调真 Codex。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Sequence

from core import paths, store

from review_core import CallResult, FailureKind
from review_core import schemas as _schemas

__all__ = [
    "DEFAULT_MODEL",
    "MAX_ATTEMPTS",
    "TERM_GRACE_S",
    "RETRY_BACKOFF_S",
    "NON_RETRYABLE",
    "CodexCallError",
    "CodexUnavailable",
    "BudgetExhausted",
    "Budget",
    "call",
    "run_call",
    "read_budget",
    "codex_dir",
    "calls_ledger_path",
    "active_registry_path",
    "schema_for_cli",
    "CLI_SCHEMA_NAME",
]

DEFAULT_MODEL = "gpt-6-astra"
#: 1 次 + 重试 2 次（§3B「重试 ≤2，只对 call_failed」）。
MAX_ATTEMPTS = 3
#: 超时后 SIGTERM 与 SIGKILL 之间的宽限（§6B-9：5 s）。测试可调小。
TERM_GRACE_S = 5.0
#: 正常退出后清孙进程时，SIGKILL 之后最多等多久看进程组清空。
REAP_WAIT_S = 2.0
#: `lock_busy` 之后等多久再试（另一个写者多半马上就放锁）。测试可调成 0。
RETRY_BACKOFF_S = 2.0
#: 重试也不会变好的失败：不重试。
NON_RETRYABLE = frozenset({FailureKind.AUTH_OR_QUOTA, FailureKind.IMAGE_MISSING})

TERMINAL_EVENTS = ("turn.completed", "turn.failed", "error")
LOCK_BUSY_RE = re.compile(r"already has an active writer", re.I)
AUTH_OR_QUOTA_RE = re.compile(
    r"out of credits|insufficient[_ ]quota|exceeded your current quota|quota exceeded|"
    r"usage limit|not logged in|codex login|401 unauthorized|unauthorized|invalid api key|"
    r"authentication (?:failed|required)",
    re.I,
)

KINDS = ("review", "draw", "dialog")
SANDBOXES = ("read-only", "workspace-write")


class CodexCallError(RuntimeError):
    """调用器自身无法进行（不是一次 `call_failed`）。"""


class CodexUnavailable(CodexCallError):
    """codex 可执行文件找不到 / 起不来，或测试里没设 `CODEX_BIN`。"""


class BudgetExhausted(CodexCallError):
    """`codex_budget` 用完：拒绝新调用，保留待核（review_judgment 记 gap `review_budget_exhausted`）。"""

    def __init__(self, message: str, budget: "Budget") -> None:
        super().__init__(message)
        self.budget = budget


# ——————————————————————————— 路径 ———————————————————————————

def codex_dir(root: Path) -> Path:
    return paths.project_paths(root)["ledger_dir"] / "codex"


def calls_ledger_path(root: Path) -> Path:
    return paths.project_paths(root)["ledger_dir"] / "codex_calls.jsonl"


def active_registry_path(root: Path) -> Path:
    return codex_dir(root) / "active.json"


def _rel(p: Path | None, root: Path) -> str | None:
    if p is None:
        return None
    try:
        return Path(p).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return str(p)


def _now() -> str:
    return datetime.now().isoformat(timespec="microseconds")


# ——————————————————————————— 预算 ———————————————————————————

@dataclass(frozen=True)
class Budget:
    max_calls: int | None
    max_tokens: int | None
    used_calls: int
    used_tokens: int
    active: int = 0

    def exhausted_reason(self) -> str | None:
        calls = self.used_calls + self.active
        if self.max_calls is not None and calls >= self.max_calls:
            return (f"Codex 调用次数预算已用完：已起 {self.used_calls} 次"
                    f"{f' + 进行中 {self.active} 次' if self.active else ''} ≥ max_calls={self.max_calls}")
        if self.max_tokens is not None and self.used_tokens >= self.max_tokens:
            return f"Codex token 预算已用完：已用 {self.used_tokens} ≥ max_tokens={self.max_tokens}"
        return None

    def to_json(self) -> dict[str, Any]:
        return {"max_calls": self.max_calls, "max_tokens": self.max_tokens,
                "used_calls": self.used_calls, "used_tokens": self.used_tokens, "active": self.active}


def _limit(value: Any, name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"config/paper.json 的 codex_budget.{name} 必须是非负整数，实际 {value!r}")
    return value


def read_budget(root: Path, *, active: int = 0, extra_tokens: int = 0) -> Budget:
    """读预算上限（`config/paper.json.codex_budget`）与已用量（`台账/codex_calls.jsonl`）。"""
    paper_f = paths.project_paths(root)["config"] / "paper.json"
    limits: dict[str, Any] = {}
    if paper_f.is_file():
        try:
            paper = json.loads(paper_f.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise CodexCallError(f"{paper_f} 不是合法 JSON，读不出 codex_budget（{exc}）") from exc
        limits = paper.get("codex_budget") or {}
        if not isinstance(limits, dict):
            raise ValueError("config/paper.json 的 codex_budget 必须是对象 {max_calls, max_tokens}")
    used_calls, used_tokens = 0, int(extra_tokens)
    ledger = calls_ledger_path(root)
    if ledger.is_file():
        for n, line in enumerate(ledger.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise CodexCallError(
                    f"{ledger} 第 {n} 行不是合法 JSON：预算用量算不清就不许再调（{exc}）"
                ) from exc
            used_calls += int(row.get("attempts") or 0)
            used_tokens += int(row.get("tokens") or 0)
    return Budget(
        max_calls=_limit(limits.get("max_calls"), "max_calls"),
        max_tokens=_limit(limits.get("max_tokens"), "max_tokens"),
        used_calls=used_calls,
        used_tokens=used_tokens,
        active=active,
    )


# ——————————————————————————— 活动调用登记（同 session 串行）———————————————————————————

def _pid_alive(pid: Any) -> bool:
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (TypeError, ValueError):
        return False
    return True


def _live_active(doc: Any) -> dict[str, dict[str, Any]]:
    calls = (doc or {}).get("calls") if isinstance(doc, dict) else None
    if not isinstance(calls, dict):
        return {}
    return {cid: e for cid, e in calls.items() if isinstance(e, dict) and _pid_alive(e.get("pid"))}


def _register(root: Path, call_id: str, entry: dict[str, Any]) -> None:
    def fn(doc: Any) -> dict[str, Any]:
        calls = _live_active(doc)
        calls[call_id] = entry
        return {"calls": calls}

    store.locked_update(active_registry_path(root), fn, root=root, default={"calls": {}})


def _unregister(root: Path, call_id: str) -> None:
    def fn(doc: Any) -> dict[str, Any]:
        calls = _live_active(doc)
        calls.pop(call_id, None)
        return {"calls": calls}

    store.locked_update(active_registry_path(root), fn, root=root, default={"calls": {}})


def _read_active(root: Path) -> dict[str, dict[str, Any]]:
    p = active_registry_path(root)
    if not p.is_file():
        return {}
    try:
        return _live_active(json.loads(p.read_text(encoding="utf-8")))
    except json.JSONDecodeError:
        return {}


# ——————————————————————————— 进程组 ———————————————————————————

def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _signal_group(pgid: int, sig: int) -> None:
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _terminate(proc: subprocess.Popen) -> None:
    """超时：SIGTERM 进程组 → 宽限 → SIGKILL → `wait()` 回收组长。"""
    pgid = proc.pid  # start_new_session=True ⇒ 组号 = 组长 pid
    _signal_group(pgid, signal.SIGTERM)
    try:
        proc.wait(timeout=TERM_GRACE_S)
    except subprocess.TimeoutExpired:
        _signal_group(pgid, signal.SIGKILL)
        proc.wait()


def _reap_leftovers(pgid: int) -> bool:
    """组长已回收后，清掉进程组里剩下的孙进程。返回「是否有残留被清」。"""
    if not _group_alive(pgid):
        return False
    _signal_group(pgid, signal.SIGTERM)
    deadline = time.monotonic() + TERM_GRACE_S
    while time.monotonic() < deadline and _group_alive(pgid):
        time.sleep(0.05)
    if _group_alive(pgid):
        _signal_group(pgid, signal.SIGKILL)
        deadline = time.monotonic() + REAP_WAIT_S
        while time.monotonic() < deadline and _group_alive(pgid):
            time.sleep(0.05)
    return True


# ——————————————————————————— 事件流与结果 ———————————————————————————

@dataclass
class _Events:
    session_id: str | None = None
    tokens: int | None = None
    terminal: str | None = None
    terminal_message: str = ""
    error_messages: list[str] = field(default_factory=list)
    bad_lines: int = 0
    last_line_bad: bool = False
    n_events: int = 0


def _event_message(ev: dict[str, Any]) -> str:
    msg = ev.get("message")
    if not msg and isinstance(ev.get("error"), dict):
        msg = ev["error"].get("message")
    return str(msg or "")


def _parse_events(path: Path) -> _Events:
    out = _Events()
    if not path.is_file():
        return out
    lines = [ln for ln in path.read_bytes().decode("utf-8", "replace").splitlines() if ln.strip()]
    for i, line in enumerate(lines):
        try:
            ev = json.loads(line)
            if not isinstance(ev, dict):
                raise ValueError("不是对象")
        except ValueError:
            out.bad_lines += 1
            if i == len(lines) - 1:
                out.last_line_bad = True
            continue
        out.n_events += 1
        etype = ev.get("type")
        if etype == "thread.started" and ev.get("thread_id"):
            out.session_id = str(ev["thread_id"])
        if etype in ("turn.failed", "error"):
            out.error_messages.append(_event_message(ev))
        if etype in TERMINAL_EVENTS:
            out.terminal = etype
            out.terminal_message = _event_message(ev)
            if etype == "turn.completed":
                usage = ev.get("usage") or {}
                used = int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0)
                out.tokens = (out.tokens or 0) + used
    return out


def _tail(text: str, n: int = 400) -> str:
    text = text.strip()
    return text if len(text) <= n else "…" + text[-n:]


@dataclass
class _Attempt:
    n: int
    rc: int | None
    failure: FailureKind | None
    detail: str
    elapsed: float
    tokens: int | None
    session_id: str | None
    result_path: Path
    stderr_path: Path
    events_path: Path
    orphans_killed: bool = False

    def to_json(self, root: Path) -> dict[str, Any]:
        return {
            "n": self.n,
            "rc": self.rc,
            "failure": self.failure.value if self.failure else None,
            "detail": self.detail,
            "elapsed": round(self.elapsed, 3),
            "tokens": self.tokens,
            "session_id": self.session_id,
            "orphans_killed": self.orphans_killed,
            "result_path": _rel(self.result_path, root),
            "events_path": _rel(self.events_path, root),
            "stderr_path": _rel(self.stderr_path, root),
        }


def _classify(
    *,
    rc: int | None,
    timed_out: bool,
    timeout: int,
    events: _Events,
    stderr_text: str,
    result_path: Path,
    started_wall: float,
    schema: Path | None,
    validate: Callable[[Any], str | None] | None,
) -> tuple[FailureKind | None, str]:
    blob = "\n".join([stderr_text, *events.error_messages])
    succeeded = rc == 0 and events.terminal == "turn.completed"
    if timed_out:
        return FailureKind.TIMEOUT, f"超过 {timeout} s 未结束：已 SIGTERM/SIGKILL 整个进程组并回收"
    if not succeeded and LOCK_BUSY_RE.search(blob):
        return FailureKind.LOCK_BUSY, f"会话锁被占（另一个写者/孤儿进程）：{_tail(blob, 200)}"
    if not succeeded and AUTH_OR_QUOTA_RE.search(blob):
        return FailureKind.AUTH_OR_QUOTA, f"登录失效或额度用尽：{_tail(blob, 200)}"
    if rc != 0:
        how = f"被信号 {-rc} 杀掉" if rc is not None and rc < 0 else f"退出码 {rc}"
        return FailureKind.RC_NONZERO, f"{how}；stderr：{_tail(stderr_text, 200) or '（空）'}"
    if events.last_line_bad:
        return FailureKind.EVENT_STREAM_TRUNCATED, "事件流末行不是完整 JSON（截断）"
    if events.terminal is None:
        return FailureKind.EVENT_STREAM_TRUNCATED, f"事件流没有终态事件（{events.n_events} 条事件，坏行 {events.bad_lines}）"
    if events.terminal != "turn.completed":
        return (FailureKind.EVENT_STREAM_TRUNCATED,
                f"事件流终态是 {events.terminal}（没有成功终态）：{events.terminal_message}")
    if not result_path.is_file() or result_path.stat().st_size == 0:
        return FailureKind.NO_OUTPUT, "-o 结果文件缺失或为空"
    if result_path.stat().st_mtime < started_wall - 1.0:
        return FailureKind.NO_OUTPUT, "-o 结果文件早于本次 attempt 开始（陈旧输出，不是这次写的）"
    if schema is None and validate is None:
        # 2G 修复：没有 --output-schema、也没有语义校验钩子的调用（画图）——Codex 的 -o 是自由文本的自报，
        # 不解析；放行真源是调用方自己的核验（draw_figures 的控制器复现与 manifest）。之前一律 json.loads，
        # 真 Codex 画图三次尝试全判 schema_invalid（台账/codex/20260923T143222-draw-c2fe12af）。
        return None, ""
    try:
        payload = json.loads(result_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return FailureKind.SCHEMA_INVALID, f"结果不是合法 JSON（{exc}）"
    if schema is not None:
        errors = _schemas.schema_errors(payload, schema)
        if errors:
            return FailureKind.SCHEMA_INVALID, "结果不过 --output-schema：" + "；".join(errors[:4])
    if validate is not None:
        problem = validate(payload)
        if problem:
            return FailureKind.SCHEMA_INVALID, f"结果语义校验不过：{problem}"
    return None, ""


# ——————————————————————————— 图片 ———————————————————————————

def _image_problem(p: Path) -> str | None:
    if not Path(p).is_file():
        return "文件不存在"
    from PIL import Image  # pillow 在 requirements.txt；装不上是环境错误，不吞

    try:
        with Image.open(p) as im:
            im.verify()
        with Image.open(p) as im:
            im.load()
    except Exception as exc:  # noqa: BLE001 —— 解不开的一律算缺图
        return f"PIL 解码失败（{type(exc).__name__}: {exc}）"
    return None


# ——————————————————————————— 命令 ———————————————————————————

#: 交给 `codex exec --output-schema` 的「宽 schema」落在调用目录里的文件名（§11-4，2F 接入）。
CLI_SCHEMA_NAME = "output_schema.cli.json"
#: 严格结构化输出（OpenAI strict json_schema）不接受的组合 / 条件关键字：整段删掉，由本地全 schema 兜底。
_CLI_DROP_KEYS = frozenset({"allOf", "if", "then", "else", "not", "dependentRequired", "dependentSchemas",
                            "$schema", "$id"})


def _nullable(sub: Any) -> Any:
    """可选属性在宽 schema 里改成「必填但可为 null」（strict 模式要求 required 列全属性）。"""
    if not isinstance(sub, dict):
        return sub
    out = dict(sub)
    if "enum" in out:
        if None not in out["enum"]:
            out["enum"] = [*out["enum"], None]
        return out
    t = out.get("type")
    if isinstance(t, str):
        if t != "null":
            out["type"] = [t, "null"]
        return out
    if isinstance(t, list):
        if "null" not in t:
            out["type"] = [*t, "null"]
        return out
    return {"anyOf": [out, {"type": "null"}]}


def schema_for_cli(schema: Any) -> Any:
    """完整 JSON Schema → 交给 `codex exec --output-schema` 的**宽** schema（计划 §11-4；2F 实测触发）。

    2F 真调用实测（codex-cli 0.155.1）：服务端以 strict 结构化输出校验 schema，`allOf` 直接 400
    `invalid_json_schema`（"'allOf' is not permitted"），调用失败。所以交给 CLI 的只能是去掉条件的宽 schema：

    - 删 `allOf / if / then / else / not / dependent*`（条件约束）与 `$schema / $id`（元数据）；
    - 每个对象 `additionalProperties: false`，`required` 列全部属性；原来可选的属性改成可为 `null`
      （enum 加 `null`，type 加 `"null"`）——strict 模式不允许可选属性。

    宽 schema 只放宽、不收紧：任何合乎完整 schema 的输出都合乎宽 schema（可选字段缺省 ↔ 显式 null
    除外，模型按宽 schema 会显式写 null，而完整 schema 的这几个字段本来就允许 null）。**本地校验仍用完整
    schema**（`_classify` 的 `schema_invalid`），条件约束（如 `insufficient_evidence` 必须给 `reason`）在那里兜住。
    """
    if isinstance(schema, list):
        return [schema_for_cli(x) for x in schema]
    if not isinstance(schema, dict):
        return schema
    out: dict[str, Any] = {}
    for k, v in schema.items():
        if k in _CLI_DROP_KEYS:
            continue
        if k in ("properties", "$defs", "definitions", "patternProperties") and isinstance(v, dict):
            out[k] = {name: schema_for_cli(sub) for name, sub in v.items()}
        else:
            out[k] = schema_for_cli(v)
    props = out.get("properties")
    if out.get("type") == "object" or isinstance(props, dict):
        props = dict(props or {})
        required = list(out.get("required") or [])
        for name in props:
            if name not in required:
                props[name] = _nullable(props[name])
                required.append(name)
        out["properties"] = props
        out["required"] = required
        out["additionalProperties"] = False
    return out


def write_cli_schema(schema: Path, dest_dir: Path) -> Path:
    """把 `schema` 的宽版本写到 `dest_dir/CLI_SCHEMA_NAME`，返回路径（每次调用一份，留档可查）。"""
    doc = json.loads(Path(schema).read_text(encoding="utf-8"))
    dest_dir.mkdir(parents=True, exist_ok=True)
    out = dest_dir / CLI_SCHEMA_NAME
    out.write_text(json.dumps(schema_for_cli(doc), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def _codex_bin() -> str:
    override = os.environ.get("CODEX_BIN", "").strip()
    if override:
        return override
    if os.environ.get("PYTEST_CURRENT_TEST"):
        raise CodexUnavailable("测试里不许调真 Codex：先设 CODEX_BIN 指向 lib/tests/fixtures/fake_codex/codex")
    found = shutil.which("codex")
    if not found:
        raise CodexUnavailable("找不到 codex 可执行文件（PATH 里没有）；装 Codex CLI 或设 CODEX_BIN")
    return found


def _argv(
    *,
    binary: str,
    prompt: str,
    cwd: Path,
    schema: Path | None,
    images: Sequence[Path],
    sandbox: str,
    model: str,
    effort: str,
    resume: str | None,
    result_path: Path,
) -> list[str]:
    effort_cfg = f'model_reasoning_effort="{effort}"'
    if resume is not None:
        # `codex exec resume` 不认 -s / -C（0.155.1 实测 --help）：沙箱走 -c，工作目录走进程 cwd
        argv = [binary, "exec", "resume", "--skip-git-repo-check",
                "-c", f'sandbox_mode="{sandbox}"', "-m", model, "-c", effort_cfg, "--json"]
    else:
        argv = [binary, "exec", "--skip-git-repo-check", "-s", sandbox, "-C", str(cwd),
                "-m", model, "-c", effort_cfg, "--json"]
    if schema is not None:
        argv += ["--output-schema", str(schema)]
    argv += ["-o", str(result_path)]
    for img in images:
        argv += ["-i", str(img)]
    argv.append("--")
    if resume is not None:
        argv.append(resume)
    argv.append(prompt)
    return argv


def _find_root(cwd: Path) -> Path:
    try:
        return store.find_project_root(cwd)
    except store.StoreError:
        return paths.data_root()


# ——————————————————————————— 入口 ———————————————————————————

def call(
    kind,
    prompt: str,
    *,
    cwd: Path,
    schema: Path | None,
    images: Sequence[Path] = (),
    sandbox,
    model: str | None = None,
    effort: str = "high",
    timeout: int = 900,
    resume: str | None = None,
) -> CallResult:
    """冻结签名的实现（见 `review_core.call`）。"""
    return run_call(kind, prompt, cwd=cwd, schema=schema, images=images, sandbox=sandbox,
                    model=model, effort=effort, timeout=timeout, resume=resume)


def run_call(
    kind,
    prompt: str,
    *,
    cwd: Path,
    schema: Path | None,
    images: Sequence[Path] = (),
    sandbox,
    model: str | None = None,
    effort: str = "high",
    timeout: int = 900,
    resume: str | None = None,
    root: Path | None = None,
    label: str | None = None,
    fingerprint: str | None = None,
    validate: Callable[[Any], str | None] | None = None,
    max_attempts: int = MAX_ATTEMPTS,
) -> CallResult:
    """`call()` 加记账字段：`label`（如审查记录 id）、`fingerprint`（输入指纹）、
    `validate(payload) -> 问题描述 | None`（语义校验，不过 → `schema_invalid`，照常重试）。"""
    if kind not in KINDS:
        raise ValueError(f"未知调用类型 {kind!r}（只能是 {'/'.join(KINDS)}）")
    if sandbox not in SANDBOXES:
        raise ValueError(f"未知沙箱 {sandbox!r}（只能是 {'/'.join(SANDBOXES)}）")
    if resume is not None and kind != "dialog":
        raise ValueError(f"{kind} 调用不许 resume：复核与画图一律新会话（切片 2 §8-6 / §6B-9）")
    if kind == "review" and sandbox != "read-only":
        raise ValueError("review 调用只能 read-only（复核人只读证据包，不改任何文件）")
    if timeout <= 0:
        raise ValueError("timeout 必须 > 0 秒")
    if max_attempts < 1:
        raise ValueError("max_attempts 至少 1")
    work_root = Path(cwd).resolve()
    if not work_root.is_dir():
        raise ValueError(f"cwd 不是目录：{cwd}")
    proj = Path(root).resolve() if root is not None else _find_root(work_root)
    model = model or DEFAULT_MODEL
    schema_p = Path(schema).resolve() if schema is not None else None
    if schema_p is not None and not schema_p.is_file():
        raise ValueError(f"--output-schema 文件不存在：{schema_p}")
    image_paths = [Path(p).resolve() for p in images]
    binary = _codex_bin()

    call_id = f"{datetime.now().strftime('%Y%m%dT%H%M%S')}-{kind}-{uuid.uuid4().hex[:8]}"
    call_dir = codex_dir(proj) / call_id
    started = time.monotonic()
    when = _now()
    attempts: list[_Attempt] = []

    def finish(result: CallResult) -> CallResult:
        line = {
            "call_id": call_id,
            "when": when,
            "kind": kind,
            "label": label,
            "fingerprint": fingerprint,
            "model": model,
            "effort": effort,
            "sandbox": sandbox,
            "cwd": _rel(work_root, proj),
            "resume": resume,
            "images": [_rel(p, proj) for p in image_paths],
            "schema": _rel(schema_p, proj) if schema_p else None,
            "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            **result.to_json(),
            "result_path": _rel(result.result_path, proj),
            "stderr_path": _rel(result.stderr_path, proj),
            "attempt_log": [a.to_json(proj) for a in attempts],
        }
        store.locked_append_jsonl(calls_ledger_path(proj), line, root=proj)
        return result

    def failed(failure: FailureKind, *, rc: int | None = None) -> CallResult:
        last = attempts[-1] if attempts else None
        tokens = [a.tokens for a in attempts if a.tokens is not None]
        return CallResult(
            outcome="call_failed",
            rc=last.rc if last else rc,
            session_id=next((a.session_id for a in reversed(attempts) if a.session_id), None),
            result_path=last.result_path if last and last.result_path.is_file() else None,
            elapsed=round(time.monotonic() - started, 3),
            tokens=sum(tokens) if tokens else None,
            failure=failure,
            stderr_path=last.stderr_path if last else None,
            attempts=len(attempts),
        )

    # —— 起进程前：图片可解码 ——
    for img in image_paths:
        problem = _image_problem(img)
        if problem:
            call_dir.mkdir(parents=True, exist_ok=True)
            (call_dir / "prompt.txt").write_text(prompt, encoding="utf-8")
            (call_dir / "image_missing.txt").write_text(f"{img}: {problem}\n", encoding="utf-8")
            return finish(failed(FailureKind.IMAGE_MISSING))

    for n in range(1, max_attempts + 1):
        # —— 锁内：预算 + 同 session 串行登记 ——
        with store.project_lock(proj):
            active = _read_active(proj)
            # 本次 call 已起过的 attempt 还没进记账（finish 时才写）：一并算进用量
            budget = read_budget(proj, active=len(active) + len(attempts),
                                 extra_tokens=sum(a.tokens or 0 for a in attempts))
            reason = budget.exhausted_reason()
            if reason:
                if not attempts:
                    raise BudgetExhausted(reason + "；拒绝新调用，相关复核保留待核", budget)
                break  # 重试途中用完：停，返回最后一次失败
            if resume is not None:
                busy = [cid for cid, e in active.items() if e.get("session") == resume]
                if busy:
                    call_dir.mkdir(parents=True, exist_ok=True)
                    (call_dir / "lock_busy.txt").write_text(
                        f"session {resume} 正被活动调用 {', '.join(busy)} 占用；未起进程\n", encoding="utf-8")
                    if not attempts:
                        (call_dir / "prompt.txt").write_text(prompt, encoding="utf-8")
                    return finish(failed(FailureKind.LOCK_BUSY))
            _register(proj, call_id, {"pid": os.getpid(), "session": resume, "kind": kind,
                                      "started": _now(), "attempt": n})

        try:
            att = _run_attempt(
                n=n, binary=binary, prompt=prompt, work_root=work_root, schema=schema_p,
                images=image_paths, sandbox=sandbox, model=model, effort=effort, timeout=timeout,
                resume=resume, call_dir=call_dir, validate=validate,
            )
        finally:
            _unregister(proj, call_id)
        attempts.append(att)
        if att.failure is None:
            ok = CallResult(
                outcome="ok",
                rc=att.rc,
                session_id=att.session_id,
                result_path=att.result_path,
                elapsed=round(time.monotonic() - started, 3),
                tokens=(sum(a.tokens for a in attempts if a.tokens is not None)
                        if any(a.tokens is not None for a in attempts) else None),
                failure=None,
                stderr_path=att.stderr_path,
                attempts=len(attempts),
            )
            return finish(ok)
        if att.failure in NON_RETRYABLE:
            break
        if att.failure == FailureKind.LOCK_BUSY and n < max_attempts and RETRY_BACKOFF_S > 0:
            time.sleep(RETRY_BACKOFF_S)

    return finish(failed(attempts[-1].failure))  # type: ignore[arg-type]


def _run_attempt(
    *,
    n: int,
    binary: str,
    prompt: str,
    work_root: Path,
    schema: Path | None,
    images: Sequence[Path],
    sandbox: str,
    model: str,
    effort: str,
    timeout: int,
    resume: str | None,
    call_dir: Path,
    validate: Callable[[Any], str | None] | None,
) -> _Attempt:
    att_dir = call_dir / f"attempt_{n}"
    work = att_dir / "work"
    work.mkdir(parents=True, exist_ok=False)  # 每次 attempt 全新目录：不可能读到上一次的结果
    if n == 1:
        (call_dir / "prompt.txt").write_text(prompt, encoding="utf-8")
    result_path = att_dir / "result.json"
    events_path = att_dir / "events.jsonl"
    stderr_path = att_dir / "stderr.txt"
    # §11-4：CLI 拿宽 schema（strict 结构化输出不收 allOf/if/then），本地 `_classify` 仍用完整 schema
    cli_schema = write_cli_schema(schema, call_dir) if schema is not None else None
    argv = _argv(binary=binary, prompt=prompt, cwd=work_root, schema=cli_schema, images=images,
                 sandbox=sandbox, model=model, effort=effort, resume=resume, result_path=result_path)
    env = dict(os.environ)
    env.setdefault("CODEX_HOME", str(Path.home() / ".codex"))
    env["TMPDIR"] = str(work)
    # resume 没有 -C：进程 cwd 就是工作根；新会话由 -C 指定工作根，进程本身待在 attempt 的 work/
    popen_cwd = work_root if resume is not None else work

    t0 = time.monotonic()
    started_wall = time.time()
    timed_out = False
    orphans = False
    with open(events_path, "wb") as out, open(stderr_path, "wb") as err:
        try:
            proc = subprocess.Popen(
                argv, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                cwd=str(popen_cwd), env=env, start_new_session=True,
            )
        except OSError as exc:
            raise CodexUnavailable(f"起不来 codex（{binary}）：{exc}") from exc
        try:
            try:
                rc = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                _terminate(proc)
                rc = proc.returncode
        except BaseException:
            # 被 Ctrl-C 等打断：不留孤儿（孤儿会一直占着会话锁）
            _terminate(proc)
            _reap_leftovers(proc.pid)
            raise
        orphans = _reap_leftovers(proc.pid)
    elapsed = time.monotonic() - t0

    events = _parse_events(events_path)
    stderr_text = stderr_path.read_bytes().decode("utf-8", "replace")
    failure, detail = _classify(
        rc=rc, timed_out=timed_out, timeout=timeout, events=events, stderr_text=stderr_text,
        result_path=result_path, started_wall=started_wall, schema=schema, validate=validate,
    )
    if orphans:
        detail = (detail + "；" if detail else "") + "进程退出后进程组里还有残留（孙进程），已清掉"
    return _Attempt(
        n=n, rc=rc, failure=failure, detail=detail, elapsed=elapsed, tokens=events.tokens,
        session_id=events.session_id, result_path=result_path, stderr_path=stderr_path,
        events_path=events_path, orphans_killed=orphans,
    )
