"""Review pages survive stage changes, concurrent presenters and process restarts."""
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from skylls import review_pages, stage, verdicts
from skylls.mcp_server import present


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(stage, 'CACHE_DIR', tmp_path / '.skylls_cache')


def test_missing_store_is_read_only():
    assert review_pages.get_pages() == {'active_id': None, 'pages': []}
    assert not stage.CACHE_DIR.exists()


def test_present_creates_pages_even_for_the_same_ids_and_preserves_stage_and_marks(monkeypatch):
    rows = [{'id': i, 'name': i, 'path': '/skills/' + i, 'kind': 'skill'} for i in ('ads', 'intro')]
    monkeypatch.setattr('skylls.mcp_server.build_inventory', lambda: rows)
    verdicts.set_verdict(rows[0], 'keep')
    marks = (stage.CACHE_DIR / 'verdicts.json').read_bytes()
    stage.set_view('skill_card', {'row': rows[1]}, source='file_event')
    previous_stage = (stage.CACHE_DIR / 'stage.json').read_bytes()
    first = present('table', ids=['ads'])
    second = present('table', ids=['ads'])
    assert first['page_id'] != second['page_id']
    saved = review_pages.get_pages()
    assert len(saved['pages']) == 2
    assert saved['active_id'] == second['page_id']
    assert saved['pages'][0]['ids'] == ['ads']
    assert (stage.CACHE_DIR / 'stage.json').read_bytes() == previous_stage
    assert (stage.CACHE_DIR / 'verdicts.json').read_bytes() == marks


def test_explicit_update_preserves_creation_time_and_other_pages(monkeypatch):
    rows = [{'id': i} for i in ('a', 'b')]
    monkeypatch.setattr('skylls.mcp_server.build_inventory', lambda: rows)
    first = present('table', ids=['a'])['page_id']
    before = review_pages.get_pages()['pages'][0]
    second = present('table', ids=['b'])['page_id']
    result = present('table', ids=['a', 'b'], page_id=first)
    saved = review_pages.get_pages()
    assert result['page_id'] == first == saved['active_id']
    assert len(saved['pages']) == 2
    updated = saved['pages'][0]
    assert updated['created_at'] == before['created_at']
    assert updated['updated_at'] > before['updated_at']
    assert updated['ids'] == ['a', 'b']
    assert saved['pages'][1]['id'] == second
    original = (stage.CACHE_DIR / 'review_pages.json').read_bytes()
    assert 'error' in present('table', ids=['a'], page_id='missing')
    assert (stage.CACHE_DIR / 'review_pages.json').read_bytes() == original


def test_selection_survives_a_fresh_process_with_only_the_page_file():
    first = review_pages.present_page(['ads'])
    review_pages.present_page(['other'])
    review_pages.select_page(first['id'])
    assert not (stage.CACHE_DIR / 'stage.json').exists()
    script = "from skylls import stage,review_pages; from pathlib import Path; import sys,json; stage.CACHE_DIR=Path(sys.argv[1]); print(json.dumps(review_pages.get_pages()))"
    output = subprocess.check_output([sys.executable, '-c', script, str(stage.CACHE_DIR)], text=True)
    assert json.loads(output) == review_pages.get_pages()
    assert json.loads(output)['active_id'] == first['id']


def test_concurrent_presenters_do_not_lose_pages():
    with ThreadPoolExecutor(max_workers=8) as pool:
        pages = list(pool.map(lambda i: review_pages.present_page([str(i)]), range(20)))
    saved = review_pages.get_pages()
    assert {p['id'] for p in saved['pages']} == {p['id'] for p in pages}
    assert len(saved['pages']) == 20


def test_unavailable_ids_remain_stored_and_invalid_selection_does_not_write():
    page = review_pages.present_page(['missing'])
    assert review_pages.with_rows([])['pages'][0]['rows'] == []
    original = (stage.CACHE_DIR / 'review_pages.json').read_bytes()
    for invalid in (None, '', 'unknown', [], {}):
        with pytest.raises(ValueError):
            review_pages.select_page(invalid)
    assert (stage.CACHE_DIR / 'review_pages.json').read_bytes() == original
    assert review_pages.get_pages()['pages'][0]['ids'] == ['missing']
    assert page['id'] == review_pages.get_pages()['active_id']


def test_send_uses_active_page_after_stage_is_replaced():
    first = review_pages.present_page(['ads'])
    stage.set_view('skill_card', {'row': {'id': 'intro'}}, source='file_event')
    assert review_pages.send_verdicts(['ads'])['last_sent']['stage_ids'] == ['ads']
    review_pages.present_page(['other'])
    sent_before = (stage.CACHE_DIR / 'verdicts-sent.json').read_bytes()
    with pytest.raises(review_pages.PageChangedError):
        review_pages.send_verdicts(['ads'])
    assert (stage.CACHE_DIR / 'verdicts-sent.json').read_bytes() == sent_before
    review_pages.select_page(first['id'])
    assert review_pages.send_verdicts(['ads'])['last_sent']['stage_ids'] == ['ads']


def test_send_rejects_stale_page_even_when_row_ids_match():
    first = review_pages.present_page(['ads'])
    second = review_pages.present_page(['ads'])
    with pytest.raises(review_pages.PageChangedError):
        review_pages.send_verdicts(['ads'], first['id'])
    assert not (stage.CACHE_DIR / 'verdicts-sent.json').exists()
    packet = review_pages.send_verdicts(['ads'], second['id'])['last_sent']
    assert set(packet) == {'sent_at', 'verdicts', 'stage_ids'}


@pytest.mark.parametrize('invalid', [{'pages': []}, {'pages': [{'id': 'bad'}], 'active_id': 'bad'}, {'pages': [], 'active_id': 'missing'}])
def test_invalid_store_is_not_overwritten(invalid):
    stage.CACHE_DIR.mkdir()
    path = stage.CACHE_DIR / 'review_pages.json'
    path.write_text(json.dumps(invalid))
    original = path.read_bytes()
    with pytest.raises(ValueError):
        review_pages.present_page(['ads'])
    assert path.read_bytes() == original
