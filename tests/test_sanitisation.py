"""Sanitisation acceptance tests use real links and temporary harness roots."""
import json
import os
from pathlib import Path

import pytest

from skylls.sanitisation import Sanitisation, signature
from skylls.workspace import ConflictError
from skylls import stage


def skill(path, text='Preferred', support='Support'):
    path.mkdir(parents=True, exist_ok=True)
    (path / 'SKILL.md').write_text('---\nname: test\ndescription: Test\n---\n' + text)
    (path / 'support.txt').write_text(support)
    return path


@pytest.fixture
def audit(tmp_path, monkeypatch):
    home = tmp_path / 'home'; home.mkdir()
    monkeypatch.setattr(stage, 'CACHE_DIR', tmp_path / 'legacy')
    return Sanitisation(tmp_path / 'library', home=home, installed=['codex', 'claude'])


def save(audit, preferred, remove=(), intent='keep', targets=None):
    return audit.command({'action': 'save', 'revision': audit.read()['revision'], 'targets': targets or ['codex', 'claude'], 'expectations': [
        {'id': 'test', 'name': 'test', 'intent': intent, 'preferred': str(preferred) if preferred else '', 'remove': list(map(str, remove)), 'excluded': [], 'candidates': []}]})


def preview(audit):
    return audit.command({'action': 'preview', 'ids': ['test']})['plans'][-1]


def test_reads_are_non_mutating_and_import_keeps_disappeared_records(audit, monkeypatch):
    monkeypatch.setattr('skylls.verdicts.get_verdicts', lambda: {'verdicts': {'a': {'name': 'test', 'path': '/gone', 'mark': 'keep'}, 'b': {'name': 'test', 'path': '/old', 'mark': 'delete'}}})
    data = audit.view()
    assert not audit.directory.exists()
    assert data['import_preview'][0]['intent'] == 'keep'
    assert data['import_preview'][0]['remove'] == ['/old']


def test_shared_target_preserves_harness_evidence(audit):
    source = skill(audit.home / '.agents/skills/test')
    dest = audit.home / '.claude/skills/test'; dest.parent.mkdir(parents=True); dest.symlink_to(source)
    save(audit, source)
    run = audit.command({'action': 'scan'})['runs'][-1]
    assert run['clean']
    row = run['rows'][0]
    assert row['cells']['claude']['evidence'][0]['path'] == str(dest)
    assert row['cells']['claude']['evidence'][0]['target'] == str(source)


def test_repair_missing_link_then_undo_after_restart(audit):
    source = skill(audit.home / '.agents/skills/test')
    save(audit, source)
    plan = preview(audit)
    assert not plan['blocked']
    assert len(plan['operations']) == 1
    result = audit.command({'action': 'apply', 'id': plan['id']})
    destination = audit.home / '.claude/skills/test'
    assert destination.is_symlink()
    assert result['runs'][-1]['clean']
    other = Sanitisation(audit.directory, home=audit.home, installed=['codex','claude'])
    other.command({'action': 'undo', 'id': result['transactions'][-1]['id']})
    assert not destination.is_symlink()
    assert (source / 'SKILL.md').is_file()


def test_retire_unlinks_without_deleting_target_and_restores_link(audit):
    source = skill(audit.home / 'archive/test')
    link = audit.home / '.claude/skills/test'; link.parent.mkdir(parents=True); link.symlink_to(source)
    save(audit, None, intent='retire')
    plan = preview(audit)
    result = audit.command({'action': 'apply', 'id': plan['id']})
    assert not link.is_symlink() and source.exists()
    assert result['runs'][-1]['clean']
    audit.command({'action': 'undo', 'id': result['transactions'][-1]['id']})
    assert link.is_symlink() and os.readlink(link) == str(source)


def test_retire_directory_quarantines_whole_tree(audit):
    source = skill(audit.home / '.claude/skills/test')
    (source / '.hidden').write_text('Hidden')
    before = signature(source)
    save(audit, None, intent='retire')
    result = audit.command({'action': 'apply', 'id': preview(audit)['id']})
    assert not source.exists()
    audit.command({'action': 'undo', 'id': result['transactions'][-1]['id']})
    assert signature(source) == before


def test_changed_content_configuration_and_checklist_invalidate_preview(audit):
    source = skill(audit.home / '.agents/skills/test')
    save(audit, source)
    plan = preview(audit)
    (source / 'support.txt').write_text('Changed')
    with pytest.raises(ConflictError): audit.command({'action': 'apply', 'id': plan['id']})
    plan = preview(audit)
    cfg = audit.home / '.claude/settings.json'; cfg.parent.mkdir(exist_ok=True); cfg.write_text('{}')
    with pytest.raises(ConflictError): audit.command({'action': 'apply', 'id': plan['id']})
    plan = preview(audit)
    audit.command({'action': 'scan'})
    with pytest.raises(ConflictError): audit.command({'action': 'apply', 'id': plan['id']})


