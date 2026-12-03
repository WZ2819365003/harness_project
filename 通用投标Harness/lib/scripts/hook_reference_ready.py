#!/usr/bin/env python3
"""写前兜底闸（PreToolUse: Write|Edit）：范式A 项目里，动笔写/改草稿前，
确保"业务素材库 + 成品范例切片 + 映射表锁定 + 样板确认"齐备。

这是④兜底闸的"写前"一环：①切片(slice_reference_to_md)②编排(逐块深写)③契约(方法论)
都靠"对着成品写"，本闸保证写的时候成品确实在手。
范式 A 草稿写作缺前置项时返回非 0，阻断凭印象泛写。

输入：PreToolUse 的 JSON（stdin），含 tool_name 与 tool_input.file_path。
输出：未就绪时打印 {"hookSpecificOutput":{"additionalContext":...}}；否则不输出。
"""
from __future__ import annotations
import json
import sys
from pathlib import Path

HARNESS_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HARNESS_ROOT / "scripts"))
import harness_doctor  # noqa: E402
from check_refined_outline import check as check_refined_outline  # noqa: E402
from project_route import outline_refinement_profile, requires_outline_refinement  # noqa: E402


DEEP_WRITING_CONTEXT = (
    "【写作深度契约·专业性与颗粒度】写草稿时禁止只列功能名或用表格替代正文。"
    "写作必须采用两阶段：第一阶段完成正文与必要[TABLE]表格，不插[IMAGE]/[IMAGE_ASSET]，"
    "先把每个功能/方案写到业务场景、对象字段、规则接口、异常闭环和验收痕迹；"
    "第二阶段再按正文内容补图片，让图、表和正文共同解释技术过程，而不是相互替代。"
    "若一个上级功能包含多个子功能，必须采用“总述 + 子功能逐段展开”："
    "先说明该功能在业务链路中的作用，再让每个子功能单独成段。"
    "每个功能点至少落到业务场景、操作对象、关键字段/指标、处理规则/算法/接口、"
    "异常/权限/闭环、业务输出/验收痕迹。"
    "全景监控、驾驶舱、交易看板、需求响应执行监视、微网全景、运维工作台等复杂可视功能，"
    "第一阶段先写清页面布局、核心指标、地图/曲线/拓扑/表格区、筛选下钻与告警/工单/结算联动；"
    "第二阶段再配置实况图图位。"
    "实施、运维、售后、培训、应急、人员、质保等服务方案块，三级标题先总述，多个真实独立要素再拆四级；"
    "三级只有一个要素不深化，直接在本级展开，不因篇幅长就强拆。培训计划按目标、对象、内容、形式、实施、保障、考核等真实要素组织，"
    "第二阶段再补对象矩阵、内容模块表、实施计划表、考核指标表和体系图。"
)

OUTLINE_REFINEMENT_CONTEXT = (
    "【大纲深化写作指引】正文写作必须以 config/深化大纲.md 为施工图。"
    "关键技术单元先讲方法原理、输入和实施步骤，再结合项目或属地实际应用该方法，"
    "随后用已绑定的数据、图表和文字展示应用结果，解读结果并形成方向、优先级或实施路径。"
    "方法和结果可在同一小节自然闭合，不要求机械拆成独立成果章节；"
    "不得使用写作脚手架字样，不得用边界说明替代有依据的分析判断。"
)

def data_root() -> Path:
    cp = HARNESS_ROOT / ".current_project"
    try:
        if cp.exists():
            rel = cp.read_text(encoding="utf-8").strip()
            if rel:
                p = (HARNESS_ROOT / rel).resolve()
                if p.exists():
                    return p
    except Exception:
        pass
    return HARNESS_ROOT


def payload(msg: str, blocking: bool = False) -> str:
    """把提醒回注给 Claude。blocking=True 时配合非 0 exit 阻断写入。"""
    data = {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "additionalContext": msg,
    }}
    if blocking:
        data["blocking"] = True
    return json.dumps(data, ensure_ascii=False)


def evaluate_event(evt: dict, root: Path | None = None, harness_root: Path = HARNESS_ROOT) -> tuple[int, str]:
    tool = evt.get("tool_name", "")
    if tool not in ("Write", "Edit", "MultiEdit"):
        return 0, ""
    fp = (evt.get("tool_input") or {}).get("file_path", "") or ""
    if not fp.endswith(".md") or "草稿" not in fp:
        return 0, ""  # 只管写草稿 md

    droot = root or data_root()
    cfg_path = droot / "config" / "项目配置.json"
    if not cfg_path.exists():
        return 0, ""
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception:
        return 0, ""

    refinement_enabled = requires_outline_refinement(cfg)
    refinement_profile = outline_refinement_profile(cfg)
    if refinement_enabled:
        refined = check_refined_outline(droot)
        if not refined.passed:
            msg = (f"【写前兜底·大纲深化·{refinement_profile}·blocking】正文写作前必须按当前路由完成深化大纲（单要素三级直接作叶子）：\n- "
                   + "\n- ".join(refined.errors)
                   + "\n先运行 深化大纲 技能并通过 check_refined_outline.py，再生成写作任务。\n\n"
                   + OUTLINE_REFINEMENT_CONTEXT)
            return 2, payload(msg, blocking=True)

    fanshi = str(cfg.get("范式", ""))
    if not fanshi.strip().upper().startswith("A"):
        return 0, payload(DEEP_WRITING_CONTEXT + (OUTLINE_REFINEMENT_CONTEXT if refinement_enabled else ""))

    checks = harness_doctor.run_checks(droot, harness_root)
    blocking = [c for c in checks if c.level == "ERROR"]
    if not blocking:
        return 0, payload(DEEP_WRITING_CONTEXT + (OUTLINE_REFINEMENT_CONTEXT if refinement_enabled else ""))

    gaps = [f"[{c.code}] {c.message}" for c in blocking]
    msg = (
        "【写前兜底·范式A·blocking】正要写草稿，但写作前置项未就绪，"
        "继续写会凭印象泛写、达不到成品颗粒度：\n- " + "\n- ".join(gaps) +
        "\n先补齐业务素材库、映射表锁定、样板确认、写作任务清单和格式参考材料包，再按 active 块逐块写。\n\n" +
        DEEP_WRITING_CONTEXT + (OUTLINE_REFINEMENT_CONTEXT if refinement_enabled else "")
    )
    return 2, payload(msg, blocking=True)


def main() -> int:
    try:
        raw = sys.stdin.read()
        evt = json.loads(raw) if raw.strip() else {}
        code, out = evaluate_event(evt)
    except Exception as e:
        code, out = 0, payload(f"【写前兜底异常】{e}。为避免误伤，本次不阻断。")
    if out:
        print(out)
    return code


if __name__ == "__main__":
    sys.exit(main())
