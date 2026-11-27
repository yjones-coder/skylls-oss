"""Token-guarded review routes against a temporary skill pool."""
import json
import secrets
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from skylls import review, review_pages, stage, watch
from skylls.app import _make_handler, _TOKEN_HEADER
from skylls.inventory import Root, build_inventory
from skylls.mcp_server import get_verdicts


@pytest.fixture
def api(tmp_path, monkeypatch):
    for module in (stage, review, watch):
        monkeypatch.setattr(module, 'CACHE_DIR', tmp_path / 'cache')
    root = tmp_path / 'skills'
    for name in ('old', 'current'):
        directory = root / name
        directory.mkdir(parents=True)
        (directory / 'SKILL.md').write_text(f'---\nname: {name}\ndescription: d\n---\nBody\n')
    provider = lambda: build_inventory([Root(root, 'claude', 'global')], include_plugins=False, include_configs=False)
    token = secrets.token_urlsafe(24)
    server = ThreadingHTTPServer(('127.0.0.1', 0), _make_handler(provider, token, Path('/nonexistent')))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(path, body=None, authorised=True):
        headers = {_TOKEN_HEADER: token} if authorised else {}
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(f'http://127.0.0.1:{server.server_port}' + path, data=data, headers=headers)
        return json.loads(urllib.request.urlopen(req).read())

    yield request, provider()
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.mark.parametrize('path,body', [('/api/review-pages', None), ('/api/review-pages', {'active_id': 'x'}), ('/api/verdicts', None), ('/api/verdicts', {'id': 'x', 'mark': 'keep'}), ('/api/verdicts/send', {'stage_ids': []}), ('/api/tags', {'id': 'x', 'tag': 'test', 'action': 'add'})])
def test_review_routes_require_token(api, path, body):
    request, _ = api
    with pytest.raises(urllib.error.HTTPError) as error:
        request(path, body, authorised=False)
    assert error.value.code == 401


def test_marks_persist_after_open_and_send_all_groups(api):
    request, rows = api
    old, current = rows
    request('/api/verdicts', {'id': old['id'], 'mark': 'keep'})
    review_pages.present_page([current['id']])
    stage.set_view('skill_card', {'row': old}, source='file_event')
    request('/api/verdicts', {'id': current['id'], 'mark': 'delete'})
    request('/api/open?id=' + old['id'])
    sent = request('/api/verdicts/send', {'stage_ids': [current['id']]})
    assert sent == get_verdicts() == request('/api/verdicts')
    assert set(sent['last_sent']['verdicts']) == {r['id'] for r in rows}
    assert sent['last_sent']['stage_ids'] == [current['id']]
    assert sent['last_sent']['verdicts'][old['id']]['path'] == old['path']
    request('/api/verdicts', {'id': old['id'], 'mark': None})
    assert old['id'] not in request('/api/verdicts')['verdicts']


@pytest.mark.parametrize('path,body,status', [('/api/verdicts', {'id': 'missing', 'mark': 'keep'}, 404), ('/api/tags', {'id': '/etc/passwd', 'tag': 'test', 'action': 'add'}, 404), ('/api/verdicts/send', {'stage_ids': ['outdated']}, 409)])
def test_invalid_targets_cannot_write(api, path, body, status):
    request, _ = api
    with pytest.raises(urllib.error.HTTPError) as error:
        request(path, body)
    assert error.value.code == status
    assert not (stage.CACHE_DIR / 'verdicts.json').exists()


def test_invalid_mark_and_tag_leave_files_unchanged(api):
    request, rows = api
    row = rows[0]
    file = Path(row['path']) / 'SKILL.md'
    original = file.read_bytes()
    for path, body in [('/api/verdicts', {'id': row['id'], 'mark': 'invalid'}), ('/api/verdicts', {'id': row['id']}), ('/api/tags', {'id': row['id'], 'tag': 'Bad Tag', 'action': 'add'})]:
        with pytest.raises(urllib.error.HTTPError) as error:
            request(path, body)
        assert error.value.code == 400
    assert file.read_bytes() == original


def test_tag_write_updates_inventory_table_and_open_card(api):
    request, rows = api
    row = rows[0]
    stage.set_view('table', {'rows': [row]})
    request('/api/tags', {'id': row['id'], 'tag': 'automatt', 'action': 'add'})
    assert request('/api/inventory')['rows'][0]['tags'] == ['automatt']
    table = request('/api/stage')['view']
    assert table['kind'] == 'table'
    assert table['payload']['rows'][0]['tags'] == ['automatt']
    assert request('/api/open?id=' + row['id'])['row']['tags'] == ['automatt']
    assert request('/api/watch')['modified'] == []


def test_watcher_cannot_observe_partial_ui_tag_transaction(api, monkeypatch):
    """The file write and mtime acknowledgement share the poller's lock."""
    from skylls import tags
    request, rows = api
    original = tags.write_tag
    observer_done = threading.Event()
    observers = []

    def edit(*args):
        result = original(*args)
        thread = threading.Thread(target=lambda: (watch.scan(rows), observer_done.set()))
        observers.append(thread)
        thread.start()
        assert not observer_done.wait(0.05)
        return result

    monkeypatch.setattr(tags, 'write_tag', edit)
    stage.set_view('table', {'rows': rows})
    request('/api/tags', {'id': rows[0]['id'], 'tag': 'test', 'action': 'add'})
    for thread in observers:
        thread.join(timeout=2)
    assert observer_done.is_set()
    assert stage.get_view()['kind'] == 'table'


def test_page_selection_is_saved_and_stage_does_not_own_it(api):
    request, rows = api
    first = review_pages.present_page([rows[0]['id']])
    second = review_pages.present_page([rows[1]['id']])
    loaded = request('/api/review-pages')
    assert loaded['active_id'] == second['id']
    assert loaded['pages'][0]['rows'][0]['id'] == rows[0]['id']
    stage.set_view('skill_card', {'row': rows[1]}, source='file_event')
    selected = request('/api/review-pages', {'active_id': first['id']})
    assert selected['active_id'] == first['id'] == review_pages.get_pages()['active_id']
    assert len(selected['pages']) == 2
    assert request('/api/review-pages')['active_id'] == first['id']
    request('/api/verdicts/send', {'stage_ids': [rows[0]['id']]})
    with pytest.raises(urllib.error.HTTPError) as error:
        request('/api/verdicts/send', {'stage_ids': [rows[1]['id']]})
    assert error.value.code == 409
    with pytest.raises(urllib.error.HTTPError) as error:
        request('/api/review-pages', {'active_id': 'unknown'})
    assert error.value.code == 400
    assert request('/api/review-pages')['active_id'] == first['id']


def test_send_checks_page_identity_for_duplicate_row_sets(api):
    request, rows = api
    first = review_pages.present_page([rows[0]['id']])
    second = review_pages.present_page([rows[0]['id']])
    with pytest.raises(urllib.error.HTTPError) as error:
        request('/api/verdicts/send', {'stage_ids': first['ids'], 'page_id': first['id']})
    assert error.value.code == 409
    request('/api/verdicts/send', {'stage_ids': second['ids'], 'page_id': second['id']})
    assert set(get_verdicts()['last_sent']) == {'stage_ids', 'sent_at', 'verdicts'}
