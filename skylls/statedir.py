"""Private per-user state, never the untrusted working directory.

Skylls used to write ``.skylls_cache`` under cwd, so a cloned repository could
plant symlinks there and have later writes follow them into the user's home.
All state now lives under ``library_dir()`` (or a test override), created 0700,
with no-follow appends and atomic replaces for rewrites.
"""
from __future__ import annotations

import fcntl
import os
import stat
import tempfile
from pathlib import Path

_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def location(override: Path | None = None) -> Path:
    """The state directory path, without creating it (safe for read-only paths)."""
    from skylls.workspace import library_dir

    return Path(override) if override is not None else library_dir()


def state_dir(override: Path | None = None) -> Path:
    """Return the private state directory, creating it with 0700 permissions."""
    return ensure_private_dir(location(override))


def ensure_private_dir(path: Path) -> Path:
    """Create *path* as a 0700 directory owned by this user; never follow a link."""
    path = Path(path)
    if path.is_symlink():
        raise OSError(f"state directory must not be a symlink: {path}")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise OSError(f"state directory must be a real directory: {path}")
    if info.st_uid != os.getuid():
        raise OSError(f"state directory is not owned by this user: {path}")
    os.chmod(path, 0o700)
    return path


def owned_private_dir(path: Path) -> bool:
    """True when *path* is a 0700-or-stricter directory owned by this user."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        return False
    if info.st_uid != os.getuid():
        return False
    if info.st_mode & 0o077:
        return False
    return True


def write_bytes(path: Path, data: bytes, *, mode: int = 0o600) -> None:
    """Rewrite *path* via a temporary file and ``os.replace``, without following links."""
    path = Path(path)
    ensure_private_dir(path.parent)
    if path.is_symlink():
        path.unlink()
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_text(path: Path, text: str, *, mode: int = 0o600) -> None:
    write_bytes(path, text.encode("utf-8"), mode=mode)


def append_text(path: Path, text: str, *, mode: int = 0o600) -> None:
    """Append to *path* with ``O_NOFOLLOW`` so a planted symlink cannot be used."""
    path = Path(path)
    ensure_private_dir(path.parent)
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | _NOFOLLOW
    try:
        fd = os.open(path, flags, mode)
    except OSError:
        if path.is_symlink():
            raise OSError(f"refusing to append through a symlink: {path}") from None
        raise
    try:
        os.write(fd, text.encode("utf-8"))
    finally:
        os.close(fd)


def read_bytes(path: Path) -> bytes:
    """Read *path* without following a final symlink."""
    fd = os.open(path, os.O_RDONLY | _NOFOLLOW)
    with os.fdopen(fd, "rb") as handle:
        return handle.read()


def read_text(path: Path) -> str:
    """Read *path* without following a final symlink."""
    return read_bytes(path).decode("utf-8")


from contextlib import contextmanager


@contextmanager
def lock_exclusive(path: Path):
    """Exclusive flock on a lock file under the library dir, without following a symlink."""
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | _NOFOLLOW
    fd = os.open(path, flags, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)
