"""Tests for the stage channel + the present() MCP tool."""
from pathlib import Path

import pytest

from skylls import stage, review_pages
from skylls.mcp_server import present


@pytest.fixture(autouse=True)
def _hermetic(tmp_path, monkeypatch):
    monkeypatch.setattr(stage, "CACHE_DIR", tmp_path / ".skylls_cache")


def _mk_skill(root: Path, rel: str, name: str, body: str = "body") -> None:
    d = root / rel
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: d\n---\n{body}\n")


def _inv(tmp_path):
    """Point build_inventory (via present) at a synthetic pool with a divergence."""
    from skylls import inventory
    from skylls.inventory import Root, build_inventory
    croot = tmp_path / ".claude" / "skills"
    hroot = tmp_path / ".hermes" / "skills"
    _mk_skill(croot, "x", "x", "claude version")
    _mk_skill(hroot, "x", "x", "hermes version")  # same name, different bytes
    (croot / "x" / "agents").mkdir()
    (croot / "x" / "agents" / "helper.md").write_text("---\nname: helper\ndescription: d\n---\n")
    roots = [Root(croot, "claude", "global"), Root(hroot, "hermes", "global")]
    return lambda: build_inventory(roots, include_plugins=False, include_configs=False)


def test_present_skill_card_shows_on_stage(tmp_path, monkeypatch):
    monkeypatch.setattr("skylls.mcp_server.build_inventory", _inv(tmp_path))
    out = present("skill_card", target="claude:global:skill:x")
    assert out == {"ok": True, "view": "skill_card"}
    view = stage.get_view()
    assert view["kind"] == "skill_card"
    assert view["source"] == "agent"
    assert "claude version" in view["payload"]["content"]


def test_build_card_payload_returns_expected_fields(tmp_path, monkeypatch):
    from skylls.mcp_server import build_card_payload
    inv_fn = _inv(tmp_path)
    rows = inv_fn()
    row = next(r for r in rows if r["id"] == "claude:global:skill:x")
    payload = build_card_payload(row, rows)
    assert payload["row"]["id"] == row["id"]
    assert "claude version" in payload["content"]
    assert "predicted" in payload
    assert "observed" in payload
    assert "read_error" not in payload


def test_build_card_payload_reports_read_failure(tmp_path):
    from skylls.mcp_server import build_card_payload
    row = {
        "id": "claude:global:skill:missing",
        "kind": "skill",
        "name": "missing",
        "source": "claude",
        "scope": "global",
        "path": str(tmp_path / "does_not_exist"),
        "triggers": [],
        "description": "missing skill",
    }
    payload = build_card_payload(row, [row])
    assert payload["content"] == ""
    assert "read_error" in payload
    assert payload["read_error"]


def test_present_skill_card_read_failure_does_not_mark_reviewed(tmp_path, monkeypatch):
    from skylls import review
    monkeypatch.setattr(review, "CACHE_DIR", tmp_path / ".skylls_cache")
    row = {
        "id": "claude:global:skill:unreadable",
        "kind": "skill",
        "name": "unreadable",
        "source": "claude",
        "scope": "global",
        "path": str(tmp_path / "missing_dir"),
        "triggers": [],
        "description": "unreadable skill",
    }
    monkeypatch.setattr("skylls.mcp_server.build_inventory", lambda: [row])
    assert review.is_reviewed(row["id"]) is False
    out = present("skill_card", target=row["id"])
    assert out == {"ok": True, "view": "skill_card"}
    view = stage.get_view()
    assert view["kind"] == "skill_card"
    assert "read_error" in view["payload"]
    assert review.is_reviewed(row["id"]) is False


def test_present_subgraph_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr("skylls.mcp_server.build_inventory", _inv(tmp_path))
    present("subgraph", target="claude:global:skill:x")
    view = stage.get_view()
    assert view["kind"] == "subgraph"
    nodes = view["payload"]["nodes"]
    assert len(nodes) <= 20  # bounded by construction
    # includes the nested agent and the divergence twin as structural neighbours
    rels = {e["rel"] for e in view["payload"]["edges"]}
    assert "nested-agent" in rels
    assert "diverges" in rels


def test_present_table_requires_ids(tmp_path, monkeypatch):
    monkeypatch.setattr("skylls.mcp_server.build_inventory", _inv(tmp_path))
    assert "error" in present("table")
    out = present("table", ids=["claude:global:skill:x"])
    assert out["ok"] is True
    assert review_pages.get_pages()["pages"][0]["ids"] == ["claude:global:skill:x"]
    assert stage.get_view() is None


def test_present_diff_two_rows(tmp_path, monkeypatch):
    monkeypatch.setattr("skylls.mcp_server.build_inventory", _inv(tmp_path))
    present("diff", ids=["claude:global:skill:x", "hermes:global:skill:x"])
    payload = stage.get_view()["payload"]
    assert "claude version" in payload["left"]["content"]
    assert "hermes version" in payload["right"]["content"]


def test_present_rejects_off_menu(tmp_path, monkeypatch):
    monkeypatch.setattr("skylls.mcp_server.build_inventory", _inv(tmp_path))
    assert "error" in present("arbitrary_html")
