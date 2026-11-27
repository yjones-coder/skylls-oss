"""SkillParser: parses a single skill directory's SKILL.md file.

Extracts YAML frontmatter and body content. Returns a typed Skill dataclass.
Pure function after file read — no side effects beyond reading from disk.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from skylls.logger import get_logger

_log = get_logger("skill_parser")
_SAFE_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class SkillParseError(ValueError):
    """Raised when a SKILL.md cannot be parsed or is missing required fields."""


@dataclass(frozen=True)
class Skill:
    """Parsed representation of a skill directory."""
    name: str
    description: str
    directory: Path
    triggers: list[str] = field(default_factory=list)
    user_invokable: bool = True
    content: str = ""
    tags: list[str] = field(default_factory=list)


def parse_skill(skill_dir: Path) -> Skill:
    """Parse ``skill_dir/SKILL.md`` and return a :class:`Skill` dataclass.

    Raises:
        FileNotFoundError: if SKILL.md does not exist in *skill_dir*.
        SkillParseError: if frontmatter is malformed or required fields missing.
    """
    from skylls import safefs
    from skylls.workspace_files import skill_dir as resolved_skill_dir
    root = resolved_skill_dir(skill_dir)
    skill_md = root / "SKILL.md"
    if not safefs.is_file(skill_md):
        raise FileNotFoundError(f"SKILL.md not found in {skill_dir}")

    raw_text = safefs.read_text(skill_md)
    _log.debug("parsing skill", path=str(skill_md))

    frontmatter, body = _split_frontmatter(raw_text, skill_md)
    data = _parse_yaml(frontmatter, skill_md)

    name = data.get("name")
    if not name:
        raise SkillParseError(
            f"Missing required field 'name' in {skill_md}"
        )

    description = data.get("description", "")
    triggers_raw = data.get("triggers", [])
    triggers: list[str] = list(triggers_raw) if triggers_raw else []

    # Support both hyphenated key (YAML convention) and underscore
    user_invokable_raw = data.get("user-invokable", data.get("user_invokable", True))
    user_invokable = bool(user_invokable_raw)

    _log.debug("skill parsed", name=name, user_invokable=user_invokable, triggers_count=len(triggers))

    return Skill(
        name=str(name),
        description=str(description),
        directory=skill_dir,
        triggers=triggers,
        user_invokable=user_invokable,
        content=body,
        tags=[tag for tag in data.get("tags", []) if isinstance(tag, str)]
        if isinstance(data.get("tags", []), list) else [],
    )


def _split_frontmatter(text: str, path: Path) -> tuple[str, str]:
    """Split ``---`` delimited frontmatter from body content.

    Returns (frontmatter_yaml, body_text). If no frontmatter delimiters are
    found, returns ("", text).
    """
    if not text.startswith("---"):
        return "", text

    # Find the closing ---
    end_idx = text.find("\n---", 3)
    if end_idx == -1:
        return "", text

    frontmatter = text[3:end_idx].strip()
    body = text[end_idx + 4:].lstrip("\n")
    return frontmatter, body


def _parse_yaml(frontmatter: str, path: Path) -> dict[str, Any]:
    """Parse YAML string; raise SkillParseError on malformed input."""
    try:
        result = yaml.load(frontmatter, Loader=_SAFE_LOADER)
    except yaml.YAMLError as exc:
        raise SkillParseError(f"Malformed YAML frontmatter in {path}: {exc}") from exc

    if result is None:
        return {}
    if not isinstance(result, dict):
        raise SkillParseError(
            f"Expected YAML mapping at top level in {path}, got {type(result).__name__}"
        )
    return result
