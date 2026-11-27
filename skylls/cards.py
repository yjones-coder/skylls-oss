"""Skill-card payloads shared by HTTP and MCP, without importing the MCP runtime."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from skylls.inventory import build_inventory
from skylls.siblings import siblings_for
from skylls.simulator import simulate_activation
from skylls.usage import usage_for
from skylls.skill_metadata import skill_metadata


def build_card_payload(
    row: dict[str, Any],
    rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Construct the card payload for a skill, agent, or config row.

    Used by both present(view="skill_card") and the browser-open API.
    Returns row, content, predicted, observed, and reports read_error if reading
    the on-disk file fails.
    """
    if rows is None:
        rows = build_inventory()
    from skylls import safefs
    from skylls.workspace_files import read_primary
    path = Path(row["path"])
    read_error: str | None = None
    try:
        if row["kind"] in {"skill", "agent"}:
            content = read_primary(row)
        else:
            content = safefs.read_text(path)
    except (OSError, ValueError, safefs.SafeFSError) as exc:
        content = ""
        read_error = str(exc)

    phrase = " ".join(row.get("triggers") or []) or row.get("description", "")
    payload: dict[str, Any] = {
        "row": dict(row, **skill_metadata(path, content)) if row["kind"] == "skill" else dict(row),
        "content": content,
        "predicted": simulate_activation(phrase, rows),
        "observed": usage_for(row["name"]),
        "siblings": siblings_for(row, rows),
    }
    if read_error is not None:
        payload["read_error"] = read_error
        payload["row"]["read_error"] = read_error
    return payload
