"""Skylls HTTP companion server (rework).

Serves the inventory contract to the browser rail. Deliberately minimal — the
viewer-era ``server.py`` (graph / LLM / audit endpoints) is retired
incrementally, not reworked in place.

Security: binds to 127.0.0.1 only and requires a per-run session token on every
``/api/*`` request (a local server adjacent to skill files is a CSRF target).
The token is minted at startup and embedded into the served index page as
``window.__SKYLLS_TOKEN__`` so the app can echo it back on API calls.
"""
from __future__ import annotations

import html
import json
import os
import secrets
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from skylls import stage, watch, verdicts, review_pages
from skylls.findings import build_findings, set_finding_state
from skylls.inventory import build_inventory
from skylls.logger import get_logger
from skylls.usage import usage_counts
from skylls.companion_data import CompanionData

_log = get_logger("app")

DEFAULT_PORT = 7432
# vite builds the UI into skylls/static (see ui/vite.config.ts outDir)
_UI_DIST = Path(__file__).resolve().parent / "static"
_TOKEN_HEADER = "X-Skylls-Token"


def _loopback_host(host_header: str | None, port: int) -> bool:
    """True when Host names this process's loopback listener."""
    if not host_header:
        return False
    host = host_header.strip().lower()
    if host.startswith("["):
        end = host.find("]")
        if end < 0:
            return False
        name = host[1:end]
        rest = host[end + 1:]
        if rest:
            if not rest.startswith(":"):
                return False
            try:
                if int(rest[1:]) != port:
                    return False
            except ValueError:
                return False
        elif port not in (80, 443):
            return False
        return name == "::1"
    if ":" in host:
        name, _, raw_port = host.rpartition(":")
        try:
            if int(raw_port) != port:
                return False
        except ValueError:
            return False
    else:
        name = host
        if port not in (80, 443):
            return False
    return name in {"127.0.0.1", "localhost"}


def _loopback_origin(origin: str | None, port: int) -> bool:
    """True when Origin is absent or is an http loopback origin for this port."""
    if not origin:
        return True
    parsed = urlparse(origin)
    if parsed.scheme != "http":
        return False
    if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        return False
    if parsed.port is None:
        return port in (80, 443)
    return parsed.port == port




