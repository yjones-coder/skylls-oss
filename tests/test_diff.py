"""Tests for get_diff — show what differs, not both files in full."""
import pytest

from skylls import mcp_server


def _skill(tmp_path, name, source, body):
    d = tmp_path / source / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: d\n---\n\n{body}\n")
    return {
        "id": f"{source}:global:skill:{name}", "kind": "skill", "name": name,
        "source": source, "scope": "global", "path": str(d),
        "triggers": [], "description": "d",
    }


@pytest.fixture
def _pool(tmp_path, monkeypatch):
    rows = [
        _skill(tmp_path, "crawler", "claude", "line one\nline two\nline three"),
        _skill(tmp_path, "crawler", "hermes", "line one\nline CHANGED\nline three"),
    ]
    monkeypatch.setattr(mcp_server, "build_inventory", lambda: rows)
    return rows


def test_diff_by_explicit_ids_shows_only_the_changed_lines(_pool):
    out = mcp_server.get_diff(ids=[_pool[0]["id"], _pool[1]["id"]])
    assert out["identical"] is False
    assert "-line two" in out["diff"]
    assert "+line CHANGED" in out["diff"]
    assert "line one" not in out["diff"].split("@@")[0]  # unchanged lines aren't the headline


def test_diff_resolves_a_divergence_finding(_pool, monkeypatch):
    finding = {
        "id": "divergence:skill:crawler",
        "category": "divergence",
        "members": [_pool[0]["id"], _pool[1]["id"]],
        "data": {"variants": [{"id": _pool[0]["id"]}, {"id": _pool[1]["id"]}]},
    }
    monkeypatch.setattr(mcp_server, "build_findings", lambda: [finding])
    out = mcp_server.get_diff(finding_id="divergence:skill:crawler")
    assert out["left"] == _pool[0]["id"]
    assert "+line CHANGED" in out["diff"]


def test_diff_resolves_a_conflict_finding_which_has_no_variants(_pool, monkeypatch):
    # conflict findings carry `members` only — the resolver must fall back to them.
    finding = {
        "id": "conflict:claude:skill:crawler",
        "category": "conflict",
        "members": [_pool[0]["id"], _pool[1]["id"]],
        "data": {"paths": [_pool[0]["path"], _pool[1]["path"]]},
    }
    monkeypatch.setattr(mcp_server, "build_findings", lambda: [finding])
    out = mcp_server.get_diff(finding_id="conflict:claude:skill:crawler")
    assert "+line CHANGED" in out["diff"]


def test_identical_files_report_identical_with_an_empty_diff(tmp_path, monkeypatch):
    rows = [
        _skill(tmp_path, "twin", "claude", "same\ncontent"),
        _skill(tmp_path, "twin", "hermes", "same\ncontent"),
    ]
    monkeypatch.setattr(mcp_server, "build_inventory", lambda: rows)
    out = mcp_server.get_diff(ids=[rows[0]["id"], rows[1]["id"]])
    assert out["identical"] is True
    assert out["diff"] == ""


def test_diff_is_truncated_so_it_cannot_cost_more_than_the_files_it_replaced(tmp_path, monkeypatch):
    rows = [
        _skill(tmp_path, "big", "claude", "\n".join(f"a{i}" for i in range(500))),
        _skill(tmp_path, "big", "hermes", "\n".join(f"b{i}" for i in range(500))),
    ]
    monkeypatch.setattr(mcp_server, "build_inventory", lambda: rows)
    out = mcp_server.get_diff(ids=[rows[0]["id"], rows[1]["id"]], max_lines=50)
    assert out["truncated"] is True
    assert len(out["diff"].splitlines()) == 50


def test_unknown_finding_id_errors_rather_than_diffing_nothing(_pool, monkeypatch):
    monkeypatch.setattr(mcp_server, "build_findings", lambda: [])
    assert "error" in mcp_server.get_diff(finding_id="divergence:skill:nope")


def test_a_finding_with_one_member_cannot_be_diffed(_pool, monkeypatch):
    finding = {"id": "gap:x", "category": "gap", "members": [_pool[0]["id"]], "data": {}}
    monkeypatch.setattr(mcp_server, "build_findings", lambda: [finding])
    assert "error" in mcp_server.get_diff(finding_id="gap:x")
