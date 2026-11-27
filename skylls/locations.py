"""Where each harness keeps skills, agents, and instruction files.

A path has one inventory source (the directory family on disk) and a list of
harnesses that actually load it. Shared folders such as ``.agents/skills`` stay
a single row so divergence and overlap findings are not invented.
"""
from __future__ import annotations

from pathlib import Path

# Harnesses that load the shared ``.agents/skills`` pack, including Antigravity
# (agy) workspace skills. Source stays "agents".
SHARED_SKILL_HARNESSES: tuple[str, ...] = ("agents", "agy", "codex", "grok", "hermes")

# Workspace folder names Antigravity still recognises besides ``.agents``.
AGY_LEGACY_DIRS: tuple[str, ...] = (".agent", "_agents", "_agent")


def repo_root(start: Path) -> Path | None:
    """Nearest ancestor (inclusive) that contains ``.git``, or None."""
    cur = start.resolve()
    for path in (cur, *cur.parents):
        if (path / ".git").exists():
            return path
    return None


def project_dirs(start: Path) -> list[Path]:
    """``start`` and each parent up to the repository root.

    If ``start`` is not inside a repository, only ``start`` is returned.
    That matches Antigravity and Codex workspace discovery.
    """
    start = start.resolve()
    root = repo_root(start)
    dirs: list[Path] = []
    cur = start
    while True:
        dirs.append(cur)
        if root is None or cur == root or cur.parent == cur:
            break
        cur = cur.parent
    return dirs


def claude_instruction_dirs(start: Path) -> list[Path]:
    """``start`` and every parent up to the filesystem root.

    Claude Code loads ``CLAUDE.md`` and ``CLAUDE.local.md`` from the working
    directory and all directories above it.
    """
    start = start.resolve()
    return [start, *start.parents]