def test_undo_does_not_overwrite_new_user_content(audit):
    source = skill(audit.home / '.agents/skills/test')
    save(audit, source)
    result = audit.command({'action': 'apply', 'id': preview(audit)['id']})
    link = audit.home / '.claude/skills/test'; link.unlink(); skill(link, 'New user content')
    with pytest.raises(ConflictError): audit.command({'action': 'undo', 'id': result['transactions'][-1]['id']})
    assert 'New user content' in (link / 'SKILL.md').read_text()


def test_dangling_and_cycle_are_visible(audit):
    root = audit.home / '.claude/skills'; root.mkdir(parents=True)
    (root / 'test').symlink_to('missing')
    (root / 'cycle').symlink_to(root)
    save(audit, None, intent='retire')
    run = audit.command({'action': 'scan'})['runs'][-1]
    assert not run['clean']
    assert any(e['problem'] == 'Broken link' for e in run['exposures'])
    assert any(e['problem'] == 'Cyclic link' for e in run['exposures'])


def test_partial_scan_or_absent_harness_never_passes(audit):
    source = skill(audit.home / '.agents/skills/test')
    save(audit, source, targets=['codex', 'hermes'])
    assert not audit.command({'action': 'scan'})['runs'][-1]['clean']
    config = audit.home / '.codex/config.toml'; config.parent.mkdir(); config.write_text('invalid = [')
    save(audit, source, targets=['codex'])
    run = audit.command({'action': 'scan'})['runs'][-1]
    assert run['errors'] and not run['clean']


def test_writes_cannot_follow_parent_links_or_delete_unrelated_paths(audit):
    outside = skill(audit.home / 'outside/test')
    (audit.home / '.claude').mkdir()
    (audit.home / '.claude/skills').symlink_to(outside.parent)
    with pytest.raises(ValueError): audit.allowed(outside, [{'path': str(audit.home / '.claude/skills'), 'managed': False}])
    save(audit, None, intent='retire')
    plan = preview(audit)
    assert plan['blocked']
    assert outside.exists()

@pytest.mark.parametrize('harness', ['claude', 'codex', 'grok'])
def test_managed_skills_use_native_settings_without_copying_secrets(audit, monkeypatch, harness):
    audit.installed = [harness]
    root = audit.home / ('.grok' if harness == 'grok' else '.' + harness) / 'skills'
    source = skill(root / 'test')
    original_exposure = audit.exposure
    def managed(*args, **kwargs):
        row = original_exposure(*args, **kwargs); row['managed'] = True; return row
    monkeypatch.setattr(audit, 'exposure', managed)
    cfg, path = audit.config(audit.home, harness)
    path.parent.mkdir(parents=True, exist_ok=True)
    original = '{"unrelated": "private-value"}' if harness == 'claude' else 'unrelated = "private-value"\n'
    path.write_text(original)
    save(audit, None, intent='retire', targets=[harness])
    plan = preview(audit)
    assert not plan['blocked']
    assert plan['operations'][0]['kind'] == 'settings'
    assert 'private-value' not in json.dumps(plan)
    result = audit.command({'action': 'apply', 'id': plan['id']})
    assert result['transactions'][-1]['status'] == 'applied'
    assert source.exists()  # Caches are not deleted.
    assert result['runs'][-1]['clean']
    assert 'private-value' not in (audit.directory / 'sanitisation.json').read_text()
    audit.command({'action': 'undo', 'id': result['transactions'][-1]['id']})
    restored, _ = audit.config(audit.home, harness)
    assert restored == {'unrelated': 'private-value'}


def test_broken_kept_link_is_replaced_and_undo_restores_original(audit):
    source = skill(audit.home / '.agents/skills/test')
    dest = audit.home / '.claude/skills/test'; dest.parent.mkdir(parents=True); dest.symlink_to('old-missing')
    save(audit, source)
    plan = preview(audit)
    assert not plan['blocked']
    result = audit.command({'action': 'apply', 'id': plan['id']})
    assert result['runs'][-1]['clean']
    audit.command({'action': 'undo', 'id': result['transactions'][-1]['id']})
    assert dest.is_symlink() and os.readlink(dest) == 'old-missing'


def test_unselected_kept_target_is_protected(audit):
    source = skill(audit.home / '.claude/skills/test')
    alias = audit.home / 'alias'; alias.symlink_to(source)
    save(audit, None, intent='retire')
    with audit.edit() as state:
        state['expectations'].append({'id': 'other', 'name': 'alias', 'intent': 'keep', 'preferred': str(alias), 'remove': [], 'excluded': [], 'candidates': []})
    plan = preview(audit)
    assert any('kept source' in b for b in plan['blocked'])


