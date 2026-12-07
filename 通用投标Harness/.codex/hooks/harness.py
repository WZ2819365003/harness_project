#!/usr/bin/env python3
"""Adapt Codex lifecycle payloads to existing harness hooks; no new quality rules.

Codex apply_patch uses tool_input.command, not Claude's file_path/new_string.
Shell changes are checked after execution using per-call draft fingerprints.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HARNESS_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = HARNESS_ROOT / 'lib/scripts'
sys.path.insert(0, str(SCRIPTS))

import hook_draft_scope
import hook_flow_guard
import hook_reference_ready
import hook_skill_match
from _paths import data_root


def context(event: str, messages: list[str]) -> str:
    return json.dumps({'hookSpecificOutput': {
        'hookEventName': event, 'additionalContext': '\n'.join(m for m in messages if m)
    }}, ensure_ascii=False)


def message(raw: str) -> str:
    if not raw:
        return ''
    try:
        return json.loads(raw).get('hookSpecificOutput', {}).get('additionalContext', raw)
    except (ValueError, AttributeError):
        return raw


def patch_events(evt: dict) -> list[dict]:
    """Read only apply_patch file headers and added lines, leaving patching to Codex."""
    payload = evt.get('tool_input') or {}
    patch = payload if isinstance(payload, str) else payload.get('command', '')
    cwd = Path(evt.get('cwd') or HARNESS_ROOT)
    files, current = [], None
    for line in patch.splitlines():
        match = re.match(r'^\*\*\* (Add|Update|Delete) File: (.+)$', line)
        if match:
            current = {'path': match[2], 'lines': []} if match[1] != 'Delete' else None
            if current is not None:
                files.append(current)
        elif line.startswith('*** Move to: ') and current is not None:
            current['path'] = line[len('*** Move to: '):]
        elif line.startswith('+') and current is not None:
            current['lines'].append(line[1:])
    return [{'tool_name': 'Edit', 'tool_input': {
        'file_path': str((cwd / item['path']).resolve()),
        'new_string': '\n'.join(item['lines'])}} for item in files]


def draft_events(evt: dict) -> list[dict]:
    if evt.get('tool_name') == 'apply_patch':
        return patch_events(evt)
    if evt.get('tool_name') in ('Write', 'Edit', 'MultiEdit'):
        return [evt]
    return []


def check_draft(evt: dict, phase: str) -> tuple[int, str, str]:
    path = (evt.get('tool_input') or {}).get('file_path', '')
    if not path.endswith('.md') or '草稿' not in Path(path).parts:
        return 0, '', ''
    messages = []
    code, output, error = hook_flow_guard.handle_post_tool(evt)
    messages.append(message(output))
    if code:
        return code, '', error
    code, output = hook_skill_match.evaluate(evt)
    if code:
        return code, '', output
    messages.append(message(output))
    project = hook_flow_guard._proj_root_of(path)
    code, output = hook_reference_ready.evaluate_event(evt, root=project, harness_root=HARNESS_ROOT)
    if code:
        return code, '', message(output)
    messages.append(message(output))
    if phase == 'PostToolUse':
        code, output, error = hook_draft_scope.evaluate_event(evt)
        if code:
            return code, '', error
        messages.append(message(output))
    return 0, context(phase, messages), ''


def shell_project(evt: dict) -> Path:
    cwd = Path(evt.get('cwd') or HARNESS_ROOT).resolve()
    for p in (cwd, *cwd.parents):
        if (p / 'config').is_dir() and (p / '草稿').is_dir():
            return p
        if p == HARNESS_ROOT:
            break
    return data_root()


def draft_fingerprints(project: Path) -> dict[str, str]:
    return {str(p.resolve()): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((project / '草稿').glob('*.md')) if p.is_file()}


def snapshot_path(evt: dict) -> Path:
    identity = '|'.join(str(evt.get(k, '')) for k in ('session_id', 'tool_use_id', 'cwd'))
    key = hashlib.sha256((str(HARNESS_ROOT) + identity).encode()).hexdigest()
    folder = Path(tempfile.gettempdir()) / 'bid-harness-codex-hooks'
    folder.mkdir(mode=0o700, exist_ok=True)
    return folder / (key + '.json')


def run_script(name: str, evt: dict, timeout: int = 30) -> tuple[int, str]:
    result = subprocess.run([sys.executable, str(SCRIPTS / name)],
        input=json.dumps(evt), capture_output=True, text=True,
        cwd=str(HARNESS_ROOT), timeout=timeout)
    return result.returncode, (result.stdout + result.stderr).strip()


def evaluate(evt: dict) -> tuple[int, str, str]:
    phase = evt.get('hook_event_name', '')
    if phase == 'SessionStart':
        code, output, error = hook_flow_guard.handle_session_start()
        return code, context(phase, [message(output),
            '投标任务先通读 skills/投标总纲/SKILL.md，再读对应阶段技能。'
            '阶段只走 lib/scripts/harness_run.py；交付只走 release。'
            '招标原文和项目特定约束高于通用写法，机械过闸不能代替实质响应。']), error
    if phase == 'Stop':
        _, output, _ = hook_flow_guard.handle_stop()
        project = data_root()
        messages = [message(output)]
        if any((project / '草稿').glob('*.md')) or any((project / '输出').glob('*.docx')):
            code, report = run_script('verify_bid.py', evt, timeout=120)
            messages.append(f'收尾验收返回码={code}（提示性检查，发布仍须release终审）：\n{report}')
        else:
            messages.append('当前尚无草稿或输出；本轮不作标书成稿通过声明。')
        return 0, context(phase, messages), ''
    if phase not in ('PreToolUse', 'PostToolUse'):
        return 0, '', ''

    events = draft_events(evt)
    messages = []
    if evt.get('tool_name') in ('Bash', 'exec_command', 'shell', 'shell_command'):
        snapshot = snapshot_path(evt)
        if phase == 'PreToolUse':
            snapshot.write_text(json.dumps(draft_fingerprints(shell_project(evt))), encoding='utf-8')
            return 0, '', ''
        if snapshot.exists():
            before = json.loads(snapshot.read_text(encoding='utf-8'))
            snapshot.unlink()
            for path, fingerprint in draft_fingerprints(shell_project(evt)).items():
                if before.get(path) != fingerprint:
                    # No delta available for opaque shell writes: check the full draft,
                    # but don't treat the entire old chapter as newly added scope.
                    skill_evt = {'tool_name': 'Write', 'tool_input': {
                        'file_path': path, 'content': Path(path).read_text(encoding='utf-8')}}
                    code, output = hook_skill_match.evaluate(skill_evt)
                    if code:
                        return code, '', output
                    messages.append(message(output))
                    events.append({'tool_name': 'Edit', 'tool_input': {
                        'file_path': path, 'new_string': ''}})
        else:
            messages.append('Shell写前快照缺失，无法判定草稿变更；不能据本次钩子声明正文已过闸。')
        _, font_report = run_script('hook_font_check.py', evt)
        messages.append(font_report)
    for edit in events:
        code, output, error = check_draft(edit, phase)
        if code:
            return code, '', error or message(output)
        messages.append(message(output))
    messages = list(dict.fromkeys(m for m in messages if m))
    return 0, context(phase, messages) if messages else '', ''


def main() -> int:
    evt = {}
    try:
        evt = json.load(sys.stdin)
        code, output, error = evaluate(evt)
    except Exception as exc:
        error = f'Codex harness钩子失败，不能视为检查通过：{exc}'
        if evt.get('hook_event_name') in ('SessionStart', 'Stop'):
            code, output, error = 0, context(evt['hook_event_name'], [error]), ''
        else:
            code, output = 2, ''
    if output:
        print(output)
    if error:
        print(error, file=sys.stderr)
    return code


if __name__ == '__main__':
    sys.exit(main())
