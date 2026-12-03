"""W12 测试共用：带问题出件（`figure_ship_policy = ship_with_issues`）与尝试存档。

- `seed(root, name, attempts)`：不调 Codex，直接造 `figures/selfcheck_history.json` 的条目与 `figures/attempts/<图名>/attempt_<k>.png`
  （每次尝试一张不同尺寸的 PNG，字节互不相同），供 `--accept-best` 挑选。
- `png(path, w, h, tag)`：写一张合格 PNG（长边 ≥ 1024）。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from w11_helpers import image_project, sim_cmd  # noqa: F401

NOW = "2026-09-29T10:00:00"


def sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def png(path: Path, w: int = 1536, h: int = 1024, tag: str = "") -> Path:
    from PIL import Image, ImageDraw

    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    d.rectangle((w // 10, h // 10, w * 9 // 10, h * 9 // 10), outline=(0, 114, 178), width=4)
    d.text((w // 8, h // 8), tag or path.stem, fill=(0, 0, 0))
    im.save(path, "PNG")
    return path


def set_paper(root: Path, **kw) -> None:
    p = root / "config" / "paper.json"
    doc = json.loads(p.read_text("utf-8"))
    for k, v in kw.items():
        if v is None:
            doc.pop(k, None)
        else:
            doc[k] = v
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def history(root: Path) -> dict:
    p = root / "figures" / "selfcheck_history.json"
    return json.loads(p.read_text("utf-8")) if p.is_file() else {}


def write_history(root: Path, doc: dict) -> None:
    p = root / "figures" / "selfcheck_history.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def fields(text="yes", edges="n/a", values="ok", viewed="yes") -> dict:
    return {"viewed": viewed, "text_verbatim": text, "edges": edges, "values": values}


def seed(root: Path, name: str, attempts: list[dict], *, archive: bool = True) -> list[Path]:
    """追加 `attempts`（每项 `{fields, note?, synced?, archive?}`）到该图历史，并写存档 PNG；返回存档路径。"""
    doc = history(root)
    cur = doc.setdefault(name, [])
    out: list[Path] = []
    for a in attempts:
        k = len(cur) + 1
        f = a["fields"]
        line = (f"SELFCHECK {name} | viewed={f['viewed']} | text_verbatim={f['text_verbatim']} | edges={f['edges']} | "
                f"values={f['values']} | {a.get('note', '')}").rstrip(" |")
        e = {
            "when": f"2026-09-28T2{k}:00:00", "call_id": f"draw_{name}_{k}", "session_id": None, "batch": 1,
            "prompt_sha256": hashlib.sha256(f"{name}-{k}".encode()).hexdigest(), "synced": bool(a.get("synced")),
            "fields": f, "note": a.get("note", ""), "line": line, "failed": [], "problems": [] if a.get("synced") else
            ["image_selfcheck_failed（造的）"], "rules": [] if a.get("synced") else ["image_selfcheck_failed"],
            "source": "draw",
        }
        if archive and a.get("archive", True):
            p = png(root / "figures" / "attempts" / name / f"attempt_{k}.png", 1536 + 16 * k, 1024, f"{name} #{k}")
            e["attempt_png"] = p.relative_to(root).as_posix()
            e["attempt_sha256"] = sha(p)
            out.append(p)
        cur.append(e)
    write_history(root, doc)
    return out


def manifest_entry(root: Path, name: str) -> dict | None:
    p = root / "figures" / "figure_manifest.json"
    if not p.is_file():
        return None
    return {e["name"]: e for e in json.loads(p.read_text("utf-8"))["figures"]}.get(name)


def accepted(root: Path) -> dict:
    p = root / "figures" / "accepted_with_issues.json"
    return json.loads(p.read_text("utf-8")) if p.is_file() else {}


def write_review(root: Path, name: str, *, verdict="needs_fix", block=None, minor=None, current=True, rid=None) -> dict:
    """写一条**绑定当前产物**的有效图复核记录（W9-2 形状：问题带 severity）。"""
    from figure_kit import review as FR

    issues = [{"file": f"figures/out/{name}.png", "line": 0, "kind": "3-数值", "message": m, "severity": "block"}
              for m in (block or [])]
    issues += [{"file": f"figures/out/{name}.png", "line": 0, "kind": "6-可读性", "message": m, "severity": "minor"}
               for m in (minor or [])]
    action = "redraw" if verdict == "needs_fix" else ("polish" if minor else "keep")
    doc = {
        "record_id": rid or f"figure_{name}_w12aaaaaaaaa",
        "phase": "figure",
        "packet_fingerprint": FR.figure_fingerprint(root, name) if current else "0" * 64,
        "criteria_version": "1.2",
        "session_id": None, "model": None, "tokens": None, "elapsed_s": None,
        "when": NOW,
        "target_ids": [f"fig:{name}"],
        "status": "valid",
        "outcome": "ok",
        "failure": None,
        "reviewer": {"kind": "agent", "label": "w12-test"},
        "result": {
            "verdict": verdict, "reason": None, "recommended_action": action,
            "items": [{"item_id": f"fig:{name}", "verdict": verdict, "issues": issues}],
            "issues": [],
            "evidence_seen": [f"figures/out/{name}.png", f"figures/figure_spec.json#{name}"],
        },
    }
    p = root / "台账" / "reviews" / f"figure_{name}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return doc


def codex_calls(root: Path) -> int:
    p = root / "台账" / "codex_calls.jsonl"
    return len(p.read_text("utf-8").splitlines()) if p.is_file() else 0
