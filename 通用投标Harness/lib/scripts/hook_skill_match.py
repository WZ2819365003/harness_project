#!/usr/bin/env python3
"""skill 硬匹配闸（PreToolUse: Write|Edit|MultiEdit）——把"先查skill再动手"从软规矩变硬机制。

背景（示例标段/6 教训）：框架的 skill/asset/同域成品都是被动 playbook，没有任何机制在
"写点对点应答/质量保证/服务方案"时强制先加载对应 skill、用对应脚本、参考对应 asset。
长会话里操作者一跳步，输出闸只查表面形态（颗粒度/词表），全绿灯替跳步背书——skill 未加载、
asset 未参考却"达标"。本闸补这个洞：**写命中 skill 的草稿前，若未确认已加载该 skill，则 exit 2 阻断**，
提示必读的 skill 与必用的脚本/样例；确认加载后 `touch config/.skill_ack_<key>` 再写，一项目一确认。

判据：只看 tool_input.file_path 与本次新增内容，命中触发表即拦。匹配失败/异常一律放行，不误伤。
"""
from __future__ import annotations
import json
import re
import sys
from pathlib import Path

HARNESS_ROOT = Path(__file__).resolve().parent.parent


# ── skill 触发表（行业无关；按"文件名/内容信号 → 必读skill + 必做步骤"登记）──
# key: 确认标记名（config/.skill_ack_<key>）；blocking: 未确认是否 exit 2 硬拦
SKILL_TRIGGERS = [
    dict(key="p2p", name="点对点应答",
         fname=[r"点对点应答", r"逐条应答", r"逐条响应"],
         steps="①通读 skills/点对点应答/SKILL.md，核对S1启用决定及本标规定的位置、格式；"
               "②仅在启用后用 lib/scripts/build_point_to_point.py --build "
               "从招标『技术规范书/采购需求』原文**逐条抽条款**（禁止凭 config/需求清单 二手摘要手写、"
               "禁止转述代替原文摘录）；③优先服从招标原格式，未指定时参照 "
               "assets/templates/点对点应答.template.md，逐条全覆盖后对照条款清单核验不漏。",
         blocking=True),
    dict(key="quality", name="质量保证/进度/承诺（参考 asset+同域成品）",
         fname=[r"质量保证", r"进度计划", r"服务承诺", r"保证措施"],
         steps="①先读 assets/methodology.md 与 assets/examples/、assets/大纲范例/ 对应样例的写法与结构；"
               "②若 参考语料/ 或同域已交付项目有可对照成品，借其写法/颗粒度写厚（借写法不借业务内容）；"
               "③按块级要素契约逐风险/逐场景四件套落齐，别写通用空话。",
         blocking=False),
    dict(key="service", name="服务方案（同域成品优先做写法基准）",
         fname=[r"服务方案", r"技术方案"],
         steps="①先查是否有**同域已认可成品**（assets/领域注册表.md + 参考语料/ + 兄弟项目）；"
               "有→拿它当**写法+格式+颗粒度基准**对照写（内容防火墙：借写法不借业务内容），别从零造；"
               "无同域成品→用范式B，只借格式、原创内容；领域尚未建档时再走 skills/新题材立项。",
         blocking=False),
]


def _new_text(evt: dict) -> str:
    ti = evt.get("tool_input") or {}
    tool = evt.get("tool_name", "")
    if tool == "Write":
        return ti.get("content", "") or ""
    if tool == "Edit":
        return ti.get("new_string", "") or ""
    if tool == "MultiEdit":
        return "\n".join((e.get("new_string", "") or "") for e in (ti.get("edits") or []))
    return ""


def _proj_root(fp: str) -> Path | None:
    try:
        p = Path(fp).resolve()
        for anc in p.parents:
            if (anc / "config").exists() and (anc / "草稿").exists():
                return anc
    except Exception:
        pass
    return None


def evaluate(evt: dict) -> tuple[int, str]:
    tool = evt.get("tool_name", "")
    if tool not in ("Write", "Edit", "MultiEdit"):
        return 0, ""
    fp = (evt.get("tool_input") or {}).get("file_path", "") or ""
    if not fp.endswith(".md") or "草稿" not in fp:
        return 0, ""
    hay = fp + "\n" + _new_text(evt)
    for trig in SKILL_TRIGGERS:
        if any(re.search(pat, hay) for pat in trig["fname"]):
            proj = _proj_root(fp)
            ack = (proj / "config" / f".skill_ack_{trig['key']}") if proj else None
            if ack and ack.exists():
                return 0, ""  # 本项目已确认加载过该 skill，放行
            ack_hint = str(ack) if ack else f"config/.skill_ack_{trig['key']}"
            msg = (f"【skill 硬匹配闸】本次写作命中 skill《{trig['name']}》——"
                   f"动手前必须按 skill 走，别凭印象直接写：\n{trig['steps']}\n"
                   f"确认已通读 skill 并按其流程执行后，先 `touch {ack_hint}` 再写（一项目确认一次）。")
            if trig["blocking"]:
                return 2, msg
            return 0, json.dumps({"hookSpecificOutput": {
                "hookEventName": "PreToolUse", "additionalContext": msg}}, ensure_ascii=False)
    return 0, ""


def main() -> int:
    try:
        raw = sys.stdin.read()
        evt = json.loads(raw) if raw.strip() else {}
        code, out = evaluate(evt)
    except Exception:
        return 0  # 异常不误伤
    if code == 2:
        sys.stderr.write(out + "\n")
        return 2
    if out:
        print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
