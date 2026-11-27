"""DispatchScanner: string-scan skill content bodies for subagent_type references.

Detects `subagent_type: "name"` and `subagent_type: name` patterns.
Returns typed DispatchEdge records. String scan only — no semantic inference.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from skylls.skill_parser import Skill
from skylls.logger import get_logger

_log = get_logger("dispatch_scanner")

# Matches both:  subagent_type: "name"  and  subagent_type: name
_SUBAGENT_RE = re.compile(
    r'subagent_type:\s+"?([A-Za-z0-9_:.-]+)"?',
    re.MULTILINE,
)


@dataclass(frozen=True)
class DispatchEdge:
    """A directed dispatch relationship from orchestrator to sub-skill/agent."""
    orchestrator: str
    sub_skill: str
    # Graph edge fields
    type: str = "synergy"
    strength: str = "strong"
    label: str = "dispatches"

    @property
    def source(self) -> str:
        return self.orchestrator

    @property
    def target(self) -> str:
        return self.sub_skill


def scan_dispatches(skill: Skill) -> list[DispatchEdge]:
    """Scan *skill*.content for ``subagent_type:`` references.

    Returns one :class:`DispatchEdge` per unique referenced sub-skill.
    Duplicate references are deduplicated.
    """
    matches = _SUBAGENT_RE.findall(skill.content)
    seen: set[str] = set()
    edges: list[DispatchEdge] = []
    for name in matches:
        if name in seen:
            continue
        seen.add(name)
        edges.append(
            DispatchEdge(
                orchestrator=skill.name,
                sub_skill=name,
            )
        )
    _log.debug(
        "dispatch scan complete",
        skill=skill.name,
        edges_found=len(edges),
    )
    return edges
