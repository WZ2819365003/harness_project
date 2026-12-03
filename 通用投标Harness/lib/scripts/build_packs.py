#!/usr/bin/env python3
"""从冻结要素生成轻量写作包；原文和事实不截断，写法参考最多3000字。"""
from __future__ import annotations
import argparse
import hashlib
from pathlib import Path
from _paths import DATA_ROOT
from generic_reference import reference_for as generic_reference_for
from bid_contract import MAP_NAME, FACT_NAME, read_json, entries, location, sections, path_matches


def build(root: Path, out_dir: Path, reference: str = "") -> list[dict]:
    mapping = read_json(root / "config" / MAP_NAME)
    if mapping is None:
        raise ValueError("缺要素大纲对照.json；请先备料并冻结")
    outline = (root / "config/大纲.md").read_text(encoding="utf-8")
    heads = sections(outline)
    deep_path = root / "config/深化大纲.md"
    deep_heads = sections(deep_path.read_text(encoding="utf-8")) if deep_path.exists() else []
    facts = entries(read_json(root / "config" / FACT_NAME, {}), "facts")
    groups = {}
    for item in entries(mapping):
        if item.get("范围") != "商务":
            name, path = location(item)
            groups.setdefault((name, tuple(path)), []).append(item)
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for (draft, path), items in groups.items():
        if not path:
            raise ValueError("存在未定位要素，先完成大纲审查")
        selected = next((s for s in heads if path_matches(list(path), s.path)), None)
        if selected is None:
            raise ValueError(f"未找到大纲：{' / '.join(path)}")
        # 深化安排优先进入写作包；冻结大纲仍提供标题定位契约。
        selected = next((s for s in deep_heads if path_matches(list(path), s.path)), selected)
        ident = "B-" + hashlib.sha256((draft + "/" + "/".join(path)).encode()).hexdigest()[:10]
        ids = {item["要素ID"] for item in items}
        relevant = [f for f in facts if not f.get("适用块") or
                    ids.intersection(f.get("适用块", [])) or ident in f.get("适用块", [])]
        lines = [f"# 写作包 {ident}", "", f"目标：{draft} / {' / '.join(path)}", "",
                 "## 本块招标原文切片", ""]
        for item in items:
            lines += [f"### {item['要素ID']} {item.get('原文编号', '')}",
                      item.get("原文摘句", ""), f"依据：{item.get('来源', '')}", ""]
        lines += ["## 已确认事实片段", ""]
        for f in relevant:
            lines += [f"- {f.get('事实ID', '')} {f.get('主体', '')}：{f.get('比较符', '=')}{f.get('值', '')}{f.get('单位', '')}；"
                      f"条件：{f.get('适用条件', '')}；阶段：{f.get('阶段', '')}；依据：{f.get('来源', '')}"]
        lines += ["", "## 大纲叶子", "", selected.title, selected.body,
                  "", "## 写作与回传", "",
                  "写入独立parts文件；正文采用报告式叙述，字段/参数等并列事实入表。不得编造事实。",
                  "不做逐块要素审/对标审；全文合并后只做一次成稿审，修订一次后不语义复审。",
                  "只回传路径、SHA-256、状态及未决事项（最多20行），不回传全文。"]
        ref = reference or generic_reference_for(list(path))   # 通用保障块自动取 assets 写法参考
        if ref:
            lines += ["", "## 写法参考（非本项目事实）", "", ref[:3000]]
        target = out_dir / f"{ident}.md"
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        results.append({"path": str(target), "sha256": hashlib.sha256(target.read_bytes()).hexdigest(), "status": "ready"})
    return results


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project-root", type=Path, default=DATA_ROOT)
    ap.add_argument("--out-dir", type=Path)
    ap.add_argument("--reference", type=Path)
    args = ap.parse_args()
    try:
        reference = args.reference.read_text(encoding="utf-8") if args.reference else ""
        records = build(args.project_root, args.out_dir or args.project_root / "备份/写作包", reference)
        for r in records:
            print(f"{r['status']} {r['path']} SHA-256={r['sha256']}")
        return 0
    except (ValueError, OSError, TypeError) as exc:
        print(f"FAIL 写作包：{exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
