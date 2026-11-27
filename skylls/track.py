"""track.py — give a skill root its own git history.

Plain `git init` at the root itself, so the user gets *ordinary git*: `cd
~/.claude/skills && git log` works with no `GIT_DIR`/`GIT_WORK_TREE` plumbing. The
baseline commit it makes is the thing every later diff is measured against — and the
thing that would have made the `wiki-ingest` corruption visible instead of silent.

The load-bearing constraint is **independence**. The user's adjustments are their own
history; the repo the skills came from is upstream's. So: never inside a marketplace
clone (read-only, always), never a plugin cache (replaced wholesale on update), and
never a remote (that is a publishing decision, not a versioning one).
"""
from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

from skylls import gitutil, origin, safefs
from skylls.logger import get_logger

_log = get_logger("track")

GITIGNORE = """\
.skylls_cache/
*.pyc
__pycache__/
.DS_Store
"""

BASELINE = "skylls: baseline {n} files"


def _git(root: Path, *args: str):
    """Run git through the shared safety helper. Never raises."""
    return gitutil.run(root, *args)


def _registry_path() -> Path:
    from skylls.workspace import library_dir
    return library_dir() / "tracked-roots.json"



def _root_key(root: Path) -> str:
    return str(Path(os.path.abspath(root)))


def git_dir_for(root: Path | None) -> Path | None:
    """Library git directory for the tracked root covering *root*, if it exists."""
    if root is None:
        return None
    data = _load_registry()
    cur = Path(os.path.abspath(root))
    if not safefs.is_dir(cur):
        cur = cur.parent
    for candidate in [cur, *cur.parents]:
        key = _root_key(candidate)
        token = data.get(key) or data.get(str(candidate))
        if not token:
            try:
                token = data.get(str(Path(key).resolve()))
            except OSError:
                token = None
        if not token:
            continue
        git_dir = gitutil.repos_dir() / token
        if gitutil.is_library_git_dir(git_dir):
            return git_dir
    return None


def tracked_root(path: Path | None) -> Path | None:
    """The skylls-tracked work tree covering *path*, or None."""
    if path is None:
        return None
    data = _load_registry()
    cur = Path(os.path.abspath(path))
    if not safefs.is_dir(cur):
        cur = cur.parent
    for candidate in [cur, *cur.parents]:
        key = _root_key(candidate)
        token = data.get(key) or data.get(str(candidate))
        if not token:
            continue
        git_dir = gitutil.repos_dir() / token
        if gitutil.is_library_git_dir(git_dir):
            return Path(key)
    return None


def _load_registry() -> dict[str, str]:
    """Map of work-tree path -> unforgeable marker issued at ``git init`` time."""
    path = _registry_path()
    try:
        from skylls.statedir import read_text
        data = json.loads(read_text(path))
    except (OSError, json.JSONDecodeError, TypeError, FileNotFoundError):
        return {}
    if isinstance(data, list):
        # Earlier builds stored a plain path list of roots skylls itself recorded.
        return {str(Path(item).resolve()): "migrated" for item in data if item}
    if isinstance(data, dict):
        out: dict[str, str] = {}
        for key, value in data.items():
            try:
                out[str(Path(key).resolve())] = str(value)
            except (OSError, TypeError):
                continue
        return out
    return {}


def recorded_roots() -> list[Path]:
    """Work trees that ``skylls track`` created and recorded."""
    return [Path(item) for item in _load_registry()]


def record_root(root: Path) -> None:
    from skylls.statedir import write_text
    root_key = _root_key(root)
    data = _load_registry()
    data.setdefault(root_key, secrets.token_hex(16))
    write_text(_registry_path(), json.dumps(data, indent=2, sort_keys=True) + "\n")


def is_skylls_repo(root: Path | None) -> bool:
    if root is None:
        return False
    return git_dir_for(root) is not None


