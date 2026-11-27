"""Tests for skylls.priming — the budget-guarded connect-time plan."""
from pathlib import Path

import pytest

from skylls import findings, priming
from skylls.budget import BudgetCache


@pytest.fixture(autouse=True)
def _hermetic(tmp_path, monkeypatch):
    monkeypatch.setattr(priming, "CACHE_DIR", tmp_path / ".skylls_cache")
    monkeypatch.setattr(findings, "CACHE_DIR", tmp_path / ".skylls_cache")


def _mk(root: Path, rel: str, body: str) -> Path:
    d = root / rel
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(body)
    return d


def _divergent_pool(tmp_path, monkeypatch):
    """A pool with one cross-source divergence → one open finding to prime on."""
    a = _mk(tmp_path / "claude", "x", "alpha one")
    b = _mk(tmp_path / "hermes", "x", "alpha TWO")
    rows = [
        {"id": "claude:global:skill:x", "kind": "skill", "name": "x", "source": "claude",
         "scope": "global", "path": str(a)},
        {"id": "hermes:global:skill:x", "kind": "skill", "name": "x", "source": "hermes",
         "scope": "global", "path": str(b)},
    ]
    monkeypatch.setattr(priming, "build_inventory", lambda: rows)
    monkeypatch.setattr(priming, "build_findings", lambda: findings.build_findings(rows))
    return b  # the file we can edit to invalidate


def test_plan_lists_unresolved_and_caches_writeback(tmp_path, monkeypatch):
    _divergent_pool(tmp_path, monkeypatch)
    cache = BudgetCache(tmp_path / "budget", session_cap=3)
    plan = priming.priming_plan(3, cache)
    assert plan["enabled"] is True
    assert len(plan["needs_analysis"]) == 1  # the divergence, uncached → a miss
    fid = plan["needs_analysis"][0]["id"]

    assert priming.record_analysis(fid, "looks intentional", cache) is True
    # fresh session (cap resets) → same content → full cache hit, 0 needs
    cache2 = BudgetCache(tmp_path / "budget", session_cap=3)
    plan2 = priming.priming_plan(3, cache2)
    assert plan2["needs_analysis"] == []
    assert plan2["cached"][fid] == "looks intentional"


def test_edit_invalidates_only_that_finding(tmp_path, monkeypatch):
    editable = _divergent_pool(tmp_path, monkeypatch)
    cache = BudgetCache(tmp_path / "budget", session_cap=3)
    fid = priming.priming_plan(3, cache)["needs_analysis"][0]["id"]
    priming.record_analysis(fid, "a", cache)

    (editable / "SKILL.md").write_text("alpha THREE")  # referenced file changed → hash changes
    cache2 = BudgetCache(tmp_path / "budget", session_cap=3)
    plan = priming.priming_plan(3, cache2)
    assert [f["id"] for f in plan["needs_analysis"]] == [fid]  # re-analyse only it


def test_off_switch_disables_priming(tmp_path, monkeypatch):
    _divergent_pool(tmp_path, monkeypatch)
    priming.set_priming(False)
    cache = BudgetCache(tmp_path / "budget", session_cap=3)
    plan = priming.priming_plan(3, cache)
    assert plan == {"enabled": False, "cached": {}, "needs_analysis": []}


def test_top_n_and_cap_bound_the_work(tmp_path, monkeypatch):
    # Three separate divergences → three open findings.
    rows = []
    for name in ("a", "b", "c"):
        ca = _mk(tmp_path / "claude", name, f"{name} one")
        he = _mk(tmp_path / "hermes", name, f"{name} two")
        rows += [
            {"id": f"claude:global:skill:{name}", "kind": "skill", "name": name,
             "source": "claude", "scope": "global", "path": str(ca)},
            {"id": f"hermes:global:skill:{name}", "kind": "skill", "name": name,
             "source": "hermes", "scope": "global", "path": str(he)},
        ]
    monkeypatch.setattr(priming, "build_inventory", lambda: rows)
    monkeypatch.setattr(priming, "build_findings", lambda: findings.build_findings(rows))

    cache = BudgetCache(tmp_path / "budget", session_cap=2)
    plan = priming.priming_plan(3, cache)  # top_n=3 but cap=2
    assert len(plan["needs_analysis"]) == 2  # cap wins
