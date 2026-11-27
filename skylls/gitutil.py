"""Git runner that never reads a work-tree .git.

Skylls keeps each repo it initialises under ``library_dir()/repos/<token>`` and
always passes ``--git-dir`` and ``--work-tree``, so a planted or swapped ``.git``
in the user's tree cannot run hooks, filters or other config-driven commands.
"""
from __future__ import annotations

from skylls import safefs

import os
import subprocess
from pathlib import Path

from skylls.logger import get_logger

_log = get_logger("gitutil")

DEFAULT_NAME = "skylls"
DEFAULT_EMAIL = "skylls@localhost"

_SAFE_CONFIG = (
    "core.hooksPath=/dev/null",
    "core.fsmonitor=false",
    "core.useBuiltinFSMonitor=false",
    "core.untrackedCache=false",
    "core.pager=cat",
    "core.attributesFile=/dev/null",
    "commit.gpgSign=false",
    "tag.gpgSign=false",
    "diff.external=",
    "diff.tool=",
    "merge.tool=",
    "sequence.editor=true",
    "core.editor=true",
    "core.sshCommand=",
    "core.gitProxy=",
    "credential.helper=",
    "interactive.diffFilter=",
    "gpg.program=",
    "gpg.ssh.program=",
    "protocol.ext.allow=never",
    "diff.ignoreSubmodules=all",
    "status.submoduleSummary=false",
    "submodule.recurse=false",
)

_SCRUB_KEYS = {
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_COMMON_DIR",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
}


def git_env(base: dict[str, str] | None = None) -> dict[str, str]:
    """Environment for a git subprocess: no system or global config, no prompts."""
    env = dict(base if base is not None else os.environ)
    for key in list(env):
        if key in _SCRUB_KEYS:
            env.pop(key, None)
        elif key in {"GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS"} or key.startswith("GIT_CONFIG_KEY_") or key.startswith("GIT_CONFIG_VALUE_"):
            env.pop(key, None)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_SYSTEM"] = os.devnull
    env["GIT_ATTR_NOSYSTEM"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_ASKPASS"] = ""
    env["GIT_EDITOR"] = "true"
    env["GIT_PAGER"] = "cat"
    env["GIT_EXTERNAL_DIFF"] = ""
    env["GIT_OPTIONAL_LOCKS"] = "0"
    return env


def _global_identity() -> tuple[str, str]:
    """Read user.name / user.email from the real global config, outside any repo."""
    env = dict(os.environ)
    for key in list(env):
        if key in _SCRUB_KEYS or key in {
            "GIT_CONFIG_GLOBAL",
            "GIT_CONFIG_SYSTEM",
            "GIT_CONFIG_NOSYSTEM",
        }:
            env.pop(key, None)
        elif key in {"GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS"} or key.startswith("GIT_CONFIG_KEY_") or key.startswith("GIT_CONFIG_VALUE_"):
            env.pop(key, None)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_ASKPASS"] = ""

    def _get(key: str) -> str:
        try:
            result = subprocess.run(
                ["git", "config", "--global", "--get", key],
                cwd="/",
                env=env,
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (OSError, subprocess.SubprocessError):
            return ""
        if result.returncode != 0:
            return ""
        return result.stdout.strip()

    return _get("user.name") or DEFAULT_NAME, _get("user.email") or DEFAULT_EMAIL


def repos_dir() -> Path:
    from skylls.statedir import ensure_private_dir
    from skylls.workspace import library_dir

    return ensure_private_dir(library_dir() / "repos")


def is_library_git_dir(path: Path) -> bool:
    """True when *path* is a git directory skylls created under library_dir()/repos."""
    try:
        resolved = Path(path).resolve()
        resolved.relative_to(repos_dir().resolve())
    except (ValueError, OSError):
        return False
    return safefs.is_file(resolved / "HEAD") or safefs.is_dir(resolved / "objects")


def git_dir_for(work_tree: Path) -> Path | None:
    """The library git directory for *work_tree*, or None if skylls did not init it."""
    from skylls import track

    return track.git_dir_for(work_tree)


def _argv(git_dir: Path, work_tree: Path | None, *args: str) -> list[str]:
    name, email = _global_identity()
    cmd = ["git", "--git-dir", str(git_dir)]
    if work_tree is not None:
        cmd.extend(["--work-tree", str(Path(os.path.abspath(work_tree)))])
    for item in _SAFE_CONFIG:
        cmd.extend(["-c", item])
    cmd.extend(["-c", f"user.name={name}", "-c", f"user.email={email}"])
    cmd.extend(args)
    return cmd


def init(work_tree: Path, git_dir: Path) -> subprocess.CompletedProcess[str]:
    """Create a new bare-style git directory under the library and attach *work_tree*."""
    from skylls.statedir import ensure_private_dir

    git_dir = Path(git_dir)
    ensure_private_dir(git_dir.parent)
    if not is_library_git_dir(git_dir.parent) and git_dir.parent.resolve() != repos_dir().resolve():
        # parent of token dir must be repos_dir
        try:
            git_dir.resolve().relative_to(repos_dir().resolve())
        except ValueError:
            return subprocess.CompletedProcess(["init"], 128, "", "git dir is not under the skylls library")
    try:
        r = subprocess.run(
            ["git", "--git-dir", str(git_dir), "init", "--bare", "-q"],
            capture_output=True,
            text=True,
            timeout=60,
            env=git_env(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return subprocess.CompletedProcess(["init"], 127, "", f"git could not run: {exc}")
    if r.returncode != 0:
        return r
    # A bare repo rejects work-tree writes until it is marked non-bare. core.worktree
    # is deliberately left unset so the work tree always comes from the command line.
    config = subprocess.run(
        _argv(git_dir, None, "config", "core.bare", "false"),
        capture_output=True,
        text=True,
        timeout=30,
        env=git_env(),
    )
    if config.returncode != 0:
        return config
    return r


def run(
    cwd: Path,
    *args: str,
    timeout: float = 60,
    stdin: str | None = None,
    git_dir: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run git against the library git dir for *cwd*. Never reads a work-tree .git."""
    git_dir = Path(git_dir) if git_dir is not None else git_dir_for(cwd)
    if git_dir is None or not is_library_git_dir(git_dir):
        return subprocess.CompletedProcess(args, 128, "", "not a skylls-tracked repository")
    try:
        r = subprocess.run(
            _argv(git_dir, cwd, *args),
            capture_output=True,
            text=True,
            timeout=timeout,
            input=stdin,
            env=git_env(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        _log.error(
            "git could not run",
            root=str(cwd),
            args=list(args),
            error=type(exc).__name__,
            message=str(exc),
        )
        return subprocess.CompletedProcess(args, 127, "", f"git could not run: {exc}")
    if r.returncode != 0:
        _log.warning(
            "git non-zero",
            root=str(cwd),
            args=list(args),
            returncode=r.returncode,
            stderr=r.stderr.strip()[:200],
        )
    return r
