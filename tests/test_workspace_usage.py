import json
from pathlib import Path

from skylls.workspace_usage import claude_events, refresh, summary


def test_invocations_classify_explicit_commands_deduplicate_and_exclude_failed(tmp_path, monkeypatch):
    root = tmp_path / '.claude/projects/project'
    root.mkdir(parents=True)
    def call(uid, name, stamp):
        return {'type': 'assistant', 'uuid': 'message-' + uid, 'version': '2.1.318', 'parentUuid': 'command' if uid == 'a' else None, 'sessionId': 'one', 'timestamp': stamp, 'message': {'role': 'assistant', 'content': [{'type': 'tool_use', 'id': uid, 'name': 'Skill', 'input': {'skill': name}}]}}
    records = [
        {'type': 'user', 'uuid': 'command', 'sessionId': 'one', 'version': '2.1.318', 'origin': {'kind': 'human'}, 'message': {'role': 'user', 'content': '<command-name>/tdd</command-name>'}},
        call('a', 'tdd', '2026-11-06T12:00:00Z'),
        call('b', 'tdd', '2026-11-06T12:00:01Z'),
        {'type': 'user', 'version': '2.1.318', 'sessionId': 'one', 'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'a'}, {'type': 'tool_result', 'tool_use_id': 'b'}]}},
        call('failed', 'tdd', '2026-11-06T12:00:02Z'),
        {'type': 'user', 'version': '2.1.318', 'sessionId': 'one', 'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'failed', 'is_error': True}]}},
        {'type': 'assistant', 'version': '2.1.318', 'timestamp': '2026-11-06T12:00:03Z', 'message': {'role': 'assistant', 'content': [{'type': 'tool_use', 'id': 'read', 'name': 'Read', 'input': {'file_path': '/skills/tdd/SKILL.md'}}]}},
    ]
    path = root / 'session.jsonl'; path.write_text('\n'.join(json.dumps(record) for record in records))
    events = list(claude_events(path))
    assert len(events) == 2 and [event[5] for event in events] == ['human', 'agent']
    assert all(event[3] is None and event[4] is None for event in events)
    directory = tmp_path / 'index'
    from skylls.workspace import Workspace
    monkeypatch.setenv('HOME', str(tmp_path))
    Workspace(directory=directory).command({'action': 'usage.configure', 'enabled': True})
    coverage = refresh(directory, tmp_path)
    refresh(directory, tmp_path)
    rows = [{'id': 'tdd', 'name': 'tdd', 'source': 'claude', 'path': '/current/tdd'}]
    result, sources = summary(directory, rows, True, 'all', coverage)
    assert result['tdd']['name_only']['human'] == 1
    assert result['tdd']['name_only']['agent'] == 1
    assert result['tdd']['human'] is None
    assert result['tdd']['coverage'] == 'Name-only history'
    assert next(item for item in sources if item['source'] == 'codex')['status'] == 'Unavailable'


def test_disabled_and_unavailable_are_not_zero(tmp_path):
    rows = [{'id': 'tdd', 'name': 'tdd', 'source': 'codex', 'path': '/tdd'}]
    for enabled in (False, True):
        data, _ = summary(tmp_path, rows, enabled, 'all', {})
        assert data['tdd']['human'] is None
        assert data['tdd']['agent'] is None
    assert not tmp_path.joinpath('invocations.db').exists()


def test_explicit_human_skill_command_without_a_tool_call_is_counted_once(tmp_path):
    path = tmp_path / 'session.jsonl'
    records = [{'type': 'user', 'uuid': 'command-one', 'sessionId': 'session', 'timestamp': '2026-11-06T12:00:00Z', 'version': '2.1.318', 'origin': {'kind': 'human'}, 'message': {'role': 'user', 'content': '<command-name>/tdd</command-name>\nBase directory for this skill: /recorded/tdd'}}]
    path.write_text('\n'.join(json.dumps(record) for record in records))
    events = list(claude_events(path))
    assert len(events) == 1 and events[0][5] == 'human'
    records.append({'type': 'assistant', 'uuid': 'assistant', 'parentUuid': 'command-one', 'version': '2.1.318', 'sessionId': 'session', 'timestamp': '2026-11-06T12:00:01Z', 'message': {'role': 'assistant', 'content': [{'type': 'tool_use', 'id': 'load', 'name': 'Skill', 'input': {'skill': 'tdd'}}]}})
    records.append({'type': 'user', 'version': '2.1.318', 'sessionId': 'session', 'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'load'}]}})
    path.write_text('\n'.join(json.dumps(record) for record in records))
    # The canonical index resolves the standalone command alias to its native call.
    assert len(list(claude_events(path))) == 2
