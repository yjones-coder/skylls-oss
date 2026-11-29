"""Tag writes preserve every byte outside the tags list."""
from pathlib import Path

import pytest
import yaml

from skylls.tags import write_tag
from skylls.inventory import Root, build_inventory
from skylls.siblings import siblings_for
from skylls import findings, stage, watch


def skill(tmp_path, content):
    directory = tmp_path / 'x'
    directory.mkdir()
    (directory / 'SKILL.md').write_bytes(content)
    return directory


@pytest.mark.parametrize('newline', [b'\n', b'\r\n'])
@pytest.mark.parametrize('value', [b'[automatt]', b'\n  - automatt'])
def test_tag_write_changes_only_tags(tmp_path, newline, value):
    original = b'---\nname: "x"\ndescription: |\n  Keep this: exactly.\ntags: ' + value + b' # tag comment\ntriggers: [test]\nother: {a: b}\n---\n\nInstruction body.\n'
    original = original.replace(b'\n', newline)
    directory = skill(tmp_path, original)
    path = directory / 'SKILL.md'
    path.chmod(0o640)
    assert write_tag(directory, 'mattpocock', 'add') == ['automatt', 'mattpocock']
    current = path.read_bytes()
    replaced = b'- automatt' if value.startswith(b'\n') else value
    assert current == original.replace(replaced, b'[automatt, mattpocock]', 1)
    assert path.stat().st_mode & 0o777 == 0o640
    assert write_tag(directory, 'automatt', 'remove') == ['mattpocock']
    assert path.read_bytes() == current.replace(b'[automatt, mattpocock]', b'[mattpocock]')
    rows = build_inventory([Root(tmp_path, 'claude', 'global')], include_plugins=False, include_configs=False)
    assert rows[0]['tags'] == ['mattpocock']


def test_insert_absent_tags_and_idempotent_changes(tmp_path):
    original = b'---\nname: x\ndescription: d\n---\nBody\n'
    directory = skill(tmp_path, original)
    assert write_tag(directory, 'on', 'add') == ['on']
    expected = b'---\nname: x\ndescription: d\ntags: [\'on\']\n---\nBody\n'
    assert (directory / 'SKILL.md').read_bytes() == expected
    write_tag(directory, 'on', 'add')
    write_tag(directory, 'absent', 'remove')
    assert (directory / 'SKILL.md').read_bytes() == expected
    write_tag(directory, 'on', 'remove')
    assert b'tags: []' in (directory / 'SKILL.md').read_bytes()


@pytest.mark.parametrize('tag', ['', 'Upper', 'has space', '-bad', 'x' * 33, 'line\nbreak', None])
def test_invalid_tag_refused(tmp_path, tag):
    original = b'---\nname: x\n---\nBody\n'
    directory = skill(tmp_path, original)
    with pytest.raises(ValueError):
        write_tag(directory, tag, 'add')
    assert (directory / 'SKILL.md').read_bytes() == original


@pytest.mark.parametrize('original', [b'Body only', b'---\nname: [bad\n---\nbody', b'---\nname: x\ntags: text\n---\nbody', b'---\nname: x\ntags: []\ntags: []\n---\nbody'])
def test_unsafe_frontmatter_refused(tmp_path, original):
    directory = skill(tmp_path, original)
    with pytest.raises(ValueError):
        write_tag(directory, 'test', 'add')
    assert (directory / 'SKILL.md').read_bytes() == original


@pytest.mark.parametrize('directory_link', [True, False])
def test_symlink_write_refused(tmp_path, directory_link):
    original = b'---\nname: x\n---\nBody\n'
    directory = skill(tmp_path, original)
    if directory_link:
        link = tmp_path / 'link'
        link.symlink_to(directory, target_is_directory=True)
        target = link
    else:
        source = tmp_path / 'source.md'
        source.write_bytes(original)
        target = tmp_path / 'linked-file'
        target.mkdir()
        (target / 'SKILL.md').symlink_to(source)
    with pytest.raises(ValueError, match='symlink'):
        write_tag(target, 'test', 'add')
    assert (directory / 'SKILL.md').read_bytes() == original


