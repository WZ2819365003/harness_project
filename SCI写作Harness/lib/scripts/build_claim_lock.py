#!/usr/bin/env python3
"""冻结主张表：`config/claims.json` → `config/claims.lock.json`（计划 §3.8 / schema `claims_lock`）。

runner 在 **S2.5 PASS 时**自动调它；手动跑也行。冻结摘要算在**文件字节**的 sha256 上
（本切片的统一口径，映射表待裁决点 4），不是规范化 JSON——规范化会把「改了缩进」
和「没改」混成一谈，而 lock 的用途恰恰是「一个字符都不许动」。

已冻结且摘要一致 → **不重写**。重写会换掉 `frozen_at`，文件字节一变，S2.5 的指纹就变，
刚 PASS 的阶段当场 STALE，下游跟着一起失效——冻结把自己冻没了。

用法：
  uv run --python 3.12 --with-requirements requirements.txt python lib/scripts/build_claim_lock.py [--force]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import paths  # noqa: E402
from core.protocol import Finding, GateResult, run_gate_main  # noqa: E402


def freeze(root: Path | None = None, *, force: bool = False, by: str = "runner") -> tuple[Path, bool]:
    """写 lock，返回 `(路径, 是否真的写了)`。"""
    P = paths.project_paths(root) if root is not None else paths.project_paths()
    claims_f = P["config"] / "claims.json"
    if not claims_f.exists():
        raise FileNotFoundError(f"config/claims.json 不存在：{claims_f}")
    data = claims_f.read_bytes()
    digest = hashlib.sha256(data).hexdigest()

    lock_f = P["config"] / "claims.lock.json"
    if lock_f.exists() and not force:
        try:
            old = json.loads(lock_f.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            old = {}
        if old.get("sha256") == digest:
            return lock_f, False

    payload = {
        "sha256": digest,
        "frozen_at": datetime.now().isoformat(timespec="seconds"),
        "frozen_by": by,
        "claims": json.loads(data.decode("utf-8")),
        "note": "S2.5 研究准入通过时冻结。改 claims.json 必须重新准入（设计稿 §1.1）。",
    }
    lock_f.parent.mkdir(parents=True, exist_ok=True)
    lock_f.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return lock_f, True


def main(args: argparse.Namespace) -> GateResult:
    result = GateResult(target=args.target)
    lock_f, written = freeze(force=args.force, by=args.by)
    rel = lock_f.relative_to(paths.data_root()).as_posix()
    if not written:
        result.add(Finding(
            file=rel, line=0, rule="claims_already_frozen", severity="warn",
            message="主张表已冻结且摘要一致，未重写（重写会换掉 frozen_at，白白让 S2.5 及下游 STALE）",
        ))
    return result


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--force", action="store_true", help="即使已冻结且一致也重写（会换掉 frozen_at）")
    p.add_argument("--by", default="runner", help="冻结人/角色，写进 frozen_by（缺省 runner）")


#: 别名：测试助手按 `_add_arguments` 找参数扩展（lib/tests/d2_helpers.py）。
_add_arguments = add_arguments


if __name__ == "__main__":
    run_gate_main(
        main,
        description="冻结主张表：config/claims.json → config/claims.lock.json",
        prog="build_claim_lock.py",
        add_arguments=add_arguments,
    )
