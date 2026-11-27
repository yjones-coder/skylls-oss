"""skylls entrypoint.

    skylls start        scan + serve the companion window, auto-open browser
    skylls              same browser companion (existing default)
    skylls --no-open    serve without opening a browser
    skylls --port N     serve on a different port
    skylls mcp          run the MCP server over stdio (for `claude mcp add`)
    skylls track        list the skill roots with no history (creates nothing)
    skylls track --root P   give root P its own git history + baseline commit
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from skylls.app import DEFAULT_PORT, serve
from skylls.inventory import default_roots


def _track_one(path: Path) -> int:
    """Track one root, reporting what happened. Non-zero only when git refused."""
    from skylls import track

    result = track.track(path)
    if not result["ok"]:
        print(f"could not track {path}: {result['error']}", file=sys.stderr)
        return 1
    if result.get("already_tracked"):
        print(result["message"])
        return 0

    skills = f" ({result['skill_count']} skills)" if result["skill_count"] else ""
    print(f"tracked {result['root']}: baseline commit of "
          f"{result['file_count']} files{skills}.")
    for n in result["nested_repos"]:
        print(f"  excluded {n}/. It has its own .git; git would track none of its "
              f"contents, so it is left out rather than half-tracked.")
    print(f"history: cd {result['root']} && git log")
    return 0


def _track(root: str | None) -> int:
    """`skylls track` — give the skill roots their own git history.

    Bare, it tracks every skill root on disk; with --root, just that one. Typing the
    verb *is* the invitation — "never auto-init" governs what skylls does unprompted (a
    scan, a finding, a startup), not what it does when the user explicitly asks.
    """
    if root is not None:
        return _track_one(Path(root).expanduser())

    roots = [r.path for r in default_roots() if r.path.is_dir()]
    if not roots:
        print("no skill roots on disk. nothing to track.")
        return 0
    return max(_track_one(p) for p in roots)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="skylls", description=(
        "Skill auditor + manager. Start the browser companion in the foreground; "
        "stop it with Ctrl+C."))
    parser.add_argument("command", nargs="?", default="serve",
                        choices=["start", "serve", "mcp", "track"],
                        help="start the browser companion (serve is an alias and the default), run the MCP stdio "
                             "server, or track a skill root with git")
    parser.add_argument("--root", help="skill root to track (with the `track` command)")
    parser.add_argument("--no-open", action="store_true", help="don't auto-open the browser")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"HTTP port (default {DEFAULT_PORT})")
    parser.add_argument("--enable-usage", action="store_true",
                        help="opt in to local usage mining (reads transcripts, sent nowhere)")
    parser.add_argument("--disable-usage", action="store_true", help="opt out of usage mining")
    parser.add_argument("--write", action="store_true",
                        help="register MCP write tools (snapshot, commit, undo, revert). "
                             "Off by default; also set by SKYLLS_WRITE or [mode] write in the config file.")
    args = parser.parse_args(argv)

    if args.command == "track":
        return _track(args.root)

    from skylls import usage
    if args.enable_usage or args.disable_usage:
        from skylls.workspace import Workspace
        Workspace().command({'action': 'usage.configure', 'enabled': args.enable_usage and not args.disable_usage})

    if args.command == "mcp":
        from skylls.workspace import Workspace
        Workspace().register_project()
        from skylls.mcp_server import run  # deferred: only import mcp SDK for the mcp path
        run(write=True if args.write else None)
        return 0

    from skylls import track
    for line in track.startup_report(default_roots()):
        print(line)  # something edited your skills and it was not skylls

    if usage.is_enabled():
        from skylls.workspace import Workspace
        Workspace().start_usage_refresh()
    else:
        # First-use prompt: opt-in is default-off and explicit.
        print("usage mining is off. Skylls can show which skills actually fire by "
              "reading your local transcripts (sent nowhere). enable: skylls --enable-usage")

    serve(port=args.port, open_browser=not args.no_open)
    return 0


if __name__ == "__main__":
    sys.exit(main())
