"""Tests for skylls.app — the token-guarded inventory HTTP server."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from skylls.app import _TOKEN_HEADER, _make_handler


@pytest.fixture
def server():
    token = "secret-token"
    rows = [{"id": "claude:global:skill:tdd", "name": "tdd", "kind": "skill"}]
    handler = _make_handler(lambda: rows, token, static_dir=Path("/nonexistent"))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    yield base, token, rows
    srv.shutdown()


def test_api_rejects_without_token(server):
    base, _token, _rows = server
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(f"{base}/api/inventory")
    assert exc.value.code == 401


def test_api_returns_rows_with_header_token(server):
    base, token, rows = server
    req = urllib.request.Request(f"{base}/api/inventory", headers={_TOKEN_HEADER: token})
    body = json.loads(urllib.request.urlopen(req).read())
    assert body["rows"] == rows


def test_api_rejects_query_token(server):
    base, token, _rows = server
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(f"{base}/api/inventory?token={token}")
    assert exc.value.code == 401


def test_api_rejects_wrong_token(server):
    base, _token, _rows = server
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(f"{base}/api/inventory?token=wrong")
    assert exc.value.code == 401


def _post(base, path, token, payload):
    req = urllib.request.Request(
        f"{base}{path}", data=json.dumps(payload).encode(),
        headers={_TOKEN_HEADER: token, "Content-Type": "application/json"}, method="POST",
    )
    return json.loads(urllib.request.urlopen(req).read())


def test_set_state_requires_token(server):
    base, _token, _rows = server
    req = urllib.request.Request(
        f"{base}/api/findings/set-state", data=b"{}", method="POST",
    )
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(req)
    assert exc.value.code == 401


def test_set_state_persists(server, tmp_path, monkeypatch):
    from skylls import findings
    monkeypatch.setattr(findings, "CACHE_DIR", tmp_path / ".skylls_cache")
    base, token, _rows = server
    out = _post(base, "/api/findings/set-state", token,
                {"id": "divergence:skill:x", "state": "dismissed", "reason": "ok"})
    assert out == {"ok": True}
    state = json.loads((tmp_path / ".skylls_cache" / "findings_state.json").read_text())
    assert state["overrides"]["divergence:skill:x"]["reason"] == "ok"


def test_row_open_requires_token(server):
    base, _token, rows = server
    row_id = rows[0]["id"]
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(f"{base}/api/open?id={row_id}")
    assert exc.value.code == 401

    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(f"{base}/api/open?id={row_id}&token=wrong")
    assert exc.value.code == 401


def test_row_open_returns_404_for_unknown_id(server):
    base, token, _rows = server
    req = urllib.request.Request(f"{base}/api/open?id=nonexistent", headers={_TOKEN_HEADER: token})
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(req)
    assert exc.value.code == 404


def test_row_open_id_only_confinement(server, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("secret data")
    base, token, _rows = server
    # Trying to pass a filesystem path as id or path parameter
    req = urllib.request.Request(f"{base}/api/open?id={secret}", headers={_TOKEN_HEADER: token})
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(req)
    assert exc.value.code == 404

    req2 = urllib.request.Request(f"{base}/api/open?path={secret}", headers={_TOKEN_HEADER: token})
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(req2)
    assert exc.value.code in (400, 404)


def test_row_open_success_shared_payload_and_current_disk_reads(tmp_path, monkeypatch):
    from skylls import review
    from skylls.mcp_server import build_card_payload
    monkeypatch.setattr(review, "CACHE_DIR", tmp_path / ".skylls_cache")

    skill_dir = tmp_path / ".claude" / "skills" / "tdd"
    skill_dir.mkdir(parents=True)
    skill_file = skill_dir / "SKILL.md"
    skill_file.write_text("---\nname: tdd\ndescription: Test driven development\n---\nInitial content\n")

    token = "secret-token"
    rows = [{
        "id": "claude:global:skill:tdd",
        "name": "tdd",
        "kind": "skill",
        "source": "claude",
        "scope": "global",
        "path": str(skill_dir),
        "triggers": ["test"],
        "description": "Test driven development",
    }]
    handler = _make_handler(lambda: rows, token, static_dir=Path("/nonexistent"))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    try:
        assert review.is_reviewed(rows[0]["id"]) is False

        req = urllib.request.Request(f"{base}/api/open?id={rows[0]['id']}", headers={_TOKEN_HEADER: token})
        body = json.loads(urllib.request.urlopen(req).read())

        # Shared payload parity
        expected = build_card_payload(rows[0], rows)
        assert body["row"]["id"] == expected["row"]["id"]
        assert body["content"] == expected["content"]
        assert "Initial content" in body["content"]
        assert body["predicted"] == expected["predicted"]
        assert body["observed"] == expected["observed"]
        assert "read_error" not in body

        # Review marked on success
        assert review.is_reviewed(rows[0]["id"]) is True

        # Current on-disk read: modifying the file on disk is reflected immediately
        skill_file.write_text("---\nname: tdd\ndescription: Test driven development\n---\nUpdated content\n")
        req2 = urllib.request.Request(f"{base}/api/open?id={rows[0]['id']}", headers={_TOKEN_HEADER: token})
        body2 = json.loads(urllib.request.urlopen(req2).read())
        assert "Updated content" in body2["content"]

    finally:
        srv.shutdown()


def test_row_open_read_failure_reports_error_and_does_not_mark_reviewed(tmp_path, monkeypatch):
    from skylls import review
    monkeypatch.setattr(review, "CACHE_DIR", tmp_path / ".skylls_cache")

    token = "secret-token"
    rows = [{
        "id": "claude:global:skill:missing",
        "name": "missing",
        "kind": "skill",
        "source": "claude",
        "scope": "global",
        "path": str(tmp_path / "nonexistent"),
        "triggers": [],
        "description": "missing file",
    }]
    handler = _make_handler(lambda: rows, token, static_dir=Path("/nonexistent"))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    try:
        assert review.is_reviewed(rows[0]["id"]) is False

        req = urllib.request.Request(f"{base}/api/open?id={rows[0]['id']}", headers={_TOKEN_HEADER: token})
        body = json.loads(urllib.request.urlopen(req).read())

        assert body["content"] == ""
        assert "read_error" in body
        assert body["read_error"]
        # Read failure MUST NOT mark reviewed
        assert review.is_reviewed(rows[0]["id"]) is False

    finally:
        srv.shutdown()


def test_watch_rejects_without_token(server):
    base, _token, _rows = server
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(f"{base}/api/watch")
    assert exc.value.code == 401


def test_watch_returns_structured_reconciliation_result(server, tmp_path, monkeypatch):
    from skylls import watch
    monkeypatch.setattr(watch, "CACHE_DIR", tmp_path / ".skylls_cache")
    base, token, rows = server

    req = urllib.request.Request(f"{base}/api/watch", headers={_TOKEN_HEADER: token})
    body = json.loads(urllib.request.urlopen(req).read())
    assert "added" in body
    assert "modified" in body
    assert "deleted" in body
    assert isinstance(body["added"], list)
    assert isinstance(body["modified"], list)
    assert isinstance(body["deleted"], list)


def test_serve_establishes_startup_watch_baseline_quietly(tmp_path, monkeypatch):
    import os
    from skylls import app, stage, watch

    monkeypatch.setattr(watch, "CACHE_DIR", tmp_path / ".skylls_cache")
    monkeypatch.setattr(stage, "CACHE_DIR", tmp_path / ".skylls_cache")

    d = tmp_path / "skills" / "tdd"
    d.mkdir(parents=True)
    f = d / "SKILL.md"
    f.write_text("v1")

    rows = [{
        "id": "claude:global:skill:tdd",
        "name": "tdd",
        "kind": "skill",
        "source": "claude",
        "scope": "global",
        "path": str(d),
    }]

    # Monkeypatch ThreadingHTTPServer.serve_forever to return immediately
    monkeypatch.setattr(app.ThreadingHTTPServer, "serve_forever", lambda self: None)
    monkeypatch.setattr(app.webbrowser, "open", lambda url: None)

    app.serve(port=0, open_browser=False, inventory_provider=lambda: rows)

    # Baseline is quiet: stage view is None
    assert stage.get_view() is None

    # Next scan without edits returns no changes
    res = watch.scan(rows)
    assert res["added"] == []
    assert res["modified"] == []
    assert res["deleted"] == []


def test_serve_open_browser_url_omits_token_and_uses_a_private_launcher(tmp_path, monkeypatch, capsys):
    import os
    import stat
    import urllib.parse

    from skylls import app, stage, watch

    fake_home = tmp_path / "home"
    fake_home.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setattr(watch, "CACHE_DIR", tmp_path / ".skylls_cache")
    monkeypatch.setattr(stage, "CACHE_DIR", tmp_path / ".skylls_cache")

    opened_urls: list[str] = []
    launcher: dict = {}

    def _open(url: str) -> None:
        opened_urls.append(url)
        parsed_open = urllib.parse.urlparse(url)
        if parsed_open.scheme == "file":
            path = Path(urllib.parse.unquote(parsed_open.path))
            launcher["path"] = path
            launcher["mode"] = path.stat().st_mode
            launcher["text"] = path.read_text(encoding="utf-8")

    monkeypatch.setattr(app.webbrowser, "open", _open)
    monkeypatch.setattr(app.ThreadingHTTPServer, "serve_forever", lambda self: None)

    log_calls: list[dict] = []
    orig_info = app._log.info

    def capture_info(msg, **kwargs):
        log_calls.append({"msg": msg, "kwargs": kwargs})
        orig_info(msg, **kwargs)

    monkeypatch.setattr(app._log, "info", capture_info)

    app.serve(port=0, open_browser=True, inventory_provider=list)

    assert len(opened_urls) == 1
    opened_url = opened_urls[0]
    parsed = urllib.parse.urlparse(opened_url)
    assert "token" not in urllib.parse.parse_qs(parsed.query)
    assert "token=" not in opened_url

    printed = capsys.readouterr().out
    assert "token=" not in printed

    # Logs must omit the session token, and name the loopback listener.
    server_started_logs = [call for call in log_calls if call["msg"] == "skylls companion server started"]
    assert len(server_started_logs) == 1
    started_kwargs = server_started_logs[0]["kwargs"]
    assert "url" in started_kwargs
    assert "token=" not in started_kwargs["url"]
    assert "?" not in started_kwargs["url"]
    assert "127.0.0.1" in started_kwargs["url"]

    # The opener is a 0600 launcher file that can carry the token off-argv.
    assert parsed.scheme == "file"
    assert "path" in launcher
    mode = launcher["mode"]
    assert stat.S_IMODE(mode) == 0o600
    text = launcher["text"]
    assert "token=" in text
    # Recover the token only from the private file so we can check logs.
    import re
    match = re.search(r"token=([A-Za-z0-9_\-]+)", text)
    assert match
    token = match.group(1)
    assert token and len(token) >= 16
    for call in log_calls:
        assert token not in call["msg"]
        for k, v in call["kwargs"].items():
            assert token not in str(v)
            assert token not in str(k)
    assert token not in printed
    assert token not in opened_url




def test_sanitisation_http_requires_header_for_writes(server, tmp_path, monkeypatch):
    from skylls import sanitisation, stage
    original = sanitisation.Sanitisation
    monkeypatch.setattr(sanitisation, 'Sanitisation', lambda **kwargs: original(**kwargs, home=tmp_path / 'home', installed=['claude']))
    monkeypatch.setattr(stage, 'CACHE_DIR', tmp_path / 'legacy')
    base, token, _ = server
    req = urllib.request.Request(f'{base}/api/sanitisation', headers={_TOKEN_HEADER: token})
    response = json.loads(urllib.request.urlopen(req).read())
    assert response['expectations'] == []
    assert response['harnesses'] == ['claude']
    req = urllib.request.Request(f'{base}/api/sanitisation?token={token}', data=b'{"action":"scan"}', headers={'Content-Type': 'application/json'}, method='POST')
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(req)
    assert error.value.code == 401
    req = urllib.request.Request(f'{base}/api/sanitisation', data=b'{"action":"scan"}', headers={_TOKEN_HEADER: token, 'Origin': 'https://untrusted.example', 'Content-Type': 'application/json'}, method='POST')
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(req)
    assert error.value.code == 403
    result = _post(base, '/api/sanitisation', token, {'action': 'scan'})
    assert result['runs'][-1]['clean'] is False



def test_index_without_token_does_not_leak_session_token(tmp_path):
    token = "secret-token"
    (tmp_path / "index.html").write_text("<html><head></head><body>ok</body></html>")
    handler = _make_handler(lambda: [], token, static_dir=tmp_path)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        body = urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/").read().decode()
        assert token not in body
        assert "__SKYLLS_TOKEN__" not in body
        authed = urllib.request.urlopen(
            f"http://127.0.0.1:{srv.server_address[1]}/?token={token}"
        ).read().decode()
        assert token in authed
        assert "__SKYLLS_TOKEN__" in authed
    finally:
        srv.shutdown()


def test_post_rejects_query_token_and_non_loopback_host(server):
    import http.client
    from urllib.parse import urlparse
    base, token, _rows = server
    parsed = urlparse(base)
    # Query token alone must not authorise a mutation.
    req = urllib.request.Request(
        f"{base}/api/findings/set-state?token={token}",
        data=b'{"id":"x","state":"dismissed"}',
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(req)
    assert exc.value.code == 401
    # A stolen token with a rebound Host must not authorise a mutation.
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=2)
    try:
        conn.putrequest("POST", "/api/findings/set-state", skip_host=True)
        conn.putheader("Host", f"evil.example:{parsed.port}")
        conn.putheader(_TOKEN_HEADER, token)
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", "2")
        conn.endheaders()
        conn.send(b"{}")
        response = conn.getresponse()
        assert response.status == 403
        response.read()
    finally:
        conn.close()



def test_runtime_dir_does_not_use_predictable_tmp_path(tmp_path, monkeypatch):
    import os
    import tempfile
    from skylls.app import _runtime_dir, write_launcher

    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    trap = Path(tempfile.gettempdir()) / f"skylls-{os.getuid()}"
    existed = trap.exists()
    if not existed:
        trap.write_text("occupied")
    try:
        path = _runtime_dir()
        assert path.resolve() != trap.resolve()
        assert path.is_dir()
        launcher = write_launcher(7432, "unit-test-token")
        assert launcher.is_file()
        assert not launcher.is_symlink()
        assert "unit-test-token" in launcher.read_text()
        launcher.unlink()
    finally:
        if not existed:
            trap.unlink(missing_ok=True)


_EXPECTED_CSP = (
    "default-src 'self'; "
    "img-src 'self' data:; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)


def test_static_index_sends_csp_and_referrer_policy(tmp_path):
    token = "secret-token"
    (tmp_path / "index.html").write_text("<html><head></head><body>ok</body></html>")
    handler = _make_handler(lambda: [], token, static_dir=tmp_path)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/") as resp:
            assert resp.headers.get("Content-Security-Policy") == _EXPECTED_CSP
            assert resp.headers.get("Referrer-Policy") == "no-referrer"
            resp.read()
        with urllib.request.urlopen(
            f"http://127.0.0.1:{srv.server_address[1]}/?token={token}"
        ) as resp:
            assert resp.headers.get("Content-Security-Policy") == _EXPECTED_CSP
            assert resp.headers.get("Referrer-Policy") == "no-referrer"
            body = resp.read().decode()
            assert "__SKYLLS_TOKEN__" in body
    finally:
        srv.shutdown()


def test_json_api_sends_csp_and_referrer_policy(server):
    base, token, _rows = server
    req = urllib.request.Request(f"{base}/api/inventory", headers={_TOKEN_HEADER: token})
    with urllib.request.urlopen(req) as resp:
        assert resp.status == 200
        assert resp.headers.get("Content-Security-Policy") == _EXPECTED_CSP
        assert resp.headers.get("Referrer-Policy") == "no-referrer"
        resp.read()
