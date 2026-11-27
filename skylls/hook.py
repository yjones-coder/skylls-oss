"""Canonical PostToolUse hook logic, installed as the ``skylls-hook`` console script.

Claude Code delivers the hook event as JSON on stdin. We record a usage row only
for the Skill tool, respecting the usage opt-in (default off), and fail silently
so the hook never interrupts the harness. The repo script ``hooks/post_tool_use.py``
and the plugin bundle both funnel here, so there's one implementation.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def _handle(data: dict) -> None:
    if data.get("tool_name") != "Skill":
        return
    skill = (data.get("tool_input") or {}).get("skill")
    if not skill:
        return
    from skylls.workspace import Workspace, library_dir
    from skylls.workspace_usage import ingest_event, _time
    if not Workspace().read()['usage_enabled']:
        return
    session = data.get('session_id')
    call_id = data.get('tool_use_id')
    if session and call_id:
        response = data.get('tool_response')
        if isinstance(response, dict) and (response.get('is_error') or response.get('error') or response.get('success') is False):
            return
        from datetime import datetime, timezone
        # Hooks without an event timestamp record the live observation time.
        # An explicitly malformed timestamp is not evidence of a current event.
        stamp = _time(data['timestamp']) if 'timestamp' in data else datetime.now(timezone.utc).isoformat()
        if stamp is None:
            return
        # PostToolUse proves a load, but not who selected it. History may refine it.
        ingest_event(library_dir(), ('claude', f'{session}:{call_id}', skill, None, None, 'unknown', stamp))
    else:
        # Old hook payloads lack native identity. Retain them in the explicitly
        # separate legacy store; never add them to reconstructed history.
        from skylls.usage import record_event
        record_event(skill, session or 'unknown', Path(data.get('cwd') or '').name)


def main() -> None:
    try:
        _handle(json.load(sys.stdin))
    except Exception:  # noqa: BLE001 - fail silently, never interrupt the harness
        sys.exit(0)


if __name__ == "__main__":
    main()
