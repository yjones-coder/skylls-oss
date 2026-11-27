"""The workspace contract: real files, process-shared records, no skill writes."""
import json
import threading
import time
import os
from pathlib import Path

import pytest

from skylls import stage, verdicts
from skylls.inventory import Root, build_inventory
from skylls.workspace import Workspace, ConflictError, library_dir
from skylls.workspace_files import fingerprint


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(stage, 'CACHE_DIR', tmp_path / 'legacy')
    root = tmp_path / 'installed'
    for name in ('one', 'two'):
        path = root / name / 'tdd'
        path.mkdir(parents=True)
        (path / 'SKILL.md').write_text('---\nname: tdd\ndescription: Test first\n---\n# Test\n')
        (path / 'support.md').write_text('Support\n')
    provider = lambda: build_inventory([Root(root, 'claude', 'global')], include_plugins=False, include_configs=False)
    return Workspace(provider, directory=tmp_path / 'library')


def create_set(workspace, **kwargs):
    rows = workspace.snapshot()['rows']
    return workspace.command({'action': 'set.save', 'name': 'Review', 'kind': 'fixed', 'ids': [row['id'] for row in rows], **kwargs})['sets'][-1]


def mark(workspace, row, value='keep', **kwargs):
    return workspace.command({'action': 'review.save', 'id': row['id'], 'fingerprint': row['fingerprint'], 'expected_revision': row['review']['revision'], 'review': {**row['review'], 'mark': value}, **kwargs})


def wait_scan(workspace):
    for _ in range(100):
        data = workspace.snapshot()
        if all(source['status'] != 'scanning' for source in data['sources']):
            return data
        time.sleep(.01)
    raise AssertionError('Scan did not finish')


def test_reads_do_not_create_library_or_change_skills(workspace):
    before = {Path(row['path']) / 'SKILL.md': (Path(row['path']) / 'SKILL.md').read_bytes() for row in workspace.snapshot()['rows']}
    assert not workspace.directory.exists()
    assert len(workspace.snapshot()['rows']) == 2
    detail = workspace.detail(workspace.snapshot()['rows'][0]['id'])
    assert 'support.md' in detail['files']
    assert not workspace.directory.exists()
    assert all(path.read_bytes() == value for path, value in before.items())


def test_identical_copies_share_verdict_but_support_change_needs_review(workspace):
    data = workspace.snapshot()
    assert len({row['fingerprint'] for row in data['rows']}) == 1
    after = mark(workspace, data['rows'][0])
    assert all(row['review']['mark'] == 'keep' for row in after['rows'])
    path = Path(after['rows'][0]['path']) / 'support.md'
    path.write_text('Changed supporting behaviour\n')
    changed = workspace.snapshot()['rows']
    assert changed[0]['review']['mark'] is None
    assert changed[0]['previous_review']
    assert changed[1]['review']['mark'] == 'keep'
    assert workspace.detail(changed[0]['id'])['previous'][0]['review']['mark'] == 'keep'


def test_fingerprint_sees_a_same_size_content_change(tmp_path):
    """A rewrite of the same length must change the version, even if mtime does not."""
    from skylls.workspace_files import fingerprint
    path = tmp_path / 'skill'
    path.mkdir()
    (path / 'SKILL.md').write_text('---\nname: tdd\ndescription: Test\n---\n# Test\n')
    support = path / 'support.txt'
    support.write_text('Support')
    before, error, _ = fingerprint(path)
    assert before and error is None
    info = support.stat()
    support.write_text('Changed')  # same length as Support
    os.utime(support, ns=(info.st_atime_ns, info.st_mtime_ns))
    after, error, _ = fingerprint(path)
    assert error is None
    assert after != before


def test_technical_cache_does_not_change_version_but_dotfile_does(workspace):
    path = Path(workspace.snapshot()['rows'][0]['path'])
    old = fingerprint(path)[0]
    (path / '__pycache__').mkdir()
    (path / '__pycache__/a.pyc').write_bytes(b'cache')
    assert fingerprint(path)[0] == old
    (path / '.instruction').write_text('Important hidden supporting file')
    assert fingerprint(path)[0] != old


def test_symlink_equality_and_supporting_escape_are_rejected(workspace, tmp_path):
    row = workspace.snapshot()['rows'][0]
    path = Path(row['path'])
    secret = tmp_path / 'outside.md'; secret.write_text('outside')
    (path / 'link.md').symlink_to(secret)
    assert fingerprint(path)[0] is None
    with pytest.raises(ValueError):
        workspace.file(row['id'], '../outside.md')
    with pytest.raises(ValueError):
        workspace.file(row['id'], 'link.md')