def test_apply_failure_is_recoverable_after_restart(audit, monkeypatch):
    source = skill(audit.home / '.agents/skills/test')
    old = skill(audit.home / '.claude/skills/test', 'Old')
    save(audit, source, remove=[old])
    plan = preview(audit)
    real = Path.symlink_to
    monkeypatch.setattr(Path, 'symlink_to', lambda *a, **k: (_ for _ in ()).throw(OSError('Interrupted')))
    result = audit.command({'action': 'apply', 'id': plan['id']})
    assert result['transactions'][-1]['status'] == 'interrupted'
    monkeypatch.setattr(Path, 'symlink_to', real)
    audit.command({'action': 'undo', 'id': result['transactions'][-1]['id']})
    assert 'Old' in (old / 'SKILL.md').read_text()


def test_preferred_symlink_content_changes_invalidate_preview(audit):
    actual = skill(audit.home / 'source/test')
    source = audit.home / '.agents/skills/test'; source.parent.mkdir(parents=True); source.symlink_to(actual)
    save(audit, source)
    plan = preview(audit)
    (actual / 'support.txt').write_text('Changed')
    with pytest.raises(ConflictError): audit.command({'action': 'apply', 'id': plan['id']})


def test_local_override_and_unassociated_dead_links_cannot_report_clean(audit):
    source = skill(audit.home / '.agents/skills/test')
    save(audit, source, targets=['codex'])
    root = audit.home / '.claude/skills'; root.mkdir(parents=True)
    (root / 'unrecorded').symlink_to('missing')
    run = audit.command({'action': 'scan'})['runs'][-1]
    assert not run['clean'] and any('without a checklist' in error for error in run['errors'])
    (root / 'unrecorded').unlink()
    (root / 'test').symlink_to(source)
    (audit.home / '.claude/settings.local.json').write_text('{"skillOverrides":{"test":"off"}}')
    save(audit, source, targets=['claude'])
    assert audit.command({'action': 'scan'})['runs'][-1]['rows'][0]['cells']['claude']['status'] == 'Missing'


def test_managed_disable_matches_declared_name(audit, monkeypatch):
    audit.installed = ['grok']
    source = skill(audit.home / '.grok/skills/folder-name')
    original = audit.exposure
    def managed(*args, **kwargs):
        result = original(*args, **kwargs); result['managed'] = True; return result
    monkeypatch.setattr(audit, 'exposure', managed)
    save(audit, None, intent='retire', targets=['grok'])
    plan = preview(audit)
    assert plan['operations'][0]['items'][0]['name'] == 'test'
    result = audit.command({'action': 'apply', 'id': plan['id']})
    assert result['runs'][-1]['clean']
    cfg, _ = audit.config(audit.home, 'grok')
    assert cfg['skills']['disabled'] == ['test'] and source.exists()


@pytest.mark.parametrize(
    'rel_path,content',
    [
        ('.claude/settings.json', '[' * 100000),
        ('.claude/settings.local.json', '[' * 100000),
        ('.hermes/config.yaml', 'x: ' + '[' * 5000 + ']' * 5000),
        ('.codex/config.toml', 'x = ' + '{a=' * 3000 + '1' + '}' * 3000),
        ('.codex/config.toml', 'x = ' + '[' * 3000 + ']' * 3000),
    ],
)
def test_deeply_nested_project_config_does_not_break_scan(tmp_path, monkeypatch, rel_path, content):
    home = tmp_path / 'home'
    home.mkdir()
    project = tmp_path / 'project'
    project.mkdir()
    monkeypatch.setattr(stage, 'CACHE_DIR', tmp_path / 'legacy')
    audit = Sanitisation(
        tmp_path / 'library',
        home=home,
        projects=[str(project)],
        installed=['claude', 'codex', 'hermes'],
    )
    target = project / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)
    if rel_path == '.claude/settings.local.json':
        (project / '.claude/settings.json').write_text('{}')
    _, errors, _, _ = audit.discover()
    assert any('settings could not be checked' in err for err in errors)
    audit.command({'action': 'scan'})


def test_nested_but_ordinary_project_config_still_scans(tmp_path, monkeypatch):
    home = tmp_path / 'home'
    home.mkdir()
    project = tmp_path / 'project'
    project.mkdir()
    monkeypatch.setattr(stage, 'CACHE_DIR', tmp_path / 'legacy')
    audit = Sanitisation(
        tmp_path / 'library',
        home=home,
        projects=[str(project)],
        installed=['claude', 'codex', 'hermes'],
    )
    target = project / '.claude/settings.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text('{"skills": {"disabled": ["x"]}}')
    _, errors, _, _ = audit.discover()
    assert not any('claude settings' in err for err in errors)
