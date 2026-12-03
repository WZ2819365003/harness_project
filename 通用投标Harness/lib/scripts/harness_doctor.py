#!/usr/bin/env python3
"""Harness 开工/交付预检。

只读检查，不修改文件。目标是在进入五角色流水线前发现：
- inputs/ 归档清单缺失或必备三件不齐
- 归档清单主文件路径不存在
- 项目配置仍指向 输入/ 下的原始模板，而非 inputs/标书模板/
- 范式A项目的参考成品目录不可读
- 知识库导出戳（参考语料/KB_EXPORT_STAMP.json）与磁盘不符：知识库导出的文件（图表密度基准/新语料）被手改，
  或冻结参考语料（D7）被改/删/增。只读戳比 sha256，不 import 知识库代码。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT, HARNESS_ROOT  # noqa: E402


@dataclass(frozen=True)
class Check:
    level: str
    code: str
    message: str


REQUIRED_INPUTS = ("招标文件", "技术规范书", "标书模板")
DIR_RE = re.compile(r"参考语料/([^/\s、,，|）)]+)/")
RANGE_RE = re.compile(r"(\d{4})\s*[~～\-—]\s*(\d{4})")
SEQ_RE = re.compile(r"\d{4}")
ACTIVE_STATUS = {"active", "当前", "进行中", "写作中"}
KB_STAMP_REL = "参考语料/KB_EXPORT_STAMP.json"
KB_CHECK_CMD = "cd ../知识库抽取harness && ./kb 导出 --target 投标 --check"
_STAMP_JUNK = {".DS_Store"}


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"{path} JSON 解析失败: {e}") from e


def _resolve_project_path(root: Path, rel_or_abs: str | None) -> Path | None:
    if not rel_or_abs:
        return None
    p = Path(rel_or_abs)
    return p if p.is_absolute() else root / p


def _resolve_ref_dir(root: Path, harness_root: Path, cfg: dict) -> Path | None:
    configured = cfg.get("参考成品目录")
    if not configured:
        return None
    raw = Path(configured)
    candidates = [raw] if raw.is_absolute() else [root / raw, harness_root / raw]
    for c in candidates:
        if c.exists():
            return c
    return candidates[0]


def _resolve_mapping_path(root: Path, cfg: dict) -> Path:
    rel = str(cfg.get("映射表", "config/映射表.md"))
    p = Path(rel)
    return p if p.is_absolute() else root / p


def _is_fanshi_a(cfg: dict) -> bool:
    return str(cfg.get("范式", "")).strip().upper().startswith("A") or bool(cfg.get("参考成品目录"))


def _project_config_path(root: Path, cfg: dict, key: str, default: str) -> Path:
    rel = str(cfg.get(key, default))
    p = Path(rel)
    return p if p.is_absolute() else root / p


def _split_md_table_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _is_separator_row(cells: list[str]) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell or "") for cell in cells)


def _parse_writing_task_rows(text: str) -> list[dict[str, str]]:
    table_rows = []
    for line in text.splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = _split_md_table_row(line)
        if _is_separator_row(cells):
            continue
        table_rows.append(cells)
    if not table_rows:
        return []

    header = table_rows[0]
    rows: list[dict[str, str]] = []
    for raw in table_rows[1:]:
        row = {header[i]: raw[i] if i < len(raw) else "" for i in range(len(header))}
        rows.append(row)
    return rows


def _is_active_task(row: dict[str, str]) -> bool:
    status = (row.get("状态") or row.get("status") or "").strip().lower()
    return status in ACTIVE_STATUS


def _active_task_id(row: dict[str, str]) -> str:
    return (row.get("块ID") or row.get("任务ID") or row.get("id") or "").strip()


def _task_reference_path(root: Path, row: dict[str, str], task_id: str) -> Path:
    configured = (row.get("格式参考") or row.get("reference") or "").strip().strip("`")
    rel = configured or f"config/retrieval_log/{task_id}.md"
    p = Path(rel)
    return p if p.is_absolute() else root / p


def _mapping_reference_targets(md_text: str) -> list[tuple]:
    """从 config/映射表.md 抽出锁定规格。
    返回 ('seq', 目录, 序号) 或 ('range', 目录, 起, 止)。
    区间与显式单号分开：区间天然有跳号（成品编号不连续），不能逐号苛求存在。"""
    dir_marks = [(m.start(), m.group(1)) for m in DIR_RE.finditer(md_text)]
    if not dir_marks:
        return []

    def dir_for(pos: int) -> str:
        current = dir_marks[0][1]
        for start, name in dir_marks:
            if start <= pos:
                current = name
            else:
                break
        return current

    specs: list[tuple] = []
    consumed: set[tuple[int, int]] = set()
    for m in RANGE_RE.finditer(md_text):
        consumed.add((m.start(1), m.end(1)))
        consumed.add((m.start(2), m.end(2)))
        specs.append(("range", dir_for(m.start()), int(m.group(1)), int(m.group(2))))
    for m in SEQ_RE.finditer(md_text):
        if any(s <= m.start() < e for s, e in consumed):
            continue
        specs.append(("seq", dir_for(m.start()), int(m.group())))
    return specs


def _has_reference_segment(root: Path, harness_root: Path, corpus_dir: str, seq: int) -> bool:
    for corpus_root in (harness_root / "参考语料", root / "参考语料"):
        if any((corpus_root / corpus_dir).glob(f"{seq:04d}_*.md")):
            return True
    return False


def _check_mapping(root: Path, harness_root: Path, cfg: dict) -> list[Check]:
    checks: list[Check] = []
    level = "ERROR" if _is_fanshi_a(cfg) else "WARN"
    mapping_path = _resolve_mapping_path(root, cfg)
    if not mapping_path.exists():
        checks.append(Check(level, "mapping_missing", f"范式A映射表不存在：{mapping_path}"))
        return checks

    try:
        text = mapping_path.read_text(encoding="utf-8")
    except Exception as e:
        checks.append(Check(level, "mapping_unreadable", f"映射表不可读：{mapping_path}（{e}）"))
        return checks

    if "参考语料/" not in text:
        checks.append(Check(level, "mapping_not_locked", f"映射表未锁定到参考语料：{mapping_path.relative_to(root)}"))
        return checks

    specs = _mapping_reference_targets(text)
    if not specs:
        checks.append(Check(level, "mapping_reference_unparseable", f"映射表包含参考语料，但未解析到 4 位切片序号：{mapping_path.relative_to(root)}"))
        return checks

    unresolved = []
    for spec in specs:
        if spec[0] == "seq":
            _, corpus_dir, seq = spec
            if not _has_reference_segment(root, harness_root, corpus_dir, seq):
                unresolved.append(f"参考语料/{corpus_dir}/{seq:04d}_*.md")
        else:  # range：容忍跳号，整段一个都解析不到才算锁错
            _, corpus_dir, lo, hi = spec
            if not any(_has_reference_segment(root, harness_root, corpus_dir, n) for n in range(lo, hi + 1)):
                unresolved.append(f"参考语料/{corpus_dir}/{lo:04d}~{hi:04d}（整段缺失）")
    if unresolved:
        preview = "、".join(unresolved[:8])
        suffix = f" 等 {len(unresolved)} 项" if len(unresolved) > 8 else ""
        checks.append(Check(level, "mapping_reference_unresolved", f"映射表锁定的参考切片不存在：{preview}{suffix}"))
    return checks


def _check_writing_prerequisites(root: Path, cfg: dict) -> list[Check]:
    checks: list[Check] = []
    if not _is_fanshi_a(cfg):
        return checks

    material_path = _project_config_path(root, cfg, "业务素材库", "config/业务素材库.md")
    if not material_path.exists():
        checks.append(Check("ERROR", "business_material_missing", f"范式A写作前缺少业务素材库：{material_path}"))

    sample_path = _project_config_path(root, cfg, "样板确认", "config/样板确认.md")
    if not sample_path.exists():
        checks.append(Check("ERROR", "sample_confirmation_missing", f"重点章铺开前缺少样板确认文件：{sample_path}"))
    else:
        try:
            sample_text = sample_path.read_text(encoding="utf-8")
        except Exception as e:
            checks.append(Check("ERROR", "sample_confirmation_unreadable", f"样板确认文件不可读：{sample_path}（{e}）"))
        else:
            if "已确认" not in sample_text:
                checks.append(Check("ERROR", "sample_confirmation_unconfirmed", f"样板确认文件未标记已确认：{sample_path}"))

    task_path = _project_config_path(root, cfg, "写作任务清单", "config/写作任务清单.md")
    if not task_path.exists():
        checks.append(Check("ERROR", "writing_task_list_missing", f"范式A逐块写作前缺少写作任务清单：{task_path}"))
        return checks

    try:
        task_text = task_path.read_text(encoding="utf-8")
    except Exception as e:
        checks.append(Check("ERROR", "writing_task_list_unreadable", f"写作任务清单不可读：{task_path}（{e}）"))
        return checks

    active_rows = [row for row in _parse_writing_task_rows(task_text) if _is_active_task(row)]
    if not active_rows:
        checks.append(Check("ERROR", "writing_task_active_missing", f"写作任务清单没有 active 块：{task_path}"))
        return checks
    if len(active_rows) > 1:
        checks.append(Check("ERROR", "writing_task_active_multiple", f"写作任务清单只能有一个 active 块，当前有 {len(active_rows)} 个：{task_path}"))
        return checks

    task_id = _active_task_id(active_rows[0])
    if not task_id:
        checks.append(Check("ERROR", "writing_task_id_missing", f"active 行缺少块ID：{task_path}"))
        return checks
    reference_path = _task_reference_path(root, active_rows[0], task_id)
    if not reference_path.exists():
        checks.append(Check("ERROR", "format_reference_missing", f"active 块 {task_id} 缺少格式参考材料包：{reference_path}"))
    else:
        # 文件存在 ≠ 真的召回了格式参考：必须含 [格式参考] 条目，且不能是"未召回"。
        try:
            ref_text = reference_path.read_text(encoding="utf-8")
        except Exception:
            ref_text = ""
        if "[格式参考]" not in ref_text or "未召回格式参考" in ref_text:
            checks.append(Check("ERROR", "format_reference_empty",
                                f"active 块 {task_id} 的格式参考材料为空/未召回（无 [格式参考] 条目）：{reference_path}"))
    return checks


def _preview(items: list[str], n: int = 8) -> str:
    return "、".join(items[:n]) + (f" 等 {len(items)} 项" if len(items) > n else "")


def _stamp_mismatches(harness_root: Path, entries: dict) -> list[str]:
    """戳里 {相对路径: sha256} vs 磁盘：返回 "改：<rel>" / "缺：<rel>" 列表。"""
    out = []
    for rel, sha in sorted(entries.items()):
        p = harness_root / rel
        if not p.is_file():
            out.append(f"缺：{rel}")
        elif hashlib.sha256(p.read_bytes()).hexdigest() != sha:
            out.append(f"改：{rel}")
    return out


def _frozen_extras(harness_root: Path, frozen: dict) -> list[str]:
    """冻结目录里多出来的文件（新语料必须进知识库的新目录，不能往冻结目录追加）。忽略 .DS_Store 与 .history/。"""
    out = []
    for d in sorted({Path(rel).parent for rel in frozen}):
        base = harness_root / d
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file() or p.name in _STAMP_JUNK or ".history" in p.relative_to(base).parts:
                continue
            rel = p.relative_to(harness_root).as_posix()
            if rel not in frozen:
                out.append(f"多：{rel}")
    return out


def _check_kb_export_stamp(harness_root: Path) -> list[Check]:
    """知识库导出戳只读核对（知识库计划 v2 §八：下游 doctor 只读戳、不依赖知识库代码）。

    - 戳缺失 → WARN：参考语料/ 在 .gitignore、只在本机，换机/fresh clone 时语料与戳一起缺；
    - files（知识库生成的 assets/图表密度基准.json 与知识库新语料目录）sha256 不符/缺失 → ERROR kb_export_drift；
      投标导出没有 merge 手工键，戳里记的就是整文件 sha256；
    - frozen（D7 冻结的 6 个切片目录）sha256 不符/缺失，或冻结目录多出文件 → ERROR kb_frozen_changed。
      写法样板库是人工维护的手写样板，不在 frozen 段里，手改不报。
    """
    stamp_path = harness_root / KB_STAMP_REL
    if not stamp_path.exists():
        return [Check("WARN", "kb_stamp_missing",
                      f"缺 {KB_STAMP_REL}：参考语料/图表密度基准未经知识库导出认领（换机时语料与戳一起缺）；"
                      "在知识库 harness 跑 ./kb seed --from 投标 && ./kb 导出 --target 投标 --write")]
    try:
        stamp = json.loads(stamp_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return [Check("ERROR", "kb_stamp_invalid", f"{KB_STAMP_REL} 不可读/JSON 解析失败：{e}")]
    if not isinstance(stamp, dict) or stamp.get("kind") != "kb_export_stamp" or stamp.get("target") != "投标":
        return [Check("ERROR", "kb_stamp_invalid", f"{KB_STAMP_REL} 不是投标的知识库导出戳（kind/target 不符）")]

    checks: list[Check] = []
    drift = _stamp_mismatches(harness_root, stamp.get("files") or {})
    if drift:
        checks.append(Check("ERROR", "kb_export_drift",
                            f"知识库导出的文件与导出戳 sha256 不符（手改或旧脚本重写）：{_preview(drift)}；"
                            f"别在投标侧改，回知识库重导出：{KB_CHECK_CMD}"))
    frozen = stamp.get("frozen")
    if not isinstance(frozen, dict) or not frozen:
        checks.append(Check("WARN", "kb_stamp_no_frozen",
                            f"{KB_STAMP_REL} 没有 frozen 段，冻结参考语料无从核对；回知识库重导出一次"))
    else:
        changed = _stamp_mismatches(harness_root, frozen) + _frozen_extras(harness_root, frozen)
        if changed:
            checks.append(Check("ERROR", "kb_frozen_changed",
                                f"冻结参考语料被改/删/增（D7：映射表按 4 位序号锁定，不许重切或往冻结目录追加）：{_preview(changed)}；"
                                "从异地备份恢复原文件，新成品走知识库新目录（见 slice_reference_to_md.py 的提示），"
                                f"核对：{KB_CHECK_CMD}"))
    return checks


def run_checks(root: Path = DATA_ROOT, harness_root: Path = HARNESS_ROOT) -> list[Check]:
    checks: list[Check] = []

    manifest_path = root / "inputs" / "归档清单.json"
    if not manifest_path.exists():
        checks.append(Check("ERROR", "manifest_missing", f"缺少 {manifest_path.relative_to(root)}，请先运行 harness_start/preprocess_inputs"))
    else:
        try:
            manifest = _load_json(manifest_path)
        except ValueError as e:
            checks.append(Check("ERROR", "manifest_invalid", str(e)))
            manifest = {}

        required = manifest.get("必备检查", {})
        has_tender = bool(required.get("招标文件"))
        for name in REQUIRED_INPUTS:
            if required.get(name):
                continue
            # 技术规范书常并入招标文件（单文件招标）：招标文件在则降为提示、不阻断
            if name == "技术规范书" and has_tender:
                checks.append(Check("WARN", "spec_folded_in_tender", "未单列技术规范书——若采购需求/技术规范已并入招标文件即可，确认评分项与需求覆盖到位"))
            else:
                checks.append(Check("ERROR", f"required_{name}_missing", f"归档清单显示必备输入缺失：{name}"))

        primary = manifest.get("主文件", {})
        for name in REQUIRED_INPUTS:
            if name == "技术规范书" and not primary.get(name) and has_tender:
                continue  # 已在上面以 WARN 提示并入招标文件
            p = _resolve_project_path(root, primary.get(name))
            if not p:
                checks.append(Check("ERROR", f"primary_{name}_missing", f"归档清单缺少主文件路径：{name}"))
            elif not p.exists():
                checks.append(Check("ERROR", f"primary_{name}_not_found", f"归档清单主文件不存在：{p}"))

    cfg_path = root / "config" / "项目配置.json"
    cfg = {}
    if cfg_path.exists():
        try:
            cfg = _load_json(cfg_path)
        except ValueError as e:
            checks.append(Check("ERROR", "project_config_invalid", str(e)))
    else:
        checks.append(Check("WARN", "project_config_missing", "缺少 config/项目配置.json；规划者阶段应补齐"))

    if cfg:
        template = cfg.get("框架模板") or cfg.get("填充目标模板")
        normalized_template = str(template).lstrip("./") if template else ""
        if normalized_template.startswith("输入/"):
            checks.append(Check("WARN", "template_points_to_raw_input", f"项目配置模板仍指向原始投放区：{template}；建议改为 inputs/标书模板/ 下主文件"))

        if _is_fanshi_a(cfg):
            checks.extend(_check_writing_prerequisites(root, cfg))
            ref_dir = _resolve_ref_dir(root, harness_root, cfg)
            if ref_dir and not ref_dir.exists():
                checks.append(Check("WARN", "reference_dir_missing", f"范式A参考成品目录不可读：{ref_dir}"))
            elif ref_dir and not list(ref_dir.glob("*.docx")):
                checks.append(Check("WARN", "reference_docx_missing", f"参考成品目录没有 docx：{ref_dir}"))
            checks.extend(_check_mapping(root, harness_root, cfg))

    checks.extend(_check_kb_export_stamp(harness_root))
    return checks


def main() -> int:
    ap = argparse.ArgumentParser(description="检查当前活动项目是否满足 Harness 开工/交付前置条件")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出检查结果")
    args = ap.parse_args()

    checks = run_checks()
    if args.json:
        print(json.dumps([c.__dict__ for c in checks], ensure_ascii=False, indent=2))
    else:
        print("=" * 60)
        print("Harness Doctor")
        print("=" * 60)
        if not checks:
            print("OK：未发现阻断项或预警。")
        else:
            for c in checks:
                mark = "❌" if c.level == "ERROR" else "⚠️"
                print(f"{mark} [{c.code}] {c.message}")
        print("=" * 60)

    return 2 if any(c.level == "ERROR" for c in checks) else 0


if __name__ == "__main__":
    sys.exit(main())
