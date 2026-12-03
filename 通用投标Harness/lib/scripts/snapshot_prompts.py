#!/usr/bin/env python3
"""生成项目级 prompt 版本快照。

核心流程依赖角色提示词、技能与 workflow。每次开新项目或关键提示词迭代后，
运行本脚本把 manifest 与文件 hash 写入项目 config，便于追溯"这份标书用的是哪版方法论"。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT, HARNESS_ROOT  # noqa: E402


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_snapshot(root: Path = HARNESS_ROOT, manifest_path: Path | None = None) -> dict:
    manifest_path = manifest_path or root / "prompts" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = []
    for item in manifest.get("files", []):
        rel = item["path"]
        path = root / rel
        entry = {
            "path": rel,
            "purpose": item.get("purpose", ""),
            "exists": path.exists(),
        }
        if path.exists():
            entry["sha256"] = _sha256(path)
            entry["bytes"] = path.stat().st_size
        else:
            entry["sha256"] = ""
            entry["bytes"] = 0
        files.append(entry)
    return {
        "version": manifest.get("version", ""),
        "description": manifest.get("description", ""),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "manifest_path": str(manifest_path.relative_to(root)) if manifest_path.is_relative_to(root) else str(manifest_path),
        "files": files,
    }


def write_snapshot(project_root: Path = DATA_ROOT, root: Path = HARNESS_ROOT, manifest_path: Path | None = None) -> Path:
    out = project_root / "config" / "prompt_snapshot" / "manifest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    data = build_snapshot(root, manifest_path or root / "prompts" / "manifest.json")
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="写入当前项目 config/prompt_snapshot/manifest.json")
    ap.add_argument("--project-root", default=str(DATA_ROOT), help="项目根目录，默认当前活动项目")
    ap.add_argument("--manifest", default=str(HARNESS_ROOT / "prompts" / "manifest.json"), help="prompt manifest 路径")
    args = ap.parse_args()
    out = write_snapshot(Path(args.project_root), HARNESS_ROOT, Path(args.manifest))
    print(f"✅ 已生成 {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
