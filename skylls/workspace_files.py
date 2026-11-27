"""Read-only skill trees. Discovery permission never grants file-write authority."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from skylls import safefs
from skylls.statedir import read_text as read_state_text

SKIP_DIRS = {'.git', '.hg', '.svn', '__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache', 'node_modules', '.venv', 'venv', '.skylls_cache'}
SKIP_FILES = {'.DS_Store', '.usage.json'}


def skill_dir(directory: Path) -> Path:
    """The real directory of a skill. A symlink start is dereferenced once."""
    directory = safefs.abspath(directory)
    if safefs.is_symlink(directory):
        if not safefs.is_dir(directory, follow=True):
            raise ValueError('Skill has a symbolic link; content equality is not established')
        return safefs.dereference_once(directory)
    if not safefs.is_dir(directory):
        raise ValueError('Skill has a symbolic link; content equality is not established')
    return directory


def files_in(directory: Path) -> list[Path]:
    """Include supporting files and dotfiles; refuse nested symlinks and partial trees.

    The starting directory may itself be a symlink to a skill; children are never followed.
    """
    root = skill_dir(directory)
    result = []

    def rec(base: Path) -> None:
        rel_parts = Path(base).relative_to(root).parts if Path(base) != Path(root) else ()
        if any(part in SKIP_DIRS for part in rel_parts):
            return
        for entry in safefs.iterdir(base):
            if safefs.is_symlink(entry):
                raise ValueError('Skill has a symbolic link; content equality is not established')
            if safefs.is_dir(entry):
                rec(entry)
            elif safefs.is_file(entry):
                if entry.name in SKIP_FILES or entry.name.endswith(('.pyc', '.pyo')):
                    continue
                result.append(entry)

    rec(root)
    return sorted(result)


def _hash_tree(directory: str, signature: tuple) -> str:
    digest = hashlib.sha256()
    for relative, size, mtime, ctime, inode in signature:
        path = Path(directory) / relative
        data = safefs.read_bytes(path)
        info = safefs.lstat(path)
        if (info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino) != (size, mtime, ctime, inode):
            raise ValueError('Skill changed while reading; retry the scan')
        name = relative.encode('utf-8')
        digest.update(len(name).to_bytes(8, 'big')); digest.update(name)
        digest.update(len(data).to_bytes(8, 'big')); digest.update(data)
    return digest.hexdigest()


def fingerprint(directory: Path) -> tuple[str | None, str | None, list[str]]:
    try:
        root = skill_dir(directory)
        skill_md = root / 'SKILL.md'
        if safefs.is_symlink(skill_md) or not safefs.is_file(skill_md):
            return None, 'SKILL.md is unavailable', []
        paths = files_in(directory)
        signature = []
        for path in paths:
            info = safefs.lstat(path)
            signature.append((path.relative_to(root).as_posix(), info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino))
        return _hash_tree(str(root), tuple(signature)), None, [part[0] for part in signature]
    except (OSError, ValueError):
        return None, 'The complete skill tree could not be read safely', []


def read_file(row: dict, relative: str) -> str:
    """Only a listed file inside an inventory skill; no arbitrary path reads."""
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise ValueError('A relative supporting-file path is required')
    root = safefs.abspath(row['path'])
    if safefs.is_symlink(root) or not safefs.is_dir(root):
        raise ValueError('Path is outside the readable skill tree')
    target = root / relative
    if '..' in Path(relative).parts or safefs.is_symlink(target) or any(safefs.is_symlink(parent) for parent in target.parents if parent != root and root in parent.parents):
        raise ValueError('Path is outside the readable skill tree')
    if relative not in [path.relative_to(root).as_posix() for path in files_in(root)]:
        raise ValueError('File is not a readable supporting file')
    if safefs.lstat(target).st_size > 2_000_000:
        raise ValueError('File is too large for the text reader')
    try:
        return safefs.read_text(target)
    except UnicodeError as exc:
        raise ValueError('This supporting file is binary; it is included in version comparison') from exc


def read_primary(row: dict) -> str:
    """Read a skill's SKILL.md or an agent's file, refusing any symlink."""
    root = Path(row['path'])
    relative = 'SKILL.md' if row.get('kind') == 'skill' else Path(root.name).name
    if row.get('kind') == 'skill':
        return read_file(row, 'SKILL.md')
    # Agent rows point at the file itself, not a skill directory.
    path = root
    try:
        return safefs.read_text(path)
    except safefs.SafeFSError as exc:
        raise ValueError(str(exc)) from exc
    except UnicodeError as exc:
        raise ValueError('This file is binary') from exc


def save_version(directory: Path, version: str, library: Path):
    """Keep reviewed bytes for later comparison, without changing the skill."""
    import base64
    import json
    import tempfile
    archive = library / 'versions'
    archive.mkdir(parents=True, exist_ok=True)
    destination = archive / (version + '.json')
    if destination.exists():
        return
    files = {path.relative_to(directory).as_posix(): base64.b64encode(safefs.read_bytes(path)).decode('ascii') for path in files_in(directory)}
    digest = hashlib.sha256()
    for relative, encoded in files.items():
        name = relative.encode('utf-8')
        content = base64.b64decode(encoded)
        digest.update(len(name).to_bytes(8, 'big')); digest.update(name)
        digest.update(len(content).to_bytes(8, 'big')); digest.update(content)
    if digest.hexdigest() != version or fingerprint(directory)[0] != version:
        raise ValueError('Skill changed while saving reviewed content; retry the review')
    handle, temp = tempfile.mkstemp(dir=archive, prefix='.version-')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8') as out:
            json.dump({'fingerprint': version, 'files': files}, out)
            out.flush(); os.fsync(out.fileno())
        os.replace(temp, destination)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def archived_files(library: Path, version: str):
    import json
    if len(version) != 64 or any(value not in '0123456789abcdef' for value in version):
        raise ValueError('Invalid reviewed version')
    try:
        return json.loads(read_state_text(library / 'versions' / (version + '.json')))['files']
    except FileNotFoundError:
        return {}


def read_archived(library: Path, version: str, relative: str):
    import base64
    data = archived_files(library, version).get(relative)
    if data is None:
        raise ValueError('File is not present in the reviewed version')
    raw = base64.b64decode(data)
    if len(raw) > 2_000_000:
        raise ValueError('File is too large for the text reader')
    try:
        return raw.decode('utf-8')
    except UnicodeError as exc:
        raise ValueError('Reviewed supporting file is binary') from exc