def commit_all(root: Path, message: str) -> dict:
    """Commit everything dirty in *root* as ``skylls: <message>``.

    ``{"sha": <sha>, "error": None}``  — history was written.
    ``{"sha": None, "error": None}``   — nothing to commit, or the root is not tracked.
    ``{"sha": None, "error": <why>}``  — git refused (no committer identity, read-only
                                         work tree, index lock).

    The third case must never be collapsed into the second. Reporting "no history was
    written" as success tells the caller its change is safely recorded when git in fact
    refused it — which is the exact silence this module exists to end.
    """
    if not origin.git_available() or not is_skylls_repo(tracked_root(root) or root):
        return {"sha": None, "error": None}
    if not drift(root)["dirty"]:
        return {"sha": None, "error": None}

    try:
        _write_excludes(root, _nested_git_names(root))
    except safefs.SafeFSError:
        return {"sha": None, "error": "The root contains a name with a control character and cannot be committed safely."}
    add = _git(root, "add", "-A")
    if add.returncode != 0:
        return {"sha": None, "error": add.stderr.strip() or "git add failed"}
    if not _unstage_gitlinks(root):
        return {"sha": None, "error": "could not remove nested repository entries from the index"}

    commit = _git(root, "commit", "-q", "--no-verify", "-m", f"skylls: {message}")
    if commit.returncode != 0:
        return {"sha": None,
                "error": commit.stderr.strip() or commit.stdout.strip() or "git commit failed"}

    sha = _git(root, "rev-parse", "HEAD").stdout.strip()
    _log.info("change committed", root=str(root), message=message, sha=sha[:8])
    return {"sha": sha, "error": None}


_SEP = "\x1f"


def history(path: Path, limit: int = 20) -> list[dict] | None:
    """Commits touching *path*, newest first. ``None`` if it is not in a work tree.

    Bounded by *limit* for the same reason `get_diff` is capped: an unbounded history
    dump costs the agent more context than the answer is worth.
    """
    root = tracked_root(path)
    if not origin.git_available() or not is_skylls_repo(root):
        return None

    r = _git(root, "log", f"-{limit}", f"--pretty=format:%H{_SEP}%aI{_SEP}%s",
             "--numstat", "--", str(path))
    if r.returncode != 0:
        return None

    commits: list[dict] = []
    for line in r.stdout.splitlines():
        if _SEP in line:
            sha, date, message = line.split(_SEP, 2)
            commits.append({"sha": sha, "date": date, "message": message,
                            "added": 0, "deleted": 0})
        elif "\t" in line and commits:
            added, deleted, _, *_rest = line.split("\t") + [""]
            # "-" is git's marker for a binary file: no line delta exists to report.
            commits[-1]["added"] += int(added) if added.isdigit() else 0
            commits[-1]["deleted"] += int(deleted) if deleted.isdigit() else 0
    return commits


