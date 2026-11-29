"""AgentParser: parses ~/.claude/agents/*.md files.

Extracts YAML frontmatter (name, description, model, maxTurns, tools) and
body content. Returns a typed Agent dataclass. Missing optional fields default
gracefully. Pure function after file read.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any

import yaml

from skylls.logger import get_logger

_log = get_logger("agent_parser")

_MAX_NAME_LEN = 256
_MAX_DESCRIPTION_LEN = 4096
_MAX_LIST_ITEMS = 64
_MAX_ITEM_LEN = 256
_MAX_TURNS_LIMIT = 10000


class AgentParseError(ValueError):
    """Raised when an agent .md file cannot be parsed or is missing required fields."""


class _NoAliasSafeLoader(yaml.SafeLoader):
    """Safe YAML loader that rejects any alias token."""

    def compose_node(self, parent: Any, index: Any) -> Any:
        if self.check_event(yaml.AliasEvent):
            raise AgentParseError("YAML aliases are not allowed in agent frontmatter")
        return super().compose_node(parent, index)


@dataclass(frozen=True)
class Agent:
    """Parsed representation of an agent definition file."""
    name: str
    description: str
    file_path: Path
    model: str | None = None
    max_turns: int | None = None
    tools: list[str] = field(default_factory=list)
    content: str = ""
    ninja_band: bool = True  # Agents always display the ninja band


def parse_agent(agent_file: Path) -> Agent:
    """Parse *agent_file* and return an :class:`Agent` dataclass.

    Raises:
        FileNotFoundError: if *agent_file* does not exist.
        AgentParseError: if frontmatter is malformed or 'name' is missing.
    """
    if not agent_file.exists():
        raise FileNotFoundError(f"Agent file not found: {agent_file}")

    from skylls import safefs
    raw_text = safefs.read_text(agent_file)
    _log.debug("parsing agent", path=str(agent_file))

    frontmatter_str, body = _split_frontmatter(raw_text)
    data = _parse_yaml(frontmatter_str, agent_file)

    name = data.get("name")
    if not isinstance(name, str) or not (1 <= len(name) <= _MAX_NAME_LEN):
        raise AgentParseError(
            f"Field 'name' in {agent_file} must be a non-empty string of at most {_MAX_NAME_LEN} characters"
        )

    description_raw = data.get("description")
    if description_raw is None:
        description = ""
    elif not isinstance(description_raw, str) or len(description_raw) > _MAX_DESCRIPTION_LEN:
        raise AgentParseError(
            f"Field 'description' in {agent_file} must be a string of at most {_MAX_DESCRIPTION_LEN} characters"
        )
    else:
        description = description_raw

    model = data.get("model") or None
    max_turns_raw = data.get("maxTurns")
    if max_turns_raw is None:
        max_turns_raw = data.get("max_turns")
    max_turns = _validate_max_turns(max_turns_raw, agent_file)

    tools = _validate_tools(data.get("tools"), agent_file)

    _log.debug("agent parsed", name=name, tools_count=len(tools))

    return Agent(
        name=name,
        description=description,
        file_path=agent_file,
        model=str(model) if model else None,
        max_turns=max_turns,
        tools=tools,
        content=body,
        ninja_band=True,
    )


def _validate_max_turns(raw: Any, path: Path) -> int | None:
    """Validate optional maxTurns field as an integer in 1.._MAX_TURNS_LIMIT."""
    if raw is None:
        return None
    if isinstance(raw, int) and not isinstance(raw, bool):
        val = raw
    elif isinstance(raw, str) and re.fullmatch(r"[0-9]{1,5}", raw.strip()):
        val = int(raw.strip())
    else:
        raise AgentParseError(
            f"Field 'maxTurns' in {path} must be an integer from 1 to {_MAX_TURNS_LIMIT}"
        )
    if not (1 <= val <= _MAX_TURNS_LIMIT):
        raise AgentParseError(
            f"Field 'maxTurns' in {path} must be an integer from 1 to {_MAX_TURNS_LIMIT}"
        )
    return val


def _validate_tools(tools_raw: Any, path: Path) -> list[str]:
    """Validate optional tools field, normalising a single string to a list."""
    if tools_raw is None:
        return []
    if isinstance(tools_raw, str):
        if len(tools_raw) > _MAX_ITEM_LEN:
            raise AgentParseError(
                f"Field 'tools' in {path} must contain only strings of at most {_MAX_ITEM_LEN} characters"
            )
        return [tools_raw]
    if not isinstance(tools_raw, list) or len(tools_raw) > _MAX_LIST_ITEMS:
        raise AgentParseError(
            f"Field 'tools' in {path} must be a string or a list of at most {_MAX_LIST_ITEMS} strings"
        )
    for item in tools_raw:
        if not isinstance(item, str) or len(item) > _MAX_ITEM_LEN:
            raise AgentParseError(
                f"Field 'tools' in {path} must contain only strings of at most {_MAX_ITEM_LEN} characters"
            )
    return list(tools_raw)


def _split_frontmatter(text: str) -> tuple[str, str]:
    """Split ``---`` delimited frontmatter from body. Returns (frontmatter, body)."""
    if not text.startswith("---"):
        return "", text

    end_idx = text.find("\n---", 3)
    if end_idx == -1:
        return "", text

    frontmatter = text[3:end_idx].strip()
    body = text[end_idx + 4:].lstrip("\n")
    return frontmatter, body


def _parse_yaml(frontmatter: str, path: Path) -> dict[str, Any]:
    """Parse YAML string; raise AgentParseError on malformed input."""
    try:
        result = yaml.load(frontmatter, Loader=_NoAliasSafeLoader)
    except AgentParseError:
        raise
    except (ValueError, TypeError, ArithmeticError) as exc:
        raise AgentParseError(f"Invalid YAML value in {path}: {exc}") from exc
    except (MemoryError, RecursionError) as exc:
        raise AgentParseError(
            f"YAML frontmatter in {path} exceeded memory or recursion limits: {exc}"
        ) from exc
    except yaml.YAMLError as exc:
        raise AgentParseError(f"Malformed YAML frontmatter in {path}: {exc}") from exc

    if result is None:
        return {}
    if not isinstance(result, dict):
        raise AgentParseError(
            f"Expected YAML mapping at top level in {path}, got {type(result).__name__}"
        )
    return result
