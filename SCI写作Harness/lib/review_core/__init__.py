"""Codex 调用核心 · **冻结的公共接口**（切片 2 §6A-8；2A 冻结，2B 只实现、不改签名）。

设计稿 §2.1：`codex exec` 的唯一入口。本文件只定义签名与数据形状：

- `FailureKind`：调用失败分类（§6B-9 八种），与学术否决（`needs_fix`）严格分开；
- `CallResult`：一次 `call()` 的结果（含全部 attempt 之后的终态）；
- `call(...)`：签名冻结，实现在 2B（`lib/review_core/codex_call.py`），本文件的 `call` 只转发；
- `refresh_records(root, target)`：runner 跑闸前在 `台账/.lock` 内调用，重算审查记录状态并落盘，
  返回新被标 `invalidated` 的记录 id（§7G-17；实现在 `review_core.verdict`，2B）；
- 假 Codex 约定：环境变量 `CODEX_BIN` 覆盖 codex 可执行文件路径（`FAKE_CODEX_ENV`）；
  测试用的假脚本在 `FAKE_CODEX_PATH`，行为由 `FAKE_CODEX_MODE` 选择。

**测试不依赖真 Codex**：`CODEX_BIN=<FAKE_CODEX_PATH> FAKE_CODEX_MODE=pass|rc2|no_output|…`。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Literal, Sequence

from .verdict import refresh_records

__all__ = [
    "FailureKind",
    "CallResult",
    "CallKind",
    "Sandbox",
    "Outcome",
    "call",
    "refresh_records",
    "FAKE_CODEX_ENV",
    "FAKE_CODEX_MODE_ENV",
    "FAKE_CODEX_PATH",
    "FAKE_CODEX_MODES_2A",
    "FAKE_CODEX_MODES",
    "CodexCallError",
    "CodexUnavailable",
    "BudgetExhausted",
]

#: 覆盖 codex 可执行文件的环境变量（设计稿 §2.1：`CODEX_BIN` 覆盖为假脚本）。
FAKE_CODEX_ENV = "CODEX_BIN"
#: 假脚本读的行为开关。
FAKE_CODEX_MODE_ENV = "FAKE_CODEX_MODE"
#: 假 Codex 脚本的位置（相对本文件解析；不经 `.current_project`）。
FAKE_CODEX_PATH: Path = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "fake_codex" / "codex"
#: 2A 骨架已实现的假模式；其余（needs_fix/garbage/timeout/negative_rc/stale_output/
#: child_process/bad_events/missing_image/lock_busy）由 2B 补。
FAKE_CODEX_MODES_2A: tuple[str, ...] = ("pass", "rc2", "no_output")
#: 2B 补齐后假脚本的全部模式（§6B-10；行为见脚本头注释）。
FAKE_CODEX_MODES: tuple[str, ...] = (
    "pass", "needs_fix", "garbage", "timeout", "rc2", "no_output", "negative_rc", "stale_output",
    "child_process", "bad_events", "missing_image", "lock_busy", "quota", "turn_failed",
)

CallKind = Literal["review", "draw", "dialog"]
Sandbox = Literal["read-only", "workspace-write"]
Outcome = Literal["ok", "call_failed"]


class FailureKind(str, Enum):
    """`call_failed` 的分类（§6B-9）。与学术结论无关：这些都是「这次没调成」。"""

    TIMEOUT = "timeout"                                  # 超时：进程组 SIGTERM → 5 s → SIGKILL → wait
    RC_NONZERO = "rc_nonzero"                            # 退出码 ≠ 0（含负码：被信号杀）
    NO_OUTPUT = "no_output"                              # `-o` 结果文件缺失或为空
    SCHEMA_INVALID = "schema_invalid"                    # 结果不过 schema / 请求项缺多重
    EVENT_STREAM_TRUNCATED = "event_stream_truncated"    # `--json` 事件流无终态事件或截断
    AUTH_OR_QUOTA = "auth_or_quota"                      # 登录失效 / 配额用尽
    IMAGE_MISSING = "image_missing"                      # `-i` 图片不存在或解码不了（调用前拦）
    LOCK_BUSY = "lock_busy"                              # 同一 session 已有活动写者 / 锁竞争


@dataclass(frozen=True)
class CallResult:
    """一次 `call()` 的终态（重试用尽后的最后一次，或第一次成功）。

    不变式：`outcome == "ok"` ⇔ `failure is None`。`rc` 为 None = 进程没起（如 `image_missing`、
    `lock_busy` 在调用前被拦）；`attempts` = 实际起过的子进程次数（调用前被拦为 0）。
    """

    outcome: Outcome
    rc: int | None
    session_id: str | None
    result_path: Path | None
    elapsed: float
    tokens: int | None
    failure: FailureKind | None
    stderr_path: Path | None
    attempts: int

    def __post_init__(self) -> None:
        if self.outcome not in ("ok", "call_failed"):
            raise ValueError(f"未知 outcome: {self.outcome!r}")
        if (self.outcome == "ok") != (self.failure is None):
            raise ValueError("CallResult 不变式：outcome=='ok' 当且仅当 failure is None")
        if self.failure is not None and not isinstance(self.failure, FailureKind):
            raise TypeError("failure 必须是 FailureKind")
        if self.attempts < 0:
            raise ValueError("attempts 不能为负")

    def to_json(self) -> dict[str, Any]:
        """落 `台账/codex_calls.jsonl` 用的形状（路径转字符串、枚举转值）。"""
        return {
            "outcome": self.outcome,
            "rc": self.rc,
            "session_id": self.session_id,
            "result_path": str(self.result_path) if self.result_path else None,
            "elapsed": self.elapsed,
            "tokens": self.tokens,
            "failure": self.failure.value if self.failure else None,
            "stderr_path": str(self.stderr_path) if self.stderr_path else None,
            "attempts": self.attempts,
        }


def call(
    kind: CallKind,
    prompt: str,
    *,
    cwd: Path,
    schema: Path | None,
    images: Sequence[Path] = (),
    sandbox: Sandbox,
    model: str | None = None,
    effort: str = "high",
    timeout: int = 900,
    resume: str | None = None,
) -> CallResult:
    """调用一次 `codex exec`（含 ≤2 次 `call_failed` 重试），返回终态 `CallResult`。**签名冻结。**

    - `kind`：`review`（read-only、`-C` 项目根、一律新会话）/ `draw`（workspace-write、
      `-C figures/work/`）/ `dialog`（设计对话）。
    - `schema`：`--output-schema`；`images`：逐个 `-i`（调用前校验可解码，否则 `image_missing`）。
    - `resume`：仅 `kind=="dialog"` 允许（`codex exec resume <id>`）；`review`/`draw` 传入非 None → ValueError（复核一律新会话）。
    - 命令、事件流、重试、记账见计划 §3B / §6B-9 / §7B-4；实现与失败分类见 `review_core.codex_call`。
    - 预算（`config/paper.json.codex_budget`）用完 → 抛 `BudgetExhausted`（不起进程、保留待核）；
      codex 可执行文件找不到 → 抛 `CodexUnavailable`。
    """
    from .codex_call import call as _call

    return _call(kind, prompt, cwd=cwd, schema=schema, images=images, sandbox=sandbox,
                 model=model, effort=effort, timeout=timeout, resume=resume)


# 放在末尾：codex_call 反过来 import 本包的 CallResult / FailureKind，它们此时已定义。
from .codex_call import BudgetExhausted, CodexCallError, CodexUnavailable  # noqa: E402
