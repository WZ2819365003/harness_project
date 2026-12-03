#!/usr/bin/env python3
"""一次成稿审的轻量记录检查，由 verify_bid 在终稿入口调用。

V3只读取完成标志和待处理状态，不比较源稿哈希，不要求修订后的语义复审。
check(draft, report_dir)保留旧接口供显式迁移/兼容调用，默认CLI不使用其哈希门控。

用法：python3 lib/scripts/check_editorial_review.py [--final] [草稿.md ...]
  不给草稿则扫当前项目 草稿/*.md（跳过下划线/波浪号开头的临时件）。
V3 记录契约：config/成稿审查.json 至少包含 ``{"completed": true}``。
缺少新记录时，仍接受已有整章记录作为迁移兼容；新记录存在且 completed=false，或含待处理问题，终审阻断。
不再以 SHA-256 或逐问题关闭证明阻断 V3。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import DATA_ROOT  # noqa: E402

HEX_RE = re.compile(r"\b[0-9a-f]{64}\b")
PASS_RE = re.compile(r"整章编辑审查通过")
OPEN_RE = re.compile(r"需修订|未完成审查|尚未修订|未执行修订后复审")


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def verdict_lines(text: str) -> str:
    """只看含“结论”的行判通过与否——SOP 正文会引用“需修订/未完成”等措辞，通读全文会误判。"""
    return "\n".join(ln for ln in text.splitlines() if "结论" in ln)


def check(draft: Path, report_dir: Path) -> tuple[str, str]:
    """返回 (状态, 说明)。状态：OK / MISS / NOHASH / STALE / OPEN。"""
    rep = report_dir / f"{draft.stem}.md"
    if not rep.exists():
        return "MISS", f"{draft.name}：无整章编辑审查记录（应在 {report_dir.name}/{draft.stem}.md）"
    text = rep.read_text(encoding="utf-8", errors="ignore")
    hashes = set(HEX_RE.findall(text))
    if not hashes:
        return "NOHASH", f"{draft.name}：审查记录未登记源文件 SHA-256（用 shasum -a 256，不能凭空填）"
    if sha256(draft) not in hashes:
        return "STALE", f"{draft.name}：记录登记的 SHA-256 ≠ 当前草稿——源稿已变，旧结论失效，须复审"
    vl = verdict_lines(text)
    if OPEN_RE.search(vl) and not PASS_RE.search(vl):
        return "OPEN", f"{draft.name}：结论为需修订/未完成，仍有未闭合项"
    if not (PASS_RE.search(vl) or PASS_RE.search(text)):
        return "OPEN", f"{draft.name}：记录未见「整章编辑审查通过」结论"
    return "OK", f"{draft.name}：整章编辑审查通过，记录与当前源稿一致"


def _exempt() -> bool:
    try:
        cfg = json.loads((DATA_ROOT / "config" / "项目配置.json").read_text(encoding="utf-8"))
        return bool(cfg.get("允许整章审豁免"))
    except Exception:
        return False


def check_completed_record(record_path: Path) -> tuple[str, str]:
    """Check the bounded V3 record without re-reviewing or hashing drafts."""
    if not record_path.exists():
        return "MISS", "无 config/成稿审查.json（需记录一次 completed=true 的成稿审查）"
    try:
        data = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return "INVALID", f"成稿审查记录不可解析：{exc.__class__.__name__}"
    if not isinstance(data, dict):
        return "INVALID", "成稿审查记录应为JSON对象"
    if data.get("completed") is not True:
        return "OPEN", "成稿审查记录 completed 不为 true"
    pending = [item for item in data.get("issues", [])
               if isinstance(item, dict) and item.get("status") == "待处理"]
    if pending:
        return "OPEN", f"成稿审查仍有 {len(pending)} 项待处理问题"
    return "OK", "V3 成稿审查记录 completed=true"


def main() -> int:
    ap = argparse.ArgumentParser(description="一次成稿审记录：只确认完成标志和待处理状态，不复审、不核SHA")
    ap.add_argument("drafts", nargs="*")
    ap.add_argument("--final", action="store_true", help="终稿：缺记录、未完成或仍待处理时提示完成一次成稿审")
    a = ap.parse_args()
    if a.drafts:
        drafts = [Path(d) for d in a.drafts]
    else:
        dd = DATA_ROOT / "草稿"
        drafts = [p for p in sorted(dd.glob("*.md")) if not p.name.startswith(("_", "~"))] if dd.exists() else []
    report_dir = DATA_ROOT / "config" / "整章编辑审查"
    if not drafts:
        print("（无草稿，跳过整章编辑审查记录闸）")
        return 0
    # V3's single record is the primary contract.  Existing per-draft reports
    # are accepted as a migration fallback, but their legacy hashes are not
    # revalidated here.
    v3_state, v3_msg = check_completed_record(DATA_ROOT / "config" / "成稿审查.json")
    if v3_state != "MISS":
        if v3_state == "OK":
            print("✅ " + v3_msg)
            return 0
        print(("❌ " if a.final else "⚠️ ") + v3_msg)
        return 2 if a.final else 0

    legacy_reports = [report_dir / f"{d.stem}.md" for d in drafts]
    if any(p.exists() for p in legacy_reports):
        print("⚠️ 未找到 V3 成稿审查.json；接受既有整章审查记录作为迁移兼容（不复核 SHA）")
        return 0

    # Missing records are intentionally a warning during drafting, and a
    # single explicit final-action blocker at delivery.
    print(("❌ " if a.final else "⚠️ ") + "缺少 config/成稿审查.json（需记录一次 completed=true 的成稿审查）")
    return 2 if a.final else 0

if __name__ == "__main__":
    sys.exit(main())