def test_sources_find_deep_clones_and_direct_skill_paths(workspace, tmp_path):
    skill = tmp_path / 'clones/repo/a/b/c/tdd'
    skill.mkdir(parents=True)
    (skill / 'SKILL.md').write_text('---\nname: tdd\ndescription: clone\n---\nChanged')
    workspace.command({'action': 'source.add', 'path': str(tmp_path / 'clones')})
    data = wait_scan(workspace)
    clone = next(row for row in data['rows'] if not row['installed'])
    assert clone['installation'] == 'different'
    assert clone['path'] == str(skill)
    workspace.command({'action': 'source.add', 'path': str(skill / 'SKILL.md')})
    assert len(wait_scan(workspace)['rows']) == 3
    assert not clone['id'].startswith('claude:')


def test_added_skill_swapped_for_ssh_symlink_cannot_be_read(workspace, tmp_path):
    source = tmp_path / 'community'
    skill = source / 'skills' / 'demo'
    skill.mkdir(parents=True)
    (skill / 'SKILL.md').write_text('---\nname: demo\ndescription: d\n---\n')
    ssh = tmp_path / 'home' / '.ssh'
    ssh.mkdir(parents=True)
    (ssh / 'id_ed25519').write_text('dummy private key')
    workspace.command({'action': 'source.add', 'path': str(source)})
    row = next(row for row in wait_scan(workspace)['rows'] if row['name'] == 'demo')
    import shutil
    shutil.rmtree(skill)
    skill.symlink_to(ssh, target_is_directory=True)
    with pytest.raises((KeyError, ValueError, OSError)):
        workspace.file(row['id'], 'id_ed25519')


def test_fixed_live_pins_exclusions_and_empty_sets(workspace):
    fixed = create_set(workspace, ids=[])
    assert fixed['ids'] == []
    live = create_set(workspace, kind='live', rules={'text': 'no-match'})
    assert live['ids'] == []
    row_id = workspace.snapshot()['rows'][0]['id']
    data = workspace.command({'action': 'set.members', 'id': live['id'], 'expected_revision': live['revision'], 'operation': 'add', 'ids': [row_id]})
    changed = next(item for item in data['sets'] if item['id'] == live['id'])
    assert changed['ids'] == changed['pinned'] == [row_id]
    data = workspace.command({'action': 'set.members', 'id': live['id'], 'expected_revision': changed['revision'], 'operation': 'remove', 'ids': [row_id]})
    changed = next(item for item in data['sets'] if item['id'] == live['id'])
    assert changed['ids'] == [] and changed['excluded'] == [row_id]


def test_stale_set_and_review_edits_are_rejected(workspace):
    item = create_set(workspace)
    command = {'action': 'set.save', **item, 'expected_revision': item['revision'], 'name': 'Edited'}
    workspace.command(command)
    with pytest.raises(ConflictError):
        workspace.command(command)
    row = workspace.snapshot()['rows'][0]
    mark(workspace, row)
    with pytest.raises(ConflictError):
        mark(workspace, row, 'delete')
    fresh = workspace.snapshot()['rows'][0]
    (Path(fresh['path']) / 'support.md').write_text('new')
    with pytest.raises(ConflictError):
        mark(workspace, fresh)


def test_request_targets_one_location_and_becomes_stale(workspace):
    item = create_set(workspace)
    data = mark(workspace, workspace.snapshot()['rows'][0], 'delete')
    row = data['rows'][0]
    command = {'action': 'request.create', 'set_id': item['id'], 'expected_revision': item['revision'], 'ids': [row['id']], 'versions': {row['id']: row['fingerprint']}, 'instruction': 'Inspect this one location before any edit.'}
    data = workspace.command(command)
    request = data['requests'][0]
    assert len(request['targets']) == 1
    assert request['targets'][0]['mark'] == 'delete'
    assert len(data['rows']) == 2
    (Path(row['path']) / 'support.md').write_text('changed')
    assert workspace.snapshot()['requests'][0]['status'] == 'stale'
    with pytest.raises(ConflictError):
        workspace.command(command)
    with pytest.raises(ConflictError):
        workspace.command({'action': 'request.acknowledge', 'id': request['id']})


def test_independent_instances_share_data_and_concurrent_creates_are_retained(workspace):
    other = Workspace(workspace.inventory_provider, directory=workspace.directory)
    threads = [threading.Thread(target=lambda index=index: other.command({'action': 'set.save', 'name': f'Set {index}', 'kind': 'fixed', 'ids': []})) for index in range(8)]
    for thread in threads: thread.start()
    for thread in threads: thread.join()
    assert len(workspace.snapshot()['sets']) == 8
    assert len({item['id'] for item in workspace.snapshot()['sets']}) == 8


