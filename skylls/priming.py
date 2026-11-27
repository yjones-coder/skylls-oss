"""Proactive-AI priming plan (budget-guarded).

skylls makes zero LLM calls. On connect it *primes* the agent: "analyse the top
unresolved findings." Lint (findings) is free and casts wide; the expensive LLM
step is aimed at only the **top-N by severity**, and guarded by the per-content-
hash cache (:mod:`skylls.budget`) so re-connecting with nothing changed costs 0
tokens.

Priming is **on by default** with a master off-switch (a marker file). This
module is pure planning — the ``get_priming_plan`` / ``record_analysis`` MCP
tools in :mod:`skylls.mcp_server` call it; skylls itself never contacts an LLM.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from skylls.findings import SEVERITY, _digest, build_findings
from skylls.inventory import build_inventory
from skylls.logger import get_logger

_log = get_logger("priming")

CACHE_DIR = None  # monkeypatchable in tests

_SEV_RANK = {"error": 3, "warn": 2, "info": 1}
assert set(_SEV_RANK) >= set(SEVERITY.values())  # keep in step with findings' tiers


def _cache() -> Path:
    from skylls.statedir import location
    return location(CACHE_DIR)


def _off_marker() -> Path:
    return _cache() / "priming_off"


def priming_enabled() -> bool:
    """On by default; the marker file is the master off-switch."""
    return not _off_marker().exists()


def set_priming(enabled: bool) -> None:
    if enabled:
        _off_marker().unlink(missing_ok=True)
    else:
        from skylls.statedir import write_text
        write_text(_off_marker(), "off")
    _log.info("priming set", enabled=enabled)


def finding_content_hash(finding: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> str:
    """A hash over the bytes of every skill/agent this finding references, so it
    invalidates iff one of those files changes. Built from the same per-file
    digests divergence uses (:func:`skylls.findings._digest`)."""
    parts = sorted(
        (_digest(by_id[mid]) or "") for mid in finding.get("members", []) if mid in by_id
    )
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def priming_plan(top_n: int, cache) -> dict[str, Any]:
    """Pick the top-N unresolved findings by severity; split into cache hits
    (0-token) and the misses to hand the agent (capped by the budget)."""
    if not priming_enabled():
        return {"enabled": False, "cached": {}, "needs_analysis": []}

    findings = build_findings()
    by_id = {r["id"]: r for r in build_inventory()}
    ranked = sorted(
        (f for f in findings if f["state"] == "open"),
        key=lambda f: _SEV_RANK.get(f["severity"], 0),
        reverse=True,
    )[:top_n]

    items = [(f["id"], finding_content_hash(f, by_id)) for f in ranked]
    cached = {fid: a for fid, h in items if (a := cache.get(fid, h)) is not None}
    misses = set(cache.select_misses(items))  # counts against the session cap
    needs = [f for f in ranked if f["id"] in misses]
    _log.info("priming plan", ranked=len(ranked), cached=len(cached), needs=len(needs))
    return {"enabled": True, "cached": cached, "needs_analysis": needs}


def record_analysis(finding_id: str, analysis: str, cache) -> bool:
    """Write the agent's analysis back, keyed on the finding's *current* hash."""
    by_id = {r["id"]: r for r in build_inventory()}
    f = next((x for x in build_findings() if x["id"] == finding_id), None)
    if f is None:
        return False
    cache.put(finding_id, finding_content_hash(f, by_id), analysis)
    return True


if __name__ == "__main__":  # ponytail: self-check
    import tempfile
    from skylls.budget import BudgetCache

    with tempfile.TemporaryDirectory() as td:
        CACHE_DIR = Path(td) / ".skylls_cache"  # noqa: F811 - self-check override
        assert priming_enabled(), "default must be on"
        set_priming(False)
        assert not priming_enabled()
        set_priming(True)
        assert priming_enabled()
        print("priming.py self-check OK (default-on, off-switch toggles)")
