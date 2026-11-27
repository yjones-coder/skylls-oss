"""TDD tests for skylls.dispatch_scanner — string-scan for subagent_type references."""
from pathlib import Path

import pytest

from skylls.skill_parser import Skill
from skylls.dispatch_scanner import DispatchEdge, scan_dispatches


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_skill(name: str, content: str = "", description: str = "") -> Skill:
    return Skill(
        name=name,
        description=description or f"Description of {name}",
        directory=Path(f"/fake/{name}"),
        triggers=[],
        user_invokable=True,
        content=content,
    )


# ---------------------------------------------------------------------------
# Test 1 — skill with no subagent_type reference returns empty list
# ---------------------------------------------------------------------------

def test_no_dispatch_returns_empty():
    skill = make_skill("ads-plan", content="This skill plans ad campaigns.")
    edges = scan_dispatches(skill)
    assert edges == []


# ---------------------------------------------------------------------------
# Test 2 — quoted subagent_type reference produces a DispatchEdge
# ---------------------------------------------------------------------------

def test_quoted_subagent_type_produces_edge():
    content = 'Some text\nsubagent_type: "ads-google"\nMore text'
    skill = make_skill("ads", content=content)
    edges = scan_dispatches(skill)
    assert len(edges) == 1
    edge = edges[0]
    assert edge.orchestrator == "ads"
    assert edge.sub_skill == "ads-google"


# ---------------------------------------------------------------------------
# Test 3 — unquoted subagent_type reference also produces a DispatchEdge
# ---------------------------------------------------------------------------

def test_unquoted_subagent_type_produces_edge():
    content = "subagent_type: ads-google"
    skill = make_skill("ads", content=content)
    edges = scan_dispatches(skill)
    assert len(edges) == 1
    assert edges[0].sub_skill == "ads-google"


# ---------------------------------------------------------------------------
# Test 4 — multiple subagent_type references produce multiple edges
# ---------------------------------------------------------------------------

def test_multiple_references_produce_multiple_edges():
    content = (
        'subagent_type: "ads-google"\n'
        'subagent_type: "ads-meta"\n'
        'subagent_type: "ads-plan"\n'
    )
    skill = make_skill("ads", content=content)
    edges = scan_dispatches(skill)
    assert len(edges) == 3
    sub_skills = {e.sub_skill for e in edges}
    assert sub_skills == {"ads-google", "ads-meta", "ads-plan"}


# ---------------------------------------------------------------------------
# Test 5 — all edges have orchestrator set to the skill's name
# ---------------------------------------------------------------------------

def test_all_edges_have_correct_orchestrator():
    content = 'subagent_type: "ads-google"\nsubagent_type: "ads-meta"'
    skill = make_skill("ads", content=content)
    edges = scan_dispatches(skill)
    assert all(e.orchestrator == "ads" for e in edges)


# ---------------------------------------------------------------------------
# Test 6 — duplicate references are deduplicated
# ---------------------------------------------------------------------------

def test_duplicate_references_deduplicated():
    content = 'subagent_type: "ads-google"\nsubagent_type: "ads-google"'
    skill = make_skill("ads", content=content)
    edges = scan_dispatches(skill)
    assert len(edges) == 1


# ---------------------------------------------------------------------------
# Test 7 — DispatchEdge has correct type/strength/label attributes
# ---------------------------------------------------------------------------

def test_dispatch_edge_attributes():
    content = 'subagent_type: "ads-google"'
    skill = make_skill("ads", content=content)
    edges = scan_dispatches(skill)
    edge = edges[0]
    assert edge.type == "synergy"
    assert edge.strength == "strong"
    assert edge.label == "dispatches"
    assert edge.source == "ads"
    assert edge.target == "ads-google"