def _make_handler(
    inventory_provider: Callable[[], list[dict[str, Any]]],
    token: str,
    static_dir: Path,
    initial_rows: list[dict[str, Any]] | None = None,
) -> type[BaseHTTPRequestHandler]:
    def findings_provider(rows):
        if inventory_provider is build_inventory:
            from skylls.inventory import default_roots
            from skylls.origin import PLUGIN_ROOT
            return build_findings(rows, roots=default_roots(), plugin_root=PLUGIN_ROOT)
        return build_findings(rows)

    data = CompanionData(inventory_provider, findings_provider, initial_rows)
    from skylls.workspace import Workspace, ConflictError
    workspace_findings_cache = {'key': None, 'findings': []}
    workspace_findings_lock = threading.Lock()

    def workspace_findings():
        from skylls import findings
        from skylls.statedir import location
        state_file = location(findings.CACHE_DIR) / 'findings_state.json'
        try:
            state_stamp = state_file.stat().st_mtime_ns
        except OSError:
            state_stamp = None
        key = json.dumps(data.inventory(), sort_keys=True), state_stamp
        with workspace_findings_lock:
            if workspace_findings_cache['key'] != key:
                workspace_findings_cache.update(key=key, findings=data.findings())
            return workspace_findings_cache['findings']

    workspace = Workspace(data.inventory, workspace_findings)

    def sanitisation():
        from skylls.sanitisation import Sanitisation
        return Sanitisation(directory=workspace.directory, projects=workspace.read()['projects'])

    class Handler(BaseHTTPRequestHandler):
        server_version = "skylls/0"

        def log_message(self, fmt: str, *args: Any) -> None:  # silence per-request stderr noise
            pass

        # -- helpers --
        def _send_security_headers(self) -> None:
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'self'; form-action 'self'",
            )
            self.send_header("Referrer-Policy", "no-referrer")

        def _send_json(self, obj: Any, status: int = 200) -> None:
            body = json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            try:
                return json.loads(self.rfile.read(length))
            except (ValueError, json.JSONDecodeError):
                return {}

        def _authorised(self, parsed, *, allow_query: bool = False) -> bool:
            supplied = self.headers.get(_TOKEN_HEADER)
            if supplied is None and allow_query:
                supplied = (parse_qs(parsed.query).get("token") or [None])[0]
            # constant-time compare
            return supplied is not None and secrets.compare_digest(supplied, token)

        def _serve_static(self, rel: str, authorised: bool = False) -> None:
            # normalise & confine to static_dir (no path traversal)
            target = (static_dir / rel).resolve()
            if static_dir not in target.parents and target != static_dir:
                self.send_error(403)
                return
            if not target.is_file():
                # index fallback for a client-side-routed SPA
                target = static_dir / "index.html"
            if not target.is_file():
                self._send_json(
                    {"error": "UI not built. Run `cd ui && npm run build`."}, 503
                )
                return
            data = target.read_bytes()
            if target.name == "index.html" and authorised:
                # Inject the session token only for a caller that already has it.
                inject = f"<script>window.__SKYLLS_TOKEN__={json.dumps(token)}</script>".encode()
                data = data.replace(b"</head>", inject + b"</head>", 1)
            ctype = {
                ".html": "text/html", ".js": "text/javascript",
                ".css": "text/css", ".json": "application/json",
                ".svg": "image/svg+xml",
            }.get(target.suffix, "application/octet-stream")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(data)

        # -- routing --
        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            if path.startswith("/api/"):
                if not self._authorised(parsed):
                    self._send_json({"error": "unauthorised"}, 401)
                    return
                if path == '/api/sanitisation':
                    try:
                        self._send_json(sanitisation().view())
                    except (OSError, ValueError):
                        self._send_json({'error': 'Could not read sanitisation records'}, 500)
                    return
                if path.startswith('/api/workspace'):
                    query = parse_qs(parsed.query)
                    period = (query.get('period') or ['all'])[0]
                    try:
                        if path == '/api/workspace':
                            result = workspace.snapshot(period)
                        elif path == '/api/workspace/detail':
                            result = workspace.detail((query.get('id') or [''])[0], period)
                        elif path == '/api/workspace/file':
                            result = workspace.file((query.get('id') or [''])[0], (query.get('file') or [''])[0], (query.get('version') or [None])[0])
                        else:
                            self._send_json({'error': 'not found'}, 404)
                            return
                        self._send_json(result)
                    except KeyError:
                        self._send_json({'error': 'unknown skill location'}, 404)
                    except ValueError as exc:
                        self._send_json({'error': str(exc)}, 400)
                    except OSError:
                        self._send_json({'error': 'could not read the local workspace'}, 500)
                    return
                if path == "/api/inventory":
                    self._send_json({"rows": data.inventory()})
                    return
                if path == "/api/findings":
                    self._send_json({"findings": data.findings()})
                    return
                if path == "/api/usage":
                    self._send_json({"counts": usage_counts()})
                    return
                if path == "/api/stage":
                    view = stage.get_view()
                    if view and view["kind"] in ("table", "skill_card"):
                        from skylls.siblings import siblings_for
                        rows = data.inventory()
                        by_id = {r["id"]: r for r in rows}
                        payload = view["payload"]
                        if view["kind"] == "table":
                            payload["rows"] = [dict(by_id.get(r["id"], r),
                                                    siblings=siblings_for(by_id.get(r["id"], r), rows))
                                               for r in payload["rows"]]
                        else:
                            row = by_id.get(payload["row"]["id"], payload["row"])
                            from skylls.cards import build_card_payload
                            view["payload"] = build_card_payload(row, rows)
                    self._send_json({"view": view})
                    return
                if path == "/api/review-pages":
                    try:
                        self._send_json(review_pages.with_rows(data.inventory()))
                    except (OSError, ValueError):
                        self._send_json({"error": "could not read saved review pages"}, 500)
                    return
                if path == "/api/verdicts":
                    self._send_json(verdicts.get_verdicts())
                    return
                if path == "/api/watch":
                    # watch-while-running, no daemon: reconcile on the browser's poll.
                    self._send_json(watch.scan(data.inventory()))
                    return
                if path == "/api/compare":
                    query = parse_qs(parsed.query)
                    left, right = query.get("left", []), query.get("right", [])
                    if len(left) != 1 or len(right) != 1 or left == right:
                        self._send_json({"error": "two distinct skill ids required"}, 400)
                        return
                    from skylls.comparison import compare_rows
                    try:
                        payload = compare_rows(left[0], right[0], data.inventory())
                    except KeyError:
                        self._send_json({"error": "unknown inventory id"}, 404)
                    except ValueError as exc:
                        self._send_json({"error": str(exc)}, 400)
                    else:
                        self._send_json(payload)
                    return
                if path == "/api/open":
                    row_id = (parse_qs(parsed.query).get("id") or [None])[0]
                    if not row_id:
                        self._send_json({"error": "id required"}, 400)
                        return
                    rows = data.inventory()
                    row = next((r for r in rows if r["id"] == row_id), None)
                    if row is None:
                        self._send_json({"error": f"no inventory row with id {row_id!r}"}, 404)
                        return
                    from skylls.cards import build_card_payload
                    payload = build_card_payload(row, rows)
                    if not payload.get("read_error"):
                        from skylls import review
                        review.mark_reviewed(row["id"])
                    self._send_json(payload)
                    return
                self._send_json({"error": "not found"}, 404)
                return
            # static
            rel = path.lstrip("/") or "index.html"
            self._serve_static(rel, authorised=self._authorised(parsed, allow_query=True))

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if not parsed.path.startswith("/api/"):
                self.send_error(404)
                return
            if not self._authorised(parsed):
                self._send_json({"error": "unauthorised"}, 401)
                return
            header = self.headers.get(_TOKEN_HEADER)
            port = self.server.server_address[1]
            if (
                header is None
                or not secrets.compare_digest(header, token)
                or not _loopback_host(self.headers.get("Host"), port)
                or not _loopback_origin(self.headers.get("Origin"), port)
            ):
                self._send_json({"error": "Browser session token and loopback Host required"}, 403)
                return
            if parsed.path == '/api/sanitisation':
                try:
                    result = sanitisation().command(self._read_json())
                    data.invalidate()
                    self._send_json(result)
                except ConflictError as exc:
                    self._send_json({'error': str(exc)}, 409)
                except (ValueError, KeyError) as exc:
                    self._send_json({'error': str(exc)}, 400)
                except OSError:
                    self._send_json({'error': 'Repair interrupted. Reload the transaction record before recovery.'}, 500)
                return
            if parsed.path == '/api/workspace':
                try:
                    command = self._read_json()
                    if isinstance(command, dict) and command.get('action') in ('source.refresh', 'source.scan'):
                        data.invalidate()
                    period = (parse_qs(parsed.query).get('period') or ['all'])[0]
                    self._send_json(workspace.command(command, period))
                except ConflictError as exc:
                    self._send_json({'error': str(exc)}, 409)
                except KeyError:
                    self._send_json({'error': 'unknown workspace record'}, 404)
                except ValueError as exc:
                    self._send_json({'error': str(exc)}, 400)
                except OSError:
                    self._send_json({'error': 'could not save the local workspace; your input is kept'}, 500)
                return
            if parsed.path in ("/api/review-pages", "/api/verdicts", "/api/verdicts/send", "/api/tags"):
                try:
                    body = self._read_json()
                    if not isinstance(body, dict):
                        raise ValueError("JSON object required")
                    if parsed.path == "/api/review-pages":
                        review_pages.select_page(body.get("active_id"))
                        self._send_json(review_pages.with_rows(data.inventory()))
                        return
                    if parsed.path == "/api/verdicts/send":
                        self._send_json(review_pages.send_verdicts(body.get("stage_ids"), body.get("page_id")))
                        return
                    row_id = body.get("id")
                    row = next((r for r in data.inventory() if r["id"] == row_id), None)
                    if row is None:
                        self._send_json({"error": "unknown inventory id"}, 404)
                        return
                    if parsed.path == "/api/verdicts":
                        if "mark" not in body:
                            raise ValueError("mark required; use null to clear")
                        self._send_json(verdicts.set_verdict(row, body["mark"]))
                    else:
                        if row["kind"] != "skill":
                            raise ValueError("only skill tags can be edited")
                        from skylls.tags import write_tag
                        with watch.CHANGE_LOCK:
                            tags = write_tag(Path(row["path"]), body.get("tag"), body.get("action"))
                            updated = dict(row, tags=tags)
                            watch.acknowledge_tag_write(updated)
                            data.invalidate()
                        self._send_json({"row": updated})
                except review_pages.PageChangedError as exc:
                    self._send_json({"error": str(exc)}, 409)
                except (ValueError, UnicodeError) as exc:
                    self._send_json({"error": str(exc)}, 400)
                except OSError:
                    self._send_json({"error": "could not read or write the requested file"}, 500)
                return
            if parsed.path == "/api/findings/set-state":
                body = self._read_json()
                fid, state = body.get("id"), body.get("state", "dismissed")
                if not fid:
                    self._send_json({"error": "id required"}, 400)
                    return
                set_finding_state(fid, state, reason=body.get("reason"))
                self._send_json({"ok": True})
                return
            self._send_json({"error": "not found"}, 404)

    return Handler



