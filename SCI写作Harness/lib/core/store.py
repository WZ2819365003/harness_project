#!/usr/bin/env python3
"""项目内可变台账的并发与原子写（切片 2 §6A-7）。

runner、`codex_call`、画图重画计数会在同一个项目上并发读改写几份小文件：

| 文件 | 谁写 |
|---|---|
| `台账/stages.json`、`台账/gaps.<target>.json` | runner（`core.state`） |
| `台账/codex_calls.jsonl` | `review_core`（2B） |
| `figures/redraw_count.json` | `review_figures`（2C） |

规矩只有两条：

1. **读改写全程持有项目锁** `台账/.lock`（`fcntl.flock` 排他锁）。不持锁的「先读、改完再写」
   在两个进程之间会把对方的改动整份覆盖掉——两个阶段并行跑，后写的那个把先写的那格抹回旧值。
2. **写一律原子替换**：先写同目录临时文件、`fsync`、再 `os.replace`。读者要么看到旧的整份，
   要么看到新的整份，看不到写了一半的 JSON（写到一半被杀，状态文件就成了坏 JSON，
   下一次 `status` 直接硬报错）。

锁是**进程内可重入**的：同一线程在持锁期间再调 `locked_update` 不会自锁死
（`flock` 对同一进程两次 `open` 出来的两个描述符也互斥，不做重入就会卡死自己）；
不同线程之间照样互斥。

公共 API（2B–2E 只用、不改签名）：

- `locked_update(path, fn, *, root=None, default=None, timeout=LOCK_TIMEOUT_S)`
- `locked_append_jsonl(path, obj, *, root=None, timeout=LOCK_TIMEOUT_S)`
- `project_lock(root, *, timeout=LOCK_TIMEOUT_S)`（上下文管理器）
- `atomic_write_text(path, text)` / `atomic_write_json(path, doc)`
"""
from __future__ import annotations

import errno
import fcntl
import json
import os
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

from core import paths

__all__ = [
    "LOCK_NAME",
    "LOCK_TIMEOUT_S",
    "StoreError",
    "LockTimeout",
    "lock_file",
    "find_project_root",
    "project_lock",
    "atomic_write_text",
    "atomic_write_json",
    "locked_update",
    "locked_append_jsonl",
    "dump_json",
]

#: 锁文件名（在项目的 `台账/` 下）。
LOCK_NAME = ".lock"
#: 取锁的缺省等待上限（秒）。等不到就抛 `LockTimeout`，不无限挂着——挂死的 runner 比报错更难查。
LOCK_TIMEOUT_S = 120.0
_POLL_S = 0.02


class StoreError(RuntimeError):
    """台账文件读写出错（找不到项目根、JSON 坏了等）。"""


class LockTimeout(StoreError):
    """在 `timeout` 秒内没拿到 `台账/.lock`。"""


def lock_file(root: Path) -> Path:
    """项目锁文件：`<项目>/台账/.lock`（路径经 `paths.project_paths`）。"""
    return paths.project_paths(Path(root))["ledger_dir"] / LOCK_NAME


def find_project_root(path: Path) -> Path:
    """从一个项目内文件往上找项目根（含 `config/` 的那一层，与 `paths` 判项目的口径一致）。"""
    p = Path(path).resolve()
    for parent in [p, *p.parents]:
        if parent.is_dir() and (parent / "config").is_dir():
            return parent
    raise StoreError(
        f"{path} 不在任何项目里（往上找不到含 config/ 的目录）；"
        f"给 root= 显式指定项目根"
    )


class _HeldLock:
    """一个锁文件在本进程内的持有情况（线程间互斥 + 同线程可重入）。"""

    def __init__(self) -> None:
        self.rlock = threading.RLock()
        self.depth = 0
        self.fd: int | None = None


_HELD: dict[str, _HeldLock] = {}
_HELD_GUARD = threading.Lock()


def _acquire_flock(fd: int, lock_path: Path, timeout: float | None) -> None:
    if timeout is None:
        fcntl.flock(fd, fcntl.LOCK_EX)
        return
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except OSError as exc:
            if exc.errno not in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                raise
        if time.monotonic() >= deadline:
            raise LockTimeout(
                f"{timeout:.0f} 秒内没拿到项目锁 {lock_path}：另一个 runner / codex 调用正持有它。"
                f"确认没有挂死的进程后重试（不要删锁文件——flock 随进程退出自动释放）"
            )
        time.sleep(_POLL_S)


@contextmanager
def project_lock(root: Path, *, timeout: float | None = LOCK_TIMEOUT_S) -> Iterator[Path]:
    """持有项目锁 `台账/.lock`（排他）。进程内可重入；退出时释放。"""
    lock_path = lock_file(root)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    key = str(lock_path.resolve())
    with _HELD_GUARD:
        held = _HELD.setdefault(key, _HeldLock())
    with held.rlock:
        if held.depth == 0:
            fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o644)
            try:
                _acquire_flock(fd, lock_path, timeout)
            except BaseException:
                os.close(fd)
                raise
            held.fd = fd
        held.depth += 1
        try:
            yield lock_path
        finally:
            held.depth -= 1
            if held.depth == 0 and held.fd is not None:
                try:
                    fcntl.flock(held.fd, fcntl.LOCK_UN)
                finally:
                    os.close(held.fd)
                    held.fd = None


def dump_json(doc: Any) -> str:
    """台账 JSON 的统一落盘格式（UTF-8 原文、2 空格缩进、末尾换行）。"""
    return json.dumps(doc, ensure_ascii=False, indent=2) + "\n"


def atomic_write_text(path: Path, text: str) -> Path:
    """同目录临时文件 + `fsync` + `os.replace`。读者看不到写了一半的文件。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, p)
    finally:
        if tmp.exists():
            tmp.unlink()
    return p


def atomic_write_json(path: Path, doc: Any) -> Path:
    return atomic_write_text(path, dump_json(doc))


def _read_json_or(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise StoreError(f"{path} 不是合法 JSON（{exc}）；拒绝在坏文件上做读改写") from exc


def locked_update(
    path: Path,
    fn: Callable[[Any], Any],
    *,
    root: Path | None = None,
    default: Any = None,
    timeout: float | None = LOCK_TIMEOUT_S,
) -> Any:
    """在项目锁内做一次 JSON 读改写，返回写下去的新文档。

    `fn(当前文档)` → 新文档；文件不存在时 `当前文档 = default`。`fn` 返回 `None` → 不写
    （返回当前文档）。整个「读 → fn → 原子写」都在 `台账/.lock` 里，`fn` 抛异常则一字不写。
    `root` 缺省时从 `path` 往上找项目根。
    """
    p = Path(path)
    r = Path(root) if root is not None else find_project_root(p)
    with project_lock(r, timeout=timeout):
        current = _read_json_or(p, default)
        new = fn(current)
        if new is None:
            return current
        atomic_write_json(p, new)
        return new


def locked_append_jsonl(
    path: Path,
    obj: Any,
    *,
    root: Path | None = None,
    timeout: float | None = LOCK_TIMEOUT_S,
) -> Path:
    """在项目锁内给 JSONL 追加一行（`obj` 序列化成**单行** JSON）并 `fsync`。"""
    p = Path(path)
    line = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    if "\n" in line:
        raise StoreError("JSONL 一行里不能有换行")
    r = Path(root) if root is not None else find_project_root(p)
    with project_lock(r, timeout=timeout):
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            fh.flush()
            os.fsync(fh.fileno())
    return p
