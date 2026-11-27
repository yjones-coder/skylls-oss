"""AgentParser: parses ~/.claude/agents/*.md files.

Extracts YAML frontmatter (name, description, model, maxTurns, tools) and
body content. Returns a typed Agent dataclass. Missing optional fields default
gracefully. Pure function after file read.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from skylls.logger import get_logger

_log = get_logger("agent_parser")
_SAFE_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class AgentParseError(ValueError):
    """Raised when an agent .md file cannot be parsed or is missing required fields."""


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
    if not name:
        raise AgentParseError(
            f"Missing required field 'name' in {agent_file}"
        )

    description = data.get("description", "")
    model = data.get("model") or None
    max_turns_raw = data.get("maxTurns") or data.get("max_turns")
    max_turns = int(max_turns_raw) if max_turns_raw is not None else None

    tools_raw = data.get("tools", [])
    if isinstance(tools_raw, str):
        tools: list[str] = [tools_raw]
    elif tools_raw:
        tools = list(tools_raw)
    else:
        tools = []

    _log.debug("agent parsed", name=name, tools_count=len(tools))

    return Agent(
        name=str(name),
        description=str(description),
        file_path=agent_file,
        model=str(model) if model else None,
        max_turns=max_turns,
        tools=tools,
        content=body,
        ninja_band=True,
    )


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
        result = yaml.load(frontmatter, Loader=_SAFE_LOADER)
    except yaml.YAMLError as exc:
        raise AgentParseError(f"Malformed YAML frontmatter in {path}: {exc}") from exc

    if result is None:
        return {}
    if not isinstance(result, dict):
        raise AgentParseError(
            f"Expected YAML mapping at top level in {path}, got {type(result).__name__}"
        )
    return result
