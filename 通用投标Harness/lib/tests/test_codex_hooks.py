"""Codex wire payloads must reach existing bid guards, not silently no-op."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
ADAPTER = ROOT / '.codex/hooks/harness.py'


def adapter():
    spec = importlib.util.spec_from_file_location('codex_harness', ADAPTER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def project(tmp_path):
    p = tmp_path / 'projects/test'
    (p / 'config').mkdir(parents=True)
    (p / '草稿').mkdir()
    (p / 'config/项目配置.json').write_text(json.dumps({'方案路由': '软件平台类', '范式': 'B'}))
    (p / 'config/门禁清单.json').write_text(json.dumps({'stages': {
        's0': {'result': 'PASS'}, 's1': {'result': 'PASS'}, 's2': {'result': 'PASS'}}}))
    return p


def event(project, phase, patch):
    return {'hook_event_name': phase, 'tool_name': 'apply_patch',
            'tool_input': {'command': patch}, 'cwd': str(project),
            'session_id': 'test', 'tool_use_id': 'patch-1'}


def test_patch_is_denied_before_draft_exists_when_upstream_failed(project):
    (project / 'config/门禁清单.json').unlink()
    evt = event(project, 'PreToolUse', '*** Begin Patch\n*** Add File: 草稿/01.md\n+正文\n*** End Patch')
    code, output, error = adapter().evaluate(evt)
    assert code == 2
    assert 's0' in output + error and 's2' in output + error
    assert not (project / '草稿/01.md').exists()


def test_second_file_in_patch_cannot_bypass_point_to_point_skill(project):
    patch = ('*** Begin Patch\n*** Add File: config/note.md\n+记录\n'
             '*** Add File: 草稿/02_点对点应答.md\n+逐条应答\n*** End Patch')
    code, output, error = adapter().evaluate(event(project, 'PreToolUse', patch))
    assert code == 2
    assert '点对点' in output + error


def test_route_stage_is_required_before_a_real_draft_patch(project):
    manifest = project / 'config/门禁清单.json'
    data = json.loads(manifest.read_text())
    data['stages']['s1']['result'] = 'FAIL'
    manifest.write_text(json.dumps(data))
    code, output, error = adapter().evaluate(event(project, 'PreToolUse',
        '*** Begin Patch\n*** Add File: 草稿/01.md\n+正文\n*** End Patch'))
    assert code == 2
    assert 's1' in output + error
    assert not (project / '草稿/01.md').exists()


def test_patch_delta_reaches_existing_scope_guard(project, monkeypatch):
    monkeypatch.setenv('HARNESS_SCOPE_LEVEL', 'ERROR')
    target = project / '草稿/01.md'
    target.write_text('#### 功能\n' + ''.join(f'##### 子功能{i}\n正文。\n' for i in range(4)))
    patch = '*** Begin Patch\n*** Update File: 草稿/01.md\n@@\n' + ''.join(
        f'+##### 子功能{i}\n+正文。\n' for i in range(4)) + '*** End Patch'
    code, output, error = adapter().evaluate(event(project, 'PostToolUse', patch))
    assert code == 2
    assert 'new_content_too_many_h5' in output + error


def test_patch_uses_target_project_not_global_current_project(project):
    patch = '*** Begin Patch\n*** Add File: 草稿/01.md\n+本节说明系统设计。\n*** End Patch'
    code, output, error = adapter().evaluate(event(project, 'PreToolUse', patch))
    assert code == 0, output + error
    assert '写作深度' in output


def test_moved_draft_target_is_checked(project):
    (project / 'config/门禁清单.json').unlink()
    patch = ('*** Begin Patch\n*** Update File: config/note.md\n'
             '*** Move to: 草稿/01.md\n@@\n+内容\n*** End Patch')
    assert adapter().evaluate(event(project, 'PreToolUse', patch))[0] == 2


def test_non_draft_patch_is_not_blocked_by_incomplete_tender(project):
    (project / 'config/门禁清单.json').unlink()
    code, output, error = adapter().evaluate(event(project, 'PreToolUse',
        '*** Begin Patch\n*** Update File: config/note.md\n@@\n+记录\n*** End Patch'))
    assert (code, output, error) == (0, '', '')


def test_fanshi_a_cannot_write_without_reference_prerequisites(project):
    (project / 'config/项目配置.json').write_text(json.dumps({'方案路由': '软件平台类', '范式': 'A'}))
    patch = '*** Begin Patch\n*** Add File: 草稿/01.md\n+本节说明系统设计。\n*** End Patch'
    code, output, error = adapter().evaluate(event(project, 'PreToolUse', patch))
    assert code == 2
    assert '业务素材库' in output + error


def test_configured_handler_resolves_root_from_subdirectory_and_denies_write(project):
    (project / 'config/门禁清单.json').unlink()
    patch = f'*** Begin Patch\n*** Add File: {project}/草稿/01.md\n+正文\n*** End Patch'
    config = json.loads((ROOT / '.codex/hooks.json').read_text())
    command = config['hooks']['PreToolUse'][0]['hooks'][0]['command']
    result = subprocess.run(command, shell=True, cwd=str(ROOT / 'lib/scripts'),
        input=json.dumps(event(project, 'PreToolUse', patch)), capture_output=True, text=True)
    assert result.returncode == 2
    assert 's0' in result.stderr
    assert not (project / '草稿/01.md').exists()


def test_shell_write_is_detected_by_file_change_not_command_guess(project, tmp_path):
    module = adapter()
    evt = {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash',
           'cwd': str(project), 'session_id': 'test', 'tool_use_id': str(tmp_path),
           'tool_input': {'command': 'python3 writer.py'}}
    assert module.evaluate(evt)[0] == 0
    (project / 'config/串味黑名单.md').write_text('# 禁止专名\n旧城品牌\n')
    (project / '草稿/01.md').write_text('本项目采用旧城品牌提供系统。')
    evt['hook_event_name'] = 'PostToolUse'
    code, output, error = module.evaluate(evt)
    assert code == 2
    assert '旧城品牌' in output + error


def test_read_only_shell_does_not_review_existing_drafts(project, tmp_path):
    module = adapter()
    (project / '草稿/01_点对点应答.md').write_text('既有待审内容')
    evt = {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash',
           'cwd': str(project), 'session_id': 'test', 'tool_use_id': str(tmp_path),
           'tool_input': {'command': 'pwd'}}
    assert module.evaluate(evt)[0] == 0
    evt['hook_event_name'] = 'PostToolUse'
    assert module.evaluate(evt)[0] == 0


def test_session_start_and_stop_emit_valid_codex_json():
    for phase in ('SessionStart', 'Stop'):
        result = subprocess.run([sys.executable, str(ADAPTER)], input=json.dumps({
            'hook_event_name': phase, 'cwd': str(ROOT), 'stop_hook_active': True}),
            capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        output = json.loads(result.stdout)
        assert output['hookSpecificOutput']['hookEventName'] == phase
        assert 'additionalContext' in output['hookSpecificOutput']


def test_flow_guard_finds_actual_harness_pointer(tmp_path, monkeypatch):
    import hook_flow_guard
    assert hook_flow_guard.HARNESS_ROOT == ROOT
    project = tmp_path / 'projects/example'
    (project / 'config').mkdir(parents=True)
    (project / 'config/门禁清单.json').write_text('{"stages":{"s0":{"result":"FAIL"}}}')
    (tmp_path / '.current_project').write_text('projects/example')
    monkeypatch.setattr(hook_flow_guard, 'HARNESS_ROOT', tmp_path)
    _, output, _ = hook_flow_guard.handle_session_start()
    assert '当前项目门禁' in output
    assert 's0=FAIL' in output