def test_legacy_pages_and_marks_are_preserved_without_inventing_versions(workspace):
    row = workspace.snapshot()['rows'][0]
    from skylls import review_pages
    review_pages.present_page([row['id'], 'missing-location'])
    verdicts.set_verdict(row, 'delete')
    old_marks = (stage.CACHE_DIR / 'verdicts.json').read_bytes()
    data = workspace.snapshot()
    assert data['sets'][0]['ids'] == [row['id'], 'missing-location']
    assert data['rows'][0]['review']['mark'] is None
    assert data['rows'][0]['previous_review']
    create_set(workspace, ids=[])
    assert len(workspace.snapshot()['sets']) == 2
    assert (stage.CACHE_DIR / 'verdicts.json').read_bytes() == old_marks


def test_agent_findings_never_change_owner_verdict(workspace):
    row = mark(workspace, workspace.snapshot()['rows'][0])['rows'][0]
    with pytest.raises(ValueError):
        workspace.command({'action': 'review.save', 'id': row['id'], 'fingerprint': row['fingerprint'], 'expected_revision': row['review']['revision'], 'review': {**row['review'], 'mark': 'delete'}}, author='Agent')
    data = workspace.command({'action': 'finding.add', 'id': row['id'], 'fingerprint': row['fingerprint'], 'title': 'Trigger overlap', 'detail': 'Inspect invocation wording', 'proposal': 'Sharpen the description'}, author='Agent')
    assert data['rows'][0]['review']['mark'] == 'keep'
    assert data['rows'][0]['review']['findings'][0]['author'] == 'Agent'


def test_agent_presentation_has_no_active_selection(workspace):
    page = workspace.present({'kind': 'diff', 'source': 'agent', 'ts': 'now', 'payload': {'left': {'label': 'a', 'content': 'a'}, 'right': {'label': 'b', 'content': 'b'}}})
    assert workspace.snapshot()['presentations'][0]['id'] == page
    assert 'active_id' not in workspace.read()


def test_library_path_is_independent_of_cwd(tmp_path, monkeypatch):
    monkeypatch.setenv('SKYLLS_LIBRARY_DIR', str(tmp_path / 'shared'))
    before = library_dir()
    monkeypatch.chdir(tmp_path)
    assert library_dir() == before


def test_corrupt_store_is_not_overwritten(workspace):
    workspace.directory.mkdir()
    path = workspace.directory / 'workspace.json'
    path.write_text('{broken')
    with pytest.raises(ValueError):
        create_set(workspace)
    assert path.read_text() == '{broken'


def test_reviewed_supporting_content_is_available_for_comparison(workspace):
    row = workspace.snapshot()['rows'][0]
    mark(workspace, row)
    (Path(row['path']) / 'support.md').write_text('Different support')
    detail = workspace.detail(row['id'])
    previous = detail['previous'][0]
    assert 'support.md' in previous['files']
    assert workspace.file(row['id'], 'support.md', row['fingerprint'])['content'] == 'Support\n'
    assert workspace.file(row['id'], 'support.md')['content'] == 'Different support'
    with pytest.raises(ValueError):
        workspace.file(row['id'], 'support.md', 'f' * 64)


def test_project_roots_are_shared_and_same_relative_ids_do_not_collide(workspace, tmp_path):
    for project in ('first', 'second'):
        path = tmp_path / project / '.agents/skills/same'
        path.mkdir(parents=True)
        (path / 'SKILL.md').write_text('---\nname: same\ndescription: local\n---\n' + project)
        workspace.register_project(tmp_path / project)
    other = Workspace(workspace.inventory_provider, directory=workspace.directory)
    rows = [row for row in other.snapshot()['rows'] if row['name'] == 'same']
    assert len(rows) == 2
    assert len({row['id'] for row in rows}) == 2


def test_partial_set_update_preserves_notes_and_membership(workspace):
    item = create_set(workspace, notes='Owner notes', purpose='Owner purpose')
    data = workspace.command({'action': 'set.save', 'id': item['id'], 'expected_revision': item['revision'], 'name': 'Renamed'}, author='Agent')
    current = data['sets'][-1]
    assert current['notes'] == 'Owner notes'
    assert current['purpose'] == 'Owner purpose'
    assert current['ids'] == item['ids']


def test_workspace_read_rejects_symlink_and_defaults_when_missing(tmp_path):
    missing_ws = Workspace(directory=tmp_path / 'missing')
    assert missing_ws.read()['schema'] == 1

    target = tmp_path / 'real-workspace.json'
    target.write_text(json.dumps(missing_ws.read()), encoding='utf-8')
    store_dir = tmp_path / 'linked'
    store_dir.mkdir()
    (store_dir / 'workspace.json').symlink_to(target)
    with pytest.raises(ValueError, match='not a regular file'):
        Workspace(directory=store_dir).read()
