"""D2 测试的共用助手（台账 / 派生计算 / 宏）。

不是测试文件（没有 `test_` 前缀，pytest 不收集）。放这里是因为三个 D2 测试文件都要：
在 tmp 项目上「改 spec → 重建 → 跑闸 → 看 rule」这一串动作。

**一律在 tmp 副本上做变异**（`conftest.tmp_project`），夹具原件只读。
"""
from __future__ import annotations

import importlib
import io
import json
import sys
from pathlib import Path
from typing import Any, Sequence

LIB_ROOT = Path(__file__).resolve().parents[1]
if str(LIB_ROOT) not in sys.path:
    sys.path.insert(0, str(LIB_ROOT))

SCRIPTS = LIB_ROOT / "scripts"


def load_script(name: str):
    """`lib/scripts/<name>.py`（隐式命名空间包 `scripts`）。"""
    return importlib.import_module(f"scripts.{name}")


def run_script(name: str, argv: Sequence[str] = ()) -> tuple[int, dict]:
    """跑一个闸/构建器，返回 `(退出码, gate_result)`。

    退出码经 `protocol.gate_main` → `protocol.exit_code()`，和脚本入口走的是同一条路。
    """
    from core import protocol

    mod = load_script(name)
    buf = io.StringIO()
    code = protocol.gate_main(
        mod.main,
        list(argv) + ["--json"],
        add_arguments=getattr(mod, "_add_arguments", None),
        stream=buf,
    )
    return code, json.loads(buf.getvalue())


def rules(result: dict) -> list[str]:
    return [f["rule"] for f in result["findings"]]


def rules_for(result: dict, key: str) -> list[str]:
    return [f["rule"] for f in result["findings"] if f.get("extra", {}).get("key") == key]


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, doc: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# —— 项目内的三份文件 ——

def spec_path(root: Path) -> Path:
    return root / "evidence" / "ledger_spec.json"


def ledger_path(root: Path) -> Path:
    return root / "evidence" / "ledger.json"


def tex_path(root: Path) -> Path:
    return root / "paper" / "evidence.tex"


def spec_doc(root: Path) -> dict:
    return read_json(spec_path(root))


def ledger_doc(root: Path) -> dict:
    return read_json(ledger_path(root))


def entry_of(doc: dict, key: str) -> dict:
    for e in doc["entries"]:
        if e["key"] == key:
            return e
    raise KeyError(f"没有这条：{key}（现有：{[e['key'] for e in doc['entries']]}）")


def patch_spec(root: Path, key: str, **fields: Any) -> dict:
    """改 spec 里某条的字段（`None` = 删字段），写回，返回新 spec。"""
    doc = spec_doc(root)
    e = entry_of(doc, key)
    for k, v in fields.items():
        if v is None:
            e.pop(k, None)
        else:
            e[k] = v
    write_json(spec_path(root), doc)
    return doc


def patch_ledger(root: Path, key: str, **fields: Any) -> dict:
    """改**已生成的** ledger.json 里某条的字段（手改台账的反例都走这里）。"""
    doc = ledger_doc(root)
    e = entry_of(doc, key)
    for k, v in fields.items():
        if v is None:
            e.pop(k, None)
        else:
            e[k] = v
    write_json(ledger_path(root), doc)
    return doc


def build(root: Path) -> dict:
    """跑 `build_ledger.py`，断言它成功，返回生成的 ledger.json。"""
    code, result = run_script("build_ledger")
    assert code == 0, f"build_ledger 失败：{result}"
    return ledger_doc(root)


def build_and_check(root: Path, target: str = "review") -> tuple[int, dict]:
    build(root)
    return run_script("check_ledger", ["--target", target])


def statuses(doc: dict) -> dict[str, str]:
    return {e["key"]: e["status"] for e in doc["entries"]}


def raw_values(doc: dict) -> dict[str, str]:
    return {e["key"]: e.get("raw_value") for e in doc["entries"]}


def exact_values(doc: dict) -> dict[str, str]:
    return {e["key"]: e.get("exact_value") for e in doc["entries"]}


# —— 手搭一个最小项目（不依赖任何夹具）——

def make_project(
    tmp_path: Path,
    monkeypatch,
    *,
    entries: list[dict],
    files: dict[str, str] | None = None,
    name: str = "mini",
) -> Path:
    """建一个只有 `config/` + `evidence/` 的最小项目并把 `SCI_PROJECT` 指过去。"""
    root = tmp_path / name
    (root / "config").mkdir(parents=True)
    (root / "evidence" / "data").mkdir(parents=True)
    for rel, text in (files or {}).items():
        target = root / "evidence" / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    write_json(root / "config" / "paper.json", {"journal": "TII"})
    write_json(spec_path(root), {"version": 1, "entries": entries})
    monkeypatch.setenv("SCI_PROJECT", str(root))
    return root
