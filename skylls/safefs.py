"""Safe IO for untrusted skill, project, plugin-cache, marketplace and instruction paths.

Callers must go through this module rather than ``Path.read_text``, ``open`` or
``os.open``. Every path is opened component-by-component with ``openat`` and
``O_NOFOLLOW``, so a symlink anywhere in the chain cannot be followed. Content
reads and writes also refuse non-regular files, hard links, oversized files and
names that contain control characters.
"""
from __future__ import annotations

import os
import stat
from collections.abc import Iterator
from pathlib import Path

MAX_BYTES = 2_000_000
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_CLOEXEC = getattr(os, "O_CLOEXEC", 0)


class SafeFSError(OSError):
    """Raised when a path is unsafe or cannot be opened without following a link."""


def has_control_character(name: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in name)


def check_name(name: str) -> None:
    if not name or name in {".", ".."}:
        raise SafeFSError(f"path component is not allowed: {name!r}")
    if has_control_character(name):
        raise SafeFSError("path component contains a control character")


def abspath(path: Path | str) -> Path:
    """Absolute path without resolving symlinks."""
    return Path(os.path.abspath(os.fspath(path)))


def _components(path: Path | str) -> list[str]:
    absolute = abspath(path)
    if os.fspath(absolute).find("\x00") != -1:
        raise SafeFSError("path contains a NUL")
    parts = absolute.parts
    if not parts or parts[0] != os.sep:
        raise SafeFSError(f"path is not absolute: {absolute}")
    return list(parts[1:])


def _openat(dir_fd: int, name: str, flags: int, mode: int = 0o600) -> int:
    check_name(name)
    try:
        return os.open(name, flags | _NOFOLLOW | _CLOEXEC, mode, dir_fd=dir_fd)
    except OSError as exc:
        raise SafeFSError(f"cannot open {name!r}: {exc}") from exc


def _close(fd: int) -> None:
    try:
        os.close(fd)
    except OSError:
        pass


def _walk_to(path: Path | str, *, final_flags: int, final_mode: int = 0o600) -> int:
    """Open *path* by walking from ``/`` with ``O_NOFOLLOW`` on every component."""
    parts = _components(path)
    fd = os.open(os.sep, os.O_RDONLY | _DIRECTORY | _CLOEXEC)
    if not parts:
        if final_flags & _DIRECTORY or final_flags == (os.O_RDONLY | _DIRECTORY | _NOFOLLOW | _CLOEXEC):
            return fd
        _close(fd)
        raise SafeFSError("refusing to open the root as a file")
    try:
        for index, name in enumerate(parts):
            last = index == len(parts) - 1
            flags = final_flags if last else (os.O_RDONLY | _DIRECTORY)
            mode = final_mode if last else 0
            next_fd = _openat(fd, name, flags, mode)
            _close(fd)
            fd = next_fd
        return fd
    except Exception:
        _close(fd)
        raise


def lstat(path: Path | str) -> os.stat_result:
    """``lstat`` the final component; never follows a symlink."""
    parts = _components(path)
    if not parts:
        return os.lstat(os.sep)
    parent = Path(os.sep, *parts[:-1]) if len(parts) > 1 else Path(os.sep)
    dir_fd = _walk_to(parent, final_flags=os.O_RDONLY | _DIRECTORY)
    try:
        check_name(parts[-1])
        return os.stat(parts[-1], dir_fd=dir_fd, follow_symlinks=False)
    except OSError as exc:
        raise SafeFSError(f"cannot stat {path}: {exc}") from exc
    finally:
        _close(dir_fd)


def stat_path(path: Path | str, *, follow: bool = False) -> os.stat_result:
    """Stat *path*. Parents are never followed. The final component is followed only if asked."""
    if not follow:
        return lstat(path)
    parts = _components(path)
    if not parts:
        return os.stat(os.sep)
    parent = Path(os.sep, *parts[:-1]) if len(parts) > 1 else Path(os.sep)
    dir_fd = _walk_to(parent, final_flags=os.O_RDONLY | _DIRECTORY)
    try:
        check_name(parts[-1])
        return os.stat(parts[-1], dir_fd=dir_fd, follow_symlinks=True)
    except OSError as exc:
        raise SafeFSError(f"cannot stat {path}: {exc}") from exc
    finally:
        _close(dir_fd)


