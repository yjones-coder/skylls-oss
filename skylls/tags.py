"""Surgical edits of a skill's top-level YAML tags list."""
from __future__ import annotations

from skylls import safefs
from skylls.skill_parser import SkillParseError, _NoAliasSafeLoader

import os
import re
import stat
import tempfile
import threading
from pathlib import Path

import yaml

_LOCK = threading.Lock()
TAG_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,31}\Z")


def write_tag(directory: Path, tag: str, action: str) -> list[str]:
    if not isinstance(tag, str) or not TAG_PATTERN.fullmatch(tag):
        raise ValueError("tag must match ^[a-z0-9][a-z0-9-]{0,31}$")
    if action not in ("add", "remove"):
        raise ValueError("action must be add or remove")
    with _LOCK:
        return _write_tag(directory, tag, action)


def _write_tag(directory: Path, tag: str, action: str) -> list[str]:
    path = directory / "SKILL.md"
    if directory.is_symlink() or path.is_symlink():
        raise ValueError("cannot edit a symlinked skill directory or SKILL.md")
    original = safefs.read_bytes(path)
    text = original.decode("utf-8")
    delimiters = list(re.finditer(r"(?m)^---[ \t]*(?:\r?\n|$)", text))
    if len(delimiters) < 2 or delimiters[0].start() != 0:
        raise ValueError("skill must have YAML frontmatter")
    start, end = delimiters[0].end(), delimiters[1].start()
    front = text[start:end]
    try:
        data = yaml.load(front, Loader=_NoAliasSafeLoader)
        node = yaml.compose(front, Loader=_NoAliasSafeLoader)
    except SkillParseError:
        raise
    except (yaml.YAMLError, MemoryError, RecursionError) as exc:
        raise ValueError("invalid YAML frontmatter") from exc
    if not isinstance(data, dict) or not isinstance(node, yaml.MappingNode):
        raise ValueError("frontmatter must be a mapping")
    pairs = [(k, v) for k, v in node.value if k.value == "tags"]
    if len(pairs) > 1:
        raise ValueError("duplicate tags keys")
    old = data.get("tags", [])
    if not isinstance(old, list) or not all(isinstance(t, str) for t in old):
        raise ValueError("tags must be a list of strings")
    tags = list(old)
    if action == "add" and tag not in tags:
        tags.append(tag)
    elif action == "remove":
        tags = [t for t in tags if t != tag]
    if tags == old:
        return tags
    value = yaml.safe_dump(tags, default_flow_style=True, width=10000).strip()
    if pairs:
        value_node = pairs[0][1]
        if not isinstance(value_node, yaml.SequenceNode):
            raise ValueError("tags must be a YAML sequence")
        left = value_node.start_mark.index
        right = value_node.end_mark.index
        if not value_node.flow_style and value_node.value:
            right = value_node.value[-1].end_mark.index
        new_front = front[:left] + value + front[right:]
    else:
        newline = "\r\n" if "\r\n" in text[:start] else "\n"
        new_front = front + "tags: " + value + newline
    candidate = (text[:start] + new_front + text[end:]).encode("utf-8")
    try:
        parsed = yaml.load(new_front, Loader=_NoAliasSafeLoader)
    except SkillParseError:
        raise
    except yaml.YAMLError as exc:
        raise ValueError("new YAML did not parse; original retained") from exc
    except (MemoryError, RecursionError) as exc:
        raise ValueError("invalid YAML frontmatter") from exc
    expected_keys = set(data) | {"tags"}
    if not isinstance(parsed, dict) or set(parsed) != expected_keys or parsed.get("tags") != tags:
        raise ValueError("tag edit would change other frontmatter; original retained")
    fd, temporary = tempfile.mkstemp(dir=directory, prefix=".skylls-tags-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(candidate)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, stat.S_IMODE(safefs.lstat(path).st_mode))
        if directory.is_symlink() or path.is_symlink() or safefs.read_bytes(path) != original:
            raise ValueError("skill changed during tag edit; original retained")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return tags