def _runtime_dir() -> Path:
    """Private directory for the one-shot browser launcher file.

    Prefer an owned XDG runtime dir, then library_dir()/run, then a fresh
    mkdtemp. Never use a predictable /tmp/skylls-<uid> path, which another
    user could pre-create.
    """
    from skylls.statedir import ensure_private_dir
    from skylls.workspace import library_dir

    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        try:
            return ensure_private_dir(Path(runtime) / "skylls")
        except OSError:
            pass
    try:
        return ensure_private_dir(library_dir() / "run")
    except OSError:
        pass
    return Path(tempfile.mkdtemp(prefix=f"skylls-{os.getuid()}-"))


def write_launcher(port: int, token: str) -> Path:
    """Write a 0600 HTML file that redirects to the tokenised companion URL.

    The file can carry the token because other accounts cannot read it. The
    path opened in the browser must not itself contain the token.
    """
    dest = _runtime_dir() / f"launch-{port}.html"
    url = f"http://127.0.0.1:{port}/?token={html.escape(token, quote=True)}"
    js_token = json.dumps(token)
    body = (
        "<!DOCTYPE html>\n<html lang=\"en\"><head>\n"
        "<meta charset=\"utf-8\">\n"
        f"<meta http-equiv=\"refresh\" content=\"0;url={url}\">\n"
        "<title>Skylls</title>\n</head><body>\n"
        f"<script>location.replace(\"http://127.0.0.1:{port}/?token=\" + encodeURIComponent({js_token}));</script>\n"
        "</body></html>\n"
    )
    if dest.is_symlink():
        dest.unlink()
    flags = os.O_CREAT | os.O_WRONLY | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(dest, flags, 0o600)
    try:
        os.write(fd, body.encode("utf-8"))
    finally:
        os.close(fd)
    os.chmod(dest, 0o600)
    return dest