def readlink(path: Path | str) -> str:
    """Read the final symlink without following it."""
    parts = _components(path)
    if not parts:
        raise SafeFSError("the root is not a symlink")
    parent = Path(os.sep, *parts[:-1]) if len(parts) > 1 else Path(os.sep)
    dir_fd = _walk_to(parent, final_flags=os.O_RDONLY | _DIRECTORY)
    try:
        check_name(parts[-1])
        return os.readlink(parts[-1], dir_fd=dir_fd)
    except OSError as exc:
        raise SafeFSError(f"cannot readlink {path}: {exc}") from exc
    finally:
        _close(dir_fd)


def dereference_once(path: Path | str) -> Path:
    """If *path* is a symlink, return its immediate target; otherwise return *path*."""
    current = abspath(path)
    if not is_symlink(current):
        return current
    target = Path(readlink(current))
    if not target.is_absolute():
        target = current.parent / target
    return abspath(target)


def exists(path: Path | str) -> bool:
    try:
        lstat(path)
        return True
    except SafeFSError:
        return False


def is_symlink(path: Path | str) -> bool:
    try:
        return stat.S_ISLNK(lstat(path).st_mode)
    except SafeFSError:
        return False


def is_dir(path: Path | str, *, follow: bool = False) -> bool:
    try:
        info = stat_path(path, follow=follow) if follow else lstat(path)
        return stat.S_ISDIR(info.st_mode)
    except SafeFSError:
        return False


def is_file(path: Path | str, *, follow: bool = False) -> bool:
    """True for a regular file. By default a symlink is not a file."""
    try:
        info = stat_path(path, follow=follow) if follow else lstat(path)
        return stat.S_ISREG(info.st_mode)
    except SafeFSError:
        return False


def _fstat_checked(fd: int, *, allow_hardlink: bool, max_bytes: int | None) -> os.stat_result:
    info = os.fstat(fd)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise SafeFSError("refusing a non-regular file")
    if not allow_hardlink and info.st_nlink != 1:
        raise SafeFSError("refusing a hardlinked file")
    if max_bytes is not None and info.st_size > max_bytes:
        raise SafeFSError(f"file is larger than {max_bytes} bytes")
    return info


def read_bytes(path: Path | str, *, max_bytes: int = MAX_BYTES, allow_hardlink: bool = False) -> bytes:
    fd = _walk_to(path, final_flags=os.O_RDONLY)
    try:
        _fstat_checked(fd, allow_hardlink=allow_hardlink, max_bytes=max_bytes)
        data = os.read(fd, (max_bytes or 0) + 1 if max_bytes is not None else 1_000_000_000)
        if max_bytes is not None and len(data) > max_bytes:
            raise SafeFSError(f"file is larger than {max_bytes} bytes")
        return data
    finally:
        _close(fd)


def read_text(path: Path | str, *, max_bytes: int = MAX_BYTES, encoding: str = "utf-8",
              errors: str | None = None, allow_hardlink: bool = False) -> str:
    data = read_bytes(path, max_bytes=max_bytes, allow_hardlink=allow_hardlink)
    if errors is None:
        return data.decode(encoding)
    return data.decode(encoding, errors=errors)


