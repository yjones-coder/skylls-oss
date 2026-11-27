#!/usr/bin/env python3
"""PostToolUse hook for Skylls — thin shim over ``skylls.hook``.

Claude Code delivers the event as JSON on stdin (the old env-var version read
CLAUDE_TOOL_NAME and recorded 0 rows). The logic lives in ``skylls/hook.py`` so
the repo script and the plugin bundle share one implementation; the plugin uses
the ``skylls-hook`` console script.

Installation (one-time) — add to your Claude Code settings:

  {"hooks": {"PostToolUse": [
    {"command": "uvx --from git+https://github.com/yjones-coder/skylls-oss@v0.1.0 skylls-hook"}]}}
"""
from __future__ import annotations

import sys

from skylls.hook import _handle, main  # noqa: F401 - _handle re-exported for tests

if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - fail silently, never interrupt the harness
        sys.exit(0)