def serve(
    port: int = DEFAULT_PORT,
    *,
    open_browser: bool = True,
    inventory_provider: Callable[[], list[dict[str, Any]]] | None = None,
    static_dir: Path | None = None,
) -> None:
    """Start the companion server on 127.0.0.1:*port* and block."""
    token = secrets.token_urlsafe(32)
    provider = inventory_provider or build_inventory
    from skylls.workspace import Workspace
    Workspace().register_project()
    # Startup reconciliation (#09): establish the mtime baseline quietly, so
    # changes made while skylls was stopped are absorbed without hijacking the
    # stage. Changes *while running* are picked up on the browser's /api/watch poll.
    from pathlib import Path as _P
    rows = provider()
    watch.reconcile([_P(r["path"]) / "SKILL.md" for r in rows if r.get("kind") == "skill" and r.get("path")], rows=rows)
    handler = _make_handler(provider, token, static_dir or _UI_DIST, initial_rows=rows)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    bound_port = httpd.server_address[1]
    public_url = f"http://127.0.0.1:{bound_port}/"
    _log.info("skylls companion server started", url=public_url.rstrip("/"))
    print(f"skylls → {public_url}")
    launcher = None
    if open_browser:
        launcher = write_launcher(bound_port, token)
        webbrowser.open(launcher.as_uri())
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if launcher is not None:
            try:
                launcher.unlink()
            except OSError:
                pass
        httpd.server_close()
