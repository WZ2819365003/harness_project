#!/usr/bin/env python3
"""大纲两次审查后的技术标冻结入口；prepare只备候选，freeze才更新版本。"""
from __future__ import annotations
import argparse
from pathlib import Path
from _paths import DATA_ROOT, HARNESS_ROOT
from bid_contract import (MAP_NAME, FACT_NAME, SNAPSHOT_NAME, read_json, write_json,
                          digest, entries, seed_mapping, validate_mapping, render_views, technical_clause)


def prepare(root: Path) -> list[str]:
    config = root / "config"
    config.mkdir(parents=True, exist_ok=True)
    outline = (config / "大纲.md").read_text(encoding="utf-8")
    if not (config / MAP_NAME).exists():
        write_json(config / MAP_NAME, seed_mapping(root, outline))
    if not (config / FACT_NAME).exists():
        write_json(config / FACT_NAME, {"version": 1, "facts": [],
                   "说明": "由大纲审②确认人数、工期、指标等；迁入旧裁定时先合并已替代口径，不自动猜测事实"})
    return validate_mapping(read_json(config / MAP_NAME), outline)


def freeze(root: Path) -> dict:
    config = root / "config"
    mapping, facts = read_json(config / MAP_NAME), read_json(config / FACT_NAME)
    if mapping is None or facts is None:
        raise ValueError("缺要素大纲对照或事实基线，请先 --prepare 并经大纲审查确认")
    errors = validate_mapping(mapping, (config / "大纲.md").read_text(encoding="utf-8"))
    seen = set()
    for fact in entries(facts, "facts"):
        ident = fact.get("事实ID")
        if not ident or ident in seen or "值" not in fact:
            errors.append(f"事实ID缺失/重复或缺少值：{ident}")
        seen.add(ident)
    if errors:
        raise ValueError("；".join(errors))
    render_views(root, mapping, facts)
    names = ["大纲.md", MAP_NAME, FACT_NAME, "事实基线.md", "评审索引表.md"]
    if (config / "深化大纲.md").exists():
        names.append("深化大纲.md")
    if (config / "点对点应答清单.json").exists():
        names.append("点对点应答清单.json")
    files = {"config/" + name: digest(config / name) for name in names}
    previous = read_json(config / SNAPSHOT_NAME, {})
    # 相同输入重跑冻结不升版本；可回放、不制造无意义失效。
    changed = previous.get("files") != files
    version = int(previous.get("version", 0)) + (1 if changed else 0)
    rules = {name: digest(HARNESS_ROOT / name) for name in (
        "skills/逐块撰写/SKILL.md", "skills/逐块撰写/prompts/成稿审.md")
        if (HARNESS_ROOT / name).exists()}
    if previous and previous.get("rules") != rules and not changed:
        version += 1
    snapshot = {"version": max(version, 1), "files": files, "rules": rules,
                "流程": ["S2.1大纲", "S2.2审①", "S2.3深化", "S2.4审②", "S2.5冻结"],
                "范围": "技术标；不检查商务或附件；成稿修订一次后不语义复审"}
    p2p = read_json(config / "点对点应答清单.json", {})
    snapshot["原文清单"] = [{"编号": c.get("条款编号", ""), "原文": c.get("规范书原文", "")}
                            for c in p2p.get("条款", []) if technical_clause(c)]
    write_json(config / SNAPSHOT_NAME, snapshot)
    return snapshot


def check(root: Path) -> list[str]:
    snapshot = read_json(root / "config" / SNAPSHOT_NAME)
    if not snapshot or not snapshot.get("files"):
        return ["缺少流程冻结.json，请完成两次大纲审后运行 freeze_bid.py --freeze"]
    errors = []
    for name, sha in snapshot["files"].items():
        path = root / name
        if not path.is_file() or digest(path) != sha:
            errors.append(f"冻结产物已变化：{name}；确认改动后重新 --freeze 升版本")
    for name, sha in snapshot.get("rules", {}).items():
        path = HARNESS_ROOT / name
        if not path.is_file() or digest(path) != sha:
            errors.append(f"流程规则已变化：{name}；确认后重新冻结")
    return errors


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project-root", type=Path, default=DATA_ROOT)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", action="store_true")
    mode.add_argument("--freeze", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = ap.parse_args()
    try:
        if args.prepare:
            warnings = prepare(args.project_root)
            print("候选映射与事实基线已备好；尚未冻结。")
            for w in warnings:
                print("WARN " + w)
            return 0
        if args.freeze:
            print(f"PASS 技术标冻结版本 {freeze(args.project_root)['version']}")
            return 0
        errors = check(args.project_root)
        for e in errors:
            print("FAIL " + e)
        if not errors:
            print("PASS 冻结产物一致")
        return 2 if errors else 0
    except (ValueError, OSError, TypeError) as exc:
        print(f"FAIL 冻结入口：{exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
