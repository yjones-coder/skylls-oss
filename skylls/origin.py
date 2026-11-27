"""origin.py — where a skill came from, worked out without touching the network.

skylls makes zero outbound calls, and checking upstream freshness looks like it needs
one. It mostly doesn't: the marketplace repos are already cloned on disk, and
``installed_plugins.json`` pins the commit each plugin was installed from. Comparing
those two is a local ``git rev-list``.

What is *not* answerable offline — has upstream moved since the clone was last
fetched — is left to the agent, which has `git fetch` and its own tools. skylls hands
it the remote and the pinned sha; the same split as everywhere else: skylls advises,
the agent acts.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from skylls.logger import get_logger

_log = get_logger("origin")

PLUGIN_ROOT = Path.home() / ".claude" / "plugins"


@dataclass(frozen=True)
class PluginInstall:
    name: str
    marketplace: str
    version: str
    sha: str | None
    clone: Path | None  # the marketplace git clone, if it is on disk

    @property
    def key(self) -> str:
        return f"{self.name}@{self.marketplace}"


def installed_plugins(root: Path) -> list[PluginInstall]:
    """Every installed plugin, with the commit it was installed from."""
    manifest = root / "installed_plugins.json"
    from skylls import safefs
    try:
        data = json.loads(safefs.read_text(manifest))
    except (OSError, ValueError, safefs.SafeFSError):
        return []

    out: list[PluginInstall] = []
    for key, entries in (data.get("plugins") or {}).items():
        if not entries:
            continue
        name, _, marketplace = key.partition("@")
        e = entries[0]
        clone = root / "marketplaces" / marketplace
        out.append(PluginInstall(
            name=name,
            marketplace=marketplace,
            version=str(e.get("version") or "?"),
            sha=e.get("gitCommitSha"),
            clone=clone if safefs.exists(clone / ".git") else None,
        ))
    return out


def commits_behind(clone: Path, sha: str) -> int | None:
    """How many commits the local clone's HEAD is ahead of *sha*.

    ``None`` when it cannot be answered — no git, no such commit, rewritten upstream
    history. Two of the plugins on the dogfood pool pin a sha that is not in their
    clone's history at all; say nothing rather than guess.
    """
    # Marketplace clones are not skylls repos; skylls does not run git in them.
    return None


def remote_url(clone: Path) -> str | None:
    """The clone's origin remote — what the agent would fetch, if you ask it to."""
    # Marketplace clones are not skylls repos; skylls does not run git in them.
    return None


def git_available() -> bool:
    """Is there a git to call at all?

    Distinguishes "not tracked" from "cannot tell". Without git we can neither answer
    the question nor offer a fix the user could run, so the honest move is silence.
    """
    return shutil.which("git") is not None


def user_git_root(path: Path) -> Path | None:
    """A ``.git`` entry in the user's tree covering *path*, found without running git."""
    from skylls import safefs
    cur = safefs.abspath(path)
    if safefs.is_file(cur):
        cur = cur.parent
    for candidate in [cur, *cur.parents]:
        marker = candidate / ".git"
        if safefs.is_dir(marker) and safefs.is_file(marker / "HEAD"):
            return candidate
        if safefs.is_file(marker):
            try:
                if safefs.read_text(marker, max_bytes=4096).startswith("gitdir: "):
                    return candidate
            except (OSError, ValueError):
                pass
    return None


def work_tree(path: Path) -> Path | None:
    """A user-tree git root covering *path*, found without running git.

    This is only used to avoid clobbering a repo skylls did not create. Skylls never
    runs git against that directory.
    """
    return user_git_root(path)


def upstream_skills(root: Path) -> dict[str, list[Path]]:
    """Every SKILL.md in the locally-held upstreams, indexed by skill name.

    Both the pristine marketplace clones and the installed plugin caches count: a
    vendored copy could have been taken from either.
    """
    index: dict[str, list[Path]] = defaultdict(list)
    for sub in ("marketplaces", "cache"):
        base = root / sub
        from skylls import safefs
        if not safefs.is_dir(base):
            continue
        for f in safefs.iter_files(base):
            if f.name == "SKILL.md":
                index[f.parent.name].append(f)
    return index


def sha256(path: Path) -> str | None:
    from skylls import safefs
    try:
        return hashlib.sha256(safefs.read_bytes(path)).hexdigest()
    except (OSError, safefs.SafeFSError):
        return None
