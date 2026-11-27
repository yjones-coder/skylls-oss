"""Owner marks persist independently of stage and process memory."""
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from skylls import stage, verdicts
from skylls.mcp_server import get_verdicts, present


@pytest.fixture(autouse=True)
def hermetic(tmp_path, monkeypatch):
    monkeypatch.setattr(stage, 'CACHE_DIR', tmp_path / '.skylls_cache')


def row(id):
    return {'id': id, 'name': id, 'path': '/skills/' + id, 'kind': 'skill'}


def test_read_only_reader_creates_nothing():
    assert get_verdicts() == {'verdicts': {}, 'last_sent': None}
    assert not stage.CACHE_DIR.exists()


def test_second_present_and_card_leave_marks(tmp_path, monkeypatch):
    rows = [row('old'), row('current')]
    monkeypatch.setattr('skylls.mcp_server.build_inventory', lambda: rows)
    present('table', ids=['old'])
    verdicts.set_verdict(rows[0], 'keep')
    original = (stage.CACHE_DIR / 'verdicts.json').read_bytes()
    present('table', ids=['current'])
    assert (stage.CACHE_DIR / 'verdicts.json').read_bytes() == original
    present('skill_card', target='current')
    assert (stage.CACHE_DIR / 'verdicts.json').read_bytes() == original


def test_sent_packet_includes_both_groups_and_mcp_reads_it(monkeypatch):
    rows = [row('old'), row('current')]
    monkeypatch.setattr('skylls.mcp_server.build_inventory', lambda: rows)
    present('table', ids=['old'])
    verdicts.set_verdict(rows[0], 'keep')
    present('table', ids=['current'])
    verdicts.set_verdict(rows[1], 'delete')
    result = verdicts.send_verdicts(['current'])
    assert result['last_sent']['stage_ids'] == ['current']
    assert result['last_sent']['sent_at']
    assert set(result['last_sent']['verdicts']) == {'old', 'current'}
    assert get_verdicts() == result
    assert json.loads((stage.CACHE_DIR / 'verdicts-sent.json').read_text()) == result['last_sent']
    verdicts.set_verdict(rows[0], None)
    assert 'old' not in get_verdicts()['verdicts']
    assert 'old' in get_verdicts()['last_sent']['verdicts']


def test_fresh_process_reads_marks_and_sent_packet():
    verdicts.set_verdict(row('a'), 'keep')
    verdicts.send_verdicts(['a'])
    script = "from pathlib import Path; from skylls import stage; from skylls.mcp_server import get_verdicts; import json,sys; stage.CACHE_DIR=Path(sys.argv[1]); print(json.dumps(get_verdicts()))"
    output = subprocess.check_output([sys.executable, '-c', script, str(stage.CACHE_DIR)], text=True)
    assert json.loads(output) == get_verdicts()


def test_concurrent_updates_do_not_lose_rows():
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda i: verdicts.set_verdict(row(str(i)), 'keep'), range(20)))
    assert len(get_verdicts()['verdicts']) == 20
    assert set(get_verdicts()['verdicts']['0']) == {'id', 'name', 'path', 'mark', 'updated_at'}


def test_invalid_mark_does_not_write():
    with pytest.raises(ValueError):
        verdicts.set_verdict(row('a'), 'other')
    assert not stage.CACHE_DIR.exists()
