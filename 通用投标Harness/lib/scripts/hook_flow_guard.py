#!/usr/bin/env python3
"""流程合规钩子（防"Claude 跳 harness 流程"）。

为什么要它（真实教训）：写作 agent（我）历史上**直接 Write `草稿/*.md`**、绕过
`harness_run.py run s2`，导致门禁清单从没建立、S2 大纲闸从没跑——结构/编号/覆盖问题
到渲染后才暴露。既有 `harness_run.py` 已有阶段门控（前置未 PASS 拒绝进入下一阶段），
但那只在**主动调 harness_run** 时生效；直接 Write 草稿就绕过了。本钩子把那道门控接到
**工具事件层**：一旦落盘 S3 产物而门禁清单里上游阶段未 PASS，就地拦并指回正门。

单一真源：阶段定义、顺序、门控依赖全部 import 自 `harness_run`，不另立一套。
读门禁清单按【被写文件所属项目】定位（不依赖全局 .current_project），对子代理/多项目稳健。

两种事件：
- SessionStart：开场打印流程顺序 + 当前项目门禁状态（"一开始就在后台启动"的提醒）。
- PostToolUse(Write/Edit/MultiEdit)：写 `草稿/*.md` 时做上游门控检查（硬性勾）。

逃生口（留痕）：项目 `config/flow_guard_off` 标志文件存在，或环境变量
`HARNESS_FLOW_GUARD=off` → 只提示不阻断（对应 harness_run 的 --force）。
异常一律不阻断，避免误伤。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HARNESS_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HARNESS_ROOT / "lib" / "scripts"))

try:
    import harness_run  # 单一真源：STAGES / STAGE_ORDER / prior_required
except Exception:
    harness_run = None


def _proj_root_of(fp: str) -> Path | None:
    """…/<项目>/草稿/X.md → <项目>根。找含 config/ 的最近祖先，稳健兜底。"""
    p = Path(fp).resolve()
    for anc in p.parents:
        if (anc / "config").is_dir() or anc.name in ("草稿", "config", "输出", "素材库"):
            # 草稿/config/输出/素材库 的父即项目根
            if anc.name in ("草稿", "config", "输出", "素材库"):
                return anc.parent
            return anc
    return None


def _stage_of_path(fp: str) -> str | None:
    """被写文件属于哪个阶段产物（按 STAGES[*]['products'] 的目录归属，粗匹配即可）。"""
    if "草稿" in fp and fp.endswith(".md"):
        return "s3"
    if fp.endswith("config/大纲.md") or fp.endswith("大纲.md"):
        return "s2"
    return None


def _load_manifest(proj: Path) -> dict:
    f = proj / "config" / "门禁清单.json"
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"stages": {}}


def _bypass_on(proj: Path) -> bool:
    return (proj / "config" / "flow_guard_off").exists() or \
        os.environ.get("HARNESS_FLOW_GUARD", "").lower() == "off"


def _context_payload(event: str, msg: str) -> str:
    return json.dumps({"hookSpecificOutput": {
        "hookEventName": event, "additionalContext": msg}}, ensure_ascii=False)


def _flow_line() -> str:
    if not harness_run:
        return "S0 输入约束 → S1 路由 → S2 大纲深化 → S3 撰写配图 → S4 装配 → S5 终审"
    return " → ".join(f"{s.upper()} {harness_run.STAGES[s]['name']}"
                      for s in harness_run.STAGES)


def handle_session_start() -> tuple[int, str, str]:
    """开场提醒：流程顺序 + 当前项目门禁状态。非阻断。"""
    msg = ["【harness 流程守卫·已就位】写标必须走编排器 `harness_run.py`，别直接 Write 草稿绕闸。",
           "阶段顺序：" + _flow_line()]
    # 当前项目（.current_project）门禁状态，若有
    try:
        cur = HARNESS_ROOT / ".current_project"
        if cur.exists() and harness_run:
            proj = HARNESS_ROOT / cur.read_text(encoding="utf-8").strip()
            man = _load_manifest(proj)
            if man.get("stages"):
                st = "；".join(f"{k}={v.get('result','?')}" for k, v in man["stages"].items())
                msg.append(f"当前项目门禁：{st}")
            else:
                msg.append("当前项目门禁清单为空 —— 尚未跑过任何阶段闸，从 `harness_run.py run s0` 起。")
    except Exception:
        pass
    return 0, _context_payload("SessionStart", "\n".join(msg)), ""


def handle_stop() -> tuple[int, str, str]:
    """Stop 完整性扫描（R3：堵 bash/python 写草稿绕过 Write/Edit 钩子的口子）。
    收尾时看当前项目：草稿存在但门禁清单 S2 未 PASS → 说明草稿可能没走编排器（含 bash 直写）。
    非阻断（Stop 阶段），只勾一下提示补跑核对。"""
    try:
        cur = HARNESS_ROOT / ".current_project"
        if not (cur.exists() and harness_run):
            return 0, "", ""
        proj = HARNESS_ROOT / cur.read_text(encoding="utf-8").strip()
        drafts = list((proj / "草稿").glob("*.md")) if (proj / "草稿").is_dir() else []
        if not drafts:
            return 0, "", ""
        man = _load_manifest(proj)
        unmet = [pre for pre in harness_run.prior_required("s3")
                 if (man["stages"].get(pre) or {}).get("result") != "PASS"]
        if unmet:
            names = "、".join(f"{p}({harness_run.STAGES[p]['name']})" for p in unmet)
            msg = (f"【流程守卫·完整性提醒】项目有 {len(drafts)} 份草稿，但门禁清单上游未 PASS：{names}。"
                   f"若草稿是 bash/python 直写（绕过 Write/Edit 钩子）或没走编排器，"
                   f"补跑 `harness_run.py run s2`（及 s3 verify_bid）核对再交付；确系配套片段可留 config/flow_guard_off。")
            return 0, _context_payload("Stop", msg), ""
    except Exception:
        pass
    return 0, "", ""


def handle_post_tool(evt: dict) -> tuple[int, str, str]:
    if evt.get("tool_name", "") not in ("Write", "Edit", "MultiEdit"):
        return 0, "", ""
    fp = (evt.get("tool_input") or {}).get("file_path", "") or ""
    stage = _stage_of_path(fp)
    if stage != "s3":               # 目前只门控 S3 撰写（最常被绕过的一环）
        return 0, "", ""
    proj = _proj_root_of(fp)
    if not proj or not harness_run:
        return 0, "", ""

    man = _load_manifest(proj)
    # 上游有闸阶段（主要是 s2）是否 PASS —— 只看 result，钩子层不做指纹/传递失效（那是 harness_run 的活）
    unmet = []
    for pre in harness_run.prior_required("s3"):
        rec = man["stages"].get(pre)
        if not rec or rec.get("result") != "PASS":
            unmet.append((pre, harness_run.STAGES[pre]["name"], rec.get("result", "未运行") if rec else "未运行"))
    if not unmet:
        return 0, "", ""

    detail = "；".join(f"{p}（{n}）={r}" for p, n, r in unmet)
    guide = (
        f"【流程守卫·勾你一下】你在写 S3 草稿（{Path(fp).name}），但门禁清单里上游阶段未 PASS：{detail}。\n"
        f"这正是「跳 harness 流程」——直接 Write 草稿绕过了编排器。按规矩：\n"
        f"  1) 先 `python3 lib/scripts/harness_run.py run s2`（跑大纲/深化闸，写门禁清单）；\n"
        f"  2) S2 PASS 后再逐块撰写。\n"
        f"确需先落草稿（如刚在建大纲的配套片段），touch `config/flow_guard_off` 或设 HARNESS_FLOW_GUARD=off 越过（留痕）。"
    )
    if _bypass_on(proj):
        return 0, _context_payload("PostToolUse", "（流程守卫已被 flow_guard_off 放行，仅提示）\n" + guide), ""
    return 2, "", guide            # 硬性：阻断并把理由回传


def main() -> int:
    try:
        raw = sys.stdin.read()
        evt = json.loads(raw) if raw.strip() else {}
        event = evt.get("hook_event_name", "") or evt.get("hookEventName", "")
        if event == "SessionStart":
            code, out, err = handle_session_start()
        elif event == "Stop":
            code, out, err = handle_stop()
        else:
            code, out, err = handle_post_tool(evt)
    except Exception as e:
        code, out, err = 0, "", ""
        sys.stderr.write(f"【流程守卫异常】{e}。为避免误伤，本次不阻断。\n")
    if out:
        print(out)
    if err:
        sys.stderr.write(err + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
