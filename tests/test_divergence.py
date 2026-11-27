"""Divergence compares behaviour, not bytes.

The failure this exists for: Claude Code has no `triggers` key (activation lives in
the description); Hermes adds triggers/category/version/license/author/metadata. Byte
comparison made every dual-maintained skill look divergent — 64 findings on the real
pool, only 16 of which had actually drifted.
"""
from pathlib import Path

import pytest

from skylls import findings

CLAUDE_FM = "---\nname: {n}\ndescription: {d}\n---\n"
HERMES_FM = (
    "---\nname: {n}\ndescription: {d}\ncategory: seo\nversion: 1.0.0\n"
    "license: MIT\nauthor: someone\ntriggers:\n  - alpha\n  - beta\n---\n"
)


@pytest.fixture
def _pool(tmp_path):
    def build(*, claude_body, hermes_body, claude_desc="does a thing",
              hermes_desc="does a thing", claude_triggers=None):
        rows = []
        for source, fm, body, desc in (
            ("claude", CLAUDE_FM, claude_body, claude_desc),
            ("hermes", HERMES_FM, hermes_body, hermes_desc),
        ):
            d = tmp_path / source / "widget"
            d.mkdir(parents=True)
            (d / "SKILL.md").write_text(fm.format(n="widget", d=desc) + body)
            rows.append({
                "id": f"{source}:global:skill:widget", "kind": "skill", "name": "widget",
                "source": source, "scope": "global", "path": str(d),
                "description": desc,
                "triggers": (claude_triggers if source == "claude" else ["alpha", "beta"]) or [],
            })
        return rows
    return build


def test_same_behaviour_different_frontmatter_dialect_is_not_a_divergence(_pool):
    # Identical body and description. Hermes carries triggers/category/version/etc.
    # that Claude Code does not even read. Nothing has drifted.
    rows = _pool(claude_body="# Widget\n\nDo the thing.\n",
                 hermes_body="# Widget\n\nDo the thing.\n")
    assert findings._divergence_findings(rows) == []


def test_a_differing_body_is_a_divergence(_pool):
    rows = _pool(claude_body="# Widget\n\nDo the thing.\n",
                 hermes_body="# Widget\n\nDo something ELSE.\n")
    fs = findings._divergence_findings(rows)
    assert len(fs) == 1
    assert fs[0]["data"]["differs"] == ["body"]


def test_a_differing_description_is_a_divergence(_pool):
    # description decides WHEN a skill fires, so drift here changes behaviour.
    rows = _pool(claude_body="# W\n", hermes_body="# W\n",
                 claude_desc="crawl sitemaps", hermes_desc="audit backlinks")
    fs = findings._divergence_findings(rows)
    assert len(fs) == 1
    assert fs[0]["data"]["differs"] == ["description"]
    assert "description" in fs[0]["title"]


def test_triggers_absent_on_one_side_is_dialect_not_drift(_pool):
    # Claude has no triggers key; Hermes has two. That is a schema difference.
    rows = _pool(claude_body="# W\n", hermes_body="# W\n", claude_triggers=None)
    assert findings._divergence_findings(rows) == []


def test_triggers_present_on_both_sides_but_differing_is_drift(_pool):
    rows = _pool(claude_body="# W\n", hermes_body="# W\n",
                 claude_triggers=["gamma"])  # hermes has [alpha, beta]
    fs = findings._divergence_findings(rows)
    assert len(fs) == 1
    assert fs[0]["data"]["differs"] == ["triggers"]


def test_body_and_description_are_both_reported(_pool):
    rows = _pool(claude_body="# W\n\nA\n", hermes_body="# W\n\nB\n",
                 claude_desc="one", hermes_desc="two")
    fs = findings._divergence_findings(rows)
    assert fs[0]["data"]["differs"] == ["body", "description"]


def test_a_skill_in_only_one_source_is_never_a_divergence(tmp_path):
    d = tmp_path / "widget"
    d.mkdir()
    (d / "SKILL.md").write_text(CLAUDE_FM.format(n="widget", d="x") + "# W\n")
    rows = [{"id": "claude:global:skill:widget", "kind": "skill", "name": "widget",
             "source": "claude", "scope": "global", "path": str(d),
             "description": "x", "triggers": []}]
    assert findings._divergence_findings(rows) == []


def test_an_unreadable_copy_says_nothing_rather_than_guessing(_pool):
    rows = _pool(claude_body="# W\n", hermes_body="# W\n")
    rows[1]["path"] = "/nonexistent/widget"
    assert findings._divergence_findings(rows) == []