def write_bytes(path: Path | str, data: bytes, *, mode: int = 0o600, allow_hardlink: bool = False) -> None:
    parts = _components(path)
    if not parts:
        raise SafeFSError("cannot write the root")
    parent = Path(os.sep, *parts[:-1]) if len(parts) > 1 else Path(os.sep)
    name = parts[-1]
    check_name(name)
    dir_fd = _walk_to(parent, final_flags=os.O_RDONLY | _DIRECTORY)
    try:
        try:
            existing = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        except FileNotFoundError:
            existing = None
        except OSError as exc:
            raise SafeFSError(f"cannot stat {path}: {exc}") from exc
        if existing is not None:
            if stat.S_ISLNK(existing.st_mode) or not stat.S_ISREG(existing.st_mode):
                raise SafeFSError("refusing to write through a non-regular file")
            if not allow_hardlink and existing.st_nlink != 1:
                raise SafeFSError("refusing to write a hardlinked file")
            flags = os.O_WRONLY | os.O_TRUNC
        else:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        fd = _openat(dir_fd, name, flags, mode)
        try:
            after = _fstat_checked(fd, allow_hardlink=allow_hardlink, max_bytes=None)
            if existing is not None and (after.st_ino, after.st_dev) != (existing.st_ino, existing.st_dev):
                raise SafeFSError("file changed while opening it")
            os.write(fd, data)
        finally:
            _close(fd)
    finally:
        _close(dir_fd)


def write_text(path: Path | str, text: str, *, mode: int = 0o600, encoding: str = "utf-8") -> None:
    write_bytes(path, text.encode(encoding), mode=mode)


def unlink(path: Path | str) -> None:
    """Remove a regular file, never a symlink or directory."""
    parts = _components(path)
    if not parts:
        raise SafeFSError("cannot unlink the root")
    parent = Path(os.sep, *parts[:-1]) if len(parts) > 1 else Path(os.sep)
    name = parts[-1]
    dir_fd = _walk_to(parent, final_flags=os.O_RDONLY | _DIRECTORY)
    try:
        info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise SafeFSError("refusing to unlink a non-regular file")
        os.unlink(name, dir_fd=dir_fd)
    except SafeFSError:
        raise
    except OSError as exc:
        raise SafeFSError(f"cannot unlink {path}: {exc}") from exc
    finally:
        _close(dir_fd)


def iterdir(path: Path | str, *, follow: bool = False, reject_control: bool = False) -> list[Path]:
    """List a directory. Symlink directories are refused unless *follow* is true."""
    if not is_dir(path, follow=follow):
        raise SafeFSError(f"not a directory: {path}")
    if follow and is_symlink(path):
        parts = _components(path)
        parent = Path(os.sep, *parts[:-1]) if len(parts) > 1 else Path(os.sep)
        dir_fd = _walk_to(parent, final_flags=os.O_RDONLY | _DIRECTORY)
        try:
            check_name(parts[-1])
            fd = os.open(parts[-1], os.O_RDONLY | _DIRECTORY | _CLOEXEC, dir_fd=dir_fd)
        finally:
            _close(dir_fd)
    else:
        fd = _walk_to(path, final_flags=os.O_RDONLY | _DIRECTORY)
    try:
        names = os.listdir(fd)
    finally:
        _close(fd)
    base = abspath(path)
    if reject_control and any(has_control_character(name) for name in names):
        raise SafeFSError("directory contains a name with a control character")
    return [base / name for name in sorted(names) if not has_control_character(name)]


def walk(root: Path | str, *, reject_control: bool = False) -> Iterator[tuple[Path, list[Path], list[Path]]]:
    """Yield ``(dirpath, dirpaths, filepaths)`` without following any symlink."""
    start = abspath(root)
    if not is_dir(start):
        return
    stack = [start]
    while stack:
        current = stack.pop()
        dirs: list[Path] = []
        files: list[Path] = []
        try:
            entries = iterdir(current, reject_control=reject_control)
        except SafeFSError:
            if reject_control:
                raise
            continue
        for entry in entries:
            if is_dir(entry):
                dirs.append(entry)
            elif is_file(entry):
                files.append(entry)
        yield current, dirs, files
        stack.extend(reversed(dirs))


def iter_files(root: Path | str, *, suffix: str | None = None) -> list[Path]:
    found: list[Path] = []
    for _dirpath, _dirs, files in walk(root):
        for path in files:
            if suffix is None or path.name.endswith(suffix) or path.suffix == suffix:
                found.append(path)
    return found
