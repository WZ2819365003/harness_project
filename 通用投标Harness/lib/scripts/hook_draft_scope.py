#!/usr/bin/env python3
"""写后结构闸（PostToolUse: Write|Edit|MultiEdit）：写作者刚落盘一份草稿 md 后，
立刻跑 check_draft_scope，把"哪块不合格 + 为什么 + 往哪改"回传给写作者 agent，
方便就地迭代，而不是等人工事后才发现机械化平铺。

这是把 check_draft_scope 从"手动审查脚本"接成"自动写后闸"的一环。
PostToolUse 默认作为"第一阶段正文闸"运行：写作者落盘正文时先检查结构、层次和文本颗粒度；
第二阶段插入图表后，再手动运行 `check_draft_scope.py --stage visual` 检查图表与提示词质量。

正文闸的职责：
- 结构性 ERROR（服务方案缺四级标题 / 功能模块没拆子功能 / 培训不成套 / 样板占位残留）
  → 写到 stderr 并 exit 2，作为阻断理由回传 Claude，逼写作者改了再继续。
- 仅 WARN（颗粒度偏薄等提示）→ 以 additionalContext 注入，不阻断。

只管 `草稿/` 下的 .md，其它文件一律放行。异常不阻断，避免误伤。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HARNESS_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HARNESS_ROOT / "scripts"))
import check_draft_scope  # noqa: E402
import check_visual_anchors  # noqa: E402


def _new_text(evt: dict) -> str:
    """抽取本次 Write/Edit/MultiEdit 实际新增的文本（delta），用于单次新增范围闸。"""
    ti = evt.get("tool_input") or {}
    tool = evt.get("tool_name", "")
    if tool == "Write":
        return ti.get("content", "") or ""
    if tool == "Edit":
        return ti.get("new_string", "") or ""
    if tool == "MultiEdit":
        return "\n".join((e.get("new_string", "") or "") for e in (ti.get("edits") or []))
    return ""


def _context_payload(msg: str) -> str:
    return json.dumps({"hookSpecificOutput": {
        "hookEventName": "PostToolUse",
        "additionalContext": msg,
    }}, ensure_ascii=False)


def evaluate_event(evt: dict) -> tuple[int, str, str]:
    """返回 (exit_code, stdout, stderr)。exit 2 = 阻断并把 stderr 当理由回传。"""
    tool = evt.get("tool_name", "")
    if tool not in ("Write", "Edit", "MultiEdit"):
        return 0, "", ""
    fp = (evt.get("tool_input") or {}).get("file_path", "") or ""
    if not fp.endswith(".md") or "草稿" not in fp:
        return 0, "", ""

    path = Path(fp)
    if not path.exists():
        return 0, "", ""
    try:
        text = path.read_text(encoding="utf-8")
    except Exception:
        return 0, "", ""

    # 阶段判定：写后自动闸默认跑第一阶段正文检查（避免正文填充期因尚未插图表而误拦）；
    # 项目 config/visual_stage 标志文件存在 → 切换为第二阶段图表闸（检查图表/提示词质量，
    # 不再把 [IMAGE]/[TABLE] 标记当误插）。与 config/scope_strict 同一套"流程级标志"机制：
    # 图表增强 skill 进入第二阶段时 touch config/visual_stage、出件后 rm。
    stage = "text"
    proj_root = Path(fp).resolve().parent.parent  # …/项目/草稿/X.md → 项目根
    try:
        if (proj_root / "config" / "visual_stage").exists():
            stage = "visual"
    except Exception:
        pass

    issues = check_draft_scope.check_draft(text, stage=stage)
    if stage == "visual":
        issues = issues + [
            check_draft_scope.Issue("ERROR", item.code, f"第{item.line}行：{item.message}")
            for item in check_visual_anchors.check_text(text)
        ]
    # 串味硬闸：黑名单词落盘即拦（两阶段都查；黑名单加载失败不阻断）。
    try:
        import leak_words
        words = leak_words.load_leak_words(proj_root / "config")
        issues = issues + check_draft_scope.check_leak_words(text, words)
    except Exception:
        pass
    # 成本边界闸：招标未要求的加人（AB角/备岗/全员驻场）、公式、自设100%指标落盘即拦/提示。
    try:
        cfg = proj_root / "config"
        issues = issues + check_draft_scope.check_overcommit(
            text, check_draft_scope.load_tender_corpus(cfg), check_draft_scope._cfg_flag(cfg, "允许公式"))
    except Exception:
        pass
    # 去口语化软闸：聊天腔/口语词落盘即提示并给书面替换建议（WARN，两阶段都查）。
    try:
        issues = issues + check_draft_scope.check_colloquial(text)
    except Exception:
        pass
    # 单次新增范围闸（delta）：只在第一阶段生效（图表增强常一次补多块图表，不应误伤）。
    #   默认 WARN；两种途径升级为 ERROR 硬卡——
    #   (a) 环境变量 HARNESS_SCOPE_LEVEL=ERROR；
    #   (b) 项目 config/scope_strict 标志文件存在（逐块撰写 skill 进入逐块深写时 touch、收尾 rm）。
    if stage == "text":
        try:
            level = os.environ.get("HARNESS_SCOPE_LEVEL", "WARN").upper()
            if (proj_root / "config" / "scope_strict").exists():
                level = "ERROR"
            max_h4 = int(os.environ.get("HARNESS_NEW_H4_MAX", "1"))
            max_h5 = int(os.environ.get("HARNESS_NEW_H5_MAX", "3"))
            issues = issues + check_draft_scope.check_new_content_scope(
                _new_text(evt), max_h4=max_h4, max_h5=max_h5, level=level)
        except Exception:
            pass
    if not issues:
        return 0, "", ""

    errors = [i for i in issues if i.level == "ERROR"]
    rendered = "\n".join(check_draft_scope.format_issue(i) for i in issues)
    head = "第一阶段正文" if stage == "text" else "第二阶段图表"

    if errors:
        tail = (
            "\n\n第一阶段先只写正文，不插 [IMAGE]/[TABLE]。服务方案类块要“总述 + 多个 #### 四级标题分层”、每个四级标题写厚"
            "（职责/流程/交付物/控制点/留痕）；功能模块要拆到 ##### 子功能；"
            "培训计划要拆 目标/对象/内容/形式/实施/保障/考核 七节。正文过闸后，第二阶段再插图位提示词和表格。"
        ) if stage == "text" else (
            "\n\n第二阶段：每个图表前加引出句；实况图用深色科技数据大屏、提示词写清页面布局与联动；"
            "非实况图/流程图用白底节点示意；提示词≥35字。"
        )
        msg = (f"【写后结构闸·blocking】本次草稿存在{head}结构问题，先按下面方向改了再往下写：\n"
               + rendered + tail)
        return 2, "", msg

    msg = f"【写后结构闸·提示】本次草稿{head}无阻断级问题，但有可加强项（建议迭代）：\n" + rendered
    return 0, _context_payload(msg), ""


def main() -> int:
    try:
        raw = sys.stdin.read()
        evt = json.loads(raw) if raw.strip() else {}
        code, out, err = evaluate_event(evt)
    except Exception as e:
        code, out, err = 0, "", ""
        sys.stderr.write(f"【写后结构闸异常】{e}。为避免误伤，本次不阻断。\n")
    if out:
        print(out)
    if err:
        sys.stderr.write(err + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
