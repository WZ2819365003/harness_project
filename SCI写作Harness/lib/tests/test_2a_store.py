"""2A · 台账并发与原子写（切片 2 §6A-7；`lib/core/store.py`）。

反例：不持锁的「读 → 改 → 写」在两个写者之间会互相覆盖（交错时一次更新整份丢掉）。
持锁之后三个进程各加 40 次必须正好 120；JSONL 追加同理（行数齐、每行都是完整 JSON）。
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from core import store

LIB = Path(__file__).resolve().parents[1]

WORKER = r'''
import json, sys
sys.path.insert(0, {lib!r})
from pathlib import Path
from core import store
root = Path({root!r})
counter = root / "figures" / "redraw_count.json"
log = root / "台账" / "codex_calls.jsonl"
for i in range({n}):
    store.locked_update(counter, lambda d: {{"n": (d or {{"n": 0}})["n"] + 1}})
    store.locked_append_jsonl(log, {{"worker": {w}, "i": i, "pad": "x" * 200}})
'''

@pytest.fixture
def project(tmp_path) -> Path:
    root = tmp_path / "proj"
    (root / "config").mkdir(parents=True)
    (root / "台账").mkdir()
    (root / "figures").mkdir()
    return root


def _spawn(code: str) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", code])


def test_unlocked_read_modify_write_loses_updates(project):
    """反例（先红）：不持锁的读改写，两个写者交错（A 读、B 读、A 写、B 写）→ 一次更新丢了。

    用确定的交错演示，不靠进程赛跑碰运气（赛跑版会时绿时红）。
    """
    p = project / "figures" / "redraw_count.json"
    p.write_text('{"n": 0}', encoding="utf-8")
    a = json.loads(p.read_text())
    b = json.loads(p.read_text())
    p.write_text(json.dumps({"n": a["n"] + 1}))
    p.write_text(json.dumps({"n": b["n"] + 1}))
    assert json.loads(p.read_text())["n"] == 1          # 两次 +1，只剩 1


def test_locked_update_and_append_are_serialized_across_processes(project):
    n, workers = 40, 3
    procs = [_spawn(WORKER.format(lib=str(LIB), root=str(project), n=n, w=w)) for w in range(workers)]
    for pr in procs:
        assert pr.wait(timeout=120) == 0
    assert json.loads((project / "figures" / "redraw_count.json").read_text())["n"] == n * workers
    lines = (project / "台账" / "codex_calls.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == n * workers
    rows = [json.loads(line) for line in lines]                   # 每行都是完整 JSON
    assert sorted((r["worker"], r["i"]) for r in rows) == [(w, i) for w in range(workers) for i in range(n)]


def test_lock_file_lives_in_the_ledger_dir(project):
    with store.project_lock(project) as lock:
        assert lock == project / "台账" / ".lock"
        assert lock.exists()


def test_lock_is_reentrant_within_a_thread(project):
    """同一线程持锁时再调 locked_update 不许自锁死（runner 在锁内调 2B 的 refresh_records）。"""
    p = project / "台账" / "stages.json"
    with store.project_lock(project):
        with store.project_lock(project):
            store.locked_update(p, lambda d: {"ok": True}, timeout=2)
    assert json.loads(p.read_text())["ok"] is True


def test_other_threads_wait_for_the_lock(project):
    order: list[str] = []
    entered = threading.Event()

    def other():
        entered.set()
        with store.project_lock(project):
            order.append("other")

    with store.project_lock(project):
        t = threading.Thread(target=other)
        t.start()
        entered.wait(2)
        t.join(0.3)
        order.append("owner")
    t.join(5)
    assert order == ["owner", "other"]


def test_lock_timeout_is_explicit(project):
    """另一个进程持锁不放 → 等到超时抛 `LockTimeout`，不无限挂着。"""
    holder = subprocess.Popen([sys.executable, "-c", (
        f"import sys,time; sys.path.insert(0,{str(LIB)!r});"
        f"from pathlib import Path; from core import store;"
        f"cm=store.project_lock(Path({str(project)!r})); cm.__enter__(); print('held', flush=True); time.sleep(5)"
    )], stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        with pytest.raises(store.LockTimeout):
            store.locked_update(project / "台账" / "stages.json", lambda d: {}, timeout=0.3)
    finally:
        holder.kill()
        holder.wait()


def test_fn_exception_writes_nothing(project):
    p = project / "台账" / "gaps.review.json"
    p.write_text('{"gaps": []}\n', encoding="utf-8")

    def boom(_):
        raise RuntimeError("中途出错")

    with pytest.raises(RuntimeError):
        store.locked_update(p, boom)
    assert p.read_text(encoding="utf-8") == '{"gaps": []}\n'
    assert [x.name for x in p.parent.iterdir() if ".tmp." in x.name] == []


def test_broken_json_is_not_silently_overwritten(project):
    p = project / "台账" / "stages.json"
    p.write_text("{坏", encoding="utf-8")
    with pytest.raises(store.StoreError):
        store.locked_update(p, lambda d: {"x": 1})
    assert p.read_text(encoding="utf-8") == "{坏"


def test_project_root_is_inferred_from_the_path(project):
    assert store.find_project_root(project / "figures" / "redraw_count.json") == project.resolve()
    with pytest.raises(store.StoreError):
        store.find_project_root(project.parent / "不在项目里.json")