def commit_exists(skill_dir: Path, commit: str) -> bool:
    """Does *commit* resolve in the repo holding *skill_dir*?

    Asked separately so a typo'd sha cannot masquerade as "the skill wasn't in that
    commit" — one sends you to `get_history`, the other to an imaginary skill problem.
    """
    root = tracked_root(skill_dir)
    if not origin.git_available() or not is_skylls_repo(root):
        return False
    return _git(root, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{commit}^{{commit}}").returncode == 0


def files_at(skill_dir: Path, commit: str) -> list[Path] | None:
    """Every file of *skill_dir* as of *commit*. ``None`` if the root is not tracked.

    Empty list means the skill did not exist at that commit — a different answer from
    "cannot tell", and the caller must not conflate them. Callers must check
    :func:`commit_exists` first: a bad sha would otherwise also come back empty.
    """
    root = tracked_root(skill_dir)
    if not origin.git_available() or not is_skylls_repo(root):
        return None

    rel = skill_dir.relative_to(root)
    r = _git(root, "ls-tree", "-r", "--name-only", "--end-of-options", commit, "--", str(rel))
    if r.returncode != 0:
        return []
    return [root / line for line in r.stdout.splitlines() if line.strip()]


def restore_dir(skill_dir: Path, commit: str) -> bool:
    """Restore *skill_dir* to its state at *commit*. Only that directory, never the tree.

    A skill is a directory, not a file: `git checkout` handles the bundled resources and
    binary content correctly, which hand-rolling `git show` per file does not.
    """
    root = tracked_root(skill_dir)
    if not is_skylls_repo(root):
        return False
    rel = skill_dir.relative_to(root)
    return _git(root, "checkout", "--end-of-options", commit, "--", str(rel)).returncode == 0


def uncommitted_under(skill_dir: Path) -> list[str]:
    """Dirty paths (repo-relative) inside *skill_dir*. Empty if clean or untracked."""
    root = tracked_root(skill_dir)
    if not is_skylls_repo(root):
        return []
    rel = f"{skill_dir.relative_to(root)}/"
    return [f for f in drift(root)["files"] if f.startswith(rel)]


def roots_for(paths: list[Path]) -> list[Path]:
    """The distinct tracked work-trees holding *paths*. Untracked paths contribute none."""
    seen: dict[str, Path] = {}
    for p in paths:
        wt = tracked_root(p)
        if is_skylls_repo(wt):
            seen[str(wt)] = wt
    return list(seen.values())


def drift(root: Path) -> dict:
    """Uncommitted changes in a tracked root: something edited your skills, not skylls.

    **Read-only, always.** A scan reports drift; it never commits it away. Quietly
    committing would destroy the one signal that would have caught the `wiki-ingest`
    corruption — by the act of looking for it.
    """
    if not origin.git_available() or not is_skylls_repo(tracked_root(root) or root):
        return {"tracked": False, "dirty": False, "files": []}

    r = _git(root, "status", "--porcelain", "--ignore-submodules=all")
    if r.returncode != 0:
        return {"tracked": False, "dirty": False, "files": []}

    files = [line[3:].strip() for line in r.stdout.splitlines() if line.strip()]
    return {"tracked": True, "dirty": bool(files), "files": files, "root": str(root)}


def startup_report(roots) -> list[str]:
    """Human lines for every tracked root carrying uncommitted changes.

    Empty when everything is clean, so a quiet startup means "nothing edited your
    skills behind your back" rather than "skylls did not look".
    """
    lines: list[str] = []
    for r in roots:
        d = drift(r.path)
        if not d["dirty"]:
            continue
        lines.append(f"{r.path} has {len(d['files'])} uncommitted change(s) — "
                     f"something edited your skills and it was not skylls:")
        lines += [f"  {f}" for f in d["files"]]
        lines.append(f"  review: cd {r.path} && git diff")
    return lines


def _is_upstream(root: Path) -> bool:
    """Is *root* inside a plugin cache or a marketplace clone? Then it is not ours.

    Matched by shape (`.claude/plugins/...`), not by the bare word "plugins" — the user
    is entitled to a directory of their own called `plugins`, and refusing to track it
    would leave their real work with no history for no reason.
    """
    if origin.PLUGIN_ROOT == root or origin.PLUGIN_ROOT in root.parents:
        return True
    parts = root.parts
    return any(part == "plugins" and parts[i - 1].startswith(".")
               for i, part in enumerate(parts) if i)


def _nested_git_names(root: Path) -> list[str]:
    """Relative paths of nested .git entries; reject names git cannot exclude safely."""
    root = safefs.abspath(root)
    names: list[str] = []
    for dirpath, _dirs, _files in safefs.walk(root, reject_control=True):
        if dirpath == root:
            continue
        git = dirpath / ".git"
        if not safefs.exists(git):
            continue
        rel = str(dirpath.relative_to(root))
        names.append(rel)
    return sorted(names)


def _write_excludes(root: Path, nested: list[str]) -> None:
    """Refresh the private exclude file immediately before an index update."""
    exclude = GITIGNORE
    if nested:
        exclude += "\n# nested git repos - their own history, not ours (skylls track)\n"
        for name in nested:
            escaped = name.replace("\\", "\\\\").replace("*", "[*]").replace("?", "[?]").replace("[", "[[]")
            exclude += f"/{escaped}/\n"
    from skylls.statedir import ensure_private_dir, write_text
    info = gitutil.repos_dir() / _load_registry()[_root_key(root)] / "info"
    ensure_private_dir(info)
    write_text(info / "exclude", exclude)


def _unstage_gitlinks(root: Path) -> bool:
    """Remove every staged gitlink, including one added after tracking began."""
    listing = _git(root, "ls-files", "--stage", "-z")
    if listing.returncode != 0:
        return False
    paths = []
    for entry in listing.stdout.split("\0"):
        if not entry:
            continue
        metadata, path = entry.split("\t", 1)
        if metadata.startswith("160000 "):
            paths.append(path)
    return all(_git(root, "update-index", "--force-remove", "--", path).returncode == 0 for path in paths)


def track(root: Path) -> dict:
    """Initialise a tracking repo at *root* and commit a baseline. Idempotent."""
    if not origin.git_available():
        return {"ok": False, "error": (
            "git is not on PATH, so there is nothing to make a history with. Install "
            "git and run this again."
        )}

    if _is_upstream(root):
        return {"ok": False, "error": (
            f"{root} is upstream's, not yours: plugin caches are replaced wholesale on "
            f"`claude plugin update` and marketplace clones are someone else's repo. "
            f"Tracking either means fighting the updater forever. Track your own skill "
            f"roots instead."
        )}

    if is_skylls_repo(root):
        return {"ok": True, "already_tracked": True, "root": str(root), "message": (
            f"{root} is already tracked — nothing to do. Its history is available "
            f"through skylls (get_history)."
        )}

    existing = origin.user_git_root(root)
    if existing is not None and Path(os.path.abspath(existing)) != Path(os.path.abspath(root)):
        return {"ok": True, "already_tracked": True, "root": str(root), "message": (
            f"{root} is already tracked by the git repo at {existing} — nothing to do."
        )}
    if existing is not None and Path(os.path.abspath(existing)) == Path(os.path.abspath(root)):
        registered = _root_key(root) in _load_registry() or str(Path(os.path.abspath(root))) in _load_registry()
        if not registered:
            try:
                registered = str(root.resolve()) in _load_registry()
            except OSError:
                registered = False
        if not registered:
            return {"ok": False, "already_tracked": False, "root": str(root), "error": (
                f"{existing} is already a git repository that skylls did not create. "
                "skylls only tracks repositories it initialised itself."
            )}

    try:
        nested = _nested_git_names(root)
    except safefs.SafeFSError:
        return {"ok": False, "error": "The root contains a name with a control character and cannot be tracked safely."}
    skills = [
        p for p in safefs.iter_files(root)
        if p.name == "SKILL.md"
        and not any(str(p.relative_to(root)).startswith(n + "/") for n in nested)
    ]

    record_root(root)
    token = _load_registry()[_root_key(root)]
    git_dir = gitutil.repos_dir() / token
    init = gitutil.init(root, git_dir)
    if init.returncode != 0:
        return {"ok": False, "error": init.stderr.strip() or init.stdout.strip()}

    _write_excludes(root, nested)
    add = _git(root, "add", "-A")
    if add.returncode != 0:
        return {"ok": False, "error": add.stderr.strip()}
    if not _unstage_gitlinks(root):
        return {"ok": False, "error": "could not remove nested repository entries from the index"}

    # Count what is actually going INTO the commit, not what we guessed by globbing for
    # SKILL.md: the agents roots hold bare `<name>.md`, so that guess reported "baseline
    # 0 skills" while committing 29 files — indistinguishable from having captured nothing.
    staged = _git(root, "diff", "--cached", "--name-only", "--ignore-submodules=all")
    files = [ln for ln in staged.stdout.splitlines() if ln.strip()]

    commit = _git(root, "commit", "-q", "--no-verify", "-m", BASELINE.format(n=len(files)))
    if commit.returncode != 0:
        return {"ok": False, "error": commit.stderr.strip() or commit.stdout.strip()}

    _log.info("root tracked", root=str(root), files=len(files), skills=len(skills),
              nested=len(nested))
    return {"ok": True, "root": str(root), "file_count": len(files),
            "skill_count": len(skills), "nested_repos": nested}
