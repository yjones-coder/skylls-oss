"""Merge verb — impact analysis + Tier-1 in-memory staging.

The headline manager verb is destructive (rewrites one skill, deletes the
others), but skylls never writes: the connected agent performs the edits with
its own tools. skylls provides the *advisory* — blast radius, a free in-memory
staging preview, the review-stage payload — and undo (via the snapshot store,
06). No files are written here; ``stage_merge`` holds the merged draft in memory.
"""
from __future__ import annotations

from skylls import safefs

import re
from pathlib import Path
from typing import Any

from skylls.dispatch_scanner import scan_dispatches
from skylls.inventory import build_inventory
from skylls.logger import get_logger
from skylls.scanner import scan_config_files
from skylls.simulator import simulate_token
from skylls.skill_parser import SkillParseError, parse_skill

_log = get_logger("merge")


def merge_impact(skill_name: str, rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Blast radius of absorbing *skill_name*: orchestrators that dispatch it
    (``subagent_type:`` scan, reusing the dispatch scanner) + config mentions.
    These are what break if the name disappears without their references fixed."""
    rows = build_inventory() if rows is None else rows

    orchestrators: list[str] = []
    for r in rows:
        if r["kind"] != "skill":
            continue
        try:
            skill = parse_skill(Path(r["path"]))
        except (SkillParseError, OSError):
            continue
        if any(e.sub_skill == skill_name for e in scan_dispatches(skill)) and skill.name != skill_name:
            orchestrators.append(r["id"])

    # Whole-token match so short names ("old") don't match inside words ("gold").
    name_re = re.compile(rf"(?<![\w-]){re.escape(skill_name)}(?![\w-])")
    config_mentions: list[str] = []
    for fd in scan_config_files():
        try:
            if name_re.search(safefs.read_text(fd.path)):
                config_mentions.append(str(fd.path))
        except OSError:
            continue

    _log.info("merge_impact", skill=skill_name, orchestrators=len(orchestrators),
              configs=len(config_mentions))
    return {"orchestrators": sorted(orchestrators), "config_mentions": sorted(config_mentions)}


def _skill_rows_by_name(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {r["name"]: r for r in rows if r["kind"] == "skill"}


def stage_merge(
    absorbed_names: list[str],
    surviving_name: str,
    merged_description: str,
    merged_triggers: list[str],
    rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Tier-1 staging: hold the merged draft in memory (no files written) and
    diff it against the current pool — coverage (does it still activate on every
    phrase the parents caught?), new name-conflicts, and blast-radius (the ⚡
    orchestrator-break headline). Returns the review-stage payload."""
    rows = build_inventory() if rows is None else rows
    by_name = _skill_rows_by_name(rows)
    parents = [surviving_name, *absorbed_names]

    # Coverage: simulate the in-memory merged node against every parent trigger phrase.
    merged_node = {"id": surviving_name, "label": surviving_name, "type": "skill",
                   "triggers": merged_triggers, "description": merged_description}
    graph = {"nodes": [merged_node]}
    phrases = sorted({t for p in parents for t in (by_name.get(p, {}).get("triggers") or [])})
    covered, dropped = [], []
    for phrase in phrases:
        (covered if simulate_token(phrase, graph) else dropped).append(phrase)

    # New conflicts: does the surviving name now collide with a non-parent skill?
    new_conflicts = sorted(
        r["id"] for r in rows
        if r["kind"] == "skill" and r["name"] == surviving_name and r["name"] not in absorbed_names
        and r["id"] != by_name.get(surviving_name, {}).get("id")
    )

    # Blast radius across all absorbed (deleted) names — these break if unfixed.
    blast: dict[str, list[str]] = {"orchestrators": [], "config_mentions": []}
    for name in absorbed_names:
        imp = merge_impact(name, rows)
        blast["orchestrators"] += imp["orchestrators"]
        blast["config_mentions"] += imp["config_mentions"]
    blast = {k: sorted(set(v)) for k, v in blast.items()}

    deletions = [by_name[n]["path"] for n in absorbed_names if n in by_name]

    _log.info("stage_merge", surviving=surviving_name, absorbed=len(absorbed_names),
              dropped=len(dropped), breaks=len(blast["orchestrators"]))
    return {
        "surviving_name": surviving_name,
        "absorbed": absorbed_names,
        "coverage": {"covered": covered, "dropped": dropped},
        "new_conflicts": new_conflicts,
        "blast_radius": blast,
        "deletions": deletions,
    }


if __name__ == "__main__":  # ponytail: self-check on a synthetic pool
    def _row(name, path, triggers):
        return {"id": f"claude:global:skill:{name}", "kind": "skill", "name": name,
                "source": "claude", "scope": "global", "path": path, "triggers": triggers,
                "description": ""}

    import tempfile

    with tempfile.TemporaryDirectory() as td:
        # an orchestrator that dispatches "old"
        orch = Path(td) / "orch"
        orch.mkdir()
        (orch / "SKILL.md").write_text(
            "---\nname: orch\ndescription: d\n---\nuse subagent_type: old here\n")
        rows = [
            _row("orch", str(orch), []),
            _row("old", str(Path(td) / "old"), ["alpha", "beta"]),
            _row("keep", str(Path(td) / "keep"), ["gamma"]),
        ]
        imp = merge_impact("old", rows)
        assert imp["orchestrators"] == ["claude:global:skill:orch"], imp

        review = stage_merge(["old"], "keep", "merged desc alpha gamma", ["alpha", "gamma"], rows)
        assert review["surviving_name"] == "keep"
        assert "alpha" in review["coverage"]["covered"]  # merged still catches old's phrase
        assert review["blast_radius"]["orchestrators"] == ["claude:global:skill:orch"]
        assert review["deletions"] == [str(Path(td) / "old")]
        print("merge.py self-check OK (impact, coverage, blast radius, deletions)")