def test_invalid_generated_yaml_keeps_original(tmp_path, monkeypatch):
    original = b'---\nname: x\ntags: []\n---\nbody\n'
    directory = skill(tmp_path, original)
    monkeypatch.setattr(yaml, 'safe_dump', lambda *args, **kwargs: '[broken')
    with pytest.raises(ValueError, match='new YAML'):
        write_tag(directory, 'test', 'add')
    assert (directory / 'SKILL.md').read_bytes() == original


@pytest.mark.parametrize('second_body,expected', [('different', True), ('same', False)])
def test_tagged_pair_stays_visible_and_divergence_uses_body(tmp_path, monkeypatch, second_body, expected):
    monkeypatch.setattr(findings, 'CACHE_DIR', tmp_path / 'cache')
    rows = []
    for source, tag, body in [('claude', 'automatt', 'same'), ('hermes', 'mattpocock', second_body)]:
        directory = tmp_path / source
        directory.mkdir()
        (directory / 'SKILL.md').write_text(f'---\nname: x\ndescription: d\ntags: [{tag}]\n---\n{body}\n')
        rows.append({'id': source, 'name': 'x', 'kind': 'skill', 'source': source, 'scope': 'global', 'path': str(directory), 'tags': [tag], 'description': 'd'})
    sibling = siblings_for(rows[0], rows)[0]
    assert sibling['tags'] == ['mattpocock']
    assert sibling['body_differs'] is expected
    divergence = [f for f in findings.build_findings(rows) if f['category'] == 'divergence']
    assert bool(divergence) is expected
    if expected:
        assert set(divergence[0]['members']) == {'claude', 'hermes'}


def test_acknowledged_tag_edit_does_not_replace_table(tmp_path, monkeypatch):
    monkeypatch.setattr(stage, 'CACHE_DIR', tmp_path / 'cache')
    monkeypatch.setattr(watch, 'CACHE_DIR', tmp_path / 'cache')
    directory = skill(tmp_path, b'---\nname: x\n---\nbody\n')
    row = {'id': 'x', 'name': 'x', 'kind': 'skill', 'source': 'claude', 'path': str(directory)}
    watch.reconcile([directory / 'SKILL.md'], rows=[row])
    stage.set_view('table', {'rows': [row]})
    write_tag(directory, 'test', 'add')
    watch.acknowledge_tag_write(row)
    assert watch.scan([row])['modified'] == []
    assert stage.get_view()['kind'] == 'table'


def test_tag_edit_rejects_small_alias(tmp_path):
    original = b'---\nname: x\na: &a hi\ndescription: *a\n---\nBody\n'
    directory = skill(tmp_path, original)
    with pytest.raises(ValueError, match='alias'):
        write_tag(directory, 'audit', 'add')
    assert (directory / 'SKILL.md').read_bytes() == original
    assert not list(directory.glob('.skylls-tags-*'))


def test_tag_edit_alias_bomb_is_rejected_quickly(tmp_path):
    import time

    names = "abcdefghijklmnop"
    levels = ['a: &a ["lol","lol","lol","lol","lol","lol","lol","lol","lol"]']
    for i in range(1, 9):
        p, c = names[i - 1], names[i]
        levels.append(f"{c}: &{c} [" + ",".join([f"*{p}"] * 9) + "]")
    content = ("---\nname: laughs\n" + "\n".join(levels) + "\ndescription: *i\n---\nbody\n").encode()
    assert len(content) == 384
    directory = skill(tmp_path, content)
    started = time.perf_counter()
    with pytest.raises(ValueError):
        write_tag(directory, 'audit', 'add')
    elapsed = time.perf_counter() - started
    assert elapsed < 2.0
    assert (directory / 'SKILL.md').read_bytes() == content


def test_tag_edit_still_works_without_aliases_and_keeps_other_keys(tmp_path):
    original = b'---\nname: x\ndescription: d\ntags: []\ntriggers: [a, b]\nother: {k: v}\n---\nBody\n'
    directory = skill(tmp_path, original)
    assert write_tag(directory, 'audit', 'add') == ['audit']
    text = (directory / 'SKILL.md').read_text(encoding='utf-8')
    front = text.split('---', 2)[1]
    parsed = yaml.safe_load(front)
    assert parsed == {
        'name': 'x',
        'description': 'd',
        'tags': ['audit'],
        'triggers': ['a', 'b'],
        'other': {'k': 'v'},
    }
    assert write_tag(directory, 'audit', 'remove') == []
    assert (directory / 'SKILL.md').read_bytes() == original
