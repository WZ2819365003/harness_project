"""D3 测试的共用助手（断言表 / 任务卡 / 数值闸）。

不是测试文件（没有 `test_` 前缀，pytest 不收集）。D3 的四个测试文件都要：
「复制夹具 → 建台账 → 改 `.tex` 或改 lock → 跑闸 → 看 rule」。

**一律在 tmp 副本上做变异**（`conftest.tmp_project`），夹具原件只读。
跑闸一律经 `d2_helpers.run_script`（和脚本入口走同一条 `protocol.gate_main` 路径）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

LIB_ROOT = Path(__file__).resolve().parents[1]
if str(LIB_ROOT) not in sys.path:
    sys.path.insert(0, str(LIB_ROOT))

from d2_helpers import build, read_json, run_script, write_json  # noqa: E402,F401

#: `synthetic/outline/assertions.json` 的文件字节 sha256（夹具 README 与用例 25-3 里的现值）。
SYNTHETIC_ASSERTIONS_SHA = "cbf7f8339aea0f57490514f8d94ce0972fdf6e1664f76e51eed85fda994cd3eb"

#: 合法片段里的两行，变异测试拿它们做替换锚点。
LEGAL_CURRENT = r"\EV{syn.mape.current}"
LEGAL_DELTA = r"\EVd{syn.mape.delta}"


# —— 项目内的几份文件 ——

def tex_path(root: Path, name: str = "experiments") -> Path:
    return root / "paper" / "sections" / f"{name}.tex"


def lock_path(root: Path) -> Path:
    return root / "outline" / "assertions.lock.json"


def assertions_path(root: Path) -> Path:
    return root / "outline" / "assertions.json"


def outline_path(root: Path) -> Path:
    return root / "outline" / "outline.md"


def card_path(root: Path, section: str = "experiments") -> Path:
    return root / "台账" / "writing_tasks" / f"{section}.md"


# —— 变异 ——

def read_tex(root: Path, name: str = "experiments") -> str:
    return tex_path(root, name).read_text(encoding="utf-8")


def write_tex(root: Path, text: str, name: str = "experiments") -> Path:
    p = tex_path(root, name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def mutate_tex(root: Path, old: str, new: str, name: str = "experiments") -> Path:
    """把片段里的 `old` 换成 `new`。`old` 不在文件里就当场炸——变异没生效的绿是假绿。"""
    text = read_tex(root, name)
    assert old in text, f"片段里没有 {old!r}，变异没生效（夹具改过？）"
    return write_tex(root, text.replace(old, new), name)


def append_tex(root: Path, extra: str, name: str = "experiments") -> Path:
    return write_tex(root, read_tex(root, name).rstrip("\n") + "\n" + extra + "\n", name)


def patch_lock_assertion(root: Path, assertion_id: str, **fields: Any) -> dict:
    """改**授权源**里某条断言的字段（`None` = 删字段）。不重算 sha256——lock 的 sha 是对
    `assertions.json` 算的，这里改的是 lock 内嵌的副本，正是「授权源与工作副本不一致」的形。"""
    doc = read_json(lock_path(root))
    for para in doc["assertions"]["paragraphs"]:
        for a in para["assertions"]:
            if a["assertion_id"] == assertion_id:
                for k, v in fields.items():
                    if v is None:
                        a.pop(k, None)
                    else:
                        a[k] = v
                write_json(lock_path(root), doc)
                return doc
    raise KeyError(f"授权源里没有断言 {assertion_id}")


def patch_assertions(root: Path, assertion_id: str, **fields: Any) -> dict:
    """改**工作副本** `assertions.json` 里某条断言的字段（用例 21-4 / 25）。"""
    doc = read_json(assertions_path(root))
    for para in doc["paragraphs"]:
        for a in para["assertions"]:
            if a["assertion_id"] == assertion_id:
                for k, v in fields.items():
                    if v is None:
                        a.pop(k, None)
                    else:
                        a[k] = v
                write_json(assertions_path(root), doc)
                return doc
    raise KeyError(f"断言表里没有 {assertion_id}")


def quarantine(root: Path, key: str, reason: str = "测试：手动隔离") -> dict:
    """把已生成的 `ledger.json` 里某条改成 quarantined（用例 3-6 / 22-3）。"""
    from d2_helpers import patch_ledger

    return patch_ledger(root, key, status="quarantined", quarantine_reason=reason)


def make_pending(root: Path, key: str = "syn.mape.baseline") -> dict:
    """删掉某条的核验记录 → 它变 pending，派生跟着 pending（用例 22-1 / 3-8）。"""
    from d2_helpers import patch_spec

    patch_spec(root, key, verification_records=[])
    return build(root)


# —— 跑闸 ——

def numbers(target: str = "review") -> tuple[int, dict]:
    return run_script("check_numbers", ["--target", target])


def outline_gate(target: str = "review") -> tuple[int, dict]:
    return run_script("check_outline", ["--target", target])


def rules(result: dict) -> list[str]:
    return [f["rule"] for f in result["findings"]]


def findings_for(result: dict, rule: str) -> list[dict]:
    return [f for f in result["findings"] if f["rule"] == rule]


def gap_ids(result: dict) -> list[str]:
    return [g["gap_id"] for g in result["gaps"]]


def prepared(tmp_project, fixture: str = "synthetic") -> Path:
    """复制夹具 + 跑 `build_ledger.py`（数值闸要读 `evidence/ledger.json`）。"""
    root = tmp_project(fixture)
    build(root)
    return root


def bytes_of(root: Path) -> dict[Path, bytes]:
    """项目里每个文件的字节——只读闸跑完必须一字不变。"""
    return {p: p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
