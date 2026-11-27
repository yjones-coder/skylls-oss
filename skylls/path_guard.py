"""path_guard.py — path confinement for file paths that come from the agent.

The ``snapshot_files`` MCP tool takes a list of paths straight from the
connected agent and copies those files' bytes into the snapshot store; ``undo``
writes them back. An agent acting on a prompt-injected skill file could
otherwise ask skylls to snapshot ``~/.ssh/id_rsa``. Every agent-supplied path
must pass through this guard before it is read or written.

Policy (deny by default — nothing is allowed until ``configure()`` runs):
  • Paths inside one of the configured roots are allowed.
  • For reads only, exact matches of known file paths are allowed.
  • Dotfile components below a root are always denied (.env, .ssh, …).

Symlinks are resolved before checking, so a link escaping a root is denied.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Iterable

from skylls.logger import get_logger

_log = get_logger("path_guard")


class PathGuardError(Exception):
    """Raised when a requested path falls outside the allowed roots."""


_lock = threading.Lock()
_roots: list[Path] = []
_known_files: set[Path] = set()



def _sensitive_prefixes() -> list[Path]:
    home = Path.home().expanduser().resolve()
    return [
        home / ".ssh",
        home / ".gnupg",
        home / ".claude" / "settings.json",
        home / ".codex" / "config.toml",
        home / ".hermes" / "config.yaml",
        home / ".grok" / "config.toml",
    ]


def _is_denied_target(resolved: Path) -> bool:
    for prefix in _sensitive_prefixes():
        try:
            resolved.relative_to(prefix)
            return True
        except ValueError:
            continue
    return False


def _stays_inside(path: Path, container: Path) -> bool:
    try:
        path.expanduser().resolve().relative_to(container.expanduser().resolve())
        return True
    except (ValueError, OSError):
        return False


def configure(
    roots: Iterable[str | Path],
    known_files: Iterable[str | Path] | None = None,
) -> None:
    """Set the allowed roots (scan_paths) and known node file paths."""
    global _roots, _known_files
    resolved_roots = []
    for r in roots:
        path = Path(r).expanduser().resolve()
        if _is_denied_target(path):
            continue
        resolved_roots.append(path)
    resolved_files = set()
    for f in (known_files or []):
        path = Path(f).expanduser().resolve()
        if _is_denied_target(path):
            continue
        resolved_files.add(path)
    with _lock:
        _roots = resolved_roots
        _known_files = resolved_files
    _log.info("path guard configured",
              roots=[str(r) for r in resolved_roots],
              known_files=len(resolved_files))


# Plugin skill trees that inventory can discover but that are not already
# listed in default_roots(). These are content directories only — not the
# orchestrator home (for example ~/.claude) and not plugin manifests such
# as ~/.claude/plugins/installed_plugins.json.
_PLUGIN_CONTENT_RELS = (
    Path(".claude") / "plugins" / "cache",
    Path(".codex") / "plugins" / "cache",
    Path(".grok") / "marketplace-cache",
    Path(".gemini") / "config" / "plugins",
)


def content_roots(project_root: Path | None = None) -> list[Path]:
    """Skill, agent, and plugin content directories skylls may write under."""
    from skylls.inventory import default_roots  # local: avoids an import cycle
    from skylls.locations import project_dirs

    start = project_root if project_root is not None else Path.cwd()
    roots: list[Path] = [r.path for r in default_roots(start)]
    home = Path.home()
    for base in (home, *project_dirs(start)):
        for rel in _PLUGIN_CONTENT_RELS:
            path = base / rel
            if base != home and not _stays_inside(path, base):
                continue
            roots.append(path)
    seen: set[Path] = set()
    unique: list[Path] = []
    for root in roots:
        if root in seen:
            continue
        seen.add(root)
        unique.append(root)
    return unique


def configure_defaults() -> None:
    """Confine writes to skill, agent, and plugin content directories.

    Plugin skills live outside default_roots() (for example under
    ``~/.claude/plugins/cache``), so those content trees are allowlisted
    explicitly. Orchestrator homes such as ``~/.claude`` are not roots, so
    files like ``~/.claude/settings.json`` stay out of reach.
    """
    configure(content_roots())


def resolve_allowed(path_str: str | Path, *, for_write: bool = False) -> Path:
    """Resolve *path_str* and return it if allowed, else raise PathGuardError.

    Reads (``for_write=False``) additionally accept exact known node paths.
    """
    raw = str(path_str).strip()
    if not raw:
        raise PathGuardError("No path provided")
    resolved = Path(raw).expanduser().resolve()
    if _is_denied_target(resolved):
        raise PathGuardError(f"Path is in a denied location: {raw}")

    with _lock:
        roots = list(_roots)
        known = set(_known_files)

    if not for_write and resolved in known:
        return resolved

    for root in roots:
        try:
            rel = resolved.relative_to(root)
        except ValueError:
            continue
        if any(part.startswith(".") for part in rel.parts):
            raise PathGuardError(f"Dotfile paths are not allowed: {raw}")
        return resolved

    raise PathGuardError(f"Path outside allowed roots: {raw}")
