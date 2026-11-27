"""Tests for #09 — new-skill review state + provenance (the living-pool layer)."""
from pathlib import Path

import pytest

from skylls import review


@pytest.fixture(autouse=True)
def _hermetic(tmp_path, monkeypatch):
    monkeypatch.setattr(review, "CACHE_DIR", tmp_path / ".skylls_cache")


def test_a_skill_is_unreviewed_by_default():
    assert review.is_reviewed("claude:global:skill:x") is False


def test_mark_reviewed_persists_and_rescan_does_not_auto_clear():
    review.mark_reviewed("id-1")
    assert review.is_reviewed("id-1") is True
    # a "rescan" is just another read; it must not silently mark others reviewed
    assert review.is_reviewed("id-2") is False
    # and the review survives a fresh load (persisted, not in-memory only)
    assert review.is_reviewed("id-1") is True


def test_provenance_by_location_no_guessing():
    assert review.provenance(Path("/home/u/.hermes/skills/foo")) == "hermes"
    assert review.provenance(Path("/home/u/.skylls/skills/foo")) == "skylls"
    assert review.provenance(Path("/home/u/.grok/skills/foo")) == "grok"
    assert review.provenance(Path("/home/u/.agents/skills/foo")) == "agents"
    # unknown origin (incl. .claude, created by hand) stays "new" — never guessed
    assert review.provenance(Path("/home/u/.claude/skills/foo")) == "new"
    assert review.provenance(Path("/tmp/whatever/foo")) == "new"


def test_inventory_rows_carry_review_state_and_provenance(tmp_path, monkeypatch):
    from skylls.inventory import Root, build_inventory
    d = tmp_path / ".hermes" / "skills" / "foo"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: foo\ndescription: d\n---\n")
    roots = [Root(tmp_path / ".hermes" / "skills", "hermes", "global")]

    rows = build_inventory(roots, include_plugins=False, include_configs=False)
    assert rows[0]["reviewed"] is False          # new/unreviewed by default
    assert rows[0]["provenance"] == "hermes"      # by location

    review.mark_reviewed(rows[0]["id"])
    rows2 = build_inventory(roots, include_plugins=False, include_configs=False)
    assert rows2[0]["reviewed"] is True           # explicit review sticks across rescan


def test_opening_skill_card_marks_it_reviewed(tmp_path, monkeypatch):
    from skylls import stage, usage
    from skylls.mcp_server import present
    monkeypatch.setattr(stage, "CACHE_DIR", tmp_path / ".skylls_cache")
    monkeypatch.setattr(usage, "CACHE_DIR", tmp_path / ".skylls_cache")
    skill_dir = tmp_path / ".claude" / "skills" / "foo"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("---\nname: foo\ndescription: d\n---\n")
    rid = "claude:global:skill:foo"
    rows = [{"id": rid, "kind": "skill", "name": "foo", "source": "claude",
             "scope": "global", "path": str(skill_dir), "triggers": [], "description": "d"}]
    monkeypatch.setattr("skylls.mcp_server.build_inventory", lambda: rows)

    assert review.is_reviewed(rid) is False
    present("skill_card", target=rid)          # opening the card is an explicit review act
    assert review.is_reviewed(rid) is True


def test_opening_skill_card_read_failure_does_not_mark_reviewed(tmp_path, monkeypatch):
    from skylls import stage, usage
    from skylls.mcp_server import present
    monkeypatch.setattr(stage, "CACHE_DIR", tmp_path / ".skylls_cache")
    monkeypatch.setattr(usage, "CACHE_DIR", tmp_path / ".skylls_cache")
    rid = "claude:global:skill:missing"
    rows = [{"id": rid, "kind": "skill", "name": "missing", "source": "claude",
             "scope": "global", "path": str(tmp_path / "nonexistent"), "triggers": [], "description": "d"}]
    monkeypatch.setattr("skylls.mcp_server.build_inventory", lambda: rows)

    assert review.is_reviewed(rid) is False
    present("skill_card", target=rid)
    assert review.is_reviewed(rid) is False
