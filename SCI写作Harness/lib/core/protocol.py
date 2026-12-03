#!/usr/bin/env python3
"""闸协议：统一结果结构 + **唯一的**退出码实现。

设计稿 §1.1 / 计划 §3.1。runner 与钩子都调 `exit_code()`，不各自解释退出码。

退出码真值表（两级交付，`--target` 区分）：

| 情况                                   | execution_status | review | submission |
|----------------------------------------|------------------|-------:|-----------:|
| 执行失败 / 输出不合法 / 必需输入缺失    | error            |      2 |          2 |
| 完整性错误（悬空引用等）               | ok + block       |      2 |          2 |
| 研究缺口未闭合（pending 证据等）        | ok + gap         |      1 |          2 |
| 仅普通提示                             | ok + warn        |      1 |          1 |
| 全部满足                               | ok               |      0 |          0 |

`publication_eligible` = 无 block、无 gap、无 error。它是**派生字段**，构造 `GateResult` 时总是重算，
传进来的值会被忽略——一个字段两处解释是家族踩过的坑。
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Sequence

__all__ = [
    "Severity",
    "Target",
    "ExecutionStatus",
    "Finding",
    "Gap",
    "GateResult",
    "exit_code",
    "build_gate_parser",
    "parse_gate_args",
    "format_human",
    "emit",
    "gate_main",
    "run_gate_main",
    "EXIT_OK",
    "EXIT_WARN",
    "EXIT_BLOCK",
]

Severity = Literal["block", "warn", "gap"]
Target = Literal["review", "submission"]
ExecutionStatus = Literal["ok", "error"]

SEVERITIES: tuple[str, ...] = ("block", "warn", "gap")
TARGETS: tuple[str, ...] = ("review", "submission")
EXECUTION_STATUSES: tuple[str, ...] = ("ok", "error")

EXIT_OK = 0
EXIT_WARN = 1
EXIT_BLOCK = 2


@dataclass
class Finding:
    """一条命中。`file`/`line` 必须能把人直接带到现场（line 用 1 起；无行用 0）。"""

    file: str
    line: int
    rule: str
    severity: Severity
    message: str
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.severity not in SEVERITIES:
            raise ValueError(
                f"未知 severity: {self.severity!r}（只能是 {'/'.join(SEVERITIES)}）"
            )
        if not self.rule:
            raise ValueError("Finding.rule 不能为空——闸报的问题必须有规则名，否则没法映射到用例表")
        self.line = int(self.line)

    def to_json(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclass
class Gap:
    """一个研究缺口。允许删除或收缩主张来闭合，但必须重新准入（设计稿 §1.1）。"""

    gap_id: str
    blocked_claims: list[str] = field(default_factory=list)
    closing_condition: str = ""
    owner: str = ""
    status: Literal["open", "closed"] = "open"

    def __post_init__(self) -> None:
        if not self.gap_id:
            raise ValueError("Gap.gap_id 不能为空")
        if self.status not in ("open", "closed"):
            raise ValueError(f"未知 Gap.status: {self.status!r}")

    def to_json(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclass
class GateResult:
    """一个闸的完整结果，schema `gate_result`。"""

    target: Target
    execution_status: ExecutionStatus = "ok"
    publication_eligible: bool | None = None
    findings: list[Finding] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.target not in TARGETS:
            raise ValueError(f"未知 target: {self.target!r}（只能是 {'/'.join(TARGETS)}）")
        if self.execution_status not in EXECUTION_STATUSES:
            raise ValueError(f"未知 execution_status: {self.execution_status!r}")
        # 派生字段，永远重算：不接受调用方自报的 eligible。
        self.publication_eligible = self._compute_eligible()

    # —— 计数 ——
    def count(self, severity: str) -> int:
        return sum(1 for f in self.findings if f.severity == severity)

    @property
    def has_block(self) -> bool:
        return self.count("block") > 0

    @property
    def has_gap(self) -> bool:
        """`gap` 级 finding 或非空 `gaps` 列表，任一都算有缺口。"""
        return self.count("gap") > 0 or bool(self.gaps)

    @property
    def has_warn(self) -> bool:
        return self.count("warn") > 0

    @property
    def has_error(self) -> bool:
        return self.execution_status == "error"

    def _compute_eligible(self) -> bool:
        return not (self.has_error or self.has_block or self.has_gap)

    # —— 构造助手 ——
    def add(self, finding: Finding) -> "GateResult":
        self.findings.append(finding)
        self.publication_eligible = self._compute_eligible()
        return self

    def add_gap(self, gap: Gap) -> "GateResult":
        self.gaps.append(gap)
        self.publication_eligible = self._compute_eligible()
        return self

    @classmethod
    def error(
        cls,
        target: str,
        rule: str,
        message: str,
        *,
        file: str = "",
        line: int = 0,
        extra: dict[str, Any] | None = None,
    ) -> "GateResult":
        """执行错误：`execution_status=error`，两目标都 2。"""
        tgt = target if target in TARGETS else "review"
        return cls(
            target=tgt,  # type: ignore[arg-type]
            execution_status="error",
            findings=[
                Finding(
                    file=file,
                    line=line,
                    rule=rule,
                    severity="block",
                    message=message,
                    extra=extra or {},
                )
            ],
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "execution_status": self.execution_status,
            "publication_eligible": bool(self.publication_eligible),
            "findings": [f.to_json() for f in self.findings],
            "gaps": [g.to_json() for g in self.gaps],
        }


def exit_code(result: GateResult, target: str | None = None) -> int:
    """**唯一的**退出码实现。`target` 缺省用 `result.target`。"""
    tgt = target or result.target
    if tgt not in TARGETS:
        raise ValueError(f"未知 target: {tgt!r}（只能是 {'/'.join(TARGETS)}）")
    if result.execution_status == "error":
        return EXIT_BLOCK
    if result.has_block:
        return EXIT_BLOCK
    if result.has_gap:
        return EXIT_BLOCK if tgt == "submission" else EXIT_WARN
    if result.has_warn:
        return EXIT_WARN
    return EXIT_OK


# ——————————————————————————— CLI 约定 ———————————————————————————

def build_gate_parser(
    description: str,
    *,
    prog: str | None = None,
    add_arguments: Callable[[argparse.ArgumentParser], None] | None = None,
) -> argparse.ArgumentParser:
    """所有 check_* / build_* 共用的参数面：`--target`（缺省 review）与 `--json`。"""
    parser = argparse.ArgumentParser(
        prog=prog,
        description=description,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--target",
        choices=list(TARGETS),
        default="review",
        help="交付目标：review（可供审阅，缺省）或 submission（允许投稿）。研究缺口在 review 下记 1，在 submission 下阻断为 2。",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="把完整 gate_result JSON 打到 stdout（runner 用这个读结果）。",
    )
    if add_arguments is not None:
        add_arguments(parser)
    return parser


def parse_gate_args(
    argv: Sequence[str] | None = None,
    *,
    description: str = "SCI 写作 Harness 闸",
    prog: str | None = None,
    add_arguments: Callable[[argparse.ArgumentParser], None] | None = None,
) -> argparse.Namespace:
    return build_gate_parser(
        description, prog=prog, add_arguments=add_arguments
    ).parse_args(list(argv) if argv is not None else None)


def format_human(result: GateResult, target: str | None = None) -> str:
    """人类可读输出：每条 `文件:行: [rule] severity message`，末行 RESULT 汇总。"""
    tgt = target or result.target
    lines: list[str] = []
    for f in result.findings:
        where = f"{f.file}:{f.line}" if f.file else "-"
        lines.append(f"{where}: [{f.rule}] {f.severity} {f.message}")
    for g in result.gaps:
        blocked = ",".join(g.blocked_claims) if g.blocked_claims else "-"
        lines.append(
            f"-: [{g.gap_id}] gap 阻塞主张={blocked} 闭合条件={g.closing_condition} 责任={g.owner}"
        )
    lines.append(
        "RESULT target={t} status={s} eligible={e} block={b} gap={g} warn={w} gapfind={gf}".format(
            t=tgt,
            s=result.execution_status,
            e=str(bool(result.publication_eligible)).lower(),
            b=result.count("block"),
            g=len(result.gaps),
            gf=result.count("gap"),
            w=result.count("warn"),
        )
    )
    return "\n".join(lines)


def emit(result: GateResult, *, as_json: bool, target: str | None = None, stream=None) -> None:
    out = stream if stream is not None else sys.stdout
    if as_json:
        print(json.dumps(result.to_json(), ensure_ascii=False, indent=2), file=out)
    else:
        print(format_human(result, target), file=out)


def gate_main(
    fn: Callable[[argparse.Namespace], GateResult],
    argv: Sequence[str] | None = None,
    *,
    description: str = "SCI 写作 Harness 闸",
    prog: str | None = None,
    add_arguments: Callable[[argparse.ArgumentParser], None] | None = None,
    stream=None,
) -> int:
    """跑一个闸，**返回**退出码（给测试用）。

    `fn` 抛任何异常都归一为 `execution_status=error` 的结果 → 退出码 2。
    Python 未捕获异常本身返 1，会被读成「提示」——闸看着绿其实没跑完（家族 2026-08-19 实测）。
    """
    args = parse_gate_args(
        argv, description=description, prog=prog, add_arguments=add_arguments
    )
    target = getattr(args, "target", "review")
    try:
        result = fn(args)
        if not isinstance(result, GateResult):
            raise TypeError(
                f"闸函数必须返回 GateResult，实际返回 {type(result).__name__}"
            )
    except SystemExit:
        raise
    except BaseException as exc:  # noqa: BLE001 —— 归一为 2 是协议要求
        result = GateResult.error(
            target,
            "gate_execution_failed",
            f"{type(exc).__name__}: {exc}",
        )
    emit(result, as_json=getattr(args, "json", False), target=target, stream=stream)
    return exit_code(result, target)


def run_gate_main(
    fn: Callable[[argparse.Namespace], GateResult],
    argv: Sequence[str] | None = None,
    *,
    description: str = "SCI 写作 Harness 闸",
    prog: str | None = None,
    add_arguments: Callable[[argparse.ArgumentParser], None] | None = None,
) -> None:
    """脚本入口：跑闸并 `sys.exit(退出码)`。`if __name__ == "__main__": run_gate_main(main)`。"""
    sys.exit(
        gate_main(
            fn,
            argv,
            description=description,
            prog=prog,
            add_arguments=add_arguments,
        )
    )
